"""Database Manager handling SQLite connections, DDL creation, downsampling, and pruning."""
import logging
import os
import threading
from pathlib import Path
from typing import Any, Dict, Optional, Tuple
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker, Session
from sqlalchemy import event as sa_event
from garminsynapse.db.schema import Base

logger = logging.getLogger(__name__)

_PACKAGE_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_DB_PATH = Path(os.environ.get("GARMIN_DB_PATH")) if os.environ.get("GARMIN_DB_PATH") else (
    Path.cwd() / "garmin_data.db" if (Path.cwd() / "garmin_data.db").exists() else _PACKAGE_ROOT / "garmin_data.db"
)

_ENGINE_CACHE: Dict[str, Tuple[Any, Any]] = {}
_CACHE_LOCK = threading.Lock()


class DatabaseManager:
    """Manages SQLite database initialization, sessions, and maintenance."""

    def __init__(self, db_path: Optional[Path] = None):
        self.db_path = (Path(db_path) if db_path else DEFAULT_DB_PATH).resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        cache_key = str(self.db_path)

        with _CACHE_LOCK:
            cached = _ENGINE_CACHE.get(cache_key)
            if cached is not None:
                self.engine, self.SessionLocal = cached
                return

            self.engine = create_engine(
                f"sqlite:///{self.db_path}",
                connect_args={"check_same_thread": False}
            )
            self.SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=self.engine)

            @sa_event.listens_for(self.engine, "connect")
            def _set_sqlite_pragma(dbapi_conn, connection_record):
                cursor = dbapi_conn.cursor()
                cursor.execute("PRAGMA foreign_keys=ON;")
                cursor.execute("PRAGMA journal_mode=WAL;")
                cursor.execute("PRAGMA busy_timeout=5000;")
                cursor.execute("PRAGMA synchronous=NORMAL;")
                cursor.close()

            self.init_db()
            try:
                if self.db_path.exists():
                    os.chmod(self.db_path, 0o600)
            except OSError:
                pass
            _ENGINE_CACHE[cache_key] = (self.engine, self.SessionLocal)

    def init_db(self) -> None:
        """Create all tables, migrate columns, and enforce foreign keys."""
        with self.engine.connect() as conn:
            conn.execute(text("PRAGMA foreign_keys=ON;"))
            conn.execute(text("PRAGMA journal_mode=WAL;"))
            conn.execute(text("PRAGMA busy_timeout=5000;"))
            conn.execute(text("PRAGMA synchronous=NORMAL;"))
            conn.commit()
        Base.metadata.create_all(bind=self.engine)
        self._migrate_columns()
        logger.info(f"Initialized database schema at {self.db_path}")

    def _migrate_columns(self) -> None:
        """Automatically add any missing columns in existing SQLite tables."""
        with self.engine.connect() as conn:
            try:
                res = conn.execute(text("PRAGMA table_info(sleep);")).fetchall()
                cols = {row[1] for row in res}
                if cols and "nap_seconds" not in cols:
                    conn.execute(text("ALTER TABLE sleep ADD COLUMN nap_seconds INTEGER;"))
                    conn.commit()
                    logger.info("Migrated SQLite schema: added sleep.nap_seconds column")
            except Exception as e:
                logger.warning(f"Sleep table migration check error: {e}")


    def get_session(self) -> Session:
        """Provide a new SQLAlchemy session."""
        return self.SessionLocal()

    def downsample(self, days_keep_raw: int = 30) -> int:
        """Delete raw 1-second activity metrics older than threshold."""
        query = text("""
            DELETE FROM activity_ts_metric
            WHERE timestamp < datetime('now', '-' || :days || ' days')
        """)
        with self.engine.connect() as conn:
            res = conn.execute(query, {"days": days_keep_raw})
            conn.commit()
            logger.info(f"Downsampled/deleted {res.rowcount} raw ts metrics older than {days_keep_raw} days.")
            return res.rowcount

    def prune(self, days_keep: int = 365) -> int:
        """Prune old database records to bound disk usage."""
        child_query = text("""
            DELETE FROM activity_ts_metric
            WHERE activity_id IN (
                SELECT activity_id FROM activity
                WHERE start_ts < datetime('now', '-' || :days || ' days')
            )
        """)
        parent_query = text("""
            DELETE FROM activity
            WHERE start_ts < datetime('now', '-' || :days || ' days')
        """)
        with self.engine.connect() as conn:
            conn.execute(child_query, {"days": days_keep})
            res = conn.execute(parent_query, {"days": days_keep})
            conn.commit()
            logger.info(f"Pruned {res.rowcount} activities older than {days_keep} days.")
            return res.rowcount
