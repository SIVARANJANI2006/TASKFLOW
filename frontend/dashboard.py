"""TASKFLOW — Advanced Task Automation & Intelligent Productivity Management System."""

from __future__ import annotations

import calendar
from datetime import date, timedelta
from typing import Any

import pandas as pd
import streamlit as st

import taskflow_db as db
import taskflow_services as svc
from login import login_page

# Backward-compatible module exports
DB_NAME = db.DB_NAME
create_tables = db.create_tables
get_user_id = db.get_user_id
get_tasks = db.get_tasks
add_task = db.add_task
update_status = db.update_task_status
update_task = db.update_task
delete_task = db.delete_task

NAV_OPTIONS = [
    "Overview",
    "My Tasks",
    "Add Task",
    "Edit Task",
    "Calendar",
    "Analytics & Insights",
    "Notifications",
]

STATUS_COLORS = {
    "Pending": "#FBBF24",
    "In Progress": "#60A5FA",
    "Completed": "#34D399",
}

NOTIF_ICONS = {
    "overdue": ":material/error:",
    "due_today": ":material/today:",
    "upcoming": ":material/event_upcoming:",
    "high_priority": ":material/priority_high:",
    "completed": ":material/check_circle:",
}


# =============== SESSION & NAVIGATION HELPERS ===============


def _init_session_defaults() -> None:
    st.session_state.setdefault("nav_page", "Overview")
    st.session_state.setdefault("nav_radio", st.session_state["nav_page"])
    st.session_state.setdefault("cal_view", "Monthly")
    st.session_state.setdefault("cal_month_anchor", date.today().replace(day=1))
    st.session_state.setdefault("cal_selected_date", date.today())
    st.session_state.setdefault("cal_week_anchor", date.today())


def _go_to(page: str) -> None:
    st.session_state["nav_page"] = page
    st.session_state["nav_radio"] = page


def logout() -> None:
    """Clear session state and return to the login screen."""
    for key in list(st.session_state.keys()):
        del st.session_state[key]
    st.rerun()


def _reset_task_filters() -> None:
    st.session_state["filter_search"] = ""
    st.session_state["filter_status"] = "All"
    st.session_state["filter_priority"] = "All"
    st.session_state["filter_category"] = "All"
    st.session_state["filter_due"] = "All"


def _sync_task_status_widget_key(task_id: int, new_status: str) -> None:
    for prefix in ("list", "cal_mo", "cal_day", *(f"cal_wk_{i}" for i in range(7))):
        st.session_state.pop(f"{prefix}_status_sel_{task_id}", None)


def _quick_status_callback(
    task_id: int,
    user_id: int,
    title: str,
    new_status: str,
    today: date,
) -> None:
    _handle_status_change(task_id, user_id, title, new_status, today)


def _selectbox_status_callback(
    sel_key: str,
    task_id: int,
    user_id: int,
    title: str,
    today: date,
) -> None:
    new_status = st.session_state.get(sel_key)
    if new_status in svc.STATUSES:
        _handle_status_change(task_id, user_id, title, new_status, today)


def _handle_status_change(
    task_id: int,
    user_id: int,
    title: str,
    new_status: str,
    today: date,
) -> None:
    """Persist a status update, synchronize notifications, and show feedback."""
    try:
        updated, prev_status = db.update_task_status(task_id, user_id, new_status)
        if updated:
            _sync_task_status_widget_key(task_id, new_status)
            if new_status == "Completed" and prev_status != "Completed":
                svc.create_completion_notification(user_id, task_id, title)
                st.toast(f"Completed: {title}", icon=":material/check_circle:")
            else:
                st.toast(f"Status updated to {new_status}: {title}", icon=":material/sync:")
            # Immediately evaluate automation alerts after state change.
            svc.sync_automated_notifications(user_id, db.get_tasks(user_id), today)
    except Exception as exc:
        st.error(f"Could not update task status: {exc}", icon=":material/error:")


def _handle_delete_task(task_id: int, user_id: int, title: str) -> None:
    try:
        if db.delete_task(task_id, user_id):
            st.session_state.pop(f"status_sel_{task_id}", None)
            st.toast(f"Deleted task: {title}", icon=":material/delete:")
        else:
            st.warning("Task could not be found.")
    except Exception as exc:
        st.error(f"Could not delete task: {exc}", icon=":material/error:")


# =============== BADGE & FORMATTING HELPERS ===============


def _status_badge_md(status: str) -> str:
    if status == "Completed":
        return ":green-badge[:material/check_circle: Completed]"
    if status == "In Progress":
        return ":blue-badge[:material/autorenew: In Progress]"
    return ":orange-badge[:material/schedule: Pending]"


def _priority_badge_md(priority: str) -> str:
    if priority == "High":
        return ":red-badge[:material/priority_high: High]"
    if priority == "Low":
        return ":gray-badge[:material/arrow_downward: Low]"
    return ":yellow-badge[:material/remove: Medium]"


def _due_badge_md(task: dict[str, Any]) -> str:
    days = task.get("days_until_due")
    if task.get("is_overdue"):
        late = abs(days or 0)
        unit = "d"
        return f":red-badge[:material/warning: Overdue · {late}{unit}]"
    if task.get("is_due_today"):
        return ":yellow-badge[:material/today: Due today]"
    if task.get("is_upcoming"):
        return f":violet-badge[:material/event_upcoming: Due in {days}d]"
    return ""


def _format_timestamp(ts: str | None) -> str:
    dt = svc.parse_iso_datetime(ts)
    if dt is None:
        return "—"
    return dt.strftime("%d %b %Y, %I:%M %p")


def _safe_date_input_value(raw: str | None, fallback: date) -> date:
    parsed = svc.parse_iso_date(raw)
    return parsed if parsed is not None else fallback


# =============== INTERACTIVE CHARTS (APACHE ECHARTS) ===============


def _chart_status_donut(status_df: pd.DataFrame, height: int = 290) -> None:
    if status_df["count"].sum() == 0:
        st.caption("No tasks yet to display status distribution.")
        return

    data_items = [
        {
            "name": row["status"],
            "value": int(row["count"]),
            "itemStyle": {"color": STATUS_COLORS.get(row["status"], "#60A5FA")},
        }
        for _, row in status_df.iterrows()
        if int(row["count"]) > 0
    ]

    st.echarts_chart(
        {
            "tooltip": {"trigger": "item", "formatter": "{b}: {c} ({d}%)"},
            "legend": {"bottom": 0, "icon": "circle"},
            "series": [
                {
                    "name": "Status",
                    "type": "pie",
                    "radius": ["48%", "74%"],
                    "center": ["50%", "44%"],
                    "avoidLabelOverlap": True,
                    "label": {"show": True, "formatter": "{b}\n{c}"},
                    "data": data_items,
                }
            ],
        },
        height=height,
        alt="Task distribution across Pending, In Progress, and Completed statuses",
    )


