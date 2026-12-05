from __future__ import annotations

import csv
import io
import json
import statistics
import time
import zipfile
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone

from core import FIELDS, TEHRAN, boundaries, day_at, focus_ranges, total
from performance import AGENT, CONTEXT, EVENT, POST, WORK, iso_day

SCHEMA_VERSION = "2.0"
TIMEZONE = "Asia/Tehran"
WORK_FILES = {"project": "projects", "phase": "phases", "work_package": "work_packages", "task": "tasks"}
TIME_FIELDS = {"bedtime", "wake_time", "meal_time", "exercise_start", "planned_start", "planned_end", "actual_start",
               "actual_end", "deadline", "run_start", "run_end", "occurred_at", "created_at", "updated_at"}
HEADERS = {
    "focus_sessions": ("id", "day", "mode", "status", "planned_seconds", "actual_seconds", "work_id", *FIELDS),
    "focus_segments": ("id", "session_id", "sequence", "kind", "start_utc", "end_utc", "duration_seconds"),
    "daily_checkins": ("id", "kind", "day", "occurred_at", "session_id", *CONTEXT),
    "session_checkins": ("id", "kind", "day", "occurred_at", "session_id", *CONTEXT, *POST),
    "context_events": ("id", "category_id", "occurred_at", *EVENT),
    "event_categories": ("id", "name"),
    "agent_runs": ("id", "work_id", "day", "created_at", *AGENT),
    "categories": ("name", "area", "enabled"),
    **{kind: ("id", "kind", "parent_id", "name", "created_at", "updated_at", *WORK) for kind in WORK_FILES.values()},
}
SUMMARY_HEADERS = ("first", "last", "focus_minutes", "days_with_focus", "sessions", "timed_sessions",
                   "mean_focus_quality", "checkins", "context_events", "agent_runs", "completed_tasks",
                   "completed_sessions", "partial_sessions", "not_completed_sessions",
                   "personal_minutes_from_agent_logs")


def utc(value):
    return datetime.fromtimestamp(value, timezone.utc).isoformat().replace("+00:00", "Z") if value is not None else None


def day_list(first, last):
    begin = date.fromisoformat(first)
    return [(begin + timedelta(days=index)).isoformat() for index in range((date.fromisoformat(last) - begin).days + 1)]


def interval_hit(start, end, lo, hi):
    return start is not None and start < hi and (end > lo if end is not None and end > start else start >= lo)


def session_hit(row, first, last, lo, hi):
    intervals = focus_ranges(row)
    return any(interval_hit(a, b, lo, hi) for a, b in intervals) if intervals else first <= row["day"] <= last


def available_range(data):
    days = [day_at()]
    for table in ("sessions", "checkins", "agent_runs", "work_items", "context_events"):
        for row in data[table]:
            if row.get("day"):
                days.append(row["day"])
            for key, stamp in row.items():
                if key in TIME_FIELDS and stamp is not None:
                    days.append(day_at(stamp))
            for part in row.get("segments", []):
                days.extend((day_at(part["start"]), day_at(max(part["start"], part["end"] - 1))))
    return min(days), max(days)


def select(data, first, last, all_data=False):
    first, last = (available_range(data) if all_data else (iso_day(first), iso_day(last)))
    if first > last:
        raise ValueError("تاریخ شروع باید پیش از پایان باشد.")
    if not all_data and (date.fromisoformat(last) - date.fromisoformat(first)).days > 3653:
        raise ValueError("برای بازهٔ بیش از ۱۰ سال، همهٔ داده‌ها را انتخاب کنید.")
    lo, _ = boundaries(first)
    _, hi = boundaries(last)
    sessions = [row for row in data["sessions"] if session_hit(row, first, last, lo, hi)]
    session_ids = {row["id"] for row in sessions}
    links = {item["session_id"]: item["work_id"] for item in data["session_work"] if item["session_id"] in session_ids}
    checkins = [row for row in data["checkins"] if row.get("session_id") in session_ids or row["kind"] == "daily"
                and (first <= row["day"] <= last or any(interval_hit(row.get(key), row.get(end), lo, hi)
                for key, end in (("bedtime", "wake_time"), ("meal_time", ""), ("exercise_start", ""))))]
    events = [row for row in data["context_events"] if interval_hit(
        row["occurred_at"], row["occurred_at"] + round(row.get("duration_minutes", 0) * 60), lo, hi)]
    agents = [row for row in data["agent_runs"] if all_data or first <= row["day"] <= last
              or interval_hit(row.get("run_start"), row.get("run_end"), lo, hi)]
    work_ids = set(links.values()) | {row["work_id"] for row in agents if row.get("work_id")}
    by_id = {row["id"]: row for row in data["work_items"]}
    for row in by_id.values():
        dated = [("planned_start", "planned_end"), ("actual_start", "actual_end"), ("deadline", ""), ("created_at", ""), ("updated_at", "")]
        if all_data or any(interval_hit(row.get(a), row.get(b), lo, hi) for a, b in dated):
            work_ids.add(row["id"])
    for row_id in tuple(work_ids):
        while row_id in by_id and by_id[row_id]["parent_id"]:
            row_id = by_id[row_id]["parent_id"]
            work_ids.add(row_id)
    return dict(first=first, last=last, sessions=sessions, checkins=checkins, context_events=events,
                agent_runs=agents, work_items=[row for row in by_id.values() if row["id"] in work_ids],
                event_categories=data["event_categories"], categories=data["categories"], links=links)


