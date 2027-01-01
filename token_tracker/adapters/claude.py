from .usage import UsageAdapter


class ClaudeAdapter(UsageAdapter):
    tool_name = "claude"
    prompt_keys = ("input_tokens", "prompt_tokens")
    completion_keys = ("output_tokens", "completion_tokens")
