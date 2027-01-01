from .claude import ClaudeAdapter
from .codex import CodexAdapter
from .gemini import GeminiAdapter

# Registered automatically by token_tracker.registry, in this order.
DEFAULT_ADAPTERS = (ClaudeAdapter, CodexAdapter, GeminiAdapter)

__all__ = ["ClaudeAdapter", "CodexAdapter", "GeminiAdapter", "DEFAULT_ADAPTERS"]
