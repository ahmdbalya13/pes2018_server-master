"""SQLite store for rental player profiles (display name, team, formation, lineup)."""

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
        """
        Open (and create if needed) the database.

        Args:
            db_path: SQLite file; defaults to DATABASE_CONFIG['sqlite_path'].
        """
        self.db_path = db_path or DATABASE_CONFIG.get('sqlite_path', 'data/pes2018_rental.db')
        parent = os.path.dirname(self.db_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        self._init_db()

    @contextlib.contextmanager
    def _connect(self):
        """Yield a connection with dict-like rows; always closed afterwards."""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    def _init_db(self):
        """Create the player_profiles table if it does not exist."""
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
            conn.commit()

    def upsert_profile(
        self,
        account_name: str,
        display_name: Optional[str] = None,
        preferred_team: str = '',
        formation: str = '4-4-2',
        lineup: Optional[Dict] = None,
    ) -> Dict:
        """
        Insert or fully update a profile.

        Args:
            account_name: Primary key (e.g. 'ps3_10106' or a rental account name).
            display_name: Name shown in game; defaults to account_name.
            preferred_team: Favourite team.
            formation: Formation string, e.g. '4-4-2'.
            lineup: Position -> player mapping (stored as JSON).

        Returns:
            The stored profile (see get_profile).
        """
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
        """Return the profile as a dict (lineup decoded from JSON), or None if it does not exist."""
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
        """Return a summary row (without lineup) for every profile."""
        with self._connect() as conn:
            rows = conn.execute("SELECT account_name, display_name, preferred_team, formation, updated_at FROM player_profiles").fetchall()
            return [dict(r) for r in rows]

    def count_profiles(self) -> int:
        """Return the number of stored profiles."""
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM player_profiles").fetchone()
            return int(row['cnt']) if row else 0

    def backup_profiles(self, backup_path: str = 'data/profiles_backup.json') -> str:
        """
        Export every profile to a JSON file.

        Args:
            backup_path: Output file (parent directory is created).

        Returns:
            backup_path.
        """
        parent = os.path.dirname(backup_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM player_profiles").fetchall()
            data = [dict(r) for r in rows]
        with open(backup_path, 'w', encoding='utf-8') as f:
            json.dump({'exported_at': datetime.now().isoformat(), 'profiles': data}, f, indent=2)
        return backup_path
