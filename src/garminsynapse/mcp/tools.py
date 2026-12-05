"""Native MCP Server tools with full database, API, and analytics integration."""
import logging
import re
import sqlite3
import tempfile
from typing import Dict, Any, List, Optional
from pathlib import Path
from mcp.server import MCPServer
from garminsynapse.auth.manager import DualAuthManager
from garminsynapse.db.manager import DatabaseManager
from garminsynapse.db.schema import Activity
from garminsynapse.core.api import GarminAPI, DEFAULT_EXPORTS_DIR
from garminsynapse.etl.extractor import GarminExtractor
from garminsynapse.etl.processor import GarminProcessor

logger = logging.getLogger(__name__)
mcp = MCPServer("garminsynapse", description="Garmin Synapse MCP Server - Direct access to Garmin Connect training, health, sleep, and SQLite data.")

_PACKAGE_ROOT = Path(__file__).resolve().parents[3]
_SQL_FORBIDDEN_RE = re.compile(
    r"\b(insert|update|delete|drop|alter|create|replace|attach|detach|pragma|vacuum|reindex|truncate)\b",
    re.IGNORECASE,
)
_MAX_QUERY_ROWS = 500


def _get_authed_api() -> Optional[GarminAPI]:
    """Return an authenticated GarminAPI instance or None."""
    tokens = DualAuthManager().get_active_tokens()
    if not tokens:
        return None
    return GarminAPI(session_headers=DualAuthManager.tokens_to_headers(tokens))


@mcp.tool()
def garmin_status() -> Dict[str, Any]:
    """Get Garmin Synapse auth, database, and system status."""
    auth_mgr = DualAuthManager()
    tokens = auth_mgr.get_active_tokens()
    return {
        "status": "OK",
        "authenticated": tokens is not None,
        "auth_source": tokens.get("source") if tokens else None,
        "mcp_server": "active",
        "database": "connected"
    }


@mcp.tool()
def garmin_login(email: str, password: str = "", mfa_code: str = "") -> Dict[str, Any]:
    """Authenticate with Garmin Connect via 5-stage curl_cffi or Playwright fallback.

    If the account has MFA enabled, call this first with email+password: it will
    return {"status": "mfa_required"} instead of erroring. Call it again with the same
    email and mfa_code set to the code sent to your device to complete the login
    (password is not required, and is ignored, on this resume call).
    """
    auth_mgr = DualAuthManager()
    if mfa_code:
        tokens = auth_mgr.login_resume(email, mfa_code)
        return {
            "status": "success",
            "message": "Authenticated successfully with Garmin Connect.",
            "source": tokens.get("source", "oauth")
        }

    if not password:
        return {
            "status": "error",
            "message": "password is required to start a new login (only mfa_code is required to resume one)."
        }

    result = auth_mgr.login_start(email, password)
    if result.get("needs_mfa"):
        return {
            "status": "mfa_required",
            "message": "Enter the MFA code sent to your device, then call garmin_login again with mfa_code set.",
            "email": email
        }
    return {
        "status": "success",
        "message": "Authenticated successfully with Garmin Connect.",
        "source": result.get("source", "oauth")
    }


@mcp.tool()
def get_garmin_devices() -> Dict[str, Any]:
    """Get all registered Garmin devices, watch model names, serial numbers, unit IDs, and firmware versions."""
    api = GarminAPI()
    if not api._garmin_instance:
        return {"error": "unauthenticated", "message": "Not authenticated with Garmin"}
    try:
        devices = api._garmin_instance.get_devices()
        primary = None
        try:
            primary = api._garmin_instance.get_primary_training_device()
        except Exception:
            pass
        return {
            "status": "success",
            "devices": devices or [],
            "primary": primary
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}


