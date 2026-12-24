"""Pure business logic for TASKFLOW automation, filtering, analytics, and insights."""

from __future__ import annotations

import calendar
import csv
import io
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

import taskflow_db as db

STATUSES = list(db.VALID_STATUSES)
PRIORITIES = list(db.VALID_PRIORITIES)
CATEGORIES = list(db.DEFAULT_CATEGORIES)

NOTIFICATION_TYPES = {
    "overdue": "Overdue task",
    "due_today": "Due today",
    "upcoming": "Upcoming deadline",
    "high_priority": "High priority alert",
    "completed": "Task completed",
}

WEEKDAY_ORDER = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
WEEKDAY_FULL = {
    "Mon": "Monday",
    "Tue": "Tuesday",
    "Wed": "Wednesday",
    "Thu": "Thursday",
    "Fri": "Friday",
    "Sat": "Saturday",
    "Sun": "Sunday",
}


def parse_iso_date(value: str | None) -> date | None:
    """Parse an ISO date string safely."""
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def parse_iso_datetime(value: str | None) -> datetime | None:
    """Parse an ISO datetime string safely."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def get_available_categories(tasks: list[dict[str, Any]]) -> list[str]:
    """Return default categories plus any custom categories present in tasks."""
    found = {t.get("category", "General") or "General" for t in tasks}
    extras = sorted(c for c in found if c not in CATEGORIES)
    return CATEGORIES + extras


def classify_task(task: dict[str, Any], today: date | None = None) -> dict[str, Any]:
    """Compute derived automation indicators without modifying actual status."""
    ref = today or date.today()
    due = parse_iso_date(task.get("due_date"))
    status = task.get("status") or ("Completed" if task.get("completed") == 1 else "Pending")
    is_completed = status == "Completed"
    priority = task.get("priority") or "Medium"

    days_until_due = (due - ref).days if due is not None else None
    is_overdue = bool(not is_completed and days_until_due is not None and days_until_due < 0)
    is_due_today = bool(not is_completed and days_until_due == 0)
    is_upcoming = bool(not is_completed and days_until_due is not None and 1 <= days_until_due <= 3)
    is_high_priority_open = bool(not is_completed and priority == "High")

    if is_completed:
        alert_level = "completed"
    elif is_overdue:
        alert_level = "overdue"
    elif is_due_today:
        alert_level = "due_today"
    elif is_upcoming:
        alert_level = "upcoming"
    elif is_high_priority_open:
        alert_level = "high_priority"
    else:
        alert_level = "normal"

    return {
        **task,
        "status": status,
        "due_date_obj": due,
        "days_until_due": days_until_due,
        "is_overdue": is_overdue,
        "is_due_today": is_due_today,
        "is_upcoming": is_upcoming,
        "is_high_priority_open": is_high_priority_open,
        "alert_level": alert_level,
    }


def enrich_tasks(
    tasks: list[dict[str, Any]],
    today: date | None = None,
) -> list[dict[str, Any]]:
    """Enrich every task dictionary with smart automation indicators."""
    ref = today or date.today()
    return [classify_task(t, ref) for t in tasks]


# =============== SMART AUTOMATION & NOTIFICATIONS ===============


def create_completion_notification(
    user_id: int,
    task_id: int,
    title: str,
    completed_at: str | None = None,
    db_path: str | Path | None = None,
) -> bool:
    """Create a deduplicated notification when a task transitions to Completed."""
    stamp = (completed_at or datetime.now().isoformat(timespec="seconds"))[:19]
    dedupe_key = f"completed:{task_id}:{stamp}"
    return db.create_notification(
        user_id=user_id,
        notif_type="completed",
        dedupe_key=dedupe_key,
        title=f"Completed: {title}",
        message=f"Great work! Task '{title}' has been marked as Completed.",
        severity="success",
        task_id=task_id,
        created_at=stamp,
        db_path=db_path,
    )


def sync_automated_notifications(
    user_id: int,
    tasks: list[dict[str, Any]],
    today: date | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Evaluate automation rules, store unique notifications, and return live alerts.

    Actual task ``status`` values are never modified by automation.
    """
    ref = today or date.today()
    enriched = enrich_tasks(tasks, ref)

    overdue_tasks = [t for t in enriched if t["is_overdue"]]
    due_today_tasks = [t for t in enriched if t["is_due_today"]]
    upcoming_tasks = [t for t in enriched if t["is_upcoming"]]
    pending_tasks = [t for t in enriched if t["status"] == "Pending"]
    in_progress_tasks = [t for t in enriched if t["status"] == "In Progress"]
    high_priority_open = [t for t in enriched if t["is_high_priority_open"]]

    newly_created = 0

    for task in overdue_tasks:
        days_late = abs(task["days_until_due"] or 0)
        unit = "day" if days_late == 1 else "days"
        created = db.create_notification(
            user_id=user_id,
            notif_type="overdue",
            dedupe_key=f"overdue:{task['id']}:{task['due_date']}",
            title=f"Overdue: {task['title']}",
            message=(
                f"'{task['title']}' was due on {task['due_date']} "
                f"({days_late} {unit} overdue). Status is still {task['status']}."
            ),
            severity="error",
            task_id=task["id"],
            db_path=db_path,
        )
        if created:
            newly_created += 1

    for task in due_today_tasks:
        created = db.create_notification(
            user_id=user_id,
            notif_type="due_today",
            dedupe_key=f"due_today:{task['id']}:{task['due_date']}",
            title=f"Due today: {task['title']}",
            message=(
                f"'{task['title']}' ({task['priority']} priority, {task['category']}) "
                f"is due today ({task['due_date']})."
            ),
            severity="warning",
            task_id=task["id"],
            db_path=db_path,
        )
        if created:
            newly_created += 1

    for task in upcoming_tasks:
        days_left = task["days_until_due"] or 0
        unit = "day" if days_left == 1 else "days"
        created = db.create_notification(
            user_id=user_id,
            notif_type="upcoming",
            dedupe_key=f"upcoming:{task['id']}:{task['due_date']}",
            title=f"Upcoming: {task['title']}",
            message=(
                f"'{task['title']}' is due in {days_left} {unit} "
                f"({task['due_date']})."
            ),
            severity="info",
            task_id=task["id"],
            db_path=db_path,
        )
        if created:
            newly_created += 1

    for task in high_priority_open:
        created = db.create_notification(
            user_id=user_id,
            notif_type="high_priority",
            dedupe_key=f"high_priority:{task['id']}:{task['due_date']}",
            title=f"High priority: {task['title']}",
            message=(
                f"High-priority task '{task['title']}' ({task['status']}) "
                f"is scheduled for {task['due_date']}."
            ),
            severity="warning",
            task_id=task["id"],
            db_path=db_path,
        )
        if created:
            newly_created += 1

    return {
        "overdue_tasks": overdue_tasks,
        "due_today_tasks": due_today_tasks,
        "upcoming_tasks": upcoming_tasks,
        "pending_tasks": pending_tasks,
        "in_progress_tasks": in_progress_tasks,
        "high_priority_open": high_priority_open,
        "newly_created_notifications": newly_created,
    }


