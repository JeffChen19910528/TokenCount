# Token Usage Tracker

**English** | [繁體中文](README.zh-TW.md)

A unified CLI tool for tracking token usage across multiple LLM tools: **Claude Code**, **OpenAI Codex**, and **Gemini CLI**.

## Background Monitoring & Dashboard

```bash
python tracker.py start     # run in the background and open the dashboard
python tracker.py status    # is it running?
python tracker.py stop      # stop it
```

**Closing the dashboard stops the monitor.** Once every dashboard tab is closed, the background process exits within a few seconds. It also exits if no dashboard is opened within 60 seconds of starting, and the dashboard has a stop button. The dashboard is at <http://127.0.0.1:8765/>. (`python tracker.py serve` runs it in the foreground; `--port` and `--interval` are optional.)

The monitor reads the local logs each tool already writes, every 3 seconds. No API keys or proxy are needed.

| Tool | Log location | Status |
|------|--------------|--------|
| Claude Code | `~/.claude/projects/**/*.jsonl` | Verified against real logs |
| OpenAI Codex | `~/.codex/sessions/**/*.jsonl` | Verified against real logs |
| Gemini CLI | `~/.gemini/tmp/*/chats/` | Covered by unit tests only, not verified against real usage data |

- Only token counts, model names, message/session ids and timestamps are stored, never conversation text.
- The server listens on `127.0.0.1` only.
- The first scan reads all existing history and can take around a minute; rescans never double count.
- "Input" excludes cache reads, which are shown separately and can be left out of the totals with a checkbox.
- Only usage written to these local logs is counted. Web and desktop chat apps and direct API calls are not.
- The monitor never starts by itself; run `start` when you want it.
- Errors are written to `tracker.log`.

## Project Structure

```
TokenCount/
├── tracker.py                   # CLI entry point (add / summary / report / export)
├── requirements.txt
├── token_tracker/
│   ├── __init__.py
│   ├── models.py                # TaskRecord dataclass
│   ├── registry.py              # Adapter registry (register / get_adapter)
│   ├── storage.py               # SQLite backend  →  token_usage.db
│   ├── aggregator.py            # Per-tool and daily aggregation (only layer that touches storage)
│   ├── monitor.py               # Reads local AI tool logs
│   ├── server.py                # Dashboard server, background start / stop
│   ├── dashboard.html           # Live dashboard page
│   ├── reporter.py              # CLI output, CSV / JSON export (goes through aggregator only)
│   └── adapters/
│       ├── __init__.py
│       ├── base.py              # BaseAdapter ABC + estimate_tokens() / _first() / _record() helpers
│       ├── claude.py            # Anthropic  (input_tokens / output_tokens)
│       ├── codex.py             # OpenAI     (prompt_tokens / completion_tokens)
│       └── gemini.py            # Google     (usageMetadata, fallback estimation)
├── examples/
│   ├── seed_demo.py             # Insert sample records for all three tools
│   ├── claude_response.json
│   ├── codex_response.json
│   ├── gemini_response.json
│   └── gemini_no_usage.json     # Gemini without usageMetadata (triggers estimation)
└── tests/                       # 50 unit tests — pytest
    ├── test_adapters.py         # 15 tests: parse logic, fallback, unique IDs
    ├── test_monitor.py          # 10 tests: log parsing, no double counting, server, auto-stop
    ├── test_storage.py          #  9 tests: CRUD, filtering, stats accumulation
    ├── test_aggregator.py       #  5 tests: tool totals, daily grouping
    ├── test_registry.py         #  4 tests: lookup, unknown tool, custom adapter
    └── test_reporter.py         #  8 tests: output format, CSV/JSON, empty DB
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
| `tracker.py start` / `stop` / `status` | Manage the background monitor and dashboard |
| `tracker.py serve` | Run the monitor and dashboard in the foreground |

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
| `tasks` | One row per recorded task (task_id, tool, prompt/completion/total tokens, timestamp, model, cached_tokens, source) |
| `tool_stats` | Running totals per tool (total_tokens, task_count) — updated on every insert |

## Layering

Each module only depends on the layer directly beneath it:

```
reporter.py  →  aggregator.py  →  storage.py
```

`reporter.py` never imports `storage` directly — it calls `aggregator.list_tasks()` / `summarize()` / `tool_report()`. This keeps the CLI output layer decoupled from the persistence layer, so storage can change without touching reporting.

## Adding a New Tool

1. Create `token_tracker/adapters/mytool.py` extending `BaseAdapter`
2. Set `tool_name = "mytool"` and implement `parse(data: dict) -> TaskRecord`
   - Use `self._first(usage, "key_a", "key_b")` to read a field under multiple possible key names
   - Use `self._record(prompt, completion, total)` to build the `TaskRecord` (computes `total` from `prompt + completion` when `total` is `None`)
3. Register it in `token_tracker/registry.py`:
   ```python
   from .adapters.mytool import MyToolAdapter
   register(MyToolAdapter())
   ```
4. Add tests in `tests/test_adapters.py`
