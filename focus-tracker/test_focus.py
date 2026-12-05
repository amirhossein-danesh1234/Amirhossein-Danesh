import json
import secrets
import sqlite3
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from core import Store, Tracker, boundaries, day_at, total
from local_web import start_local
from server import remote_server, signature
from sync import derive, upload


class ManualClock:
    def __init__(self):
        self.now = 1800000000
        self.monotonic = 100.0

    def add(self, seconds, wall=None):
        self.now += seconds if wall is None else wall
        self.monotonic += seconds


class TrackerTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.folder = Path(self.directory.name)
        self.store = Store(self.folder / "local.sqlite")
        self.time = ManualClock()
        self.tracker = Tracker(self.store, lambda: self.time.monotonic, lambda: self.time.now)

    def advance(self, seconds):
        for _ in range(seconds):
            self.time.add(1)
            self.tracker.tick()

    def test_timer_pause_overrun_and_reopen(self):
        self.tracker.start("timer", 3, {"project": "Test"})
        with self.assertRaises((ValueError, sqlite3.IntegrityError)):
            self.tracker.start("stopwatch", None, {})
        self.advance(2)
        self.tracker.pause()
        self.advance(4)
        self.tracker.resume()
        self.advance(4)
        self.tracker.stop()
        row, = Store(self.store.path).rows()
        self.assertEqual((row["actual"], row["planned"]), (6, 3))
        self.assertEqual([(part["kind"], part["end"] - part["start"]) for part in row["segments"]],
                         [("focus", 2), ("pause", 4), ("focus", 4)])

    def test_stopwatch_and_early_timer(self):
        for mode, planned in [("stopwatch", None), ("timer", 90)]:
            self.tracker.start(mode, planned, {})
            self.advance(2)
            self.tracker.stop()
        self.assertEqual([(row["actual"], row["planned"]) for row in self.store.rows()], [(2, 90), (2, None)])

    def test_crash_and_discard(self):
        self.tracker.start("stopwatch", None, {})
        self.advance(3)
        self.time.add(3600)
        recovered = Tracker(Store(self.store.path), lambda: self.time.monotonic, lambda: self.time.now)
        self.assertEqual((recovered.row["status"], recovered.row["actual"]), ("review", 3))
        recovered.stop()
        self.assertEqual(self.store.rows()[0]["actual"], 3)
        self.tracker = recovered
        self.tracker.start("stopwatch", None, {})
        self.tracker.reset()
        self.assertIsNone(self.store.active())

    def test_suspend_clock_change_and_lock(self):
        for elapsed, wall in [(1, 120), (1800, 1800), (1, -60), (1, 1)]:
            self.tracker.start("stopwatch", None, {})
            self.advance(2)
            self.time.add(elapsed, wall)
            if elapsed == wall == 1:
                self.tracker.interrupt()
            self.tracker.tick()
            self.assertEqual((self.tracker.row["status"], self.tracker.row["actual"]), ("review", 2))
            self.tracker.stop()

    def test_manual_midnight_overlap_and_unknown_hours(self):
        row = self.store.manual("2025-11-03", "", "23:55", "00:20", {"area": "Study"})
        self.assertEqual(day_at(row["segments"][0]["start"]), "2025-11-03")
        self.assertEqual(row["segments"][0]["start"], boundaries("2025-11-04")[0] - 300)
        with self.assertRaises(ValueError):
            self.store.manual("2025-11-04", "", "00:15", "00:40", {})
        loose = self.store.manual("2025-11-04", "40", "", "", {})
        self.assertEqual(loose["segments"], [])
        self.assertEqual(total(self.store.rows(), "2025-11-03", "2025-11-03"), 300)
        self.assertEqual(total(self.store.rows(), "2025-11-04", "2025-11-04"), 3600)
        self.assertEqual(total([row, row], "2025-11-03", "2025-11-04"), 1500)

    def test_backup_restore_and_sync_tombstone(self):
        row = self.store.manual("2025-11-03", 15, "", "", {})
        backup = self.folder / "backup.sqlite"
        self.store.backup(backup)
        extra = self.store.manual("2025-11-04", 5, "", "", {})
        self.store.edit_context(row["id"], {"task": "new"})
        self.store.restore(backup)
        self.assertEqual(self.store.rows()[0]["context"], {})
        self.assertTrue(any(change["id"] == extra["id"] and change["row"] is None for change in self.store.pending()))

    def test_offline_retry_and_encrypted_sync(self):
        secret = secrets.token_urlsafe(32)
        row = self.store.manual("2025-11-03", 15, "", "", {"task": "hidden source"})
        with self.assertRaises(OSError):
            upload(self.store, secret, "http://127.0.0.1:1")
        self.assertEqual(len(self.store.pending()), 1)
        server = remote_server("127.0.0.1", 0, self.folder / "remote.sqlite", derive("signing", secret))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        origin = f"http://127.0.0.1:{server.server_port}"
        self.assertTrue(upload(self.store, secret, origin))
        self.assertEqual(self.store.pending(), [])
        path = "/focus/api/sessions"
        with self.assertRaises(urllib.error.HTTPError) as fault:
            urllib.request.urlopen(origin + path)
        self.assertEqual(fault.exception.code, 401)
        stamp = str(int(time.time()))
        request = urllib.request.Request(origin + path, headers={"X-Focus-Time": stamp,
            "X-Focus-Signature": signature(derive("signing", secret), stamp, "GET", path, b"")})
        with urllib.request.urlopen(request) as response:
            item, = json.load(response)["rows"]
        self.assertEqual(item["id"], row["id"])
        self.assertNotIn("hidden source", json.dumps(item))
        server.store.upload([{**item, "cipher": None}])
        self.assertEqual(server.store.download("")["rows"], [item])
        self.store.delete(row["id"])
        self.assertTrue(upload(self.store, secret, origin))
        self.assertEqual(server.store.download("")["rows"], [])

    def test_loopback_requires_token(self):
        server = start_local(self.store, "local-secret", self.folder)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}/focus/api/local"
        with self.assertRaises(urllib.error.HTTPError) as fault:
            urllib.request.urlopen(url)
        self.assertEqual(fault.exception.code, 401)
        request = urllib.request.Request(url, headers={"Authorization": "Bearer local-secret"})
        with urllib.request.urlopen(request) as response:
            self.assertEqual(json.load(response)["rows"], [])


if __name__ == "__main__":
    unittest.main()
