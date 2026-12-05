"""Private observations and work records. This module has no network client."""
from __future__ import annotations

import json
import math
import sqlite3
import time
from contextlib import closing
from datetime import date, datetime
from pathlib import Path
from uuid import uuid4

VERSION = 1
KINDS = {"project": "پروژه", "phase": "فاز", "work_package": "بستهٔ کاری", "task": "وظیفه"}
PARENTS = {"project": None, "phase": "project", "work_package": "phase", "task": "work_package"}
OWNERS = {"personal": "شخصی", "codex": "Codex", "hybrid": "ترکیبی", "delegated": "واگذار شده"}
WORK_STATUS = {"todo": "در صف", "in_progress": "در جریان", "completed": "کامل",
               "partial": "بخشی", "not_completed": "انجام نشد", "cancelled": "لغو شده"}
OUTCOMES = {"completed": "کامل", "partial": "بخشی", "not_completed": "انجام نشد"}
EVENT_TYPES = {
    "positive": "اتفاق مثبت", "negative": "اتفاق منفی", "mental_conflict": "درگیری ذهنی",
    "social": "تعامل اجتماعی", "obligation": "وظیفهٔ پیش‌بینی‌نشده", "fatigue": "خستگی جسمی",
    "meal": "وعدهٔ غذایی", "caffeine": "کافئین", "exercise": "ورزش", "interruption": "وقفه", "other": "سایر",
}
TABLES = ("work_items", "event_categories", "checkins", "context_events", "agent_runs", "session_work")


def field(label, kind="text", **rules):
    return dict(label=label, type=kind, **rules)


def score(label):
    return field(label, "score", min=1, max=5)


def number(label, maximum, integer=False):
    return field(label, "integer" if integer else "number", min=0, max=maximum)


def choice(label, options):
    return field(label, "choice", choices=options)


CONTEXT = {
    "mood": score("خلق‌وخو"), "mental_clarity": score("شفافیت ذهنی"),
    "physical_condition": score("وضعیت جسمی"), "energy": score("انرژی"),
    "motivation": score("انگیزه"), "stress": score("استرس"),
    "sleep_hours": number("مدت خواب (ساعت)", 24), "sleep_quality": score("کیفیت خواب"),
    "bedtime": field("زمان به خواب رفتن", "datetime"), "wake_time": field("زمان بیداری", "datetime"),
    "hunger": score("گرسنگی"), "fatigue": score("خستگی"), "location": field("محل"),
    "noise": score("سروصدای محیط"), "social_distractions": score("حواس‌پرتی اجتماعی"),
    "caffeine_mg": number("کافئین (میلی‌گرم)", 5000), "meal_time": field("زمان وعدهٔ غذایی", "datetime"),
    "exercise_minutes": number("ورزش (دقیقه)", 1440), "exercise_start": field("زمان آغاز ورزش", "datetime"),
    "notes": field("یادداشت", "textarea"),
}
POST = {
    "focus_quality": score("کیفیت تمرکز"), "goal_achievement": score("میزان دستیابی به هدف"),
    "completion": choice("وضعیت انجام", OUTCOMES),
    "interruption_count": number("تعداد وقفه‌ها", 10000, integer=True),
    "fatigue_after": score("خستگی پس از جلسه"), "outcome_description": field("شرح کوتاه نتیجه", "textarea"),
}
EVENT = {"intensity": score("شدت"), "duration_minutes": number("مدت تقریبی (دقیقه)", 10080),
         "description": field("توضیح", "textarea")}