def _chart_priority_breakdown(priority_df: pd.DataFrame, height: int = 290) -> None:
    if priority_df["total"].sum() == 0:
        st.caption("No priority data available yet.")
        return

    plot_df = priority_df[["priority", "Pending", "In Progress", "Completed"]]
    st.echarts_chart(
        {
            "tooltip": {"trigger": "axis", "axisPointer": {"type": "shadow"}},
            "legend": {"bottom": 0},
            "grid": {"top": 24, "left": 40, "right": 18, "bottom": 48},
            "dataset": {"source": plot_df},
            "xAxis": {"type": "category"},
            "yAxis": {"type": "value", "minInterval": 1},
            "series": [
                {
                    "type": "bar",
                    "name": status,
                    "stack": "total",
                    "encode": {"x": "priority", "y": status},
                    "itemStyle": {"color": STATUS_COLORS[status]},
                }
                for status in svc.STATUSES
            ],
        },
        height=height,
        alt="Task counts by priority level, stacked by status",
    )


def _chart_category_breakdown(category_df: pd.DataFrame, min_height: int = 290) -> None:
    if category_df.empty or category_df["total"].sum() == 0:
        st.caption("No category data available yet.")
        return

    plot_df = (
        category_df[["category", "Pending", "In Progress", "Completed"]]
        .assign(_total=category_df["total"])
        .sort_values("_total", ascending=True)
        .drop(columns=["_total"])
        .reset_index(drop=True)
    )
    height = max(min_height, 80 + 36 * len(plot_df))

    st.echarts_chart(
        {
            "tooltip": {"trigger": "axis", "axisPointer": {"type": "shadow"}},
            "legend": {"bottom": 0},
            "grid": {"top": 18, "left": 96, "right": 24, "bottom": 48},
            "dataset": {"source": plot_df},
            "xAxis": {"type": "value", "minInterval": 1},
            "yAxis": {"type": "category"},
            "series": [
                {
                    "type": "bar",
                    "name": status,
                    "stack": "total",
                    "encode": {"x": status, "y": "category"},
                    "itemStyle": {"color": STATUS_COLORS[status]},
                }
                for status in svc.STATUSES
            ],
        },
        height=height,
        alt="Task counts by category, stacked by status",
    )


def _chart_weekly_trend(weekly_df: pd.DataFrame, height: int = 290) -> None:
    plot_df = weekly_df[["day", "completed", "created"]].rename(
        columns={"completed": "Completed", "created": "Created"}
    )
    st.echarts_chart(
        {
            "tooltip": {"trigger": "axis"},
            "legend": {"bottom": 0},
            "grid": {"top": 24, "left": 40, "right": 18, "bottom": 48},
            "dataset": {"source": plot_df},
            "xAxis": {"type": "category"},
            "yAxis": {"type": "value", "minInterval": 1},
            "series": [
                {
                    "type": "bar",
                    "name": "Completed",
                    "encode": {"x": "day", "y": "Completed"},
                    "itemStyle": {"color": "#34D399"},
                },
                {
                    "type": "line",
                    "name": "Created",
                    "encode": {"x": "day", "y": "Created"},
                    "smooth": True,
                    "itemStyle": {"color": "#60A5FA"},
                },
            ],
        },
        height=height,
        alt="Weekly productivity trend comparing tasks completed and created over the last 7 days",
    )


def _chart_monthly_trend(monthly_df: pd.DataFrame, height: int = 310) -> None:
    plot_df = monthly_df.rename(
        columns={
            "completed": "Completed",
            "scheduled": "Due / Scheduled",
            "created": "Created",
        }
    )
    st.echarts_chart(
        {
            "tooltip": {"trigger": "axis", "axisPointer": {"type": "shadow"}},
            "legend": {"bottom": 0},
            "grid": {"top": 24, "left": 40, "right": 18, "bottom": 50},
            "dataset": {"source": plot_df},
            "xAxis": {"type": "category"},
            "yAxis": {"type": "value", "minInterval": 1},
            "series": [
                {
                    "type": "bar",
                    "name": "Completed",
                    "encode": {"x": "month", "y": "Completed"},
                    "itemStyle": {"color": "#34D399"},
                },
                {
                    "type": "bar",
                    "name": "Due / Scheduled",
                    "encode": {"x": "month", "y": "Due / Scheduled"},
                    "itemStyle": {"color": "#60A5FA"},
                },
                {
                    "type": "line",
                    "name": "Created",
                    "encode": {"x": "month", "y": "Created"},
                    "smooth": True,
                    "itemStyle": {"color": "#A78BFA"},
                },
            ],
        },
        height=height,
        alt="Monthly productivity over the last six months comparing completed, scheduled, and created tasks",
    )


def _chart_30day_completion(daily_30_df: pd.DataFrame, height: int = 310) -> None:
    plot_df = daily_30_df[["label", "completed", "created"]].rename(
        columns={"completed": "Completed", "created": "Created"}
    )
    st.echarts_chart(
        {
            "tooltip": {"trigger": "axis"},
            "legend": {"top": 0},
            "grid": {"top": 36, "left": 40, "right": 18, "bottom": 64},
            "dataset": {"source": plot_df},
            "xAxis": {"type": "category"},
            "yAxis": {"type": "value", "minInterval": 1},
            "dataZoom": [{"type": "inside"}, {"type": "slider", "height": 18, "bottom": 12}],
            "series": [
                {
                    "type": "line",
                    "name": "Completed",
                    "smooth": True,
                    "areaStyle": {"opacity": 0.2},
                    "encode": {"x": "label", "y": "Completed"},
                    "itemStyle": {"color": "#34D399"},
                },
                {
                    "type": "line",
                    "name": "Created",
                    "smooth": True,
                    "encode": {"x": "label", "y": "Created"},
                    "itemStyle": {"color": "#60A5FA"},
                },
            ],
        },
        height=height,
        alt="Thirty-day task completion and creation trend",
    )


def _chart_weekday_productivity(weekday_df: pd.DataFrame, height: int = 270) -> None:
    if weekday_df["completed"].sum() == 0:
        st.caption("Complete tasks to see which days of the week are most productive.")
        return

    plot_df = weekday_df[["weekday", "completed"]].rename(columns={"completed": "Completed"})
    st.echarts_chart(
        {
            "tooltip": {"trigger": "axis", "axisPointer": {"type": "shadow"}},
            "grid": {"top": 20, "left": 40, "right": 18, "bottom": 32},
            "dataset": {"source": plot_df},
            "xAxis": {"type": "category"},
            "yAxis": {"type": "value", "minInterval": 1},
            "series": [
                {
                    "type": "bar",
                    "name": "Completed",
                    "encode": {"x": "weekday", "y": "Completed"},
                    "itemStyle": {"color": "#38BDF8"},
                }
            ],
        },
        height=height,
        alt="Number of completed tasks grouped by day of the week",
    )


# =============== MODAL EDIT DIALOG ===============