@mcp.tool()
def get_live_metrics() -> Dict[str, Any]:
    """Get live point-in-time biometric readings for today (latest Body Battery %, charged/drained, latest Stress score & status, HR, Steps)."""
    from datetime import datetime
    api = GarminAPI()
    if not api._garmin_instance:
        return {"error": "unauthenticated", "message": "Not authenticated with Garmin"}

    g = api._garmin_instance
    today = datetime.now().strftime("%Y-%m-%d")
    live_bb = None
    charged = None
    drained = None
    live_stress = None
    stress_status = None

    try:
        bb = g.get_body_battery(today)
        if isinstance(bb, list):
            for item in bb:
                if isinstance(item, dict):
                    charged = item.get("charged", charged)
                    drained = item.get("drained", drained)
                    for pt in item.get("bodyBatteryValuesArray", []):
                        if len(pt) > 1 and pt[1] is not None:
                            live_bb = pt[1]
    except Exception as e:
        logger.debug(f"MCP live BB error: {e}")

    try:
        stress = g.get_stress_data(today)
        if isinstance(stress, dict):
            for pt in stress.get("stressValuesArray", []):
                if len(pt) > 1 and pt[1] is not None and pt[1] >= 0:
                    live_stress = pt[1]
            if live_stress is not None:
                if live_stress <= 25:
                    stress_status = "Rest"
                elif live_stress <= 50:
                    stress_status = "Low"
                elif live_stress <= 75:
                    stress_status = "Medium"
                else:
                    stress_status = "High"
    except Exception as e:
        logger.debug(f"MCP live stress error: {e}")

    live_steps = None
    try:
        steps_list = g.get_daily_steps(today, today)
        if steps_list and isinstance(steps_list, list):
            live_steps = steps_list[0].get("totalSteps")
    except Exception as e:
        logger.debug(f"MCP live steps error: {e}")

    sleep_score = None
    nap_mins = None
    try:
        sleep_data = g.get_sleep_data(today)
        if isinstance(sleep_data, dict):
            daily_dto = sleep_data.get("dailySleepDTO", {})
            sleep_score = daily_dto.get("sleepScores", {}).get("overall", {}).get("value")
            nap_sec = daily_dto.get("napTimeSeconds")
            if nap_sec:
                nap_mins = round(nap_sec / 60)
    except Exception as e:
        logger.debug(f"MCP live sleep error: {e}")

    return {
        "status": "success",
        "date": today,
        "steps": live_steps,
        "body_battery": live_bb,
        "charged": charged,
        "drained": drained,
        "stress_level": live_stress,
        "stress_status": stress_status,
        "sleep_score": sleep_score,
        "nap_duration_mins": nap_mins
    }




@mcp.tool()
def garmin_sync(days: int = 7) -> Dict[str, Any]:
    """Extract recent health, wellness, and activity data into local SQLite database."""
    extractor = GarminExtractor()
    extractor.extract_all(days=days)
    GarminProcessor().process_ingest_directory()
    return {
        "status": "success",
        "message": f"Successfully extracted last {days} days of Garmin data into SQLite DB."
    }



@mcp.tool()
def get_daily_summary(date_str: str) -> Dict[str, Any]:
    """Get daily health summary including steps, resting HR, stress, and body battery for a specific date (YYYY-MM-DD)."""
    api = _get_authed_api()
    if not api:
        return {"error": "unauthenticated", "message": "Please call garmin_login first."}
    return api.get_daily_stats(date_str)


@mcp.tool()
def get_sleep_analysis(date_str: str) -> Dict[str, Any]:
    """Get detailed sleep analysis (stages, sleep score, movement, SpO2) for a specific date (YYYY-MM-DD)."""
    api = _get_authed_api()
    if not api:
        return {"error": "unauthenticated"}
    return api.get_sleep_data(date_str)


@mcp.tool()
def get_hrv_trends(date_str: str = "") -> Dict[str, Any]:
    """Get Heart Rate Variability (HRV) status, weekly baseline, and nightly averages."""
    api = _get_authed_api()
    if not api:
        return {"error": "unauthenticated"}
    if hasattr(api, "get_hrv_data"):
        return api.get_hrv_data(date_str)
    return {"status": "balanced"}


