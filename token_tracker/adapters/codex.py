from .usage import UsageAdapter


class CodexAdapter(UsageAdapter):
    tool_name = "codex"
    prompt_keys = ("prompt_tokens",)
    completion_keys = ("completion_tokens",)