@st.dialog("Edit task", width="medium")
def _open_edit_dialog(task: dict[str, Any], user_id: int, all_categories: list[str], today: date) -> None:
    with st.form(f"modal_edit_form_{task['id']}"):
        new_title = st.text_input("Task title", value=task["title"])
        new_desc = st.text_area("Description", value=task["description"] or "", height=95)

        c1, c2 = st.columns(2)
        with c1:
            cat_idx = all_categories.index(task["category"]) if task["category"] in all_categories else 0
            new_cat = st.selectbox("Category", all_categories, index=cat_idx)
        with c2:
            prio_idx = svc.PRIORITIES.index(task["priority"]) if task["priority"] in svc.PRIORITIES else 1
            new_prio = st.selectbox("Priority", svc.PRIORITIES, index=prio_idx)

        c3, c4 = st.columns(2)
        with c3:
            stat_idx = svc.STATUSES.index(task["status"]) if task["status"] in svc.STATUSES else 0
            new_status = st.selectbox("Status", svc.STATUSES, index=stat_idx)
        with c4:
            new_due = st.date_input("Due date", value=_safe_date_input_value(task["due_date"], today))

        save_col, cancel_col = st.columns(2)
        with save_col:
            submitted = st.form_submit_button("Save changes", type="primary", width="stretch")
        with cancel_col:
            cancelled = st.form_submit_button("Cancel", width="stretch")

        if cancelled:
            st.rerun()

        if submitted:
            if not new_title.strip():
                st.error("Task title cannot be empty.")
            else:
                try:
                    updated, prev_status = db.update_task(
                        task["id"],
                        user_id,
                        new_title.strip(),
                        new_desc.strip(),
                        new_cat,
                        new_prio,
                        new_due.isoformat(),
                        status=new_status,
                    )
                    if updated:
                        _sync_task_status_widget_key(task["id"], new_status)
                        if new_status == "Completed" and prev_status != "Completed":
                            svc.create_completion_notification(user_id, task["id"], new_title.strip())
                        svc.sync_automated_notifications(user_id, db.get_tasks(user_id), today)
                        st.toast("Task updated successfully!", icon=":material/check_circle:")
                        st.rerun()
                except Exception as exc:
                    st.error(f"Could not save changes: {exc}", icon=":material/error:")


# =============== REUSABLE TASK CARD ===============


def _render_task_card(
    task: dict[str, Any],
    user_id: int,
    all_categories: list[str],
    today: date,
    key_prefix: str = "task",
) -> None:
    task_id = task["id"]
    status = task["status"]
    priority = task["priority"]
    is_overdue = task.get("is_overdue", False)
    is_high_open = task.get("is_high_priority_open", False)

    with st.container(border=True):
        info_col, action_col = st.columns([3.3, 1.5], vertical_alignment="center")

        with info_col:
            title_prefix = ":red[:material/priority_high:] " if is_high_open else ""
            if status == "Completed":
                st.markdown(f"~~{task['title']}~~")
            else:
                st.markdown(f"{title_prefix}**{task['title']}**")

            badge_parts = [
                _status_badge_md(status),
                _priority_badge_md(priority),
                f":gray-badge[:material/folder: {task['category']}]",
            ]
            due_badge = _due_badge_md(task)
            if due_badge:
                badge_parts.append(due_badge)
            st.markdown(" ".join(badge_parts))

            if task.get("description"):
                st.caption(task["description"])

            meta = f"Due: **{task['due_date']}**"
            if is_overdue:
                meta += " · Attention required (status unchanged automatically)"
            if task.get("completed_at") and status == "Completed":
                meta += f" · Completed {_format_timestamp(task['completed_at'])}"
            st.caption(meta)

        with action_col:
            sel_key = f"{key_prefix}_status_sel_{task_id}"
            st.selectbox(
                "Status",
                svc.STATUSES,
                index=svc.STATUSES.index(status),
                key=sel_key,
                label_visibility="collapsed",
                on_change=_selectbox_status_callback,
                args=(sel_key, task_id, user_id, task["title"], today),
            )

            btn_row = st.columns(3, gap="xsmall")
            with btn_row[0]:
                if status == "Pending":
                    st.button(
                        "Start",
                        key=f"{key_prefix}_prog_{task_id}",
                        help="Move Pending to In Progress",
                        width="stretch",
                        on_click=_quick_status_callback,
                        args=(task_id, user_id, task["title"], "In Progress", today),
                    )
                elif status == "In Progress":
                    st.button(
                        "Done",
                        key=f"{key_prefix}_done_{task_id}",
                        type="primary",
                        help="Move In Progress to Completed",
                        width="stretch",
                        on_click=_quick_status_callback,
                        args=(task_id, user_id, task["title"], "Completed", today),
                    )
                else:
                    st.button(
                        "Undo",
                        key=f"{key_prefix}_undo_{task_id}",
                        help="Reopen task as Pending",
                        width="stretch",
                        on_click=_quick_status_callback,
                        args=(task_id, user_id, task["title"], "Pending", today),
                    )

            with btn_row[1]:
                if st.button(
                    "",
                    icon=":material/edit:",
                    key=f"{key_prefix}_edit_{task_id}",
                    help="Edit task",
                    width="stretch",
                ):
                    _open_edit_dialog(task, user_id, all_categories, today)

            with btn_row[2]:
                if st.button(
                    "",
                    icon=":material/delete:",
                    key=f"{key_prefix}_del_{task_id}",
                    help="Delete task",
                    width="stretch",
                ):
                    _handle_delete_task(task_id, user_id, task["title"])
                    st.rerun()


def _render_csv_download(
    tasks: list[dict[str, Any]],
    today: date,
    label: str = "Download CSV report",
    file_name: str = "taskflow_report.csv",
    key: str = "csv_export",
) -> None:
    if not tasks:
        return
    csv_data = svc.tasks_to_csv(tasks, today)
    st.download_button(
        label,
        data=csv_data,
        file_name=file_name,
        mime="text/csv",
        icon=":material/download:",
        key=key,
        width="stretch",
    )


# =============== PAGE VIEWS ===============


