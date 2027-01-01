# Token Usage Tracker

[English](README.md) | **繁體中文**

一個整合式的命令列工具，用來追蹤多種 LLM 工具的 token 用量：**Claude Code**、**OpenAI Codex** 與 **Gemini CLI**。

## 背景監控與儀錶板

```bash
python tracker.py start     # 在背景啟動並開啟儀錶板
python tracker.py status    # 查看是否執行中
python tracker.py stop      # 停止
```

**關閉儀錶板就會停止監控。**所有儀錶板分頁關閉後，背景程式會在幾秒內結束；啟動後 60 秒內沒有開啟儀錶板也會結束；儀錶板上另有「停止監控」按鈕。儀錶板網址為 <http://127.0.0.1:8765/>。（`python tracker.py serve` 會在前景執行；`--port` 與 `--interval` 為選填。）

監控程式每 3 秒讀取一次各工具原本就會寫入的本機紀錄，不需要 API 金鑰或代理伺服器。

| 工具 | 紀錄位置 | 驗證狀態 |
|------|----------|----------|
| Claude Code | `~/.claude/projects/**/*.jsonl` | 已用真實紀錄核對 |
| OpenAI Codex | `~/.codex/sessions/**/*.jsonl` | 已用真實紀錄核對 |
| Gemini CLI | `~/.gemini/tmp/*/chats/` | 僅有單元測試，尚未用真實用量資料驗證 |

- 只儲存 token 數、模型名稱、訊息／工作階段 ID 與時間戳記，不儲存對話內容。
- 伺服器只監聽 `127.0.0.1`。
- 首次掃描會讀取所有既有紀錄，可能需要約一分鐘；重新掃描不會重複計算。
- 「輸入」不含快取讀取；快取讀取另外顯示，也可以用核取方塊排除在總數之外。
- 只計算寫入上述本機紀錄的用量，不包含網頁版、桌面版聊天與直接呼叫 API。
- 監控程式不會自行啟動，需要時再執行 `start`。
- 錯誤訊息寫在 `tracker.log`。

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
│   ├── monitor.py               # 讀取本機 AI 工具紀錄
│   ├── server.py                # 儀錶板伺服器、背景啟動與停止
│   ├── dashboard.html           # 即時儀錶板頁面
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
└── tests/                       # 50 個單元測試 — pytest
    ├── test_adapters.py         # 15 個測試：解析邏輯、備援處理、唯一 ID
    ├── test_monitor.py          # 10 個測試：紀錄解析、不重複計算、伺服器、自動停止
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
| `tracker.py start` / `stop` / `status` | 管理背景監控與儀錶板 |
| `tracker.py serve` | 在前景執行監控與儀錶板 |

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
| `tasks` | 每筆任務紀錄一列（task_id、tool、prompt/completion/total token 數、時間戳記、model、cached_tokens、source） |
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
