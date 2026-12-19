"""Native desktop window host for LLM Station (Edge WebView2 via pywebview)."""

from __future__ import annotations

import os
import threading
import time

import httpx
import uvicorn
import webview

from server.app import GATEWAY_PORT, app, db, runtime


def _is_server_up() -> bool:
    try:
        r = httpx.get(
            f"http://127.0.0.1:{GATEWAY_PORT}/api/telemetry",
            timeout=1.0,
            trust_env=False,
        )
        return r.status_code == 200
    except Exception:
        return False


def main() -> None:
    owns_server = False
    uv_server: uvicorn.Server | None = None

    if not _is_server_up():
        settings = db.get_settings()
        host = "0.0.0.0" if settings["allowLan"] else "127.0.0.1"
        config = uvicorn.Config(
            app, host=host, port=GATEWAY_PORT, log_level="warning"
        )
        uv_server = uvicorn.Server(config)
        t = threading.Thread(target=uv_server.run, daemon=True)
        t.start()
        owns_server = True

        deadline = time.time() + 12.0
        while time.time() < deadline:
            if _is_server_up():
                break
            time.sleep(0.12)

    webview.create_window(
        title="LLM Station",
        url=f"http://127.0.0.1:{GATEWAY_PORT}/",
        width=1120,
        height=760,
        min_size=(860, 600),
        background_color="#FAF9F5",
        text_select=True,
    )
    try:
        webview.start(gui="edgechromium")
    finally:
        if owns_server:
            runtime.stop()
            if uv_server is not None:
                uv_server.should_exit = True
            os._exit(0)


if __name__ == "__main__":
    main()
