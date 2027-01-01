# Token Usage Tracker

A unified CLI tool for tracking token usage across multiple LLM tools: **Claude Code**, **OpenAI Codex**, and **Gemini CLI**.

## Project Structure

```
TokenCount/
├── tracker.py                   # CLI entry point (add / summary / report / export)
├── requirements.txt
├── token_tracker/
│   ├── __init__.py
│   ├── models.py                # TaskRecord dataclass
│   ├── registry.py              # Adapter registry (register / get_adapter)
│   ├── schema.py                # Tables, indexes, triggers and migration
│   ├── storage.py               # SQLiteTaskRepository  →  token_usage.db
│   ├── aggregator.py            # Query layer over any TaskReader (defaults to storage)
│   ├── exporters.py             # Streaming CSV / JSON writers
│   ├── reporter.py              # CLI output (goes through aggregator only)
│   └── adapters/
│       ├── __init__.py
│       ├── base.py              # BaseAdapter ABC + estimate_tokens() / _first() / _record() helpers
│       ├── usage.py             # UsageAdapter: declare key names only
│       ├── claude.py            # Anthropic  (input_tokens / output_tokens)
│       ├── codex.py             # OpenAI     (prompt_tokens / completion_tokens)
│       └── gemini.py            # Google     (usageMetadata, fallback estimation)
├── examples/
│   ├── seed_demo.py             # Insert sample records for all three tools
│   ├── claude_response.json
│   ├── codex_response.json
│   ├── gemini_response.json
│   └── gemini_no_usage.json     # Gemini without usageMetadata (triggers estimation)
└── tests/                       # unit tests — pytest
    ├── test_adapters.py         # parse logic, fallback, unique IDs
    ├── test_storage.py          # CRUD, filtering, rollup, paging, migration
    ├── test_aggregator.py       # tool totals, daily grouping
    ├── test_registry.py         # lookup, unknown tool, custom adapter
    └── test_reporter.py         # output format, CSV/JSON, empty DB
```

## Requirements

- Python 3.10+
- No third-party packages (stdlib only: `sqlite3`, `argparse`, `dataclasses`, `csv`, `json`)
- `pytest` for running tests

## Quick Start

```bash
# Seed demo data
python examples/seed_demo.py

# Show summary across all tools
python tracker.py summary

# Detailed report for one tool
python tracker.py report --tool claude

# Add a record manually
python tracker.py add --tool claude --data '{"usage":{"input_tokens":1200,"output_tokens":400}}'
python tracker.py add --tool codex  --data '{"usage":{"prompt_tokens":800,"completion_tokens":300}}'
python tracker.py add --tool gemini --data '{"usageMetadata":{"promptTokenCount":600,"candidatesTokenCount":200}}'

# Export data
python tracker.py export --format csv
python tracker.py export --format json --tool gemini

# Run all tests
python -m pytest tests/ -v
```

## CLI Commands

| Command | Description |
|---------|-------------|
| `tracker.py add --tool <name> --data <json>` | Record a token usage entry |
| `tracker.py summary` | Overall totals per tool + daily breakdown |
| `tracker.py report --tool <name>` | Per-task detail for one tool |
| `tracker.py export --format csv\|json [--tool <name>]` | Export all or filtered data |

## Input Formats

### Claude (Anthropic API)
```json
{"usage": {"input_tokens": 1240, "output_tokens": 580}}
```

### Codex (OpenAI API)
```json
{"usage": {"prompt_tokens": 890, "completion_tokens": 310, "total_tokens": 1200}}
```

### Gemini (Google API)
```json
{"usageMetadata": {"promptTokenCount": 750, "candidatesTokenCount": 420, "totalTokenCount": 1170}}
```

If `usageMetadata` is absent, the Gemini adapter estimates tokens using `len(text) / 4` from `prompt` and `completion` text fields.

## Storage

Data is persisted in `token_usage.db` (SQLite) with two tables:

| Table | Contents |
|-------|---------|
| `tasks` | One row per recorded task (task_id, tool, prompt/completion/total tokens, timestamp) |
| `daily_stats` | Totals per day and tool, kept in sync with `tasks` by triggers |

Databases from earlier versions are migrated automatically on first run: `daily_stats` is rebuilt from `tasks`. The old `tool_stats` table is left in place but no longer read or updated.

Cost, with *n* tasks, *d* days and *t* tools: `summary` is O(d·t) (plus a small sort) instead of O(n); report totals are O(d·t); `report` and `export` read rows in pages of 1,000 through an index, so memory no longer grows with the number of rows (SQLite's page cache is capped at 64 MB).

## Layering

Each module only depends on the layer directly beneath it:

```
reporter.py  →  aggregator.py  →  storage.py
```

`reporter.py` never imports `storage` directly — it calls `aggregator.list_tasks()` / `summarize()` / `tool_report()`. This keeps the CLI output layer decoupled from the persistence layer, so storage can change without touching reporting.

## Adding a New Tool

1. Create `token_tracker/adapters/mytool.py`:
   - If the API returns a `usage` object, extend `UsageAdapter` and set `tool_name`, `prompt_keys`, `completion_keys`
   - Otherwise extend `BaseAdapter`, set `tool_name` and implement `parse(data: dict) -> TaskRecord` (`self._first()` and `self._record()` help)
2. Add the class to `DEFAULT_ADAPTERS` in `token_tracker/adapters/__init__.py`
3. Add tests in `tests/test_adapters.py`
