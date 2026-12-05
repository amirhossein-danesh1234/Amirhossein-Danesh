import argparse
import ctypes
import hashlib
import logging
import os
import re
import secrets
import sqlite3
import sys
import threading
import time
import webbrowser
import winsound
from pathlib import Path
from urllib.error import HTTPError

import pystray
import webview
import win32api
import win32con
import win32gui
from PIL import Image

from core import AREAS, OUTCOMES, TYPES, Store, Tracker, day_at, normalize_context, total
from local_web import start_local
from performance import FORM_FIELDS, Performance, checked_backup, normalize
from sync import ORIGIN, upload
from windows import APP_NAME, read_key, set_startup, startup_enabled, write_key
from windows_shell import DesktopInstance, handle, place_floating, round_window, visible_on_screen

BUNDLE = Path(__file__).resolve().parent
FROZEN = getattr(sys, "frozen", False)
ASSETS = BUNDLE / "assets" if FROZEN else BUNDLE.parent / "public" / "focus"
LABELS = {
    "Study": "مطالعه", "Work": "کار", "Personal": "شخصی", "Other": "سایر",
    "Deep Work": "کار عمیق", "Learning": "یادگیری", "Problem Solving": "حل مسئله",
    "Coding": "برنامه‌نویسی", "Management": "مدیریت", "Admin": "اداری",
    "Completed": "کامل", "Partial": "بخشی", "Not Completed": "انجام نشد",
}
PREFS = {"dark": True, "top": False, "sound": True, "notify": True, "ask_pre": False, "ask_post": True, "session_sync": True}
LOG = logging.getLogger("focus_tracker")


class SyncWorker:
    def __init__(self, store, folder):
        self.store, self.folder = store, folder
        self.stop_event, self.wake = threading.Event(), threading.Event()
        self.status = "idle"
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        while not self.stop_event.is_set():
            try:
                key = read_key(self.folder) if self.store.setting("session_sync", True) else ""
                if key:
                    self.status = "ready"
                    if upload(self.store, key):
                        continue
                else:
                    self.status = "disabled"
            except HTTPError as exc:
                self.status = "auth" if exc.code == 401 else "offline"
            except (OSError, ValueError, sqlite3.Error):
                self.status = "offline"
            self.wake.wait(20)
            self.wake.clear()


