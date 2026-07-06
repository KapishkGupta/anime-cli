<div align="center">
  <h1>🌸 anime-cli</h1>
  <p><b>A highly optimized, blazingly fast, and beautiful terminal-based anime streaming client written in pure Python.</b></p>
  <p>Watch your favorite anime directly from the command line without any ads, captchas, or bloated web browsers.</p>
</div>

---

## ⚡ Why anime-cli over others?

> [!IMPORTANT]  
> **Zero `yt-dlp` Dependency for Streams:** We bypass obfuscated frontend embeds and query backend JSON APIs directly. When `yt-dlp` breaks on servers, we don't.

> [!TIP]  
> **Offline Instant Searching:** Instead of paginating through slow APIs on every search, we concurrently dump the entire 90-page catalog into a local cache JSON file in ~8 seconds. Future searches are instant.

> [!NOTE]  
> **Native Captions & 1GB Memory Caching:** We natively extract `.vtt` subtitles from backend endpoints and forcefully pipe them into MPV with a 1-Gigabyte RAM cache, making timeline seeking instantaneous.

> [!WARNING]  
> **Torrent Safety Net:** If a streaming server goes down, we silently query Nyaa/AnimeTosho and stream the episode directly to your player via torrent protocols.

<br>

## ✨ Features
* **Beautiful UI**: Built with `rich`—no clunky `fzf` or `dmenu` external menus required.
* **Watch with Friends**: Fully integrated [Syncplay](https://syncplay.pl/) (`-S`) support.
* **Next Episode Countdown**: Check exactly when the next episode drops (`-N`) using the Jikan/MyAnimeList API.
* **Download Mode**: Download episodes directly to your disk (`-d`).
* **Continue Watching**: History tracking so you can pick up exactly where you left off (`-c`).
* **Global Alias Integration**: Can be globally invoked from any directory as `animecli`.
* **Hot-Swappable Audio**: Swap seamlessly between English Dubs and Japanese Subs directly from the interactive playback loop menu.

<br>

---

## 🚀 Installation Guide

Choose your operating system below and follow the complete steps from start to finish. I've combined all the commands into a single block so you only have to copy and paste once!

<br>

<details>
<summary><b>🍎 macOS</b></summary>
<br>

**Open your Terminal and run these commands:**

```bash
# 1. Install dependencies via Homebrew
brew install mpv python git

# 2. Clone the repository and set up the environment
git clone https://github.com/yourusername/anime-cli.git
cd anime-cli
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# 3. Make it globally executable (so you can just type animecli anywhere)
mkdir -p ~/.local/bin
ln -sf "$(pwd)/anime" ~/.local/bin/animecli
```

</details>

<details>
<summary><b>🐧 Linux (Ubuntu / Debian / Arch)</b></summary>
<br>

**Open your terminal and run these commands:**

```bash
# 1. Install dependencies (Choose your package manager)
sudo apt update && sudo apt install mpv python3 python3-venv git   # Ubuntu/Debian
# sudo pacman -S mpv python git                                    # Arch Linux

# 2. Clone the repository and set up the environment
git clone https://github.com/yourusername/anime-cli.git
cd anime-cli
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# 3. Make it globally executable
mkdir -p ~/.local/bin
ln -sf "$(pwd)/anime" ~/.local/bin/animecli
```

</details>

<details>
<summary><b>🪟 Windows</b></summary>
<br>

1. **Download and install [Python 3.8+](https://www.python.org/downloads/).** *(Make sure to check "**Add Python to PATH**" during installation).*
2. **Install [Git for Windows](https://git-scm.com/download/win).**
3. **Download and extract [MPV for Windows](https://sourceforge.net/projects/mpv-player-windows/files/).** Add the extracted folder to your System PATH variables.

**Open PowerShell and run these commands:**

```powershell
# 1. Clone the repository and set up the environment
git clone https://github.com/yourusername/anime-cli.git
cd anime-cli
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

> [!TIP]  
> **To run globally:** Create a file named `animecli.bat` in a folder that is in your System PATH (like `C:\Windows\System32`), with this content:
> ```bat
> @echo off
> cd /d "C:\Path\To\Your\anime-cli"
> call venv\Scripts\activate.bat
> python anime-cli.py %*
> ```

</details>

<details>
<summary><b>📱 Android (Termux)</b></summary>
<br>

> [!WARNING]  
> Install [Termux](https://f-droid.org/en/packages/com.termux/) from **F-Droid**. Do not use the Google Play Store version as it is outdated.

**Open Termux and run these commands:**

```bash
# 1. Install dependencies
pkg update && pkg upgrade
pkg install mpv python git

# 2. Clone the repository and set up the environment
git clone https://github.com/yourusername/anime-cli.git
cd anime-cli
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# 3. Make it globally executable
mkdir -p ~/.local/bin
ln -sf "$(pwd)/anime" ~/.local/bin/animecli
```

</details>

<br>

---

## 🎮 Usage

You can run the script via the launcher (or globally via `animecli` if installed):

```bash
./anime <anime_name>
```

### Options
```text
  -c, --continue       Continue from history
  -d, --download       Download instead of playing
  -D, --delete         Delete watch history
  --dub                Watch dubbed version
  -e, --episode RANGE  Episode number or range (e.g. 5, 5-10, "5 6 7")
  -q, --quality Q      Quality: best, worst, 720p, 1080p (default: best)
  -v, --vlc            Use VLC player
  -N, --nextep         Show next episode countdown
  -S, --syncplay       Watch with friends using Syncplay
```

### Examples
```bash
# Standard Search
./anime naruto

# Force 720p playback
./anime -q 720p banana fish

# Download episode 2
./anime -d -e 2 cyberpunk edgerunners

# Watch dubbed episodes 5 through 10 consecutively 
./anime --dub blue lock -e 5-10

# View countdown schedule for next release
./anime -N one piece

# Launch via Syncplay to watch with friends
./anime -S spy x family
```

<br>

---

## ⌨️ Media Player Keybindings (MPV)

When the video opens in MPV, you can use these shortcuts:
- **`Space`**: Pause / Play
- **`Right/Left Arrow`**: Seek exactly 5 seconds (instantaneous thanks to memory caching)
- **`Up/Down Arrow`**: Seek exactly 1 minute
- **`J`**: Toggle Subtitles on/off
- **`#`**: Cycle through Audio Tracks
- **`F`**: Toggle Fullscreen
- **`Q`**: Quit the video and return to the `anime-cli` menu

<br>

## 🛠️ Architecture
- **Catalog Construction**: 20-worker `ThreadPoolExecutor` fetching paginated JSON.
- **Provider Aggregation**: Aggregates `megaplay.buzz` manifests, skipping browser obfuscation by directly pulling `.m3u8` payloads.
- **Data Persistence**: State variables (catalog, history) are strictly maintained in Linux standard paths (`~/.local/state/anime-cli/`).
