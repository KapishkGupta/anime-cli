#!/usr/bin/env python3
"""
anime-cli - Stream anime from terminal without ads
Similar to ani-cli but written in Python with a rich terminal UI
"""

VERSION = "2.0.0"

import sys
import os
import re
import json
import subprocess
import shutil
import concurrent.futures
from pathlib import Path
import urllib.parse
import xml.etree.ElementTree as ET
from functools import lru_cache

try:
    import requests
    from rich.console import Console
    from rich.table import Table
    from rich.panel import Panel
    from rich.prompt import Prompt, IntPrompt
    from rich.text import Text
    from rich import box
    from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn, TaskProgressColumn, TimeRemainingColumn
except ImportError:
    print("Installing dependencies...")
    subprocess.check_call([sys.executable, "-m", "pip", "install", "requests", "rich", "-q"])
    import requests
    from rich.console import Console
    from rich.table import Table
    from rich.panel import Panel
    from rich.prompt import Prompt, IntPrompt
    from rich.text import Text
    from rich import box

console = Console()

# --- Config ---
AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
ANIKOTO_API = "https://anikotoapi.site"

# Optimize network by reusing TCP connections
session = requests.Session()
session.headers.update({"User-Agent": AGENT})
ANIKOTO_DOMAINS = ["anikototv.to", "anikoto.cz"]
HIST_DIR = Path.home() / ".local" / "state" / "anime-cli"
HIST_FILE = HIST_DIR / "history.json"
DOWNLOAD_DIR = os.environ.get("ANI_CLI_DOWNLOAD_DIR", ".")
DEFAULT_QUALITY = os.environ.get("ANI_CLI_QUALITY", "best")


def _fuzzy_match(query, title):
    """Simple fuzzy match score - higher is better."""
    query_lower = query.lower()
    title_lower = title.lower()
    if query_lower == title_lower:
        return 100
    if query_lower in title_lower:
        return 80
    # Word match
    query_words = set(query_lower.split())
    title_words = set(title_lower.split())
    if query_words and query_words.issubset(title_words):
        return 70
    common = query_words & title_words
    if common:
        return 50 * len(common) / len(query_words) if query_words else 0
    return 0


@lru_cache(maxsize=1)
def get_catalog():
    """Fetch or load the Anikoto catalog cache to allow fast searching."""
    cache_dir = Path.home() / ".local" / "state" / "anime-cli"
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_file = cache_dir / "anikoto_catalog.json"

    # Use cache if it's less than 24 hours old
    if cache_file.exists():
        import time
        if time.time() - cache_file.stat().st_mtime < 86400:
            try:
                with open(cache_file, "r") as f:
                    return json.load(f)
            except Exception:
                pass

    console.print("[cyan]Building local anime catalog (first run only, takes ~10s)...[/cyan]")
    
    data = {}
    try:
        r = session.get(f"{ANIKOTO_API}/recent-anime", params={"page": 1, "per_page": 100}, timeout=10)
        data = r.json()
        total_pages = data.get("pagination", {}).get("total_pages", 90)
    except Exception:
        total_pages = 90

    catalog = []
    if data and data.get("ok"):
        catalog.extend(data.get("data", []))

    def fetch_page(p):
        try:
            resp = session.get(f"{ANIKOTO_API}/recent-anime", params={"page": p, "per_page": 100}, timeout=10)
            if resp.status_code == 200:
                return resp.json().get("data", [])
        except Exception:
            pass
        return []

    # Fetch remaining pages concurrently with a progress bar
    with Progress(
        SpinnerColumn(),
        TextColumn("[cyan]Building local anime catalog..."),
        BarColumn(),
        TaskProgressColumn(),
        TimeRemainingColumn(),
        console=console,
    ) as progress:
        task = progress.add_task("Fetching", total=total_pages - 1)
        
        with concurrent.futures.ThreadPoolExecutor(max_workers=20) as executor:
            # Map returns an iterator, we iterate and update progress
            futures = [executor.submit(fetch_page, p) for p in range(2, total_pages + 1)]
            for future in concurrent.futures.as_completed(futures):
                res = future.result()
                if res:
                    catalog.extend(res)
                progress.advance(task)

    # Save to cache
    try:
        with open(cache_file, "w") as f:
            json.dump(catalog, f)
    except Exception:
        pass

    return catalog


