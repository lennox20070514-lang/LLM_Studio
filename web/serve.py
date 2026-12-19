#!/usr/bin/env python3
"""Zero-dependency local preview server for LLM Station UI (Mock mode)."""

from __future__ import annotations

import http.server
import socketserver
from pathlib import Path

HOST = "127.0.0.1"
PORT = 8788
WEB_DIR = Path(__file__).resolve().parent


class NoCacheHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(WEB_DIR), **kwargs)

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        super().end_headers()

    def log_message(self, format: str, *args) -> None:
        pass


if __name__ == "__main__":
    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.TCPServer((HOST, PORT), NoCacheHandler) as httpd:
        print(f"LLM Station UI Preview running at http://{HOST}:{PORT}", flush=True)
        httpd.serve_forever()