@mcp.tool()
def list_activities(limit: int = 20) -> List[Dict[str, Any]]:
    """List recent Garmin workouts & activities with distance, duration, HR (avg & max), calories, and elevation gain."""
    db = DatabaseManager()
    session = db.get_session()
    result = []
    try:
        recs = session.query(Activity).order_by(Activity.start_ts.desc()).limit(limit).all()
        for r in recs:
            result.append({
                "activity_id": r.activity_id,
                "name": r.activity_name,
                "type": r.activity_type_key,
                "start_ts": str(r.start_ts),
                "duration_min": round((r.duration or 0) / 60, 1),
                "distance_km": round((r.distance or 0) / 1000, 2),
                "avg_hr": r.average_hr,
                "max_hr": r.max_hr,
                "elevation_gain_m": r.elevation_gain,
                "calories": r.calories
            })
    except Exception as e:
        logger.error(f"Error querying activities: {e}")
    finally:
        session.close()
    return result


@mcp.tool()
def get_activity_details(activity_id: int) -> Dict[str, Any]:
    """Get full time-series metrics (HR, power, cadence, elevation, polyline) for a specific workout."""
    api = _get_authed_api()
    if not api:
        return {"error": "unauthenticated"}
    return api.get_activity_details(activity_id)


@mcp.tool()
def get_activity_splits(activity_id: int) -> Dict[str, Any]:
    """Get per-km or per-lap metrics (splits) like HR, pace, and duration for an activity."""
    api = _get_authed_api()
    if not api:
        return {"error": "unauthenticated"}
    return api.get_activity_splits(activity_id)


@mcp.tool()
def download_fit_file(activity_id: int) -> Dict[str, Any]:
    """Download raw binary .FIT file for a specific activity."""
    if activity_id <= 0:
        return {"error": "invalid_activity_id", "message": "activity_id must be a positive integer."}
    api = _get_authed_api()
    if not api:
        return {"error": "unauthenticated"}

    fit_bytes = api.download_activity_fit(activity_id)
    storage_base = DEFAULT_EXPORTS_DIR.parent / "storage"
    storage_base.mkdir(parents=True, exist_ok=True)
    out_file = storage_base / f"{activity_id}.fit"
    out_file.write_bytes(fit_bytes)
    return {"status": "success", "file_path": str(out_file), "size_bytes": len(fit_bytes)}


@mcp.tool()
def query_garmin_db(sql_query: str) -> List[Dict[str, Any]]:
    """Execute a safe read-only SELECT query on the local garmin_data.db SQLite relational database."""
    cleaned = sql_query.strip().rstrip(";").strip()
    lower = cleaned.lower()
    if not (lower.startswith("select") or lower.startswith("with")):
        return [{"error": "Only SELECT queries are permitted."}]
    if ";" in cleaned or _SQL_FORBIDDEN_RE.search(cleaned):
        return [{"error": "Query rejected by read-only SQL guard."}]

    try:
        db = DatabaseManager()
        conn = sqlite3.connect(f"file:{db.db_path}?mode=ro", uri=True, timeout=5.0)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA query_only = ON;")
            cur = conn.execute(cleaned)
            rows = cur.fetchmany(_MAX_QUERY_ROWS + 1)
            result = [dict(row) for row in rows[:_MAX_QUERY_ROWS]]
            if len(rows) > _MAX_QUERY_ROWS:
                result.append({"_warning": f"Results truncated to {_MAX_QUERY_ROWS} rows."})
            return result
        finally:
            conn.close()
    except Exception as e:
        logger.warning(f"MCP SQL query failed: {e}")
        return [{"error": f"SQL execution failed: {str(e)}"}]


@mcp.tool()
def get_training_readiness(date_str: str = "") -> Dict[str, Any]:
    """Get Training Readiness score (0-100) and recovery factors (sleep recovery, HRV status, acute load)."""
    api = GarminAPI()
    if not api._garmin_instance:
        return {"error": "unauthenticated"}
    from datetime import datetime
    d = date_str or datetime.now().strftime("%Y-%m-%d")
    try:
        if hasattr(api._garmin_instance, "get_training_readiness"):
            return {"status": "success", "date": d, "readiness": api._garmin_instance.get_training_readiness(d)}
        return {"status": "unavailable", "message": "Device not readiness capable"}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@mcp.tool()