def search_anime(query, mode="sub"):
    """Search for anime using the local catalog cache."""
    catalog = get_catalog()
    all_results = []
    
    for item in catalog:
        title = item.get("title", "")
        alt = item.get("alternative", "")
        native = item.get("native", "")
        titles_str = item.get("titles", "")
        # Check match against all title variants
        best_score = max(
            _fuzzy_match(query, title),
            _fuzzy_match(query, alt),
            _fuzzy_match(query, native),
            _fuzzy_match(query, titles_str),
        )
        if best_score > 30:
            has_mode = item.get(f"is_{mode}", 0)
            if has_mode and int(has_mode) > 0:
                ep_count = int(has_mode)
            elif item.get("episodes"):
                ep_count = int(item["episodes"]) if str(item["episodes"]).isdigit() else 0
            else:
                ep_count = 0
            
            all_results.append({
                "id": item.get("id"),
                "name": title,
                "episodes": ep_count,
                "score": best_score,
                "slug": item.get("slug", ""),
                "status": item.get("status", ""),
            })
            
            # O(1) Early exit if exact match is found
            if best_score == 100:
                break

    # Sort by match score descending
    all_results.sort(key=lambda x: x["score"], reverse=True)
    # Deduplicate by id
    seen = set()
    unique = []
    for r in all_results:
        if r["id"] not in seen:
            seen.add(r["id"])
            unique.append(r)
    return unique[:20]


def get_episode_list(show_id, mode="sub"):
    """Get list of available episodes from Anikoto API."""
    try:
        resp = session.get(f"{ANIKOTO_API}/series/{show_id}", timeout=10)
        data = resp.json()
        if not data.get("ok"):
            return []
        episodes = data.get("data", {}).get("episodes", [])
        ep_list = []
        for ep in episodes:
            ep_num = str(ep.get("number", ""))
            if ep_num:
                ep_list.append(ep_num)
        return sorted(ep_list, key=lambda x: float(x) if x.replace('.', '', 1).isdigit() else 0)
    except Exception:
        return []


def get_episode_sources(show_id, episode, mode="sub"):
    """Fetch embed URLs for a specific episode of a show."""
    try:
        resp = session.get(f"{ANIKOTO_API}/series/{show_id}", timeout=10)
        data = resp.json()
        if not data.get("ok"):
            return []
        episodes = data.get("data", {}).get("episodes", [])
        for ep in episodes:
            if str(ep.get("number", "")) == str(episode):
                embed_urls = ep.get("embed_url", {})
                embed_url = embed_urls.get(mode, "") or embed_urls.get("sub", "")
                if embed_url:
                    return [{"name": "Anikoto", "url": embed_url, "embed_id": ep.get("episode_embed_id", "")}]
        return []
    except Exception:
        return []




def extract_stream_url(source, quality=None):
    """Extract the actual stream URL from an Anikoto embed source.
    Uses direct API extraction for megaplay.buzz embeds."""
    url = source["url"]
    referer = "https://megaplay.buzz/"
    if quality is None:
        quality = DEFAULT_QUALITY

    try:
        headers = {"Referer": "https://anikototv.to/"}
        resp = session.get(url, headers=headers, timeout=10)
        html = resp.text

        # Extract data-id for getSources API
        id_match = re.search(r'data-id="(\d+)"', html)
        if id_match:
            data_id = id_match.group(1)
            api_url = f"https://megaplay.buzz/stream/getSources?id={data_id}"
            
            api_resp = session.get(api_url, headers={"Referer": url}, timeout=10)
            if api_resp.status_code == 200:
                json_data = api_resp.json()
                if "sources" in json_data and "file" in json_data["sources"]:
                    m3u8_url = json_data["sources"]["file"]
                    
                    subs = []
                    for t in json_data.get("tracks", []):
                        if t.get("kind") == "captions" and t.get("file"):
                            subs.append(t["file"])

                    return {"url": m3u8_url, "quality": "HLS", "referer": referer, "subs": subs}

        # Look for m3u8 or mp4 URLs in the page (fallback)
        stream_urls = re.findall(r'https?://[^\s"\'<>]+\.(?:m3u8|mp4)[^\s"\'<>]*', html)
        if stream_urls:
            links = [{"url": u, "quality": "auto", "referer": referer} for u in stream_urls]
            return select_quality(links, quality)

        # Look for JSON-embedded sources (fallback 2)
        src_match = re.search(r'sources\s*[=:]\s*\[([^\]]+)\]', html)
        if src_match:
            try:
                src_data = json.loads(f"[{src_match.group(1)}]")
                links = []
                for s in src_data:
                    s_url = s.get("file") or s.get("src") or s.get("url", "")
                    if s_url:
                        links.append({"url": s_url, "quality": s.get("label", "auto"), "referer": referer})
                if links:
                    return select_quality(links, quality)
            except json.JSONDecodeError:
                pass
    except Exception:
        pass

    # Method 3: Return embed URL directly (mpv can sometimes handle it)
    return {"url": url, "quality": "embed", "referer": referer}



