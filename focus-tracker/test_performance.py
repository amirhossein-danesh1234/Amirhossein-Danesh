import csv
import io
import json
import sqlite3
import tempfile
import unittest
import zipfile
from contextlib import closing
from pathlib import Path

from core import Store
from performance import Performance, VERSION, checked_backup
from reporting import csv_zip, export_data, markdown_report, metrics, select, timeline


class PerformanceTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.store = Store(self.root / "focus.sqlite")
        self.performance = Performance(self.store)
        self.day = "2025-11-03"
        self.next = "2025-11-04"

    def run_form(self, form, **values):
        return self.performance.save(form, values)

    def structure(self):
        project = self.run_form("work", kind="project", name="پروژهٔ فارسی", fields={"external_id": "private-external"})
        phase = self.run_form("work", kind="phase", name="برنامه‌ریزی", parent_id=project)
        package = self.run_form("work", kind="work_package", name="تحلیل", parent_id=phase)
        task = self.run_form("work", kind="task", name="تمرین", parent_id=package, fields={
            "planned_effort_minutes": 40, "actual_effort_minutes": 50, "planned_start": self.day+"T10:00",
            "planned_end": self.day+"T11:00", "actual_start": self.day+"T10:15", "actual_end": self.day+"T11:10",
            "deadline": self.day+"T11:30", "execution_owner": "codex", "planning": "unplanned", "completion_status": "completed",
        })
        return project, phase, package, task

    def populate(self):
        project, phase, package, task = self.structure()
        timed = self.store.manual(self.day, "", "09:30", "10:00", {
            "area": "Study", "activity": "Learning", "task": "موضوع خصوصی", "note": "متن حساس", "quality": 4})
        over = self.store.manual(self.day, "", "23:55", "00:20", {"area": "Work", "activity": "Coding", "energy": 3})
        untimed = self.store.manual(self.next, "35", "", "", {})
        for row in (timed, over):
            self.run_form("link", session_id=row["id"], work_id=task)
        daily = self.run_form("daily", day=self.day, fields={
            "mood": 4, "energy": 4, "sleep_hours": 7.5, "bedtime": "2025-11-02T23:00", "wake_time": self.day+"T06:30",
            "meal_time": self.day+"T09:00", "location": "محل خصوصی", "notes": "سلام فارسی",
        })
        self.run_form("pre", session_id=timed["id"], fields={"energy": 4})
        post = self.run_form("post", session_id=timed["id"], fields={"focus_quality": 5, "goal_achievement": 4,
                             "completion": "completed", "interruption_count": 0, "outcome_description": "نتیجهٔ تست"})
        self.run_form("event", category_id="meal", occurred_at=self.day+"T09:00", fields={"description": "متن وعده"})
        self.run_form("event", category_id="exercise", occurred_at=self.day+"T06:45", fields={"duration_minutes": 20})
        custom = self.run_form("event_category", name="دستهٔ اختصاصی")
        event = self.run_form("event", category_id=custom, occurred_at=self.day+"T09:25", fields={"intensity": 2})
        for row, acceptance in ((timed, "first_pass"), (untimed, "after_rework")):
            self.run_form("agent", work_id=task, day=row["day"], fields={
                "project_task": "اجرای فارسی", "run_start": row["day"]+"T09:20", "run_end": row["day"]+"T10:30",
                "independent_runtime_minutes": 60, "prompt_minutes": 10, "review_minutes": 5, "rework_minutes": 0,
                "acceptance_status": acceptance, "evidence_reference": "https://example.test/secret",
            })
        return project, phase, package, task, timed, over, untimed, daily, post, event

    def test_optional_checkins_and_validation(self):
        self.assertIsNone(self.run_form("daily", day=self.day, fields={}))
        self.assertEqual(self.performance.snapshot()["checkins"], [])
        item = self.run_form("daily", day=self.day, fields={"mood": 4, "sleep_hours": 0, "location": ""})
        updated = self.run_form("daily", day=self.day, fields={"mood": 5})
        self.assertEqual(item, updated)
        record, = self.performance.snapshot()["checkins"]
        self.assertEqual(record["mood"], 5)
        self.assertNotIn("sleep_hours", record)
        self.assertIsNone(record["occurred_at"])
        with self.assertRaises(ValueError):
            self.run_form("daily", day=self.day, fields={"mood": 6})
        with self.assertRaises(ValueError):
            self.run_form("pre", session_id="unassigned", fields={"energy": 2})

    def test_agent_hierarchy_event_timeline_and_capacity(self):
        project, phase, package, task, timed, over, untimed, *_ = self.populate()
        data = self.performance.snapshot()
        with self.assertRaises(ValueError):
            self.run_form("work", kind="task", name="bad", parent_id=project)
        self.assertEqual([item["parent_id"] for item in data["work_items"]], [None, project, phase, package])
        one = select(data, self.day, self.day)
        next_day = select(data, self.next, self.next)
        both = select(data, self.day, self.next)
        self.assertEqual(metrics(one)["focus_minutes"]["value"], 35)
        self.assertEqual(metrics(next_day)["focus_minutes"]["value"], 55)
        stats = metrics(both)
        self.assertEqual(stats["focus_minutes"]["value"], 90)
        self.assertEqual(stats["focus_capacity_per_day"]["value"], 45)
        self.assertEqual(stats["agent_human_effort"]["value"], 15)
        self.assertEqual(stats["first_pass_agent_acceptance"]["value"], 50)
        self.assertEqual(stats["independent_agent_minutes"]["value"], 120)
        self.assertEqual(stats["focus_quality"]["value"], 5)
        self.assertEqual(stats["estimation_error"]["value"], 10)
        self.assertEqual(stats["unplanned_work"]["value"], 1)
        self.assertEqual(stats["completed_tasks"], 1)
        self.assertEqual(stats["duration_near_meals"]["after"]["status"], "insufficient_data")
        self.assertEqual(stats["duration_by_energy"]["4"]["value"], 27.5)
        points = timeline(both)
        self.assertNotIn(untimed["id"], {point["id"] for point in points})
        self.assertIn("run", {point["kind"] for point in points})
        self.assertIn("sleep", {point["kind"] for point in points})
        self.assertIn("exercise", {point["kind"] for point in points})
        self.assertEqual(sum(point["kind"] == "meal" for point in points), 1)
        self.assertTrue(all(point["lane"] == "personal" for point in points if point["id"] == timed["id"]))
        self.assertTrue(all(point["lane"] == "agent" for point in points if point["kind"] == "run"))
        self.assertTrue(any(point["id"] == over["id"] for point in timeline(next_day)))
        self.assertFalse(any("energy" in item["row"]["context"] or "note" in item["row"]["context"]
                             for item in self.store.pending()))
        self.assertEqual(len(self.store.pending()), len(data["sessions"]))

    def test_export_filters_relationships_encoding_and_privacy(self):
        project, phase, package, task, timed, over, untimed, *_ = self.populate()
        original = self.performance.snapshot()
        bundle, view, stats = export_data(original, self.day, self.day)
        self.assertEqual([item["id"] for item in bundle["tasks"]], [task])
        self.assertEqual(bundle["tasks"][0]["parent_id"], package)
        self.assertEqual(bundle["work_packages"][0]["parent_id"], phase)
        self.assertEqual(bundle["phases"][0]["parent_id"], project)
        self.assertEqual(len(bundle["focus_sessions"]), 2)
        self.assertNotIn(untimed["id"], {item["id"] for item in bundle["focus_sessions"]})
        self.assertIn(over["id"], {item["session_id"] for item in bundle["focus_segments"]})
        self.assertEqual(bundle["focus_segments"][0]["start_utc"][-1], "Z")
        self.assertEqual(bundle["daily_checkins"][0]["mood"], 4)
        self.assertIsNone(bundle["daily_checkins"][0]["stress"])
        self.assertEqual(bundle["daily_summaries"][0]["focus_minutes"], 35)
        self.assertEqual(bundle["weekly_summaries"][0]["focus_minutes"], 35)
        with zipfile.ZipFile(io.BytesIO(csv_zip(bundle))) as archive:
            for name in ("focus_sessions", "focus_segments", "daily_checkins", "session_checkins", "context_events",
                         "agent_runs", "daily_summary", "weekly_summary", "projects", "phases", "work_packages", "tasks"):
                self.assertIn(name + ".csv", archive.namelist())
            csv_rows = list(csv.DictReader(io.StringIO(archive.read("daily_checkins.csv").decode("utf-8-sig"))))
            self.assertEqual(csv_rows[0]["notes"], "سلام فارسی")
        with zipfile.ZipFile(io.BytesIO(csv_zip(bundle, ["daily_checkins"]))) as archive:
            self.assertEqual(archive.namelist(), ["daily_checkins.csv"])
        restored_json = json.loads(json.dumps(bundle, ensure_ascii=False))
        self.assertEqual(restored_json["focus_sessions"][0]["work_id"], task)
        report = markdown_report(view, stats, "daily")
        self.assertIn("Time Allocation", report)
        self.assertIn("Agent Performance", report)
        self.assertIn("Personal focus: 35 min", report)
        private, clean, private_stats = export_data(original, self.day, self.next, exclude_personal=True)
        self.assertEqual(private["daily_checkins"], [])
        self.assertEqual(private["context_events"], [])
        self.assertIsNone(private["agent_runs"][0]["evidence_reference"])
        self.assertIsNone(private["focus_sessions"][0]["note"])
        self.assertIsNone(private["projects"][0]["external_id"])
        self.assertEqual(private["tasks"][0]["id"], task)
        for text in ("محل خصوصی", "متن حساس", "سلام فارسی", "پروژهٔ فارسی", "private-external"):
            self.assertNotIn(text, json.dumps(private, ensure_ascii=False))
            self.assertNotIn(text, markdown_report(clean, private_stats, "weekly"))

    def test_real_backup_and_migration_from_v0(self):
        old = self.root / "legacy.sqlite"
        fields = {"task": "جلسهٔ حفظ‌شده", "energy": 3}
        with closing(sqlite3.connect(old)) as db:
            db.executescript(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8-sig"))
            db.execute("INSERT INTO settings VALUES ('seeded','true')")
            db.execute("INSERT INTO settings VALUES ('goal','60')")
            db.execute("INSERT INTO categories VALUES ('طبقهٔ قدیمی','Work',1)")
            db.execute("INSERT INTO sessions VALUES ('fixture',?,'manual','done',1200,?,'[]',null,0)",
                       (self.day, json.dumps(fields)))
            db.commit()
        migrated = Store(old)
        self.assertEqual(migrated.rows()[0]["context"], fields)
        self.assertEqual(migrated.setting("goal"), 60)
        self.assertEqual(migrated.category_list()[0]["name"], "طبقهٔ قدیمی")
        with migrated.connect() as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], VERSION)
        backup, = (self.root / "backups").glob("focus-before-v1-*.sqlite")
        with closing(sqlite3.connect(backup)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 0)
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(db.execute("SELECT id FROM sessions").fetchone()[0], "fixture")
        Store(old)
        self.assertEqual(len(list((self.root / "backups").glob("*.sqlite"))), 1)

    def test_restore_preserves_new_graph_and_validates_references(self):
        self.populate()
        before = self.performance.snapshot()
        backup = checked_backup(self.store, self.root / "full-copy.sqlite")
        self.run_form("event_category", name="بعد از پشتیبان")
        self.store.restore(backup)
        self.assertEqual(before, self.performance.snapshot())
        with self.store.connect() as db:
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_work_comparison_and_analytics_date_coverage(self):
        stats = metrics(select(self.performance.snapshot(), self.day, self.next))
        self.assertEqual(stats["focus_minutes"]["status"], "unknown")
        self.assertEqual(stats["focus_capacity_per_day"]["eligible"], 2)
        self.assertEqual(stats["carryover_tasks"]["status"], "unknown")


if __name__ == "__main__":
    unittest.main()
