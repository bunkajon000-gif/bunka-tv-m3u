import os
import re
import shutil
import urllib.request

SOURCE_URL = "https://raw.githubusercontent.com/Dimonovich/TV/Dimonovich/FREE/TV"
STREAMS_DIR = "streams"
ALL_PLAYLIST = "all.m3u8"


def sanitize_filename(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|]+', "", name).strip()
    return cleaned[:60] if cleaned else "channel"


def parse_m3u(content: str) -> list[dict]:
    channels = []
    current_name = None
    current_extinf = "#EXTINF:-1,Kanal"

    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#EXTINF:"):
            current_extinf = line
            parts = line.split(",", 1)
            current_name = parts[1].strip() if len(parts) > 1 else "Noma'lum kanal"
        elif line.startswith("http://") or line.startswith("https://"):
            if current_name:
                channels.append({
                    "extinf": current_extinf,
                    "name": current_name,
                    "url": line,
                })
                current_name = None
                current_extinf = "#EXTINF:-1,Kanal"

    return channels


def main() -> None:
    req = urllib.request.Request(
        SOURCE_URL,
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) VLC/3.0.20"},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        raw_content = resp.read().decode("utf-8", errors="ignore")

    channels = parse_m3u(raw_content)
    if not channels:
        raise RuntimeError("Manba playlistidan kanallar o'qilmadi.")

    if os.path.exists(STREAMS_DIR):
        shutil.rmtree(STREAMS_DIR)
    os.makedirs(STREAMS_DIR, exist_ok=True)

    all_lines = ["#EXTM3U"]

    for idx, ch in enumerate(channels, start=1):
        stream_filename = f"{idx}.m3u8"
        stream_path = os.path.join(STREAMS_DIR, stream_filename)

        single_m3u = (
            "#EXTM3U\n"
            f"{ch['extinf']}\n"
            f"{ch['url']}\n"
        )
        with open(stream_path, "w", encoding="utf-8") as f:
            f.write(single_m3u)

        all_lines.append(ch["extinf"])
        all_lines.append(f"https://bunkajon000-gif.github.io/bunka-tv-m3u/streams/{stream_filename}")

    with open(ALL_PLAYLIST, "w", encoding="utf-8") as f:
        f.write("\n".join(all_lines) + "\n")

    print(f"Yangilandi: {len(channels)} ta kanal.")


if __name__ == "__main__":
    main()
