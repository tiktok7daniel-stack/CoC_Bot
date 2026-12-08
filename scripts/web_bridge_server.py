"""Serves the web face with the REAL data for Playwright and Storybook (no Qt window, no device).

  python scripts/web_bridge_server.py [--port 8765]

GET  /                 web/dist (the built page)
GET  /files/<path>     a picture under assets/ (read-only; nothing else of the disk is served)
GET  /official/<name>  a verified official picture in ~/.CoC_Bot/official_art (file name only)
POST /bridge           {"name": ..., "args": [...]} -> {"data": ...} | {"error": ...}
Calls that need the running app (Start, Stop, model choice...) answer {"error": "needs the app", "app": false}: the
page shows them as unavailable here instead of pretending. Listens on 127.0.0.1 only.
"""
import json
import mimetypes
import os
import sys
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.chdir(ROOT / "src")
from qt_ui.web import api  # noqa: E402

DIST = ROOT / "web" / "dist"
ASSETS = (ROOT / "assets").resolve()
APP_ONLY = {"state", "set_model", "set_deck", "set_mode", "set_matches", "start_play", "watch", "stop",
            "emergency_stop", "pick_device", "open_library", "use_deck", "train_deck", "train_eyes", "stop_eyes",
            "train_self", "stop_self", "run_health", "open_workbench", "copy", "set_theme", "toast",
            "record_screen", "open_game_deck", "scan_collection", "set_language", "player_scan"}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"  # keep-alive: one socket for the many card pictures
    def log_message(self, *a):
        pass

    def _send(self, code, body, kind="application/json"):
        data = body if isinstance(body, bytes) else body.encode("utf-8")
        try:
            self._write(code, data, kind)
        except (ConnectionAbortedError, BrokenPipeError, ConnectionResetError):
            pass  # the browser closed the page; nothing to answer

    def _write(self, code, data, kind):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = unquote(urlparse(self.path).path)
        if path.startswith("/files/"):
            f = (ROOT / path[len("/files/"):]).resolve()
            if ASSETS not in f.parents or not f.is_file():
                return self._send(404, b"not found", "text/plain")
            return self._send(200, f.read_bytes(), mimetypes.guess_type(f.name)[0] or "application/octet-stream")
        if path.startswith("/official/"):                  # verified official pictures on this PC, by file name only
            from royale.display_assets import OFFICIAL_DIR
            name = path[len("/official/"):]
            f = OFFICIAL_DIR / name
            if "/" in name or "\\" in name or ".." in name or not f.is_file():
                return self._send(404, b"not found", "text/plain")
            return self._send(200, f.read_bytes(), "image/png")
        f = (DIST / (path.lstrip("/") or "index.html")).resolve()
        if DIST.resolve() not in f.parents and f != DIST.resolve() or not f.is_file():
            f = DIST / "index.html"
        if not f.is_file():
            return self._send(500, b"web/dist not built: run npm run build in web/", "text/plain")
        self._send(200, f.read_bytes(), mimetypes.guess_type(f.name)[0] or "text/html")

    def do_POST(self):
        if urlparse(self.path).path != "/bridge":
            return self._send(404, b"{}")
        try:
            req = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            name, args = req.get("name"), req.get("args") or []
            if name == "perf":
                name = "performance"
            if name in APP_ONLY:
                return self._send(200, json.dumps({"error": "needs the app", "app": False}))
            if name not in api.CALLS:
                return self._send(200, json.dumps({"error": f"unknown call '{name}'"}))
            self._send(200, json.dumps({"data": api.CALLS[name](*args)}, default=str))
        except Exception as e:
            self._send(200, json.dumps({"error": f"{type(e).__name__}: {e}",
                                        "where": traceback.format_exc(limit=3).splitlines()[-3:]}))


def main():
    port = int(sys.argv[sys.argv.index("--port") + 1]) if "--port" in sys.argv else 8765
    class Server(ThreadingHTTPServer):
        request_queue_size = 64  # parallel test workers; the default 5 refused connections
        daemon_threads = True
        allow_reuse_address = False  # Windows would let a second server share the port and split requests

    srv = Server(("127.0.0.1", port), Handler)
    print(f"web bridge on http://127.0.0.1:{port}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