def _render_overview(
    user_id: int,
    username: str,
    enriched_tasks: list[dict[str, Any]],
    automation: dict[str, Any],
    analytics: dict[str, Any],
    today: date,
    unread_count: int,
) -> None:
    st.subheader(f"Welcome back, {username}", anchor=False)
    st.caption(
        f"{today.strftime('%A, %d %B %Y')} · Automated monitoring active "
        f"({len(automation['overdue_tasks'])} overdue, {len(automation['due_today_tasks'])} due today)"
    )

    # Smart Automation Alert Strip
    overdue_n = len(automation["overdue_tasks"])
    due_today_n = len(automation["due_today_tasks"])
    high_open_n = len(automation["high_priority_open"])

    if overdue_n or due_today_n or high_open_n:
        alert_cols = st.columns(3)
        with alert_cols[0]:
            if overdue_n:
                st.error(
                    f"{overdue_n} task(s) past due date. Actual statuses remain unchanged until you update them.",
                    title="Overdue alert",
                    icon=":material/warning:",
                )
            else:
                st.success("All deadlines are on track.", title="Overdue check", icon=":material/verified:")
        with alert_cols[1]:
            if due_today_n:
                st.warning(
                    f"{due_today_n} task(s) require completion today.",
                    title="Due today",
                    icon=":material/today:",
                )
            else:
                st.info("Nothing due today.", title="Today's schedule", icon=":material/event_available:")
        with alert_cols[2]:
            if high_open_n:
                st.warning(
                    f"{high_open_n} open High-priority task(s) need focus.",
                    title="High priority",
                    icon=":material/priority_high:",
                )
            else:
                st.success("No open High-priority tasks.", title="Priority watch", icon=":material/task_alt:")

    # KPI Row
    kpi_r1 = st.columns(3)
    kpi_r1[0].metric("Total tasks", analytics["total"], border=True, height="stretch")
    kpi_r1[1].metric(
        "Completed",
        analytics["completed"],
        f"{analytics['completion_pct']:.1f}% rate",
        border=True,
        height="stretch",
    )
    kpi_r1[2].metric("Pending", analytics["pending"], border=True, height="stretch")

    kpi_r2 = st.columns(3)
    kpi_r2[0].metric("In Progress", analytics["in_progress"], border=True, height="stretch")
    kpi_r2[1].metric(
        "Overdue",
        analytics["overdue"],
        delta="Needs attention" if analytics["overdue"] else "All clear",
        delta_color="inverse" if analytics["overdue"] else "normal",
        border=True,
        height="stretch",
    )
    kpi_r2[2].metric(
        "Unread notifications",
        unread_count,
        border=True,
        height="stretch",
    )

    st.progress(analytics["completion_pct"] / 100 if analytics["total"] else 0.0)
    st.caption(
        f"Overall completion progress: {analytics['completion_pct']:.1f}% "
        f"({analytics['completed']} of {analytics['total']} tasks completed)"
    )

    st.space("small")

    # Charts Row 1
    c_left, c_right = st.columns([1.45, 1])
    with c_left:
        with st.container(border=True):
            st.markdown("**Weekly productivity trend**")
            st.caption("Tasks completed vs created in the last 7 days")
            _chart_weekly_trend(analytics["weekly_df"])
            st.caption(f"Completed this week: **{analytics['completed_this_week']}**")

    with c_right:
        with st.container(border=True):
            st.markdown("**Task status breakdown**")
            st.caption("Pending, In Progress, and Completed")
            _chart_status_donut(analytics["status_df"])

    # Charts Row 2
    c_prio, c_cat = st.columns(2)
    with c_prio:
        with st.container(border=True):
            st.markdown("**Priority analytics**")
            st.caption("Distribution across High, Medium, and Low priorities")
            _chart_priority_breakdown(analytics["priority_df"])

    with c_cat:
        with st.container(border=True):
            st.markdown("**Category analytics**")
            st.caption("Workload grouped by category and status")
            _chart_category_breakdown(analytics["category_df"])

    st.space("small")

    # Reminders & Recent Notifications
    rem_col, notif_col = st.columns(2)
    with rem_col:
        with st.container(border=True):
            st.markdown("**:material/notifications_active: Smart task reminders**")
            combined_reminders = (
                automation["overdue_tasks"]
                + automation["due_today_tasks"]
                + automation["upcoming_tasks"]
            )
            if combined_reminders:
                for task in combined_reminders[:8]:
                    if task["is_overdue"]:
                        st.error(
                            f"**{task['title']}** — Due {task['due_date']} "
                            f"({abs(task['days_until_due'])}d overdue · {task['status']})",
                            icon=":material/error:",
                        )
                    elif task["is_due_today"]:
                        st.warning(
                            f"**{task['title']}** — Due today ({task['priority']} · {task['status']})",
                            icon=":material/today:",
                        )
                    else:
                        st.info(
                            f"**{task['title']}** — Due in {task['days_until_due']} day(s) ({task['due_date']})",
                            icon=":material/event_upcoming:",
                        )
            else:
                st.success("No overdue, due-today, or upcoming task reminders!", icon=":material/check_circle:")

    with notif_col:
        with st.container(border=True):
            header_c1, header_c2 = st.columns([3, 1.5], vertical_alignment="center")
            with header_c1:
                st.markdown("**:material/inbox: Recent notifications**")
            with header_c2:
                st.button(
                    "View all",
                    key="overview_open_notifs",
                    on_click=_go_to,
                    args=("Notifications",),
                    width="stretch",
                )

            recent_notifs = db.get_notifications(user_id, read_filter="All", limit=5)
            if recent_notifs:
                for item in recent_notifs:
                    icon = NOTIF_ICONS.get(item["notif_type"], ":material/notifications:")
                    read_tag = ":gray-badge[Read]" if item["is_read"] else ":blue-badge[Unread]"
                    st.markdown(f"{icon} **{item['title']}** {read_tag}")
                    st.caption(f"{item['message']} · {_format_timestamp(item['created_at'])}")
            else:
                st.caption("No notifications recorded yet.")

            if unread_count > 0:
                if st.button(
                    f"Mark all {unread_count} as read",
                    key="overview_mark_all_read",
                    icon=":material/done_all:",
                    width="stretch",
                ):
                    db.mark_all_notifications_read(user_id)
                    st.toast("All notifications marked as read.", icon=":material/done_all:")
                    st.rerun()


def _render_my_tasks(
    user_id: int,
    raw_tasks: list[dict[str, Any]],
    enriched_tasks: list[dict[str, Any]],
    all_categories: list[str],
    today: date,
) -> None:
    top_l, top_r1, top_r2 = st.columns([3, 1, 1], vertical_alignment="bottom")
    with top_l:
        st.subheader("My tasks", anchor=False)
        st.caption("Search, filter, update task statuses, edit, delete, or export reports.")
    with top_r1:
        st.button(
            "Add task",
            icon=":material/add:",
            type="primary",
            on_click=_go_to,
            args=("Add Task",),
            key="mytasks_add_btn",
            width="stretch",
        )
    with top_r2:
        _render_csv_download(
            raw_tasks,
            today,
            label="Export CSV",
            file_name="taskflow_report.csv",
            key="mytasks_export_all",
        )

    # Advanced Filter Toolbar
    with st.container(border=True):
        s_col, reset_col = st.columns([4.5, 1], vertical_alignment="bottom")
        with s_col:
            search = st.text_input(
                "Search by task title",
                placeholder="Type a task title...",
                icon=":material/search:",
                key="filter_search",
            )
        with reset_col:
            st.button(
                "Reset filters",
                icon=":material/restart_alt:",
                width="stretch",
                key="reset_task_filters",
                on_click=_reset_task_filters,
            )

        f1, f2, f3, f4 = st.columns(4)
        with f1:
            status_filter = st.selectbox(
                "Status",
                ["All", "Pending", "In Progress", "Completed", "Overdue"],
                key="filter_status",
            )
        with f2:
            priority_filter = st.selectbox(
                "Priority",
                ["All"] + svc.PRIORITIES,
                key="filter_priority",
            )
        with f3:
            category_filter = st.selectbox(
                "Category",
                ["All"] + all_categories,
                key="filter_category",
            )
        with f4:
            due_filter = st.selectbox(
                "Due date",
                ["All", "Overdue", "Due today", "Next 7 days", "This month", "Custom date"],
                key="filter_due",
            )

        exact_date = None
        if due_filter == "Custom date":
            exact_date = st.date_input("Exact due date", value=today, key="filter_exact_date")

    filtered = svc.filter_tasks(
        raw_tasks,
        search=search,
        status_filter=status_filter,
        priority_filter=priority_filter,
        category_filter=category_filter,
        due_filter=due_filter,
        exact_date=exact_date,
        today=today,
    )

    # Summary strip
    st.caption(
        f"Showing **{len(filtered)}** of **{len(enriched_tasks)}** task(s) "
        f"· {sum(1 for t in filtered if t['status'] == 'Pending')} Pending "
        f"· {sum(1 for t in filtered if t['status'] == 'In Progress')} In Progress "
        f"· {sum(1 for t in filtered if t['status'] == 'Completed')} Completed "
        f"· {sum(1 for t in filtered if t['is_overdue'])} Overdue"
    )

    if filtered and len(filtered) != len(raw_tasks):
        _render_csv_download(
            filtered,
            today,
            label=f"Export filtered tasks ({len(filtered)}) CSV",
            file_name="taskflow_filtered_report.csv",
            key="mytasks_export_filtered",
        )

    if not filtered:
        st.info("No tasks match the current filters. Try clearing filters or adding a new task.", icon=":material/search_off:")
        return

    for task in filtered:
        _render_task_card(task, user_id, all_categories, today, key_prefix="list")


