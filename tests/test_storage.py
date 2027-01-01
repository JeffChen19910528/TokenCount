import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import sqlite3
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
from token_tracker import storage
from token_tracker.models import TaskRecord


class TestStorage(unittest.TestCase):
    def setUp(self):
        # Redirect DB to a temp file so tests don't pollute the real DB
        self._tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self._orig_path = storage.DB_PATH
        storage.DB_PATH = Path(self._tmp.name)
        storage.init_db()

    def tearDown(self):
        storage.DB_PATH = self._orig_path
        self._tmp.close()
        os.unlink(self._tmp.name)

    def _make_record(self, tool="claude", prompt=100, completion=50):
        return TaskRecord(
            tool=tool,
            prompt_tokens=prompt,
            completion_tokens=completion,
            total_tokens=prompt + completion,
        )

    # --- save_task / get_tasks ---

    def test_save_and_retrieve_task(self):
        r = self._make_record()
        storage.save_task(r)
        tasks = storage.get_tasks()
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]["task_id"], r.task_id)
        self.assertEqual(tasks[0]["tool"], "claude")
        self.assertEqual(tasks[0]["total_tokens"], 150)

    def test_multiple_tools_stored_separately(self):
        storage.save_task(self._make_record("claude"))
        storage.save_task(self._make_record("codex"))
        storage.save_task(self._make_record("gemini"))
        self.assertEqual(len(storage.get_tasks()), 3)
        self.assertEqual(len(storage.get_tasks("claude")), 1)
        self.assertEqual(len(storage.get_tasks("codex")), 1)

    def test_filter_by_tool(self):
        for _ in range(3):
            storage.save_task(self._make_record("claude"))
        storage.save_task(self._make_record("codex"))
        self.assertEqual(len(storage.get_tasks("claude")), 3)
        self.assertEqual(len(storage.get_tasks("codex")), 1)

    def test_get_tasks_empty_db(self):
        self.assertEqual(storage.get_tasks(), [])
        self.assertEqual(storage.get_tasks("claude"), [])

    # --- tool_stats ---

    def test_tool_stats_accumulate(self):
        storage.save_task(self._make_record("claude", 100, 50))   # total 150
        storage.save_task(self._make_record("claude", 200, 100))  # total 300
        stats = {s["tool"]: s for s in storage.get_tool_stats()}
        self.assertEqual(stats["claude"]["total_tokens"], 450)
        self.assertEqual(stats["claude"]["task_count"], 2)

    def test_tool_stats_per_tool(self):
        storage.save_task(self._make_record("claude", 100, 50))
        storage.save_task(self._make_record("codex", 200, 100))
        stats = {s["tool"]: s for s in storage.get_tool_stats()}
        self.assertEqual(stats["claude"]["total_tokens"], 150)
        self.assertEqual(stats["codex"]["total_tokens"], 300)

    # --- daily_stats ---

    def test_daily_stats_groups_by_date(self):
        storage.save_task(self._make_record("claude", 100, 50))
        storage.save_task(self._make_record("claude", 200, 100))
        daily = storage.get_daily_stats()
        self.assertGreater(len(daily), 0)
        claude_rows = [d for d in daily if d["tool"] == "claude"]
        self.assertEqual(sum(d["total_tokens"] for d in claude_rows), 450)

    # --- idempotency (same task_id replaced) ---

    def test_duplicate_task_id_replaced(self):
        r = self._make_record()
        storage.save_task(r)
        storage.save_task(r)  # same task_id
        self.assertEqual(len(storage.get_tasks()), 1)

    def test_resaving_task_does_not_double_count(self):
        r = self._make_record()
        storage.save_task(r)
        r.total_tokens = 999
        storage.save_task(r)
        self.assertEqual(
            storage.get_tool_stats(),
            [{"tool": "claude", "total_tokens": 999, "task_count": 1}],
        )

    def test_changing_tool_moves_rollup(self):
        r = self._make_record("claude")
        storage.save_task(r)
        r.tool = "codex"
        storage.save_task(r)
        self.assertEqual([s["tool"] for s in storage.get_daily_stats()], ["codex"])

    # --- paging ---

    def test_iter_tasks_pages_through_equal_timestamps(self):
        saved = set()
        for i in range(7):
            r = self._make_record("claude" if i % 2 else "codex")
            r.timestamp = "2026-01-01T00:00:00+00:00"
            storage.save_task(r)
            saved.add(r.task_id)
        with patch.object(storage, "PAGE_SIZE", 2):
            seen = [t["task_id"] for t in storage.iter_tasks()]
            claude = list(storage.iter_tasks("claude"))
        self.assertEqual(len(seen), 7)
        self.assertEqual(set(seen), saved)
        self.assertEqual(len(claude), 3)

    def test_can_write_while_iterating(self):
        for _ in range(5):
            storage.save_task(self._make_record())
        with patch.object(storage, "PAGE_SIZE", 2):
            tasks = storage.iter_tasks()
            next(tasks)
            storage.save_task(self._make_record())  # must not raise "database is locked"
            tasks.close()
        self.assertEqual(len(storage.get_tasks()), 6)

    # --- migration ---

    def test_migrates_old_database_and_repairs_totals(self):
        old = sqlite3.connect(self._tmp.name + ".old")
        old.executescript("""
            CREATE TABLE tasks (task_id TEXT PRIMARY KEY, tool TEXT NOT NULL,
                prompt_tokens INTEGER NOT NULL, completion_tokens INTEGER NOT NULL,
                total_tokens INTEGER NOT NULL, timestamp TEXT NOT NULL);
            CREATE TABLE tool_stats (tool TEXT PRIMARY KEY, total_tokens INTEGER, task_count INTEGER);
            INSERT INTO tasks VALUES ('a', 'claude', 1, 2, 3, '2026-01-01T00:00:00');
            INSERT INTO tool_stats VALUES ('claude', 6, 2);
        """)
        old.close()
        repo = storage.SQLiteTaskRepository(Path(old_path := self._tmp.name + ".old"))
        try:
            repo.init_db()
            repo.init_db()  # second run must not backfill twice
            self.assertEqual(
                repo.get_tool_stats(),
                [{"tool": "claude", "total_tokens": 3, "task_count": 1}],
            )
        finally:
            os.unlink(old_path)