def select_quality(links, quality="best"):
    """Select the best matching quality from a list of links (ani-cli style)."""
    if not links:
        return None
    if quality == "best":
        # Sort by resolution descending
        def sort_key(l):
            m = re.search(r'(\d+)', l.get("quality", "0"))
            return int(m.group(1)) if m else 0
        links.sort(key=sort_key, reverse=True)
        return links[0]
    elif quality == "worst":
        def sort_key(l):
            m = re.search(r'(\d+)', l.get("quality", "9999"))
            return int(m.group(1)) if m else 9999
        links.sort(key=sort_key)
        return links[0]
    else:
        # Try to match exact quality string
        for l in links:
            if quality.replace("p", "") in l.get("quality", ""):
                return l
        console.print(f"[yellow]Quality '{quality}' not found, defaulting to best[/yellow]")
        return links[0] if links else None


def fetch_all_streams_parallel(sources, quality=None):
    """Fetch streams from all providers in parallel (ani-cli style)."""
    all_links = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
        futures = {executor.submit(extract_stream_url, src, quality): src for src in sources}
        for future in concurrent.futures.as_completed(futures, timeout=20):
            try:
                result = future.result()
                if result:
                    all_links.append(result)
            except Exception:
                pass
    return all_links


def download_episode(stream_url, title, referer=None):
    """Download an episode using yt-dlp or aria2c (from ani-cli)."""
    safe_title = re.sub(r'[^\w\s\-.]', '', title).strip()
    dest = os.path.join(DOWNLOAD_DIR, f"{safe_title}.mp4")

    if stream_url.endswith(".m3u8") or "m3u8" in stream_url:
        # Use yt-dlp for HLS streams
        if shutil.which("yt-dlp"):
            cmd = ["yt-dlp", "--no-skip-unavailable-fragments", "--fragment-retries", "infinite",
                   "-N", "16", "-o", dest]
            if referer:
                cmd.extend(["--referer", referer])
            cmd.append(stream_url)
        elif shutil.which("ffmpeg"):
            cmd = ["ffmpeg", "-loglevel", "error", "-stats"]
            if referer:
                cmd.extend(["-referer", referer])
            cmd.extend(["-i", stream_url, "-c", "copy", dest])
        else:
            console.print("[red]Need yt-dlp or ffmpeg for HLS downloads![/red]")
            return False
    else:
        # Use aria2c for direct downloads
        if shutil.which("aria2c"):
            cmd = ["aria2c", "--enable-rpc=false", "--check-certificate=false",
                   "--continue", "--summary-interval=0", "-x", "16", "-s", "16",
                   stream_url, f"--dir={DOWNLOAD_DIR}", f"-o={safe_title}.mp4",
                   "--download-result=hide"]
            if referer:
                cmd.extend([f"--referer={referer}"])
        elif shutil.which("yt-dlp"):
            cmd = ["yt-dlp", "-o", dest, stream_url]
        else:
            # Fallback: Python download
            console.print("[yellow]No download tool found, using Python (slow)...[/yellow]")
            try:
                headers = {"User-Agent": AGENT}
                if referer:
                    headers["Referer"] = referer
                r = requests.get(stream_url, headers=headers, stream=True, timeout=60)
                with open(dest, 'wb') as f:
                    for chunk in r.iter_content(chunk_size=8192):
                        f.write(chunk)
                console.print(f"[green]✓ Downloaded: {dest}[/green]")
                return True
            except Exception as e:
                console.print(f"[red]Download failed: {e}[/red]")
                return False

    console.print(f"\n[bold cyan]⬇ Downloading:[/bold cyan] {title}")
    console.print(f"[dim]Saving to: {dest}[/dim]\n")
    try:
        subprocess.run(cmd)
        console.print(f"[bold green]✓ Downloaded: {dest}[/bold green]")
        return True
    except FileNotFoundError:
        console.print("[red]Download tool not found![/red]")
        return False


def next_episode_countdown(query):
    """Show next episode countdown from animeschedule.net (from ani-cli)."""
    try:
        search_url = f"https://animeschedule.net/api/v3/anime?q={urllib.parse.quote(query)}"
        headers = {"User-Agent": AGENT}
        resp = requests.get(search_url, headers=headers, timeout=10)
        results = resp.json()
        if not results:
            console.print("[yellow]No schedule data found![/yellow]")
            return

        from datetime import datetime
        found = False
        for anime in results[:5]:
            route = anime.get("route", "")
            if not route:
                continue
            page = requests.get(f"https://animeschedule.net/anime/{route}", headers=headers, timeout=10)
            html = page.text

            eng_match = re.search(r'english-title">([^<]*)<', html)
            jpn_match = re.search(r'main-title"[^>]*>([^<]*)<', html)
            raw_match = re.search(r'countdown-time-raw"\s+datetime="([^"]*)"', html)
            sub_match = re.search(r'countdown-time"\s+datetime="([^"]*)"', html)

            eng = eng_match.group(1) if eng_match else "Unknown"
            jpn = jpn_match.group(1) if jpn_match else ""

            table = Table(title=f"[bold cyan]{eng}[/bold cyan]", box=box.ROUNDED, border_style="magenta")
            table.add_column("Info", style="bold white")
            table.add_column("Value", style="green")

            if jpn:
                table.add_row("Japanese Title", jpn)

            if raw_match:
                table.add_row("Next Raw Release", raw_match.group(1))
            if sub_match:
                table.add_row("Next Sub Release", sub_match.group(1))

            status = "Ongoing" if raw_match else "Finished"
            color = "yellow" if raw_match else "green"
            table.add_row("Status", f"[{color}]{status}[/{color}]")

            console.print(table)
            console.print()
            found = True

        if not found:
            console.print("[yellow]No schedule information found.[/yellow]")
    except Exception as e:
        console.print(f"[red]Schedule lookup failed: {e}[/red]")