def _render_add_task(user_id: int, all_categories: list[str], today: date) -> None:
    st.subheader("Create new task", anchor=False)
    st.caption("Add task details, assign priority and initial status, and let automation track deadlines.")

    with st.container(border=True):
        with st.form("new_task_form", clear_on_submit=True):
            title = st.text_input("Task title", placeholder="e.g., Prepare quarterly project report")
            description = st.text_area(
                "Description",
                placeholder="Add notes, acceptance criteria, or links...",
                height=110,
            )

            c1, c2 = st.columns(2)
            with c1:
                category = st.selectbox("Category", all_categories)
            with c2:
                priority = st.selectbox("Priority", svc.PRIORITIES, index=1)

            c3, c4 = st.columns(2)
            with c3:
                status = st.selectbox("Status", svc.STATUSES, index=0)
            with c4:
                due = st.date_input("Due date", value=today)

            submitted = st.form_submit_button(
                "Create task",
                type="primary",
                icon=":material/add_task:",
                width="stretch",
            )

            if submitted:
                if not title.strip():
                    st.error("Please enter a task title.")
                else:
                    try:
                        task_id = db.add_task(
                            user_id,
                            title.strip(),
                            description.strip(),
                            category,
                            priority,
                            due.isoformat(),
                            status=status,
                        )
                        if status == "Completed":
                            svc.create_completion_notification(user_id, task_id, title.strip())
                        svc.sync_automated_notifications(user_id, db.get_tasks(user_id), today)
                        st.success(f"Task '{title.strip()}' created with status **{status}**!", icon=":material/check_circle:")
                        st.toast("Task created!", icon=":material/add_task:")
                    except Exception as exc:
                        st.error(f"Could not create task: {exc}", icon=":material/error:")

    st.caption("Tip: Overdue indicators and reminders are generated automatically without modifying the task's actual status.")


def _render_edit_task(
    user_id: int,
    enriched_tasks: list[dict[str, Any]],
    all_categories: list[str],
    today: date,
) -> None:
    st.subheader("Edit existing task", anchor=False)
    st.caption("Update task metadata, due dates, priority, or status.")

    if not enriched_tasks:
        st.info("No tasks available to edit yet. Create one first.", icon=":material/info:")
        return

    task_options = {
        f"#{t['id']} — {t['title']} ({t['status']} · due {t['due_date']})": t
        for t in enriched_tasks
    }
    selected_label = st.selectbox("Select task", list(task_options.keys()), key="edit_page_selector")
    chosen = task_options[selected_label]

    with st.container(border=True):
        st.markdown(
            f"{_status_badge_md(chosen['status'])} {_priority_badge_md(chosen['priority'])} {_due_badge_md(chosen)}"
        )

        with st.form(f"edit_task_form_{chosen['id']}"):
            new_title = st.text_input("Task title", value=chosen["title"])
            new_description = st.text_area(
                "Description",
                value=chosen["description"] or "",
                height=110,
            )

            c1, c2 = st.columns(2)
            with c1:
                cat_idx = all_categories.index(chosen["category"]) if chosen["category"] in all_categories else 0
                new_category = st.selectbox("Category", all_categories, index=cat_idx)
            with c2:
                prio_idx = svc.PRIORITIES.index(chosen["priority"]) if chosen["priority"] in svc.PRIORITIES else 1
                new_priority = st.selectbox("Priority", svc.PRIORITIES, index=prio_idx)

            c3, c4 = st.columns(2)
            with c3:
                stat_idx = svc.STATUSES.index(chosen["status"]) if chosen["status"] in svc.STATUSES else 0
                new_status = st.selectbox("Status", svc.STATUSES, index=stat_idx)
            with c4:
                new_due = st.date_input("Due date", value=_safe_date_input_value(chosen["due_date"], today))

            save = st.form_submit_button(
                "Save changes",
                type="primary",
                icon=":material/save:",
                width="stretch",
            )

            if save:
                if not new_title.strip():
                    st.error("Task title cannot be empty.")
                else:
                    try:
                        updated, prev_status = db.update_task(
                            chosen["id"],
                            user_id,
                            new_title.strip(),
                            new_description.strip(),
                            new_category,
                            new_priority,
                            new_due.isoformat(),
                            status=new_status,
                        )
                        if updated:
                            _sync_task_status_widget_key(chosen["id"], new_status)
                            if new_status == "Completed" and prev_status != "Completed":
                                svc.create_completion_notification(user_id, chosen["id"], new_title.strip())
                            svc.sync_automated_notifications(user_id, db.get_tasks(user_id), today)
                            st.success("Task updated successfully!", icon=":material/check_circle:")
                            st.rerun()
                    except Exception as exc:
                        st.error(f"Could not update task: {exc}", icon=":material/error:")


