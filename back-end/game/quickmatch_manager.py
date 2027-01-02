"""
Quick Match (OC_QUICK) SQLite Manager for PES 2018 (PS3).

Schema and field types are verified against /EBOOT.ELF (Patch 1.05.02) via Ghidra MCP:
  - CMD_GET_QUICKMATCHOPTION    req=0x0159673c  resp=0x01596b88 (CreateObjectCmdGetQuickMatchOption @ 0x0226a3a8)
      is_pass_level, rating_level, team_class, ping_level, is_team_power_lv, is_league (all STR)
  - CMD_SET_QUICKMATCHOPTION    str=0x02280310  table=0x02282970 idx=1788 (CreateObjectCmdSetQuickMatchOption @ 0x0226a368)
      Same 6 STR option fields persisted per player.
  - CMD_START_MATCHING          req=0x015f6458  resp=0x015f745c (CmdStartMatching @ 0x0226c060)
      matching_type, pass_level, is_pass_level, rating_level, ping_level, class_type,
      use_team_class_type, is_team_power_lv, retry_num, is_good_reputation, is_coach_mode
  - CMD_WATCH_MATCHING_CONDITION req=0x016113d8 resp=0x01611a30 (CmdWatchMatchingCondition @ 0x0226c1a0)
      rating_min, rating_max, manner_min, manner_max
  - CMD_GET_BEGINNERRATING      str=0x0227da18  table=0x02280f9c idx=135
      0 .text references in 0x00010000..0x02000000 (table-only leftover in PS3 /EBOOT.ELF).
"""

import contextlib
import os
import sqlite3
import threading
import time
from typing import Any, Dict, List, Optional

from config.config import DATABASE_CONFIG


QM_OPTION_KEYS = (
    'is_pass_level',
    'rating_level',
    'team_class',
    'ping_level',
    'is_team_power_lv',
    'is_league',
)

DEFAULT_QM_OPTIONS: Dict[str, str] = {k: 'NO' for k in QM_OPTION_KEYS}


def _extract_pair_scores(breakdown: Optional[Dict[str, Any]], key: str) -> tuple[int, int]:
    if not isinstance(breakdown, dict):
        return 0, 0
    vals = breakdown.get(key)
    if isinstance(vals, (list, tuple)) and len(vals) >= 2:
        try:
            return int(vals[0]), int(vals[1])
        except (TypeError, ValueError):
            return 0, 0
    return 0, 0