def play_with_mpv(stream_url, title, referer=None, subs=None):
    """Play a stream URL with mpv."""
    cmd = ["mpv"]
    cmd.extend(["--tls-verify=no"])
    cmd.extend([f"--force-media-title={title}"])
    
    # Ultra-fast caching for instant timeline seeking
    cmd.extend([
        "--cache=yes",
        "--demuxer-max-bytes=1000M",
        "--demuxer-max-back-bytes=500M",
    ])
    
    cmd.extend([
        "--profile=gpu-hq",               # Highest quality rendering
        "--scale=ewa_lanczossharp",       # High quality upscaling
        "--slang=eng,en,en-US",           # Default subtitles to English
        "--alang=jpn,jp,eng,en",          # Default audio to Japanese, then English
        "--osd-font=Inter",               # Better UI font
        "--osd-font-size=40",             # Larger OSD
        "--script-opts=osc-layout=box"    # Modern box layout
    ])
    if referer:
        cmd.extend([f"--referrer={referer}"])
        
    if subs:
        for sub_url in subs:
            cmd.extend([f"--sub-file={sub_url}"])
            
    cmd.append(stream_url)

    console.print(f"\n[bold green]▶ Playing:[/bold green] {title}")
    console.print(f"[dim]Stream: {stream_url[:80]}...[/dim]\n")

    try:
        subprocess.run(cmd)
    except FileNotFoundError:
        console.print("[red]mpv not found! Install mpv: sudo apt install mpv[/red]")
    except KeyboardInterrupt:
        pass


def play_with_vlc(stream_url, title, referer=None, subs=None):
    """Play a stream URL with vlc."""
    cmd = ["vlc", "--play-and-exit"]
    if referer:
        cmd.extend([f"--http-referrer={referer}"])
    if subs:
        for sub_url in subs:
            cmd.extend([f"--sub-file={sub_url}"])
    cmd.extend([f"--meta-title={title}"])
    cmd.append(stream_url)

    console.print(f"\n[bold green]▶ Playing:[/bold green] {title}")
    try:
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except FileNotFoundError:
        console.print("[red]VLC not found![/red]")


def play_with_syncplay(stream_url, title, referer=None, subs=None):
    """Play a stream URL with syncplay."""
    cmd = ["syncplay", stream_url, "--", f"--force-media-title={title}"]
    if referer:
        cmd.append(f"--http-header-fields=Referer: {referer}")
    if subs:
        for sub_url in subs:
            cmd.append(f"--sub-file={sub_url}")

    console.print(f"\n[bold green]▶ Syncplaying:[/bold green] {title}")
    try:
        subprocess.run(cmd)
    except FileNotFoundError:
        console.print("[red]syncplay not found![/red]")
    except KeyboardInterrupt:
        pass


# --- History ---
def load_history():
    HIST_DIR.mkdir(parents=True, exist_ok=True)
    if HIST_FILE.exists():
        try:
            return json.loads(HIST_FILE.read_text())
        except:
            pass
    return []


def save_history(history):
    HIST_DIR.mkdir(parents=True, exist_ok=True)
    HIST_FILE.write_text(json.dumps(history, indent=2))


def add_to_history(show_id, name, episode, mode):
    history = load_history()
    # Update existing or add new
    for entry in history:
        if entry["id"] == show_id:
            entry["episode"] = episode
            entry["name"] = name
            save_history(history)
            return
    history.append({"id": show_id, "name": name, "episode": episode, "mode": mode})
    if len(history) > 50:
        history = history[-50:]
    save_history(history)


# --- UI ---
def show_banner():
    banner = """
[bold magenta]
    ╔══════════════════════════════════════════╗
    ║     🌸  ANIME-CLI  🌸                   ║
    ║     Stream Anime in Terminal - No Ads    ║
    ╚══════════════════════════════════════════╝
[/bold magenta]"""
    console.print(banner)


def display_results(results):
    table = Table(
        title="[bold cyan]Search Results[/bold cyan]",
        box=box.ROUNDED,
        border_style="bright_blue",
        show_lines=True
    )
    table.add_column("#", style="bold yellow", width=4)
    table.add_column("Title", style="bold white", min_width=30)
    table.add_column("Episodes", style="green", justify="center", width=10)

    for i, r in enumerate(results, 1):
        table.add_row(str(i), r["name"], str(r["episodes"]))

    console.print(table)


