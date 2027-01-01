"""Watch the local logs of AI coding tools and record their token usage.

Only token counts, model names, ids and timestamps are stored - never the
conversation text. Record ids are derived from the logs, so rescanning is safe.
"""
import json
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from . import storage
from .models import TaskRecord


def default_roots() -> dict[str, tuple[Path, str]]:
    """tool -> (log directory, glob pattern)."""
    home = Path.home()
    claude = Path(os.environ.get("CLAUDE_CONFIG_DIR") or home / ".claude")
    codex = Path(os.environ.get("CODEX_HOME") or home / ".codex")
    return {
        "claude": (claude / "projects", "**/*.jsonl"),
        "codex": (codex / "sessions", "**/*.jsonl"),
        "gemini": (home / ".gemini" / "tmp", "*/chats/**/*.json*"),
    }


def _record(tool: str, task_id: str, prompt: int, cached: int, output: int,
            model: str, timestamp: str | None) -> TaskRecord:
    return TaskRecord(
        tool, prompt, output, prompt + output,
        task_id=f"{tool}:{task_id}", model=model or "unknown", cached_tokens=cached,
        source="monitor", timestamp=timestamp or datetime.now(timezone.utc).isoformat(),
    )


def parse_claude(entry: dict, ctx: dict) -> list[TaskRecord]:
    msg = entry.get("message")
    if entry.get("type") != "assistant" or not isinstance(msg, dict):
        return []
    usage = msg.get("usage")
    # One reply is logged once per content block; the shared message id dedupes it.
    msg_id = msg.get("id") or entry.get("uuid")
    if not usage or not msg_id:
        return []

    def build(task_id: str, u: dict, model: str) -> list[TaskRecord]:
        cached = u.get("cache_read_input_tokens") or 0
        prompt = (u.get("input_tokens") or 0) + (u.get("cache_creation_input_tokens") or 0) + cached
        output = u.get("output_tokens") or 0
        if not prompt + output:
            return []
        return [_record("claude", task_id, prompt, cached, output, model, entry.get("timestamp"))]

    records = build(msg_id, usage, msg.get("model"))
    # Advisor calls are reported separately from the top-level usage.
    for i, item in enumerate(usage.get("iterations") or []):
        if item.get("type") == "advisor_message":
            records += build(f"{msg_id}:advisor{i}", item, item.get("model"))
    return records


def parse_codex(entry: dict, ctx: dict) -> list[TaskRecord]:
    payload = entry.get("payload") or {}
    if entry.get("type") == "turn_context":
        ctx["model"] = payload.get("model")
        return []
    if payload.get("type") != "token_count" or not payload.get("info"):
        return []
    info = payload["info"]
    total = info["total_token_usage"]
    previous = ctx.get("total", {})
    if total == previous:  # Codex repeats events
        return []
    keys = ("input_tokens", "cached_input_tokens", "output_tokens")
    usage = {k: total.get(k, 0) - previous.get(k, 0) for k in keys}
    if min(usage.values()) < 0:  # the running total was reset
        usage = info.get("last_token_usage") or total
    ctx["total"] = total
    prompt, cached, output = (usage.get(k, 0) for k in keys)
    if not prompt + output:
        return []
    return [_record("codex", f"{ctx['file']}:{total.get('total_tokens')}", prompt, cached,
                    output, ctx.get("model"), entry.get("timestamp"))]


def parse_gemini(entry: dict, ctx: dict) -> list[TaskRecord]:
    """`entry` is a whole chat file (.json) or a single line of one (.jsonl)."""
    ctx["session"] = entry.get("sessionId") or ctx.get("session") or ctx["file"]
    messages = entry.get("messages") or (entry.get("$set") or {}).get("messages") or [entry]
    records = []
    for m in messages:
        tokens = m.get("tokens")
        if m.get("type") != "gemini" or not tokens or not m.get("id"):
            continue
        output = (tokens.get("output") or 0) + (tokens.get("thoughts") or 0)
        prompt = (tokens.get("input") or 0) + (tokens.get("tool") or 0)
        if not prompt + output:
            continue
        records.append(_record("gemini", f"{ctx['session']}:{m['id']}", prompt,
                               tokens.get("cached") or 0, output, m.get("model"),
                               m.get("timestamp")))
    return records


PARSERS = {"claude": parse_claude, "codex": parse_codex, "gemini": parse_gemini}


class Monitor:
    def __init__(self, roots: dict[str, tuple[Path, str]] | None = None):
        self.roots = roots if roots is not None else default_roots()
        self._files: dict[Path, dict] = {}  # path -> {signature, offset, ctx}
        self.last_scan: str | None = None
        self.last_error: str | None = None

    def scan_once(self, stop: threading.Event | None = None) -> int:
        """Read whatever changed since the last scan. Returns records written."""
        written, error = 0, None
        for tool, (root, pattern) in self.roots.items():
            for path in root.glob(pattern):
                if stop and stop.is_set():
                    return written
                try:
                    written += self._scan_file(tool, path)
                except Exception as exc:  # one bad file must not stop monitoring
                    error = f"{path.name}: {exc}"
        self.last_error = error
        self.last_scan = datetime.now(timezone.utc).isoformat()
        return written

    def _scan_file(self, tool: str, path: Path) -> int:
        stat = path.stat()
        signature = (stat.st_size, stat.st_mtime_ns)
        state = self._files.get(path)
        if state and state["signature"] == signature:
            return 0

        whole = path.suffix == ".json"
        if not state or whole or stat.st_size < state["offset"]:
            state = {"offset": 0, "ctx": {"file": path.stem}}
        offset, ctx = state["offset"], dict(state["ctx"])

        records: dict[str, TaskRecord] = {}
        with path.open("rb") as handle:
            handle.seek(offset)
            for raw in ([handle.read()] if whole else handle):
                if not whole and not raw.endswith(b"\n"):
                    break  # still being written; pick it up next time
                offset += len(raw)
                try:
                    for r in PARSERS[tool](json.loads(raw), ctx):
                        records[r.task_id] = r
                except (ValueError, KeyError, TypeError, AttributeError):
                    continue

        if records:
            storage.save_tasks(list(records.values()))
        # Remember progress only after the records are safely stored.
        self._files[path] = {"signature": signature, "offset": offset, "ctx": ctx}
        return len(records)

    def run(self, interval: float, stop: threading.Event) -> None:
        while not stop.is_set():
            started = time.monotonic()
            written = self.scan_once(stop)
            if written:
                print(f"{self.last_scan} recorded {written} entries "
                      f"in {time.monotonic() - started:.1f}s", flush=True)
            if self.last_error:
                print(f"{self.last_scan} error {self.last_error}", flush=True)
            stop.wait(interval)
