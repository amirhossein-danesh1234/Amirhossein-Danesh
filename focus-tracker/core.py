from __future__ import annotations

import json
import sqlite3
import time
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from performance import migrate, restore_extra, snapshot_extra

TEHRAN = ZoneInfo("Asia/Tehran")
CATEGORIES = {
    "Study": ["Quantum Mechanics I", "MIT Quantum Physics I (8.04)", "MIT Quantum Physics II (8.05)",
              "MIT Quantum Physics III (8.06)", "Electromagnetism II", "Linear Algebra", "Physics Lab IV",
              "Technical English", "Early Islamic History"],
    "Work": ["Baazargaan", "UniLrn", "KAPA", "Bongaah", "Focus Tracker", "Personal Projects", "Other"],
}
AREAS = ("Study", "Work", "Personal", "Other")
TYPES = ("Deep Work", "Learning", "Problem Solving", "Coding", "Management", "Admin", "Other")
OUTCOMES = ("Completed", "Partial", "Not Completed")
FIELDS = ("area", "project", "task", "activity", "quality", "energy", "outcome", "note")


def day_at(epoch=None):
    return datetime.fromtimestamp(time.time() if epoch is None else epoch, TEHRAN).date().isoformat()


def boundaries(day):
    start = datetime.combine(date.fromisoformat(day), datetime.min.time(), TEHRAN)
    return int(start.timestamp()), int((start + timedelta(days=1)).timestamp())


def union(intervals):
    merged = []
    for start, end in sorted(intervals):
        if not merged or start > merged[-1][1]:
            merged.append([start, end])
        else:
            merged[-1][1] = max(merged[-1][1], end)
    return merged


def focus_ranges(row):
    return [(part["start"], part["end"]) for part in row["segments"] if part["kind"] == "focus"]


def total(rows, first, last):
    lo, _ = boundaries(first)
    _, hi = boundaries(last)
    timed = [(max(a, lo), min(b, hi)) for row in rows for a, b in focus_ranges(row) if a < hi and b > lo]
    untimed = sum(row["actual"] for row in rows if not row["segments"] and first <= row["day"] <= last)
    return untimed + sum(b - a for a, b in union(timed))


def normalize_context(context):
    result = {}
    for key in FIELDS:
        value = context.get(key)
        if value is None or value == "":
            continue
        if key in ("quality", "energy"):
            value = int(value)
            if not 1 <= value <= 5:
                raise ValueError("امتیاز باید بین ۱ و ۵ باشد.")
        else:
            value = str(value).strip()[:1000 if key == "note" else 160]
        result[key] = value
    return result