def measure(value=None, n=0, eligible=None, minimum=1):
    return dict(value=value if n >= minimum else None, samples=n, eligible=n if eligible is None else eligible,
                status="ok" if n >= minimum and value is not None else "insufficient_data" if n else "unknown")


def average(values, eligible=None, minimum=1):
    return measure(round(statistics.mean(values), 2) if values else None, len(values), eligible, minimum)


def grouped(observations, eligible, minimum=2):
    groups = defaultdict(list)
    for label, amount in observations:
        if label is not None and amount is not None:
            groups[str(label)].append(amount)
    return {key: average(values, eligible, minimum) for key, values in sorted(groups.items())}


def metrics(view, private=False):
    sessions = view["sessions"]
    first, last = view["first"], view["last"]
    work = {row["id"]: row for row in view["work_items"]}
    linked = view["links"]
    people = sessions
    checkins = view["checkins"] if not private else []
    by_day, by_session = {}, {}
    post = {}
    for record in checkins:
        if record["kind"] == "daily":
            by_day[record["day"]] = record
        elif record["kind"] == "pre":
            by_session[record["session_id"]] = record
        else:
            post[record["session_id"]] = record
    events = view["context_events"] if not private else []
    period_checkins = [row for row in checkins if first <= row["day"] <= last]
    agents = view["agent_runs"]
    lo, _ = boundaries(first)
    _, hi = boundaries(last)
    affected_days = set()
    for row in people:
        spans = [(max(a, lo), min(b, hi)) for a, b in focus_ranges(row) if a < hi and b > lo]
        if spans:
            for a, b in spans:
                affected_days.update(day_list(day_at(a), day_at(b - 1)))
        elif not focus_ranges(row) and first <= row["day"] <= last:
            affected_days.add(row["day"])
    days = sorted(affected_days)
    focus_by_day = {day: total(people, day, day) / 60 for day in days}
    weeks = defaultdict(float)
    for day, amount in focus_by_day.items():
        local = date.fromisoformat(day)
        weeks[(local - timedelta(days=(local.weekday() + 2) % 7)).isoformat()] += amount
    day_count = (date.fromisoformat(last) - date.fromisoformat(first)).days + 1
    week_count = ((date.fromisoformat(first).weekday() + 2) % 7 + day_count + 6) // 7
    quality_time, quality_environment, duration_energy, duration_sleep, meal_samples, activities = ([] for _ in range(6))
    quality, interruptions, timed = [], [], []
    outcomes = Counter()
    meal_times = sorted({item["occurred_at"] for item in events if item["category_id"] == "meal"} |
                        {item["meal_time"] for item in checkins if "meal_time" in item})
    for row in people:
        day_context = by_day.get(row["day"], {})
        context = day_context | by_session.get(row["id"], {})
        result = post.get(row["id"], {})
        rating = result.get("focus_quality", row["context"].get("quality"))
        energy = context.get("energy", row["context"].get("energy")) if not private else None
        duration = total([row], first, last) / 60
        spans = focus_ranges(row)
        start = spans[0][0] if spans and lo <= spans[0][0] < hi else None
        if start is not None:
            timed.append((start, spans[-1][1], linked.get(row["id"]) or (row["context"].get("project"), row["context"].get("task"))))
            if rating is not None:
                quality_time.append((f"{datetime.fromtimestamp(start, TEHRAN).hour:02}:00", rating))
            if meal_times:
                delta = start - min(meal_times, key=lambda stamp: abs(stamp - start))
                if abs(delta) <= 7200:
                    meal_samples.append(("after" if delta >= 0 else "before", duration))
        if rating is not None:
            quality.append(rating)
            environment = context.get("location") or (f"noise {context['noise']}/5" if "noise" in context else None)
            quality_environment.append((environment, rating))
        duration_energy.append((energy, duration))
        sleep = context.get("sleep_hours")
        duration_sleep.append((("<6 h" if sleep < 6 else "6–<8 h" if sleep < 8 else "8+ h") if sleep is not None else None, duration))
        activities.append((row["context"].get("activity"), duration))
        count = result.get("interruption_count")
        if count is None and spans:
            pauses = sum(part["kind"] == "pause" and lo <= part["start"] < hi for part in row["segments"])
            count = pauses if pauses or row["mode"] != "manual" else None
        if count is not None and duration > 0:
            interruptions.append((count, duration))
        outcome = result.get("completion") or row["context"].get("outcome")
        if outcome:
            key = {"Completed": "completed", "Partial": "partial", "Not Completed": "not_completed"}.get(outcome, outcome)
            outcomes[key] += 1
    def known(label):
        return bool(label) and (not isinstance(label, tuple) or any(label))
    comparisons = [(a[2], b[2]) for a, b in zip(sorted(timed, key=lambda item: item[0]), sorted(timed, key=lambda item: item[0])[1:])
                   if known(a[2]) and known(b[2]) and a[1] <= b[0] and day_at(a[0]) == day_at(b[0])]
    owner_totals, project_progress = Counter(), defaultdict(Counter)
    paired_efforts = []
    eligible_work = []
    unplanned = []
    carry = []
    completed_ids = set()
    for item in work.values():
        if item["kind"] == "task":
            eligible_work.append(item)
            status = item.get("completion_status")
            actual_end = item.get("actual_end")
            if status == "completed" and actual_end is not None and lo <= actual_end < hi:
                completed_ids.add(item["id"])
            if item.get("planning"):
                unplanned.append(item["planning"] == "unplanned")
            threshold = item.get("deadline", item.get("planned_end"))
            if threshold is not None and threshold < hi and status != "cancelled":
                if actual_end is None and status in ("todo", "in_progress", "partial", "not_completed") or actual_end is not None and actual_end >= hi:
                    carry.append(item["id"])
            root = item
            while root.get("parent_id") in work:
                root = work[root["parent_id"]]
            project_progress[root["id"]][item.get("completion_status", "unknown")] += 1
        if item.get("execution_owner"):
            owner_totals[item["execution_owner"]] += 1
        if "planned_effort_minutes" in item and "actual_effort_minutes" in item:
            paired_efforts.append(dict(id=item["id"], kind=item["kind"], planned=item["planned_effort_minutes"],
                                       actual=item["actual_effort_minutes"],
                                       error=item["actual_effort_minutes"] - item["planned_effort_minutes"]))
    assessable = [row["acceptance_status"] for row in agents if row.get("acceptance_status") in
                  ("first_pass", "after_rework", "rejected")]
    human = {row["id"]: round(sum(row[key] for key in ("prompt_minutes","review_minutes","rework_minutes")), 2)
             for row in agents if all(key in row for key in ("prompt_minutes", "review_minutes", "rework_minutes"))}
    personal = total(people, first, last) / 60
    return {
        "range": {"first": first, "last": last},
        "focus_minutes": measure(round(personal, 2), len(people), len(sessions)),
        "focus_capacity_per_day": average(list(focus_by_day.values()), day_count),
        "focus_capacity_per_week": average(list(weeks.values()), week_count),
        "focus_quality": average(quality, len(people)),
        "focus_quality_by_time": grouped(quality_time, len(people)),
        "focus_quality_by_environment": grouped(quality_environment, len(people)),
        "duration_by_energy": grouped(duration_energy, len(people)),
        "duration_by_sleep": grouped(duration_sleep, len(people)),
        "duration_near_meals": grouped(meal_samples, len(people)),
        "duration_by_activity": grouped(activities, len(people), 1),
        "duration_distribution": {"under_25": sum(total([row], first, last) < 1500 for row in people),
                                  "25_to_59": sum(1500 <= total([row], first, last) < 3600 for row in people),
                                  "60_plus": sum(total([row], first, last) >= 3600 for row in people), "samples": len(people)},
        "context_switch_frequency": measure(round(sum(a != b for a, b in comparisons) / len(comparisons) * 100, 2)
                                            if comparisons else None, len(comparisons), max(0, len(timed) - 1)),
        "interruption_rate_per_hour": measure(round(sum(count for count, _ in interruptions) /
                                               sum(amount for _, amount in interruptions) * 60, 2) if interruptions else None,
                                               len(interruptions), len(people)),
        "effort_pairs": paired_efforts,
        "estimation_error": average([item["error"] for item in paired_efforts], len(work)),
        "unplanned_work": measure(sum(unplanned), len(unplanned), len(eligible_work)),
        "carryover_tasks": measure(len(carry), sum(("deadline" in item or "planned_end" in item)
                                               and ("completion_status" in item or "actual_end" in item) for item in eligible_work),
                                   len(eligible_work)),
        "carryover_ids": carry,
        "project_progress": {key: dict(value) for key, value in project_progress.items()},
        "agent_human_effort": average(list(human.values()), len(agents)),
        "agent_human_effort_by_run": human,
        "first_pass_agent_acceptance": measure(round(100 * assessable.count("first_pass") / len(assessable), 2)
                                               if assessable else None, len(assessable), len(agents)),
        "independent_agent_minutes": measure(round(sum(row["independent_runtime_minutes"] for row in agents
                                               if "independent_runtime_minutes" in row), 2),
                                               sum("independent_runtime_minutes" in row for row in agents), len(agents)),
        "session_outcomes": dict(outcomes), "completed_tasks": len(completed_ids), "execution_owners": dict(owner_totals),
        "coverage": dict(days_with_focus=len(days), range_days=day_count, sessions=len(sessions),
                         personal_sessions=len(people), timed_sessions=sum(bool(focus_ranges(row)) for row in people),
                         quality_ratings=len(quality), checkins=len(period_checkins), events=len(events), work_items=len(work),
                         agent_runs=len(agents), work_effort_pairs=len(paired_efforts)),
    }


