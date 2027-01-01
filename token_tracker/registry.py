from .adapters import DEFAULT_ADAPTERS
from .adapters.base import BaseAdapter

_registry: dict[str, BaseAdapter] = {}


def register(adapter: BaseAdapter) -> None:
    _registry[adapter.tool_name] = adapter


def get_adapter(tool_name: str) -> BaseAdapter:
    if tool_name not in _registry:
        raise ValueError(f"Unknown tool '{tool_name}'. Available: {available_tools()}")
    return _registry[tool_name]


def available_tools() -> list[str]:
    return list(_registry.keys())


for _adapter_class in DEFAULT_ADAPTERS:
    register(_adapter_class())
