import base64
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urljoin, urlparse

import requests

BASE_URL = "https://sinezy.si"
PLAYER_BASE = "https://player.filmizle.in"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
}

SKIP_PATHS = {
    "/",
    "/bize-yazin/",
    "/iletisim/",
    "/yorumlar/",
    "/listeler/",
    "/film-arsivi/",
    "/film-listesi",
    "/film-listesi/",
    "/imdb-sirali-liste/",
    "/feed",
    "/feed/",
}

CATEGORIES = [
    ("Aksiyon", "aksiyon-filmleri", 1, 5),
    ("Gerilim", "gerilim-filmleri", 1, 5),
    ("Komedi", "komedi-filmleri", 1, 5),
    ("Macera", "macera-filmleri", 1, 5),
    ("Romantik", "romantik-film", 1, 5),
    ("Bilim Kurgu", "bilim-kurgu-filmleri", 1, 5),
    ("Dram", "dram-filmleri", 1, 5),
    ("Gizem", "gizem-filmleri", 1, 5),
    ("Korku", "korku-filmleri", 1, 24),
    ("Savaş", "savas-filmleri", 1, 5),
    ("Suç", "suc-filmleri", 1, 5),
    ("Yeni Filmler", "en-yeni-filmler", 1, 3),
]


def safe_b64_decode(b64_str: str) -> str:
    try:
        cleaned = re.sub(r"[^A-Za-z0-9+/=]", "", b64_str or "")
        if not cleaned:
            return ""
        rem = len(cleaned) % 4
        if rem:
            cleaned += "=" * (4 - rem)
        return base64.b64decode(cleaned).decode("utf-8", errors="ignore")
    except Exception:
        return ""


def build_listing_url(slug: str, page: int) -> str:
    clean_slug = (slug or "").strip("/")
    if not clean_slug:
        return f"{BASE_URL}/page/{page}/" if page > 1 else f"{BASE_URL}/"
    if page > 1:
        return f"{BASE_URL}/izle/{clean_slug}/page/{page}/"
    return f"{BASE_URL}/izle/{clean_slug}/"


def fetch_text(session: requests.Session, url: str, extra_headers=None, method="GET", data=None) -> str:
    hdrs = dict(HEADERS)
    if extra_headers:
        hdrs.update(extra_headers)
    resp = session.request(method, url, headers=hdrs, data=data, timeout=25, allow_redirects=True)
    resp.raise_for_status()
    return resp.text


def extract_movie_links(html: str):
    origin_host = urlparse(BASE_URL).hostname
    seen = set()
    movies = []

    for raw_href in re.findall(r"""href=["']([^"']+)["']""", html, flags=re.IGNORECASE):
        raw = raw_href.replace("&amp;", "&").strip()
        if not raw or raw.startswith(("#", "javascript:", "mailto:")):
            continue

        full_url = urljoin(BASE_URL, raw)
        parsed = urlparse(full_url)
        if parsed.hostname != origin_host:
            continue

        lower = (parsed.path or "/").lower()
        if (
            lower in SKIP_PATHS
            or lower.startswith(("/kategori/", "/izle/", "/yil/", "/imdb/", "/page/", "/uploads/", "/tema/", "/etiket/", "/oyuncu/", "/yonetmen/"))
            or re.search(r"\.(webp|jpg|jpeg|png|gif|css|js|ico|svg|xml|json|woff2?|ttf)$", lower)
        ):
            continue

        clean_url = f"{parsed.scheme}://{parsed.netloc}{parsed.path}".rstrip("/") + "/"
        if clean_url not in seen:
            seen.add(clean_url)
            slug = parsed.path.strip("/")
            title = " ".join(w.capitalize() for w in slug.split("-") if w) or slug
            movies.append({"title": title, "url": clean_url})

    return movies