def timeline(view):
    work = {row["id"]: row for row in view["work_items"]}
    event_names = {row["id"]: row["name"] for row in view["event_categories"]}
    rows = []
    lo, _ = boundaries(view["first"])
    _, hi = boundaries(view["last"])

    def add(lane, kind, row_id, start, end, label):
        if interval_hit(start, end, lo, hi):
            rows.append(dict(lane=lane, kind=kind, id=row_id, start=start, end=end, label=label))

    for row in view["sessions"]:
        linked = work.get(view["links"].get(row["id"]), {})
        for span in row["segments"]:
            add("personal", span["kind"], row["id"], span["start"], span["end"],
                linked.get("name") or row["context"].get("project") or "جلسهٔ تمرکز")
    for row in view["work_items"]:
        for kind in ("planned", "actual"):
            owner = row.get("execution_owner")
            lane = "agent" if owner == "codex" else "work"
            add(lane, kind, row["id"], row.get(kind + "_start"), row.get(kind + "_end"), row["name"])
    explicit_events = {(row["category_id"], row["occurred_at"]) for row in view["context_events"]}
    for row in view["context_events"]:
        start = row["occurred_at"]
        add("context", row["category_id"], row["id"], start,
            start + round(row["duration_minutes"] * 60) if "duration_minutes" in row else None,
            event_names.get(row["category_id"], "رویداد"))
    observations = set()
    for row in view["checkins"]:
        for key, kind, label in (("meal_time", "meal", "وعدهٔ غذایی"), ("exercise_start", "exercise", "ورزش"),
                                 ("bedtime", "sleep", "خواب")):
            start = row.get(key)
            if start is None or (kind, start) in explicit_events or (kind, start) in observations:
                continue
            observations.add((kind, start))
            end = row.get("wake_time") if key == "bedtime" else (
                start + round(row["exercise_minutes"] * 60) if key == "exercise_start" and "exercise_minutes" in row else None)
            add("context", kind, row["id"], start, end, label)
    for row in view["agent_runs"]:
        add("agent", "run", row["id"], row.get("run_start"), row.get("run_end"),
            row.get("project_task") or work.get(row["work_id"], {}).get("name") or "Codex")
    return sorted(rows, key=lambda item: item["start"])


