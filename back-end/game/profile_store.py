import contextlib
import json
import os
import sqlite3
from datetime import datetime
from typing import Dict, List, Optional

from config.config import DATABASE_CONFIG


class PlayerProfileStore:
    """
    Local SQLite store for rental player profiles and lineups (Proposal Section 4.1, 4.2, 5.3, 10).
    Strictly stores ONLY game profile data (account name, formation, lineup) — NEVER PSN passwords or card data.
    """

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or DATABASE_CONFIG.get('sqlite_path', 'data/pes2018_rental.db')
        parent = os.path.dirname(self.db_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        self._init_db()

    @contextlib.contextmanager
    def _connect(self):
        conn = sqlite3.connect(self.db_path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        try:
            yield conn
        finally:
            conn.close()

    def _init_db(self):
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS player_profiles (
                    account_name TEXT PRIMARY KEY,
                    display_name TEXT NOT NULL,
                    preferred_team TEXT DEFAULT '',
                    formation TEXT DEFAULT '4-4-2',
                    lineup_json TEXT DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS psn_pid_bindings (
                    psn_id_key TEXT PRIMARY KEY,
                    psn_id TEXT NOT NULL,
                    pid INTEGER NOT NULL UNIQUE,
                    last_ip TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def upsert_profile(
        self,
        account_name: str,
        display_name: Optional[str] = None,
        preferred_team: str = '',
        formation: str = '4-4-2',
        lineup: Optional[Dict] = None,
    ) -> Dict:
        now = datetime.now().isoformat()
        display_name = display_name or account_name
        lineup_str = json.dumps(lineup or {})

        with self._connect() as conn:
            existing = conn.execute(
                "SELECT account_name, created_at FROM player_profiles WHERE account_name = ?",
                (account_name,),
            ).fetchone()

            if existing:
                conn.execute(
                    """
                    UPDATE player_profiles
                    SET display_name = ?, preferred_team = ?, formation = ?, lineup_json = ?, updated_at = ?
                    WHERE account_name = ?
                    """,
                    (display_name, preferred_team, formation, lineup_str, now, account_name),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO player_profiles
                        (account_name, display_name, preferred_team, formation, lineup_json, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (account_name, display_name, preferred_team, formation, lineup_str, now, now),
                )
            conn.commit()

        return self.get_profile(account_name)

    def get_profile(self, account_name: str) -> Optional[Dict]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM player_profiles WHERE account_name = ?",
                (account_name,),
            ).fetchone()
            if not row:
                return None
            return {
                'account_name': row['account_name'],
                'display_name': row['display_name'],
                'preferred_team': row['preferred_team'],
                'formation': row['formation'],
                'lineup': json.loads(row['lineup_json'] or '{}'),
                'created_at': row['created_at'],
                'updated_at': row['updated_at'],
            }

    def list_profiles(self) -> List[Dict]:
        with self._connect() as conn:
            rows = conn.execute("SELECT account_name, display_name, preferred_team, formation, updated_at FROM player_profiles").fetchall()
            return [dict(r) for r in rows]

    def count_profiles(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM player_profiles").fetchone()
            return int(row['cnt']) if row else 0

    def backup_profiles(self, backup_path: str = 'data/profiles_backup.json') -> str:
        parent = os.path.dirname(backup_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM player_profiles").fetchall()
            data = [dict(r) for r in rows]
        with open(backup_path, 'w', encoding='utf-8') as f:
            json.dump({'exported_at': datetime.now().isoformat(), 'profiles': data}, f, indent=2)
        return backup_path

    def get_pid_by_psn(self, psn_id: str) -> Optional[int]:
        key = str(psn_id or '').strip().lower()
        if not key:
            return None
        with self._connect() as conn:
            row = conn.execute(
                'SELECT pid FROM psn_pid_bindings WHERE psn_id_key = ?',
                (key,),
            ).fetchone()
            return int(row['pid']) if row else None

    def resolve_or_bind_pid(self, psn_id: str, preferred_pid: int, client_ip: str = '') -> int:
        raw = str(psn_id or '').strip()
        key = raw.lower()
        if not key:
            return int(preferred_pid)
        now = datetime.now().isoformat()
        pref = max(10001, int(preferred_pid))
        ip_str = str(client_ip or '').strip()
        with self._connect() as conn:
            existing = conn.execute(
                'SELECT pid FROM psn_pid_bindings WHERE psn_id_key = ?',
                (key,),
            ).fetchone()
            if existing is not None:
                bound_pid = int(existing['pid'])
                conn.execute(
                    'UPDATE psn_pid_bindings SET psn_id = ?, last_ip = ?, updated_at = ? WHERE psn_id_key = ?',
                    (raw, ip_str, now, key),
                )
                conn.commit()
                return bound_pid

            candidate = pref
            used = {
                int(r['pid'])
                for r in conn.execute('SELECT pid FROM psn_pid_bindings').fetchall()
            }
            while candidate in used:
                candidate += 1000
            if candidate in used:
                candidate = (max(used) if used else 10000) + 1

            conn.execute(
                """
                INSERT INTO psn_pid_bindings (psn_id_key, psn_id, pid, last_ip, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (key, raw, candidate, ip_str, now, now),
            )
            conn.commit()
            return candidate

    def list_pid_bindings(self) -> List[Dict]:
        with self._connect() as conn:
            rows = conn.execute(
                'SELECT psn_id_key, psn_id, pid, last_ip, created_at, updated_at FROM psn_pid_bindings ORDER BY updated_at DESC'
            ).fetchall()
            return [dict(r) for r in rows]
