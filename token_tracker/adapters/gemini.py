from .base import BaseAdapter
from ..models import TaskRecord


class GeminiAdapter(BaseAdapter):
    tool_name = "gemini"

    def parse(self, data: dict) -> TaskRecord:
        meta = self._section(data, "usageMetadata", "usage", default={})
        prompt = self._first(meta, "promptTokenCount", "prompt_tokens")
        completion = self._first(meta, "candidatesTokenCount", "completion_tokens")
        total = self._first(meta, "totalTokenCount", "total_tokens") or prompt + completion

        # Fallback: estimate from raw text when no usage metadata present
        if total == 0:
            prompt = self.estimate_tokens(data.get("prompt", ""))
            completion = self.estimate_tokens(data.get("completion", ""))
            total = prompt + completion

        return self._record(prompt, completion, total)
