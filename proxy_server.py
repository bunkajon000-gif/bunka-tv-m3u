import asyncio
import base64
import logging
from urllib.parse import quote, unquote, urljoin
import aiohttp
from aiohttp import web

SOURCE_M3U_URL = "https://raw.githubusercontent.com/Dimonovich/TV/Dimonovich/FREE/TV"
LISTEN_HOST = "0.0.0.0"
LISTEN_PORT = 8080

# Agar tashqi domen yoki IP ishlatilsa, shuni yozing (masalan: "http://123.45.67.89:8080" yoki "https://proxy.bunkajon.uz")
# Bo'sh qolsa, so'rov kelgan manzildan avtomatik oladi
PUBLIC_BASE_URL = ""

REFRESH_INTERVAL = 900  # 15 daqiqa
USER_AGENT = "VLC/3.0.20 LibVLC/3.0.20"

# Yashirin (override) kanallar — foydalanuvchiga asl URL ko'rinmaydi
HIDDEN_STREAMS: dict[int, dict[str, str]] = {
    1370: {
        "name": "Milliy TV HD",
        "url": "https://iptv.itv.uz/hls/live/t/_SGyyxcQ3Fx775iscSE5-A/e/1796846488/1014/index.m3u8?ip=2.59.161.252",
    }
}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("tv_system")

CHANNELS: dict[int, dict[str, str]] = {}


def get_base_url(request: web.Request) -> str:
    if PUBLIC_BASE_URL.strip():
        return PUBLIC_BASE_URL.strip().rstrip("/")
    scheme = request.headers.get("X-Forwarded-Proto", request.scheme)
    host = request.headers.get("X-Forwarded-Host", request.host)
    return f"{scheme}://{host}".rstrip("/")


def encode_url(url: str) -> str:
    return base64.urlsafe_b64encode(url.encode("utf-8")).decode("ascii").rstrip("=")


def decode_url(token: str) -> str | None:
    if not token:
        return None
    padded = token + "=" * (-len(token) % 4)
    try:
        decoded = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8").strip()
        if decoded.startswith("http://") or decoded.startswith("https://"):
            return decoded
    except Exception:
        pass
    return None


def cors_headers() -> dict[str, str]:
    return {
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
        "Access-Control-Allow-Headers": "*",
        "Cache-Control": "no-store",
    }


def parse_m3u(text: str) -> dict[int, dict[str, str]]:
    result: dict[int, dict[str, str]] = {}
    current_name: str | None = None
    idx = 0

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#EXTINF:"):
            parts = line.split(",", 1)
            current_name = parts[1].strip() if len(parts) > 1 else f"Kanal {idx + 1}"
        elif line.startswith("http://") or line.startswith("https://"):
            if current_name is not None:
                idx += 1
                result[idx] = {"name": current_name, "url": line}
                current_name = None

    for ch_num, override in HIDDEN_STREAMS.items():
        result[ch_num] = {"name": override["name"], "url": override["url"]}

    return result


async def refresh_playlist() -> None:
    timeout = aiohttp.ClientTimeout(total=20)
    headers = {"User-Agent": USER_AGENT}
    async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
        async with session.get(SOURCE_M3U_URL) as resp:
            resp.raise_for_status()
            text = await resp.text(errors="ignore")

    parsed = parse_m3u(text)
    if not parsed:
        raise RuntimeError("Playlist bo'sh qaytdi.")

    CHANNELS.clear()
    CHANNELS.update(parsed)
    logger.info("Yuklangan kanallar: %d ta", len(CHANNELS))


async def background_updater(app: web.Application) -> None:
    while True:
        try:
            await refresh_playlist()
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.error("Yangilash xatosi: %s", exc)
        await asyncio.sleep(REFRESH_INTERVAL)


