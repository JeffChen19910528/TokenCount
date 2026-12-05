from dataclasses import dataclass, field
from datetime import datetime, timezone
import re
import uuid

# Upper bound per field. Far above any real API response, and low enough that
# SQLite's 64-bit SUM cannot overflow before ~9 million maximal records.
MAX_TOKENS = 10**12

_TOOL_RE = re.compile(r"[A-Za-z0-9_.-]{1,64}")
_TASK_ID_RE = re.compile(r"[A-Za-z0-9_.:-]{1,128}")


def check_tokens(value: object, name: str) -> int:
    """Return value if it is a valid token count, else raise ValueError."""
    # bool is a subclass of int, so it has to be rejected explicitly
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError(f"{name} must be an integer, got {type(value).__name__}")
    if not 0 <= value <= MAX_TOKENS:
        raise ValueError(f"{name} must be between 0 and {MAX_TOKENS:,}")
    return value


@dataclass
class TaskRecord:
    tool: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    task_id: str = field(default_factory=lambda: str(uuid.uuid4()))

    def __post_init__(self) -> None:
        for name in ("prompt_tokens", "completion_tokens", "total_tokens"):
            check_tokens(getattr(self, name), name)
        if not isinstance(self.tool, str) or not _TOOL_RE.fullmatch(self.tool):
            raise ValueError("tool must be 1-64 characters of A-Z a-z 0-9 _ . -")
        if not isinstance(self.task_id, str) or not _TASK_ID_RE.fullmatch(self.task_id):
            raise ValueError("task_id must be 1-128 characters of A-Z a-z 0-9 _ . : -")
        if not isinstance(self.timestamp, str):
            raise ValueError("timestamp must be an ISO 8601 string")
        datetime.fromisoformat(self.timestamp)  # raises ValueError if malformed
