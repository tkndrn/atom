import os
import re
from urllib.parse import quote, urljoin, urlparse

import requests

BASE_URL = "https://lovefilmizle.net"
TURKCE_DUBLaj_PATH = "/turkce-dublaj/"
START_PAGE = 1
END_PAGE = 115
ALLOWED_YEARS = {"2026", "2025", "2024"}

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
    "/turkce-dublaj/",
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


def build_listing_url(page: int) -> str:
    base_list = f"{BASE_URL.rstrip('/')}/{TURKCE_DUBLaj_PATH.strip('/')}/"
    if page <= 1:
        return base_list
    return f"{base_list}page/{page}/"


def fetch_html(session: requests.Session, url: str) -> str:
    resp = session.get(
        url,
        headers={**HEADERS, "Referer": f"{BASE_URL}/"},
        timeout=25,
        allow_redirects=True,
    )
    resp.raise_for_status()
    return resp.text


def get_card_snippet(html: str, start_idx: int, end_idx: int) -> str:
    """Baglantinin bulundugu film karti blogunu cikarir."""
    left_window = html[max(0, start_idx - 1500) : start_idx]
    right_window = html[end_idx : min(len(html), end_idx + 1500)]

    card_open_markers = list(
        re.finditer(
            r"""<(?:div|article|li|figure)\b[^>]*class=["'][^"']*(?:film|movie|card|item|post|box|poster|grid)[^"']*["'][^>]*>""",
            left_window,
            flags=re.IGNORECASE,
        )
    )
    snippet_start = (
        max(0, start_idx - 1500) + card_open_markers[-1].start()
        if card_open_markers
        else max(0, start_idx - 900)
    )

    close_match = re.search(r"""</(?:div|article|li|figure)>""", right_window, flags=re.IGNORECASE)
    snippet_end = (
        end_idx + close_match.end()
        if close_match
        else min(len(html), end_idx + 900)
    )

    return html[snippet_start:snippet_end]


def extract_year(url_path: str, card_html: str) -> str:
    """Film yilini (2026 / 2025 / 2024) kart metni veya URL/basliktan yakalar."""
    stripped = re.sub(r"<[^>]+>", " ", card_html or "")
    stripped_clean = re.sub(r"\s+", " ", stripped).strip()

    # Kart icinde bagimsiz 2024-2026 yili ara
    for m in re.finditer(r"\b(2026|2025|2024)\b", stripped_clean):
        return m.group(1)

    # URL veya slug icinde yil ara
    for m in re.finditer(r"(?:^|[-_/])(2026|2025|2024)(?:$|[-_/])", url_path or ""):
        return m.group(1)

    return ""


def format_title_with_year(slug: str, card_html: str, year: str) -> str:
    clean_slug = re.sub(r"-(?:izle|full-hd|turkce-dublaj|altyazili)(?:-\d+)?$", "", slug, flags=re.IGNORECASE)
    words = [w for w in clean_slug.split("-") if w and not re.fullmatch(r"202[4-6]", w)]
    title = " ".join(w.capitalize() for w in words) or slug
    if year and f"({year})" not in title:
        title = f"{title} ({year})"
    return title


def extract_movie_links(html: str):
    origin_host = urlparse(BASE_URL).hostname
    seen = set()
    movies = []

    for match in re.finditer(r"""href=["']([^"']+)["']""", html, flags=re.IGNORECASE):
        raw_href = match.group(1)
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
                    "/turkce-dublaj/page/",
                    "/turkce-altyazi/",
                )
            )
            or re.search(r"\.(webp|jpg|jpeg|png|gif|css|js|ico|svg|xml|json|woff2?|ttf)$", lower)
        ):
            continue

        clean_url = f"{parsed.scheme}://{parsed.netloc}{parsed.path}".rstrip("/") + "/"
        if clean_url in seen:
            continue

        card_html = get_card_snippet(html, match.start(), match.end())
        year = extract_year(lower, card_html)
        if year not in ALLOWED_YEARS:
            continue

        seen.add(clean_url)
        slug = parsed.path.strip("/")
        title = format_title_with_year(slug, card_html, year)
        movies.append({"title": title, "year": year, "url": clean_url})

    return movies


def main():
    os.makedirs("playlists", exist_ok=True)
    session = requests.Session()
    entries = []
    seen_urls = set()

    for page in range(START_PAGE, END_PAGE + 1):
        listing_url = build_listing_url(page)
        try:
            html = fetch_html(session, listing_url)
            found = extract_movie_links(html)
            if not found and page > 1:
                print(f"[Sayfa {page}] Icerik bulunamadi, tarama sonlandiriliyor.")
                break

            page_added = 0
            for m in found:
                if m["url"] in seen_urls:
                    continue
                seen_urls.add(m["url"])
                entries.append(
                    {
                        "title": m["title"],
                        "group": f"Turkce Dublaj {m['year']}",
                        "movie_url": m["url"],
                    }
                )
                page_added += 1

            print(f"[Sayfa {page}/{END_PAGE}] {page_added} film eklendi (Toplam: {len(entries)}).")
        except Exception as exc:
            print(f"[Sayfa {page}/{END_PAGE}] Atlandi: {exc}")
            if page > 1:
                break

    out_path = "playlists/lovefilmizle_2024_2026_dublaj.m3u"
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

    print(f"Bitti! Toplam {len(entries)} film {out_path} dosyasina yazildi.")


if __name__ == "__main__":
    main()
