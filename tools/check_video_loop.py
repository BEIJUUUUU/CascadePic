"""Native Windows VLC regression check. Run with a local 2-second test clip."""

import sys
from pathlib import Path
from time import monotonic

import vlc
from PySide6.QtCore import QThread
from PySide6.QtWidgets import QApplication

from waterfall_viewer.ui.video_player import VideoPlayer


def main() -> None:
    clip = Path(sys.argv[1]).resolve(strict=True)
    app = QApplication([])
    widget = VideoPlayer()
    widget.resize(520, 360)
    widget.show()
    try:
        assert widget.open(clip) and widget.loop_button.isChecked()
        backend = widget._player
        started = monotonic()
        high = rewound = False
        loops = 0
        last_state = None
        while monotonic() - started < 8:
            app.processEvents()
            state, position = backend.get_state(), backend.get_time()
            if state != last_state:
                print(f"{monotonic() - started:.2f}s: {state}, {position}ms", flush=True)
                last_state = state
            if position >= 1200:
                high = True
            if high and 0 <= position < 700:
                rewound = True
                high = False
            if rewound and position >= 700 and backend.is_playing():
                loops += 1
                print("Confirmed replay", loops, "at", position, "ms", flush=True)
                rewound = False
                if loops == 2:
                    break
            QThread.msleep(20)
        assert loops == 2, f"Only {loops} completed replays; last state: {state}, {position}ms"
        widget.toggle_play()
        paused = monotonic()
        while monotonic() - paused < 1.5:
            app.processEvents()
            QThread.msleep(20)
        assert backend.get_state() == vlc.State.Paused
        widget.loop_button.click()
        widget.toggle_play()
        deadline = monotonic() + 3
        while monotonic() < deadline:
            app.processEvents()
            QThread.msleep(20)
        assert backend.get_state() == vlc.State.Ended and not widget._timer.isActive()
        widget.toggle_play()
        deadline = monotonic() + 1.5
        while monotonic() < deadline and not (backend.is_playing() and backend.get_time() > 0):
            app.processEvents()
            QThread.msleep(20)
        assert backend.is_playing() and backend.get_time() > 0
        widget.stop()
        assert not widget._timer.isActive()
        print("Pause, loop off, manual replay and stop passed")
    finally:
        widget.shutdown()
        widget.close()


if __name__ == "__main__":
    main()