# =============== SEARCH & FILTERING ===============


def filter_tasks(
    tasks: list[dict[str, Any]],
    search: str = "",
    status_filter: str = "All",
    priority_filter: str = "All",
    category_filter: str = "All",
    due_filter: str = "All",
    exact_date: date | None = None,
    today: date | None = None,
) -> list[dict[str, Any]]:
    """Apply combined search and multi-field filters to enriched tasks."""
    ref = today or date.today()
    enriched = enrich_tasks(tasks, ref)
    query = search.strip().lower()

    results: list[dict[str, Any]] = []
    for task in enriched:
        if query and query not in task["title"].lower():
            continue

        if status_filter == "Overdue":
            if not task["is_overdue"]:
                continue
        elif status_filter != "All" and task["status"] != status_filter:
            continue

        if priority_filter != "All" and task["priority"] != priority_filter:
            continue

        if category_filter != "All" and task["category"] != category_filter:
            continue

        due = task["due_date_obj"]
        if due_filter == "Overdue":
            if not task["is_overdue"]:
                continue
        elif due_filter == "Due today":
            if due != ref:
                continue
        elif due_filter == "Next 7 days":
            if due is None or not (ref <= due <= ref + timedelta(days=7)):
                continue
        elif due_filter == "This month":
            if due is None or not (due.year == ref.year and due.month == ref.month):
                continue
        elif due_filter == "Custom date" and exact_date is not None:
            if due != exact_date:
                continue

        results.append(task)

    return results


