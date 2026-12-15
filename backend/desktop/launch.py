"""Single-user desktop entry point. Only the temporary loopback origin is accepted."""

import asyncio
import os
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path

import uvicorn
from fastapi import Request, Response
from fastapi.staticfiles import StaticFiles
from starlette.responses import PlainTextResponse

ROOT = Path(__file__).resolve().parent
IDLE_SECONDS = 30 * 60


def configure(origin: str) -> None:
    if sys.platform == "win32":
        # The native OCR library can now open its data by a relative ASCII path.
        os.chdir(ROOT)
    if sys.platform.startswith("linux"):
        # Do not pass the frozen app's library paths to xdg-open or the browser.
        if "LD_LIBRARY_PATH_ORIG" in os.environ:
            os.environ["LD_LIBRARY_PATH"] = os.environ["LD_LIBRARY_PATH_ORIG"]
        else:
            os.environ.pop("LD_LIBRARY_PATH", None)
    # Never inherit cloud credentials, provider endpoints or developer overrides.
    for name in list(os.environ):
        if name == "OPENAI_API_KEY" or name.startswith("GRAPHVOICE_"):
            del os.environ[name]
    os.environ.update(
        GRAPHVOICE_DESKTOP="1",
        GRAPHVOICE_ALLOWED_ORIGIN=origin,
        GRAPHVOICE_ALLOW_SESSION_OPENAI="true",
        GRAPHVOICE_ASR="local_whisper",
        GRAPHVOICE_TTS="browser",
        GRAPHVOICE_WHISPER_MODEL=str(ROOT / "models" / "ggml-base.bin"),
    )


async def serve(sock: socket.socket, check: bool) -> None:
    origin = f"http://127.0.0.1:{sock.getsockname()[1]}"
    configure(origin)
    from app.main import app

    last_use = time.monotonic()
    host = origin.split("//")[1]

    @app.middleware("http")
    async def desktop_boundary(request: Request, call_next):
        nonlocal last_use
        if request.headers.get("host") != host or request.headers.get("origin", origin) != origin:
            return PlainTextResponse("Forbidden", 403)
        if request.headers.get("sec-fetch-site") in ("cross-site", "same-site"):
            return PlainTextResponse("Forbidden", 403)
        last_use = time.monotonic()
        response = await call_next(request)
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; media-src 'self' blob:; frame-ancestors 'none'; "
            "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'"
        )
        return response

    @app.post("/desktop/stop", include_in_schema=False)
    def stop(request: Request) -> Response:
        if request.headers.get("origin") != origin or request.headers.get("X-GraphVoice-Exit") != "1":
            return Response(status_code=403)
        server.should_exit = True
        return Response(status_code=204)

    app.mount("/", StaticFiles(directory=ROOT / "site", html=True))
    config = uvicorn.Config(
        app,
        host="127.0.0.1",
        log_config=None,
        access_log=False,
        proxy_headers=False,
        loop="asyncio",
        http="h11",
        ws="none",
        timeout_keep_alive=3,
    )
    server = uvicorn.Server(config)
    running = asyncio.create_task(server.serve(sockets=[sock]))
    try:
        while not server.started:
            if running.done():
                await running
                raise RuntimeError("Could not start GraphVoice")
            await asyncio.sleep(0.05)
        if check:
            from verify import verify

            await asyncio.to_thread(verify, origin)
        else:
            if sys.stdout:
                print(f"GraphVoice_AI  {origin}", flush=True)
            threading.Thread(target=webbrowser.open, args=(origin,), daemon=True).start()
            while not running.done() and time.monotonic() - last_use < IDLE_SECONDS:
                await asyncio.sleep(1)
    finally:
        server.should_exit = True
        await running


if __name__ == "__main__":
    import multiprocessing

    multiprocessing.freeze_support()
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        asyncio.run(serve(listener, "--check" in sys.argv))
