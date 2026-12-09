import os
import shutil
import urllib.request

SOURCE_URL = "https://raw.githubusercontent.com/Dimonovich/TV/Dimonovich/FREE/TV"
STREAMS_DIR = "streams"
ALL_PLAYLIST = "all.m3u8"
PAGES_BASE_URL = "https://bunkajon000-gif.github.io/bunka-tv-m3u"

# Muayyan kanal raqamlarini qo'lda o'zgarmas oqimga bog'lash
OVERRIDE_STREAMS = {
    1370: {
        "extinf": "#EXTINF:-1,Milliy TV HD",
        "url": "https://iptv.itv.uz/hls/live/t/_SGyyxcQ3Fx775iscSE5-A/e/1796846488/1014/index.m3u8?ip=2.59.161.252",
    }
}


def parse_m3u(content: str) -> list[dict]:
    channels = []
    current_extinf = None

    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#EXTINF:"):
            current_extinf = line
        elif line.startswith("http://") or line.startswith("https://"):
            if current_extinf:
                channels.append({"extinf": current_extinf, "url": line})
                current_extinf = None

    return channels


def main() -> None:
    req = urllib.request.Request(
        SOURCE_URL,
        headers={"User-Agent": "VLC/3.0.20"},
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
        extinf = ch["extinf"]
        stream_url = ch["url"]

        if idx in OVERRIDE_STREAMS:
            extinf = OVERRIDE_STREAMS[idx]["extinf"]
            stream_url = OVERRIDE_STREAMS[idx]["url"]

        filename = f"{idx}.m3u8"
        filepath = os.path.join(STREAMS_DIR, filename)

        with open(filepath, "w", encoding="utf-8") as f:
            f.write(f"#EXTM3U\n{extinf}\n{stream_url}\n")

        all_lines.append(extinf)
        all_lines.append(f"{PAGES_BASE_URL}/{STREAMS_DIR}/{filename}")

    with open(ALL_PLAYLIST, "w", encoding="utf-8") as f:
        f.write("\n".join(all_lines) + "\n")

    print(f"Yangilandi: {len(channels)} ta kanal.")


if __name__ == "__main__":
    main()