class Desktop:
    def __init__(self, store, folder, token, test):
        self.store, self.folder, self.token, self.test = store, folder, token, test
        self.tracker, self.performance = Tracker(store), Performance(store)
        self.lock = threading.RLock()
        self.action_lock = threading.Lock()
        self.worker = None if test else SyncWorker(store, folder)
        self.main = self.floating = self.local = None
        self.ready = threading.Event()
        self.stop_event = threading.Event()
        self.notified = self.exiting = False
        self.pending_post = None
        self.positioned = False
        self.next_refresh = 0
        self.cached_rows = []
        self.theme = bool(store.setting("dark", True))
        with Image.open(ASSETS / "icon.png") as original:
            icon = original.convert("RGBA")
        self.tray = pystray.Icon("FocusTracker", icon, APP_NAME,
            pystray.Menu(pystray.MenuItem("باز کردن Focus Tracker", self.activate, default=True),
                         pystray.MenuItem("داشبورد", lambda: self.open_dashboard()),
                         pystray.MenuItem("مرکز داده و خروجی", lambda: self.open_dashboard("center.html")),
                         pystray.MenuItem("خروج از برنامه", self.exit_app)))

    def windows(self, startup):
        common = dict(resizable=False, frameless=True, easy_drag=False,
                      background_color="#17181c" if self.theme else "#f5f6fa")
        self.main = webview.create_window(APP_NAME, self.url("shell.html"), width=444, height=528,
                                          hidden=startup, on_top=self.store.setting("top", False), **common)
        self.floating = webview.create_window("Focus Tracker · Timer", self.url("shell.html", floating=True),
                                              width=284, height=70, min_size=(264, 66), hidden=True,
                                              focus=False, on_top=True, **common)
        self.main.events.before_show += self.prepare_main
        self.floating.events.before_show += self.prepare_floating
        self.floating.events.loaded += self.ready.set
        self.main.events.closing += self.closing
        self.main.events.minimized += self.on_minimized
        self.main.events.restored += self.on_restored

    def prepare_main(self):
        hwnd = handle(self.main)
        round_window(hwnd)
        saved = self.store.setting("position")
        if saved:
            x, y = self.main.native.Location.X, self.main.native.Location.Y
            win32gui.SetWindowPos(hwnd, 0, *saved, 0, 0, win32con.SWP_NOSIZE | win32con.SWP_NOZORDER)
            if not visible_on_screen(hwnd):
                win32gui.SetWindowPos(hwnd, 0, x, y, 0, 0, win32con.SWP_NOSIZE | win32con.SWP_NOZORDER)

    def prepare_floating(self):
        hwnd = handle(self.floating)
        # WinForms recreates the HWND when ShowInTaskbar changes. Preserve the
        # handle that the WebView2 controller is being initialized against.
        style = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
        style = (style & ~win32con.WS_EX_APPWINDOW) | win32con.WS_EX_TOOLWINDOW
        win32gui.SetWindowLong(hwnd, win32con.GWL_EXSTYLE, style)
        round_window(hwnd)

    def monitor(self):
        self.tray.run_detached()
        while not self.stop_event.wait(.38):
            with self.lock:
                self.tracker.tick()
                row = self.tracker.row
                alert = bool(row and row["mode"] == "timer" and row["status"] == "running"
                             and row["actual"] >= row["planned"] and not self.notified)
                if alert:
                    self.notified = True
            if alert:
                if self.store.setting("sound", True):
                    winsound.MessageBeep(winsound.MB_ICONASTERISK)
                if self.store.setting("notify", True):
                    self.tray.notify("زمان برنامه‌ریزی‌شده تمام شد. جلسه همچنان ادامه دارد.", APP_NAME)

    def url(self, filename="", floating=False):
        return f"http://127.0.0.1:{self.local.server_port}/focus/{filename}#key={self.token}" + ("&float=1" if floating else "")

    def open_dashboard(self, filename=""):
        webbrowser.open(self.url(filename))

    def save_positions(self):
        if self.main.native and not win32gui.IsIconic(handle(self.main)):
            self.store.set("position", list(win32gui.GetWindowRect(handle(self.main))[:2]))
        if self.positioned:
            self.store.set("floating_position", list(win32gui.GetWindowRect(handle(self.floating))[:2]))

    def activate(self, *_):
        if not self.ready.wait(12) or self.exiting:
            return False
        if self.positioned:
            self.store.set("floating_position", list(win32gui.GetWindowRect(handle(self.floating))[:2]))
        self.floating.hide()
        self.main.show()
        self.main.restore()
        hwnd = handle(self.main)
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        return bool(win32gui.IsWindowVisible(hwnd))

    def reveal(self):
        if not self.ready.is_set() or self.exiting:
            return False
        hwnd = handle(self.floating)
        if win32gui.IsWindowVisible(hwnd) and visible_on_screen(hwnd):
            return True
        self.floating.show()
        saved = list(win32gui.GetWindowRect(hwnd)[:2]) if self.positioned else self.store.setting("floating_position")
        place_floating(hwnd, saved)
        self.positioned = True
        return bool(win32gui.IsWindowVisible(hwnd)) and visible_on_screen(hwnd)

    def on_minimized(self):
        with self.lock:
            active = bool(self.tracker.row)
        if active and self.main.native and win32gui.IsIconic(handle(self.main)):
            self.reveal()

    def on_restored(self):
        if self.positioned and win32gui.IsWindowVisible(handle(self.main)) and not win32gui.IsIconic(handle(self.main)):
            self.store.set("floating_position", list(win32gui.GetWindowRect(handle(self.floating))[:2]))
            self.floating.hide()

    def closing(self):
        if self.exiting:
            return True
        threading.Thread(target=self.hide_to_tray, daemon=True).start()
        return False

    def hide_to_tray(self):
        self.save_positions()
        self.main.hide()
        with self.lock:
            active = bool(self.tracker.row)
        if active:
            self.reveal()

    def interrupt(self):
        with self.lock:
            self.tracker.interrupt()

    def exit_app(self, *_):
        if self.exiting:
            return
        self.exiting = True
        self.interrupt()
        self.save_positions()
        self.stop_event.set()
        if self.worker:
            self.worker.stop_event.set()
            self.worker.wake.set()
        self.tray.stop()
        self.floating.destroy()
        self.main.destroy()

    def state(self):
        with self.lock:
            row = self.tracker.row
            if time.monotonic() >= self.next_refresh:
                self.cached_rows = self.store.rows()
                self.next_refresh = time.monotonic() + 2
            day = day_at()
            today = total(self.cached_rows + ([row] if row else []), day, day)
            return {"session": {k: row[k] for k in ("id", "mode", "status", "actual", "planned", "context")} if row else None,
                    "today": today, "pending_post": self.pending_post, "ready": self.ready.is_set(),
                    "dark": self.theme, "sync": self.worker.status if self.worker else "disabled"}

    @staticmethod
    def select_preferences(store):
        return {key: bool(store.setting(key, value)) for key, value in PREFS.items()}

    def metadata(self):
        return {"prefs": {**self.select_preferences(self.store), "startup": startup_enabled() if not self.test else False,
                          "goal": self.store.setting("goal", 0), "has_key": bool(not self.test and read_key(self.folder))},
                "session_default": self.store.setting("context", {}), "project_categories": self.store.category_list(True),
                "event_categories": self.performance.event_categories(), "forms": FORM_FIELDS, "labels": LABELS,
                "choices": {"area": AREAS, "activity": TYPES, "outcome": OUTCOMES},
                "daily": self.performance.daily_checkin(day_at())}

    def begin(self, body):
        mode = body["mode"]
        seconds = int(body.get("seconds") or 0) if mode == "timer" else None
        if not self.ready.wait(8):
            raise ValueError("پنجرهٔ شناور هنوز آماده نشده است. دوباره تلاش کنید.")
        pre = normalize("pre", body.get("pre") or {})
        with self.lock:
            self.notified = False
            self.tracker.start(mode, seconds, self.store.setting("context", {}))
            if pre:
                self.performance.save("pre", {"session_id": self.tracker.row["id"], "fields": pre})
        self.save_positions()
        if not self.reveal():
            self.activate()
            return {"warning": "جلسه شروع شد و پنجرهٔ اصلی برای کنترل آن باز ماند."}
        self.main.minimize()
        hwnd = handle(self.main)
        if not win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_MINIMIZE)
        return {}

    def finish(self, body):
        with self.lock:
            row = self.tracker.row
            if row:
                if row["status"] == "review" and not body.get("confirm"):
                    return {"confirm": True}
                self.tracker.stop()
                if row["status"] == "done" and self.store.setting("ask_post", True):
                    self.pending_post = row["id"]
                self.next_refresh = 0
        self.activate()
        if self.worker:
            self.worker.wake.set()
        return {}

    def settings(self, body):
        prefs = body.get("prefs", {})
        sync_key = (body.get("key") or "").strip()
        try:
            goal = int(prefs.get("goal") or 0)
        except (ValueError, TypeError) as exc:
            raise ValueError("هدف روزانه باید بر حسب دقیقه باشد.") from exc
        if not 0 <= goal <= 1440:
            raise ValueError("هدف روزانه باید بین صفر و ۱۴۴۰ دقیقه باشد.")
        if sync_key and not re.fullmatch(r"[A-Za-z0-9_-]{43}", sync_key):
            raise ValueError("کلید همگام‌سازی معتبر نیست.")
        if not self.test:
            if "startup" in prefs:
                set_startup(bool(prefs["startup"]))
            if sync_key:
                write_key(self.folder, sync_key)
        for key in PREFS.keys() & prefs.keys():
            self.store.set(key, bool(prefs[key]))
        self.store.set("goal", goal)
        if self.worker:
            self.worker.wake.set()
        self.theme = bool(self.store.setting("dark", True))
        topmost = win32con.HWND_TOPMOST if self.store.setting("top", False) else win32con.HWND_NOTOPMOST
        win32gui.SetWindowPos(handle(self.main), topmost, 0, 0, 0, 0,
                              win32con.SWP_NOMOVE | win32con.SWP_NOSIZE | win32con.SWP_NOACTIVATE)
        return {}

    def backup(self, restore=False):
        if restore and self.tracker.row:
            raise ValueError("پیش از بازیابی، جلسهٔ فعال را پایان دهید.")
        chosen = self.main.create_file_dialog(webview.FileDialog.OPEN if restore else webview.FileDialog.SAVE,
                                               save_filename="focus-backup.sqlite", file_types=("SQLite (*.sqlite)",))
        if not chosen:
            return {"cancelled": True}
        path = chosen[0] if isinstance(chosen, (tuple, list)) else chosen
        if not path:
            return {"cancelled": True}
        with self.lock:
            if restore:
                folder = self.folder / "backups"
                folder.mkdir(exist_ok=True)
                checked_backup(self.store, folder / f"focus-before-restore-{time.time_ns()}.sqlite")
                self.store.restore(path)
                self.next_refresh = 0
            else:
                ending = path if path.lower().endswith(".sqlite") else path + ".sqlite"
                checked_backup(self.store, ending)
        return {}

    def command(self, body):
        with self.action_lock:
            return self.dispatch(body)

    def dispatch(self, body):
        action = body["action"]
        if action == "begin":
            return self.begin(body)
        if action == "finish":
            return self.finish(body)
        if action == "show":
            self.activate()
        elif action == "minimize":
            self.main.minimize()
        elif action == "close":
            self.hide_to_tray()
        elif action == "meta":
            return self.metadata()
        elif action == "settings":
            return self.settings(body)
        elif action == "backup":
            return self.backup()
        elif action == "restore":
            return self.backup(restore=True)
        elif action == "dashboard":
            self.open_dashboard()
        elif action == "center":
            self.open_dashboard("center.html")
        elif action == "site":
            webbrowser.open(ORIGIN + "/focus")
        elif action == "key":
            key = read_key(self.folder) if not self.test else ""
            return {"key": key}
        elif action == "pause":
            with self.lock:
                row = self.tracker.row
                if row:
                    if row["status"] == "running":
                        self.tracker.pause()
                    elif row["status"] != "review" or body.get("confirm"):
                        self.tracker.resume()
                    else:
                        return {"confirm": True}
        elif action == "reset":
            with self.lock:
                self.tracker.reset()
                self.notified = False
            self.activate()
        elif action == "details":
            fields = normalize_context(body["fields"])
            with self.lock:
                self.store.set("context", {k: fields[k] for k in ("area", "project", "task", "activity") if k in fields})
                if self.tracker.row:
                    self.tracker.row["context"] = fields
                    self.store.save(self.tracker.row)
                else:
                    self.store.set("context", fields)
        elif action == "manual":
            with self.lock:
                self.tracker.tick()
                self.store.manual(body["day"], body["minutes"], body["start"], body["end"], body["fields"])
                self.next_refresh = 0
            if self.worker:
                self.worker.wake.set()
        elif action == "observe":
            kind = body["kind"]
            if kind not in ("daily", "pre", "post", "event"):
                raise ValueError("نوع ثبت معتبر نیست.")
            self.performance.save(kind, body)
            if kind == "post":
                with self.lock:
                    self.pending_post = None
        elif action == "skip_post":
            with self.lock:
                self.pending_post = None
        else:
            raise ValueError("درخواست معتبر نیست.")
        return {}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--startup", action="store_true")
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--font-dir", type=Path)
    args = parser.parse_args()
    folder = (args.data_dir or Path(os.environ["LOCALAPPDATA"]) / APP_NAME).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    identity = hashlib.sha256(str(folder).lower().encode()).hexdigest()[:20]
    instance = DesktopInstance(identity)
    if not instance.primary:
        try:
            return 0 if instance.notify() else 1
        finally:
            instance.close()

    logging.basicConfig(filename=folder / "desktop.log", encoding="utf-8", level=logging.WARNING)
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("AmirHosseinDanesh.FocusTracker")
    store = Store(folder / "focus.sqlite")
    token = secrets.token_urlsafe(32)
    desktop = Desktop(store, folder, token, args.data_dir is not None)
    font_dir = args.font_dir or (ASSETS / "fonts")
    local = start_local(store, token, ASSETS, desktop=desktop, fonts=font_dir)
    desktop.local = local
    try:
        desktop.windows(args.startup)
        instance.listen(desktop.activate, desktop.interrupt)
        webview.start(desktop.monitor, gui="edgechromium", private_mode=True)
    finally:
        desktop.stop_event.set()
        instance.close()
        local.shutdown()
        local.server_close()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        LOG.exception("Desktop initialization failed")
        raise
