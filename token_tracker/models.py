from dataclasses import dataclass, field
from datetime import datetime, timezone
import uuid


@dataclass
class TaskRecord:
    tool: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    model: str = field(default="", kw_only=True)
    cached_tokens: int = field(default=0, kw_only=True)  # part of prompt_tokens
    source: str = field(default="manual", kw_only=True)  # "manual" or "monitor"
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    task_id: str = field(default_factory=lambda: str(uuid.uuid4()))
