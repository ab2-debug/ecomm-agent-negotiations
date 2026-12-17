"""Session persistence. SQLite, so sessions survive a server restart."""

import json
import os
import sqlite3
import threading
from pathlib import Path

from offer_engine.session import Session

DEFAULT_DB = Path(__file__).parent.parent / "runs" / "offers.db"


class SessionStore:
    def __init__(self, path=None):
        path = str(path or os.getenv("OFFER_DB") or DEFAULT_DB)
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock, self._db:
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS sessions ("
                " id TEXT PRIMARY KEY, product_id TEXT NOT NULL,"
                " status TEXT NOT NULL, data TEXT NOT NULL,"
                " updated_at TEXT DEFAULT CURRENT_TIMESTAMP)")

    def get(self, session_id):
        with self._lock:
            row = self._db.execute(
                "SELECT data FROM sessions WHERE id = ?", (session_id,)).fetchone()
        return Session.from_dict(json.loads(row[0])) if row else None

    def save(self, session):
        with self._lock, self._db:
            self._db.execute(
                "INSERT INTO sessions (id, product_id, status, data) VALUES (?, ?, ?, ?)"
                " ON CONFLICT(id) DO UPDATE SET status = excluded.status,"
                " data = excluded.data, updated_at = CURRENT_TIMESTAMP",
                (session.id, session.product_id, session.status,
                 json.dumps(session.to_dict())))

    def close(self):
        self._db.close()
