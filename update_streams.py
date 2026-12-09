import os
import shutil
import urllib.request

SOURCE_URL = "https://raw.githubusercontent.com/Dimonovich/TV/Dimonovich/FREE/TV"
STREAMS_DIR = "streams"
WATCH_DIR = "watch"
ALL_PLAYLIST = "all.m3u8"
BASE_URL = "https://bunkajon000-gif.github.io/bunka-tv-m3u"

HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="uz">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{name} — Jonli Efir</title>
  <script src="https://cdn.jsdelivr.net/npm/hls.js@latest"></script>
  <style>
    body {{ margin: 0; background: #000; color: #fff; font-family: sans-serif; display: flex; flex-direction: column; align-items: center; justify-content: center; height: 100vh; }}
    video {{ width: 100%; max-width: 960px; max-height: 85vh; background: #000; }}
    .info {{ margin-top: 12px; font-size: 14px; color: #aaa; text-align: center; padding: 0 15px; }}
    .title {{ position: absolute; top: 15px; left: 20px; font-size: 18px; font-weight: bold; text-shadow: 1px 1px 4px #000; }}
  </style>
</head>
<body>
  <div class="title">📺 {name}</div>
  <video id="video" controls autoplay playsinline></video>
  <div class="info" id="status">Efir yuklanmoqda...</div>

  <script>
    const video = document.getElementById('video');
    const status = document.getElementById('status');
    const streamUrl = "{stream_url}";

    if (video.canPlayType('application/vnd.apple.mpegurl')) {{
      video.src = streamUrl;
      video.play().then(() => status.style.display = 'none').catch(() => {{}});
    }} else if (Hls.isSupported()) {{
      const hls = new Hls();
      hls.loadSource(streamUrl);
      hls.attachMedia(video);
      hls.on(Hls.Events.MANIFEST_PARSED, function() {{
        status.style.display = 'none';
        video.play().catch(() => {{}});
      }});
      hls.on(Hls.Events.ERROR, function(event, data) {{
        if (data.fatal) {{
          status.innerHTML = "⚠️ Bu kanalni brauzer blokladi (CORS/HTTP). Uni VLC yoki IPTV pleerda oching:<br><code>" + streamUrl + "</code>";
        }}
      }});
    }} else {{
      status.textContent = "Brauzeringiz ushbu video formatini qo'llab-quvvatlamaydi.";
    }}
  </script>
</body>
</html>
"""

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

    for folder in (STREAMS_DIR, WATCH_DIR):
        if os.path.exists(folder):
            shutil.rmtree(folder)
        os.makedirs(folder, exist_ok=True)

    all_lines = ["#EXTM3U"]

    for idx, ch in enumerate(channels, start=1):
        # 1. IPTV pleerlar uchun .m3u8 fayl
        m3u8_name = f"{idx}.m3u8"
        with open(os.path.join(STREAMS_DIR, m3u8_name), "w", encoding="utf-8") as f:
            f.write(f"#EXTM3U\n{ch['extinf']}\n{ch['url']}\n")

        # 2. Brauzerda bitta bosishda ochiladigan HTML pleer
        safe_name = ch["name"].replace('"', '"').replace('<', '<').replace('>', '>')
        html_content = HTML_TEMPLATE.format(name=safe_name, stream_url=ch["url"])
        with open(os.path.join(WATCH_DIR, f"{idx}.html"), "w", encoding="utf-8") as f:
            f.write(html_content)

        all_lines.append(ch["extinf"])
        all_lines.append(f"{BASE_URL}/{STREAMS_DIR}/{m3u8_name}")

    with open(ALL_PLAYLIST, "w", encoding="utf-8") as f:
        f.write("\n".join(all_lines) + "\n")

    print(f"Yangilandi: {len(channels)} ta kanal va veb-pleer sahifalari.")

if __name__ == "__main__":
    main()
