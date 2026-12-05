import argparse
import ctypes
import hashlib
import os
import secrets
import sqlite3
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path
from urllib.error import HTTPError

from PySide6.QtCore import QDate, QEvent, QLockFile, QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFont, QIcon
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDateEdit, QDialog, QFileDialog,
    QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMenu, QMessageBox, QPushButton, QSpinBox,
    QSystemTrayIcon, QVBoxLayout, QWidget)

from core import AREAS, OUTCOMES, TYPES, Store, Tracker, day_at, normalize_context, total
from local_web import start_local
from native_forms import observation
from native_view import FloatingTimer, build_window, stylesheet
from performance import Performance, checked_backup
from sync import ORIGIN, upload
from windows import APP_NAME, read_key, set_startup, startup_enabled, write_key

BUNDLE = Path(__file__).resolve().parent
ASSETS = BUNDLE / "assets" if getattr(sys, "frozen", False) else BUNDLE.parent / "public" / "focus"
LABELS = {
    "Study": "مطالعه", "Work": "کار", "Personal": "شخصی", "Other": "سایر",
    "Deep Work": "کار عمیق", "Learning": "یادگیری", "Problem Solving": "حل مسئله",
    "Coding": "برنامه‌نویسی", "Management": "مدیریت", "Admin": "اداری",
    "Completed": "کامل", "Partial": "بخشی", "Not Completed": "انجام نشد",
}


def button(text, hand, primary=False):
    item = QPushButton(text)
    if primary:
        item.setObjectName("primary")
    item.clicked.connect(hand)
    return item


def options(values, previous=None, labels=LABELS):
    widget = QComboBox()
    widget.addItem("اختیاری", "")
    for value in values:
        widget.addItem(labels.get(value, value), value)
    widget.setCurrentIndex(max(0, widget.findData(previous)))
    return widget


def spin(maximum, value=0):
    field = QSpinBox()
    field.setRange(0, maximum)
    field.setValue(value)
    return field


def fmt(seconds):
    seconds = max(seconds, 0)
    return f"{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02}"


class Details:
    def __init__(self, layout, store, defaults):
        self.items = {}
        for key, label, values in [
            ("area", "حوزه", AREAS), ("project", "درس یا پروژه", None), ("task", "موضوع", None),
            ("activity", "نوع فعالیت", TYPES), ("quality", "کیفیت", range(1, 6)),
            ("energy", "انرژی", range(1, 6)), ("outcome", "نتیجه", OUTCOMES), ("note", "یادداشت", None),
        ]:
            previous = defaults.get(key)
            if key == "project":
                widget = QComboBox()
                widget.setEditable(True)
                widget.addItem("")
                widget.addItems([item["name"] for item in store.category_list(enabled_only=True)])
                widget.setEditText(previous or "")
                widget.lineEdit().setMaxLength(160)
            elif values:
                widget = options(values, previous, {i: str(i) for i in values} if key in ("quality", "energy") else LABELS)
            else:
                widget = QLineEdit(previous or "")
                widget.setMaxLength(1000 if key == "note" else 160)
            self.items[key] = widget
            layout.addRow(label, widget)

    def value(self):
        return {key: (item.currentText() if key == "project" else
                      item.currentData() if isinstance(item, QComboBox) else item.text())
                for key, item in self.items.items()}


class SyncWorker(QObject):
    changed = Signal(str)

    def __init__(self, store, folder):
        super().__init__()
        self.store, self.folder = store, folder
        self.stop_event = threading.Event()
        self.wake = threading.Event()
        self.last = "در انتظار همگام‌سازی"
        if not read_key(folder) or not store.setting("session_sync", True):
            self.last = "همگام‌سازی تنظیم نشده"
        threading.Thread(target=self.run, daemon=True).start()

    def report(self, text):
        if text != self.last:
            self.last = text
            self.changed.emit(text)

    def run(self):
        while not self.stop_event.is_set():
            try:
                key = read_key(self.folder) if self.store.setting("session_sync", True) else ""
                if key:
                    completed = upload(self.store, key)
                    if completed:
                        self.report("آخرین تغییرات همگام شد" if not self.store.pending() else "در حال همگام‌سازی")
                        continue
                    self.report("همگام‌سازی آماده است")
                else:
                    self.report("همگام‌سازی تنظیم نشده")
            except HTTPError as exc:
                self.report("کلید یا ساعت دستگاه را بررسی کنید" if exc.code == 401 else f"خطای همگام‌سازی ({exc.code})")
            except (OSError, ValueError):
                self.report("اتصال برقرار نیست · تلاش مجدد خودکار")
            self.wake.wait(20)
            self.wake.clear()


