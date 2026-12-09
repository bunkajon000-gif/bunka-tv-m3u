import asyncio
import base64
import json
import logging
from urllib.parse import quote, unquote, urljoin
import aiohttp
from aiohttp import web

SOURCE_M3U_URL = "https://raw.githubusercontent.com/Dimonovich/TV/Dimonovich/FREE/TV"
LISTEN_HOST = "0.0.0.0"
LISTEN_PORT = 8080

# Agar server tashqi tomondan domen yoki HTTPS/HTTP port orqali ko'rinsa, shu yerga o'sha manzilni yozing.
# Masalan: "https://proxy.bunkajon.uz" yoki "http://123.45.67.89:8080"
# Bo'sh qoldirilsa, kelgan so'rovning o'z host/scheme manzilidan avtomatik aniqlanadi.
PUBLIC_BASE_URL = ""

REFRESH_INTERVAL_SECONDS = 900  # 15 daqiqa
REQUEST_TIMEOUT_SECONDS = 20
MAP_BACKUP_FILE = "streams_cache.json"

USER_AGENT = "VLC/3.0.20 LibVLC/3.0.20"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("tv_proxy")

# {kanal_raqami: {"name": "...", "url": "..."}}
CHANNELS_BY_NUM: dict[int, dict[str, str]] = {}


def get_base_url(request: web.Request) -> str:
    if PUBLIC_BASE_URL.strip():
        return PUBLIC_BASE_URL.strip().rstrip("/")
    scheme = request.headers.get("X-Forwarded-Proto", request.scheme)
    host = request.headers.get("X-Forwarded-Host", request.host)
    return f"{scheme}://{host}".rstrip("/")


def encode_target(url: str) -> str:
    raw = url.encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_target(token: str) -> str | None:
    if not token:
        return None
    padded = token + "=" * (-len(token) % 4)
    try:
        url = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8").strip()
        if url.startswith("http://") or url.startswith("https://"):
            return url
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


def parse_m3u_channels(text: str) -> dict[int, dict[str, str]]:
    channels: dict[int, dict[str, str]] = {}
    current_name: str | None = None
    index = 0

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#EXTINF:"):
            parts = line.split(",", 1)
            current_name = parts[1].strip() if len(parts) > 1 else f"Kanal {index + 1}"
        elif line.startswith("http://") or line.startswith("https://"):
            if current_name is not None:
                index += 1
                channels[index] = {
                    "name": current_name,
                    "url": line,
                }
                current_name = None

    return channels


async def refresh_channels_once() -> None:
    timeout = aiohttp.ClientTimeout(total=REQUEST_TIMEOUT_SECONDS)
    headers = {"User-Agent": USER_AGENT}

    async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
        async with session.get(SOURCE_M3U_URL) as resp:
            resp.raise_for_status()
            text = await resp.text(errors="ignore")

    parsed = parse_m3u_channels(text)
    if not parsed:
        raise RuntimeError("Manba playlistidan kanallar ajratib olinmadi.")

    CHANNELS_BY_NUM.clear()
    CHANNELS_BY_NUM.update(parsed)

    try:
        with open(MAP_BACKUP_FILE, "w", encoding="utf-8") as f:
            json.dump(
                {str(k): v["name"] for k, v in CHANNELS_BY_NUM.items()},
                f,
                ensure_ascii=False,
                indent=2,
            )
    except OSError as exc:
        logger.warning("Kesh faylini yozib bo'lmadi: %s", exc)

    logger.info("Kanallar yangilandi: %d ta kanal yuklandi.", len(CHANNELS_BY_NUM))


async def background_refresh_loop(app: web.Application) -> None:
    while True:
        try:
            await refresh_channels_once()
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.error("Playlistni yangilashda xato: %s", exc)
        await asyncio.sleep(REFRESH_INTERVAL_SECONDS)


def rewrite_m3u8_content(m3u8_text: str, base_source_url: str, proxy_base: str) -> str:
    rewritten_lines: list[str] = []
    for raw_line in m3u8_text.splitlines():
        stripped = raw_line.strip()
        if not stripped:
            rewritten_lines.append(raw_line)
            continue

        # Masalan: #EXT-X-MAP:URI="init.mp4" yoki #EXT-X-KEY:METHOD=AES-128,URI="..."
        if stripped.startswith("#") and 'URI="' in stripped:
            start = stripped.find('URI="') + 5
            end = stripped.find('"', start)
            if end > start:
                uri_val = stripped[start:end]
                abs_uri = urljoin(base_source_url, uri_val)
                proxied_uri = f"{proxy_base}/segment?t={quote(encode_target(abs_uri))}"
                stripped = stripped[:start] + proxied_uri + stripped[end:]
            rewritten_lines.append(stripped)
            continue

        if stripped.startswith("#"):
            rewritten_lines.append(raw_line)
            continue

        abs_media_url = urljoin(base_source_url, stripped)
        proxied_media_url = f"{proxy_base}/segment?t={quote(encode_target(abs_media_url))}"
        rewritten_lines.append(proxied_media_url)

    return "\n".join(rewritten_lines) + "\n"


async def handle_options(request: web.Request) -> web.Response:
    return web.Response(status=204, headers=cors_headers())