def qualified_record(name, row):
    result = {key: row.get(key) for key in HEADERS[name]}
    for key in TIME_FIELDS.intersection(result):
        result[key] = utc(result[key])
    return result


def redacted(view):
    clean = dict(view)
    clean["checkins"] = []
    clean["context_events"] = []
    clean["event_categories"] = []
    clean["categories"] = []
    clean["sessions"] = [{**row, "context": {key: value for key, value in row["context"].items()
                         if key in ("area", "activity", "quality", "outcome")}} for row in view["sessions"]]
    clean["work_items"] = [{**{key: value for key, value in row.items()
                            if key not in {"name", "external_id", "notion_task_id", "delegate_name"}}, "name": None}
                           for row in view["work_items"]]
    clean["agent_runs"] = [{key: value for key, value in row.items()
                          if key not in {"project_task", "agent_run_id", "outcome", "blocker", "evidence_reference"}} for row in view["agent_runs"]]
    return clean


def period_summary(view, private):
    summary = metrics(view, private)
    coverage = summary["coverage"]
    return {
        "first": view["first"], "last": view["last"], "focus_minutes": summary["focus_minutes"]["value"],
        "days_with_focus": coverage["days_with_focus"], "sessions": coverage["personal_sessions"],
        "timed_sessions": coverage["timed_sessions"], "mean_focus_quality": summary["focus_quality"]["value"],
        "checkins": coverage["checkins"], "context_events": coverage["events"], "agent_runs": coverage["agent_runs"],
        "completed_tasks": summary["completed_tasks"],
        "completed_sessions": summary["session_outcomes"].get("completed", 0) if summary["session_outcomes"] else None,
        "partial_sessions": summary["session_outcomes"].get("partial", 0) if summary["session_outcomes"] else None,
        "not_completed_sessions": summary["session_outcomes"].get("not_completed", 0) if summary["session_outcomes"] else None,
        "personal_minutes_from_agent_logs": round(sum(summary["agent_human_effort_by_run"].values()), 2)
        if summary["agent_human_effort_by_run"] else None,
    }


