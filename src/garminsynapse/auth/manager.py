"""Dual Auth Manager combining curl_cffi primary and optional Playwright fallback."""
import logging
import os
import threading
from typing import Optional, Dict, Any
from garminsynapse.auth.tokens import TokenManager
from garminsynapse.auth.cffi_strategy import CffiStrategy

logger = logging.getLogger(__name__)

# Module-level lock to prevent concurrent redundant logins / rate limits
_login_lock = threading.Lock()


class DualAuthManager:
    """Orchestrates fast curl_cffi login with automatic optional Playwright fallback."""

    def __init__(self, token_manager: Optional[TokenManager] = None):
        self.token_manager = token_manager or TokenManager()
        self.cffi_auth = CffiStrategy()
        self._playwright_auth = None

    @staticmethod
    def tokens_to_headers(tokens: Optional[Dict[str, Any]]) -> Dict[str, str]:
        """Extract HTTP auth headers dict from a token payload."""
        if not tokens:
            return {}
        headers = dict(tokens.get("headers") or {})
        if not headers:
            if "access_token" in tokens:
                headers["Authorization"] = f"Bearer {tokens['access_token']}"
            elif "cookies" in tokens:
                headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in tokens["cookies"].items())
        return headers

    def _maybe_save_credentials(self, email: str, password: Optional[str]) -> None:
        if password and os.environ.get("GARMIN_DISABLE_PASSWORD_CACHE", "").lower() not in ("1", "true", "yes"):
            self.token_manager.save_credentials(email, password)

    def _run_playwright_fallback(self, email: str, password: str) -> Optional[Dict[str, Any]]:
        """Lazily run Playwright browser login if installed."""
        import asyncio
        try:
            if self._playwright_auth is None:
                from garminsynapse.auth.playwright_strategy import PlaywrightAuthStrategy
                self._playwright_auth = PlaywrightAuthStrategy()
        except ImportError:
            logger.warning("Playwright not installed; skipping browser fallback.")
            return None

        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None

        if loop and loop.is_running():
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                return pool.submit(asyncio.run, self._playwright_auth.login_with_browser(email, password)).result()
        return asyncio.run(self._playwright_auth.login_with_browser(email, password))

    def login(self, email: str, password: str, prompt_mfa=None) -> Dict[str, Any]:
        """Attempt primary curl_cffi 5-stage login, falling back to Playwright if 429'd."""
        logger.info("Attempting primary 5-stage curl_cffi login...")
        try:
            tokens = self.cffi_auth.login(email, password, prompt_mfa=prompt_mfa)
            if tokens:
                self.token_manager.save_tokens(tokens)
                self._maybe_save_credentials(email, password)
                return tokens
        except Exception as e:
            logger.warning(f"Primary curl_cffi login failed: {e}. Falling back to Playwright...")

        tokens = self._run_playwright_fallback(email, password)
        if tokens:
            self.token_manager.save_tokens(tokens)
            self._maybe_save_credentials(email, password)
            return tokens

        raise RuntimeError("Authentication failed with all strategies (curl_cffi & Playwright).")

    def login_start(self, email: str, password: str) -> Dict[str, Any]:
        """Begin a non-blocking login. Returns {'needs_mfa': True, 'email': ...} when Garmin
        requires an MFA code (call login_resume() with the code to finish), otherwise returns
        full tokens (already persisted)."""
        logger.info("Attempting primary 5-stage curl_cffi login (MFA-aware)...")
        try:
            result = self.cffi_auth.login_start(email, password)
        except Exception as e:
            logger.warning(f"Primary curl_cffi login failed: {e}. Falling back to Playwright...")
            result = None

        if result is not None:
            if result.get("needs_mfa"):
                return result
            self.token_manager.save_tokens(result)
            self._maybe_save_credentials(email, password)
            return result

        tokens = self._run_playwright_fallback(email, password)
        if tokens:
            self.token_manager.save_tokens(tokens)
            self._maybe_save_credentials(email, password)
            return tokens

        raise RuntimeError("Authentication failed with all strategies (curl_cffi & Playwright).")

    def login_resume(self, email: str, mfa_code: str) -> Dict[str, Any]:
        """Complete a login previously paused by login_start() using the MFA code."""
        tokens = self.cffi_auth.login_resume(email, mfa_code)
        password = tokens.pop("_password", None)
        self.token_manager.save_tokens(tokens)
        self._maybe_save_credentials(email, password)
        return tokens

    def fast_refresh(self) -> Optional[Dict[str, Any]]:
        """Fast OAuth token refresh via diauth.garmin.com without browser SSO simulation (~300ms)."""
        with _login_lock, self.token_manager.lock():
            tokens = self.token_manager.load_tokens()
            if not tokens or not tokens.get("client_state"):
                return None
            try:
                import garminconnect
                g = garminconnect.Garmin()
                g.client.loads(tokens["client_state"])
                if not getattr(g.client, "di_refresh_token", None):
                    return None
                logger.info("Performing fast OAuth DI token refresh (~300ms)...")
                g.client._refresh_di_token()
                new_dump = g.client.dumps()
                headers = g.client.get_api_headers() if hasattr(g.client, "get_api_headers") else {}
                tokens["client_state"] = new_dump
                tokens["headers"] = headers
                self.token_manager.save_tokens(tokens)
                logger.info("Fast OAuth token refresh succeeded (~300ms).")
                return tokens
            except Exception as e:
                logger.warning(f"Fast OAuth token refresh failed: {e}")
                return None

    def get_active_tokens(self, auto_refresh: bool = True) -> Optional[Dict[str, Any]]:
        """Load active tokens from disk, auto-refreshing if expired via fast OAuth (<500ms) or auto-login."""
        tokens = self.token_manager.load_tokens()
        if tokens and not self.token_manager.is_token_expired(tokens):
            return tokens

        if auto_refresh:
            # 1. Tier 1: Try ultra-fast direct OAuth refresh (~300ms)
            refreshed = self.fast_refresh()
            if refreshed and not self.token_manager.is_token_expired(refreshed):
                return refreshed

            # 2. Tier 2: Fallback to full auto-login with saved credentials if OAuth refresh failed
            if self.token_manager.has_credentials():
                logger.info("Tokens missing or expired, attempting auto-login fallback...")
                new_tokens = self.auto_login()
                if new_tokens:
                    return new_tokens

        return tokens

    def auto_login(self, force: bool = False) -> Optional[Dict[str, Any]]:
        """Attempt to automatically log in using saved credentials with process deduplication."""
        with _login_lock, self.token_manager.lock():
            # Re-check inside lock in case another process already refreshed
            if not force:
                tokens = self.token_manager.load_tokens()
                if tokens and not self.token_manager.is_token_expired(tokens):
                    logger.info("Tokens already refreshed by concurrent process.")
                    return tokens

            creds = self.token_manager.load_credentials()
            if not creds:
                logger.warning("No saved credentials for auto-login.")
                return None
            logger.info(f"Auto-login triggered for {creds['email']}...")
            try:
                return self.login(creds['email'], creds['password'])
            except Exception as e:
                logger.error(f"Auto-login failed: {e}")
                return None

    def logout(self) -> None:
        """Clear tokens and saved credentials from disk."""
        self.token_manager.delete_tokens()
        self.token_manager.delete_credentials()
