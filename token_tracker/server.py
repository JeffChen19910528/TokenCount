"""Local dashboard server plus background start / stop / status."""
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import aggregator
from .monitor import Monitor

HOST = "127.0.0.1"
DEFAULT_PORT = 8765
ROOT = Path(__file__).resolve().parent.parent
LOG_PATH = ROOT / "tracker.log"
DASHBOARD = Path(__file__).with_name("dashboard.html")
RANGES = {"today": 1, "7d": 7, "30d": 30, "all": None}
SHUTDOWN_HEADER = "X-Tracker-Shutdown"


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows, address reuse would let a second instance bind the same port.
    allow_reuse_address = os.name != "nt"


def make_server(port: int, monitor: Monitor) -> _Server:
    class Handler(BaseHTTPRequestHandler):
        def _send(self, body: bytes, content_type: str, status: int = 200) -> None:
            self.send_response(status)
            self.send_header("Content-Type", f"{content_type}; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, data: dict, status: int = 200) -> None:
            self._send(json.dumps(data).encode(), "application/json", status)

        def _local_host(self) -> bool:
            # Blocks DNS-rebinding: other sites must not read the usage data.
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
            if host in (HOST, "localhost"):
                return True
            self._json({"error": "forbidden"}, 403)
            return False

        def do_GET(self) -> None:
            if not self._local_host():
                return
            url = urlparse(self.path)
            if url.path == "/":
                self._send(DASHBOARD.read_bytes(), "text/html")
            elif url.path == "/api/stats":
                name = parse_qs(url.query).get("range", ["today"])[0]
                data = aggregator.live_stats(RANGES.get(name, 1))
                data["monitor"] = {"last_scan": monitor.last_scan, "error": monitor.last_error}
                self._json(data)
            elif url.path == "/api/health":
                self._json({"app": "token-tracker", "pid": os.getpid(),
                            "last_scan": monitor.last_scan})
            else:
                self._json({"error": "not found"}, 404)

        def do_POST(self) -> None:
            if not self._local_host():
                return
            # A custom header cannot be sent cross-origin without CORS approval.
            if self.path != "/api/shutdown" or not self.headers.get(SHUTDOWN_HEADER):
                self._json({"error": "forbidden"}, 403)
                return
            self._json({"ok": True})
            threading.Thread(target=self.server.shutdown).start()

        def log_message(self, *args) -> None:
            pass  # the dashboard polls every few seconds

    return _Server((HOST, port), Handler)


def serve(port: int = DEFAULT_PORT, interval: float = 3.0) -> None:
    monitor = Monitor()
    try:
        server = make_server(port, monitor)
    except OSError as exc:
        sys.exit(f"Cannot listen on port {port}: {exc}")
    stop_event = threading.Event()
    worker = threading.Thread(target=monitor.run, args=(interval, stop_event), daemon=True)
    worker.start()
    print(f"Dashboard: http://{HOST}:{port}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop_event.set()
        server.server_close()
        worker.join(timeout=10)


def _request(port: int, path: str, method: str = "GET") -> dict | None:
    request = urllib.request.Request(
        f"http://{HOST}:{port}{path}", method=method, headers={SHUTDOWN_HEADER: "1"}
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=3) as response:
            return json.load(response)
    except (OSError, ValueError):
        return None


def _health(port: int) -> dict | None:
    data = _request(port, "/api/health")
    return data if data and data.get("app") == "token-tracker" else None


def start(port: int = DEFAULT_PORT, interval: float = 3.0) -> None:
    url = f"http://{HOST}:{port}/"
    if _health(port):
        print(f"Already running: {url}")
        return
    detach = (
        {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
        if os.name == "nt" else {"start_new_session": True}
    )
    with LOG_PATH.open("a", encoding="utf-8") as log:
        process = subprocess.Popen(
            [sys.executable, str(ROOT / "tracker.py"), "serve",
             "--port", str(port), "--interval", str(interval)],
            cwd=ROOT, stdin=subprocess.DEVNULL, stdout=log, stderr=log, **detach,
        )
    for _ in range(50):
        if _health(port):
            print(f"Monitor started in the background.\nDashboard: {url}")
            return
        if process.poll() is not None:
            break
        time.sleep(0.2)
    sys.exit(f"Failed to start - see {LOG_PATH}")


def stop(port: int = DEFAULT_PORT) -> None:
    if not _health(port):
        print("Monitor is not running.")
        return
    _request(port, "/api/shutdown", "POST")
    print("Monitor stopped.")


def status(port: int = DEFAULT_PORT) -> None:
    health = _health(port)
    if not health:
        print("Monitor is not running.")
        return
    print(f"Running (pid {health['pid']})  http://{HOST}:{port}/")
    print(f"Last scan: {health['last_scan'] or 'first scan in progress'}")
