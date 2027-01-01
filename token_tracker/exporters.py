"""Streaming export formats. Add a writer to ``EXPORTERS`` to support a new one."""
import csv
import json
from collections.abc import Callable, Iterable
from itertools import islice
from typing import TextIO

from .models import TASK_COLUMNS

JSON_BATCH = 1000


def write_csv(tasks: Iterable[dict], out: TextIO) -> None:
    writer = csv.DictWriter(out, fieldnames=TASK_COLUMNS)
    writer.writeheader()
    writer.writerows(tasks)


def write_json(tasks: Iterable[dict], out: TextIO) -> None:
    """Same output as ``json.dumps(list(tasks), indent=2)``, one batch at a time."""
    separator = "[\n"
    tasks = iter(tasks)
    while batch := list(islice(tasks, JSON_BATCH)):
        # Strip the batch's own "[\n" and "\n]" so batches join into one array.
        out.write(separator + json.dumps(batch, indent=2)[2:-2])
        separator = ",\n"
    out.write("[]\n" if separator == "[\n" else "\n]\n")


EXPORTERS: dict[str, Callable[[Iterable[dict], TextIO], None]] = {
    "csv": write_csv,
    "json": write_json,
}
