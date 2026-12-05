from abc import ABC, abstractmethod
from ..models import TaskRecord, check_tokens


class BaseAdapter(ABC):
    tool_name: str = ""

    @abstractmethod
    def parse(self, data: dict) -> TaskRecord:
        pass

    def estimate_tokens(self, text: str) -> int:
        if not isinstance(text, str):
            raise ValueError(f"text to estimate must be a string, got {type(text).__name__}")
        return len(text) // 4

    @staticmethod
    def _section(data: dict, *keys: str, default: dict) -> dict:
        """Return the first nested object found under keys, else default."""
        if not isinstance(data, dict):
            raise ValueError("usage data must be a JSON object")
        for key in keys:
            if key in data:
                if not isinstance(data[key], dict):
                    raise ValueError(f"'{key}' must be a JSON object")
                return data[key]
        return default

    @staticmethod
    def _first(usage: dict, *keys: str, default: int = 0) -> int:
        """Return the validated value of the first key present in usage, else default."""
        for key in keys:
            if key in usage:
                # validate here, before any arithmetic touches untrusted values
                return check_tokens(usage[key], key)
        return default

    def _record(self, prompt: int, completion: int, total: int | None = None) -> TaskRecord:
        return TaskRecord(
            tool=self.tool_name,
            prompt_tokens=prompt,
            completion_tokens=completion,
            total_tokens=total if total is not None else prompt + completion,
        )
