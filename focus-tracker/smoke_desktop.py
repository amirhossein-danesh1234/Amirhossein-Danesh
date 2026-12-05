import tempfile
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QApplication, QSystemTrayIcon

from core import Store
from desktop import Window, ASSETS
from local_web import start_local

app = QApplication([])
app.setQuitOnLastWindowClosed(False)
with tempfile.TemporaryDirectory() as test_folder:
    folder = Path(test_folder)
    store = Store(folder / "test.sqlite")
    server = start_local(store, "fixture", ASSETS)
    widget = Window(store, folder, server, "fixture", startup=False, test_mode=True)
    app.processEvents()
    assert widget.isVisible()
    assert widget.tray.isVisible()
    widget.quick(45)
    assert widget.display.text() == "00:45:00"
    widget.toggle()
    assert widget.tracker.row["status"] == "running"
    widget.toggle()
    assert widget.tracker.row["status"] == "paused"
    widget.toggle()
    assert widget.tracker.row["status"] == "running"
    with patch.object(widget, "confirm", return_value=True):
        widget.reset()
    widget.mode.setCurrentIndex(widget.mode.findData("stopwatch"))
    widget.toggle()
    assert not widget.countdown.isVisible()
    widget.tracker.interrupt()
    widget.refresh()
    assert widget.tracker.row["status"] == "review"
    with patch.object(widget, "confirm", return_value=True):
        widget.reset()
    if QSystemTrayIcon.isSystemTrayAvailable():
        widget.close()
        assert widget.isHidden()
        assert widget.tray.isVisible()
        widget.activate()
        assert widget.isVisible()
        print("Native tray close, visibility and reopen passed.")
    else:
        print("Native tray is unavailable in this Windows session.")
    widget.exit_app()
    server.shutdown()
    server.server_close()
print("Native Focus Tracker controls passed against an isolated SQLite database.")
