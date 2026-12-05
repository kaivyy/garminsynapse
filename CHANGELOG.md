# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [v0.5.0] - 2026-12-05

### 🗺️ Activity GPX Export (Web, CLI, MCP & Core Cache)
- **Native Garmin GPX Stream with Local Cache** (`core/api.py`, `web/routes.py`, `cli.py`, `mcp/tools.py`, `web/static/`):
  - Added `GarminAPI.download_activity_gpx(activity_id)` to fetch official Garmin GPX XML tracks with GPS coordinates, elevation, timestamps, heart rate, and cadence extensions.
  - Added smart disk caching under `garmin_files/exports/{activity_id}.gpx` and strict `<trkpt>` / `<rtept>` validation so indoor workouts without GPS tracks fail cleanly (HTTP `422` in Web API).
  - Exposed via `GET /api/v1/activities/{activity_id}/export/gpx`, CLI `garminsynapse export <activity_id>`, MCP tool `export_activity_gpx`, and the "Export GPX" button in the Web Dashboard workout modal.

### ❤️ 5-Zone Heart Rate, Training Status & Personal Records (31 MCP Tools)
- **MCP Server Expansion** (`mcp/tools.py`, `web/routes.py`):
  - Expanded MCP coverage to 31 tools including `get_heart_rate_zones`, `get_activity_hr_zones`, `get_training_status`, `get_personal_records`, `get_intensity_minutes`, `get_activity_exercise_sets`, `get_body_composition`, `get_activity_weather`, `export_activity_gpx`, and `garmin_raw_api`.
  - Added REST endpoints `/api/v1/hr-zones`, `/api/v1/activities/{id}/hr-zones`, `/api/v1/training-status`, `/api/v1/personal-records`, and `/api/v1/intensity-minutes`.
- **Dashboard Analytics UI** (`web/static/index.html`, `web/static/js/app.js`, `etl/processor.py`):
  - Added Daily Min/Max HR range pill on Resting HR card, 5-zone stacked HR distribution bar inside Workout Details modal, and `HR (Avg / Max)` column in the workouts table.
  - Added parsing for `max_hr`, `elevation_gain`, `elapsed_duration`, and `totalDistanceMeters` daily step distance.

