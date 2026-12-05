"""Security hardening and resource optimization regression tests."""
import base64
import fcntl
import json
import os
import stat
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from garminsynapse.auth.tokens import TokenManager
from garminsynapse.db.manager import DatabaseManager
from garminsynapse.etl.processor import GarminProcessor
from garminsynapse.mcp.tools import export_activity_gpx, query_garmin_db
from garminsynapse.web.app import _is_trusted_client, app

client = TestClient(app)


def test_trusted_network_boundary():
    assert _is_trusted_client("127.0.0.1") is True
    assert _is_trusted_client("::1") is True
    assert _is_trusted_client("100.78.2.86") is True
    assert _is_trusted_client("fd7a:115c:a1e0::593a:256") is True
    assert _is_trusted_client("testclient") is True
    assert _is_trusted_client("192.168.1.50") is False
    assert _is_trusted_client("172.17.0.2") is False
    assert _is_trusted_client("8.8.8.8") is False
    assert _is_trusted_client("not-an-ip") is False


def test_security_headers_and_docs_disabled():
    res = client.get("/healthz")
    assert res.status_code == 200
    assert res.headers["x-content-type-options"] == "nosniff"
    assert res.headers["x-frame-options"] == "DENY"
    assert res.headers["referrer-policy"] == "no-referrer"
    assert "script-src 'self'" in res.headers["content-security-policy"]
    assert client.get("/docs").status_code == 404


def test_optional_dashboard_token_guard(monkeypatch):
    monkeypatch.setenv("GARMIN_DASHBOARD_TOKEN", "super-secret-token")
    res_no_tok = client.get("/api/v1/activities")
    assert res_no_tok.status_code == 401

    res_status = client.get("/api/v1/status")
    assert res_status.status_code == 200

    with patch("garminsynapse.web.routes.DualAuthManager") as MockAuth:
        MockAuth.return_value.get_active_tokens.return_value = None
        res_valid = client.get(
            "/api/v1/activities",
            headers={"Authorization": "Bearer super-secret-token"},
        )
        assert res_valid.status_code == 401
        assert res_valid.json()["error"] == "unauthenticated"


def test_csrf_protections_on_post():
    res_cross_site = client.post(
        "/api/v1/sync",
        headers={"Sec-Fetch-Site": "cross-site"},
    )
    assert res_cross_site.status_code == 403

    res_bad_origin = client.post(
        "/api/v1/auth/logout",
        headers={"Origin": "https://evil.example", "Host": "100.78.2.86:6060"},
    )
    assert res_bad_origin.status_code == 403

    res_form = client.post(
        "/api/v1/auth/logout",
        data={"foo": "bar"},
    )
    assert res_form.status_code == 415


def test_date_validation_prevents_path_traversal(monkeypatch):
    monkeypatch.setattr(
        "garminsynapse.auth.manager.DualAuthManager.get_active_tokens",
        lambda self, auto_refresh=True: {"access_token": "valid"},
    )
    res_traversal = client.get("/api/v1/readiness?date=../../etc/passwd")
    assert res_traversal.status_code == 400

    res_bad_summary = client.get("/api/v1/summary?start_date=not-a-date")
    assert res_bad_summary.status_code == 400


def test_credentials_fernet_encryption_permissions_and_migration(tmp_path):
    token_file = tmp_path / "tokens.json"
    mgr = TokenManager(token_file=token_file)
    mgr.save_credentials("runner@example.com", "MySecretPass!99")

    raw_text = mgr.cred_file.read_text(encoding="utf-8")
    assert "MySecretPass!99" not in raw_text
    assert base64.b64encode(b"MySecretPass!99").decode() not in raw_text
    parsed = json.loads(raw_text)
    assert parsed["enc"] == "fernet"
    assert stat.S_IMODE(os.stat(mgr.cred_file).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(mgr.key_file).st_mode) == 0o600

    # Legacy base64 file should transparently load and auto-migrate to Fernet
    legacy_mgr = TokenManager(token_file=tmp_path / "sub" / "tokens.json")
    legacy_mgr.cred_file.parent.mkdir(parents=True)
    legacy_b64 = base64.b64encode(b"LegacyPass123").decode()
    legacy_mgr.cred_file.write_text(json.dumps({"email": "old@example.com", "password": legacy_b64}))
    loaded = legacy_mgr.load_credentials()
    assert loaded == {"email": "old@example.com", "password": "LegacyPass123"}
    assert json.loads(legacy_mgr.cred_file.read_text())["enc"] == "fernet"


def test_token_lock_respects_timeout(tmp_path):
    mgr = TokenManager(token_file=tmp_path / "tokens.json")
    lock_path = tmp_path / "tokens.lock"
    lock_path.touch()
    fd = open(lock_path, "r+")
    fcntl.flock(fd.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        with pytest.raises(TimeoutError):
            with mgr.lock(timeout=0.1):
                pass
    finally:
        fcntl.flock(fd.fileno(), fcntl.LOCK_UN)
        fd.close()


def test_database_manager_singleton_engine(tmp_path):
    db_file = tmp_path / "singleton.db"
    db1 = DatabaseManager(db_path=db_file)
    db2 = DatabaseManager(db_path=db_file)
    assert db1.engine is db2.engine
    assert stat.S_IMODE(os.stat(db_file).st_mode) == 0o600


def test_incremental_ingest_skips_unchanged_files(tmp_path):
    db = DatabaseManager(db_path=tmp_path / "etl.db")
    ingest = tmp_path / "ingest"
    ingest.mkdir()
    stats = ingest / "2026-10-01_STATS.json"
    stats.write_text(json.dumps({"calendarDate": "2026-10-01", "totalSteps": 5000}))

    proc = GarminProcessor(db_manager=db)
    first_count = proc.process_ingest_directory(ingest_dir=ingest)
    assert first_count == 1

    # Second run with unmodified file should do 0 file parses
    second_count = proc.process_ingest_directory(ingest_dir=ingest)
    assert second_count == 0


def test_mcp_sql_readonly_and_gpx_path_guard(tmp_path, monkeypatch):
    db_file = tmp_path / "mcp_ro.db"
    db = DatabaseManager(db_path=db_file)
    monkeypatch.setattr("garminsynapse.mcp.tools.DatabaseManager", lambda: db)

    assert "rejected" in query_garmin_db("SELECT 1; DROP TABLE user;")[0]["error"].lower()
    assert "only select" in query_garmin_db("DELETE FROM activity")[0]["error"].lower()
    assert "rejected" in query_garmin_db("WITH x AS (SELECT 1) INSERT INTO user VALUES (1, 'a', NULL, '2026-01-01')")[0]["error"].lower()
    assert query_garmin_db("SELECT 1 AS ok") == [{"ok": 1}]

    sample_gpx = b'<?xml version="1.0"?><gpx><trk><trkseg><trkpt lat="0" lon="0"/></trkseg></trk></gpx>'
    monkeypatch.setattr("garminsynapse.core.api.GarminAPI.download_activity_gpx", lambda self, aid: sample_gpx)
    blocked = export_activity_gpx(12345, output_dir="/etc")
    assert blocked["status"] == "error"
    assert "output_dir" in blocked["message"]