def _render_calendar(
    user_id: int,
    enriched_tasks: list[dict[str, Any]],
    all_categories: list[str],
    today: date,
) -> None:
    st.subheader("Calendar management", anchor=False)
    st.caption("View tasks by day, week, or month with status, overdue indicators, and filters.")

    # Calendar toolbar
    with st.container(border=True):
        tb1, tb2, tb3, tb4 = st.columns([1.4, 1, 1, 1], vertical_alignment="bottom")
        with tb1:
            cal_view = st.segmented_control(
                "Calendar view",
                ["Monthly", "Weekly", "Daily"],
                default=st.session_state["cal_view"],
                required=True,
                key="cal_view_control",
            )
            st.session_state["cal_view"] = cal_view
        with tb2:
            cal_cat = st.selectbox("Category", ["All"] + all_categories, key="cal_cat_filter")
        with tb3:
            cal_prio = st.selectbox("Priority", ["All"] + svc.PRIORITIES, key="cal_prio_filter")
        with tb4:
            cal_stat = st.selectbox(
                "Status",
                ["All", "Pending", "In Progress", "Completed", "Overdue"],
                key="cal_stat_filter",
            )

    cal_tasks = svc.filter_tasks(
        enriched_tasks,
        status_filter=cal_stat,
        priority_filter=cal_prio,
        category_filter=cal_cat,
        today=today,
    )

    if cal_view == "Monthly":
        anchor: date = st.session_state["cal_month_anchor"]
        nav1, nav2, nav3, nav4 = st.columns([1, 2.5, 1, 1], vertical_alignment="center")
        with nav1:
            if st.button("Prev month", icon=":material/chevron_left:", width="stretch", key="cal_prev_mo"):
                prev_end = anchor - timedelta(days=1)
                st.session_state["cal_month_anchor"] = prev_end.replace(day=1)
                st.rerun()
        with nav2:
            st.markdown(
                f"### {anchor.strftime('%B %Y')}",
                text_alignment="center",
            )
        with nav3:
            if st.button("Today", width="stretch", key="cal_today_mo"):
                st.session_state["cal_month_anchor"] = today.replace(day=1)
                st.session_state["cal_selected_date"] = today
                st.rerun()
        with nav4:
            if st.button("Next month", icon=":material/chevron_right:", width="stretch", key="cal_next_mo"):
                days_in_mo = calendar.monthrange(anchor.year, anchor.month)[1]
                st.session_state["cal_month_anchor"] = anchor + timedelta(days=days_in_mo)
                st.rerun()

        # Weekday header row
        day_headers = st.columns(7, gap="xsmall")
        for col, name in zip(day_headers, svc.WEEKDAY_ORDER):
            col.caption(f"**{name}**", text_alignment="center")

        month_grid = svc.build_month_grid(anchor.year, anchor.month)
        selected_day: date = st.session_state["cal_selected_date"]

        for week in month_grid:
            week_cols = st.columns(7, gap="xsmall")
            for col, cell_date in zip(week_cols, week):
                with col:
                    if cell_date is None:
                        st.space("large")
                        continue

                    day_items = svc.tasks_for_day(cal_tasks, cell_date)
                    is_today = cell_date == today
                    is_selected = cell_date == selected_day

                    with st.container(border=True):
                        btn_label = f"{cell_date.day}" + (" •" if is_today else "")
                        if st.button(
                            btn_label,
                            key=f"cal_day_{cell_date.isoformat()}",
                            type="primary" if is_selected else "tertiary",
                            width="stretch",
                        ):
                            st.session_state["cal_selected_date"] = cell_date
                            st.rerun()

                        if day_items:
                            for t in day_items[:2]:
                                short = t["title"][:12] + ("…" if len(t["title"]) > 12 else "")
                                if t["status"] == "Completed":
                                    st.markdown(f":green-badge[{short}]")
                                elif t["is_overdue"]:
                                    st.markdown(f":red-badge[{short}]")
                                elif t["status"] == "In Progress":
                                    st.markdown(f":blue-badge[{short}]")
                                else:
                                    st.markdown(f":orange-badge[{short}]")
                            if len(day_items) > 2:
                                st.caption(f"+{len(day_items) - 2} more")
                        else:
                            st.caption("—")

        st.space("small")
        st.markdown(f"#### Tasks on {selected_day.strftime('%A, %d %B %Y')}")
        sel_tasks = svc.tasks_for_day(cal_tasks, selected_day)
        if sel_tasks:
            for t in sel_tasks:
                _render_task_card(t, user_id, all_categories, today, key_prefix="cal_mo")
        else:
            st.info("No matching tasks scheduled for this date.", icon=":material/event_available:")

        month_tasks = svc.tasks_for_month(cal_tasks, anchor.year, anchor.month)

    elif cal_view == "Weekly":
        wk_anchor: date = st.session_state["cal_week_anchor"]
        wk_start, wk_end = svc.get_week_bounds(wk_anchor)

        w1, w2, w3, w4 = st.columns([1, 2.5, 1, 1], vertical_alignment="center")
        with w1:
            if st.button("Prev week", icon=":material/chevron_left:", width="stretch", key="cal_prev_wk"):
                st.session_state["cal_week_anchor"] = wk_anchor - timedelta(days=7)
                st.rerun()
        with w2:
            st.markdown(
                f"### {wk_start.strftime('%d %b')} — {wk_end.strftime('%d %b %Y')}",
                text_alignment="center",
            )
        with w3:
            if st.button("This week", width="stretch", key="cal_today_wk"):
                st.session_state["cal_week_anchor"] = today
                st.rerun()
        with w4:
            if st.button("Next week", icon=":material/chevron_right:", width="stretch", key="cal_next_wk"):
                st.session_state["cal_week_anchor"] = wk_anchor + timedelta(days=7)
                st.rerun()

        for offset in range(7):
            day_date = wk_start + timedelta(days=offset)
            day_items = svc.tasks_for_day(cal_tasks, day_date)
            tag = " :blue-badge[Today]" if day_date == today else ""
            with st.container(border=True):
                st.markdown(f"**{day_date.strftime('%A, %d %B')}**{tag} · {len(day_items)} task(s)")
                if day_items:
                    for t in day_items:
                        _render_task_card(t, user_id, all_categories, today, key_prefix=f"cal_wk_{offset}")
                else:
                    st.caption("No tasks scheduled.")

        month_tasks = svc.tasks_for_month(cal_tasks, wk_anchor.year, wk_anchor.month)

    else:  # Daily view
        d_col1, d_col2, d_col3, d_col4 = st.columns([1, 2, 1, 1], vertical_alignment="bottom")
        with d_col1:
            if st.button("Prev day", icon=":material/chevron_left:", width="stretch", key="cal_prev_day"):
                st.session_state["cal_selected_date"] = st.session_state["cal_selected_date"] - timedelta(days=1)
                st.rerun()
        with d_col2:
            picked = st.date_input(
                "Selected date",
                value=st.session_state["cal_selected_date"],
                key="cal_daily_picker",
            )
            st.session_state["cal_selected_date"] = picked
        with d_col3:
            if st.button("Today", width="stretch", key="cal_today_day"):
                st.session_state["cal_selected_date"] = today
                st.rerun()
        with d_col4:
            if st.button("Next day", icon=":material/chevron_right:", width="stretch", key="cal_next_day"):
                st.session_state["cal_selected_date"] = st.session_state["cal_selected_date"] + timedelta(days=1)
                st.rerun()

        daily_tasks = svc.tasks_for_day(cal_tasks, st.session_state["cal_selected_date"])
        st.markdown(
            f"#### Tasks on {st.session_state['cal_selected_date'].strftime('%A, %d %B %Y')} ({len(daily_tasks)})"
        )
        if daily_tasks:
            for t in daily_tasks:
                _render_task_card(t, user_id, all_categories, today, key_prefix="cal_day")
        else:
            st.info("No matching tasks scheduled for this date.", icon=":material/event_available:")

        active_day = st.session_state["cal_selected_date"]
        month_tasks = svc.tasks_for_month(cal_tasks, active_day.year, active_day.month)

    st.space("small")

    # Calendar Summary & Upcoming Deadlines
    sum_col, up_col = st.columns([1.2, 1])
    with sum_col:
        with st.container(border=True):
            st.markdown("**:material/summarize: Monthly summary**")
            m_completed = sum(1 for t in month_tasks if t["status"] == "Completed")
            m_progress = sum(1 for t in month_tasks if t["status"] == "In Progress")
            m_pending = sum(1 for t in month_tasks if t["status"] == "Pending")
            m_overdue = sum(1 for t in month_tasks if t["is_overdue"])
            mc1, mc2, mc3, mc4 = st.columns(4)
            mc1.metric("Scheduled", len(month_tasks))
            mc2.metric("Pending", m_pending)
            mc3.metric("In Progress", m_progress)
            mc4.metric("Completed", m_completed)
            if m_overdue:
                st.caption(f":red[{m_overdue} overdue task(s) in this month.]")

    with up_col:
        with st.container(border=True):
            st.markdown("**:material/upcoming: Upcoming deadlines**")
            upcoming_list = sorted(
                [
                    t for t in cal_tasks
                    if t["status"] != "Completed"
                    and t["due_date_obj"] is not None
                    and t["due_date_obj"] >= today
                ],
                key=lambda x: x["due_date"],
            )
            if upcoming_list:
                for t in upcoming_list[:8]:
                    st.markdown(
                        f"**{t['due_date']}** — {t['title']} "
                        f"{_status_badge_md(t['status'])} {_priority_badge_md(t['priority'])}"
                    )
            else:
                st.success("No upcoming open deadlines!", icon=":material/check_circle:")


