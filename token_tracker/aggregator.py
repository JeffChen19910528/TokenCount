"""Query layer between reporting and persistence.

Every function accepts any ``TaskReader``; the default is the ``storage`` module.
"""
from collections.abc import Iterator
from typing import Protocol

from . import storage


class TaskReader(Protocol):
    def iter_tasks(self, tool: str | None = None) -> Iterator[dict]: ...
    def get_tool_totals(self, tool: str) -> dict: ...
    def get_tool_stats(self) -> list[dict]: ...
    def get_daily_stats(self) -> list[dict]: ...


def summarize(repo: TaskReader = storage) -> dict:
    return {
        "tool_stats": repo.get_tool_stats(),
        "daily_stats": repo.get_daily_stats(),
    }


def tool_totals(tool: str, repo: TaskReader = storage) -> dict:
    return {"tool": tool, **repo.get_tool_totals(tool)}


def iter_tasks(tool: str | None = None, repo: TaskReader = storage) -> Iterator[dict]:
    return repo.iter_tasks(tool)


def list_tasks(tool: str | None = None, repo: TaskReader = storage) -> list[dict]:
    return list(iter_tasks(tool, repo))


def tool_report(tool: str, repo: TaskReader = storage) -> dict:
    return {**tool_totals(tool, repo), "tasks": list_tasks(tool, repo)}