class Window(QWidget):
    def __init__(self, store, folder, local, token, startup, test_mode=False):
        super().__init__()
        self.store, self.folder, self.local, self.token = store, folder, local, token
        self.tracker = Tracker(store)
        self.performance = Performance(store)
        self.focus_view = False
        self.test_mode = test_mode
        self.notified = False
        self.default = store.setting("context", {})
        self.night = bool(store.setting("dark", True))
        self.top = bool(store.setting("top", False))
        self.cached_rows = []
        self.last_refresh = -100
        self.setWindowTitle(APP_NAME)
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, self.top)
        self.setStyleSheet(stylesheet(self.night))
        self.setWindowIcon(QIcon(str(ASSETS / "icon.png")))
        build_window(self, spin)
        self.floating = FloatingTimer(self)
        self.floating.setStyleSheet(self.styleSheet())

        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        self.tray.setToolTip(APP_NAME)
        menu = QMenu(self)
        menu.addAction("نمایش Focus Tracker", self.activate)
        menu.addAction("داشبورد", self.dashboard)
        menu.addAction("ثبت وضعیت روز", self.daily_checkin)
        menu.addAction("ثبت رویداد", self.context_event)
        menu.addAction("مرکز داده و خروجی", self.performance_center)
        menu.addAction("خروج از برنامه", self.exit_app)
        menu.setStyleSheet(self.styleSheet())
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda reason: self.activate() if reason in (
            QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick) else None)
        self.tray.show()
        self.win_handle = int(self.winId())
        ctypes.windll.wtsapi32.WTSRegisterSessionNotification(wintypes.HWND(self.win_handle), 0)

        self.worker = None
        if not test_mode:
            self.worker = SyncWorker(store, folder)
            self.worker.changed.connect(self.sync_status.setText)
            self.sync_status.setText(self.worker.last)
        self.timer = QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()
        self.update_mode()
        pos = store.setting("position")
        if pos and any(screen.availableGeometry().contains(*pos) for screen in QApplication.screens()):
            self.move(*pos)
        if not startup or not self.tray.isSystemTrayAvailable():
            self.activate()
        if self.tracker.row:
            self.mode.setCurrentIndex(max(0, self.mode.findData(self.tracker.row["mode"])))
            if startup and self.tray.isSystemTrayAvailable():
                self.tray.showMessage(APP_NAME, "یک جلسه در انتظار بررسی است.")
        self.refresh()

    def nativeEvent(self, event_type, message):
        event = wintypes.MSG.from_address(int(message))
        if event.message == 0x02B1 and event.wParam in (0x7, 0x8):
            self.tracker.interrupt()
        elif event.message == 0x0218 and event.wParam in (0x4, 0x7, 0x12):
            self.tracker.interrupt()
        elif event.message == 0x0011:
            self.tracker.interrupt()
        return False, 0

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and hasattr(self, "floating") and self.tracker.row:
            self.focus_view = self.isMinimized()
            if self.focus_view:
                self.floating.reveal()
            else:
                self.floating.hide()

    def closeEvent(self, event):
        self.save_position()
        if self.tray.isSystemTrayAvailable():
            self.hide()
            if self.tracker.row:
                self.focus_view = True
                self.floating.reveal()
            event.ignore()
        else:
            self.exit_app()
            event.accept()

    def save_position(self):
        point = self.normalGeometry().topLeft() if self.isMinimized() else self.pos()
        self.store.set("position", [point.x(), point.y()])

    def activate(self):
        self.focus_view = False
        self.floating.hide()
        self.showNormal()
        handle = wintypes.HWND(int(self.winId()))
        # Windows can apply a launcher's hidden start mode to Qt's first show.
        # Explicitly restore the HWND when opening it from the tray or a second launch.
        if not ctypes.windll.user32.IsWindowVisible(handle):
            ctypes.windll.user32.ShowWindow(handle, 9)
        self.raise_()
        self.activateWindow()

    def exit_app(self):
        self.tracker.interrupt()
        self.save_position()
        if self.worker:
            self.worker.stop_event.set()
            self.worker.wake.set()
        ctypes.windll.wtsapi32.WTSUnRegisterSessionNotification(wintypes.HWND(self.win_handle))
        self.floating.hide()
        self.tray.hide()
        QApplication.quit()

    def planned(self):
        return (self.hours.value() * 60 + self.minutes.value()) * 60

    def quick(self, amount):
        hours, minutes = divmod(amount, 60)
        self.hours.setValue(hours)
        self.minutes.setValue(minutes)

    def update_mode(self):
        if not hasattr(self, "display"):
            return
        self.countdown.setVisible(self.mode.currentData() == "timer")
        for index, item in enumerate(self.mode_buttons):
            item.setChecked(index == self.mode.currentIndex())
        for value, item in self.preset_buttons:
            item.setChecked(value * 60 == self.planned())
        self.refresh()

    def refresh(self):
        self.tracker.tick()
        row = self.tracker.row
        running = bool(row and row["status"] == "running")
        mode = row["mode"] if row else self.mode.currentData()
        planned = row["planned"] if row else self.planned()
        actual = row["actual"] if row else 0
        if mode == "timer":
            diff = (planned or 0) - actual
            self.display.setText(("+" if diff < 0 else "") + fmt(abs(diff)))
            if row and diff <= 0 and not self.notified and running:
                self.notified = True
                if self.store.setting("sound", True):
                    QApplication.beep()
                if self.store.setting("notify", True):
                    self.tray.showMessage(APP_NAME, "زمان برنامه‌ریزی‌شده تمام شد. جلسه همچنان ادامه دارد.")
        else:
            self.display.setText(fmt(actual))
        self.state.setText({"running": "در حال تمرکز", "paused": "در وقفه", "review": "جلسه متوقف شده و آمادهٔ بررسی است"}.get(
            row["status"] if row else "", (self.default.get("project") or "آمادهٔ شروع")))
        self.primary.setText("مکث" if running else "ادامه" if row else "شروع تمرکز")
        self.stop_button.setVisible(bool(row))
        self.reset_button.setVisible(bool(row))
        for item in self.mode_buttons:
            item.setEnabled(not row)
        self.floating.update_state(self.display.text(), running, self.state.text())
        self.countdown.setEnabled(not row)
        day = day_at()
        now = time.monotonic()
        if now - self.last_refresh >= 2:
            self.cached_rows = self.store.rows()
            self.last_refresh = now
        today_actual = total(self.cached_rows + ([row] if row else []), day, day)
        goal = self.store.setting("goal", 0)
        self.today.setText(fmt(today_actual))
        self.today.setToolTip(f"هدف روزانه: {goal} دقیقه" if goal else "")

    def toggle(self):
        row = self.tracker.row
        try:
            if not row:
                self.notified = False
                mode = self.mode.currentData()
                pre = observation(self, "pre", "وضعیت پیش از جلسه") if self.store.setting("ask_pre", False) else None
                self.tracker.start(mode, self.planned() if mode == "timer" else None, self.default)
                if pre:
                    try:
                        self.performance.save("pre", {**pre, "session_id": self.tracker.row["id"]})
                    except (ValueError, TypeError, sqlite3.Error) as exc:
                        self.error(exc)
                self.focus_view = True
                self.showMinimized()
                self.floating.reveal()
            elif row["status"] == "running":
                self.tracker.pause()
            else:
                if row["status"] == "review" and not self.confirm("جلسهٔ متوقف‌شده با زمان ثبت‌شده ادامه پیدا کند؟"):
                    return
                self.tracker.resume()
        except ValueError as exc:
            self.error(exc)
        self.refresh()

    def confirm(self, message):
        return QMessageBox.question(self.floating if self.focus_view else self, APP_NAME, message) == QMessageBox.StandardButton.Yes

    def finish(self):
        if self.tracker.row and self.tracker.row["status"] == "review" and not self.confirm("فقط زمان مطمئن ثبت‌شده ذخیره شود؟"):
            return
        completed = self.tracker.row
        self.tracker.stop()
        if self.focus_view:
            self.activate()
        if completed and completed["status"] == "done" and self.store.setting("ask_post", True) and not self.test_mode:
            self.checkin("post", "وضعیت پس از جلسه", {"session_id": completed["id"]})
        self.last_refresh = -100
        if self.worker:
            self.worker.wake.set()
        self.refresh()

    def reset(self):
        if self.confirm("جلسهٔ جاری بدون ذخیره پاک شود؟"):
            self.tracker.reset()
            if self.focus_view:
                self.activate()
            self.notified = False
            self.refresh()

    def error(self, exc):
        QMessageBox.warning(self.floating if self.focus_view else self, APP_NAME, str(exc))

    def context(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("جزئیات فعالیت")
        layout = QFormLayout(dialog)
        data = self.tracker.row["context"] if self.tracker.row else self.default
        form = Details(layout, self.store, data)
        layout.addRow(button("ذخیره", dialog.accept, primary=True))
        if dialog.exec():
            selected = form.value()
            self.default = {key: selected[key] for key in ("area", "project", "task", "activity") if selected[key]}
            self.store.set("context", self.default)
            if self.tracker.row:
                self.tracker.row["context"] = normalize_context(selected)
                self.store.save(self.tracker.row)
            else:
                self.default = selected
            self.refresh()

    def manual(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("ثبت دستی")
        layout = QFormLayout(dialog)
        date_field = QDateEdit()
        date_field.setCalendarPopup(True)
        date_field.setDisplayFormat("yyyy-MM-dd")
        year, month, day = map(int, day_at().split("-"))
        date_field.setDate(QDate(year, month, day))
        minutes, start, end = spin(1440), QLineEdit(), QLineEdit()
        start.setPlaceholderText("HH:MM")
        end.setPlaceholderText("HH:MM")
        layout.addRow("تاریخ تهران", date_field)
        layout.addRow("مدت (دقیقه)", minutes)
        layout.addRow("ساعت شروع", start)
        layout.addRow("ساعت پایان", end)
        form = Details(layout, self.store, self.default)

        def save():
            try:
                self.store.manual(date_field.date().toString("yyyy-MM-dd"), minutes.value(), start.text().strip(), end.text().strip(), form.value())
            except ValueError as exc:
                self.error(exc)
                return
            dialog.accept()
            self.last_refresh = -100
            if self.worker:
                self.worker.wake.set()
            self.refresh()

        layout.addRow(button("ثبت جلسه", save, primary=True))
        dialog.exec()

    def checkin(self, kind, title, fixed=None):
        def save(body):
            self.performance.save(kind, {**body, **(fixed or {})})
        observation(self, kind, title, on_save=save)

    def daily_checkin(self):
        day = day_at()
        previous = next((row for row in self.performance.snapshot()["checkins"]
                         if row["kind"] == "daily" and row["day"] == day), {})
        observation(self, "daily", "وضعیت امروز", previous,
                    on_save=lambda body: self.performance.save("daily", {**body, "day": day}))

    def context_event(self):
        categories = self.performance.snapshot()["event_categories"]
        observation(self, "event", "ثبت رویداد", categories=categories,
                    on_save=lambda body: self.performance.save("event", body))

    def performance_center(self):
        QDesktopServices.openUrl(QUrl(f"http://127.0.0.1:{self.local.server_port}/focus/center.html#key={self.token}"))

    def dashboard(self):
        QDesktopServices.openUrl(QUrl(f"http://127.0.0.1:{self.local.server_port}/focus/#key={self.token}"))

    def settings(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("تنظیمات Focus Tracker")
        layout = QFormLayout(dialog)
        night, top, boot, sound, notify, sync, ask_pre, ask_post = [QCheckBox() for _ in range(8)]
        for label, item, value in [
            ("ظاهر تیره", night, self.night), ("همیشه روی پنجره‌ها", top, self.top),
            ("اجرا هنگام ورود به ویندوز", boot, startup_enabled()),
            ("صدای پایان تایمر", sound, self.store.setting("sound", True)),
            ("اعلان پایان تایمر", notify, self.store.setting("notify", True)),
            ("همگام‌سازی تاریخچهٔ تمرکز", sync, self.store.setting("session_sync", True)),
            ("پرسش اختیاری قبل از شروع", ask_pre, self.store.setting("ask_pre", False)),
            ("پرسش اختیاری پس از پایان", ask_post, self.store.setting("ask_post", True)),
        ]:
            item.setChecked(value)
            layout.addRow(label, item)
        goal = spin(1440, self.store.setting("goal", 0))
        layout.addRow("هدف روزانه (دقیقه)", goal)
        web_key = QLineEdit(read_key(self.folder) if not self.test_mode else "")
        web_key.setEchoMode(QLineEdit.EchoMode.Password)
        web_key.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        layout.addRow("کلید همگام‌سازی", web_key)
        layout.addRow(button("کپی کلید داشبورد وب", lambda: QApplication.clipboard().setText(web_key.text())))
        layout.addRow(button("داشبورد وب", lambda: QDesktopServices.openUrl(QUrl(ORIGIN + "/focus"))))

        def backup():
            path, _ = QFileDialog.getSaveFileName(dialog, "نسخهٔ پشتیبان", "focus-backup.sqlite", "SQLite (*.sqlite)")
            if path:
                try:
                    checked_backup(self.store, path)
                    QMessageBox.information(dialog, APP_NAME, "نسخهٔ پشتیبان ذخیره و تأیید شد.")
                except (OSError, ValueError, sqlite3.Error) as exc:
                    self.error(exc)
        def restore():
            path, _ = QFileDialog.getOpenFileName(dialog, "بازیابی تاریخچه", "", "SQLite (*.sqlite)")
            if path and self.confirm("تاریخچهٔ فعلی با نسخهٔ پشتیبان جایگزین و روی وب هم همگام شود؟"):
                try:
                    folder = self.folder / "backups"
                    folder.mkdir(exist_ok=True)
                    checked_backup(self.store, folder / f"focus-before-restore-{time.time_ns()}.sqlite")
                    self.store.restore(path)
                    self.last_refresh = -100
                    if self.worker:
                        self.worker.wake.set()
                    self.refresh()
                except (OSError, ValueError, sqlite3.Error) as exc:
                    self.error(exc)
        actions = QHBoxLayout()
        actions.addWidget(button("پشتیبان", backup))
        actions.addWidget(button("بازیابی", restore))
        layout.addRow(actions)

        def save():
            from re import fullmatch
            secret = web_key.text().strip()
            if secret and not fullmatch(r"[A-Za-z0-9_-]{43}", secret):
                self.error("کلید همگام‌سازی نامعتبر است.")
                return
            try:
                if not self.test_mode:
                    set_startup(boot.isChecked())
                    write_key(self.folder, secret)
                for key, value in {"dark": night.isChecked(), "top": top.isChecked(), "sound": sound.isChecked(),
                                   "notify": notify.isChecked(), "goal": goal.value(),
                                   "session_sync": sync.isChecked(), "ask_pre": ask_pre.isChecked(),
                                   "ask_post": ask_post.isChecked()}.items():
                    self.store.set(key, value)
                if self.worker:
                    self.worker.wake.set()
            except OSError as exc:
                self.error(exc)
                return
            dialog.accept()
            self.night, self.top = night.isChecked(), top.isChecked()
            self.setStyleSheet(stylesheet(self.night))
            self.floating.setStyleSheet(self.styleSheet())
            self.tray.contextMenu().setStyleSheet(self.styleSheet())
            if bool(self.windowFlags() & Qt.WindowType.WindowStaysOnTopHint) != self.top:
                self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, self.top)
                self.win_handle = int(self.winId())
                ctypes.windll.wtsapi32.WTSRegisterSessionNotification(wintypes.HWND(self.win_handle), 0)
                self.show()
            self.refresh()
        layout.addRow(button("ذخیره", save, primary=True))
        dialog.exec()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--startup", action="store_true")
    parser.add_argument("--data-dir", type=Path)
    args = parser.parse_args()
    folder = args.data_dir or Path(os.environ["LOCALAPPDATA"]) / "Focus Tracker"
    folder = folder.resolve()
    folder.mkdir(parents=True, exist_ok=True)
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("AmirHosseinDanesh.FocusTracker")
    app = QApplication(sys.argv[:1])
    app.setApplicationName(APP_NAME)
    app.setWindowIcon(QIcon(str(ASSETS / "icon.png")))
    app.setFont(QFont("Segoe UI", 10))
    app.setQuitOnLastWindowClosed(False)
    lock = QLockFile(str(folder / "instance.lock"))
    endpoint = "FocusTracker-" + hashlib.sha256(str(folder).lower().encode()).hexdigest()[:20]
    if not lock.tryLock(0):
        peer = QLocalSocket()
        peer.connectToServer(endpoint)
        if not peer.waitForConnected(700):
            return 1
        peer.write(b"show")
        peer.flush()
        peer.waitForBytesWritten(500)
        return 0
    signal = QLocalServer()
    QLocalServer.removeServer(endpoint)
    signal.listen(endpoint)
    store = Store(folder / "focus.sqlite")
    token = secrets.token_urlsafe(32)
    local = start_local(store, token, ASSETS)
    window = Window(store, folder, local, token, args.startup, args.data_dir is not None)

    def signal_handler():
        peer = signal.nextPendingConnection()
        if peer:
            window.activate()
            peer.disconnectFromServer()
            peer.deleteLater()
    signal.newConnection.connect(signal_handler)
    exit_code = app.exec()
    local.shutdown()
    local.server_close()
    signal.close()
    lock.unlock()
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
