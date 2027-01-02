"""
Friendly Match (1v1 Lobby & Match Room) SQLite Manager for PES 2018 (PS3).

Schema and field types are verified against /EBOOT.ELF (Patch 1.05.02) via Ghidra MCP:
  - CMD_REQWATCHL_BLOCK_MATCH_LIST        req=0x015b8c08  resp=0x015b9054..0x015ba3f0
      list_key_name='room_id', list_data[{room_id, room_number, room_name, match_id, game_phase, home, away}]
  - CMD_WATCHEND_LOBBY_MATCH_LIST         0x02280710
  - CMD_SET_GUEST                         req=0x015e19f8..0x015e21f8  resp=0x015e2354
      has_guestplayer, guest_info{name, is_platform_guest, guest_xuid, guest_xuid_one, guest_psn_user_id}
  - CMD_LOST_GUEST                        0x022862d4
  - CMD_GET_RANDOMSELECTION_LOTTERY_LIST  req=0x01597594  resp=0x01597ab4..0x01598150
      gameplayer_list (array of uint32), gameplayer_list_num (uint32), trade_num (uint32)
  - CMD_GET_GAME_SCORE                    req=0x0153acac  resp=0x0153b0f4..0x0153b6e0
      team (int), score{score_1st, score_2nd, score_ex1st, score_ex2nd, score_pk}
"""

import contextlib
import json
import os
import random
import sqlite3
import threading
import time
from typing import Any, Dict, List, Optional

from config.config import DATABASE_CONFIG


# Authentic PES 2018 player entity IDs used for deterministic Random Selection Match lotteries.
DEFAULT_RANDOM_SELECTION_POOL = (
    7511, 4522, 40352, 37107, 34881, 32609, 38850, 36770, 40002, 37266,
    44379, 42874, 42316, 40714, 110718, 45023, 38240, 35004, 42898, 38495,
    46835, 40504, 37161, 44380, 47052, 38627, 41124, 36877, 40323, 47789,
    34905, 42556, 37197, 38041, 44102, 40571, 42892, 45123, 47120, 40219,
)


