import sqlite3
from contextlib import contextmanager
from pathlib import Path

from .models import TaskRecord

DB_PATH = Path(__file__).resolve().parent.parent / "token_usage.db"


@contextmanager
def _conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with _conn() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS tasks (
                task_id           TEXT PRIMARY KEY,
                tool              TEXT NOT NULL,
                prompt_tokens     INTEGER NOT NULL,
                completion_tokens INTEGER NOT NULL,
                total_tokens      INTEGER NOT NULL,
                timestamp         TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS tool_stats (
                tool        TEXT PRIMARY KEY,
                total_tokens INTEGER NOT NULL DEFAULT 0,
                task_count   INTEGER NOT NULL DEFAULT 0
            )
        """)
        # Columns added after the first release
        existing = {r["name"] for r in conn.execute("PRAGMA table_info(tasks)")}
        for column, ddl in (
            ("model", "TEXT NOT NULL DEFAULT ''"),
            ("cached_tokens", "INTEGER NOT NULL DEFAULT 0"),
            ("source", "TEXT NOT NULL DEFAULT 'manual'"),
        ):
            if column not in existing:
                conn.execute(f"ALTER TABLE tasks ADD COLUMN {column} {ddl}")
        conn.execute("PRAGMA journal_mode=WAL")  # dashboard reads while the monitor writes
        conn.execute("CREATE INDEX IF NOT EXISTS idx_tasks_tool ON tasks(tool)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_tasks_date ON tasks(substr(timestamp,1,10))")


def save_task(record: TaskRecord) -> None:
    save_tasks([record])


def save_tasks(records: list[TaskRecord]) -> None:
    """Insert or update records by task_id; saving the same id twice counts once."""
    with _conn() as conn:
        for r in records:
            old = conn.execute(
                "SELECT total_tokens FROM tasks WHERE task_id=?", (r.task_id,)
            ).fetchone()
            conn.execute(
                """
                INSERT OR REPLACE INTO tasks
                    (task_id, tool, prompt_tokens, completion_tokens, total_tokens,
                     timestamp, model, cached_tokens, source)
                VALUES (?,?,?,?,?,?,?,?,?)
                """,
                (r.task_id, r.tool, r.prompt_tokens, r.completion_tokens,
                 r.total_tokens, r.timestamp, r.model, r.cached_tokens, r.source),
            )
            conn.execute(
                """
                INSERT INTO tool_stats (tool, total_tokens, task_count) VALUES (?,?,?)
                ON CONFLICT(tool) DO UPDATE SET
                    total_tokens = total_tokens + excluded.total_tokens,
                    task_count   = task_count + excluded.task_count
                """,
                (r.tool, r.total_tokens - (old["total_tokens"] if old else 0), 0 if old else 1),
            )


def get_tasks(tool: str | None = None) -> list[dict]:
    with _conn() as conn:
        if tool:
            rows = conn.execute(
                "SELECT * FROM tasks WHERE tool=? ORDER BY timestamp DESC", (tool,)
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM tasks ORDER BY timestamp DESC").fetchall()
        return [dict(r) for r in rows]


def get_tool_stats() -> list[dict]:
    with _conn() as conn:
        rows = conn.execute(
            "SELECT * FROM tool_stats ORDER BY total_tokens DESC"
        ).fetchall()
        return [dict(r) for r in rows]


def get_daily_stats() -> list[dict]:
    with _conn() as conn:
        rows = conn.execute("""
            SELECT tool,
                   substr(timestamp,1,10) AS date,
                   SUM(total_tokens)      AS total_tokens,
                   COUNT(*)               AS task_count
            FROM tasks
            GROUP BY tool, date
            ORDER BY date DESC, tool
        """).fetchall()
        return [dict(r) for r in rows]


def get_monitored_stats(days: int | None = None) -> dict:
    """Monitored usage for the last `days` local days (None = everything).

    Buckets are hourly when days == 1, otherwise daily.
    """
    where, params = "source='monitor'", []
    if days:
        where += " AND date(timestamp,'localtime') >= date('now','localtime',?)"
        params.append(f"-{days - 1} days")
    bucket = "%Y-%m-%d %H:00" if days == 1 else "%Y-%m-%d"
    sums = """SUM(prompt_tokens - cached_tokens) AS input,
              SUM(cached_tokens) AS cached,
              SUM(completion_tokens) AS output,
              COUNT(*) AS requests"""
    with _conn() as conn:
        def query(sql: str) -> list[dict]:
            return [dict(r) for r in conn.execute(sql, params)]

        return {
            "tools": query(f"SELECT tool, {sums} FROM tasks WHERE {where} GROUP BY tool"),
            "buckets": query(
                f"SELECT strftime('{bucket}', timestamp, 'localtime') AS bucket, tool, {sums} "
                f"FROM tasks WHERE {where} GROUP BY bucket, tool ORDER BY bucket"
            ),
            "models": query(
                f"SELECT tool, model, {sums} FROM tasks WHERE {where} "
                "GROUP BY tool, model ORDER BY SUM(total_tokens) DESC"
            ),
            "recent": query(
                f"SELECT timestamp, tool, model, prompt_tokens - cached_tokens AS input, "
                f"cached_tokens AS cached, completion_tokens AS output FROM tasks "
                f"WHERE {where} ORDER BY julianday(timestamp) DESC LIMIT 20"
            ),
        }
