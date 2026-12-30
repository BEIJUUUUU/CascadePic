from __future__ import annotations

from collections import OrderedDict
from contextlib import suppress
from pathlib import Path

from PySide6.QtCore import QPoint, Qt, QThreadPool
from PySide6.QtGui import (
    QAction,
    QCloseEvent,
    QIcon,
    QImage,
    QMoveEvent,
    QMovie,
    QResizeEvent,
)
from PySide6.QtWidgets import (
    QFileDialog,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from waterfall_viewer.models.media_item import MediaItem
from waterfall_viewer.services.media_catalog import (
    is_supported_image,
    is_supported_media,
    is_supported_video,
)
from waterfall_viewer.services.media_sort import SortMode, sort_media_items
from waterfall_viewer.services.shell_integration import (
    install as install_context_menu,
)
from waterfall_viewer.services.shell_integration import (
    is_context_menu_installed,
)
from waterfall_viewer.services.shell_integration import (
    uninstall as uninstall_context_menu,
)
from waterfall_viewer.ui.floating_buttons import FloatingCloseButton, FloatingNavButton
from waterfall_viewer.ui.gallery_header import ElidedLabel, GalleryHeader, Welcome
from waterfall_viewer.ui.image_canvas import ImageCanvas
from waterfall_viewer.ui.video_player import VideoPlayer
from waterfall_viewer.ui.waterfall_view import WaterfallView
from waterfall_viewer.utils.formatting import format_duration
from waterfall_viewer.workers.folder_scan_worker import FolderScanWorker
from waterfall_viewer.workers.image_loader import ImageLoadWorker
from waterfall_viewer.workers.safe_signals import stop_worker


class MainWindow(QMainWindow):
    """Main window containing the folder waterfall and single-image viewer."""

    def __init__(self) -> None:
        super().__init__()
        self._images: list[Path] = []
        self._current_index = -1
        self._folder: Path | None = None
        self._album_summary = ""
        self.setAcceptDrops(True)
        self._folder_items: list[MediaItem] = []
        self._item_by_path: dict[Path, MediaItem] = {}
        self._scan_generation = 0
        self._scan_workers: dict[int, FolderScanWorker] = {}
        self._scan_selections: dict[int, Path | None] = {}
        self._scan_folders: dict[int, Path] = {}
        # Thumbnail/scan/VLC work shares the process-wide pool; full-image
        # decoding gets a dedicated two-thread pool so opening a photo never
        # queues behind a burst of thumbnail jobs (verified ~2.8 s stall when
        # everything shared one pool).
        self._thread_pool = QThreadPool.globalInstance()
        self._image_pool = QThreadPool(self)
        self._image_pool.setMaxThreadCount(2)
        self._image_load_generation = 0
        self._pending_image_path: Path | None = None
        self._image_workers: dict[int, ImageLoadWorker] = {}
        self._image_cache: OrderedDict[str, QImage] = OrderedDict()
        self._image_cache_bytes = 0
        self._image_cache_limit = 512 * 1024 * 1024
        self._movie: QMovie | None = None
        self._movie_path: Path | None = None
        self._movie_first_frame = True

        self.setWindowTitle("CascadePic 流瀑看图")
        self.setWindowIcon(
            QIcon(str(Path(__file__).parent.parent / "resources" / "icons" / "app_logo.png"))
        )
        self.resize(1200, 800)

        self.canvas = ImageCanvas()
        self.canvas.navigate_requested.connect(self._navigate_by_wheel)
        self.video_player = VideoPlayer()
        self.video_player.playback_error.connect(self._video_playback_error)
        self.video_player.navigate_requested.connect(self._navigate_by_wheel)
        self.waterfall = WaterfallView()
        self.waterfall.activated.connect(self._open_from_waterfall)
        self._pages = QStackedWidget()
        self._pages.addWidget(self.waterfall)
        self._pages.addWidget(self.canvas)
        self._pages.addWidget(self.video_player)
        self.setCentralWidget(self._pages)

        self._viewer_close_button = FloatingCloseButton(self)
        self._viewer_close_button.clicked.connect(self.show_waterfall)
        self._viewer_close_button.hide()

        self._viewer_previous_button = FloatingNavButton(is_next=False, parent=self)
        self._viewer_previous_button.clicked.connect(self.show_previous)
        self._viewer_previous_button.hide()

        self._viewer_next_button = FloatingNavButton(is_next=True, parent=self)
        self._viewer_next_button.clicked.connect(self.show_next)
        self._viewer_next_button.hide()

        self._status_label = ElidedLabel("statusText")
        self._status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.statusBar().setSizeGripEnabled(False)
        self.statusBar().addWidget(self._status_label, 1)
        self.statusBar().hide()
        self._header = GalleryHeader(self)
        self.addToolBar(self._header)
        self._sort_combo = self._header.sort_combo
        self._thumbnail_slider = self._header.size_slider
        self._sort_combo.currentIndexChanged.connect(self._apply_current_sort)
        self._header.direction.clicked.connect(self._apply_current_sort)
        self._context_menu_action = self._header.shell_action
        self._context_menu_action.setChecked(is_context_menu_installed())
        self._update_context_menu_tooltip()
        self._context_menu_action.triggered.connect(self._toggle_context_menu)

        self._welcome = Welcome(self.waterfall.viewport())
        self._welcome.folder.clicked.connect(self.choose_folder)
        self._welcome.file.clicked.connect(self.choose_image)
        layout = QVBoxLayout(self.waterfall.viewport())
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._welcome)
        self._refresh_header()
        back = QAction("返回瀑布流", self)
        back.setShortcut(Qt.Key.Key_Escape)
        back.triggered.connect(self.show_waterfall)
        self.addAction(back)
        self._space = QAction("播放或暂停", self)
        self._space.setShortcut(Qt.Key.Key_Space)
        self._space.triggered.connect(self.video_player.toggle_play)
        self._space.setEnabled(False)
        self.addAction(self._space)

    def _refresh_header(self) -> None:
        page = self._pages.currentWidget()
        viewer = page is not self.waterfall
        empty = not self._folder_items
        self._header.set_page(viewer=viewer, photo=page is self.canvas, empty=empty)
        self._welcome.setVisible(not viewer and empty)
        self.statusBar().setVisible(viewer or bool(self._scan_workers))
        if viewer and 0 <= self._current_index < len(self._images):
            file = self._images[self._current_index]
            name = file.name
            details = (
                f"{self._current_index + 1} / {len(self._images)}   ·   {file.suffix[1:].upper()}"
            )
            location = str(file)
        else:
            folder = self._folder
            name = (folder.name or str(folder)) if folder else "CascadePic"
            details = self._album_summary
            location = str(folder or "")
            if empty:
                self._welcome.title.setText("这里还没有照片或视频" if folder else "流瀑看图")
                self._welcome.hint.setText(
                    "试试其他文件夹，或直接拖入媒体文件"
                    if folder
                    else "将文件夹、图片或视频拖到这里"
                )
        self._header.title.setText(name)
        self._header.title.setToolTip(location)
        self._header.subtitle.setText(details)
        self._status_label.setToolTip(location)

    @staticmethod
    def _drop_target(data) -> Path | None:
        urls = data.urls()
        if len(urls) != 1 or not urls[0].isLocalFile():
            return None
        path = Path(urls[0].toLocalFile())
        return path if path.is_dir() or is_supported_media(path) else None

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if self._drop_target(event.mimeData()) is not None:
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()

    def dropEvent(self, event) -> None:  # noqa: N802
        path = self._drop_target(event.mimeData())
        if path is not None and self.open_input(path):
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()

    def choose_image(self) -> None:
        filters = (
            "媒体 (*.jpg *.jpeg *.jfif *.png *.bmp *.gif *.webp *.tif *.tiff *.ico "
            "*.mp4 *.mkv *.webm *.mov *.avi *.wmv *.m4v);;所有文件 (*)"
        )
        filename, _ = QFileDialog.getOpenFileName(self, "打开媒体", "", filters)
        if filename:
            self.open_path(Path(filename))

    def choose_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "打开媒体文件夹")
        if folder:
            self.open_folder(Path(folder))

    def open_input(self, path: Path) -> bool:
        if path.is_dir():
            self.open_folder(path)
            return True
        return self.open_path(path)

    def open_folder(self, folder: Path) -> None:
        folder = folder.expanduser().resolve()
        self.statusBar().show()
        self._status_label.setText(f"正在扫描：{folder.name or folder}")
        self._start_folder_scan(folder, selected_path=None)

    def _start_folder_scan(self, folder: Path, selected_path: Path | None) -> None:
        for worker in self._scan_workers.values():
            worker.cancel()
        self._scan_workers.clear()
        self._scan_selections.clear()
        self._scan_folders.clear()

        self._scan_generation += 1
        generation = self._scan_generation
        worker = FolderScanWorker(folder, generation)
        worker.signals.finished.connect(self._folder_scan_finished)
        worker.signals.failed.connect(self._folder_scan_failed)
        worker.signals.cancelled.connect(self._folder_scan_cancelled)
        self._scan_workers[generation] = worker
        self._scan_selections[generation] = selected_path
        self._scan_folders[generation] = folder
        self._thread_pool.start(worker)

    def _folder_scan_finished(self, generation: int, items: list[MediaItem]) -> None:
        self._scan_workers.pop(generation, None)
        selected_path = self._scan_selections.pop(generation, None)
        folder = self._scan_folders.pop(generation, None)
        if generation != self._scan_generation:
            return

        self._folder = folder
        items = self._sorted(items)
        self._folder_items = items
        videos = sum(item.is_video for item in items)
        self._album_summary = "   ·   ".join(
            label
            for count, label in [
                (len(items) - videos, f"{len(items) - videos} 张图片"),
                (videos, f"{videos} 个视频"),
            ]
            if count
        )
        self._item_by_path = {item.path: item for item in items}
        self._images = [item.path for item in items]
        self.waterfall.set_items(items)
        folder_label = folder or (items[0].path.parent if items else "当前文件夹")

        if (
            selected_path is not None
            and selected_path in self._images
            and self._pages.currentWidget() is not self.waterfall
        ):
            self._current_index = self._images.index(selected_path)
            selected_item = items[self._current_index]
            details = f"{selected_item.width} × {selected_item.height}"
            if selected_item.is_video and selected_item.duration_ms:
                details += f"    {format_duration(selected_item.duration_ms)}"
            self._status_label.setText(details)
            self._update_viewer_controls()
            self._position_viewer_controls()
            return

        self._current_index = -1
        self._cancel_image_loads()
        self.video_player.stop()
        self._stop_movie()
        self.canvas.clear_image()
        self._set_current_page(self.waterfall)
        self.setWindowTitle(f"{folder_label} — CascadePic 流瀑看图")
        self._status_label.setText(f"共 {len(items)} 个媒体文件")

    def _folder_scan_failed(self, generation: int, error: str) -> None:
        self._scan_workers.pop(generation, None)
        self._scan_selections.pop(generation, None)
        self._scan_folders.pop(generation, None)
        if generation != self._scan_generation:
            return
        self._status_label.setText("文件夹扫描失败")
        self._show_error(f"无法扫描文件夹：\n{error}")

    def _folder_scan_cancelled(self, generation: int) -> None:
        self._scan_workers.pop(generation, None)
        self._scan_selections.pop(generation, None)
        self._scan_folders.pop(generation, None)

    def _toggle_context_menu(self, checked: bool) -> None:
        try:
            if checked:
                count = install_context_menu()
                self._status_label.setText(f"已启用资源管理器右键菜单（{count} 处注册项）")
            else:
                count = uninstall_context_menu()
                self._status_label.setText(f"已移除资源管理器右键菜单（{count} 处注册项）")
        except Exception as error:  # noqa: BLE001 - report any failure to the user
            self._context_menu_action.setChecked(not checked)
            self._show_error(f"右键菜单操作失败：\n{error}")
        self.statusBar().show()
        self._update_context_menu_tooltip()

    def _update_context_menu_tooltip(self) -> None:
        if self._context_menu_action.isChecked():
            self._context_menu_action.setToolTip("资源管理器右键菜单：已启用（点击移除）")
        else:
            self._context_menu_action.setToolTip("资源管理器右键菜单：已关闭（点击启用）")

    def open_path(self, path: Path) -> bool:
        path = path.expanduser().resolve()
        if not is_supported_media(path):
            self._show_error(f"不支持或不存在的媒体文件：\n{path}")
            return False

        self._folder = path.parent
        self._album_summary = ""
        self._folder_items = []
        self._item_by_path = {}
        self._images = [path]
        self._current_index = 0
        self._status_label.setText(f"正在扫描同目录媒体：{path.parent}")
        self._start_folder_scan(path.parent, selected_path=path)
        return self._load_current()

    def _open_from_waterfall(self, path: Path) -> None:
        try:
            self._current_index = self._images.index(path)
        except ValueError:
            return
        self._load_current()

    def _load_current(self) -> bool:
        if not 0 <= self._current_index < len(self._images):
            return False

        path = self._images[self._current_index]
        if is_supported_video(path):
            self._cancel_image_loads()
            self._stop_movie()
            if not self.video_player.open(path):
                self._show_error(f"无法播放视频，请确认 VLC 可用：\n{path}")
                return False
            self.canvas.clear_image()
            self._set_current_page(self.video_player)
            self.setWindowTitle(f"{path.name} — CascadePic 流瀑看图")
            item = self._item_by_path.get(path)
            details = f"{item.width} × {item.height}" if item else "正在读取视频信息…"
            if item and item.duration_ms:
                details += f"    {format_duration(item.duration_ms)}"
            self._status_label.setText(details)
            return True

        if not is_supported_image(path):
            return False
        self.video_player.stop()
        self._set_current_page(self.canvas)
        self.setWindowTitle(f"{path.name} — CascadePic 流瀑看图")
        if path.suffix.casefold() == ".gif":
            self._status_label.setText(f"正在加载动图：{path.name}")
            return self._start_movie(path)
        self._status_label.setText(f"正在加载图片：{path.name}")
        self._start_image_load(path)
        return True

    def _cancel_image_loads(self) -> None:
        self._image_load_generation += 1
        self._pending_image_path = None
        for generation, worker in list(self._image_workers.items()):
            if stop_worker(self._image_pool, worker):
                self._image_workers.pop(generation, None)

    def _start_movie(self, path: Path) -> bool:
        self._cancel_image_loads()
        self._stop_movie()
        movie = QMovie(str(path))
        if not movie.isValid():
            self._show_error(f"无法读取 GIF 动图：\n{path}")
            return False
        # CacheAll retains every decoded frame in RAM with no cap, so long or
        # large GIFs can exhaust memory outside both LRU budgets. Only cache
        # when the frame count is modest; otherwise decode on demand.
        if 0 < movie.frameCount() <= 96:
            movie.setCacheMode(QMovie.CacheMode.CacheAll)
        movie.frameChanged.connect(lambda frame: self._movie_frame_changed(movie, frame))
        movie.error.connect(lambda error: self._movie_error(movie, error))
        self._movie = movie
        self._movie_path = path
        self._movie_first_frame = True
        movie.start()
        return True

    def _movie_frame_changed(self, movie: QMovie, frame: int) -> None:
        if movie is not self._movie or self._movie_path is None:
            return
        image = movie.currentImage()
        if image.isNull():
            return
        if self._movie_first_frame or not self.canvas.has_image():
            self.canvas.set_image(image)
            self._movie_first_frame = False
        else:
            self.canvas.update_frame(image)
        frame_count = movie.frameCount()
        frame_text = f"{frame + 1}/{frame_count}" if frame_count > 0 else str(frame + 1)
        self._status_label.setText(f"GIF 帧 {frame_text}    {image.width()} × {image.height()}")

    def _movie_error(self, movie: QMovie, _error) -> None:
        if movie is self._movie and self._movie_path is not None:
            self._status_label.setText(f"GIF 播放失败：{self._movie_path}")

    def _stop_movie(self) -> None:
        movie = self._movie
        self._movie = None
        self._movie_path = None
        if movie is not None:
            movie.stop()
            movie.deleteLater()

    def _start_image_load(self, path: Path) -> None:
        self._stop_movie()
        self._cancel_image_loads()
        generation = self._image_load_generation
        self._pending_image_path = path

        key = str(path)
        cached = self._image_cache.get(key)
        if cached is not None:
            self._image_cache.move_to_end(key)
            self._image_loaded(generation, key, cached)
            return

        worker = ImageLoadWorker(path, generation)
        worker.signals.loaded.connect(self._image_loaded)
        worker.signals.failed.connect(self._image_load_failed)
        worker.signals.cancelled.connect(self._image_load_cancelled)
        self._image_workers[generation] = worker
        self._image_pool.start(worker)

    def _image_loaded(self, generation: int, path_str: str, image: QImage) -> None:
        self._image_workers.pop(generation, None)
        if generation != self._image_load_generation or path_str != str(self._pending_image_path):
            return
        self._pending_image_path = None
        # A folder scan may have replaced _images (and reset the index) while
        # this decode was in flight, so the index is not guaranteed to be valid.
        if not 0 <= self._current_index < len(self._images):
            return
        self._cache_full_image(path_str, image)
        self.canvas.set_image(image)
        self._status_label.setText(f"{image.width()} × {image.height()}")

    def _cache_full_image(self, path_str: str, image: QImage) -> None:
        size = max(1, image.sizeInBytes())
        previous = self._image_cache.pop(path_str, None)
        if previous is not None:
            self._image_cache_bytes -= max(1, previous.sizeInBytes())
        if size > self._image_cache_limit:
            return
        self._image_cache[path_str] = image
        self._image_cache_bytes += size
        while self._image_cache_bytes > self._image_cache_limit and self._image_cache:
            _, evicted = self._image_cache.popitem(last=False)
            self._image_cache_bytes -= max(1, evicted.sizeInBytes())

    def _image_load_failed(self, generation: int, path_str: str, error: str) -> None:
        self._image_workers.pop(generation, None)
        if generation != self._image_load_generation or path_str != str(self._pending_image_path):
            return
        self._pending_image_path = None
        self._show_error(f"无法读取图片：\n{path_str}\n\n{error}")

    def _image_load_cancelled(self, generation: int, _path_str: str) -> None:
        self._image_workers.pop(generation, None)

    def _current_sort_mode(self) -> SortMode:
        data = self._sort_combo.currentData()
        return data if isinstance(data, SortMode) else SortMode(data)

    def _sorted(self, items: list[MediaItem]) -> list[MediaItem]:
        return sort_media_items(
            items, self._current_sort_mode(), descending=self._header.direction.isChecked()
        )

    def _apply_current_sort(self, _index: int = -1) -> None:
        if not self._folder_items:
            return
        current_path = (
            self._images[self._current_index]
            if 0 <= self._current_index < len(self._images)
            else None
        )
        self._folder_items = self._sorted(self._folder_items)
        self._images = [item.path for item in self._folder_items]
        if current_path in self._images:
            self._current_index = self._images.index(current_path)
        self.waterfall.reorder(self._folder_items)

    def _set_current_page(self, page: QWidget) -> None:
        self._pages.setCurrentWidget(page)
        self._update_viewer_controls()
        self._position_viewer_controls()

    def _update_viewer_controls(self) -> None:
        if not hasattr(self, "_viewer_close_button"):
            return
        is_viewer = self._pages.currentWidget() is not self.waterfall
        self._viewer_close_button.setVisible(is_viewer)
        self._space.setEnabled(self._pages.currentWidget() is self.video_player)
        self._refresh_header()
        show_navigation = is_viewer and len(self._images) > 1
        self._viewer_previous_button.setVisible(show_navigation)
        self._viewer_next_button.setVisible(show_navigation)

    def _position_viewer_controls(self) -> None:
        if not hasattr(self, "_viewer_close_button"):
            return
        origin = self._pages.mapToGlobal(QPoint(0, 0))
        margin = 14
        self._viewer_close_button.move(
            origin.x() + self._pages.width() - self._viewer_close_button.width() - margin,
            origin.y() + margin,
        )
        middle_y = origin.y() + max(
            12, (self._pages.height() - self._viewer_previous_button.height()) // 2
        )
        self._viewer_previous_button.move(origin.x() + 16, middle_y)
        self._viewer_next_button.move(
            origin.x() + self._pages.width() - self._viewer_next_button.width() - 16,
            middle_y,
        )
        self._viewer_previous_button.raise_()
        self._viewer_next_button.raise_()
        self._viewer_close_button.raise_()

    def _navigate_by_wheel(self, direction: int) -> None:
        if direction < 0:
            self.show_previous()
        else:
            self.show_next()

    def show_waterfall(self) -> None:
        self._cancel_image_loads()
        self.video_player.stop()
        self._stop_movie()
        self._set_current_page(self.waterfall)
        self.canvas.clear_image()
        if not self._folder_items:
            self.setWindowTitle("CascadePic 流瀑看图")
            self._status_label.setText("打开媒体文件或文件夹开始浏览")
            return
        folder = self._folder_items[0].path.parent
        self.setWindowTitle(f"{folder} — CascadePic 流瀑看图")
        self._status_label.setText(f"共 {len(self._folder_items)} 个媒体文件")

    def show_previous(self) -> None:
        if not self._images:
            return
        self._current_index = (self._current_index - 1) % len(self._images)
        self._load_current()

    def show_next(self) -> None:
        if not self._images:
            return
        self._current_index = (self._current_index + 1) % len(self._images)
        self._load_current()

    def _video_playback_error(self, message: str) -> None:
        self._status_label.setText(message)

    def clear_thumbnail_cache(self) -> None:
        self.statusBar().show()
        removed = self.waterfall.clear_thumbnail_cache()
        self._image_cache.clear()
        self._image_cache_bytes = 0
        self._status_label.setText(f"已清理 {removed} 个磁盘缩略图缓存文件和内存图片缓存")

    def toggle_fullscreen(self) -> None:
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def moveEvent(self, event: QMoveEvent) -> None:  # noqa: N802 - Qt API name
        super().moveEvent(event)
        self._position_viewer_controls()

    def changeEvent(self, event) -> None:  # noqa: N802 - Qt API name
        super().changeEvent(event)
        if hasattr(self, "_space"):
            if self.isMinimized() or not self.isVisible():
                self._viewer_close_button.hide()
                self._viewer_previous_button.hide()
                self._viewer_next_button.hide()
            else:
                self._update_viewer_controls()
                self._position_viewer_controls()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt API name
        super().resizeEvent(event)
        self._position_viewer_controls()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt API name
        # Each step is isolated: a failure in one must not skip the rest, or
        # VLC would never be released and filters would stay installed.
        for worker in list(self._scan_workers.values()):
            worker.cancel()
        with suppress(RuntimeError):
            self._cancel_image_loads()
        with suppress(RuntimeError):
            self.waterfall.cancel_pending_thumbnails()
        with suppress(RuntimeError):
            self._stop_movie()
        with suppress(RuntimeError):
            self.video_player.shutdown()
        with suppress(RuntimeError):
            self._viewer_close_button.close()
            self._viewer_previous_button.close()
            self._viewer_next_button.close()
        # Let in-flight jobs observe their cancellation before the widgets they
        # report to are destroyed. Bounded so a stuck decode cannot hang exit.
        with suppress(RuntimeError):
            QThreadPool.globalInstance().waitForDone(3000)
        super().closeEvent(event)

    def _show_error(self, message: str) -> None:
        QMessageBox.warning(self, "无法打开", message)