def rewrite_m3u8(content: str, source_url: str, proxy_base: str) -> str:
    lines: list[str] = []
    for raw_line in content.splitlines():
        s = raw_line.strip()
        if not s:
            lines.append(raw_line)
            continue

        if s.startswith("#") and 'URI="' in s:
            start = s.find('URI="') + 5
            end = s.find('"', start)
            if end > start:
                abs_uri = urljoin(source_url, s[start:end])
                proxied = f"{proxy_base}/segment?t={quote(encode_url(abs_uri))}"
                s = s[:start] + proxied + s[end:]
            lines.append(s)
            continue

        if s.startswith("#"):
            lines.append(raw_line)
            continue

        abs_seg = urljoin(source_url, s)
        lines.append(f"{proxy_base}/segment?t={quote(encode_url(abs_seg))}")

    return "\n".join(lines) + "\n"


async def handle_options(request: web.Request) -> web.Response:
    return web.Response(status=204, headers=cors_headers())


async def handle_health(request: web.Request) -> web.Response:
    return web.json_response({"status": "ok", "channels": len(CHANNELS)}, headers=cors_headers())


async def handle_watch_page(request: web.Request) -> web.Response:
    try:
        ch_num = int(request.match_info["num"])
    except ValueError:
        return web.Response(status=400, text="Noto'g'ri kanal raqami", headers=cors_headers())

    if not CHANNELS:
        try:
            await refresh_playlist()
        except Exception:
            pass

    ch = CHANNELS.get(ch_num)
    if not ch:
        return web.Response(status=404, text="Kanal topilmadi", headers=cors_headers())

    proxy_base = get_base_url(request)
    stream_url = f"{proxy_base}/stream/{ch_num}.m3u8"
    safe_title = ch["name"].replace("<", "<").replace(">", ">")

    html = f"""<!DOCTYPE html>
<html lang="uz">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{safe_title}</title>
  <script src="https://cdn.jsdelivr.net/npm/hls.js@latest"></script>
  <style>
    body {{ margin:0; background:#0b0b0b; color:#fff; font-family:Arial,sans-serif; display:flex; flex-direction:column; align-items:center; justify-content:center; min-height:100vh; }}
    h2 {{ margin:0 0 12px 0; font-size:18px; }}
    video {{ width:95%; max-width:960px; max-height:78vh; background:#000; border-radius:8px; }}
    #msg {{ margin-top:10px; font-size:14px; color:#bbb; text-align:center; padding:0 12px; }}
  </style>
</head>
<body>
  <h2>📺 {safe_title}</h2>
  <video id="video" controls autoplay playsinline></video>
  <div id="msg">Efir yuklanmoqda...</div>
  <script>
    const video = document.getElementById("video");
    const msg = document.getElementById("msg");
    const url = {stream_url!r};

    if (video.canPlayType("application/vnd.apple.mpegurl")) {{
      video.src = url;
      video.play().then(() => msg.style.display = "none").catch(() => {{}});
    }} else if (window.Hls && Hls.isSupported()) {{
      const hls = new Hls({{ enableWorker: true, lowLatencyMode: true }});
      hls.loadSource(url);
      hls.attachMedia(video);
      hls.on(Hls.Events.MANIFEST_PARSED, () => {{
        msg.style.display = "none";
        video.play().catch(() => {{}});
      }});
      hls.on(Hls.Events.ERROR, (_e, data) => {{
        if (data.fatal) {{
          msg.textContent = "Brauzerda ochilmadi. Havolani VLC yoki IPTV pleerda oching: " + url;
        }}
      }});
    }} else {{
      msg.textContent = "Brauzer HLS ni qo'llamaydi. Havolani VLC da oching: " + url;
    }}
  </script>
</body>
</html>"""
    return web.Response(text=html, content_type="text/html", headers=cors_headers())