class QuickMatchManager:
    """Persistent SQLite WAL storage for Quick Match options and match history (isolated from Online Divisions)."""

    DEFAULT_OPTIONS = dict(DEFAULT_QM_OPTIONS)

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
                CREATE TABLE IF NOT EXISTS qm_options (
                    pid INTEGER PRIMARY KEY,
                    is_pass_level TEXT NOT NULL DEFAULT 'NO',
                    rating_level TEXT NOT NULL DEFAULT 'NO',
                    team_class TEXT NOT NULL DEFAULT 'NO',
                    ping_level TEXT NOT NULL DEFAULT 'NO',
                    is_team_power_lv TEXT NOT NULL DEFAULT 'NO',
                    is_league TEXT NOT NULL DEFAULT 'NO',
                    updated_at INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS quickmatch_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    match_id INTEGER NOT NULL UNIQUE,
                    matching_type TEXT NOT NULL DEFAULT 'OC_QUICK',
                    home_pid INTEGER NOT NULL,
                    home_name TEXT NOT NULL,
                    home_team_id INTEGER NOT NULL DEFAULT 101,
                    away_pid INTEGER NOT NULL,
                    away_name TEXT NOT NULL,
                    away_team_id INTEGER NOT NULL DEFAULT 101,
                    home_score INTEGER NOT NULL DEFAULT 0,
                    away_score INTEGER NOT NULL DEFAULT 0,
                    home_score_1st INTEGER NOT NULL DEFAULT 0,
                    away_score_1st INTEGER NOT NULL DEFAULT 0,
                    home_score_2nd INTEGER NOT NULL DEFAULT 0,
                    away_score_2nd INTEGER NOT NULL DEFAULT 0,
                    home_score_ex1st INTEGER NOT NULL DEFAULT 0,
                    away_score_ex1st INTEGER NOT NULL DEFAULT 0,
                    home_score_ex2nd INTEGER NOT NULL DEFAULT 0,
                    away_score_ex2nd INTEGER NOT NULL DEFAULT 0,
                    home_score_pk INTEGER NOT NULL DEFAULT 0,
                    away_score_pk INTEGER NOT NULL DEFAULT 0,
                    has_guest_home INTEGER NOT NULL DEFAULT 0,
                    has_guest_away INTEGER NOT NULL DEFAULT 0,
                    gameend_reason TEXT NOT NULL DEFAULT 'NORMAL_END',
                    ex_type TEXT NOT NULL DEFAULT 'NONE',
                    pk_flag TEXT NOT NULL DEFAULT 'NO',
                    played_at INTEGER NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_qm_history_home
                    ON quickmatch_history(home_pid, played_at DESC);
                CREATE INDEX IF NOT EXISTS idx_qm_history_away
                    ON quickmatch_history(away_pid, played_at DESC);
                """
            )
            conn.commit()

    def get_options(self, pid: int) -> Dict[str, str]:
        with self.lock, self._connect() as conn:
            row = conn.execute(
                'SELECT is_pass_level, rating_level, team_class, ping_level, is_team_power_lv, is_league FROM qm_options WHERE pid = ?',
                (int(pid),),
            ).fetchone()
            out = dict(DEFAULT_QM_OPTIONS)
            if row is not None:
                for k in QM_OPTION_KEYS:
                    if row[k] is not None:
                        out[k] = str(row[k])
            return out

    def set_options(self, pid: int, updates: Dict[str, Any]) -> Dict[str, str]:
        pid_i = int(pid)
        now = int(time.time())
        with self.lock, self._connect() as conn:
            cur = conn.execute(
                'SELECT is_pass_level, rating_level, team_class, ping_level, is_team_power_lv, is_league FROM qm_options WHERE pid = ?',
                (pid_i,),
            ).fetchone()
            opts = dict(DEFAULT_QM_OPTIONS)
            if cur is not None:
                for k in QM_OPTION_KEYS:
                    if cur[k] is not None:
                        opts[k] = str(cur[k])
            if isinstance(updates, dict):
                for k in QM_OPTION_KEYS:
                    val = updates.get(k)
                    if isinstance(val, str):
                        opts[k] = val
            conn.execute(
                """
                INSERT INTO qm_options (
                    pid, is_pass_level, rating_level, team_class, ping_level,
                    is_team_power_lv, is_league, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(pid) DO UPDATE SET
                    is_pass_level = excluded.is_pass_level,
                    rating_level = excluded.rating_level,
                    team_class = excluded.team_class,
                    ping_level = excluded.ping_level,
                    is_team_power_lv = excluded.is_team_power_lv,
                    is_league = excluded.is_league,
                    updated_at = excluded.updated_at
                """,
                (
                    pid_i,
                    opts['is_pass_level'],
                    opts['rating_level'],
                    opts['team_class'],
                    opts['ping_level'],
                    opts['is_team_power_lv'],
                    opts['is_league'],
                    now,
                ),
            )
            conn.commit()
            return opts

    def record_quickmatch_result(
        self,
        *,
        match_id: int,
        matching_type: str = 'OC_QUICK',
        home_pid: int,
        home_name: str,
        home_team_id: int = 101,
        away_pid: int,
        away_name: str,
        away_team_id: int = 101,
        home_score: int = 0,
        away_score: int = 0,
        score_breakdown: Optional[Dict[str, Any]] = None,
        has_guest_home: bool = False,
        has_guest_away: bool = False,
        gameend_reason: str = 'NORMAL_END',
        ex_type: str = 'NONE',
        pk_flag: str = 'NO',
        played_at: Optional[int] = None,
    ) -> Dict[str, Any]:
        ts = int(played_at if played_at is not None else time.time())
        hs = int(home_score)
        aw = int(away_score)
        if isinstance(score_breakdown, dict) and any(
            k in score_breakdown for k in ('score_1st', 'score_2nd', 'score_ex1st', 'score_ex2nd', 'score_pk')
        ):
            h1, a1 = _extract_pair_scores(score_breakdown, 'score_1st')
            h2, a2 = _extract_pair_scores(score_breakdown, 'score_2nd')
            he1, ae1 = _extract_pair_scores(score_breakdown, 'score_ex1st')
            he2, ae2 = _extract_pair_scores(score_breakdown, 'score_ex2nd')
            hpk, apk = _extract_pair_scores(score_breakdown, 'score_pk')
        else:
            h1, a1 = hs, aw
            h2, a2 = 0, 0
            he1, ae1 = 0, 0
            he2, ae2 = 0, 0
            hpk, apk = 0, 0

        mid = int(match_id)
        with self.lock, self._connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO quickmatch_history (
                    match_id, matching_type,
                    home_pid, home_name, home_team_id,
                    away_pid, away_name, away_team_id,
                    home_score, away_score,
                    home_score_1st, away_score_1st,
                    home_score_2nd, away_score_2nd,
                    home_score_ex1st, away_score_ex1st,
                    home_score_ex2nd, away_score_ex2nd,
                    home_score_pk, away_score_pk,
                    has_guest_home, has_guest_away,
                    gameend_reason, ex_type, pk_flag, played_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    mid,
                    str(matching_type or 'OC_QUICK'),
                    int(home_pid),
                    str(home_name or ''),
                    int(home_team_id or 101),
                    int(away_pid),
                    str(away_name or ''),
                    int(away_team_id or 101),
                    hs,
                    aw,
                    h1, a1,
                    h2, a2,
                    he1, ae1,
                    he2, ae2,
                    hpk, apk,
                    1 if has_guest_home else 0,
                    1 if has_guest_away else 0,
                    str(gameend_reason or 'NORMAL_END'),
                    str(ex_type or 'NONE'),
                    str(pk_flag or 'NO'),
                    ts,
                ),
            )
            conn.commit()
            row = conn.execute(
                'SELECT * FROM quickmatch_history WHERE match_id = ?',
                (mid,),
            ).fetchone()
            return dict(row) if row is not None else {}

    def get_quickmatch_history(self, pid: int, limit: int = 20) -> List[Dict[str, Any]]:
        pid_i = int(pid)
        lim = max(1, min(int(limit), 100))
        with self.lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM quickmatch_history
                WHERE home_pid = ? OR away_pid = ?
                ORDER BY played_at DESC, id DESC
                LIMIT ?
                """,
                (pid_i, pid_i, lim),
            ).fetchall()
            return [dict(r) for r in rows]

    def count_quickmatch_matches(self, pid: int) -> int:
        pid_i = int(pid)
        with self.lock, self._connect() as conn:
            row = conn.execute(
                'SELECT COUNT(*) FROM quickmatch_history WHERE home_pid = ? OR away_pid = ?',
                (pid_i, pid_i),
            ).fetchone()
            return int(row[0]) if row else 0