def export_data(original, first, last, all_data=False, exclude_personal=False):
    raw = select(original, first, last, all_data)
    view = redacted(raw) if exclude_personal else raw
    first, last = view["first"], view["last"]
    output = dict(schema_version=SCHEMA_VERSION, exported_at_utc=utc(int(time.time())), timezone=TIMEZONE,
                  range=dict(first=first, last=last, all_data=all_data), personal_data_excluded=exclude_personal)
    for name in HEADERS:
        output[name] = []
    for row in view["sessions"]:
        output["focus_sessions"].append(qualified_record("focus_sessions", {
            **row, **row["context"], "planned_seconds": row["planned"], "actual_seconds": row["actual"],
            "work_id": view["links"].get(row["id"]),
        }))
        for index, part in enumerate(row["segments"]):
            output["focus_segments"].append(dict(id=f"{row['id']}:{index}", session_id=row["id"], sequence=index,
                 kind=part["kind"], start_utc=utc(part["start"]), end_utc=utc(part["end"]), duration_seconds=part["end"] - part["start"]))
    for row in view["checkins"]:
        name = "daily_checkins" if row["kind"] == "daily" else "session_checkins"
        output[name].append(qualified_record(name, row))
    for row in view["work_items"]:
        name = WORK_FILES[row["kind"]]
        output[name].append(qualified_record(name, row))
    for name in ("context_events", "agent_runs", "categories", "event_categories"):
        output[name] = [qualified_record(name, row) for row in view[name]]
    days = day_list(first, last)
    output["daily_summaries"] = [period_summary(select(original, day, day), exclude_personal) for day in days]
    output["weekly_summaries"] = []
    cursor = 0
    while cursor < len(days):
        until = min(len(days), cursor + (4 - date.fromisoformat(days[cursor]).weekday()) % 7 + 1)
        output["weekly_summaries"].append(period_summary(select(original, days[cursor], days[until-1]), exclude_personal))
        cursor = until
    analytics = metrics(view, exclude_personal)
    output["data_coverage"] = analytics["coverage"]
    return output, view, analytics


