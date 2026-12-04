import os
import re
from urllib.parse import quote, urljoin, urlparse

import requests

BASE_URL = "https://sinezy.si"
WORKER_PLAY_BASE = "https://film.tekinduran77.workers.dev/play?url="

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


def build_listing_url(slug: str, page: int) -> str:
    clean_slug = (slug or "").strip("/")
    if not clean_slug:
        return f"{BASE_URL}/page/{page}/" if page > 1 else f"{BASE_URL}/"
    if page > 1:
        return f"{BASE_URL}/izle/{clean_slug}/page/{page}/"
    return f"{BASE_URL}/izle/{clean_slug}/"


def fetch_html(session: requests.Session, url: str) -> str:
    resp = session.get(
        url,
        headers={**HEADERS, "Referer": f"{BASE_URL}/"},
        timeout=25,
        allow_redirects=True,
    )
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
            or lower.startswith(
                (
                    "/kategori/",
                    "/izle/",
                    "/yil/",
                    "/imdb/",
                    "/page/",
                    "/uploads/",
                    "/tema/",
                    "/etiket/",
                    "/oyuncu/",
                    "/yonetmen/",
                )
            )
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


def main():
    os.makedirs("playlists", exist_ok=True)
    session = requests.Session()
    entries = []

    for group_label, slug, start_page, end_page in CATEGORIES:
        cat_count = 0
        for page in range(start_page, end_page + 1):
            listing_url = build_listing_url(slug, page)
            try:
                html = fetch_html(session, listing_url)
                found = extract_movie_links(html)
                if not found and page > 1:
                    break
                for m in found:
                    entries.append(
                        {
                            "title": m["title"],
                            "group": group_label,
                            "movie_url": m["url"],
                        }
                    )
                    cat_count += 1
            except Exception as exc:
                print(f"[{group_label} - Sayfa {page}] Atlandı: {exc}")
                if page > 1:
                    break

        print(f"[{group_label}] {cat_count} film eklendi.")

    out_path = "playlists/sinezy_tum_kategoriler.m3u"
    lines = ["#EXTM3U"]

    for item in entries:
        safe_title = item["title"].replace('"', "")
        safe_group = item["group"].replace('"', "")
        play_url = f"{WORKER_PLAY_BASE}{quote(item['movie_url'], safe='')}"

        lines.append(
            f'#EXTINF:-1 tvg-name="{safe_title}" group-title="{safe_group}",{item["title"]}'
        )
        lines.append(f'#EXTVLCOPT:http-referrer={item["movie_url"]}')
        lines.append(f'#EXTVLCOPT:http-user-agent={HEADERS["User-Agent"]}')
        lines.append(play_url)

    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    print(f"Bitti! Toplam {len(entries)} film {out_path} dosyasına yazıldı.")


if __name__ == "__main__":
    main()
