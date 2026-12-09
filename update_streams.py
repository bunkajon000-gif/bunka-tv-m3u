import os
import shutil
import urllib.request

SOURCE_URL = "https://raw.githubusercontent.com/Dimonovich/TV/Dimonovich/FREE/TV"
OUT_DIR = "streams"


def fetch_text(url: str) -> str:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0"}
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def parse_m3u(text: str) -> list[dict]:
    channels = []
    current_name = None

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#EXTINF:"):
            parts = line.split(",", 1)
            current_name = parts[1].strip() if len(parts) > 1 else "Channel"
        elif not line.startswith("#"):
            if current_name:
                channels.append({
                    "name": current_name,
                    "url": line,
                })
                current_name = None

    return channels


def main() -> None:
    raw_text = fetch_text(SOURCE_URL)
    channels = parse_m3u(raw_text)

    if os.path.exists(OUT_DIR):
        shutil.rmtree(OUT_DIR)
    os.makedirs(OUT_DIR, exist_ok=True)

    all_lines = ["#EXTM3U"]

    for idx, ch in enumerate(channels, start=1):
        stream_url = ch["url"]
        name = ch["name"]

        # Har bir kanal uchun alohida .m3u8 fayl (masalan: streams/1.m3u8)
        per_channel_path = os.path.join(OUT_DIR, f"{idx}.m3u8")
        content = f"#EXTM3U\n#EXTINF:-1,{name}\n{stream_url}\n"
        with open(per_channel_path, "w", encoding="utf-8") as f:
            f.write(content)

        all_lines.append(f"#EXTINF:-1,{idx}. {name}")
        all_lines.append(stream_url)

    with open("all.m3u8", "w", encoding="utf-8") as f:
        f.write("\n".join(all_lines) + "\n")

    print(f"Yangilandi: {len(channels)} ta kanal")


if __name__ == "__main__":
    main()
