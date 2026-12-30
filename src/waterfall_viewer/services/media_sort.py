from __future__ import annotations

import re
from enum import StrEnum

from waterfall_viewer.models.media_item import MediaItem


class SortMode(StrEnum):
    NAME = "name"
    MODIFIED = "modified"
    CREATED = "created"
    SIZE = "size"
    FORMAT = "format"
    PIXELS = "pixels"
    DURATION = "duration"

    @property
    def descending(self) -> bool:
        return self not in (SortMode.NAME, SortMode.FORMAT)


def sort_media_items(
    items: list[MediaItem], mode: SortMode, *, descending: bool | None = None
) -> list[MediaItem]:
    """Break ties by natural filename; unknown durations always come last."""
    reverse = mode.descending if descending is None else descending
    ordered = sorted(
        items,
        key=lambda item: _natural_name_key(item.path.name),
        reverse=mode is SortMode.NAME and reverse,
    )
    if mode is SortMode.NAME:
        return ordered
    keys = {
        SortMode.MODIFIED: lambda item: item.modified_ns,
        SortMode.CREATED: lambda item: item.created_ns,
        SortMode.SIZE: lambda item: item.file_size,
        SortMode.FORMAT: lambda item: item.path.suffix.casefold(),
        SortMode.PIXELS: lambda item: item.width * item.height,
        SortMode.DURATION: lambda item: item.duration_ms or 0,
    }
    ordered.sort(key=keys[mode], reverse=reverse)
    if mode is SortMode.DURATION and not reverse:
        ordered.sort(key=lambda item: not item.duration_ms)
    return ordered


def _natural_name_key(name: str) -> tuple[tuple[int, int | str], ...]:
    parts = re.split(r"(\d+)", name.casefold())
    return tuple((0, int(part)) if part.isdigit() else (1, part) for part in parts if part)
