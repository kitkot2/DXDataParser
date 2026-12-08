"""Progress and cancellation shared by the conversion entry points."""

import shutil
from collections.abc import Callable
from typing import BinaryIO


FileProgress = Callable[[int, int], None]


class ConversionCancelled(Exception):
    """The current conversion was stopped by its caller."""


def copy_payload(
    source: BinaryIO, target: BinaryIO, size: int, on_progress: FileProgress | None
) -> None:
    if on_progress is None:
        shutil.copyfileobj(source, target)
        return

    written = 0
    on_progress(written, size)
    while block := source.read(1024 * 1024):
        target.write(block)
        written += len(block)
        on_progress(written, size)