# =============== ANALYTICS ===============


def _month_shift(ref: date, months_back: int) -> tuple[int, int]:
    month = ref.month - months_back
    year = ref.year
    while month <= 0:
        month += 12
        year -= 1
    return year, month


def compute_analytics(
    tasks: list[dict[str, Any]],
    today: date | None = None,
) -> dict[str, Any]:
    """Compute real productivity KPIs and chart-ready DataFrames."""
    ref = today or date.today()
    enriched = enrich_tasks(tasks, ref)

    total = len(enriched)
    completed = sum(1 for t in enriched if t["status"] == "Completed")
    pending = sum(1 for t in enriched if t["status"] == "Pending")
    in_progress = sum(1 for t in enriched if t["status"] == "In Progress")
    overdue = sum(1 for t in enriched if t["is_overdue"])
    due_today = sum(1 for t in enriched if t["is_due_today"])
    upcoming = sum(1 for t in enriched if t["is_upcoming"])
    high_priority_open = sum(1 for t in enriched if t["is_high_priority_open"])
    completion_pct = round((completed / total) * 100, 1) if total > 0 else 0.0

    # Weekly trend (last 7 days including today)
    week_days = [ref - timedelta(days=i) for i in range(6, -1, -1)]
    prev_week_start = ref - timedelta(days=13)
    prev_week_end = ref - timedelta(days=7)

    completed_by_date: Counter[date] = Counter()
    created_by_date: Counter[date] = Counter()
    weekday_completions: Counter[str] = Counter()
    completed_this_week = 0
    completed_prev_week = 0
    completed_this_month = 0

    for t in enriched:
        comp_dt = parse_iso_datetime(t.get("completed_at"))
        if comp_dt is not None:
            comp_d = comp_dt.date()
            completed_by_date[comp_d] += 1
            weekday_completions[comp_d.strftime("%a")] += 1
            if week_days[0] <= comp_d <= ref:
                completed_this_week += 1
            elif prev_week_start <= comp_d <= prev_week_end:
                completed_prev_week += 1
            if comp_d.year == ref.year and comp_d.month == ref.month:
                completed_this_month += 1

        cr_dt = parse_iso_datetime(t.get("created_at"))
        if cr_dt is not None:
            created_by_date[cr_dt.date()] += 1

    weekly_df = pd.DataFrame(
        [
            {
                "date": d.isoformat(),
                "day": d.strftime("%a %d"),
                "completed": int(completed_by_date[d]),
                "created": int(created_by_date[d]),
            }
            for d in week_days
        ]
    )

    # 30-day rolling daily completion trend
    thirty_days = [ref - timedelta(days=i) for i in range(29, -1, -1)]
    daily_30_df = pd.DataFrame(
        [
            {
                "date": d.isoformat(),
                "label": d.strftime("%b %d"),
                "completed": int(completed_by_date[d]),
                "created": int(created_by_date[d]),
            }
            for d in thirty_days
        ]
    )

    # Last 6 calendar months productivity
    monthly_rows = []
    for back in range(5, -1, -1):
        yr, mo = _month_shift(ref, back)
        label = date(yr, mo, 1).strftime("%b %Y")
        due_count = sum(
            1
            for t in enriched
            if t["due_date_obj"] is not None
            and t["due_date_obj"].year == yr
            and t["due_date_obj"].month == mo
        )
        comp_count = sum(
            cnt for d, cnt in completed_by_date.items() if d.year == yr and d.month == mo
        )
        created_count = sum(
            cnt for d, cnt in created_by_date.items() if d.year == yr and d.month == mo
        )
        monthly_rows.append(
            {
                "month": label,
                "completed": int(comp_count),
                "scheduled": int(due_count),
                "created": int(created_count),
            }
        )
    monthly_df = pd.DataFrame(monthly_rows)

    # Priority distribution
    priority_rows = []
    for prio in PRIORITIES:
        subset = [t for t in enriched if t["priority"] == prio]
        priority_rows.append(
            {
                "priority": prio,
                "total": len(subset),
                "Pending": sum(1 for t in subset if t["status"] == "Pending"),
                "In Progress": sum(1 for t in subset if t["status"] == "In Progress"),
                "Completed": sum(1 for t in subset if t["status"] == "Completed"),
                "overdue": sum(1 for t in subset if t["is_overdue"]),
            }
        )
    priority_df = pd.DataFrame(priority_rows)

    # Category distribution
    cats = sorted({t["category"] for t in enriched})
    category_rows = []
    for cat in cats:
        subset = [t for t in enriched if t["category"] == cat]
        category_rows.append(
            {
                "category": cat,
                "total": len(subset),
                "Pending": sum(1 for t in subset if t["status"] == "Pending"),
                "In Progress": sum(1 for t in subset if t["status"] == "In Progress"),
                "Completed": sum(1 for t in subset if t["status"] == "Completed"),
                "overdue": sum(1 for t in subset if t["is_overdue"]),
            }
        )
    category_df = pd.DataFrame(category_rows) if category_rows else pd.DataFrame(
        columns=["category", "total", "Pending", "In Progress", "Completed", "overdue"]
    )

    status_df = pd.DataFrame(
        [
            {"status": "Pending", "count": pending},
            {"status": "In Progress", "count": in_progress},
            {"status": "Completed", "count": completed},
        ]
    )

    weekday_df = pd.DataFrame(
        [
            {
                "weekday": day_abbr,
                "full_day": WEEKDAY_FULL[day_abbr],
                "completed": int(weekday_completions[day_abbr]),
            }
            for day_abbr in WEEKDAY_ORDER
        ]
    )

    return {
        "total": total,
        "completed": completed,
        "pending": pending,
        "in_progress": in_progress,
        "overdue": overdue,
        "due_today": due_today,
        "upcoming": upcoming,
        "high_priority_open": high_priority_open,
        "completion_pct": completion_pct,
        "completed_this_week": completed_this_week,
        "completed_prev_week": completed_prev_week,
        "completed_this_month": completed_this_month,
        "weekly_df": weekly_df,
        "daily_30_df": daily_30_df,
        "monthly_df": monthly_df,
        "priority_df": priority_df,
        "category_df": category_df,
        "status_df": status_df,
        "weekday_df": weekday_df,
    }


