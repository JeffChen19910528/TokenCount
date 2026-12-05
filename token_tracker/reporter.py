import csv
import json
import sys

from .aggregator import FIELDS, summarize, stream_tool_report, stream_tasks

# a spreadsheet treats a cell starting with one of these as a formula
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _printable(value: object) -> str:
    """Escape control characters so stored text cannot drive the terminal."""
    text = str(value)
    if text.isprintable():
        return text
    return "".join(c if c.isprintable() else repr(c)[1:-1] for c in text)


def _csv_safe(value: object) -> object:
    if isinstance(value, str) and value.startswith(_FORMULA_PREFIXES):
        return "'" + value
    return value


def print_summary() -> None:
    data = summarize()

    print("\n=== Token Usage Summary ===\n")
    if not data["tool_stats"]:
        print("  No data recorded yet.\n")
        return

    for stat in data["tool_stats"]:
        print(f"{_printable(stat['tool']).capitalize()}:")
        print(f"  Total Tokens: {stat['total_tokens']:,}")
        print(f"  Tasks:        {stat['task_count']}")
        print()

    if data["daily_stats"]:
        print("=== Daily Usage ===\n")
        current_date = None
        for row in data["daily_stats"]:
            if row["date"] != current_date:
                current_date = row["date"]
                print(f"  {_printable(current_date)}:")
            print(f"    {_printable(row['tool']):<10} {row['total_tokens']:>10,} tokens"
                  f"  ({row['task_count']} tasks)")
        print()


def print_tool_report(tool: str, limit: int | None = None) -> None:
    with stream_tool_report(tool, limit) as data:
        print(f"\n=== Report: {data['tool'].capitalize()} ===\n")
        print(f"Total Tasks:  {data['task_count']:,}")
        print(f"Total Tokens: {data['total_tokens']:,}\n")

        if not data["task_count"]:
            print("  No tasks recorded.\n")
            return

        header = f"{'Task ID':<38}  {'Prompt':>10}  {'Completion':>12}  {'Total':>10}  Timestamp"
        print(header)
        print("-" * len(header))
        write = sys.stdout.write
        for task_id, _, prompt, completion, total, timestamp in data["tasks"]:
            write(f"{_printable(task_id):<38}  {prompt:>10,}  "
                  f"{completion:>12,}  {total:>10,}  {_printable(timestamp)}\n")
        print()


def _write_csv(tasks) -> None:
    writer = csv.writer(sys.stdout)
    writer.writerow(FIELDS)
    writer.writerows(
        (_csv_safe(task_id), _csv_safe(tool), prompt, completion, total, _csv_safe(timestamp))
        for task_id, tool, prompt, completion, total, timestamp in tasks
    )


def _write_json(tasks) -> None:
    """Stream an array formatted exactly like json.dumps(list, indent=2)."""
    write = sys.stdout.write
    encode = json.encoder.encode_basestring_ascii
    separator = "[\n"
    for task_id, tool, prompt, completion, total, timestamp in tasks:
        # hand-formatted: the schema is fixed, and json.dumps(indent=...) is slow
        write(f'{separator}  {{\n'
              f'    "task_id": {encode(task_id)},\n'
              f'    "tool": {encode(tool)},\n'
              f'    "prompt_tokens": {prompt:d},\n'
              f'    "completion_tokens": {completion:d},\n'
              f'    "total_tokens": {total:d},\n'
              f'    "timestamp": {encode(timestamp)}\n'
              f'  }}')
        separator = ",\n"
    write("[]\n" if separator == "[\n" else "\n]\n")


def export_data(fmt: str, tool: str | None = None) -> None:
    writers = {"csv": _write_csv, "json": _write_json}
    if fmt not in writers:
        print(f"Unknown format '{fmt}'. Use 'csv' or 'json'.", file=sys.stderr)
        sys.exit(1)
    with stream_tasks(tool) as tasks:
        writers[fmt](tasks)