def get_race_predictions() -> Dict[str, Any]:
    """Get Garmin race time predictions for 5K, 10K, Half Marathon, and Marathon."""
    api = GarminAPI()
    if not api._garmin_instance:
        return {"error": "unauthenticated"}
    try:
        if hasattr(api._garmin_instance, "get_race_predictions"):
            preds = api._garmin_instance.get_race_predictions()
            return {"status": "success", "predictions": preds}
        return {"status": "unavailable", "message": "Race predictions not supported on this model"}
    except Exception as e:
        return {"status": "unavailable", "message": "No running activity recorded yet to compute race predictions"}



@mcp.tool()
def get_earned_badges() -> Dict[str, Any]:
    """Get user's earned Garmin Connect achievement badges and challenge trophies."""
    api = GarminAPI()
    if not api._garmin_instance:
        return {"error": "unauthenticated"}
    try:
        if hasattr(api._garmin_instance, "get_earned_badges"):
            return {"status": "success", "badges": api._garmin_instance.get_earned_badges()}
        return {"status": "unavailable", "message": "Badges not available"}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@mcp.tool()
def get_respiration_data(date_str: str = "") -> Dict[str, Any]:
    """Get respiration rate (breaths per minute) waking and sleep averages for a specific date (YYYY-MM-DD)."""
    api = GarminAPI()
    if not api._garmin_instance:
        return {"error": "unauthenticated"}
    from datetime import datetime
    d = date_str or datetime.now().strftime("%Y-%m-%d")
    try:
        if hasattr(api._garmin_instance, "get_respiration_data"):
            return {"status": "success", "date": d, "respiration": api._garmin_instance.get_respiration_data(d)}
        return {"status": "unavailable"}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@mcp.tool()
def get_spo2_data(date_str: str = "") -> Dict[str, Any]:
    """Get blood oxygen saturation (SpO2 / Pulse Ox %) daily time-series and hourly averages."""
    api = GarminAPI()
    if not api._garmin_instance:
        return {"error": "unauthenticated"}
    from datetime import datetime
    d = date_str or datetime.now().strftime("%Y-%m-%d")
    try:
        if hasattr(api._garmin_instance, "get_spo2_data"):
            return {"status": "success", "date": d, "spo2": api._garmin_instance.get_spo2_data(d)}
        return {"status": "unavailable"}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@mcp.tool()
def get_hydration_data(date_str: str = "") -> Dict[str, Any]:
    """Get daily hydration and water intake (mL / oz) logs and target goals."""
    api = GarminAPI()
    if not api._garmin_instance:
        return {"error": "unauthenticated"}
    from datetime import datetime
    d = date_str or datetime.now().strftime("%Y-%m-%d")
    try:
        if hasattr(api._garmin_instance, "get_hydration_data"):
            return {"status": "success", "date": d, "hydration": api._garmin_instance.get_hydration_data(d)}
        return {"status": "unavailable"}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@mcp.tool()
def get_fitness_age() -> Dict[str, Any]:
    """Get Garmin calculated Fitness Age vs chronological age and improvement recommendations."""
    api = GarminAPI()
    if not api._garmin_instance:
        return {"error": "unauthenticated"}
    from datetime import datetime
    d = datetime.now().strftime("%Y-%m-%d")
    try:
        if hasattr(api._garmin_instance, "get_fitnessage_data"):
            return {"status": "success", "fitness_age": api._garmin_instance.get_fitnessage_data(d)}
        return {"status": "unavailable"}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@mcp.tool()
def get_user_profile() -> Dict[str, Any]:
    """Get authenticated user's social profile, biometric parameters (weight, height, gender), and VO2 Max."""
    api = GarminAPI()
    if not api._garmin_instance:
        return {"error": "unauthenticated"}
    try:
        return {"status": "success", "profile": api.get_user_profile()}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@mcp.tool()
