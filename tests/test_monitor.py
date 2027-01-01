import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from token_tracker import storage
from token_tracker.monitor import Monitor
from token_tracker.server import make_server


def claude_line(msg_id="m1", output=50):
    return json.dumps({"type": "assistant", "timestamp": "2026-01-01T00:00:00.000Z", "message": {
        "id": msg_id, "model": "claude-x",
        "usage": {"input_tokens": 10, "cache_creation_input_tokens": 20,
                  "cache_read_input_tokens": 70, "output_tokens": output}}}) + "\n"


def codex_line(inp, out):
    return json.dumps({"type": "event_msg", "timestamp": "2026-01-01T00:00:00Z", "payload": {
        "type": "token_count", "info": {"total_token_usage": {
            "input_tokens": inp, "cached_input_tokens": 0,
            "output_tokens": out, "total_tokens": inp + out}}}}) + "\n"


class MonitorTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self._orig_path = storage.DB_PATH
        storage.DB_PATH = self.root / "test.db"
        storage.init_db()
        self.monitor = Monitor({
            "claude": (self.root / "claude", "*.jsonl"),
            "codex": (self.root / "codex", "*.jsonl"),
            "gemini": (self.root / "gemini", "*.json"),
        })

    def tearDown(self):
        storage.DB_PATH = self._orig_path
        self._tmp.cleanup()

    def write(self, tool, name, text, mode="a"):
        (self.root / tool).mkdir(exist_ok=True)
        with open(self.root / tool / name, mode, encoding="utf-8", newline="") as f:
            f.write(text)

    def total(self):
        return sum(s["total_tokens"] for s in storage.get_tool_stats())


class TestMonitor(MonitorTestCase):
    def test_repeated_claude_message_counts_once(self):
        self.write("claude", "a.jsonl", claude_line() * 3)
        self.monitor.scan_once()
        task, = storage.get_tasks()
        self.assertEqual((task["prompt_tokens"], task["cached_tokens"], self.total()), (100, 70, 150))

    def test_restart_does_not_double_count(self):
        self.write("claude", "a.jsonl", claude_line())
        self.monitor.scan_once()
        Monitor(self.monitor.roots).scan_once()
        self.assertEqual(self.total(), 150)
        self.assertEqual(storage.get_tool_stats()[0]["task_count"], 1)

    def test_partial_line_is_read_once_complete(self):
        line = claude_line()
        self.write("claude", "a.jsonl", line[:40])
        self.assertEqual(self.monitor.scan_once(), 0)
        self.write("claude", "a.jsonl", line[40:])
        self.assertEqual(self.monitor.scan_once(), 1)

    def test_codex_uses_deltas_of_running_total(self):
        self.write("codex", "s.jsonl", codex_line(100, 10) * 2)
        self.monitor.scan_once()
        self.write("codex", "s.jsonl", codex_line(300, 30))
        self.monitor.scan_once()
        self.assertEqual(self.total(), 330)

    def test_gemini_chat_file(self):
        chat = {"sessionId": "s", "messages": [{"id": "1", "type": "gemini", "model": "g",
                "tokens": {"input": 40, "output": 5, "thoughts": 5, "cached": 10, "total": 50}}]}
        self.write("gemini", "c.json", json.dumps(chat), mode="w")
        self.monitor.scan_once()
        self.assertEqual(self.total(), 50)

    def test_manual_records_are_not_in_monitored_stats(self):
        storage.save_task(storage.TaskRecord("claude", 1, 1, 2))
        self.assertEqual(storage.get_monitored_stats()["tools"], [])


class TestServer(MonitorTestCase):
    def setUp(self):
        super().setUp()
        self.server = make_server(0, self.monitor)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        self.server.closing.set()
        self.server.shutdown()
        self.server.server_close()
        super().tearDown()

    def open(self, path, **kwargs):
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        return opener.open(urllib.request.Request(self.url + path, **kwargs), timeout=5)

    def test_stats_endpoint(self):
        self.write("claude", "a.jsonl", claude_line())
        self.monitor.scan_once()
        data = json.load(self.open("/api/stats?range=all"))
        self.assertEqual(data["tools"][0], {"tool": "claude", "input": 30, "cached": 70,
                                            "output": 50, "requests": 1})

    def watch(self, **grace):
        watcher = threading.Thread(
            target=self.server.watch_viewers, kwargs=grace, daemon=True)
        watcher.start()
        return watcher

    def test_stops_after_dashboard_closes(self):
        page = self.open("/api/session")
        page.readline()  # connected
        watcher = self.watch(close_grace=0.3, open_grace=0.3)
        watcher.join(1)
        self.assertTrue(watcher.is_alive(), "stopped while the page was open")
        page.close()
        watcher.join(10)
        self.assertFalse(watcher.is_alive())

    def test_stops_if_no_dashboard_ever_opens(self):
        watcher = self.watch(close_grace=30, open_grace=0.3)
        watcher.join(5)
        self.assertFalse(watcher.is_alive())

    def test_foreign_host_and_bare_shutdown_are_rejected(self):
        for path, kwargs in (("/api/stats", {"headers": {"Host": "evil.example"}}),
                             ("/api/shutdown", {"method": "POST"})):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.open(path, **kwargs)
            self.assertEqual(caught.exception.code, 403)


if __name__ == "__main__":
    unittest.main()