class FriendlyMatchManager:
    """Persistent SQLite WAL storage for Friendly 1v1 match history, score breakdowns, and Random Selection lotteries."""

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or DATABASE_CONFIG.get('sqlite_path', 'data/pes2018_rental.db')
        parent = os.path.dirname(self.db_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        self.lock = threading.RLock()
        self._init_db()

    @contextlib.contextmanager
    def _connect(self):
        conn = sqlite3.connect(self.db_path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA journal_mode=WAL;')
        conn.execute('PRAGMA synchronous=NORMAL;')
        try:
            yield conn
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self.lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS friendly_match_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    match_id INTEGER NOT NULL DEFAULT 0,
                    room_id INTEGER NOT NULL DEFAULT 0,
                    room_name TEXT NOT NULL DEFAULT '',
                    lobby_id INTEGER NOT NULL DEFAULT 1,
                    block_id INTEGER NOT NULL DEFAULT 1,
                    home_pid INTEGER NOT NULL,
                    home_name TEXT NOT NULL DEFAULT '',
                    home_team_id INTEGER NOT NULL DEFAULT 101,
                    away_pid INTEGER NOT NULL DEFAULT 0,
                    away_name TEXT NOT NULL DEFAULT '',
                    away_team_id INTEGER NOT NULL DEFAULT 101,
                    home_score INTEGER NOT NULL DEFAULT 0,
                    away_score INTEGER NOT NULL DEFAULT 0,
                    home_score_1st INTEGER NOT NULL DEFAULT 0,
                    home_score_2nd INTEGER NOT NULL DEFAULT 0,
                    home_score_ex1st INTEGER NOT NULL DEFAULT 0,
                    home_score_ex2nd INTEGER NOT NULL DEFAULT 0,
                    home_score_pk INTEGER NOT NULL DEFAULT 0,
                    away_score_1st INTEGER NOT NULL DEFAULT 0,
                    away_score_2nd INTEGER NOT NULL DEFAULT 0,
                    away_score_ex1st INTEGER NOT NULL DEFAULT 0,
                    away_score_ex2nd INTEGER NOT NULL DEFAULT 0,
                    away_score_pk INTEGER NOT NULL DEFAULT 0,
                    gameend_reason TEXT NOT NULL DEFAULT 'NORMAL_END',
                    has_guest_home INTEGER NOT NULL DEFAULT 0,
                    has_guest_away INTEGER NOT NULL DEFAULT 0,
                    played_at INTEGER NOT NULL DEFAULT 0
                );

                CREATE INDEX IF NOT EXISTS idx_friendly_match_dedup
                    ON friendly_match_history (match_id, room_id);

                CREATE INDEX IF NOT EXISTS idx_friendly_match_pids
                    ON friendly_match_history (home_pid, away_pid, played_at);

                CREATE TABLE IF NOT EXISTS random_selection_lotteries (
                    compe_id INTEGER NOT NULL,
                    round_id INTEGER NOT NULL,
                    pid INTEGER NOT NULL,
                    trade_num INTEGER NOT NULL DEFAULT 4,
                    gameplayer_list_json TEXT NOT NULL,
                    created_at INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (compe_id, round_id, pid)
                );
                """
            )
            conn.commit()

    def record_friendly_match(
        self,
        *,
        match_id: int,
        room_id: int,
        room_name: str = '',
        lobby_id: int = 1,
        block_id: int = 1,
        home_pid: int,
        home_name: str = '',
        home_team_id: int = 101,
        away_pid: int = 0,
        away_name: str = '',
        away_team_id: int = 101,
        home_score: int = 0,
        away_score: int = 0,
        home_score_1st: Optional[int] = None,
        home_score_2nd: int = 0,
        home_score_ex1st: int = 0,
        home_score_ex2nd: int = 0,
        home_score_pk: int = 0,
        away_score_1st: Optional[int] = None,
        away_score_2nd: int = 0,
        away_score_ex1st: int = 0,
        away_score_ex2nd: int = 0,
        away_score_pk: int = 0,
        gameend_reason: str = 'NORMAL_END',
        has_guest_home: bool = False,
        has_guest_away: bool = False,
    ) -> Dict[str, Any]:
        """Record a Friendly 1v1 match result, deduplicated per (match_id, room_id) when match_id > 0."""
        mid = int(match_id or 0)
        rid = int(room_id or 0)
        h_s1 = int(home_score) if home_score_1st is None else int(home_score_1st)
        a_s1 = int(away_score) if away_score_1st is None else int(away_score_1st)

        with self.lock, self._connect() as conn:
            if mid > 0:
                existing = conn.execute(
                    'SELECT * FROM friendly_match_history WHERE match_id = ? AND room_id = ? ORDER BY id DESC LIMIT 1',
                    (mid, rid),
                ).fetchone()
                if existing is not None:
                    return dict(existing)

            now = int(time.time())
            cur = conn.execute(
                """
                INSERT INTO friendly_match_history (
                    match_id, room_id, room_name, lobby_id, block_id,
                    home_pid, home_name, home_team_id,
                    away_pid, away_name, away_team_id,
                    home_score, away_score,
                    home_score_1st, home_score_2nd, home_score_ex1st, home_score_ex2nd, home_score_pk,
                    away_score_1st, away_score_2nd, away_score_ex1st, away_score_ex2nd, away_score_pk,
                    gameend_reason, has_guest_home, has_guest_away, played_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    mid, rid, str(room_name or ''), int(lobby_id or 1), int(block_id or 1),
                    int(home_pid), str(home_name or ''), int(home_team_id or 101),
                    int(away_pid or 0), str(away_name or ''), int(away_team_id or 101),
                    int(home_score or 0), int(away_score or 0),
                    h_s1, int(home_score_2nd or 0), int(home_score_ex1st or 0), int(home_score_ex2nd or 0), int(home_score_pk or 0),
                    a_s1, int(away_score_2nd or 0), int(away_score_ex1st or 0), int(away_score_ex2nd or 0), int(away_score_pk or 0),
                    str(gameend_reason or 'NORMAL_END'),
                    1 if has_guest_home else 0,
                    1 if has_guest_away else 0,
                    now,
                ),
            )
            conn.commit()
            row = conn.execute('SELECT * FROM friendly_match_history WHERE id = ?', (cur.lastrowid,)).fetchone()
            return dict(row) if row is not None else {}

    def get_friendly_history(self, pid: Optional[int] = None, limit: int = 30) -> List[Dict[str, Any]]:
        lim = max(1, min(int(limit or 30), 200))
        with self.lock, self._connect() as conn:
            if pid is not None and int(pid) > 0:
                rows = conn.execute(
                    """
                    SELECT * FROM friendly_match_history
                    WHERE home_pid = ? OR away_pid = ?
                    ORDER BY played_at DESC, id DESC
                    LIMIT ?
                    """,
                    (int(pid), int(pid), lim),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM friendly_match_history
                    ORDER BY played_at DESC, id DESC
                    LIMIT ?
                    """,
                    (lim,),
                ).fetchall()
            return [dict(r) for r in rows]

    def get_last_score_for_pid(self, pid: int) -> Dict[str, Any]:
        """Return CMD_GET_GAME_SCORE payload ({team, score{score_1st..score_pk}}) for the player's latest Friendly Match."""
        with self.lock, self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM friendly_match_history
                WHERE home_pid = ? OR away_pid = ?
                ORDER BY played_at DESC, id DESC
                LIMIT 1
                """,
                (int(pid), int(pid)),
            ).fetchone()
            if row is None:
                return {
                    'team': 0,
                    'score': {
                        'score_1st': 0,
                        'score_2nd': 0,
                        'score_ex1st': 0,
                        'score_ex2nd': 0,
                        'score_pk': 0,
                    },
                }
            is_home = int(row['home_pid']) == int(pid)
            if is_home:
                return {
                    'team': int(row['home_team_id']),
                    'score': {
                        'score_1st': int(row['home_score_1st']),
                        'score_2nd': int(row['home_score_2nd']),
                        'score_ex1st': int(row['home_score_ex1st']),
                        'score_ex2nd': int(row['home_score_ex2nd']),
                        'score_pk': int(row['home_score_pk']),
                    },
                }
            return {
                'team': int(row['away_team_id']),
                'score': {
                    'score_1st': int(row['away_score_1st']),
                    'score_2nd': int(row['away_score_2nd']),
                    'score_ex1st': int(row['away_score_ex1st']),
                    'score_ex2nd': int(row['away_score_ex2nd']),
                    'score_pk': int(row['away_score_pk']),
                },
            }

    def get_random_selection_lottery(
        self,
        pid: int,
        compe_id: int = 0,
        round_id: int = 0,
        squad_size: int = 23,
        trade_num: int = 4,
    ) -> Dict[str, Any]:
        """Return deterministic, SQLite-persisted Random Selection Match lottery player IDs."""
        cid = int(compe_id or 0)
        rid = int(round_id or 0)
        pid_i = int(pid or 0)
        target_size = max(1, min(int(squad_size or 23), len(DEFAULT_RANDOM_SELECTION_POOL)))
        default_trade = max(0, int(trade_num if trade_num is not None else 4))

        with self.lock, self._connect() as conn:
            row = conn.execute(
                """
                SELECT trade_num, gameplayer_list_json
                FROM random_selection_lotteries
                WHERE compe_id = ? AND round_id = ? AND pid = ?
                """,
                (cid, rid, pid_i),
            ).fetchone()
            if row is not None:
                try:
                    plist = [int(x) for x in json.loads(row['gameplayer_list_json'])]
                except (TypeError, ValueError, json.JSONDecodeError):
                    plist = []
                if plist:
                    return {
                        'gameplayer_list': plist,
                        'gameplayer_list_num': len(plist),
                        'trade_num': int(row['trade_num']),
                    }

            rng = random.Random(f'pes2018_rs:{cid}:{rid}:{pid_i}')
            plist = [int(x) for x in rng.sample(list(DEFAULT_RANDOM_SELECTION_POOL), target_size)]
            conn.execute(
                """
                INSERT OR REPLACE INTO random_selection_lotteries
                    (compe_id, round_id, pid, trade_num, gameplayer_list_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (cid, rid, pid_i, default_trade, json.dumps(plist), int(time.time())),
            )
            conn.commit()
            return {
                'gameplayer_list': plist,
                'gameplayer_list_num': len(plist),
                'trade_num': default_trade,
            }
