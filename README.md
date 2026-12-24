# TASKFLOW — Advanced Task Automation & Intelligent Productivity Management System

A modern productivity and task automation web application built with **Python**, **Streamlit**, **SQLite**, and **Apache ECharts**.

## Features

- **User Authentication**: Secure registration, login, and logout (`frontend/login.py`) using PBKDF2-SHA256 salted password hashing.
- **Advanced Task Status Management**: Track tasks across **Pending**, **In Progress**, and **Completed** with synchronized completion flags, timestamps, status badges, and quick transitions.
- **Smart Task Automation**: Automatically detects overdue tasks, due-today items, upcoming deadlines (1–3 days), and open high-priority tasks without altering actual task statuses.
- **Notification Center**: SQLite-backed notification history with deduplication, unread counts, filtering (`All` / `Unread` / `Read` and by type), `Mark as read`, and `Mark all read`.
- **Interactive Analytics Dashboard**: KPI overview plus Apache ECharts visualizations (30-day completion trend with zoom slider, 7-day weekly trend, 6-month monthly productivity, status donut, priority stacked bar, and category horizontal stacked bar).
- **Smart Productivity Insights**: Data-driven insights generated directly from real SQLite task records (most productive weekdays, weekly trend comparison, overdue patterns, high-priority watchlist, and actionable suggestions).
- **Advanced Calendar Management**: Monthly grid, Weekly schedule, and Daily agenda views with Category, Priority, and Status filters, monthly summary KPIs, and upcoming deadlines.
- **Advanced Search & Combined Filters**: Filter by title, status (including overdue), priority, category, and due date (including custom dates) with one-click reset.
- **CSV Export**: Export all tasks or filtered subsets to CSV.
- **Safe Database Migrations**: Idempotent SQLite migrations preserve existing users and tasks automatically.

## Project Structure

```text
├── .streamlit/
│   └── config.toml              # Dark SaaS theme configuration
├── app/                         # Auxiliary task planner / CLI modules
├── frontend/
│   ├── dashboard.py             # Main Streamlit application & UI views
│   ├── login.py                 # Authentication module
│   ├── taskflow_db.py           # SQLite persistence & safe migrations
│   └── taskflow_services.py     # Automation, filtering, analytics & insights
├── tests/
│   ├── test_taskflow.py         # Core unit & migration tests
│   └── test_ui_apptest.py       # Headless Streamlit UI workflow tests
├── requirements.txt
└── .gitignore
```

## Getting Started

1. **Create and activate a virtual environment** (optional if dependencies are installed):
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```
2. **Install dependencies**:
   ```powershell
   pip install -r requirements.txt
   ```
3. **Run TASKFLOW**:
   ```powershell
   streamlit run frontend\dashboard.py
   ```
   Open `http://localhost:8501` in your browser.

## Running Tests

```powershell
python -m unittest tests\test_taskflow.py -v
python -m unittest tests\test_ui_apptest.py -v
```

## Security Notes

- Local SQLite databases (`users.db`, `tasks.db`), `.env`, `.streamlit/secrets.toml`, and `backups/` are excluded via `.gitignore` so personal data and credentials are never committed.
- If you use the LLM helper in `app/llm_engine.py`, create `.streamlit/secrets.toml` locally with your own `GEMINI_API_KEY`.