def display_history(history):
    table = Table(
        title="[bold cyan]Watch History[/bold cyan]",
        box=box.ROUNDED, border_style="bright_blue"
    )
    table.add_column("#", style="bold yellow", width=4)
    table.add_column("Title", style="bold white")
    table.add_column("Last Ep", style="green", justify="center")
    table.add_column("Mode", style="cyan", justify="center")

    for i, h in enumerate(history, 1):
        table.add_row(str(i), h["name"], str(h["episode"]), h.get("mode", "sub"))

    console.print(table)


def search_torrents_auto(query, episode="", mode="sub"):
    """Fallback: Search nyaa.si and animetosho for a single episode torrent."""
    ep_padded = f"{int(episode):02d}" if episode.isdigit() else episode
    
    parsed_items = []
    
    # 1. Search Nyaa.si
    try:
        # If dub, try to append "dub" to search for better results
        search_query = f"{query} dub" if mode == "dub" else query
        search_term = f'"{search_query}" "{ep_padded}"'
        url = f"https://nyaa.si/?page=rss&q={urllib.parse.quote(search_term)}&c=1_2&f=0"
        r = requests.get(url, timeout=5)
        root = ET.fromstring(r.text)
        items = root.findall('.//item')
        
        if not items:
            search_term = f"{search_query} {ep_padded}"
            url = f"https://nyaa.si/?page=rss&q={urllib.parse.quote(search_term)}&c=1_2&f=0"
            r = requests.get(url, timeout=5)
            root = ET.fromstring(r.text)
            items = root.findall('.//item')
            
        for item in items:
            title = item.find('title').text
            link = item.find('link').text
            size_str = item.find('{https://nyaa.si/xmlns/nyaa}size').text
            seeders = item.find('{https://nyaa.si/xmlns/nyaa}seeders').text
            parsed_items.append({
                "title": title, "link": link, "source": "Nyaa",
                "size": size_str, "seeders": int(seeders) if seeders else 0
            })
    except Exception:
        pass

    # 2. Search AnimeTosho if Nyaa didn't find much
    if len(parsed_items) < 5:
        try:
            search_term = f"{query} {ep_padded}"
            url = f"https://feed.animetosho.org/rss2?q={urllib.parse.quote(search_term)}"
            r = session.get(url, timeout=5)
            root = ET.fromstring(r.text)
            for item in root.findall('.//item'):
                title = item.find('title').text
                enclosure = item.find('enclosure')
                if enclosure is None:
                    continue
                link = enclosure.get('url')
                size_str = "Unknown"
                bytes_size = int(enclosure.get('length', 0))
                if bytes_size > 1024**3:
                    size_str = f"{bytes_size / (1024**3):.1f} GiB"
                else:
                    size_str = f"{bytes_size / (1024**2):.1f} MiB"
                parsed_items.append({
                    "title": title, "link": link, "source": "AnimeTosho",
                    "size": size_str, "seeders": 5 # Assumed alive
                })
        except Exception:
            pass
    # Sort by most seeded
    parsed_items.sort(key=lambda x: x['seeders'], reverse=True)
        
    best_batch = None
    
    for item in parsed_items:
        if item['seeders'] < 1:
            continue
            
        title = item['title']
        is_batch = False
        
        # Check if it's a batch
        if re.search(r'\b(batch|box|movies?|season|complete|episodes)\b', title, re.IGNORECASE) or \
           re.search(r'\d{2,3}\s*-\s*\d{2,3}', title) or \
           ("GiB" in item['size'] and float(item['size'].replace(" GiB", "")) > 2.0):
            is_batch = True
            
        if is_batch:
            if not best_batch:
                best_batch = item
            continue
        
        # Found the best single episode with active seeders
        return item
        
    # If no single episodes are seeded, return the best batch
    return best_batch
def play_with_torrent(torrent_url, player="mpv", mode="sub"):
    """Stream a torrent using peerflix/webtorrent."""
    player_arg = "--mpv" if player == "mpv" else "--vlc"
    
    # Premium Quality and UI Flags for MPV
    audio_lang = "eng,en,jpn" if mode == "dub" else "jpn,eng"
    mpv_flags = [
        "--profile=gpu-hq", "--scale=ewa_lanczossharp", 
        "--slang=eng,en", f"--alang={audio_lang}", 
        "--osd-font=Inter", "--osd-font-size=40", 
        "--script-opts=osc-layout=box"
    ]
    
    cmd = ["npx", "-y", "peerflix", torrent_url, player_arg, "--remove"]
    if player == "mpv":
        cmd.extend(["--"] + mpv_flags)
    
    try:
        subprocess.run(cmd)
    except FileNotFoundError:
        console.print("[red]Failed to run npx. Please ensure Node.js is installed.[/red]")


