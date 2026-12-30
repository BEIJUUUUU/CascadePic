"""Gallery and viewer navigation, shared by all three media pages."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QAction, QIcon, QKeySequence, QPainter
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from waterfall_viewer.services.media_sort import SortMode
from waterfall_viewer.ui.jump_slider import JumpSlider

ICONS = Path(__file__).parent.parent / "resources" / "icons"


def icon(name: str) -> QIcon:
    return QIcon(str(ICONS / f"{name}.svg"))


class ElidedLabel(QLabel):
    """Elide long file names visually but keep the original text accessible."""

    def __init__(self, name: str):
        super().__init__()
        self.setObjectName(name)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setTextFormat(Qt.TextFormat.PlainText)

    def paintEvent(self, event) -> None:  # noqa: N802
        with QPainter(self) as painter:
            area = self.contentsRect()
            text = self.fontMetrics().elidedText(
                self.text(), Qt.TextElideMode.ElideMiddle, area.width()
            )
            painter.setPen(self.palette().windowText().color())
            painter.drawText(area, self.alignment(), text)


class Welcome(QWidget):
    def __init__(self, parent: QWidget):
        super().__init__(parent)
        box = QVBoxLayout(self)
        box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.setSpacing(0)
        mark = QLabel()
        mark.setPixmap(icon("app_logo").pixmap(QSize(108, 108), self.devicePixelRatioF()))
        self.title = QLabel("流瀑看图")
        self.title.setObjectName("welcomeTitle")
        self.hint = QLabel("将文件夹、图片或视频拖到这里")
        self.hint.setObjectName("welcomeHint")
        for widget, space in [(mark, 18), (self.title, 7), (self.hint, 26)]:
            box.addWidget(widget, alignment=Qt.AlignmentFlag.AlignCenter)
            box.addSpacing(space)
        actions = QHBoxLayout()
        actions.setSpacing(12)
        self.folder = QPushButton("打开文件夹")
        self.folder.setObjectName("primary")
        self.file = QPushButton("选择文件")
        for button in (self.folder, self.file):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFixedSize(122, 38)
            actions.addWidget(button)
        box.addLayout(actions)
        box.addSpacing(62)


class GalleryHeader(QToolBar):
    def __init__(self, parent):
        super().__init__("浏览工具", parent)
        self.setObjectName("mainToolbar")
        self.setMovable(False)
        self.setFloatable(False)
        self.setIconSize(QSize(20, 20))
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.setFixedHeight(66)
        self._gallery: list[QAction] = []
        self._viewer: list[QAction] = []
        self._photos: list[QAction] = []

        self.mark = QLabel()
        self.mark.setPixmap(icon("app_logo").pixmap(QSize(36, 36), self.devicePixelRatioF()))
        self.mark.setContentsMargins(15, 0, 0, 0)
        self.mark.setFixedWidth(57)
        self.addWidget(self.mark)
        identity = QWidget()
        layout = QVBoxLayout(identity)
        layout.setContentsMargins(0, 0, 5, 0)
        layout.setSpacing(0)
        layout.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        self.title = ElidedLabel("albumName")
        self.subtitle = ElidedLabel("albumDetails")
        layout.addWidget(self.title)
        layout.addWidget(self.subtitle)
        identity.setMinimumWidth(88)
        identity.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.addWidget(identity)

        self.sort_combo = QComboBox()
        self.sort_combo.setAccessibleName("排序依据")
        self.sort_combo.setToolTip("排序依据")
        for mode, label in [
            (SortMode.CREATED, "创建时间"),
            (SortMode.MODIFIED, "修改时间"),
            (SortMode.NAME, "文件名称"),
            (SortMode.SIZE, "文件大小"),
            (SortMode.FORMAT, "文件格式"),
            (SortMode.PIXELS, "像素总数"),
            (SortMode.DURATION, "视频时长"),
        ]:
            self.sort_combo.addItem(label, mode)
        self.sort_combo.setFixedSize(108, 32)
        self.sort_combo.setCursor(Qt.CursorShape.PointingHandCursor)
        self.direction = QToolButton()
        self.direction.setCheckable(True)
        self.direction.setFixedSize(32, 32)
        self.direction.setIconSize(QSize(20, 20))
        self.direction.setCursor(Qt.CursorShape.PointingHandCursor)
        self.direction.clicked.connect(self._update_direction)
        self.sort_combo.currentIndexChanged.connect(self._reset_direction)
        self._reset_direction()
        self._gallery.append(self._group("sort", self.sort_combo, self.direction))

        self.size_slider = JumpSlider(Qt.Orientation.Horizontal)
        self.size_slider.setRange(120, 480)
        self.size_slider.setSingleStep(20)
        self.size_slider.setPageStep(40)
        self.size_slider.setValue(parent.waterfall.thumbnail_width)
        self.size_slider.setFixedSize(100, 30)
        self.size_slider.setToolTip("调整缩略图大小")
        self.size_slider.setAccessibleName("缩略图大小")
        self.size_slider.valueChanged.connect(parent.waterfall.set_thumbnail_width)
        grid = QLabel()
        grid.setPixmap(icon("grid").pixmap(QSize(16, 16), self.devicePixelRatioF()))
        self._gallery.append(self._group("density", grid, self.size_slider))
        self._gallery.append(self.addSeparator())

        self._viewer.extend(
            [
                self._command("previous", "上一张", parent.show_previous, Qt.Key.Key_Left),
                self._command("next", "下一张", parent.show_next, Qt.Key.Key_Right),
            ]
        )
        self._photos.extend(
            [
                self.addSeparator(),
                self._command(
                    "zoom_out",
                    "缩小",
                    lambda: parent.canvas.zoom(1 / 1.2),
                    QKeySequence.StandardKey.ZoomOut,
                ),
                self._command(
                    "zoom_in",
                    "放大",
                    lambda: parent.canvas.zoom(1.2),
                    QKeySequence.StandardKey.ZoomIn,
                ),
                self._command("fit", "适应窗口", parent.canvas.fit_to_window, "F"),
            ]
        )
        actual = self._command("", "100%", parent.canvas.actual_size, "1")
        actual.setToolTip("原始大小  1")
        self._photos.append(actual)
        self._viewer.append(self.addSeparator())
        self._command("image_open", "打开媒体", parent.choose_image, QKeySequence.StandardKey.Open)
        self._command("folder_open", "打开文件夹", parent.choose_folder, "Ctrl+Shift+O")
        self._command("fullscreen", "全屏", parent.toggle_fullscreen, Qt.Key.Key_F11)
        more = QToolButton()
        more.setObjectName("more")
        more.setAccessibleName("更多")
        more.setToolTip("更多")
        more.setIcon(icon("more"))
        more.setIconSize(QSize(20, 20))
        more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(more)
        self.shell_action = menu.addAction("资源管理器右键菜单")
        self.shell_action.setCheckable(True)
        menu.addSeparator()
        menu.addAction("清理缓存", parent.clear_thumbnail_cache)
        more.setMenu(menu)
        self.addWidget(more)
        trailing = QWidget()
        trailing.setFixedWidth(9)
        self.addWidget(trailing)
        for button in self.findChildren(QToolButton):
            button.setCursor(Qt.CursorShape.PointingHandCursor)

    def _group(self, name: str, *widgets: QWidget) -> QAction:
        group = QWidget()
        group.setObjectName(name)
        layout = QHBoxLayout(group)
        layout.setSpacing(7 if name == "density" else 0)
        layout.setContentsMargins(
            12 if name == "density" else 0, 0, 8 if name == "density" else 0, 0
        )
        for widget in widgets:
            layout.addWidget(widget)
        group.setFixedSize(layout.sizeHint().width(), 32)
        return self.addWidget(group)

    def _command(self, glyph: str, label: str, callback, shortcut) -> QAction:
        action = QAction(label, self)
        if glyph:
            action.setIcon(icon(glyph))
        action.setShortcut(shortcut)
        action.setToolTip(f"{label}  {action.shortcut().toString()}")
        action.triggered.connect(callback)
        self.addAction(action)
        if not glyph:
            self.widgetForAction(action).setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        return action

    def _reset_direction(self) -> None:
        self.direction.setChecked(SortMode(self.sort_combo.currentData()).descending)
        self._update_direction()

    def _update_direction(self) -> None:
        desc = self.direction.isChecked()
        self.direction.setIcon(icon("descending" if desc else "ascending"))
        label = "降序，点击切换为升序" if desc else "升序，点击切换为降序"
        self.direction.setToolTip(label)
        self.direction.setAccessibleName(label)

    def set_page(self, *, viewer: bool, photo: bool, empty: bool) -> None:
        for actions, visible in (
            (self._gallery, not viewer and not empty),
            (self._viewer, viewer),
            (self._photos, photo),
        ):
            for action in actions:
                action.setVisible(visible)
        self.subtitle.setVisible(viewer or not empty)
