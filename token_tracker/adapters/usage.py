from .base import BaseAdapter
from ..models import TaskRecord


class UsageAdapter(BaseAdapter):
    """For APIs that report counts in a ``usage`` object (or at the top level).

    Subclasses only declare which keys hold each count.
    """

    prompt_keys: tuple[str, ...] = ()
    completion_keys: tuple[str, ...] = ()

    def parse(self, data: dict) -> TaskRecord:
        usage = data.get("usage", data)
        return self._record(
            self._first(usage, *self.prompt_keys),
            self._first(usage, *self.completion_keys),
            usage.get("total_tokens"),
        )