class Store:
    def __init__(self, path):
        self.path = Path(path)
        existed = self.path.is_file() and self.path.stat().st_size > 0
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8-sig"))
            if not db.execute("SELECT 1 FROM settings WHERE key='seeded'").fetchone():
                db.executemany("INSERT OR IGNORE INTO categories(name,area) VALUES (?,?)",
                               [(name, area) for area, names in CATEGORIES.items() for name in names])
                db.execute("INSERT INTO settings VALUES ('seeded','true')")

        migrate(self, existed)

    def connect(self):
        return Connection(self.path)

    @staticmethod
    def unpack(record):
        if record is None:
            return None
        row = dict(record)
        row["context"] = json.loads(row["context"])
        row["segments"] = json.loads(row["segments"])
        return row

    def rows(self):
        with self.connect() as db:
            return [self.unpack(row) for row in db.execute(
                "SELECT * FROM sessions WHERE status='done' ORDER BY day DESC,rowid DESC")]

    def active(self):
        with self.connect() as db:
            return self.unpack(db.execute("SELECT * FROM sessions WHERE status!='done'").fetchone())

    def setting(self, key, default=None):
        with self.connect() as db:
            row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
            return json.loads(row[0]) if row else default

    def set(self, key, value):
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, json.dumps(value)))

    @staticmethod
    def legacy_payload(row):
        return {**row, "context": {key: value for key, value in row["context"].items()
                                   if key not in ("note", "energy")}} if row else None

    @staticmethod
    def queue(db, row_id, row):
        revision = db.execute("UPDATE settings SET value=CAST(value AS INTEGER)+1 WHERE key='sequence' RETURNING value").fetchone()
        if revision is None:
            revision = db.execute("INSERT INTO settings VALUES ('sequence','1') RETURNING value").fetchone()
        db.execute("INSERT OR REPLACE INTO outbox VALUES (?,?,?)", (row_id, int(revision[0]), json.dumps(Store.legacy_payload(row))))

    def save(self, row, check_overlap=False, must_exist=False):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT status FROM sessions WHERE id=?", (row["id"],)).fetchone()
            if must_exist and not existing:
                raise ValueError("جلسه پیدا نشد.")
            if check_overlap:
                ranges = focus_ranges(row)
                for record in db.execute("SELECT * FROM sessions WHERE id!=?", (row["id"],)):
                    other = focus_ranges(self.unpack(record))
                    if any(a < d and c < b for a, b in ranges for c, d in other):
                        raise ValueError("بازه با یک جلسهٔ دیگر هم‌پوشانی دارد.")
            db.execute("""INSERT INTO sessions(id,day,mode,status,actual,context,segments,planned)
                VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET day=excluded.day,mode=excluded.mode,
                status=excluded.status,actual=excluded.actual,context=excluded.context,
                segments=excluded.segments,planned=excluded.planned""",
                (row["id"], row["day"], row["mode"], row["status"], row["actual"],
                 json.dumps(row["context"]), json.dumps(row["segments"]), row["planned"]))
            if row["status"] == "done":
                self.queue(db, row["id"], row)

    def manual(self, day, minutes, start, end, context, row_id=None):
        date.fromisoformat(day)
        if day > day_at():
            raise ValueError("تاریخ جلسه نباید در آینده باشد.")
        start = start or None
        end = end or None
        if bool(start) != bool(end):
            raise ValueError("هر دو ساعت شروع و پایان را وارد کنید.")
        segments = []
        if start:
            a = datetime.fromisoformat(f"{day}T{start}")
            b = datetime.fromisoformat(f"{day}T{end}")
            if a.tzinfo or b.tzinfo or a.date().isoformat() != day or b.date().isoformat() != day:
                raise ValueError("ساعت محلی تهران را وارد کنید.")
            if b <= a:
                b += timedelta(days=1)
            lo, hi = int(a.replace(tzinfo=TEHRAN).timestamp()), int(b.replace(tzinfo=TEHRAN).timestamp())
            if hi > time.time():
                raise ValueError("پایان جلسه نباید در آینده باشد.")
            seconds = hi - lo
            segments = [{"kind": "focus", "start": lo, "end": hi}]
        else:
            seconds = round(float(minutes or 0) * 60)
        if not 0 < seconds <= 86400:
            raise ValueError("مدت جلسه باید بین ۱ ثانیه و ۲۴ ساعت باشد.")
        row = new_row("manual", None, context, day)
        row.update(id=row_id or row["id"], status="done", actual=seconds, segments=segments)
        self.save(row, check_overlap=True, must_exist=bool(row_id))
        return row

    def edit_context(self, row_id, context):
        with self.connect() as db:
            record = db.execute("SELECT * FROM sessions WHERE id=? AND status='done'", (row_id,)).fetchone()
        row = self.unpack(record)
        if row is None:
            raise ValueError("جلسه پیدا نشد.")
        row["context"] = normalize_context(context)
        self.save(row, must_exist=True)

    def delete(self, row_id):
        with self.connect() as db:
            if db.execute("DELETE FROM sessions WHERE id=? AND status='done'", (row_id,)).rowcount:
                self.queue(db, row_id, None)

    def discard(self, row_id):
        with self.connect() as db:
            db.execute("DELETE FROM sessions WHERE id=? AND status!='done'", (row_id,))

    def pending(self):
        with self.connect() as db:
            return [{"id": a, "revision": b, "row": self.legacy_payload(json.loads(c))} for a, b, c in
                    db.execute("SELECT * FROM outbox ORDER BY revision LIMIT 100")]

    def acknowledge(self, rows):
        with self.connect() as db:
            db.executemany("DELETE FROM outbox WHERE id=? AND revision=?", [(r["id"], r["revision"]) for r in rows])

    def category_list(self, enabled_only=False):
        with self.connect() as db:
            return [dict(row) for row in db.execute("SELECT * FROM categories ORDER BY area,name")
                    if not enabled_only or row["enabled"]]

    def category(self, name, area, enabled, previous=None):
        name = name.strip()[:160]
        if not name or area not in AREAS:
            raise ValueError("نام و حوزهٔ دسته را وارد کنید.")
        with self.connect() as db:
            if previous and previous != name:
                db.execute("UPDATE categories SET name=?,area=?,enabled=? WHERE name=?", (name, area, enabled, previous))
            else:
                db.execute("INSERT OR REPLACE INTO categories VALUES (?,?,?)", (name, area, enabled))

    def backup(self, path):
        if Path(path).resolve() == self.path.resolve():
            raise ValueError("مسیر پشتیبان باید جدا باشد.")
        with self.connect() as source, Connection(path) as target:
            source.backup(target)

    def restore(self, path):
        if self.active():
            raise ValueError("ابتدا جلسهٔ فعال را پایان دهید.")
        with Connection(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True) as source:
            if source.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("نسخهٔ پشتیبان معتبر نیست.")
            rows = source.execute("SELECT id,day,mode,status,actual,context,segments,planned FROM sessions WHERE status='done'").fetchall()
            categories = source.execute("SELECT name,area,enabled FROM categories").fetchall()
            extra = snapshot_extra(source)
            if extra is not None:
                kept = {row["id"] for row in rows}
                extra["checkins"] = [row for row in extra["checkins"] if row[4] is None or row[4] in kept]
                extra["session_work"] = [row for row in extra["session_work"] if row[0] in kept]
            for item in rows:
                self.unpack(item)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM sessions WHERE status!='done'").fetchone():
                raise ValueError("ابتدا جلسهٔ فعال را پایان دهید.")
            restored = {row["id"] for row in rows}
            for old in db.execute("SELECT id FROM sessions").fetchall():
                if old[0] not in restored:
                    db.execute("DELETE FROM sessions WHERE id=?", (old[0],))
                    self.queue(db, old[0], None)
            db.execute("DELETE FROM categories")
            db.executemany("INSERT INTO categories VALUES (?,?,?)", categories)
            db.executemany("""INSERT INTO sessions(id,day,mode,status,actual,context,segments,planned)
                VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET day=excluded.day,mode=excluded.mode,
                status=excluded.status,actual=excluded.actual,context=excluded.context,
                segments=excluded.segments,planned=excluded.planned""", rows)
            restore_extra(db, extra)
            for record in rows:
                self.queue(db, record["id"], self.unpack(record))