def parse_episode_range(ep_input, ep_list):
    """Parse episode range like '5-10' or '5 6 7' (from ani-cli)."""
    ep_input = ep_input.strip()
    # Handle range notation: 5-10
    range_match = re.match(r'^(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)$', ep_input)
    if range_match:
        start, end = range_match.group(1), range_match.group(2)
        # Handle -1 meaning last
        if end == "-1":
            end = ep_list[-1]
        if start == "-1":
            start = ep_list[-1]
        collecting = False
        result = []
        for ep in ep_list:
            if ep == start:
                collecting = True
            if collecting:
                result.append(ep)
            if ep == end:
                break
        return result if result else [ep_input]
    # Handle space-separated: "5 6 7"
    parts = ep_input.split()
    if len(parts) > 1 and all(p in ep_list for p in parts):
        return parts
    # Single episode
    return [ep_input]


def main():
    show_banner()

    # Check for mpv/vlc
    player = "mpv"
    for p in ["mpv", "vlc"]:
        if subprocess.run(["which", p], capture_output=True).returncode == 0:
            player = p
            break
    else:
        console.print("[red]Neither mpv nor vlc found! Install one first.[/red]")
        sys.exit(1)

    mode = "sub"  # sub or dub
    quality = DEFAULT_QUALITY
    download_mode = False
    next_ep_mode = False

    # Parse CLI args
    query = ""
    args = sys.argv[1:]
    i = 0
    continue_watching = False
    episode_arg = None
    while i < len(args):
        if args[i] in ("-h", "--help"):
            console.print(Panel(f"""[cyan]Usage:[/cyan] anime-cli [options] [search query]

[yellow]Options:[/yellow]
  -c, --continue       Continue from history
  -d, --download       Download instead of playing
  -D, --delete         Delete watch history
  --dub                Watch dubbed version
  -e, --episode RANGE  Episode number or range (e.g. 5, 5-10, "5 6 7")
  -q, --quality Q      Quality: best, worst, 720p, 1080p (default: {DEFAULT_QUALITY})
  -v, --vlc            Use VLC player
  -N, --nextep         Show next episode countdown
  -S, --syncplay       Watch with friends using Syncplay
  -V, --version        Show version
  -h, --help           Show this help

[green]Examples:[/green]
  anime-cli naruto
  anime-cli -q 720p banana fish
  anime-cli -d -e 2 cyberpunk edgerunners
  anime-cli --dub blue lock -e 5-10
  anime-cli -N one piece
  anime-cli -S spy x family""", title="🌸 anime-cli Help", border_style="magenta"))
            sys.exit(0)
        elif args[i] in ("-V", "--version"):
            console.print(f"[bold magenta]anime-cli[/bold magenta] v{VERSION}")
            sys.exit(0)
        elif args[i] in ("-c", "--continue"):
            continue_watching = True
        elif args[i] in ("-d", "--download"):
            download_mode = True
        elif args[i] in ("-D", "--delete"):
            if HIST_FILE.exists():
                HIST_FILE.unlink()
                console.print("[green]✓ History deleted![/green]")
            else:
                console.print("[yellow]No history to delete.[/yellow]")
            sys.exit(0)
        elif args[i] == "--dub":
            mode = "dub"
        elif args[i] in ("-e", "--episode", "-r", "--range"):
            if i + 1 < len(args):
                episode_arg = args[i + 1]
                i += 1
        elif args[i] in ("-q", "--quality"):
            if i + 1 < len(args):
                quality = args[i + 1]
                i += 1
        elif args[i] in ("-v", "--vlc"):
            player = "vlc"
        elif args[i] in ("-S", "--syncplay"):
            player = "syncplay"
        elif args[i] in ("-N", "--nextep"):
            next_ep_mode = True
        else:
            query += " " + args[i]
        i += 1
    query = query.strip()

    # Next episode countdown mode
    if next_ep_mode:
        if not query:
            try:
                query = Prompt.ask("[bold cyan]🔍 Anime name for schedule[/bold cyan]")
            except (KeyboardInterrupt, EOFError):
                sys.exit(0)
        with console.status("[cyan]Looking up schedule...[/cyan]"):
            next_episode_countdown(query)
        sys.exit(0)

    # Continue from history
    if continue_watching:
        history = load_history()
        if not history:
            console.print("[yellow]No watch history found![/yellow]")
            sys.exit(0)
        display_history(history)
        try:
            choice = IntPrompt.ask("[cyan]Select anime[/cyan]", default=1)
            if choice < 1 or choice > len(history):
                console.print("[red]Invalid choice[/red]")
                sys.exit(1)
        except (KeyboardInterrupt, EOFError):
            sys.exit(0)

        entry = history[choice - 1]
        show_id = entry["id"]
        show_name = entry["name"]
        mode = entry.get("mode", "sub")

        with console.status("[cyan]Fetching episodes...[/cyan]"):
            ep_list = get_episode_list(show_id, mode)

        if not ep_list:
            console.print("[red]No episodes found![/red]")
            sys.exit(1)

        # Find next episode
        last_ep = str(entry["episode"])
        try:
            idx = ep_list.index(last_ep)
            next_ep = ep_list[idx + 1] if idx + 1 < len(ep_list) else ep_list[idx]
        except ValueError:
            next_ep = ep_list[0]

        ep_no = next_ep
        console.print(f"[green]Continuing {show_name} from episode {ep_no}[/green]")

    else:
        # Search mode
        if not query:
            try:
                query = Prompt.ask("[bold cyan]🔍 Search anime[/bold cyan]")
            except (KeyboardInterrupt, EOFError):
                sys.exit(0)

        if not query.strip():
            console.print("[red]Empty search query[/red]")
            sys.exit(1)

        with console.status("[cyan]Searching...[/cyan]"):
            results = search_anime(query, mode)

        if not results:
            console.print("[red]No results found![/red]")
            sys.exit(1)

        display_results(results)

        try:
            choice = IntPrompt.ask("[cyan]Select anime[/cyan]", default=1)
            if choice < 1 or choice > len(results):
                console.print("[red]Invalid choice[/red]")
                sys.exit(1)
        except (KeyboardInterrupt, EOFError):
            sys.exit(0)

        selected = results[choice - 1]
        show_id = selected["id"]
        show_name = selected["name"]

        with console.status("[cyan]Fetching episodes...[/cyan]"):
            ep_list = get_episode_list(show_id, mode)

        if not ep_list:
            console.print("[red]No episodes available![/red]")
            sys.exit(1)

        # Show episodes
        console.print(f"\n[bold green]{show_name}[/bold green] - [cyan]{len(ep_list)} episodes[/cyan]")
        ep_display = ", ".join(ep_list[:20])
        if len(ep_list) > 20:
            ep_display += f" ... {ep_list[-1]}"
        console.print(f"[dim]Episodes: {ep_display}[/dim]")

        if episode_arg:
            ep_no = episode_arg.strip()
        else:
            try:
                ep_input = Prompt.ask("[cyan]Episode number (or range e.g. 5-10)[/cyan]", default=ep_list[0])
            except (KeyboardInterrupt, EOFError):
                sys.exit(0)
            ep_no = ep_input.strip()

    # Parse episode range
    episodes_to_play = parse_episode_range(ep_no, ep_list)

    # For ranges, play them sequentially
    if len(episodes_to_play) > 1:
        console.print(f"\n[bold magenta]▶ Playing episodes {episodes_to_play[0]}-{episodes_to_play[-1]} ({len(episodes_to_play)} episodes)[/bold magenta]\n")
        for range_ep in episodes_to_play:
            if range_ep not in ep_list:
                console.print(f"[yellow]Skipping episode {range_ep} (not available)[/yellow]")
                continue
            ep_no = range_ep
            console.print(f"\n[bold cyan]━━━ Episode {ep_no} ━━━[/bold cyan]")
            _play_single_episode(show_id, show_name, ep_no, ep_list, mode, player, quality, download_mode)
            add_to_history(show_id, show_name, ep_no, mode)
        if download_mode:
            console.print(f"\n[bold green]✓ All {len(episodes_to_play)} episodes downloaded![/bold green]")
        else:
            console.print(f"\n[bold green]✓ Finished playing {len(episodes_to_play)} episodes![/bold green]")
        return

    # Single episode - validate
    ep_no = episodes_to_play[0]
    if ep_no not in ep_list:
        console.print(f"[red]Episode {ep_no} not available[/red]")
        sys.exit(1)

    # --- Playback loop ---
    while True:
        _play_single_episode(show_id, show_name, ep_no, ep_list, mode, player, quality, download_mode)
        add_to_history(show_id, show_name, ep_no, mode)

        if download_mode:
            console.print("[dim]Download complete for this episode.[/dim]")

        # After playback menu
        console.print(f"\n[bold cyan]Finished: Episode {ep_no} of {show_name}[/bold cyan]")
        menu = Table(box=box.SIMPLE, show_header=False, border_style="dim")
        menu.add_row("[1]", "[green]Next episode[/green]")
        menu.add_row("[2]", "[yellow]Replay[/yellow]")
        menu.add_row("[3]", "[blue]Previous episode[/blue]")
        menu.add_row("[4]", "[magenta]Select episode[/magenta]")
        menu.add_row("[5]", "[cyan]Change quality[/cyan] " + f"[dim](current: {quality})[/dim]")
        menu.add_row("[6]", "[white]Change language[/white] " + f"[dim](current: {mode})[/dim]")
        menu.add_row("[7]", "[red]Quit[/red]")
        console.print(menu)

        try:
            action = Prompt.ask("[cyan]Choice[/cyan]", default="1")
        except (KeyboardInterrupt, EOFError):
            break

        if action == "1":
            try:
                idx = ep_list.index(ep_no)
                if idx + 1 < len(ep_list):
                    ep_no = ep_list[idx + 1]
                else:
                    console.print("[yellow]No more episodes![/yellow]")
                    break
            except ValueError:
                break
        elif action == "2":
            pass  # replay same episode
        elif action == "3":
            try:
                idx = ep_list.index(ep_no)
                if idx > 0:
                    ep_no = ep_list[idx - 1]
                else:
                    console.print("[yellow]Already at first episode![/yellow]")
            except ValueError:
                break
        elif action == "4":
            ep_display = ", ".join(ep_list[:20])
            if len(ep_list) > 20:
                ep_display += f" ... {ep_list[-1]}"
            console.print(f"[dim]Episodes: {ep_display}[/dim]")
            try:
                ep_no = Prompt.ask("[cyan]Episode number[/cyan]")
                if ep_no not in ep_list:
                    console.print("[red]Invalid episode[/red]")
                    break
            except (KeyboardInterrupt, EOFError):
                break
        elif action == "5":
            try:
                quality = Prompt.ask("[cyan]Quality[/cyan] (best/worst/720p/1080p)", default=quality)
                console.print(f"[green]Quality set to: {quality}[/green]")
            except (KeyboardInterrupt, EOFError):
                break
        elif action == "6":
            try:
                new_mode = Prompt.ask("[cyan]Language[/cyan] (sub/dub)", default="dub" if mode == "sub" else "sub").strip().lower()
                if new_mode in ["sub", "dub"]:
                    mode = new_mode
                    console.print(f"[green]Language switched to: {mode}[/green]")
                else:
                    console.print("[red]Invalid language mode. Keep 'sub' or 'dub'.[/red]")
            except (KeyboardInterrupt, EOFError):
                break
        else:
            console.print("[green]Bye! 🌸[/green]")
            break