async def handle_stream(request: web.Request) -> web.StreamResponse:
    try:
        ch_num = int(request.match_info["num"])
    except ValueError:
        return web.Response(status=400, text="Noto'g'ri kanal raqami", headers=cors_headers())

    if not CHANNELS:
        try:
            await refresh_playlist()
        except Exception as exc:
            logger.error("Birlamchi yuklash xatosi: %s", exc)
            return web.Response(status=503, text="Playlist mavjud emas", headers=cors_headers())

    ch = CHANNELS.get(ch_num)
    if not ch:
        return web.Response(status=404, text="Kanal topilmadi", headers=cors_headers())

    real_url = ch["url"]
    proxy_base = get_base_url(request)
    timeout = aiohttp.ClientTimeout(total=20)
    headers = {"User-Agent": USER_AGENT}

    try:
        async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
            async with session.get(real_url) as upstream:
                if upstream.status != 200:
                    return web.Response(status=502, text=f"Manba xatosi: {upstream.status}", headers=cors_headers())

                raw = await upstream.read()
                text = raw.decode("utf-8", errors="ignore")
                ctype = upstream.headers.get("Content-Type", "").lower()

                if "#EXTM3U" in text or "mpegurl" in ctype or real_url.lower().split("?")[0].endswith(".m3u8"):
                    rewritten = rewrite_m3u8(text, str(upstream.url), proxy_base)
                    return web.Response(
                        text=rewritten,
                        content_type="application/vnd.apple.mpegurl",
                        headers=cors_headers(),
                    )

                resp_headers = cors_headers()
                resp_headers["Content-Type"] = upstream.headers.get("Content-Type", "video/mp2t")
                return web.Response(body=raw, headers=resp_headers)
    except asyncio.TimeoutError:
        return web.Response(status=504, text="Oqim vaqti tugadi", headers=cors_headers())
    except Exception as exc:
        logger.warning("Stream #%d xatosi: %s", ch_num, exc)
        return web.Response(status=502, text="Oqimga ulanib bo'lmadi", headers=cors_headers())


async def handle_segment(request: web.Request) -> web.StreamResponse:
    target = decode_url(request.query.get("t", "").strip())
    if not target:
        raw_u = unquote(request.query.get("url", "").strip())
        if raw_u.startswith("http://") or raw_u.startswith("https://"):
            target = raw_u

    if not target:
        return web.Response(status=400, text="Noto'g'ri segment", headers=cors_headers())

    proxy_base = get_base_url(request)
    timeout = aiohttp.ClientTimeout(total=20)
    headers = {"User-Agent": USER_AGENT}

    try:
        async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
            async with session.get(target) as upstream:
                if upstream.status != 200:
                    return web.Response(status=502, text=f"Segment xatosi: {upstream.status}", headers=cors_headers())

                raw = await upstream.read()
                text = raw.decode("utf-8", errors="ignore")
                ctype = upstream.headers.get("Content-Type", "").lower()

                if "#EXTM3U" in text or "mpegurl" in ctype:
                    rewritten = rewrite_m3u8(text, str(upstream.url), proxy_base)
                    return web.Response(
                        text=rewritten,
                        content_type="application/vnd.apple.mpegurl",
                        headers=cors_headers(),
                    )

                resp_headers = cors_headers()
                resp_headers["Content-Type"] = upstream.headers.get("Content-Type", "video/mp2t")
                return web.Response(body=raw, headers=resp_headers)
    except asyncio.TimeoutError:
        return web.Response(status=504, text="Segment vaqti tugadi", headers=cors_headers())
    except Exception:
        return web.Response(status=502, text="Segment yuklanmadi", headers=cors_headers())


async def on_startup(app: web.Application) -> None:
    try:
        await refresh_playlist()
    except Exception as exc:
        logger.error("Boshlang'ich yuklash xatosi: %s", exc)
    app["bg_task"] = asyncio.create_task(background_updater(app))


async def on_cleanup(app: web.Application) -> None:
    task: asyncio.Task | None = app.get("bg_task")
    if task:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


def create_app() -> web.Application:
    app = web.Application()
    app.router.add_route("OPTIONS", "/{tail:.*}", handle_options)
    app.router.add_get("/health", handle_health)
    app.router.add_get("/watch/{num}", handle_watch_page)
    app.router.add_get("/stream/{num}.m3u8", handle_stream)
    app.router.add_get("/segment", handle_segment)
    app.on_startup.append(on_startup)
    app.on_cleanup.append(on_cleanup)
    return app


if __name__ == "__main__":
    web.run_app(create_app(), host=LISTEN_HOST, port=LISTEN_PORT)