class Connection(sqlite3.Connection):
    def __init__(self, path, **options):
        super().__init__(path, timeout=10, **options)
        self.row_factory = sqlite3.Row
        self.execute("PRAGMA foreign_keys=ON")

    def __exit__(self, *exc):
        try:
            return super().__exit__(*exc)
        finally:
            self.close()


def new_row(mode, planned, context, day):
    return dict(id=str(uuid.uuid4()), day=day, mode=mode, status="running", actual=0,
                planned=planned, context=normalize_context(context), segments=[])


class Tracker:
    def __init__(self, store, clock=time.monotonic, wall=time.time):
        self.store, self.clock, self.wall = store, clock, wall
        self.row = store.active()
        self.current = None
        self.pause_start = None
        if self.row:
            self.row["status"] = "review"
            self.store.save(self.row)

    def start(self, mode, planned, context):
        if self.row or mode not in ("timer", "stopwatch") or (mode == "timer" and not 0 < (planned or 0) <= 86400):
            raise ValueError("حالت یا مدت نامعتبر است، یا جلسه‌ای در جریان است.")
        row = new_row(mode, planned, context, day_at(self.wall()))
        self.store.save(row)
        self.row = row
        self._begin()

    def _begin(self):
        now = self.clock()
        anchor = int(self.wall())
        if self.row["segments"]:
            anchor = max(anchor, self.row["segments"][-1]["end"])
        self.current = [anchor, now, now, self.wall(), len(self.row["segments"]), self.row["actual"]]
        self.pause_start = None

    def tick(self):
        if not self.current:
            return
        start, started, checked, last_wall, index, base = self.current
        now, wall = self.clock(), self.wall()
        if now - checked > 8 or abs((now - checked) - (wall - last_wall)) > 3 or now < checked:
            self.interrupt()
            return
        elapsed = int(now - started)
        if elapsed > self.row["actual"] - base:
            self.row["segments"][index:] = [{"kind": "focus", "start": start, "end": start + elapsed}]
            self.row["actual"] = base + elapsed
            self.store.save(self.row)
        self.current[2:4] = now, wall

    def pause(self):
        self.tick()
        if self.row and self.row["status"] == "running":
            self.current = None
            self.pause_start = (self.clock(), int(self.wall()))
            self.row["status"] = "paused"
            self.store.save(self.row)

    def interrupt(self):
        if self.row and self.row["status"] != "review":
            self.current = self.pause_start = None
            self.row["status"] = "review"
            self.store.save(self.row)

    def _record_pause(self):
        if self.pause_start:
            started, wall = self.pause_start
            elapsed = int(self.clock() - started)
            end_wall = int(self.wall())
            if elapsed >= 0 and abs((end_wall - wall) - elapsed) <= 3:
                start = max(wall, self.row["segments"][-1]["end"] if self.row["segments"] else wall)
                self.row["segments"].append({"kind": "pause", "start": start, "end": start + elapsed})

    def resume(self):
        if self.row and self.row["status"] in ("paused", "review"):
            self._record_pause()
            self.row["status"] = "running"
            self.store.save(self.row)
            self._begin()

    def stop(self):
        self.tick()
        if not self.row:
            return
        self._record_pause()
        if self.row["actual"]:
            self.row["status"] = "done"
            self.store.save(self.row)
        else:
            self.store.discard(self.row["id"])
        self.row = self.current = self.pause_start = None

    def reset(self):
        if self.row:
            self.store.discard(self.row["id"])
        self.row = self.current = self.pause_start = None