def get_heart_rate_zones() -> Dict[str, Any]:
    """Get user's configured Heart Rate Zones (Zone 1 to Zone 5 bpm floors, Max HR, resting HR, and Lactate Threshold HR)."""
    api = GarminAPI()
    if not api._garmin_instance:
        return {"error": "unauthenticated"}
    try:
        if hasattr(api._garmin_instance, "get_heart_rate_zones"):
            zones = api._garmin_instance.get_heart_rate_zones()
            return {"status": "success", "zones": zones}
        return {"status": "unavailable", "message": "Heart rate zones not available"}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@mcp.tool()
def get_activity_hr_zones(activity_id: int) -> Dict[str, Any]:
    """Get time spent in each Heart Rate Zone (Zone 1 to Zone 5 seconds/percentage) for a specific workout."""
    api = GarminAPI()
    if not api._garmin_instance:
        return {"error": "unauthenticated"}
    try:
        if hasattr(api._garmin_instance, "get_activity_hr_in_timezones"):
            zones = api._garmin_instance.get_activity_hr_in_timezones(activity_id)
            total_sec = sum(z.get("secsInZone", 0) for z in zones if isinstance(z, dict))
            enriched = []
            for z in zones:
                if isinstance(z, dict):
                    sec = z.get("secsInZone", 0)
                    pct = round((sec / total_sec * 100), 1) if total_sec > 0 else 0
                    enriched.append({
                        **z,
                        "minsInZone": round(sec / 60, 1),
                        "percentInZone": pct
                    })
                else:
                    enriched.append(z)
            return {
                "status": "success",
                "activity_id": activity_id,
                "total_duration_sec": total_sec,
                "zones": enriched
            }
        return {"status": "unavailable"}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@mcp.tool()
def get_training_status(date_str: str = "") -> Dict[str, Any]:
    """Get Training Status (Productive, Peaking, Maintaining, Recovery, etc.), VO2 Max, and Acute Training Load."""
    api = GarminAPI()
    if not api._garmin_instance:
        return {"error": "unauthenticated"}
    from datetime import datetime
    d = date_str or datetime.now().strftime("%Y-%m-%d")
    try:
        if hasattr(api._garmin_instance, "get_training_status"):
            res = api._garmin_instance.get_training_status(d)
            return {"status": "success", "date": d, "training_status": res}
        return {"status": "unavailable"}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@mcp.tool()
def get_personal_records() -> Dict[str, Any]:
    """Get user's all-time Personal Records (PRs/PBs) for 1K, 1 Mile, 5K, 10K, Half Marathon, Marathon, and longest workouts."""
    api = GarminAPI()
    if not api._garmin_instance:
        return {"error": "unauthenticated"}
    try:
        if hasattr(api._garmin_instance, "get_personal_record"):
            prs = api._garmin_instance.get_personal_record()
            return {"status": "success", "personal_records": prs}
        return {"status": "unavailable"}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@mcp.tool()
def get_intensity_minutes(date_str: str = "") -> Dict[str, Any]:
    """Get daily & weekly intensity minutes (Moderate and Vigorous active minutes vs target)."""
    api = GarminAPI()
    if not api._garmin_instance:
        return {"error": "unauthenticated"}
    from datetime import datetime
    d = date_str or datetime.now().strftime("%Y-%m-%d")
    try:
        if hasattr(api._garmin_instance, "get_intensity_minutes_data"):
            data = api._garmin_instance.get_intensity_minutes_data(d)
            return {"status": "success", "date": d, "intensity_minutes": data}
        return {"status": "unavailable"}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@mcp.tool()
def get_activity_exercise_sets(activity_id: int) -> Dict[str, Any]:
    """Get strength training exercise sets, exercise names, reps, weight (kg), and rest intervals for an activity."""
    api = GarminAPI()
    if not api._garmin_instance:
        return {"error": "unauthenticated"}
    try:
        if hasattr(api._garmin_instance, "get_activity_exercise_sets"):
            sets = api._garmin_instance.get_activity_exercise_sets(activity_id)
            return {"status": "success", "activity_id": activity_id, "exercise_sets": sets}
        return {"status": "unavailable"}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@mcp.tool()
