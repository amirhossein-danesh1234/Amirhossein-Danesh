import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from core import Store, day_at

IS_WINDOWS = sys.platform == "win32"
if IS_WINDOWS:
    from desktop import Desktop


@unittest.skipUnless(IS_WINDOWS, "Windows desktop controller")
class DesktopTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.store = Store(self.folder / "focus.sqlite")
        self.desktop = Desktop(self.store, self.folder, "isolated", True)
        self.desktop.ready.set()
        self.desktop.main = Mock()
        self.desktop.floating = Mock()
        self.desktop.activate = Mock()
        self.desktop.save_positions = Mock()
        self.desktop.reveal = Mock(return_value=True)
        self.order = Mock()
        self.order.attach_mock(self.desktop.reveal, "reveal")
        self.order.attach_mock(self.desktop.main.minimize, "minimize")

    def test_timer_and_stopwatch_enter_floating_mode(self):
        for mode, seconds in (("timer", 1500), ("stopwatch", None)):
            with self.subTest(mode=mode), patch("desktop.handle", return_value=7), patch("desktop.win32gui.IsIconic", return_value=True):
                response = self.desktop.command({"action": "begin", "mode": mode, "seconds": seconds})
                self.assertEqual(response, {})
                self.assertEqual([call[0] for call in self.order.mock_calls], ["reveal", "minimize"])
                self.assertEqual(self.desktop.state()["session"]["mode"], mode)
                self.desktop.command({"action": "pause"})
                self.assertEqual(self.desktop.state()["session"]["status"], "paused")
                self.desktop.command({"action": "reset"})
                self.assertIsNone(self.desktop.state()["session"])
                self.order.reset_mock()

    def test_active_session_stays_controllable_if_popup_cannot_show(self):
        self.desktop.reveal.return_value = False
        response = self.desktop.command({"action": "begin", "mode": "timer", "seconds": 1500})
        self.assertIn("warning", response)
        self.desktop.main.minimize.assert_not_called()
        self.desktop.activate.assert_called_once()

    def test_manual_entry_and_precheckin_persist(self):
        self.desktop.command({"action": "manual", "day": day_at(), "minutes": "5", "start": "", "end": "", "fields": {"project": "fixture"}})
        self.assertEqual(self.store.rows()[0]["actual"], 300)
        with patch("desktop.handle", return_value=7), patch("desktop.win32gui.IsIconic", return_value=True):
            self.desktop.command({"action": "begin", "mode": "stopwatch", "pre": {"energy": 4}})
        entry, = self.desktop.performance.snapshot()["checkins"]
        self.assertEqual(entry["energy"], 4)
        self.assertEqual(entry["session_id"], self.desktop.state()["session"]["id"])