def extract_video_ids(html: str):
    found = []
    seen = set()

    def add_id(vid: str):
        clean = (vid or "").strip()
        if clean and clean not in seen:
            seen.add(clean)
            found.append(clean)

    for m in re.findall(r"player\.filmizle\.in/video/([a-zA-Z0-9_-]+)", html, flags=re.IGNORECASE):
        add_id(m)

    rvali_match = re.search(r"function\s+part_degis[\s\S]*?rvali\(\s*['\"]([^'\"]+)['\"]\s*\)", html, flags=re.IGNORECASE)
    prefix = (rvali_match.group(1) if rvali_match else "BSZtFmcmlGP")[::-1]

    for b64 in re.findall(r"ilkpartkod\s*=\s*['\"]([^'\"]+)['\"]", html, flags=re.IGNORECASE):
        decoded = safe_b64_decode(b64)
        for m in re.findall(r"/video/([a-zA-Z0-9_-]+)", decoded, flags=re.IGNORECASE):
            add_id(m)

    for part_val in re.findall(r"pdata\[['\"]prt_[^'\"]+['\"]\]\s*=\s*['\"]([^'\"]+)['\"]", html, flags=re.IGNORECASE):
        for decoded in (safe_b64_decode(part_val), safe_b64_decode(prefix + part_val)):
            for m in re.findall(r"/video/([a-zA-Z0-9_-]+)", decoded, flags=re.IGNORECASE):
                add_id(m)

    return found


def resolve_movie(movie: dict, group_label: str):
    session = requests.Session()
    try:
        html = fetch_text(session, movie["url"], extra_headers={"Referer": f"{BASE_URL}/"})
        video_ids = extract_video_ids(html)
        if not video_ids:
            return None

        for vid in video_ids:
            post_url = f"{PLAYER_BASE}/player/index.php?data={vid}&do=getVideo"
            try:
                raw_json = fetch_text(
                    session,
                    post_url,
                    extra_headers={
                        "Referer": movie["url"],
                        "Origin": PLAYER_BASE,
                        "X-Requested-With": "XMLHttpRequest",
                        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                        "Accept": "*/*",
                    },
                    method="POST",
                    data={"hash": vid, "r": movie["url"]},
                )
                payload = json.loads(raw_json)
                stream_url = payload.get("securedLink") or payload.get("videoSource")
                if stream_url:
                    return {
                        "title": movie["title"],
                        "group": group_label,
                        "page_url": movie["url"],
                        "stream_url": stream_url,
                    }
            except Exception:
                continue
    except Exception:
        return None

    return None


def main():
    os.makedirs("playlists", exist_ok=True)
    session = requests.Session()
    all_entries = []

    for group_label, slug, start_page, end_page in CATEGORIES:
        cat_movies = []
        for page in range(start_page, end_page + 1):
            listing_url = build_listing_url(slug, page)
            try:
                html = fetch_text(session, listing_url, extra_headers={"Referer": f"{BASE_URL}/"})
                found = extract_movie_links(html)
                if not found and page > 1:
                    break
                cat_movies.extend(found)
            except Exception as exc:
                print(f"[{group_label} - Sayfa {page}] Atlandı: {exc}")
                if page > 1:
                    break

        print(f"[{group_label}] Toplam {len(cat_movies)} film adayı bulundu, çözümleniyor...")
        with ThreadPoolExecutor(max_workers=8) as pool:
            futures = [pool.submit(resolve_movie, m, group_label) for m in cat_movies]
            for fut in as_completed(futures):
                res = fut.result()
                if res:
                    all_entries.append(res)

    out_path = "playlists/sinezy_tum_kategoriler.m3u"
    lines = ["#EXTM3U"]
    for item in all_entries:
        safe_title = item["title"].replace('"', "")
        safe_group = item["group"].replace('"', "")
        lines.append(f'#EXTINF:-1 tvg-name="{safe_title}" group-title="{safe_group}",{item["title"]}')
        lines.append(f'#EXTVLCOPT:http-referrer={item["page_url"]}')
        lines.append(f'#EXTVLCOPT:http-user-agent={HEADERS["User-Agent"]}')
        lines.append(item["stream_url"])

    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    print(f"Bitti! Toplam {len(all_entries)} çalışan akış {out_path} dosyasına yazıldı.")


if __name__ == "__main__":
    main()