# =============== SMART PRODUCTIVITY INSIGHTS ===============


def generate_insights(
    tasks: list[dict[str, Any]],
    analytics: dict[str, Any] | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """Derive factual productivity insights and suggestions strictly from real data."""
    ref = today or date.today()
    enriched = enrich_tasks(tasks, ref)
    stats = analytics if analytics is not None else compute_analytics(enriched, ref)

    weekday_df: pd.DataFrame = stats["weekday_df"]
    total_dated_completions = int(weekday_df["completed"].sum()) if not weekday_df.empty else 0

    if total_dated_completions > 0:
        max_completed = int(weekday_df["completed"].max())
        top_days = weekday_df[weekday_df["completed"] == max_completed]["full_day"].tolist()
        most_productive_days = {
            "has_data": True,
            "days": top_days,
            "count": max_completed,
            "summary": (
                f"{', '.join(top_days)} ({max_completed} completed "
                f"{'task' if max_completed == 1 else 'tasks'})"
            ),
        }
    else:
        most_productive_days = {
            "has_data": False,
            "days": [],
            "count": 0,
            "summary": "No completed tasks with timestamps recorded yet.",
        }

    # Weekly trend delta
    this_week = int(stats["completed_this_week"])
    prev_week = int(stats["completed_prev_week"])
    if this_week > prev_week:
        trend_summary = (
            f"Up by {this_week - prev_week} task(s) compared with the previous 7 days "
            f"({this_week} vs {prev_week})."
        )
        trend_direction = "up"
    elif this_week < prev_week:
        trend_summary = (
            f"Down by {prev_week - this_week} task(s) compared with the previous 7 days "
            f"({this_week} vs {prev_week})."
        )
        trend_direction = "down"
    elif this_week == 0:
        trend_summary = "No tasks completed in the last 14 days."
        trend_direction = "flat"
    else:
        trend_summary = f"Steady pace: {this_week} task(s) completed in both the last 7 and prior 7 days."
        trend_direction = "flat"

    # High-priority open tasks
    high_open = sorted(
        [t for t in enriched if t["is_high_priority_open"]],
        key=lambda t: t["due_date"],
    )

    # Overdue patterns
    overdue_tasks = [t for t in enriched if t["is_overdue"]]
    if overdue_tasks:
        cat_counts = Counter(t["category"] for t in overdue_tasks)
        prio_counts = Counter(t["priority"] for t in overdue_tasks)
        top_cat, top_cat_count = cat_counts.most_common(1)[0]
        top_prio, top_prio_count = prio_counts.most_common(1)[0]
        avg_days_late = round(
            sum(abs(t["days_until_due"] or 0) for t in overdue_tasks) / len(overdue_tasks),
            1,
        )
        oldest = min(overdue_tasks, key=lambda t: t["due_date"])
        overdue_pattern = {
            "has_overdue": True,
            "count": len(overdue_tasks),
            "avg_days_late": avg_days_late,
            "top_category": top_cat,
            "top_category_count": top_cat_count,
            "top_priority": top_prio,
            "top_priority_count": top_prio_count,
            "oldest_task": oldest,
            "summary": (
                f"{len(overdue_tasks)} overdue task(s), averaging {avg_days_late} day(s) past due. "
                f"Most concentrated in '{top_cat}' ({top_cat_count}) and '{top_prio}' priority ({top_prio_count})."
            ),
        }
    else:
        overdue_pattern = {
            "has_overdue": False,
            "count": 0,
            "avg_days_late": 0.0,
            "top_category": None,
            "top_category_count": 0,
            "top_priority": None,
            "top_priority_count": 0,
            "oldest_task": None,
            "summary": "Zero overdue tasks right now — all open deadlines are on schedule.",
        }

    # Actionable suggestions strictly derived from real task records
    suggestions: list[dict[str, str]] = []

    if stats["total"] == 0:
        suggestions.append(
            {
                "severity": "info",
                "title": "Start tracking tasks",
                "detail": "Add your first tasks with priorities and due dates to unlock automated reminders and real productivity insights.",
            }
        )
    else:
        if overdue_pattern["has_overdue"] and overdue_pattern["oldest_task"] is not None:
            oldest = overdue_pattern["oldest_task"]
            days_late = abs(oldest["days_until_due"] or 0)
            suggestions.append(
                {
                    "severity": "error",
                    "title": f"Clear oldest overdue task: {oldest['title']}",
                    "detail": (
                        f"It is {days_late} day(s) past its due date ({oldest['due_date']}). "
                        f"Complete it, move it to In Progress, or reschedule its due date."
                    ),
                }
            )

        if high_open:
            first_high = high_open[0]
            suggestions.append(
                {
                    "severity": "warning",
                    "title": f"Prioritize {len(high_open)} open High-priority task(s)",
                    "detail": (
                        f"Next up: '{first_high['title']}' (due {first_high['due_date']}, status: {first_high['status']})."
                    ),
                }
            )

        if stats["due_today"] > 0:
            suggestions.append(
                {
                    "severity": "warning",
                    "title": f"Focus on {stats['due_today']} task(s) due today",
                    "detail": "Completing today's deadlines prevents new overdue items from building up tomorrow.",
                }
            )

        if stats["in_progress"] > 3:
            suggestions.append(
                {
                    "severity": "info",
                    "title": "Reduce work in progress",
                    "detail": (
                        f"You have {stats['in_progress']} tasks currently In Progress. "
                        f"Finishing one or two before starting new ones improves completion speed."
                    ),
                }
            )
        elif stats["pending"] > 0 and stats["in_progress"] == 0:
            suggestions.append(
                {
                    "severity": "info",
                    "title": "Move a pending task to In Progress",
                    "detail": (
                        f"You have {stats['pending']} Pending task(s) and none In Progress. "
                        f"Marking your active task helps track real momentum."
                    ),
                }
            )

        open_tasks = [t for t in enriched if t["status"] != "Completed"]
        if len(open_tasks) >= 3:
            open_cats = Counter(t["category"] for t in open_tasks)
            heavy_cat, heavy_cnt = open_cats.most_common(1)[0]
            share = round((heavy_cnt / len(open_tasks)) * 100)
            if share >= 50:
                suggestions.append(
                    {
                        "severity": "info",
                        "title": f"Heavy workload in '{heavy_cat}'",
                        "detail": (
                            f"{heavy_cnt} of your {len(open_tasks)} open tasks ({share}%) belong to '{heavy_cat}'. "
                            f"Consider time-blocking a dedicated session for this category."
                        ),
                    }
                )

        if stats["completion_pct"] >= 80 and not overdue_pattern["has_overdue"]:
            suggestions.append(
                {
                    "severity": "success",
                    "title": "Strong completion momentum",
                    "detail": (
                        f"Your completion rate is {stats['completion_pct']}% with no overdue tasks. "
                        f"Keep this pace steady."
                    ),
                }
            )

    return {
        "most_productive_days": most_productive_days,
        "trend_summary": trend_summary,
        "trend_direction": trend_direction,
        "high_priority_open": high_open,
        "overdue_pattern": overdue_pattern,
        "suggestions": suggestions,
    }


# =============== CALENDAR HELPERS ===============


def get_week_bounds(anchor: date) -> tuple[date, date]:
    """Return Monday–Sunday date range containing ``anchor``."""
    start = anchor - timedelta(days=anchor.weekday())
    end = start + timedelta(days=6)
    return start, end


def tasks_for_day(tasks: list[dict[str, Any]], target_date: date) -> list[dict[str, Any]]:
    return [t for t in tasks if parse_iso_date(t.get("due_date")) == target_date]


def tasks_for_week(tasks: list[dict[str, Any]], anchor: date) -> list[dict[str, Any]]:
    start, end = get_week_bounds(anchor)
    return [
        t
        for t in tasks
        if (d := parse_iso_date(t.get("due_date"))) is not None and start <= d <= end
    ]


def tasks_for_month(
    tasks: list[dict[str, Any]],
    year: int,
    month: int,
) -> list[dict[str, Any]]:
    return [
        t
        for t in tasks
        if (d := parse_iso_date(t.get("due_date"))) is not None
        and d.year == year
        and d.month == month
    ]


def build_month_grid(year: int, month: int) -> list[list[date | None]]:
    """Return Monday-first calendar matrix with None for out-of-month slots."""
    cal = calendar.Calendar(firstweekday=0)
    weeks = cal.monthdatescalendar(year, month)
    return [
        [d if d.month == month else None for d in week]
        for week in weeks
    ]


# =============== CSV EXPORT ===============


def tasks_to_csv(tasks: list[dict[str, Any]], today: date | None = None) -> str:
    """Serialize enriched tasks into a clean CSV report string."""
    ref = today or date.today()
    enriched = enrich_tasks(tasks, ref)

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "ID",
            "Title",
            "Description",
            "Category",
            "Priority",
            "Status",
            "Completed",
            "Overdue",
            "Due Date",
            "Created At",
            "Completed At",
            "Updated At",
        ]
    )

    for t in enriched:
        writer.writerow(
            [
                t["id"],
                t["title"],
                t["description"],
                t["category"],
                t["priority"],
                t["status"],
                t["completed"],
                "Yes" if t["is_overdue"] else "No",
                t["due_date"],
                t.get("created_at") or "",
                t.get("completed_at") or "",
                t.get("updated_at") or "",
            ]
        )

    return output.getvalue()
