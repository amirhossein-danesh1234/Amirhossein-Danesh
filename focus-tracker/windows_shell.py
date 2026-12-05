"""Native Windows integration for the WebView2 windows."""
import ctypes
import logging
import threading
import time
from ctypes import wintypes

import pywintypes
import win32api
import win32con
import win32event
import win32gui
import win32ts


class DesktopInstance:
    def __init__(self, identity):
        self.title = "Focus Tracker control " + identity
        self.class_name = "FocusTrackerControl"
        self.mutex = win32event.CreateMutex(None, False, "Local\\FocusTracker-" + identity)
        self.primary = win32api.GetLastError() != 183
        self.message = win32gui.RegisterWindowMessage("FocusTracker.Show")
        self.hwnd = None

    def notify(self):
        for _ in range(60):
            handle = win32gui.FindWindow(self.class_name, self.title)
            if handle:
                win32gui.PostMessage(handle, self.message, 0, 0)
                return True
            time.sleep(.1)
        return False

    def listen(self, show, interrupt):
        def receive(hwnd, message, value, extra):
            if message == self.message:
                show()
                return 0
            if (message == 0x02B1 and value in (7, 8)
                    or message == 0x0218 and value in (4, 7, 18)
                    or message == win32con.WM_QUERYENDSESSION):
                interrupt()
                return 1
            if message == win32con.WM_CLOSE:
                win32gui.DestroyWindow(hwnd)
                return 0
            if message == win32con.WM_DESTROY:
                win32gui.PostQuitMessage(0)
                return 0
            return win32gui.DefWindowProc(hwnd, message, value, extra)

        def run():
            wc = win32gui.WNDCLASS()
            wc.hInstance = win32api.GetModuleHandle(None)
            wc.lpszClassName = self.class_name
            wc.lpfnWndProc = receive
            win32gui.RegisterClass(wc)
            self.hwnd = win32gui.CreateWindow(self.class_name, self.title, 0, 0, 0, 0, 0, 0, 0, wc.hInstance, None)
            try:
                win32ts.WTSRegisterSessionNotification(self.hwnd, 0)
            except pywintypes.error:
                logging.getLogger(__name__).exception("Windows session notifications could not be registered")
            win32gui.PumpMessages()

        threading.Thread(target=run, daemon=True).start()

    def close(self):
        if self.hwnd:
            win32gui.PostMessage(self.hwnd, win32con.WM_CLOSE, 0, 0)
        self.mutex.Close()


def handle(window):
    return window.native.Handle.ToInt64()


def round_window(hwnd):
    preference = ctypes.c_int(2)
    ctypes.windll.dwmapi.DwmSetWindowAttribute(wintypes.HWND(hwnd), 33, ctypes.byref(preference), 4)


def visible_on_screen(hwnd):
    monitor = win32api.MonitorFromWindow(hwnd, win32con.MONITOR_DEFAULTTONEAREST)
    left, top, right, bottom = win32api.GetMonitorInfo(monitor)["Work"]
    x, y, x2, y2 = win32gui.GetWindowRect(hwnd)
    return x >= left - 1 and y >= top - 1 and x2 <= right + 1 and y2 <= bottom + 1


def place_floating(hwnd, saved):
    monitor = win32api.MonitorFromPoint(win32gui.GetCursorPos(), win32con.MONITOR_DEFAULTTONEAREST)
    left, top, right, bottom = win32api.GetMonitorInfo(monitor)["Work"]
    x, y, x2, y2 = win32gui.GetWindowRect(hwnd)
    width, height = x2 - x, y2 - y
    px, py = saved or (right - width - 18, top + 18)
    flags = win32con.SWP_NOSIZE | win32con.SWP_NOACTIVATE | win32con.SWP_SHOWWINDOW
    win32gui.SetWindowPos(hwnd, win32con.HWND_TOPMOST, px, py, 0, 0, flags)
    if not visible_on_screen(hwnd):
        win32gui.SetWindowPos(hwnd, win32con.HWND_TOPMOST, max(left, right - width - 18),
                              max(top, min(top + 18, bottom - height)), 0, 0, flags)
