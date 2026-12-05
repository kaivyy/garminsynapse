import os
import hmac
import asyncio
import logging
import ipaddress
from urllib.parse import urlparse
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, Response
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware
from .routes import router

logger = logging.getLogger(__name__)

_TAILSCALE_IPV4_NET = ipaddress.ip_network("100.64.0.0/10")
_TAILSCALE_IPV6_NET = ipaddress.ip_network("fd7a:115c:a1e0::/48")
_CSP_POLICY = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com; "
    "img-src 'self' data:; "
    "connect-src 'self'; "
    "frame-ancestors 'none'; "
    "base-uri 'self'; "
    "form-action 'self'"
)


def _is_trusted_client(host: str | None) -> bool:
    """Allow loopback, Tailscale CGNAT/ULA peers, and FastAPI TestClient."""
    if os.environ.get("GARMIN_TRUST_ALL_HOSTS") == "1":
        return True
    if not host or host in ("testclient", "localhost"):
        return True
    raw_ip = host.split("%", 1)[0]
    try:
        addr = ipaddress.ip_address(raw_ip)
    except ValueError:
        return False
    if addr.is_loopback:
        return True
    if addr.version == 4:
        return addr in _TAILSCALE_IPV4_NET
    return addr in _TAILSCALE_IPV6_NET


async def _proactive_token_refresher():
    """Background task to proactively refresh Garmin tokens before expiry (0ms user latency)."""
    from garminsynapse.auth.manager import DualAuthManager
    while True:
        try:
            await asyncio.sleep(1800)  # Check every 30 minutes
            auth_mgr = DualAuthManager()
            auth_mgr.get_active_tokens(auto_refresh=True)
        except asyncio.CancelledError:
            break
        except Exception as e:
            logger.debug(f"Proactive token refresh warning: {e}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    refresh_task = asyncio.create_task(_proactive_token_refresher())
    yield
    refresh_task.cancel()


class SecurityAndStaticMiddleware(BaseHTTPMiddleware):
    """Enforce trusted-network boundaries, optional Bearer auth, CSRF protection, and security headers."""

    async def dispatch(self, request: Request, call_next):
        client_host = request.client.host if request.client else None
        if not _is_trusted_client(client_host):
            return JSONResponse(
                {"error": "forbidden", "message": "Access restricted to localhost and Tailscale peers."},
                status_code=403,
            )

        required_token = os.environ.get("GARMIN_DASHBOARD_TOKEN")
        if required_token and request.url.path.startswith("/api/v1") and request.url.path != "/api/v1/status":
            auth_header = request.headers.get("authorization", "")
            bearer = auth_header[7:].strip() if auth_header.lower().startswith("bearer ") else ""
            cookie_tok = request.cookies.get("gs_token", "")
            provided = bearer or cookie_tok
            if not provided or not hmac.compare_digest(provided, required_token):
                return JSONResponse({"error": "unauthorized"}, status_code=401)

        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            req_host = request.headers.get("host", "")
            origin = request.headers.get("origin")
            referer = request.headers.get("referer")
            sec_fetch_site = request.headers.get("sec-fetch-site")
            content_type = request.headers.get("content-type", "").lower()

            if sec_fetch_site and sec_fetch_site not in ("same-origin", "none"):
                return JSONResponse({"error": "csrf_rejected"}, status_code=403)
            if origin:
                if urlparse(origin).netloc != req_host or not request.headers.get("x-requested-with"):
                    return JSONResponse({"error": "csrf_rejected"}, status_code=403)
            elif referer and urlparse(referer).netloc != req_host:
                return JSONResponse({"error": "csrf_rejected"}, status_code=403)
            if content_type.startswith(("application/x-www-form-urlencoded", "multipart/form-data", "text/plain")):
                return JSONResponse({"error": "unsupported_media_type"}, status_code=415)

        response: Response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "geolocation=(), camera=(), microphone=()"
        response.headers["Content-Security-Policy"] = _CSP_POLICY

        if request.url.path.startswith(("/css", "/js", "/static")) or request.url.path == "/" or request.url.path.endswith(".html"):
            # Allow conditional ETag revalidation (304 Not Modified) instead of no-store
            response.headers["Cache-Control"] = "no-cache, must-revalidate"
        return response


_enable_docs = os.environ.get("GARMIN_ENABLE_DOCS") == "1"
app = FastAPI(
    title="Garmin Synapse",
    lifespan=lifespan,
    docs_url="/docs" if _enable_docs else None,
    redoc_url="/redoc" if _enable_docs else None,
    openapi_url="/openapi.json" if _enable_docs else None,
)
app.add_middleware(GZipMiddleware, minimum_size=500)
app.add_middleware(SecurityAndStaticMiddleware)

@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.get("/api/status")
def get_system_status():
    from datetime import datetime, timezone
    from sqlalchemy import text
    from garminsynapse.auth.manager import DualAuthManager
    from garminsynapse.core.throttler import Throttler
    from garminsynapse.db.manager import DatabaseManager

    db_status = "unknown"
    db_size_bytes = 0
    wal_mode = False
    try:
        db_mgr = DatabaseManager()
        if db_mgr.db_path.exists():
            db_size_bytes = db_mgr.db_path.stat().st_size
        with db_mgr.engine.connect() as conn:
            mode = conn.execute(text("PRAGMA journal_mode;")).scalar()
            wal_mode = (str(mode).lower() == "wal")
            db_status = "connected"
    except Exception as e:
        logger.error(f"Status DB check failed: {e}")
        db_status = "error"

    auth_status = {
        "authenticated": False,
        "token_valid": False,
        "rate_limited": Throttler.is_rate_limited(),
        "cooldown_remaining_sec": Throttler.get_remaining_cooldown(),
    }
    try:
        auth_mgr = DualAuthManager()
        tokens = auth_mgr.token_manager.load_tokens()
        if tokens:
            auth_status["authenticated"] = True
            auth_status["token_valid"] = not auth_mgr.token_manager.is_token_expired(tokens)
            auth_status["expires_at"] = tokens.get("expires_at")
    except Exception as e:
        logger.error(f"Status auth check failed: {e}")
        auth_status["error"] = "status_check_failed"

    healthy = (db_status == "connected") and not Throttler.is_rate_limited()
    return {
        "status": "healthy" if healthy else "degraded",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "database": {
            "status": db_status,
            "size_bytes": db_size_bytes,
            "wal_mode": wal_mode,
        },
        "auth": auth_status,
    }


app.include_router(router, prefix="/api/v1")

static_dir = os.path.join(os.path.dirname(__file__), "static")
if os.path.exists(static_dir):
    app.mount("/", StaticFiles(directory=static_dir, html=True), name="static")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=6060)
