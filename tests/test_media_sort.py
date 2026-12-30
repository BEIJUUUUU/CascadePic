from pathlib import Path

from waterfall_viewer.models.media_item import MediaItem
from waterfall_viewer.services.media_sort import SortMode, sort_media_items


def _item(name: str, created: int = 0, modified: int = 0) -> MediaItem:
    return MediaItem(
        Path(name),
        width=100,
        height=100,
        created_ns=created,
        modified_ns=modified,
    )


def test_name_sort_uses_natural_number_order() -> None:
    items = [_item("photo10.jpg"), _item("photo2.jpg"), _item("photo1.jpg")]

    result = sort_media_items(items, SortMode.NAME)

    assert [item.path.name for item in result] == [
        "photo1.jpg",
        "photo2.jpg",
        "photo10.jpg",
    ]


def test_modified_sort_places_newest_first() -> None:
    items = [_item("old.jpg", modified=10), _item("new.jpg", modified=30)]

    result = sort_media_items(items, SortMode.MODIFIED)

    assert [item.path.name for item in result] == ["new.jpg", "old.jpg"]


def test_created_sort_places_newest_first() -> None:
    items = [_item("old.jpg", created=10), _item("new.jpg", created=30)]

    result = sort_media_items(items, SortMode.CREATED)

    assert [item.path.name for item in result] == ["new.jpg", "old.jpg"]


def test_sort_directions_and_natural_ties():
    a = MediaItem(Path("2.png"), 640, 360, file_size=10, created_ns=30)
    b = MediaItem(Path("10.JPG"), 400, 300, file_size=100, created_ns=30)
    c = MediaItem(Path("3.jpg"), 100, 100, file_size=100, created_ns=10)
    items = [b, c, a]
    assert sort_media_items(items, SortMode.CREATED) == [a, b, c]
    assert sort_media_items(items, SortMode.CREATED, descending=False) == [c, a, b]
    assert sort_media_items(items, SortMode.SIZE) == [c, b, a]
    assert sort_media_items(items, SortMode.PIXELS) == [a, b, c]
    assert sort_media_items(items, SortMode.FORMAT) == [c, b, a]
    assert sort_media_items(items, SortMode.NAME, descending=True) == [b, c, a]
    assert items == [b, c, a]


def test_duration_keeps_photos_and_unknown_lengths_last():
    from waterfall_viewer.models.media_item import MediaKind

    short = MediaItem(Path("b.mp4"), 90, 90, duration_ms=1000, kind=MediaKind.VIDEO)
    long = MediaItem(Path("c.mp4"), 90, 90, duration_ms=5000, kind=MediaKind.VIDEO)
    unknown = MediaItem(Path("d.mp4"), 90, 90, kind=MediaKind.VIDEO)
    photo = _item("a.png")
    items = [unknown, photo, short, long]
    assert sort_media_items(items, SortMode.DURATION) == [long, short, photo, unknown]
    assert sort_media_items(items, SortMode.DURATION, descending=False) == [
        short,
        long,
        photo,
        unknown,
    ]
