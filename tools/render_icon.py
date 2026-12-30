"""Regenerate CascadePic's PNG and multi-resolution Windows icon from the SVG."""

from pathlib import Path

from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

ROOT = Path(__file__).resolve().parents[1]
ICONS = ROOT / "src/waterfall_viewer/resources/icons"


def render() -> None:
    renderer = QSvgRenderer(str(ICONS / "app_logo.svg"))
    if not renderer.isValid():
        raise ValueError("Invalid logo")
    surface = QImage(2048, 2048, QImage.Format.Format_RGBA8888)
    surface.fill(Qt.GlobalColor.transparent)
    with QPainter(surface) as painter:
        renderer.render(painter)
    icon = Image.frombytes("RGBA", (2048, 2048), bytes(surface.constBits()))
    icon = icon.resize((512, 512), Image.Resampling.LANCZOS)
    icon.save(ICONS / "app_logo.png")
    icon.save(ROOT / "docs/app_logo.png")
    sizes = [(size, size) for size in (16, 20, 24, 32, 40, 48, 64, 128, 256)]
    icon.save(ICONS / "app_logo.ico", sizes=sizes)


if __name__ == "__main__":
    render()
