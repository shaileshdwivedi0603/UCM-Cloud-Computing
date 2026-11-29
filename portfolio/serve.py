"""Local development server with automatic rebuilds.

Serves dist/ at http://localhost:8000 and rebuilds whenever a file in content/,
templates/ or static/ changes, so you can edit and just refresh the browser.
It mimics CloudFront's pretty URLs ("/projects/" -> "/projects/index.html") and
custom 404 page, so what you see locally matches production.
"""

from __future__ import annotations

import functools
import http.server
import threading
import time
from pathlib import Path

from . import CONTENT_FILE, DIST_DIR, ROOT, STATIC_DIR, TEMPLATES_DIR
from .build import build

WATCHED = [CONTENT_FILE.parent, TEMPLATES_DIR, STATIC_DIR]


def _snapshot() -> dict[Path, float]:
    return {p: p.stat().st_mtime for d in WATCHED for p in d.rglob("*") if p.is_file()}


def _rebuild() -> None:
    try:
        result = build()
        stamp = time.strftime("%H:%M:%S")
        print(f"[{stamp}] rebuilt: {result['pages']} pages, {result['files']} files"
              + (f" ({len(result['warnings'])} warnings)" if result["warnings"] else ""))
    except Exception as exc:  # keep serving the last good build if an edit breaks it
        print(f"[{time.strftime('%H:%M:%S')}] BUILD FAILED: {exc}")


def _watch(interval: float = 1.0) -> None:
    # Polling is simple and works the same on Windows, macOS and Linux
    previous = _snapshot()
    while True:
        time.sleep(interval)
        current = _snapshot()
        if current != previous:
            previous = current
            _rebuild()


class _Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args):  # quieter than the default access log
        pass

    def send_error(self, code, message=None, explain=None):
        # Serve our own 404 page, like CloudFront does in production
        page = DIST_DIR / "404.html"
        if code == 404 and page.is_file():
            body = page.read_bytes()
            self.send_response(404)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            super().send_error(code, message, explain)


def serve(port: int = 8000) -> None:
    _rebuild()
    threading.Thread(target=_watch, daemon=True).start()
    handler = functools.partial(_Handler, directory=str(DIST_DIR))
    with http.server.ThreadingHTTPServer(("127.0.0.1", port), handler) as httpd:
        print(f"Serving {DIST_DIR.relative_to(ROOT)} at http://localhost:{port}  (Ctrl+C to stop)")
        print("Watching content/, templates/ and static/ for changes...")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nStopped.")