WORK = {
    "external_id": field("شناسهٔ خارجی پایدار"), "notion_task_id": field("شناسهٔ وظیفه در Notion"),
    "planned_effort_minutes": number("تلاش برنامه‌ریزی‌شده (دقیقه)", 10000000),
    "actual_effort_minutes": number("تلاش واقعی (دقیقه)", 10000000),
    "planned_start": field("شروع برنامه‌ریزی‌شده", "datetime"), "planned_end": field("پایان برنامه‌ریزی‌شده", "datetime"),
    "actual_start": field("شروع واقعی", "datetime"), "actual_end": field("پایان واقعی", "datetime"),
    "deadline": field("مهلت", "datetime"), "completion_status": choice("وضعیت", WORK_STATUS),
    "planning": choice("نوع برنامه‌ریزی", {"planned": "برنامه‌ریزی‌شده", "unplanned": "بدون برنامه"}),
    "execution_owner": choice("مسئول اجرا", OWNERS), "delegate_name": field("نام فرد مسئول"),
}
AGENT = {
    "project_task": field("عنوان پروژه یا وظیفه"), "agent_run_id": field("شناسهٔ اجرای Codex"),
    "run_start": field("زمان شروع", "datetime"), "run_end": field("زمان پایان", "datetime"),
    "independent_runtime_minutes": number("زمان اجرای مستقل (دقیقه)", 10000000),
    "prompt_minutes": number("زمان آماده‌سازی دستور (دقیقه)", 10000000),
    "review_minutes": number("زمان بازبینی انسانی (دقیقه)", 10000000),
    "intervention_count": number("تعداد مداخله‌ها", 1000000, integer=True),
    "rework_minutes": number("زمان دوباره‌کاری انسانی (دقیقه)", 10000000),
    "outcome": field("نتیجه", "textarea"),
    "acceptance_status": choice("وضعیت پذیرش", {"first_pass": "پذیرش در تلاش اول", "after_rework": "پس از دوباره‌کاری",
                                             "rejected": "رد شده", "pending": "در انتظار"}),
    "blocker": field("محدودیت مصرف یا مانع", "textarea"), "evidence_reference": field("مرجع شواهد"),
}
FORM_FIELDS = {"daily": CONTEXT, "pre": CONTEXT, "post": POST, "event": EVENT, "work": WORK, "agent": AGENT}


def iso_day(value):
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError("تاریخ معتبر وارد کنید.")
    return value


def epoch(value):
    from core import TEHRAN
    if isinstance(value, int) and not isinstance(value, bool):
        datetime.fromtimestamp(value, TEHRAN)
        return value
    parsed = datetime.fromisoformat(value)
    return int(parsed.replace(tzinfo=TEHRAN).timestamp() if parsed.tzinfo is None else parsed.timestamp())


def normalize(form, values):
    result = {}
    for key, spec in FORM_FIELDS[form].items():
        value = values.get(key)
        if value is None or value == "":
            continue
        kind = spec["type"]
        if kind in ("text", "textarea"):
            value = str(value).strip()[:2000 if kind == "textarea" else 300]
            if not value:
                continue
        elif kind == "choice":
            if value not in spec["choices"]:
                raise ValueError(f"{spec['label']} معتبر نیست.")
        elif kind == "datetime":
            value = epoch(value)
        else:
            amount = float(value)
            if not math.isfinite(amount) or not spec["min"] <= amount <= spec["max"]:
                raise ValueError(f"{spec['label']} خارج از محدوده است.")
            if kind in ("integer", "score"):
                if not amount.is_integer():
                    raise ValueError(f"{spec['label']} باید عدد صحیح باشد.")
                amount = int(amount)
            value = amount
        result[key] = value
    pairs = (("bedtime", "wake_time"), ("planned_start", "planned_end"),
             ("actual_start", "actual_end"), ("run_start", "run_end"))
    if any(a in result and b in result and result[b] < result[a] for a, b in pairs):
        raise ValueError("زمان پایان نمی‌تواند پیش از شروع باشد.")
    if form == "work" and result.get("execution_owner") != "delegated":
        result.pop("delegate_name", None)
    if form == "agent" and {"run_start", "run_end", "independent_runtime_minutes"} <= result.keys():
        if result["independent_runtime_minutes"] * 60 > result["run_end"] - result["run_start"] + 1:
            raise ValueError("مدت مستقل نباید بیشتر از بازهٔ اجرای Codex باشد.")
    return result


