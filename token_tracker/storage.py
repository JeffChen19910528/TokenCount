import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from .models import TASK_COLUMNS, TaskRecord
from .schema import migrate

DB_PATH = Path("token_usage.db")
PAGE_SIZE = 1000
# Upper bound for SQLite's page cache while paging through large results.
SCAN_CACHE_KIB = 65536

_COLUMNS = ", ".join(TASK_COLUMNS)
# An upsert (not INSERT OR REPLACE) so that re-saving a task fires the update trigger.
_UPSERT = (
    f"INSERT INTO tasks ({_COLUMNS}) VALUES ({', '.join('?' * len(TASK_COLUMNS))}) "
    "ON CONFLICT(task_id) DO UPDATE SET "
    + ", ".join(f"{c}=excluded.{c}" for c in TASK_COLUMNS[1:])
)


class SQLiteTaskRepository:
    def __init__(self, path: Path) -> None:
        self.path = path

    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _query(self, sql: str, params: tuple = ()) -> list[dict]:
        with self._conn() as conn:
            return [dict(row) for row in conn.execute(sql, params)]

    def init_db(self) -> None:
        conn = sqlite3.connect(self.path, isolation_level=None)
        try:
            migrate(conn)
        finally:
            conn.close()

    def save_task(self, record: TaskRecord) -> None:
        with self._conn() as conn:
            conn.execute(_UPSERT, tuple(getattr(record, c) for c in TASK_COLUMNS))

    def iter_tasks(self, tool: str | None = None) -> Iterator[dict]:
        """Yield tasks newest first, holding at most one page in memory.

        Pages share one connection (and its cache) but each is a separate,
        fully consumed statement, so no lock is held between pages and a slow
        consumer (such as a pager) never blocks writers.
        """
        with self._conn() as conn:
            conn.execute(f"PRAGMA cache_size = -{SCAN_CACHE_KIB}")
            cursor: tuple = ()
            while True:
                filters, params = [], []
                if tool:
                    filters.append("tool = ?")
                    params.append(tool)
                if cursor:
                    filters.append("(timestamp, task_id) < (?, ?)")
                    params.extend(cursor)
                where = f"WHERE {' AND '.join(filters)}" if filters else ""
                page = [dict(row) for row in conn.execute(
                    f"SELECT {_COLUMNS} FROM tasks {where} "
                    "ORDER BY timestamp DESC, task_id DESC LIMIT ?",
                    (*params, PAGE_SIZE),
                )]
                yield from page
                if len(page) < PAGE_SIZE:
                    return
                cursor = (page[-1]["timestamp"], page[-1]["task_id"])

    def get_tasks(self, tool: str | None = None) -> list[dict]:
        return list(self.iter_tasks(tool))

    def get_tool_totals(self, tool: str) -> dict:
        return self._query(
            "SELECT COALESCE(SUM(task_count), 0) AS task_count, "
            "COALESCE(SUM(total_tokens), 0) AS total_tokens "
            "FROM daily_stats WHERE tool = ?",
            (tool,),
        )[0]

    def get_tool_stats(self) -> list[dict]:
        return self._query(
            "SELECT tool, SUM(total_tokens) AS total_tokens, SUM(task_count) AS task_count "
            "FROM daily_stats GROUP BY tool ORDER BY total_tokens DESC"
        )

    def get_daily_stats(self) -> list[dict]:
        return self._query(
            "SELECT tool, date, total_tokens, task_count FROM daily_stats "
            "ORDER BY date DESC, tool"
        )


# Module-level API bound to DB_PATH (read at call time, so it can be redirected).
def _default() -> SQLiteTaskRepository:
    return SQLiteTaskRepository(DB_PATH)


def init_db() -> None:
    _default().init_db()


def save_task(record: TaskRecord) -> None:
    _default().save_task(record)


def iter_tasks(tool: str | None = None) -> Iterator[dict]:
    return _default().iter_tasks(tool)


def get_tasks(tool: str | None = None) -> list[dict]:
    return _default().get_tasks(tool)


def get_tool_totals(tool: str) -> dict:
    return _default().get_tool_totals(tool)


def get_tool_stats() -> list[dict]:
    return _default().get_tool_stats()


def get_daily_stats() -> list[dict]:
    return _default().get_daily_stats()