### 🛡️ Security Hardening
- **Network & CSRF Guards** (`web/app.py`, `cli.py`, `web/static/js/app.js`):
  - Enforced trusted-client IP filtering in `SecurityAndStaticMiddleware` (localhost + Tailscale CGNAT/ULA allowed; LAN/Docker rejected with HTTP `403`).
  - Added CSRF validation (`Origin`/`Referer`, `Sec-Fetch-Site`, `X-Requested-With`, rejecting form-encoded `POST` mutations with `403`/`415`).
  - Added strict HTTP security headers (`Content-Security-Policy`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`), disabled OpenAPI docs by default, and defaulted CLI `start-server` host to `127.0.0.1`.
  - Replaced external CDN Garmin logo & favicon with local `img/garmin-logo.svg` and SVG data URI.
- **Encrypted Secrets, Input Validation & XSS Mitigation** (`auth/tokens.py`, `web/routes.py`, `mcp/tools.py`):
  - Upgraded `TokenManager` cached credentials to Fernet symmetric encryption (`cryptography`), atomic `0600` file creation (`0700` dir), auto-migration of legacy Base64 credentials, and non-blocking bounded `lock(timeout=...)`.
  - Fixed Stored DOM XSS vectors in `app.js` via `escapeHtml()`.
  - Enforced `YYYY-MM-DD` date validation on `/readiness`, `/summary`, `/activities`, `/training-status`, and `/intensity-minutes`, preventing path traversal.
  - Restricted MCP `query_garmin_db` to read-only SQLite URI (`?mode=ro`, `PRAGMA query_only=ON`, 500-row cap) and bounded `export_activity_gpx` output directories.

### ⚡ Resource & Performance Optimization
- **Database Singleton & Incremental ETL** (`db/manager.py`, `etl/processor.py`, `etl/extractor.py`):
  - Cached SQLAlchemy engines per resolved DB path to eliminate per-request `create_engine` / `create_all` overhead.
  - Added `.ingest_state.json` tracking in `GarminProcessor.process_ingest_directory()` to skip unchanged JSON files on sync.
  - Removed unused daily extractor calls and switched ingest JSONs to compact serialization (`separators=(",", ":")`).
- **Lightweight Packaging & Wire Compression** (`pyproject.toml`, `install.sh`, `web/app.py`):
  - Moved `playwright` to optional `[project.optional-dependencies] browser` extra (reducing `.venv` size from 271 MB to 132 MB) and removed unused `defusedxml`.
  - Consolidated 483 lines of duplicate inline `<style>` out of `index.html` into `style.css` and enabled `GZipMiddleware` + ETag cache revalidation.

### 🧪 Tests
- Full test suite expanded to 68 passing tests (`tests/test_gpx_export_*.py`, `tests/test_security_and_bloat.py`).

## [v0.4.3] - 2026-09-29

### ⚡ Engine Resilience & Throttling
- **Throttler & Adaptive Jitter Pacing** (`core/throttler.py`, `core/api.py`, `etl/extractor.py`):
  - Added dedicated thread-safe `Throttler` to handle Garmin API rate-limiting (HTTP 429) gracefully with dynamic cooldown tracking.
  - Implemented `adaptive_sleep()` with randomized jitter to emulate organic traffic patterns and prevent Cloudflare/Garmin throttling.
  - Extractor batch ingest now applies jittered pacing across all 12 metric endpoints and halts gracefully during active cooldown.
  - Enhanced API auto-retry decorator with exponential backoff on transient errors and automatic throttler activation.

### 🔒 Cross-Process Concurrency & Database Reliability
- **Cross-Process File Lock for Token Store** (`auth/tokens.py`, `auth/manager.py`):
  - Implemented `TokenManager.lock()` using OS-level `fcntl.flock` on `tokens.lock`.
  - Prevents race conditions and token clobbering when Web dashboard, MCP server, and CLI refresh OAuth tokens concurrently.
- **SQLite WAL Mode & Busy Timeout** (`db/manager.py`):
  - Enforced SQLite pragmas: `journal_mode=WAL`, `busy_timeout=5000`, and `synchronous=NORMAL`.
  - Enables concurrent reads and writes without database lock contention errors.

### 🩺 System Telemetry & Observability
- **Health & Telemetry Endpoints** (`web/app.py`):
  - Added lightweight `GET /healthz` liveness/readiness endpoint.
  - Added comprehensive `GET /api/status` telemetry endpoint exposing database status (WAL mode, size), authentication state (token expiration), and throttler health (active rate-limits, remaining cooldown seconds).
  - Maintained complete backwards compatibility for `/api/v1/status`.

### 🛡️ Runtime & Process Supervisor Hardening
- **PM2 Backoff & Core Dump Suppression** (`run.sh`, `ecosystem.config.js`, `ecosystem.config.cjs`):
  - Created isolated runner script `run.sh` enforcing virtualenv Python and suppressing core dump generation (`ulimit -c 0`) to prevent disk exhaustion.
  - Added PM2 exponential backoff restart delay (`exp_backoff_restart_delay: 2000`) and capped max memory to 500MB.

### 🧪 Test Suite Expansion
- Added 13 new unit tests covering throttler backoff, SQLite WAL mode, cross-process locks, and telemetry endpoints (44/44 tests passing).

## [v0.4.2] - 2026-09-15

### 🔐 Two-Factor Authentication (MFA / 2FA) Support
- **Full-Stack Garmin 2FA / MFA Flow** (`auth/cffi_strategy.py`, `auth/manager.py`, `cli.py`, `web/routes.py`, `web/static/`, `mcp/tools.py`):
  - Solves authentication failures for accounts protected by Garmin two-step verification (closes PR #1).
  - **CFFI Strategy**: Captures `mfa_required` status from Garmin SSO, maintains pending session context with expiration TTL, and resumes login with `login_resume(email, mfa_code)`.
  - **CLI Interactive Prompt**: `garminsynapse login` interactively prompts for the one-time verification code when 2FA is detected.
  - **Web Dashboard Modal**: Added multi-stage verification to login modal with automated transition to MFA code input and error feedback.
  - **MCP Tool Integration**: Extended `garmin_login` MCP tool with optional `mfa_code` parameter to allow autonomous AI agents to seamlessly complete 2FA challenges.
  - Added unit test suite in `tests/test_cffi_strategy_mfa.py` and `tests/test_mcp.py`.

### ⌚ Dynamic Watch Hardware Resolution
- **Multi-Device Resolution & True Active Watch Card** (`web/static/js/app.js`, `web/static/index.html`):
  - Resolves active watch model dynamically by matching `primary.PrimaryTrainingDevice.deviceId` against `unitId`, with intelligent fallback hierarchy (`primaryTrainingCapable`, `isPrimaryUser`, `primaryActivityTrackerIndicator`, or registered devices) (fixes #3, closes PR #9).
  - Eliminates hardcoded watch model fallback ("Forerunner 570 - 42mm") and fabricated "Slate Graphite Edition" badge.
  - Dynamically updates vector illustration `aria-label` to the detected watch model for screen readers and assistive technology.
  - Implemented automatic fresh device resolution (`force=true`) on login and manual sync, eliminating stale cached device profiles.

### 🏃 Activity Pagination Engine & Unlimited Sync
- **Unlimited Activity Sync & Ingest Pagination** (`etl/extractor.py`, `core/api.py`, `web/routes.py`):
  - Removed hardcoded 50-activity limit from ETL extractor (`extract_all`) (fixes #4, closes PR #8).
  - Implemented `fetch_activities_since` with 100 activities/page windowing, parsing local start timestamps (`startTimeLocal`), and safely paginating backwards until the target start date.
  - Added safety page cap (50 pages / 5,000 activities) and fault-tolerant ingest protection preserving existing data on network/API errors.
  - Removed hardcoded 100-activity limit on `/api/v1/activities` route when querying date ranges or all activities.
  - Added full test coverage in `tests/test_extractor_activity_pagination.py` and `tests/test_activities_route_all_filter.py`.

### 📊 Biometrics & Telemetry Reliability
- **Today Fallback & Real-Time Biometric Handling** (`web/static/js/app.js`, `web/routes.py`):
  - Added seamless yesterday-fallback when viewing "Today" preset before the current day's health metrics have been synced or generated by the watch.
  - Ensured Body Battery, Stress Level, SpO2, and Training Readiness render gracefully across all states.
  - Monospace hardware identifiers with click-to-reveal privacy masking for Serial Number (`8N90•••••`) and Unit ID.

### 👥 Contributors
Special thanks to community contributor **[@tradmangh](https://github.com/tradmangh)** (Tom) for authoring:
- PR #1: Fix MFA login (CLI, Web UI, MCP)
- PR #8: Fix sync and activities API activity limit
- PR #9: Fix web dashboard showing wrong watch model/hardware after device changes

## [v0.4.1] - 2026-09-14

### 🎨 Garmin Hardware Telemetry Cockpit & UI Enhancements

- **Engineered Hardware Telemetry Cockpit** (`web/static/`):
  - Completely redesigned device section into a high-precision athletic hardware cockpit compliant with `antislop-ui` standards.
  - **High-Definition Smartwatch Graphic**: Multi-layered vector illustration of the Garmin Forerunner GPS smartwatch featuring brushed titanium bezel, 4 hex-screws, 5 ergonomic physical pushers (including signature athletic orange `START/STOP` ring), ribbed silicone straps, and an AMOLED watch face with active ECG pulse wave, step progress arc, and digital time.
  - **4-Box Modular Telemetry Pods**: Monospace hardware identifiers with click-to-reveal privacy masking for Serial Number (`8N90•••••`), Unit ID (`3637••••••`), Firmware (`v18.29` with `STABLE` badge), and Biometric Sensor Suite (`Elevate™ Gen 4`).
  - **HUD Telemetry Eyebrow & Capabilities Bar**: Top HUD banner with Garmin Delta emblem, SKU badge (`010-02970-42`), satellite constellation readout (`MULTI-GNSS`), and sensor capabilities strip (`Multi-Band GNSS`, `Wrist HR`, `Pulse Ox & VO2 Max`, `Body Battery™`, `NFC Pay`).
  - **Live Connection Cockpit**: Dedicated right-hand status panel with solid status dot, Garmin Connect link status, and data stream matrix (`FIT 2.0 Binary`, `OAuth / REST`).

### ⚡ Anti-Cache & Web Reliability

- **NoCacheStaticMiddleware** (`web/app.py`):
  - Added Starlette/FastAPI middleware attaching `Cache-Control: no-cache, no-store, must-revalidate`, `Pragma: no-cache`, and `Expires: 0` headers to all static assets (`.css`, `.js`, `.html`).
  - Completely eliminates stale browser CSS/JS caching issues during development and local runtime.
- **Inline Critical Stylesheet Fallback** (`web/static/index.html`):
  - Injected complete scoped stylesheet in `<head>` for immediate, zero-latency rendering of cockpit elements.
  - Added cache-busting version query parameters (`?v=20260914-4`).

### 🏃 Splits & Multi-Day Analytics Fixes

- **1km Split Normalization Engine** (`core/api.py`):
  - Normalized split distance intervals in Garmin activity splits; corrects mid-run distance anomalies (e.g. random 0.5km splits mid-workout) to ensure accurate 1km splits indexing.
- **Multi-Day Date Range Summary Aggregations** (`web/routes.py`, `web/static/js/app.js`):
  - Fixed resting heart rate display and multi-day range total calculations.
  - Activities section now computes and presents dynamic totals for distance, duration, and calories across selected filter ranges.
- **User ID Unification in ETL Processor** (`etl/processor.py`):
  - Unified user ID resolution during batch ingest to prevent mismatched user records in local SQLite database.

## [v0.4.0] - 2026-09-14

### 🚀 Major Features & Performance Upgrades

- **Ultra-Fast Direct OAuth Token Refresh (<500ms)** (`auth/manager.py`):
  - Added `fast_refresh()` in `DualAuthManager` utilizing direct OAuth endpoints at `https://diauth.garmin.com/di-oauth2-service/oauth/token`.
  - Replaces heavy, 10–13 second full browser SSO scrapes with a lightweight ~300ms HTTP POST.
  - Automatically captures and persists rotating refresh tokens (`di_refresh_token`) to disk (`tokens.json`), keeping sessions permanently alive.
- **Proactive Background Token Refresher (0ms Latency)** (`web/app.py`):
  - Integrated an asynchronous background lifespan task in FastAPI checking token health every 30 minutes.
  - Proactively refreshes the token before expiry, eliminating latency for end users and MCP AI agents.
- **Per-Km & Per-Lap Splits Engine** (`mcp/tools.py`, `web/routes.py`, `core/api.py`, `web/static/`):
  - Added `get_activity_splits` MCP tool and `/api/v1/activities/{activity_id}/splits` REST endpoint.
  - Enhanced the Activity Details modal with a Strava-style splits table displaying Pace (`MM:SS/km`), Distance, Duration, Elevation Gain (`+Xm`), Heart Rate, and Cadence.
- **Non-Blocking Asynchronous Background Sync** (`web/routes.py`):
  - Converted historical 7-day data extraction and ETL processing in `POST /api/v1/auth/login` to FastAPI `BackgroundTasks`.
  - Drops login response latency from 45 seconds down to seconds, rendering the web dashboard immediately.

### 🛡️ Reliability, Concurrency & Security

- **Concurrency Locking & In-Flight Deduplication** (`auth/manager.py`):
  - Added `_login_lock` thread mutex in `DualAuthManager`.
  - Prevents race conditions and multiple concurrent requests from triggering simultaneous logins, eliminating Cloudflare HTTP 429 rate limits.
- **Smart JWT Expiration Verification** (`auth/tokens.py`):
  - Implemented `is_token_expired()` to inspect the JWT `exp` timestamp in `client_state` with a buffer margin.
- **Persistent Obfuscated Credential Fallback** (`auth/tokens.py`, `auth/manager.py`):
  - Securely stores credentials with strict `0600` permissions (`credentials.json`) as a secondary fallback if refresh tokens expire after prolonged inactivity.
- **429-Prone Mobile Strategy Bypass** (`auth/cffi_strategy.py`):
  - Explicitly bypasses mobile SSO login strategies on server/VPS environments (`skip_strategies = {"mobile+cffi", "mobile+requests"}`), speeding up fallback authentication.
  - Added `verify_login=False` to skip redundant round-trip profile calls during login.
- **Proper Header Extraction** (`auth/cffi_strategy.py`):
  - Now uses `client_obj.get_api_headers()` to capture official Bearer authorization headers and device signatures.

### 📱 UI & Mobile Enhancements

- **Mobile Modal Flex-Scroll Fix** (`web/static/css/style.css`):
  - Resolved mobile viewport clipping on long activity modals using flex-scroll backdrop layout.
- **Graceful Splits Error Handling** (`core/api.py`):
  - Handled activities without splits (e.g. Pilates, Yoga) returning 404/204 cleanly as empty arrays instead of 500 server errors.

## [v0.3.2] - 2026-08-25

### 🐛 Bug Fixes

- **Critical Sync Fix — `display_name` Restoration After Session Restore** (`core/api.py`):
  - Fixed a root-cause bug where `GarminAPI` restored a Garmin session from `client_state` via `client.loads()` but left `display_name` as `None`, because `login()` (which fetches `/socialProfile`) was never called during session restore.
  - This caused all API endpoints that interpolate `display_name` into their URL path to silently fail with `403 Forbidden`:
    - **Sleep data** (`get_sleep_data`) → `/dailySleepData/None` → 403
    - **Heart rates** (`get_heart_rates`) → `/heartrates/None` → 403
    - **Daily summary** (`get_user_summary`) → `_require_display_name()` raises `GarminConnectConnectionError`
    - **Resting HR** (`get_rhr`) → `_require_display_name()` raises error
    - **Personal records** (`get_personal_records`) → `/records/None` → 403
  - Endpoints that don't use `display_name` (stress, HRV, body battery, steps, activities) were unaffected and appeared to work, masking the bug.
  - **Fix**: After `g.client.loads(client_state)`, now immediately fetches `/userprofile-service/socialProfile` to populate `g.display_name` and `g.full_name`. Falls back to cached `user_id` from `tokens.json` if the profile API call fails.
  - Fix propagates automatically to **all callers**: MCP tools, Web Dashboard routes, ETL extractor, and CLI sync — no separate updates needed.

## [v0.3.1] - 2026-08-24

### 🐛 Bug Fixes & Stability
- **Automated SQLite Schema Migrations**:
  - Implemented automatic column migration in `DatabaseManager.init_db()` (`_migrate_columns()`) to auto-detect and add missing columns (such as `sleep.nap_seconds`) to pre-existing SQLite databases without requiring manual SQL queries.
  - Successfully migrated and reprocessed all historical ingest files (16–23 August).
- **Process Memory Threshold Upgrade**:
  - Increased PM2 `max_memory_restart` limit from `500M` to `1G` in `ecosystem.config.js` to eliminate OOM restart cycles during high-throughput ETL sync batches.

## [v0.3.0] - 2026-08-23

### 🚀 Major Features & Architectural Completion
- **Full 20 Native MCP Tools Suite**:
  - Added `get_training_readiness` (0–100 score with sleep recovery, HRV status, acute load).
  - Added `get_race_predictions` (5K, 10K, Half Marathon, Marathon times).
  - Added `get_earned_badges` (achievement trophies & challenge badges).
  - Added `get_respiration_data` (waking & sleep brpm).
  - Added `get_spo2_data` (Pulse Ox % daily time-series).
  - Added `get_hydration_data` (daily water intake logs).
  - Added `get_fitness_age` (calculated vs chronological age).
  - Added `get_user_profile` (weight, height, gender, VO2 Max).
- **Comprehensive ETL Pipeline Upgrades**:
  - Implemented `DailySummary` relational table in SQLite schema with unique date constraints.
  - Added JSON parsers for `_STATS.json` (steps, distance, calories, RHR), `_RESPIRATION.json`, and `_SPO2.json`.
  - Added `user_profile.json` ingestion into `UserProfile` table.
  - Implemented raw binary `.FIT` time-series frame parsing into `ActivityTsMetric` table using `fitdecode`.
- **REST API & Web Dashboard Expansion**:
  - Added `/api/v1/readiness`, `/api/v1/predictions`, `/api/v1/badges`, `/api/v1/profile` REST endpoints.
  - Added **Training Readiness** gauge card to the web dashboard UI with live feedback status.
  - Full relational aggregation for multi-day date range filtering in `/api/v1/summary`.

## [v0.2.4] - 2026-08-23

### 🚀 Features & Enhancements
- **MCP Server Upgrade**:
  - Integrated `nap_duration_mins` directly into `get_live_metrics` MCP tool output.
  - Enhanced `get_daily_summary` and `get_sleep_analysis` tools with automatic session restoration and step count fallback.

## [v0.2.3] - 2026-08-23

### 🚀 Features & Enhancements
- **Garmin Nap & Daytime Sleep Tracking**:
  - Integrated `napTimeSeconds` and `dailyNapDTOS` parsing in `/api/v1/live` and MCP tools.
  - Added smart rendering in the Web Dashboard Sleep Score card to display daytime naps (e.g. `1h 19m (Nap)`) when overnight sleep is not yet recorded.

## [v0.2.2] - 2026-08-23

### 🚀 Features & Enhancements
- **Direct Daily Steps Integration**:
  - Connected `get_daily_steps()` to `/api/v1/live` and MCP tool `get_live_metrics`, allowing step data to be pulled in real-time even for new Garmin accounts without a configured public display name.
  - Added seamless fallback in `GarminAPI.get_daily_stats()` to retrieve actual step counts and step goals directly from user summary endpoints.

## [v0.2.1] - 2026-08-23

### 🚀 Features & Enhancements
- **Live Real-Time Biometric Engine**:
  - Added `/api/v1/live` REST API endpoint with point-in-time extraction for today's Body Battery %, charged/drained energy, Stress score (Rest/Low/Medium/High), and real-time steps.
  - Added `get_live_metrics` MCP tool enabling AI agents to read point-in-time wellness status.
  - Integrated live sensor values seamlessly into Web Dashboard cards.
- **Garmin Hardware & Device Tracking**:
  - Added native integration for Garmin devices (`get_devices()` and `get_primary_training_device()`).
  - Added `/api/v1/devices` REST endpoint and `get_garmin_devices` MCP tool to expose registered hardware, active watch model, serial number, unit ID, and firmware version.
  - Added **Connected Garmin Device** glassmorphism card to the Web Dashboard UI with real-time pairing status indicator.
- **Smart In-Memory Caching & Account Security**:
  - Implemented in-memory TTL caching on device queries (6 hours) and live metrics (60s) to eliminate redundant Garmin API calls during navigation/refresh.
  - Added 5-minute cooldown timer (`_SYNC_COOLDOWN_SECONDS`) on `POST /sync` to prevent API spamming and protect accounts from HTTP 429 rate limiting.
  - Added polite request throttling (0.3s backoff interval) inside `GarminExtractor` bulk history loops.
- **Full OAuth Client State Persistence**:
  - Upgraded `CffiStrategy` to serialize and store `garmin.client.dumps()` directly in `tokens.json`.
  - Upgraded `GarminAPI` to seamlessly restore live authenticated sessions via `garmin.client.loads(client_state)` without re-triggering login flows.
  - Added PM2 ecosystem config (`ecosystem.config.js`) for background service management.
- **Native MCP (Model Context Protocol) Upgrades**:
  - Added `get_garmin_devices` MCP tool to retrieve connected Garmin watch model, serial number, unit ID, and firmware.
  - Added `get_live_metrics` MCP tool to provide AI agents with real-time biometric readings (Body Battery, Stress level & status, Steps, HR).
  - Exposes 11 comprehensive MCP tools for AI assistants (Claude, Cursor, Antigravity/AGY).

### 🐛 Bug Fixes
- Fixed `NameError: name 'GarminAPI' is not defined` missing import inside `web/routes.py`.
- Fixed session initialization bug where `_garmin_instance` failed to restore on subsequent API invocations without raw password inputs.

## [v0.1.0] - 2026-08-08

### 🚀 Features & Architecture
- **Unified Garmin Connect Engine**: First release of Garmin Synapse, built as a modern, high-performance wrapper around the Garmin Connect API.
- **Dual Authentication Strategy**:
  - Implemented robust `curl_cffi` 5-stage login engine impersonating Chrome TLS fingerprints to bypass basic Cloudflare checks.
  - Implemented automatic **Playwright Headless Browser fallback** for advanced CAPTCHA / Turnstile bypass when API-based auth receives HTTP 429.
  - Atomic token caching and session persistence (`~/.garminsynapse/tokens.json`) with secure `0600` file permissions.
- **SQLite Database Architecture**:
  - Designed a 40+ table normalized schema using `SQLAlchemy` covering comprehensive health metrics: `User`, `Activity`, `Sleep`, `HRV`, `Stress`, `BodyBattery`, `ActivityTsMetric`, etc.
  - Implemented `DatabaseManager` with automatic schema initialization and SQLite `PRAGMA foreign_keys=ON` enforcement.
  - Provided `downsample()` utility to compress raw 1-second metrics to reduce DB size.
  - Provided `prune()` utility to garbage collect activities older than configurable retention limits.
- **Robust ETL Pipeline (Extract, Transform, Load)**:
  - Developed `GarminExtractor` to pull bulk historical JSON data and binary `.FIT` / `.TCX` files.
  - Developed `GarminProcessor` featuring `fitdecode` logic to parse binary data directly into local DB time-series rows.
  - Upsert patterns (`session.merge`) for idempotency, ensuring zero duplicates during sync.
- **Native MCP (Model Context Protocol) Server**:
  - Exposes 8+ powerful MCP tools using `mcp.server.fastmcp`.
  - Tools include: `garmin_status`, `garmin_login`, `garmin_sync`, `get_daily_summary`, `get_sleep_analysis`, `get_hrv_trends`, `list_activities`, `get_activity_details`, `download_fit_file`.
  - Added safe `query_garmin_db` tool for autonomous agents to run read-only `SELECT` analytical queries.
- **FastAPI Web Dashboard**:
  - `uvicorn` based high-performance REST API serving metrics at `/api/v1/...`.
  - Single Page Application (SPA) static frontend built with Vanilla JS, HTML, and CSS.
  - **Modern Sporty UI**: Responsive dark/light mode, glassmorphism, animated pulse indicators, Garmin branding, and CSS Grid-based health cards.

### 🐛 Bug Fixes (Major 23+ Bug Audit Sweep)
- **Architecture**: Created missing `__init__.py` files across all 7 internal modules (`auth`, `core`, `db`, `etl`, `mcp`, `web`, `tests`) fixing `ModuleNotFoundError` during imports.
- **Database**:
  - Fixed `IntegrityError` by allowing `Activity.end_ts` to be nullable.
  - Added `elapsed_duration` and `elevation_gain` to Activity schema.
  - Added `UniqueConstraint` on daily records (`Sleep`, `HRV`, `Stress`, `BodyBattery`) to prevent duplicate row insertions on every ETL run.
  - Enforced `PRAGMA foreign_keys=ON` per-connection via SQLAlchemy event listener.
  - Fixed `prune()` function crashing on FK constraint violations by explicitly deleting child time-series rows first.
- **ETL Processor**:
  - Fixed multiple chained `.get()` `NoneType` crashes (`AttributeError`) when Garmin API returned `null` for `sleepScores` or `activityType`.
  - Expanded JSON processing to actually parse `STRESS`, `HRV`, and `HEART_RATE` (Body Battery) files instead of ignoring them.
  - Fixed `datetime.strptime` bug that crashed when parsing ISO 8601 timestamps containing the letter "T".
- **Authentication**:
  - Resolved `asyncio.run()` crash on Playwright fallback when executing within an already running event loop (e.g., inside FastAPI worker) by routing through `ThreadPoolExecutor`.
  - Improved security by setting `0600` permissions on stored `tokens.json`.
- **Web & UI**:
  - Fixed critical JS timezone bug (`toISOString()` forcing UTC), resolving issues where UTC+ timezones rendered "Today" as yesterday.
  - Fixed attribute mismatch bugs in `/summary` route where `average_stress_level` and `charged_value` resulted in silent null returns.
- **CLI & MCP**:
  - Fixed MCP STDIO handshake corruption by piping `click.echo` startup logs to `stderr` instead of `stdout`.
  - Fixed Port 8000 vs 6060 mismatches across configs.
  - Appended `GarminProcessor().process_ingest_directory()` inside sync commands so extracted data is actually inserted into the database.
- **Core Encoder**:
  - Fixed binary FIT encoder `data_size` header bug ensuring `.FIT` files generated for Weight Scales are valid.

### 🧪 Testing & Packaging
- Fixed 5 broken test files in `pytest` suite ensuring 100% pass rate.
- Moved `pyproject.toml` configurations into proper modern Python packaging format, dropping `requirements.txt` in favor of declarative `[project.dependencies]`.
- Updated `install.sh` to correctly trigger `pip install -e .` with full dependencies.
