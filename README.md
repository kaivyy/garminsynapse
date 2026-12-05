<p align="center">
  <img src="assets/dashboard.png" alt="GarminSynapse Web Dashboard & Hardware Cockpit" width="100%">
</p>

<div align="center">

# ⚡ GarminSynapse

**Unified Health Engine, Relational Database, Native MCP Server & Web Dashboard for Garmin Connect.**

[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue.svg)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.141%2B-009688.svg)](https://fastapi.tiangolo.com/)
[![MCP SDK 2.0](https://img.shields.io/badge/MCP%20SDK-2.0-purple.svg)](https://modelcontextprotocol.io/)
[![SQLite](https://img.shields.io/badge/SQLite-9%20Core%20Tables-003B57.svg)](https://www.sqlite.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Code Style: Black](https://img.shields.io/badge/code%20style-black-000000.svg)](https://github.com/psf/black)

*Bridge your Garmin training data, health metrics, and raw `.FIT` files directly to AI Agents (Claude, Cursor, AGY) and modern web clients.*

[Quick Start](#-quick-start) • [Features](#-key-features) • [Architecture](#-system-architecture) • [MCP Guide](#-mcp-integration-guide) • [REST API](#-rest-api-endpoints) • [License](#-license)

</div>

---

## ⚡ Quick Start

> [!TIP]
> **Zero-Friction Install**: `install.sh` automatically checks & installs prerequisites (Python ≥ 3.9, pip, git, core Python packages). Pass `./install.sh --with-browser` only if you want the optional Playwright Chromium fallback.

### Prerequisites (auto-handled by `install.sh`)

| Requirement | Version | Notes |
|---|---|---|
| Python | ≥ 3.9 | Script checks and errors if missing |
| pip | Any | Auto-installed via apt/dnf/pacman/brew |
| git | Any | Auto-installed if missing |
| System libs | Optional (`--with-browser`) | Only needed when installing optional Playwright fallback |

### Installation

```bash
# 1. Clone Repository
git clone https://github.com/kaivyy/garminsynapse.git
cd garminsynapse

# 2. One-Click Setup (pass --with-browser if Playwright Chromium is needed)
chmod +x install.sh
./install.sh

# 3. Start Web Dashboard (Port 6060, defaults to localhost)
garminsynapse start-server
# or expose to Tailscale VPN with built-in IP boundary guard:
garminsynapse start-server --host 0.0.0.0 --port 6060
```

Open your browser at `http://localhost:6060` or via Tailscale IP `http://<IP-Tailscale-Server>:6060`.

### What `install.sh` does

1. ✅ Checks Python ≥ 3.9, pip, git — auto-installs if missing
2. ✅ Runs `pip install -e .[dev]` (core dependencies from `pyproject.toml`)
3. ✅ Optionally installs Playwright Chromium if `--with-browser` is passed
4. ✅ Creates `garmin_files/` working directories and `~/.garminsynapse/` (`0700` owner-only)
5. ✅ **Validates installation** by importing all modules and testing the web server

> [!NOTE]
> No `requirements.txt` needed — all dependencies are declared in [`pyproject.toml`](pyproject.toml) using modern PEP 621 standards.

---

## 🌟 Key Features

<table>
  <tr>
    <td width="50%">
      <h3>🛡️ Hardened Auth & Network Security</h3>
      <p>Fast 5-stage <code>curl_cffi</code> browser TLS login (~1–2s) with optional Playwright fallback. Credentials encrypted via Fernet (<code>0600</code> atomic writes inside <code>0700</code> dir). Web API enforces localhost/Tailscale boundary, CSRF origin checks, strict CSP/security headers, and optional <code>GARMIN_DASHBOARD_TOKEN</code>.</p>
    </td>
    <td width="50%">
      <h3>🤖 Native MCP Server (SDK 2.0)</h3>
      <p>Exposes 31 rich MCP tools via <code>MCPServer</code> (MCP SDK v2.0) allowing AI Assistants to query biometrics, run read-only SQLite queries, export GPX routes, and download <code>.FIT</code> files.</p>
    </td>
  </tr>
  <tr>
    <td width="50%">
      <h3>🗄️ Relational SQLite Storage</h3>
      <p>9 normalized tables with <code>UniqueConstraint</code> upsert protection, singleton engine pooling, WAL mode, and incremental ingest tracking for Daily Health Stats, Sleep, RHR, Stress, Body Battery, HRV, and Activities.</p>
    </td>
    <td width="50%">
      <h3>🌐 Sporty Modern Web Dashboard</h3>
      <p>GZip-compressed SPA on <b>port 6060</b> with 🌗 Dark/Light toggle, hardware telemetry cockpit, health gauges, 5-zone HR breakdowns, GPX export, and custom date range filtering.</p>
    </td>
  </tr>
</table>

---

## 🏗️ System Architecture

```mermaid
flowchart TD
    subgraph Cloud["Garmin Connect Cloud"]
        GC["Garmin API Endpoints (180+ Methods)"]
    end

    subgraph Auth["Dual-Engine Auth Core"]
        CFFI["curl_cffi (Chrome TLS Impersonation)"]
        PW["Playwright Chromium Fallback"]
    end

    subgraph Storage["Storage & ETL Engine"]
        EXT["GarminExtractor"]
        PROC["GarminProcessor"]
        DB[("SQLite Database\n(9 Relational Tables)")]
    end

    subgraph Access["Interfaces"]
        MCP["MCPServer (SDK 2.0)\n(STDIO & SSE)"]
        REST["FastAPI REST API\n(Port 6060)"]
        SPA["Web Dashboard SPA\n(Dark/Light Mode)"]
    end

    subgraph Clients["Clients"]
        AI["AI Agents\n(Claude, Cursor, AGY)"]
        User["User Browser / Tailscale"]
    end

    GC --> Auth
    Auth --> EXT
    EXT --> PROC
    PROC --> DB
    DB --> MCP
    DB --> REST
    REST --> SPA
    MCP --> AI
    SPA --> User
```

---

## 📦 Dependencies

All installed automatically via `pyproject.toml`:

| Package | Purpose |
|---|---|
| `fastapi` + `uvicorn` | REST API server & web dashboard |
| `click` | CLI interface (`garminsynapse` command) |
| `sqlalchemy` | SQLite ORM with relational table schema |
| `curl_cffi` | Primary auth via Chrome TLS fingerprint |
| `cryptography` | Fernet authenticated encryption for cached credentials |
| `playwright` | Optional fallback auth via `[browser]` extra |
| `garminconnect` | Garmin Connect API client wrapper |
| `mcp` (v2.0) | Model Context Protocol server SDK |
| `fitdecode` | Binary `.FIT` file parser |
| `requests` | HTTP utilities |
| `pydantic` | Data validation (via FastAPI) |
| `pytest` | Test suite (dev dependency) |

---

## 🤖 MCP Integration Guide

Connect **GarminSynapse** to your favorite AI Assistant in seconds.

### Claude Desktop Setup
Add the following to your `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "garminsynapse": {
      "command": "python3",
      "args": ["-m", "garminsynapse.cli", "mcp"],
      "env": {
        "PYTHONPATH": "${workspaceFolder}/src"
      }
    }
  }
}
```

### Cursor & AGY Setup
In **Editor Settings** -> **Model Context Protocol (MCP)** -> **Add New Command**:
* **Name**: `garminsynapse`
* **Command**: `python3 -m garminsynapse.cli mcp`

---

## 🛠️ MCP Tools Reference (31 Native AI Tools)

| Tool Name | Parameters | Description |
|---|---|---|
| **System & Auth** | | |
| `garmin_status` | None | Check auth, database, and MCP system status |
| `garmin_login` | `email`, `password`, `mfa_code` | Authenticate with Garmin Connect (supports 2FA / MFA resume) |
| `get_garmin_devices` | None | Get registered watch model names, serial numbers, unit IDs, and firmware |
| `garmin_sync` | `days` (default 7) | Extract recent Garmin metrics to SQLite database |
| `get_user_profile` | None | Get user social and biometric profile (weight, height, gender, VO2 Max) |
| **Live & Daily Biometrics** | | |
| `get_live_metrics` | None | Get live point-in-time metrics (Body Battery %, charged/drained, Stress, Steps, Nap) |
| `get_daily_summary` | `date_str` (`YYYY-MM-DD`) | Get daily steps, resting HR, min/max HR, stress, body battery, calories, distance |
| `get_sleep_analysis` | `date_str` (`YYYY-MM-DD`) | Get sleep stages, sleep score, and daytime nap intervals |
| `get_hrv_trends` | `date_str` (optional) | Get HRV status, weekly baseline, and nightly averages |
| `get_respiration_data` | `date_str` (optional) | Get waking and sleep respiration rates (brpm) |
| `get_spo2_data` | `date_str` (optional) | Get blood oxygen saturation (SpO2 / Pulse Ox %) daily time-series |
| `get_hydration_data` | `date_str` (optional) | Get daily water intake and hydration logs |
| `get_fitness_age` | None | Get calculated Fitness Age vs chronological age |
| **Heart Rate, Training & Performance** | | |
| `get_heart_rate_zones` | None | Get user's configured Zone 1 to Zone 5 BPM floors, Max HR, resting HR, and LTHR |
| `get_activity_hr_zones` | `activity_id` | Get exact time (sec/min) and percentage spent in Zone 1 through Zone 5 for a workout |
| `get_training_status` | `date_str` (optional) | Get Training Status (Productive, Peaking, etc.), Acute Training Load, and VO2 Max |
| `get_training_readiness` | `date_str` (optional) | Get Training Readiness score (0–100) and recovery factor breakdown |
| `get_intensity_minutes` | `date_str` (optional) | Get Moderate & Vigorous active intensity minutes vs weekly target |
| `get_personal_records` | None | Get all-time Personal Records (PRs/PBs) for 1K, 5K, 10K, Half, Marathon, longest |
| `get_race_predictions` | None | Get race time predictions for 5K, 10K, Half Marathon, and Marathon |
| `get_earned_badges` | None | Get user's earned Garmin Connect achievement badges and trophies |
| **Activities & Files** | | |
| `list_activities` | `limit` (default 20) | List recent workouts (distance, duration, avg HR, max HR, calories, elevation gain) |
| `get_activity_details` | `activity_id` | Get detailed time-series metrics (HR, cadence, power, speed, elevation polyline) |
| `get_activity_splits` | `activity_id` | Get per-km or per-lap splits with avg HR, max HR, pace, cadence, elevation |
| `get_activity_weather` | `activity_id` | Get weather conditions during workout (temperature, humidity, wind) |
| `get_activity_exercise_sets` | `activity_id` | Get gym/strength workout sets, exercise names, reps, and weights (kg) |
| `download_fit_file` | `activity_id` | Download raw binary `.FIT` file to local storage |
| `export_activity_gpx` | `activity_id`, `output_dir` (opt) | Export workout route to standard `.GPX` with GPS, elevation, HR & cadence |
| **Body & Health Composition** | | |
| `get_body_composition` | `date_str` (optional) | Get user weight (kg), BMI, body fat %, muscle mass, water %, and bone mass |
| **Universal Query & Power Tools** | | |
| `query_garmin_db` | `sql_query` | Execute safe read-only `SELECT` query on local SQLite DB (capped at 500 rows) |
| `garmin_raw_api` | `endpoint_path`, `params` | Universal gateway: query any Garmin Connect service endpoint path directly |

---

## 📡 REST API Endpoints (Port 6060)

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/api/v1/status` | System health & authentication status |
| `POST` | `/api/v1/auth/login` | Authenticate Garmin Connect account |
| `POST` | `/api/v1/auth/logout` | Clear active token session |
| `GET` | `/api/v1/devices` | Connected Garmin watch info with 6-hour cache |
| `GET` | `/api/v1/live` | Live real-time biometric readings (Body Battery, Stress, Steps, Nap) |
| `GET` | `/api/v1/summary` | Health gauges (Steps, Resting HR, Min/Max HR, Sleep, Battery, HRV, SpO2, Respiration) |
| `GET` | `/api/v1/readiness` | Training Readiness score & recovery factor breakdown |
| `GET` | `/api/v1/hr-zones` | User profile Heart Rate Zones (Zone 1 to Zone 5 thresholds) |
| `GET` | `/api/v1/training-status` | Training Status, Acute Training Load, and VO2 Max metrics |
| `GET` | `/api/v1/personal-records` | User all-time Personal Records (PRs/PBs) |
| `GET` | `/api/v1/intensity-minutes` | Daily/weekly active intensity minutes vs goal |
| `GET` | `/api/v1/predictions` | Race time predictions (5K, 10K, Half Marathon, Marathon) |
| `GET` | `/api/v1/badges` | User's earned Garmin Connect achievement badges |
| `GET` | `/api/v1/profile` | User social profile & biometric parameters |
| `GET` | `/api/v1/activities` | List recent logged workouts with date filters (includes max HR & elevation) |
| `GET` | `/api/v1/activity/{id}` | Single activity full details |
| `GET` | `/api/v1/activities/{id}/splits` | Per-km / per-lap workout splits |
| `GET` | `/api/v1/activities/{id}/hr-zones` | Time and percentage spent in Zone 1–5 for workout |
| `GET` | `/api/v1/activities/{id}/export/gpx` | Download activity GPX route file with GPS, elevation, HR & cadence |
| `POST` | `/api/v1/sync` | Trigger manual data extraction (with 5-minute cooldown) |

---

## 🖥️ CLI Commands

```bash
# Start web dashboard
garminsynapse start-server [--host 0.0.0.0] [--port 6060]

# Export workout to GPX file (GPS, elevation, HR & cadence)
garminsynapse export <activity_id> [--output ./] [--format gpx]

# Sync Garmin data
garminsynapse sync --email you@mail.com --password yourpass [--days 7]

# Start MCP server (for AI agents)
garminsynapse mcp

# Downsample raw 1-second time-series metrics older than 30 days
garminsynapse downsample --days-keep-raw 30

# Prune historical activities older than 1 year
garminsynapse prune --days-keep 365
```

---

## 🧹 Database Maintenance

> [!NOTE]
> Keep disk usage optimal by downsampling high-frequency 1-second metrics.

```bash
# Downsample raw 1-second time-series metrics older than 30 days
garminsynapse downsample --days-keep-raw 30

# Prune historical activities older than 1 year
garminsynapse prune --days-keep 365
```

---

## 🧪 Running Tests

```bash
# Run full test suite
PYTHONPATH=src pytest tests/ -v

# Run specific module tests
PYTHONPATH=src pytest tests/test_db.py -v
PYTHONPATH=src pytest tests/test_mcp.py -v
```

---

## 📄 License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.
