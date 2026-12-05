from contextlib import contextmanager

from .storage import FIELDS, get_tasks, get_tool_stats, get_daily_stats, snapshot

__all__ = ["FIELDS", "summarize", "tool_report", "stream_tool_report", "list_tasks",
           "stream_tasks"]


def summarize() -> dict:
    return {
        "tool_stats": get_tool_stats(),
        "daily_stats": get_daily_stats(),
    }


@contextmanager
def stream_tool_report(tool: str, limit: int | None = None):
    """Tool report whose "tasks" is a lazy iterator, valid inside the with block."""
    with snapshot() as view:
        stat = view.tool_stat(tool)
        yield {
            "tool": tool,
            "task_count": stat["task_count"],
            "total_tokens": stat["total_tokens"],
            "tasks": view.iter_tasks(tool, limit),
        }


def tool_report(tool: str) -> dict:
    with stream_tool_report(tool) as report:
        report["tasks"] = [dict(t) for t in report["tasks"]]
    return report


@contextmanager
def stream_tasks(tool: str | None = None):
    with snapshot() as view:
        yield view.iter_tasks(tool)


def list_tasks(tool: str | None = None) -> list[dict]:
    return get_tasks(tool)
