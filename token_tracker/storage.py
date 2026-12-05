"""SQLite persistence.

Aggregates (tool_stats, daily_stats) are maintained by triggers, so they stay
consistent with `tasks` on insert, update and delete, and reading a summary
costs O(tools x days) no matter how many tasks are stored.
"""
import sqlite3
import sys
import time
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path

from .models import MAX_TOKENS, TaskRecord

DB_PATH = Path("token_usage.db")
SCHEMA_VERSION = 2
BUSY_TIMEOUT_SECONDS = 30.0
FIELDS = ("task_id", "tool", "prompt_tokens", "completion_tokens", "total_tokens", "timestamp")

_COLUMNS = ", ".join(FIELDS)
_TOKEN_FIELDS = ("prompt_tokens", "completion_tokens", "total_tokens")
_VALID_ROW = " AND ".join(
    ["task_id IS NOT NULL", "typeof(tool) = 'text'", "typeof(timestamp) = 'text'"]
    + [f"typeof({c}) = 'integer' AND {c} BETWEEN 0 AND {MAX_TOKENS}" for c in _TOKEN_FIELDS]
)


def _token_column(name: str) -> str:
    return (f"{name} INTEGER NOT NULL "
            f"CHECK (typeof({name}) = 'integer' AND {name} BETWEEN 0 AND {MAX_TOKENS})")


_SCHEMA = (
    f"""CREATE TABLE tasks (
        task_id   TEXT PRIMARY KEY NOT NULL,
        tool      TEXT NOT NULL,
        {_token_column("prompt_tokens")},
        {_token_column("completion_tokens")},
        {_token_column("total_tokens")},
        timestamp TEXT NOT NULL
    )""",
    """CREATE TABLE tool_stats (
        tool         TEXT PRIMARY KEY NOT NULL,
        total_tokens INTEGER NOT NULL,
        task_count   INTEGER NOT NULL
    ) WITHOUT ROWID""",
    """CREATE TABLE daily_stats (
        date         TEXT NOT NULL,
        tool         TEXT NOT NULL,
        total_tokens INTEGER NOT NULL,
        task_count   INTEGER NOT NULL,
        PRIMARY KEY (date, tool)
    ) WITHOUT ROWID""",
)

_ADD_NEW = """
    INSERT INTO tool_stats (tool, total_tokens, task_count)
    VALUES (NEW.tool, NEW.total_tokens, 1)
    ON CONFLICT(tool) DO UPDATE SET
        total_tokens = total_tokens + excluded.total_tokens,
        task_count   = task_count + 1;
    INSERT INTO daily_stats (date, tool, total_tokens, task_count)
    VALUES (substr(NEW.timestamp,1,10), NEW.tool, NEW.total_tokens, 1)
    ON CONFLICT(date, tool) DO UPDATE SET
        total_tokens = total_tokens + excluded.total_tokens,
        task_count   = task_count + 1;
"""

_REMOVE_OLD = """
    UPDATE tool_stats
       SET total_tokens = total_tokens - OLD.total_tokens, task_count = task_count - 1
     WHERE tool = OLD.tool;
    DELETE FROM tool_stats WHERE tool = OLD.tool AND task_count <= 0;
    UPDATE daily_stats
       SET total_tokens = total_tokens - OLD.total_tokens, task_count = task_count - 1
     WHERE date = substr(OLD.timestamp,1,10) AND tool = OLD.tool;
    DELETE FROM daily_stats
     WHERE date = substr(OLD.timestamp,1,10) AND tool = OLD.tool AND task_count <= 0;
"""

_INDEXES_AND_TRIGGERS = (
    "CREATE INDEX idx_tasks_tool_time ON tasks(tool, timestamp)",
    "CREATE INDEX idx_tasks_time ON tasks(timestamp)",
    f"CREATE TRIGGER tasks_ai AFTER INSERT ON tasks BEGIN {_ADD_NEW} END",
    f"CREATE TRIGGER tasks_ad AFTER DELETE ON tasks BEGIN {_REMOVE_OLD} END",
    f"CREATE TRIGGER tasks_au AFTER UPDATE ON tasks BEGIN {_REMOVE_OLD} {_ADD_NEW} END",
)


@contextmanager
def _conn():
    # isolation_level=None: transactions are opened explicitly by _transaction()
    conn = sqlite3.connect(DB_PATH, timeout=BUSY_TIMEOUT_SECONDS, isolation_level=None)
    try:
        conn.row_factory = sqlite3.Row
        # safe with WAL: survives process crashes; a power cut may lose the last commits
        conn.execute("PRAGMA synchronous=NORMAL")
        yield conn
    finally:
        conn.close()


@contextmanager
def _transaction(mode: str = "DEFERRED"):
    """Writers pass IMMEDIATE to take the write lock up front and queue for it."""
    with _conn() as conn:
        conn.execute(f"BEGIN {mode}")
        try:
            yield conn
        except BaseException:
            conn.rollback()
            raise
        conn.commit()


def _schema_version(conn: sqlite3.Connection) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


def _enable_wal(conn: sqlite3.Connection) -> None:
    # Changing journal mode can report "locked" without honouring the busy timeout
    deadline = time.monotonic() + BUSY_TIMEOUT_SECONDS
    while True:
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            return
        except sqlite3.OperationalError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.02)