async def handle_health(request: web.Request) -> web.Response:
    return web.json_response(
        {
            "status": "ok",
            "channels_loaded": len(CHANNELS_BY_NUM),
        },
        headers=cors_headers(),
    )


async def handle_channel_stream(request: web.Request) -> web.StreamResponse:
    num_raw = request.match_info.get("num", "")
    try:
        ch_num = int(num_raw)
    except ValueError:
        return web.Response(status=400, text="Noto'g'ri kanal raqami", headers=cors_headers())

    if not CHANNELS_BY_NUM:
        try:
            await refresh_channels_once()
        except Exception as exc:
            logger.error("Birlamchi yuklashda xato: %s", exc)
            return web.Response(status=503, text="Playlist vaqtincha mavjud emas", headers=cors_headers())

    channel = CHANNELS_BY_NUM.get(ch_num)
    if not channel:
        return web.Response(status=404, text="Kanal topilmadi", headers=cors_headers())

    real_url = channel["url"]
    proxy_base = get_base_url(request)
    timeout = aiohttp.ClientTimeout(total=REQUEST_TIMEOUT_SECONDS)
    headers = {"User-Agent": USER_AGENT}

    try:
        async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
            async with session.get(real_url) as upstream:
                if upstream.status != 200:
                    return web.Response(
                        status=502,
                        text=f"Manba oqimi javob bermadi (HTTP {upstream.status})",
                        headers=cors_headers(),
                    )

                content_type = upstream.headers.get("Content-Type", "").lower()
                raw_bytes = await upstream.read()
                text_probe = raw_bytes.decode("utf-8", errors="ignore")

                is_playlist = (
                    "#EXTM3U" in text_probe
                    or "mpegurl" in content_type
                    or real_url.lower().split("?")[0].endswith(".m3u8")
                )

                if is_playlist:
                    rewritten = rewrite_m3u8_content(
                        m3u8_text=text_probe,
                        base_source_url=str(upstream.url),
                        proxy_base=proxy_base,
                    )
                    return web.Response(
                        text=rewritten,
                        content_type="application/vnd.apple.mpegurl",
                        headers=cors_headers(),
                    )

                resp_headers = cors_headers()
                resp_headers["Content-Type"] = upstream.headers.get("Content-Type", "video/mp2t")
                return web.Response(body=raw_bytes, headers=resp_headers)

    except asyncio.TimeoutError:
        return web.Response(status=504, text="Oqim serveri javob berish vaqti tugadi", headers=cors_headers())
    except Exception as exc:
        logger.warning("Kanal #%d oqimida xato: %s", ch_num, exc)
        return web.Response(status=502, text="Oqimga ulanib bo'lmadi", headers=cors_headers())


async def handle_segment(request: web.Request) -> web.StreamResponse:
    token = request.query.get("t", "").strip()
    target_url = decode_target(token)

    if not target_url:
        legacy_url = unquote(request.query.get("url", "").strip())
        if legacy_url.startswith("http://") or legacy_url.startswith("https://"):
            target_url = legacy_url

    if not target_url:
        return web.Response(status=400, text="Noto'g'ri segment parametri", headers=cors_headers())

    proxy_base = get_base_url(request)
    timeout = aiohttp.ClientTimeout(total=REQUEST_TIMEOUT_SECONDS)
    headers = {"User-Agent": USER_AGENT}

    try:
        async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
            async with session.get(target_url) as upstream:
                if upstream.status != 200:
                    return web.Response(
                        status=502,
                        text=f"Segment yuklanmadi (HTTP {upstream.status})",
                        headers=cors_headers(),
                    )

                content_type = upstream.headers.get("Content-Type", "").lower()
                raw_bytes = await upstream.read()
                text_probe = raw_bytes.decode("utf-8", errors="ignore")

                if "#EXTM3U" in text_probe or "mpegurl" in content_type:
                    rewritten = rewrite_m3u8_content(
                        m3u8_text=text_probe,
                        base_source_url=str(upstream.url),
                        proxy_base=proxy_base,
                    )
                    return web.Response(
                        text=rewritten,
                        content_type="application/vnd.apple.mpegurl",
                        headers=cors_headers(),
                    )

                resp_headers = cors_headers()
                resp_headers["Content-Type"] = upstream.headers.get("Content-Type", "video/mp2t")
                return web.Response(body=raw_bytes, headers=resp_headers)

    except asyncio.TimeoutError:
        return web.Response(status=504, text="Segment yuklash vaqti tugadi", headers=cors_headers())
    except Exception as exc:
        logger.debug("Segment yuklashda xato: %s", exc)
        return web.Response(status=502, text="Segment olinmadi", headers=cors_headers())


async def on_startup(app: web.Application) -> None:
    try:
        await refresh_channels_once()
    except Exception as exc:
        logger.error("Ishga tushishda playlist yuklanmadi: %s", exc)
    app["refresh_task"] = asyncio.create_task(background_refresh_loop(app))


async def on_cleanup(app: web.Application) -> None:
    task: asyncio.Task | None = app.get("refresh_task")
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
    app.router.add_get("/stream/{num}.m3u8", handle_channel_stream)
    app.router.add_get("/segment", handle_segment)
    app.on_startup.append(on_startup)
    app.on_cleanup.append(on_cleanup)
    return app


if __name__ == "__main__":
    web.run_app(create_app(), host=LISTEN_HOST, port=LISTEN_PORT)