def _play_single_episode(show_id, show_name, ep_no, ep_list, mode, player, quality, download_mode):
    """Play or download a single episode."""
    with console.status(f"[cyan]Fetching sources for episode {ep_no}...[/cyan]"):
        sources = get_episode_sources(show_id, ep_no, mode)

    stream = None
    if not sources:
        with console.status("[cyan]Finding best alternative release (Nyaa/AnimeTosho)...[/cyan]"):
            torrent_result = search_torrents_auto(show_name, ep_no, mode)

        if torrent_result:
            # Beautiful UI for Torrent Stream
            panel_text = f"[bold white]Title:[/bold white] [green]{torrent_result['title']}[/green]\n"
            panel_text += f"[bold white]Size:[/bold white] [cyan]{torrent_result['size']}[/cyan]\n"
            panel_text += f"[bold white]Source:[/bold white] [blue]{torrent_result['source']}[/blue]\n"

            is_batch = "GiB" in torrent_result['size'] and float(torrent_result['size'].replace(" GiB", "")) > 2.0
            if is_batch:
                panel_text += "\n[bold red]⚠️  Batch Release Detected[/bold red]\n[dim]Please select the episode from the interactive menu below.[/dim]"

            panel_text += "\n\n[dim italic]Files will be automatically deleted after playback.[/dim italic]"

            console.print(Panel(panel_text, title="🌸 [bold magenta]Auto-Selected Stream[/bold magenta]", border_style="magenta", expand=False))

            play_with_torrent(torrent_result["link"], player, mode)
            stream = {"torrent": True}
        else:
            console.print(Panel("[red]No sources found for this episode on HTTP or Alternatives![/red]", title="Error", border_style="red"))
    else:
        # Parallel provider fetching (ani-cli style)
        with console.status("[cyan]Extracting streams from all providers (parallel)...[/cyan]"):
            all_streams = fetch_all_streams_parallel(sources, quality)

        if all_streams:
            # Pick the best quality from all resolved streams
            stream = select_quality(all_streams, quality)
        else:
            # Fallback: sequential
            with console.status("[cyan]Trying sources sequentially...[/cyan]"):
                for src in sources:
                    stream = extract_stream_url(src, quality)
                    if stream:
                        break

        if not stream:
            console.print("[red]Could not extract a working stream URL![/red]")
        else:
            title = f"{show_name} - Episode {ep_no}"
            if download_mode:
                download_episode(stream["url"], title, stream.get("referer"))
            elif player == "vlc":
                play_with_vlc(stream["url"], title, stream.get("referer"), stream.get("subs"))
            elif player == "syncplay":
                play_with_syncplay(stream["url"], title, stream.get("referer"), stream.get("subs"))
            else:
                play_with_mpv(stream["url"], title, stream.get("referer"), stream.get("subs"))

    if not stream:
        console.print("[yellow]Could not play the episode.[/yellow]")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        console.print("\n[green]Bye! 🌸[/green]")

