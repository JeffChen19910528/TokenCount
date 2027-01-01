import sys

from . import aggregator
from .exporters import EXPORTERS


def print_summary(source=aggregator) -> None:
    data = source.summarize()

    print("\n=== Token Usage Summary ===\n")
    if not data["tool_stats"]:
        print("  No data recorded yet.\n")
        return

    for stat in data["tool_stats"]:
        print(f"{stat['tool'].capitalize()}:")
        print(f"  Total Tokens: {stat['total_tokens']:,}")
        print(f"  Tasks:        {stat['task_count']}")
        print()

    if data["daily_stats"]:
        print("=== Daily Usage ===\n")
        current_date = None
        for row in data["daily_stats"]:
            if row["date"] != current_date:
                current_date = row["date"]
                print(f"  {current_date}:")
            print(f"    {row['tool']:<10} {row['total_tokens']:>10,} tokens  ({row['task_count']} tasks)")
        print()


def print_tool_report(tool: str, source=aggregator) -> None:
    totals = source.tool_totals(tool)
    print(f"\n=== Report: {tool.capitalize()} ===\n")
    print(f"Total Tasks:  {totals['task_count']:,}")
    print(f"Total Tokens: {totals['total_tokens']:,}\n")

    if not totals["task_count"]:
        print("  No tasks recorded.\n")
        return

    header = f"{'Task ID':<38}  {'Prompt':>10}  {'Completion':>12}  {'Total':>10}  Timestamp"
    print(header)
    print("-" * len(header))
    for t in source.iter_tasks(tool):
        print(
            f"{t['task_id']:<38}  {t['prompt_tokens']:>10,}  "
            f"{t['completion_tokens']:>12,}  {t['total_tokens']:>10,}  {t['timestamp']}"
        )
    print()


def export_data(fmt: str, tool: str | None = None, source=aggregator) -> None:
    writer = EXPORTERS.get(fmt)
    if writer is None:
        supported = " or ".join(f"'{name}'" for name in EXPORTERS)
        print(f"Unknown format '{fmt}'. Use {supported}.", file=sys.stderr)
        sys.exit(1)
    writer(source.iter_tasks(tool), sys.stdout)