def _render_analytics_and_insights(
    raw_tasks: list[dict[str, Any]],
    analytics: dict[str, Any],
    insights: dict[str, Any],
    today: date,
) -> None:
    hdr_l, hdr_r = st.columns([3.5, 1], vertical_alignment="bottom")
    with hdr_l:
        st.subheader("Analytics & smart insights", anchor=False)
        st.caption("Real-time productivity metrics computed directly from your SQLite task records.")
    with hdr_r:
        _render_csv_download(
            raw_tasks,
            today,
            label="Export CSV",
            file_name="taskflow_analytics_report.csv",
            key="analytics_export_csv",
        )

    # Full KPI Wall
    ak1 = st.columns(4)
    ak1[0].metric("Total tasks", analytics["total"], border=True, height="stretch")
    ak1[1].metric("Completed", analytics["completed"], border=True, height="stretch")
    ak1[2].metric("Pending", analytics["pending"], border=True, height="stretch")
    ak1[3].metric("In Progress", analytics["in_progress"], border=True, height="stretch")

    ak2 = st.columns(4)
    ak2[0].metric("Overdue", analytics["overdue"], border=True, height="stretch")
    ak2[1].metric("Completion rate", f"{analytics['completion_pct']:.1f}%", border=True, height="stretch")
    ak2[2].metric("Completed this week", analytics["completed_this_week"], border=True, height="stretch")
    ak2[3].metric("Completed this month", analytics["completed_this_month"], border=True, height="stretch")

    st.space("small")

    # 30-day completion trend
    with st.container(border=True):
        st.markdown("**Task completion trend (last 30 days)**")
        st.caption("Drag the slider below or scroll to zoom into a specific window.")
        _chart_30day_completion(analytics["daily_30_df"])

    # Weekly + Monthly charts
    r1_l, r1_r = st.columns(2)
    with r1_l:
        with st.container(border=True):
            st.markdown("**Weekly productivity (last 7 days)**")
            _chart_weekly_trend(analytics["weekly_df"])
    with r1_r:
        with st.container(border=True):
            st.markdown("**Monthly productivity (last 6 months)**")
            _chart_monthly_trend(analytics["monthly_df"])

    # Distribution charts
    r2_l, r2_r, r2_c = st.columns([1, 1, 1.2])
    with r2_l:
        with st.container(border=True):
            st.markdown("**Status distribution**")
            _chart_status_donut(analytics["status_df"])
    with r2_r:
        with st.container(border=True):
            st.markdown("**Priority distribution**")
            _chart_priority_breakdown(analytics["priority_df"])
    with r2_c:
        with st.container(border=True):
            st.markdown("**Category distribution**")
            _chart_category_breakdown(analytics["category_df"])

    st.space("small")

    # Smart Productivity Insights (strictly real data)
    st.subheader("Smart productivity insights", icon=":material/psychology:", anchor=False)
    st.caption("Generated strictly from your actual task completion history, priorities, and overdue records.")

    ins_l, ins_r = st.columns([1.2, 1])
    with ins_l:
        with st.container(border=True):
            st.markdown("**Most productive days of week**")
            mpd = insights["most_productive_days"]
            if mpd["has_data"]:
                st.success(mpd["summary"], icon=":material/emoji_events:")
            else:
                st.info(mpd["summary"], icon=":material/insights:")
            _chart_weekday_productivity(analytics["weekday_df"])

    with ins_r:
        with st.container(border=True):
            st.markdown("**Completed task trend**")
            if insights["trend_direction"] == "up":
                st.success(insights["trend_summary"], icon=":material/trending_up:")
            elif insights["trend_direction"] == "down":
                st.warning(insights["trend_summary"], icon=":material/trending_down:")
            else:
                st.info(insights["trend_summary"], icon=":material/trending_flat:")

            st.markdown("**Overdue task patterns**")
            op = insights["overdue_pattern"]
            if op["has_overdue"]:
                st.error(op["summary"], icon=":material/warning:")
            else:
                st.success(op["summary"], icon=":material/verified:")

            st.markdown("**Open High-priority tasks**")
            high_open = insights["high_priority_open"]
            if high_open:
                for t in high_open[:5]:
                    st.markdown(
                        f"- **{t['title']}** ({t['status']} · due {t['due_date']})"
                    )
                if len(high_open) > 5:
                    st.caption(f"+{len(high_open) - 5} more open High-priority task(s).")
            else:
                st.success("No pending or in-progress High-priority tasks.", icon=":material/check_circle:")

    with st.container(border=True):
        st.markdown("**:material/lightbulb: Data-driven suggestions**")
        for s in insights["suggestions"]:
            sev = s["severity"]
            if sev == "error":
                st.error(s["detail"], title=s["title"], icon=":material/error:")
            elif sev == "warning":
                st.warning(s["detail"], title=s["title"], icon=":material/warning:")
            elif sev == "success":
                st.success(s["detail"], title=s["title"], icon=":material/check_circle:")
            else:
                st.info(s["detail"], title=s["title"], icon=":material/info:")


