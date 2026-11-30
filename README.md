# SNMS-VT-2026

Design and Implementation of a Small Network Monitoring System for Velma Telcom. This localhost-only Flask app provides device inventory management, ICMP monitoring, per-device history and availability summaries, downloadable CSV reports, and live dashboard charts.

## Requirements

- Windows 10/11
- Python 3.11 or later
- Visual Studio Code (recommended)
- Git for Windows (recommended)

## Setup in PowerShell

```powershell
cd SNMS-VT-2026
python --version
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
python app.py
```

Open <http://127.0.0.1:5000/>. The app binds to localhost only and starts ICMP monitoring when launched with `python app.py`. The worker checks active registered devices immediately, then waits the configured interval (60 seconds by default). The dashboard retrieves chart data from `/api/monitoring-data` and refreshes it every 30 seconds. Chart.js is loaded from jsDelivr, so an internet connection is required to draw the charts. For manual monitoring execution, use `.\.venv\Scripts\python.exe -c "from app import app; from monitor import run_monitor_cycle; run_monitor_cycle(app)"`. If PowerShell blocks virtual environment activation, run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` in that PowerShell window and activate again.

The application creates `instance/monitoring.db` and its three tables (`devices`, `monitoring_checks`, `connectivity_events`) when it starts. Visit <http://127.0.0.1:5000/health> to run a database connectivity check. Register and manage authorised devices at <http://127.0.0.1:5000/devices>, and view summaries at <http://127.0.0.1:5000/reports>. Each device's history shows its latest 200 checks and statistics across all saved checks. The report summary calculates observed availability as successful responses divided by all recorded checks; devices without checks show no percentage. CSV export includes individual monitoring records. The monitoring worker pings only active registered IPs, stores every check and records connectivity events only when observed status changes. A failed ping means no response, not confirmed physical downtime; a firewall may block ICMP. Deleting a device also removes its associated monitoring checks and connectivity events. No monitoring records or devices are fabricated. Do not monitor devices unless you are authorized to test them.

## Project layout

```text
app.py                 Flask application factory, dashboard, health route, and worker startup
config.py              Environment-based configuration with .env loading
models.py              Device, monitoring check, and connectivity event tables
monitor.py             ICMP ping service and repeating monitoring worker
requirements.txt       Python dependencies
.env.example           Local configuration template
templates/             Base layout, dashboard, device management, history, and reports
static/css/            Dashboard and chart styles
static/js/             Dashboard and chart refresh scripts
instance/              Generated SQLite database (ignored by Git)
```

## Current scope

The dashboard, history pages, and reports display actual values from SQLite. Dashboard charts use the latest 30 successful checks with response times; summary cards and charts refresh every 30 seconds. ICMP non-response can reflect firewall policy, so status labels describe observations rather than assert physical downtime. Monitoring is limited to devices explicitly registered in the database and currently marked active. See the supplied Project Execution Guide for the full planned implementation sequence.

Run the device-management, monitoring, and reporting tests with `.\.venv\Scripts\python.exe -m unittest discover -s tests -v`. Monitoring tests mock subprocess calls and do not send network probes.

## Foundation verification record

Verified locally with the project virtual environment on 2026-11-21 using Flask's test client and Python's SQLite library:

| Check | Actual result |
| --- | --- |
| Import application and initialize database | Passed |
| `GET /` dashboard | HTTP 200; rendered zero registered devices |
| `GET /health` | HTTP 200; `status=running`, `database=connected` |
| SQLite database file | `instance/monitoring.db` created |
| Initial tables | `devices`, `monitoring_checks`, `connectivity_events` present |

These checks exercised the Flask test client, not a separately launched development server or browser. Manual browser verification remains to be done.
