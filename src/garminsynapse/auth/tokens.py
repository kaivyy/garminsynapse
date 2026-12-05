"""Token management and disk storage for garminsynapse."""
import os
import json
import time
import fcntl
import logging
import base64
from contextlib import contextmanager
from pathlib import Path
from typing import Optional, Dict, Any

logger = logging.getLogger(__name__)

DEFAULT_TOKEN_DIR = Path.home() / ".garminsynapse"
DEFAULT_TOKEN_FILE = DEFAULT_TOKEN_DIR / "tokens.json"
DEFAULT_CRED_FILE = DEFAULT_TOKEN_DIR / "credentials.json"


class TokenManager:
    """Manages reading and writing Garmin OAuth tokens to disk."""

    def __init__(self, token_file: Optional[Path] = None):
        self.token_file = Path(token_file) if token_file else DEFAULT_TOKEN_FILE
        self.cred_file = self.token_file.parent / "credentials.json"
        self.key_file = self.token_file.parent / ".cred.key"

    def _ensure_secure_dir(self, dir_path: Path) -> None:
        dir_path.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(dir_path, 0o700)
        except OSError:
            pass

    def _atomic_write_secret(self, target_path: Path, payload: str) -> None:
        """Write secret text atomically with 0600 permissions from file creation."""
        self._ensure_secure_dir(target_path.parent)
        temp_file = target_path.with_suffix(f".tmp.{os.getpid()}")
        fd = os.open(temp_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(payload)
            os.replace(temp_file, target_path)
            os.chmod(target_path, 0o600)
        except Exception:
            temp_file.unlink(missing_ok=True)
            raise

    def _get_or_create_fernet(self):
        """Return a Fernet cipher using GARMIN_CRED_KEY or a 0600 local key file."""
        from cryptography.fernet import Fernet
        env_key = os.environ.get("GARMIN_CRED_KEY")
        if env_key:
            return Fernet(env_key.encode("utf-8"))
        if self.key_file.exists():
            key = self.key_file.read_bytes().strip()
        else:
            key = Fernet.generate_key()
            self._atomic_write_secret(self.key_file, key.decode("ascii"))
        return Fernet(key)

    def lock(self, timeout: float = 10.0):
        """Cross-process file lock protecting token cache files with bounded timeout."""

        @contextmanager
        def _flock():
            lock_path = self.token_file.parent / "tokens.lock"
            self._ensure_secure_dir(lock_path.parent)
            fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
            lock_fd = os.fdopen(fd, "a+")
            deadline = time.monotonic() + max(0.05, float(timeout))
            acquired = False
            try:
                while True:
                    try:
                        fcntl.flock(lock_fd.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                        acquired = True
                        break
                    except BlockingIOError:
                        if time.monotonic() >= deadline:
                            raise TimeoutError(f"Timed out waiting for token lock after {timeout}s")
                        time.sleep(0.05)
                yield
            finally:
                if acquired:
                    try:
                        fcntl.flock(lock_fd.fileno(), fcntl.LOCK_UN)
                    except OSError:
                        pass
                lock_fd.close()

        return _flock()

    def save_tokens(self, tokens: Dict[str, Any]) -> None:
        """Save token dictionary to JSON file atomically."""
        self._atomic_write_secret(self.token_file, json.dumps(tokens, indent=2))
        logger.info(f"Saved tokens to {self.token_file}")

    def load_tokens(self) -> Optional[Dict[str, Any]]:
        """Load tokens from JSON file if present."""
        if not self.token_file.exists():
            return None
        try:
            with open(self.token_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logger.error(f"Failed to load tokens from {self.token_file}: {e}")
            return None

    def delete_tokens(self) -> None:
        """Remove saved tokens file."""
        if self.token_file.exists():
            self.token_file.unlink()
            logger.info(f"Deleted tokens file {self.token_file}")

    def save_credentials(self, email: str, password: str) -> None:
        """Save credentials for auto-refresh using Fernet symmetric encryption."""
        cipher = self._get_or_create_fernet()
        encrypted = cipher.encrypt(password.encode("utf-8")).decode("ascii")
        data = {"email": email, "password": encrypted, "enc": "fernet"}
        self._atomic_write_secret(self.cred_file, json.dumps(data))
        logger.info("Saved auto-login credentials.")

    def load_credentials(self) -> Optional[Dict[str, str]]:
        """Load and decrypt credentials if present (migrates legacy base64)."""
        if not self.cred_file.exists():
            return None
        try:
            with open(self.cred_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            if data.get("enc") == "fernet":
                cipher = self._get_or_create_fernet()
                password = cipher.decrypt(data["password"].encode("ascii")).decode("utf-8")
            else:
                # Legacy base64 migration: decode and re-encrypt atomically
                password = base64.b64decode(data["password"]).decode("utf-8")
                self.save_credentials(data["email"], password)
            return {"email": data["email"], "password": password}
        except Exception as e:
            logger.error(f"Failed to load credentials: {e}")
            return None

    def has_credentials(self) -> bool:
        """Check if auto-login credentials exist and are non-empty."""
        return self.cred_file.exists() and self.cred_file.stat().st_size > 0

    def delete_credentials(self) -> None:
        """Remove saved credentials file (e.g. on explicit logout)."""
        if self.cred_file.exists():
            self.cred_file.unlink()
            logger.info(f"Deleted credentials file {self.cred_file}")

    def is_token_expired(self, tokens: Optional[Dict[str, Any]] = None) -> bool:
        """Inspect the JWT expiration inside client_state to determine validity."""
        import time
        tok = tokens if tokens is not None else self.load_tokens()
        if not tok:
            return True
        client_state_raw = tok.get("client_state")
        if not client_state_raw:
            return True
        try:
            cs = json.loads(client_state_raw)
            token = cs.get("di_token")
            if not token:
                return True
            parts = token.split(".")
            if len(parts) >= 2:
                payload_b64 = parts[1] + "=" * (-len(parts[1]) % 4)
                payload = json.loads(base64.urlsafe_b64decode(payload_b64.encode()).decode())
                exp = payload.get("exp")
                if exp and time.time() > (int(exp) - 300):
                    return True
            return False
        except Exception as e:
            logger.debug(f"Error checking token expiration: {e}")
            return True