def _render_notifications(user_id: int, raw_tasks: list[dict[str, Any]], today: date) -> None:
    all_notifs = db.get_notifications(user_id, read_filter="All", limit=500)
    unread_total = db.get_unread_count(user_id)
    read_total = max(0, len(all_notifs) - unread_total)

    st.subheader("Notification center", icon=":material/notifications:", anchor=False)
    st.caption("Track task due alerts, overdue notices, upcoming deadlines, high-priority alerts, and completion history.")

    nk = st.columns(3)
    nk[0].metric("Total notifications", len(all_notifs), border=True, height="stretch")
    nk[1].metric("Unread", unread_total, border=True, height="stretch")
    nk[2].metric("Read", read_total, border=True, height="stretch")

    with st.container(border=True):
        c1, c2, c3, c4 = st.columns([1.2, 1.4, 1, 1.1], vertical_alignment="bottom")
        with c1:
            read_filter = st.selectbox("Status", ["All", "Unread", "Read"], key="notif_read_filter")
        with c2:
            type_labels = {"All": "All types", **svc.NOTIFICATION_TYPES}
            selected_type = st.selectbox(
                "Category",
                list(type_labels.keys()),
                format_func=lambda k: type_labels[k],
                key="notif_type_filter",
            )
        with c3:
            if st.button("Scan alerts", icon=":material/refresh:", width="stretch", key="notif_scan_btn"):
                res = svc.sync_automated_notifications(user_id, raw_tasks, today)
                added = res["newly_created_notifications"]
                st.toast(
                    f"Scan complete ({added} new alert(s)).",
                    icon=":material/notifications_active:",
                )
                st.rerun()
        with c4:
            if st.button(
                "Mark all read",
                icon=":material/done_all:",
                type="primary",
                disabled=unread_total == 0,
                width="stretch",
                key="notif_mark_all_btn",
            ):
                count = db.mark_all_notifications_read(user_id)
                st.toast(f"Marked {count} notification(s) as read.", icon=":material/done_all:")
                st.rerun()

    filtered_notifs = db.get_notifications(
        user_id,
        read_filter=read_filter,
        notif_type=selected_type,
        limit=300,
    )

    if not filtered_notifs:
        st.info("No notifications match the selected filters.", icon=":material/notifications_off:")
        return

    for item in filtered_notifs:
        with st.container(border=True):
            n_col, b_col = st.columns([4.2, 1.2], vertical_alignment="center")
            with n_col:
                icon = NOTIF_ICONS.get(item["notif_type"], ":material/notifications:")
                type_label = svc.NOTIFICATION_TYPES.get(item["notif_type"], item["notif_type"])
                read_badge = ":gray-badge[Read]" if item["is_read"] else ":blue-badge[Unread]"
                sev_color = {
                    "error": "red",
                    "warning": "orange",
                    "success": "green",
                    "info": "violet",
                }.get(item["severity"], "gray")
                st.markdown(f"{icon} **{item['title']}** {read_badge} :{sev_color}-badge[{type_label}]")
                st.write(item["message"])
                ts_line = f"Created: {_format_timestamp(item['created_at'])}"
                if item.get("read_at"):
                    ts_line += f" · Read: {_format_timestamp(item['read_at'])}"
                st.caption(ts_line)

            with b_col:
                if not item["is_read"]:
                    if st.button(
                        "Mark as read",
                        key=f"mark_read_{item['id']}",
                        icon=":material/check:",
                        width="stretch",
                    ):
                        db.mark_notification_read(item["id"], user_id)
                        st.toast("Notification marked as read.", icon=":material/check:")
                        st.rerun()
                else:
                    st.caption("Read")


# =============== MAIN DASHBOARD ENTRY ===============


def dashboard_page() -> None:
    """Render the authenticated TASKFLOW dashboard."""
    create_tables()
    _init_session_defaults()

    username = st.session_state.get("username")
    user_id = get_user_id(username)

    if user_id is None:
        st.error("User account not found. Please login again.", icon=":material/error:")
        logout()
        return

    today = date.today()
    raw_tasks = db.get_tasks(user_id)
    automation = svc.sync_automated_notifications(user_id, raw_tasks, today)
    enriched_tasks = svc.enrich_tasks(raw_tasks, today)
    all_categories = svc.get_available_categories(enriched_tasks)
    analytics = svc.compute_analytics(enriched_tasks, today)
    insights = svc.generate_insights(enriched_tasks, analytics, today)
    unread_count = db.get_unread_count(user_id)

    # Sidebar Navigation
    with st.sidebar:
        st.markdown("## :material/task_alt: TASKFLOW")
        st.caption("Task Automation & Productivity")

        st.markdown(f":material/account_circle: **{username}**")

        # Keep nav radio synchronized with programmatic navigation (_go_to).
        nav_labels = {
            page: (
                f"Notifications ({unread_count})"
                if page == "Notifications" and unread_count > 0
                else page
            )
            for page in NAV_OPTIONS
        }
        selected_page = st.radio(
            "Navigation",
            NAV_OPTIONS,
            key="nav_radio",
            format_func=lambda p: nav_labels[p],
            label_visibility="collapsed",
        )
        st.session_state["nav_page"] = selected_page

        st.space("small")
        with st.container(border=True):
            st.caption("Live workspace status")
            st.markdown(
                f":orange-badge[{analytics['pending']} Pending] "
                f":blue-badge[{analytics['in_progress']} Active]"
            )
            st.markdown(
                f":green-badge[{analytics['completed']} Done] "
                f":red-badge[{analytics['overdue']} Overdue]"
            )

        st.space("stretch")
        if st.button("Logout", icon=":material/logout:", key="sidebar_logout", width="stretch"):
            logout()

    # Main Top Header Bar
    h_title, h_notif, h_logout = st.columns([3.8, 1.1, 0.9], vertical_alignment="center")
    with h_title:
        st.title("TASKFLOW", icon=":material/task_alt:", anchor=False)
    with h_notif:
        bell_label = f"Alerts ({unread_count})" if unread_count > 0 else "Alerts"
        st.button(
            bell_label,
            icon=":material/notifications_active:" if unread_count > 0 else ":material/notifications:",
            type="primary" if unread_count > 0 else "secondary",
            on_click=_go_to,
            args=("Notifications",),
            key="header_alerts_btn",
            width="stretch",
        )
    with h_logout:
        if st.button("Logout", icon=":material/logout:", key="header_logout_btn", width="stretch"):
            logout()

    # Active Page Routing
    active = st.session_state["nav_page"]
    if active == "Overview":
        _render_overview(user_id, username, enriched_tasks, automation, analytics, today, unread_count)
    elif active == "My Tasks":
        _render_my_tasks(user_id, raw_tasks, enriched_tasks, all_categories, today)
    elif active == "Add Task":
        _render_add_task(user_id, all_categories, today)
    elif active == "Edit Task":
        _render_edit_task(user_id, enriched_tasks, all_categories, today)
    elif active == "Calendar":
        _render_calendar(user_id, enriched_tasks, all_categories, today)
    elif active == "Analytics & Insights":
        _render_analytics_and_insights(raw_tasks, analytics, insights, today)
    elif active == "Notifications":
        _render_notifications(user_id, raw_tasks, today)


# =============== APPLICATION ENTRY ===============


def main() -> None:
    st.set_page_config(
        page_title="TASKFLOW — Task Automation & Productivity",
        page_icon=":material/task_alt:",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    create_tables()

    if not st.session_state.get("logged_in", False):
        login_page()
    else:
        dashboard_page()


if __name__ == "__main__":
    main()