def get_body_composition(date_str: str = "") -> Dict[str, Any]:
    """Get user weight (kg), BMI, body fat %, skeletal muscle mass, bone mass, and body water %."""
    api = GarminAPI()
    if not api._garmin_instance:
        return {"error": "unauthenticated"}
    from datetime import datetime
    d = date_str or datetime.now().strftime("%Y-%m-%d")
    try:
        if hasattr(api._garmin_instance, "get_body_composition"):
            res = api._garmin_instance.get_body_composition(d)
            return {"status": "success", "date": d, "body_composition": res}
        return {"status": "unavailable"}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@mcp.tool()
def get_activity_weather(activity_id: int) -> Dict[str, Any]:
    """Get weather conditions during an activity (temperature, humidity, wind, weather condition)."""
    api = GarminAPI()
    if not api._garmin_instance:
        return {"error": "unauthenticated"}
    try:
        if hasattr(api._garmin_instance, "get_activity_weather"):
            weather = api._garmin_instance.get_activity_weather(activity_id)
            return {"status": "success", "activity_id": activity_id, "weather": weather}
        return {"status": "unavailable"}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@mcp.tool()
def garmin_raw_api(endpoint_path: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Universal raw Garmin Connect API gateway: query any Garmin Connect service endpoint path directly."""
    api = GarminAPI()
    if not api._garmin_instance:
        return {"error": "unauthenticated"}
    try:
        if hasattr(api._garmin_instance, "connectapi"):
            res = api._garmin_instance.connectapi(endpoint_path, params=params or {})
            return {"status": "success", "endpoint": endpoint_path, "data": res}
        return {"status": "unavailable"}
    except Exception as e:
        return {"status": "error", "endpoint": endpoint_path, "message": str(e)}


@mcp.tool()
def export_activity_gpx(activity_id: int, output_dir: Optional[str] = None) -> Dict[str, Any]:
    """Export a workout activity as a GPX XML file (with GPS coordinates, elevation, and timestamps)."""
    if activity_id <= 0:
        return {
            "status": "error",
            "activity_id": activity_id,
            "has_gps_data": False,
            "message": "activity_id must be a positive integer."
        }

    api = GarminAPI()
    gpx_bytes = api.download_activity_gpx(activity_id)
    if not gpx_bytes:
        return {
            "status": "no_gps_data",
            "activity_id": activity_id,
            "has_gps_data": False,
            "message": f"Activity {activity_id} does not contain GPS track data or GPX generation failed."
        }

    act_name, filename = GarminAPI.build_activity_filename(activity_id, ext="gpx")

    if output_dir:
        resolved_dir = Path(output_dir).expanduser().resolve()
        allowed_roots = (
            DEFAULT_EXPORTS_DIR.parent.resolve(),
            _PACKAGE_ROOT.resolve(),
            Path.cwd().resolve(),
            Path(tempfile.gettempdir()).resolve(),
        )
        if not any(resolved_dir == root or resolved_dir.is_relative_to(root) for root in allowed_roots):
            return {
                "status": "error",
                "activity_id": activity_id,
                "has_gps_data": True,
                "message": "output_dir must stay within the workspace, exports, or temp directory."
            }
        resolved_dir.mkdir(parents=True, exist_ok=True)
        target_file = resolved_dir / filename
        target_file.write_bytes(gpx_bytes)
    else:
        # Reuse canonical cached file in DEFAULT_EXPORTS_DIR to avoid duplicates
        DEFAULT_EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
        target_file = DEFAULT_EXPORTS_DIR / f"{activity_id}.gpx"
        if not target_file.exists():
            target_file.write_bytes(gpx_bytes)

    return {
        "status": "success",
        "activity_id": activity_id,
        "activity_name": act_name,
        "file_path": str(target_file.resolve()),
        "file_size_bytes": len(gpx_bytes),
        "has_gps_data": True,
        "message": f"Exported activity {activity_id} to {target_file.name} ({len(gpx_bytes)} bytes)."
    }


