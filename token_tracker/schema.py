"""SQLite schema and migration.

``daily_stats`` is a rollup of ``tasks`` kept in sync by triggers, so summaries
cost O(days x tools) instead of O(tasks).
"""
import sqlite3

SCHEMA_VERSION = 1

_ADD_NEW_ROW = """
    INSERT INTO daily_stats (date, tool, total_tokens, task_count)
    VALUES (substr(NEW.timestamp,1,10), NEW.tool, NEW.total_tokens, 1)
    ON CONFLICT(date, tool) DO UPDATE SET
        total_tokens = total_tokens + excluded.total_tokens,
        task_count   = task_count + 1;
"""

_REMOVE_OLD_ROW = """
    UPDATE daily_stats
       SET total_tokens = total_tokens - OLD.total_tokens,
           task_count   = task_count - 1
     WHERE date = substr(OLD.timestamp,1,10) AND tool = OLD.tool;
    DELETE FROM daily_stats
     WHERE date = substr(OLD.timestamp,1,10) AND tool = OLD.tool AND task_count = 0;
"""

_MIGRATION = (
    """
    CREATE TABLE IF NOT EXISTS tasks (
        task_id           TEXT PRIMARY KEY,
        tool              TEXT NOT NULL,
        prompt_tokens     INTEGER NOT NULL,
        completion_tokens INTEGER NOT NULL,
        total_tokens      INTEGER NOT NULL,
        timestamp         TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS daily_stats (
        date         TEXT NOT NULL,
        tool         TEXT NOT NULL,
        total_tokens INTEGER NOT NULL,
        task_count   INTEGER NOT NULL,
        PRIMARY KEY (date, tool)
    ) WITHOUT ROWID
    """,
    # Both indexes serve "newest first" paging without a sort step.
    "CREATE INDEX IF NOT EXISTS idx_tasks_tool_time ON tasks(tool, timestamp, task_id)",
    "CREATE INDEX IF NOT EXISTS idx_tasks_time ON tasks(timestamp, task_id)",
    "DROP INDEX IF EXISTS idx_tasks_tool",
    "DROP INDEX IF EXISTS idx_tasks_date",
    f"CREATE TRIGGER IF NOT EXISTS trg_tasks_insert AFTER INSERT ON tasks BEGIN {_ADD_NEW_ROW} END",
    f"CREATE TRIGGER IF NOT EXISTS trg_tasks_delete AFTER DELETE ON tasks BEGIN {_REMOVE_OLD_ROW} END",
    f"CREATE TRIGGER IF NOT EXISTS trg_tasks_update AFTER UPDATE ON tasks BEGIN {_REMOVE_OLD_ROW} {_ADD_NEW_ROW} END",
    # Backfill from databases created before the rollup existed.
    "DELETE FROM daily_stats",
    """
    INSERT INTO daily_stats (date, tool, total_tokens, task_count)
    SELECT substr(timestamp,1,10), tool, SUM(total_tokens), COUNT(*)
      FROM tasks
     GROUP BY 1, 2
    """,
    f"PRAGMA user_version = {SCHEMA_VERSION}",
)


def _version(conn: sqlite3.Connection) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


def migrate(conn: sqlite3.Connection) -> None:
    """Bring the database up to date. ``conn`` must be in autocommit mode."""
    if _version(conn) >= SCHEMA_VERSION:
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        # Re-check: another process may have migrated while we waited for the lock.
        if _version(conn) < SCHEMA_VERSION:
            for statement in _MIGRATION:
                conn.execute(statement)
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
