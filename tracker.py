#!/usr/bin/env python3
"""Multi-LLM Token Usage Tracker CLI."""
import argparse
import json
import sqlite3
import sys

from token_tracker import registry, storage, reporter


def cmd_add(args: argparse.Namespace) -> None:
    adapter = registry.get_adapter(args.tool)
    data = json.loads(args.data) if args.data else {}
    record = adapter.parse(data)
    storage.save_task(record)
    print(f"Saved  task_id={record.task_id}  tool={record.tool}  tokens={record.total_tokens:,}")


def parse_lines(adapter, lines):
    """Parse JSON Lines input, naming the line number of the first bad entry."""
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            yield adapter.parse(json.loads(line))
        except RecursionError:
            raise ValueError(f"line {number}: JSON is nested too deeply") from None
        except ValueError as exc:
            raise ValueError(f"line {number}: {exc}") from None


def cmd_import(args: argparse.Namespace) -> None:
    adapter = registry.get_adapter(args.tool)
    # utf-8-sig also accepts the BOM that Windows PowerShell writes
    if args.file == "-":
        lines = sys.stdin.buffer.read().decode("utf-8-sig").split("\n")
        count = storage.save_tasks(parse_lines(adapter, lines))
    else:
        with open(args.file, encoding="utf-8-sig") as handle:
            count = storage.save_tasks(parse_lines(adapter, handle))
    print(f"Imported {count:,} tasks  tool={args.tool}")


def cmd_summary(args: argparse.Namespace) -> None:
    reporter.print_summary()


def cmd_report(args: argparse.Namespace) -> None:
    reporter.print_tool_report(args.tool, args.limit)


def cmd_export(args: argparse.Namespace) -> None:
    reporter.export_data(args.format, getattr(args, "tool", None))


def positive_int(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be 1 or greater")
    return value


def build_parser() -> argparse.ArgumentParser:
    tools = registry.available_tools()
    parser = argparse.ArgumentParser(
        prog="tracker",
        description="Multi-LLM Token Usage Tracker",
    )
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")

    # add
    p = sub.add_parser("add", help="Record a token usage entry")
    p.add_argument("--tool", required=True, choices=tools, help="LLM tool name")
    p.add_argument("--data", help='JSON string with usage data (e.g. \'{"usage":{"input_tokens":100,"output_tokens":50}}\')')
    p.set_defaults(func=cmd_add)

    # import
    p = sub.add_parser("import", help="Record many entries from a JSON Lines file")
    p.add_argument("--tool", required=True, choices=tools, help="LLM tool name")
    p.add_argument("--file", required=True, help="One JSON object per line; '-' reads stdin")
    p.set_defaults(func=cmd_import)

    # summary
    p = sub.add_parser("summary", help="Show overall token usage summary")
    p.set_defaults(func=cmd_summary)

    # report
    p = sub.add_parser("report", help="Show detailed report for a specific tool")
    p.add_argument("--tool", required=True, choices=tools)
    p.add_argument("--limit", type=positive_int, help="Show only the newest N tasks")
    p.set_defaults(func=cmd_report)

    # export
    p = sub.add_parser("export", help="Export all data to CSV or JSON")
    p.add_argument("--format", required=True, choices=["csv", "json"])
    p.add_argument("--tool", choices=tools, help="Filter by tool (optional)")
    p.set_defaults(func=cmd_export)

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        sys.exit(0)
    try:
        storage.init_db()
        args.func(args)
    except RecursionError:
        sys.exit("error: JSON is nested too deeply")
    except (ValueError, OSError, sqlite3.Error) as exc:  # includes invalid JSON
        sys.exit(f"error: {exc}")


if __name__ == "__main__":
    main()