def checked_backup(store, path):
    path = Path(path)
    if path.exists():
        raise ValueError("نام دیگری برای فایل پشتیبان انتخاب کنید.")
    try:
        store.backup(path)
        with closing(sqlite3.connect(path)) as check:
            if check.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("صحت نسخهٔ پشتیبان تأیید نشد.")
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return path


def migrate(store, existed):
    with store.connect() as db:
        version = db.execute("PRAGMA user_version").fetchone()[0]
    if version == VERSION:
        return
    if version != 0:
        raise ValueError(f"نسخهٔ دیتابیس پشتیبانی نمی‌شود: {version}")
    if existed:
        directory = store.path.parent / "backups"
        directory.mkdir(exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        checked_backup(store, directory / f"focus-before-v{VERSION}-{stamp}.sqlite")
    sql = Path(__file__).with_name("performance_schema.sql").read_text(encoding="utf-8-sig")
    with store.connect() as db:
        try:
            db.executescript("BEGIN IMMEDIATE;\n" + sql)
            db.executemany("INSERT OR IGNORE INTO event_categories VALUES (?,?)", EVENT_TYPES.items())
            db.execute(f"PRAGMA user_version={VERSION}")
        except BaseException:
            db.rollback()
            raise


def snapshot_extra(db):
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version not in (0, VERSION):
        raise ValueError(f"نسخهٔ پشتیبان پشتیبانی نمی‌شود: {version}")
    return {table: [tuple(row) for row in db.execute(f"SELECT * FROM {table}")]
            for table in TABLES} if version else None


def restore_extra(db, snapshot):
    if snapshot is None:
        return
    for table in reversed(TABLES):
        if table == "work_items":
            for kind in reversed(KINDS):
                db.execute("DELETE FROM work_items WHERE kind=?", (kind,))
        else:
            db.execute(f"DELETE FROM {table}")
    for table in TABLES:
        values = snapshot[table]
        if table == "work_items":
            rank = {key: index for index, key in enumerate(KINDS)}
            values = sorted(values, key=lambda row: rank[row[1]])
        if values:
            placeholders = ",".join("?" for _ in values[0])
            db.executemany(f"INSERT INTO {table} VALUES ({placeholders})", values)


def read_rows(db, table):
    rows = [dict(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY rowid")]
    for row in rows:
        if "fields" in row:
            row.update(json.loads(row.pop("fields")))
    return rows


class Performance:
    def __init__(self, store):
        self.store = store

    def event_categories(self):
        with self.store.connect() as db:
            return read_rows(db, "event_categories")

    def daily_checkin(self, day):
        with self.store.connect() as db:
            record = db.execute("SELECT fields FROM checkins WHERE kind='daily' AND day=?", (day,)).fetchone()
            return json.loads(record[0]) if record else {}

    def snapshot(self):
        with self.store.connect() as db:
            db.execute("BEGIN")
            data = {table: read_rows(db, table) for table in TABLES}
            data["sessions"] = [self.store.unpack(row) for row in db.execute(
                "SELECT * FROM sessions WHERE status='done' ORDER BY day DESC,rowid DESC")]
            data["categories"] = read_rows(db, "categories")
            return data

    def save(self, form, body):
        from core import day_at
        fields = normalize(form, body.get("fields", {})) if form in FORM_FIELDS else {}
        now = int(time.time())
        row_id = body.get("id") or str(uuid4())
        payload = json.dumps(fields, ensure_ascii=False)
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if form in ("daily", "pre", "post"):
                session_id = None if form == "daily" else body.get("session_id")
                day = iso_day(body.get("day") or day_at())
                stamp = (now if day == day_at() else None) if form == "daily" else now
                if session_id:
                    session = db.execute("SELECT day,status FROM sessions WHERE id=?", (session_id,)).fetchone()
                    if not session or (form == "post" and session["status"] != "done"):
                        raise ValueError("جلسهٔ مربوط پیدا نشد یا هنوز پایان نیافته است.")
                    day = session["day"] if form == "pre" else day_at(stamp)
                elif form != "daily":
                    raise ValueError("برای ثبت وضعیت جلسه، یک جلسه انتخاب کنید.")
                if not fields:
                    return None
                if form == "daily":
                    previous = db.execute("SELECT id,occurred_at FROM checkins WHERE kind='daily' AND day=?", (day,)).fetchone()
                else:
                    previous = db.execute("SELECT id,occurred_at FROM checkins WHERE kind=? AND session_id=?", (form, session_id)).fetchone()
                if previous:
                    row_id, stamp = previous
                    db.execute("UPDATE checkins SET fields=? WHERE id=?", (payload, row_id))
                else:
                    db.execute("INSERT INTO checkins VALUES (?,?,?,?,?,?)", (row_id, form, day, stamp, session_id, payload))
            elif form == "event":
                category_id = body["category_id"]
                stamp = epoch(body["occurred_at"]) if body.get("occurred_at") else now
                db.execute("""INSERT INTO context_events VALUES (?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                    category_id=excluded.category_id,occurred_at=excluded.occurred_at,fields=excluded.fields""",
                    (row_id, category_id, stamp, payload))
            elif form == "work":
                kind, name = body["kind"], body["name"].strip()[:240]
                parent_id = body.get("parent_id") or None
                if not name or kind not in KINDS:
                    raise ValueError("عنوان و سطح کار را مشخص کنید.")
                parent = db.execute("SELECT kind FROM work_items WHERE id=?", (parent_id,)).fetchone()
                if PARENTS[kind] != (parent[0] if parent else None) or (parent_id and not parent):
                    raise ValueError("سطح بالادستی درست را انتخاب کنید.")
                current = db.execute("SELECT kind FROM work_items WHERE id=?", (row_id,)).fetchone()
                if current and current[0] != kind:
                    raise ValueError("سطح رکورد پس از ایجاد ثابت است.")
                db.execute("""INSERT INTO work_items VALUES (?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                    parent_id=excluded.parent_id,name=excluded.name,updated_at=excluded.updated_at,fields=excluded.fields""",
                    (row_id, kind, parent_id, name, now, now, payload))
            elif form == "agent":
                work_id = body.get("work_id") or None
                if not work_id and not fields.get("project_task") and not fields.get("agent_run_id"):
                    raise ValueError("یک کار، عنوان یا شناسهٔ اجرا وارد کنید.")
                day = day_at(fields["run_start"]) if "run_start" in fields else iso_day(body.get("day") or day_at())
                db.execute("""INSERT INTO agent_runs VALUES (?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                    work_id=excluded.work_id,day=excluded.day,fields=excluded.fields""", (row_id, work_id, day, now, payload))
            elif form == "event_category":
                name = body["name"].strip()[:100]
                if not name:
                    raise ValueError("نام دسته را وارد کنید.")
                db.execute("INSERT INTO event_categories VALUES (?,?)", (row_id, name))
            elif form == "link":
                session_id = body["session_id"]
                if body.get("work_id"):
                    db.execute("INSERT OR REPLACE INTO session_work VALUES (?,?)", (session_id, body["work_id"]))
                else:
                    db.execute("DELETE FROM session_work WHERE session_id=?", (session_id,))
            else:
                raise ValueError("درخواست نامعتبر است.")
        return row_id

    def delete(self, form, row_id):
        table = {"daily": "checkins", "pre": "checkins", "post": "checkins", "event": "context_events",
                 "work": "work_items", "agent": "agent_runs"}.get(form)
        if table is None:
            raise ValueError("رکورد قابل حذف نیست.")
        with self.store.connect() as db:
            db.execute(f"DELETE FROM {table} WHERE id=?", (row_id,))