def init_db() -> None:
    """Create the schema, or migrate an older database in place."""
    with _conn() as conn:
        if _schema_version(conn) >= SCHEMA_VERSION:
            return
        _enable_wal(conn)
    with _transaction("IMMEDIATE") as conn:
        # another process may have migrated while we waited for the lock
        if _schema_version(conn) < SCHEMA_VERSION:
            _migrate(conn)


def _migrate(conn: sqlite3.Connection) -> None:
    legacy = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='tasks'"
    ).fetchone() is not None
    if legacy:
        conn.execute("DROP INDEX IF EXISTS idx_tasks_tool")
        conn.execute("DROP INDEX IF EXISTS idx_tasks_date")
        conn.execute("ALTER TABLE tasks RENAME TO tasks_legacy")
        conn.execute("DROP TABLE IF EXISTS tool_stats")  # rebuilt from tasks below

    for statement in _SCHEMA:
        conn.execute(statement)

    if legacy:
        _copy_legacy_rows(conn)
        conn.execute("""
            INSERT INTO tool_stats (tool, total_tokens, task_count)
            SELECT tool, SUM(total_tokens), COUNT(*) FROM tasks GROUP BY tool
        """)
        conn.execute("""
            INSERT INTO daily_stats (date, tool, total_tokens, task_count)
            SELECT substr(timestamp,1,10), tool, SUM(total_tokens), COUNT(*)
              FROM tasks GROUP BY 1, 2
        """)

    # created after the bulk copy: building them once is much cheaper
    for statement in _INDEXES_AND_TRIGGERS:
        conn.execute(statement)
    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")


def _copy_legacy_rows(conn: sqlite3.Connection) -> None:
    """Move valid rows into the new table; keep invalid ones in tasks_quarantine."""
    conn.execute(
        f"INSERT INTO tasks ({_COLUMNS}) "  # noqa: S608  # nosec B608
        f"SELECT {_COLUMNS} FROM tasks_legacy WHERE {_VALID_ROW}"
    )
    invalid = f"FROM tasks_legacy WHERE NOT coalesce({_VALID_ROW}, 0)"
    count = conn.execute(f"SELECT COUNT(*) {invalid}").fetchone()[0]
    if count:
        conn.execute(f"CREATE TABLE tasks_quarantine AS SELECT * {invalid}")
        print(f"warning: {count} invalid record(s) moved to table 'tasks_quarantine'",
              file=sys.stderr)
    conn.execute("DROP TABLE tasks_legacy")


# only module constants are interpolated below; values are bound parameters
_UPSERT = (
    f"INSERT INTO tasks ({_COLUMNS}) VALUES (?,?,?,?,?,?) "  # noqa: S608  # nosec B608
    "ON CONFLICT(task_id) DO UPDATE SET "
    + ", ".join(f"{c} = excluded.{c}" for c in FIELDS[1:])
)


def save_task(record: TaskRecord) -> None:
    """Insert a task, or overwrite the one with the same task_id."""
    save_tasks([record])


def save_tasks(records: Iterable[TaskRecord]) -> int:
    """Save many tasks in one transaction (all or nothing) and return the count."""
    rows = [tuple(getattr(r, c) for c in FIELDS) for r in records]
    with _transaction("IMMEDIATE") as conn:
        # an upsert (unlike INSERT OR REPLACE) fires the update trigger
        conn.executemany(_UPSERT, rows)
    return len(rows)


class Snapshot:
    """Consistent read view; rows are streamed rather than loaded into memory."""

    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn

    def tool_stat(self, tool: str) -> dict:
        row = self._conn.execute("SELECT * FROM tool_stats WHERE tool=?", (tool,)).fetchone()
        return dict(row) if row else {"tool": tool, "total_tokens": 0, "task_count": 0}

    def iter_tasks(self, tool: str | None = None, limit: int | None = None) -> Iterator[sqlite3.Row]:
        """Yield tasks newest first. Rows are indexable by position or field name."""
        sql = f"SELECT {_COLUMNS} FROM tasks"  # noqa: S608  # nosec B608
        params: list = []
        if tool:
            sql += " WHERE tool=?"
            params.append(tool)
        sql += " ORDER BY timestamp DESC"
        if limit is not None:
            sql += " LIMIT ?"
            params.append(max(limit, 0))
        yield from self._conn.execute(sql, params)


@contextmanager
def snapshot():
    with _transaction() as conn:
        yield Snapshot(conn)


def get_tasks(tool: str | None = None) -> list[dict]:
    with snapshot() as view:
        return [dict(r) for r in view.iter_tasks(tool)]


def get_tool_stats() -> list[dict]:
    with _transaction() as conn:
        rows = conn.execute(
            "SELECT tool, total_tokens, task_count FROM tool_stats ORDER BY total_tokens DESC"
        ).fetchall()
        return [dict(r) for r in rows]


def get_daily_stats() -> list[dict]:
    with _transaction() as conn:
        rows = conn.execute(
            "SELECT tool, date, total_tokens, task_count FROM daily_stats "
            "ORDER BY date DESC, tool"
        ).fetchall()
        return [dict(r) for r in rows]