def csv_zip(bundle, selected=None):
    target = io.BytesIO()
    names = {**{name: (name, header) for name, header in HEADERS.items()},
             "daily_summary": ("daily_summaries", SUMMARY_HEADERS), "weekly_summary": ("weekly_summaries", SUMMARY_HEADERS)}
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, (key, header) in names.items():
            if selected is not None and name not in selected:
                continue
            output = io.StringIO(newline="")
            writer = csv.DictWriter(output, fieldnames=header)
            writer.writeheader()
            for row in bundle[key]:
                safe = {name: "'" + value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@"))
                        else value for name, value in row.items()}
                writer.writerow(safe)
            archive.writestr(name + ".csv", output.getvalue().encode("utf-8-sig"))
    return target.getvalue()


def markdown_report(view, analytics, period):
    first, last = view["first"], view["last"]
    coverage = analytics["coverage"]

    def show(metric, suffix=""):
        value = metric["value"]
        return (f"{value:g}{suffix}" if isinstance(value, (int, float)) else
                "Insufficient data" if metric["status"] == "insufficient_data" else "Unknown") + (
                    f" ({metric['samples']}/{metric['eligible']} observed)" if metric["eligible"] else "")

    allocation = defaultdict(list)
    for row in view["sessions"]:
        allocation[row["context"].get("area", "Unspecified")].append(row)
    text = [
        f"# Focus Tracker · {period.title()} report", f"{first} to {last} · {TIMEZONE}", "",
        "## Time Allocation", *[f"- {area}: {total(rows, first, last)/60:g} min" for area, rows in allocation.items()],
        f"- Personal focus: {show(analytics['focus_minutes'], ' min')}",
        f"- Independent Codex runtime: {show(analytics['independent_agent_minutes'], ' min')}", "",
        "## Actual Focus Capacity",
        f"- Daily mean for observed focus days: {show(analytics['focus_capacity_per_day'], ' min')}",
        f"- Mean across observed calendar weeks, including partial weeks: {show(analytics['focus_capacity_per_week'], ' min')}", "",
        "## Task Outcomes", f"- Sessions with a stated outcome: {sum(analytics['session_outcomes'].values())}",
        *[f"- {label}: {count}" for label, count in analytics["session_outcomes"].items()],
        f"- Tasks with an actual completion timestamp in range: {analytics['completed_tasks']}", "",
        "## Energy and Context Patterns",
        *[f"- Energy {level}/5: {show(metric, ' min')}" for level, metric in analytics["duration_by_energy"].items()],
        f"- Focus quality: {show(analytics['focus_quality'], '/5')}",
        "- These are descriptive associations from recorded observations.", "",
        "## Project Progress",
    ]
    names = {row["id"]: row.get("name") for row in view["work_items"]}
    text.extend(f"- {(names.get(key) or key).replace(chr(10), ' ')}: " +
                ", ".join(f"{status} {count}" for status, count in items.items())
                for key, items in analytics["project_progress"].items())
    text.extend([
        "", "## Agent Performance", f"- Manually logged runs: {coverage['agent_runs']}",
        f"- Mean human effort per fully timed run: {show(analytics['agent_human_effort'], ' min')}",
        "- Human effort in agent logs may overlap with focus sessions and is shown separately.",
        f"- First-pass acceptance: {show(analytics['first_pass_agent_acceptance'], '%')}", "",
        "## Estimation Accuracy", f"- Mean actual minus planned effort: {show(analytics['estimation_error'], ' min')}", "",
        "## Potential Bottlenecks", f"- Carryover tasks: {show(analytics['carryover_tasks'])}",
        f"- Unplanned tasks with a known classification: {show(analytics['unplanned_work'])}",
        f"- Recorded interruptions per focus hour: {show(analytics['interruption_rate_per_hour'])}", "",
        "## Missing Data",
        f"- Focus days: {coverage['days_with_focus']}/{coverage['range_days']}.",
        f"- Exact-time personal sessions: {coverage['timed_sessions']}/{coverage['personal_sessions']}.",
        f"- Quality ratings: {coverage['quality_ratings']}/{coverage['personal_sessions']}.",
        f"- Check-ins: {coverage['checkins']}. Context events: {coverage['events']}.",
    ])
    return "\n".join(text) + "\n"
