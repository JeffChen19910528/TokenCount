# Token Usage Tracker

[English](README.md) | **繁體中文**

一個整合式的命令列工具，用來追蹤多種 LLM 工具的 token 用量：**Claude Code**、**OpenAI Codex** 與 **Gemini CLI**。

## 專案結構

```
TokenCount/
├── tracker.py                   # CLI 進入點（add / summary / report / export）
├── requirements.txt
├── token_tracker/
│   ├── __init__.py
│   ├── models.py                # TaskRecord 資料類別（dataclass）
│   ├── registry.py              # Adapter 註冊表（register / get_adapter）
│   ├── storage.py               # SQLite 儲存後端  →  token_usage.db
│   ├── aggregator.py            # 依工具與日期彙總（唯一會存取 storage 的層級）
│   ├── reporter.py              # CLI 輸出、CSV / JSON 匯出（只透過 aggregator 取得資料）
│   └── adapters/
│       ├── __init__.py
│       ├── base.py              # BaseAdapter 抽象基底類別 + estimate_tokens() / _first() / _record() 輔助函式
│       ├── claude.py            # Anthropic（input_tokens / output_tokens）
│       ├── codex.py             # OpenAI   （prompt_tokens / completion_tokens）
│       └── gemini.py            # Google   （usageMetadata，缺少時改用估算）
├── examples/
│   ├── seed_demo.py             # 為三種工具插入範例紀錄
│   ├── claude_response.json
│   ├── codex_response.json
│   ├── gemini_response.json
│   └── gemini_no_usage.json     # 不含 usageMetadata 的 Gemini 回應（會觸發估算）
└── tests/                       # 40 個單元測試 — pytest
    ├── test_adapters.py         # 15 個測試：解析邏輯、備援處理、唯一 ID
    ├── test_storage.py          #  9 個測試：CRUD、篩選、統計累加
    ├── test_aggregator.py       #  5 個測試：各工具總量、依日期分組
    ├── test_registry.py         #  4 個測試：查詢、未知工具、自訂 adapter
    └── test_reporter.py         #  8 個測試：輸出格式、CSV/JSON、空資料庫
```

## 系統需求

- Python 3.10 以上
- 不需第三方套件（僅使用標準函式庫：`sqlite3`、`argparse`、`dataclasses`、`csv`、`json`）
- 執行測試需要 `pytest`

## 快速開始

```bash
# 建立示範資料
python examples/seed_demo.py

# 顯示所有工具的總覽
python tracker.py summary

# 單一工具的詳細報表
python tracker.py report --tool claude

# 手動新增一筆紀錄
python tracker.py add --tool claude --data '{"usage":{"input_tokens":1200,"output_tokens":400}}'
python tracker.py add --tool codex  --data '{"usage":{"prompt_tokens":800,"completion_tokens":300}}'
python tracker.py add --tool gemini --data '{"usageMetadata":{"promptTokenCount":600,"candidatesTokenCount":200}}'

# 匯出資料
python tracker.py export --format csv
python tracker.py export --format json --tool gemini

# 執行所有測試
python -m pytest tests/ -v
```

## CLI 指令

| 指令 | 說明 |
|---------|-------------|
| `tracker.py add --tool <name> --data <json>` | 記錄一筆 token 用量 |
| `tracker.py summary` | 各工具總量與每日明細 |
| `tracker.py report --tool <name>` | 單一工具的逐筆任務明細 |
| `tracker.py export --format csv\|json [--tool <name>]` | 匯出全部或篩選後的資料 |

## 輸入格式

### Claude（Anthropic API）
```json
{"usage": {"input_tokens": 1240, "output_tokens": 580}}
```

### Codex（OpenAI API）
```json
{"usage": {"prompt_tokens": 890, "completion_tokens": 310, "total_tokens": 1200}}
```

### Gemini（Google API）
```json
{"usageMetadata": {"promptTokenCount": 750, "candidatesTokenCount": 420, "totalTokenCount": 1170}}
```

如果缺少 `usageMetadata`，Gemini adapter 會依 `prompt` 與 `completion` 文字欄位，以 `len(text) / 4` 估算 token 數。

## 資料儲存

資料保存在 `token_usage.db`（SQLite），包含兩個資料表：

| 資料表 | 內容 |
|-------|---------|
| `tasks` | 每筆任務紀錄一列（task_id、tool、prompt/completion/total token 數、時間戳記） |
| `tool_stats` | 各工具的累計值（total_tokens、task_count），每次新增時更新 |

## 分層架構

每個模組只依賴它正下方的那一層：

```
reporter.py  →  aggregator.py  →  storage.py
```

`reporter.py` 不會直接匯入 `storage`，而是呼叫 `aggregator.list_tasks()` / `summarize()` / `tool_report()`。如此 CLI 輸出層便與持久化層解耦，更換儲存方式時不必改動報表程式。

## 新增工具

1. 建立 `token_tracker/adapters/mytool.py`，繼承 `BaseAdapter`
2. 設定 `tool_name = "mytool"`，並實作 `parse(data: dict) -> TaskRecord`
   - 使用 `self._first(usage, "key_a", "key_b")` 讀取可能有多種鍵名的欄位
   - 使用 `self._record(prompt, completion, total)` 建立 `TaskRecord`（當 `total` 為 `None` 時，以 `prompt + completion` 計算）
3. 在 `token_tracker/registry.py` 中註冊：
   ```python
   from .adapters.mytool import MyToolAdapter
   register(MyToolAdapter())
   ```
4. 在 `tests/test_adapters.py` 新增測試
