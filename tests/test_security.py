import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import contextlib
import csv
import io
import json
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path

from token_tracker import registry, reporter, storage
from token_tracker.models import MAX_TOKENS, TaskRecord

ROOT = Path(__file__).resolve().parent.parent


class TempDbCase(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self._orig_path = storage.DB_PATH
        storage.DB_PATH = Path(self._dir.name) / "t.db"

    def tearDown(self):
        storage.DB_PATH = self._orig_path
        self._dir.cleanup()

    def capture(self, fn, *args):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            fn(*args)
        return buf.getvalue()

    def raw(self, sql, params=()):
        with contextlib.closing(sqlite3.connect(storage.DB_PATH)) as conn, conn:
            return conn.execute(sql, params).fetchall()


class TestInputValidation(unittest.TestCase):
    def test_rejects_hostile_token_values(self):
        bad = ["a", "=1+1", None, True, 1.5, float("inf"), float("nan"), -1,
               MAX_TOKENS + 1, 2**64, [], {}]
        for tool in ("claude", "codex", "gemini"):
            adapter = registry.get_adapter(tool)
            key = "promptTokenCount" if tool == "gemini" else "prompt_tokens"
            section = "usageMetadata" if tool == "gemini" else "usage"
            for value in bad:
                with self.subTest(tool=tool, value=value), self.assertRaises(ValueError):
                    adapter.parse({section: {key: value}})

    def test_rejects_wrong_shapes(self):
        for tool in ("claude", "codex", "gemini"):
            for data in ([1], "x", 5, {"usage": "abc"}, {"usage": None}):
                with self.subTest(tool=tool, data=data), self.assertRaises(ValueError):
                    registry.get_adapter(tool).parse(data)
        with self.assertRaises(ValueError):
            registry.get_adapter("gemini").parse({"prompt": 123})

    def test_record_rejects_unsafe_strings(self):
        for kwargs in ({"tool": "=cmd"+"|x"}, {"task_id": "\x1b[2J"}, {"timestamp": "=1+1"}):
            fields = {"tool": "claude", "prompt_tokens": 1, "completion_tokens": 1,
                      "total_tokens": 2, **kwargs}
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                TaskRecord(**fields)


class TestDefenceInDepth(TempDbCase):
    def setUp(self):
        super().setUp()
        storage.init_db()

    def test_database_rejects_invalid_tokens(self):
        for value in ("abc", -1, float("inf"), MAX_TOKENS + 1):
            with self.subTest(value=value), self.assertRaises(sqlite3.IntegrityError):
                self.raw("INSERT INTO tasks VALUES ('x','claude',?,0,0,'2026-01-01')", (value,))

    def test_tampered_text_is_neutralised_on_output(self):
        self.raw("INSERT INTO tasks VALUES (?, 'claude', 1, 1, 2, ?)",
                 ("=HYPERLINK(1)", "\x1b[2J"))
        row = next(csv.DictReader(io.StringIO(self.capture(reporter.export_data, "csv"))))
        self.assertEqual(row["task_id"], "'=HYPERLINK(1)")
        self.assertNotIn("\x1b", self.capture(reporter.print_tool_report, "claude"))


class TestAggregateConsistency(TempDbCase):
    def setUp(self):
        super().setUp()
        storage.init_db()

    def assert_stats_match_tasks(self):
        expected = self.raw("SELECT substr(timestamp,1,10), tool, SUM(total_tokens), COUNT(*) "
                            "FROM tasks GROUP BY 1,2 ORDER BY 1,2")
        self.assertEqual(self.raw("SELECT * FROM daily_stats ORDER BY 1,2"), expected)
        self.assertEqual(
            self.raw("SELECT * FROM tool_stats ORDER BY tool"),
            self.raw("SELECT tool, SUM(total_tokens), COUNT(*) FROM tasks "
                     "GROUP BY tool ORDER BY tool"))

    def test_overwrite_update_and_delete(self):
        first = TaskRecord("claude", 1, 1, 2, "2026-01-01T00:00:00+00:00", "same")
        storage.save_task(first)
        storage.save_task(first)
        self.assertEqual(storage.get_tool_stats()[0]["task_count"], 1)
        storage.save_task(TaskRecord("codex", 5, 5, 10, "2026-01-02T00:00:00+00:00", "same"))
        self.assert_stats_match_tasks()
        self.raw("DELETE FROM tasks")
        self.assertEqual(storage.get_tool_stats(), [])
        self.assertEqual(storage.get_daily_stats(), [])


class TestMigration(TempDbCase):
    def test_legacy_database_is_migrated_and_bad_rows_quarantined(self):
        self.raw("CREATE TABLE tasks (task_id TEXT PRIMARY KEY, tool TEXT NOT NULL, "
                 "prompt_tokens INTEGER NOT NULL, completion_tokens INTEGER NOT NULL, "
                 "total_tokens INTEGER NOT NULL, timestamp TEXT NOT NULL)")
        self.raw("CREATE TABLE tool_stats (tool TEXT PRIMARY KEY, "
                 "total_tokens INTEGER, task_count INTEGER)")
        self.raw("INSERT INTO tool_stats VALUES ('claude', 999, 9)")  # drifted
        self.raw("INSERT INTO tasks VALUES ('ok','claude',1,2,3,'2026-01-01T00:00:00+00:00')")
        self.raw("INSERT INTO tasks VALUES ('bad','claude','a','b','ab','2026-01-01')")
        with contextlib.redirect_stderr(io.StringIO()) as err:
            storage.init_db()
            storage.init_db()  # idempotent
        self.assertIn("1 invalid record", err.getvalue())
        self.assertEqual([t["task_id"] for t in storage.get_tasks()], ["ok"])
        self.assertEqual(storage.get_tool_stats(),
                         [{"tool": "claude", "total_tokens": 3, "task_count": 1}])
        self.assertEqual(self.raw("SELECT task_id FROM tasks_quarantine"), [("bad",)])
        self.assertIn("Claude", self.capture(reporter.print_summary))


class TestStreamingOutput(TempDbCase):
    def setUp(self):
        super().setUp()
        storage.init_db()

    def test_json_matches_stdlib_formatting(self):
        self.assertEqual(self.capture(reporter.export_data, "json"), "[]\n")
        for _ in range(3):
            storage.save_task(TaskRecord("claude", 1, 2, 3))
        expected = json.dumps(storage.get_tasks(), indent=2) + "\n"
        self.assertEqual(self.capture(reporter.export_data, "json"), expected)

    def test_report_limit_keeps_full_totals(self):
        for _ in range(5):
            storage.save_task(TaskRecord("claude", 1, 2, 3))
        out = self.capture(reporter.print_tool_report, "claude", 2)
        self.assertIn("Total Tasks:  5", out)
        self.assertEqual(sum(" 3  20" in line for line in out.splitlines()), 2)


class TestCli(unittest.TestCase):
    def run_cli(self, cwd, *args):
        return subprocess.run([sys.executable, "-B", str(ROOT / "tracker.py"), *args],
                              cwd=cwd, capture_output=True, text=True)

    def test_bad_input_gives_clean_error_and_stores_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            for data in ("{bad", "[1]", '{"input_tokens":"a"}', '{"input_tokens":Infinity}',
                         "[" * 15000):
                with self.subTest(data=data[:30]):
                    result = self.run_cli(d, "add", "--tool", "claude", "--data", data)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertTrue(result.stderr.startswith("error:"), result.stderr[-300:])
                    self.assertNotIn("Traceback", result.stderr)
            self.assertIn("No data", self.run_cli(d, "summary").stdout)

    def test_import_is_atomic_and_accepts_bom(self):
        good = '{"input_tokens":1,"output_tokens":2}'
        with tempfile.TemporaryDirectory() as d:
            path = Path(d, "in.jsonl")
            path.write_text(f"{good}\n\n{good}\n", encoding="utf-8-sig")
            args = ("import", "--tool", "claude", "--file", "in.jsonl")
            self.assertIn("Imported 2 tasks", self.run_cli(d, *args).stdout)
            path.write_text(f'{good}\n{{"input_tokens":-1}}\n', encoding="utf-8")
            result = self.run_cli(d, *args)
            self.assertTrue(result.stderr.startswith("error: line 2:"), result.stderr)
            self.assertIn("Tasks:        2", self.run_cli(d, "summary").stdout)
            missing = self.run_cli(d, "import", "--tool", "claude", "--file", "nope")
            self.assertTrue(missing.stderr.startswith("error:"), missing.stderr)

    def test_concurrent_first_run_loses_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            command = [sys.executable, "-B", str(ROOT / "tracker.py"), "add", "--tool",
                       "claude", "--data", '{"input_tokens":1}']
            procs = [subprocess.Popen(command, cwd=d, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.PIPE) for _ in range(20)]
            errors = [p.communicate()[1] for p in procs]
            self.assertEqual([p.returncode for p in procs], [0] * 20, errors)
            self.assertIn("Tasks:        20", self.run_cli(d, "summary").stdout)


if __name__ == "__main__":
    unittest.main()
