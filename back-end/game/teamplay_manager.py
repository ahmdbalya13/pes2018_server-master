"""
Team Play 11v11 / 11vCOM (MOMLobby) SQLite Manager for PES 2018 (PS3).

Schema and field types are verified against /EBOOT.ELF (Patch 1.05.02) via Ghidra MCP:
  - CMD_GET_POSITION_RATING   resp=0x01594ef8  (pos_rating_list[{position, rating, game_count}], total_position_rating, total_position_match_num)
  - CMD_SET_POSITION_RATING   req =0x015f27ec  (pid, position, rating)
  - CMD_GET_ROLE_RATING       resp=0x01598754  (role_rating[{role, rating, game_count}], total_role_rating, total_role_match_num)
  - CMD_SET_ROLE_RATING       req =0x015f3f10  (pid, role, rating)
  - CMD_GET_ROOM_BESTPLAYER   resp=0x015995e8  (position_best_player[{pid, rating, game_count}], role_best_player[{pid, rating, game_count}])
  - CMD_GET_PLAYERINFO        .rodata 0x022f9954..0x022f99fc
  - CMD_GET_SERVER_ENV        resp=0x0159a7c0  (teamlobby_game_rating_border_normal, teamlobby_game_rating_border_hard)
"""

import contextlib
import os
import sqlite3
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from config.config import DATABASE_CONFIG


DEFAULT_TEAMPLAY_RATING = 400
TEAMLOBBY_GAME_RATING_BORDER_NORMAL = 500
TEAMLOBBY_GAME_RATING_BORDER_HARD = 700
GAMERELAY_QUALITY_THRESHOLD_1 = 150
GAMERELAY_QUALITY_THRESHOLD_2 = 300
DEFAULT_GAMERELAY_QUALITY = 20


class TeamPlayManager:
    """Persistent SQLite WAL storage for PES 2018 Team Play (11v11 / 11vCOM) ratings and history."""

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
                CREATE TABLE IF NOT EXISTS tp_position_ratings (
                    pid INTEGER NOT NULL,
                    position TEXT NOT NULL,
                    rating INTEGER NOT NULL DEFAULT 400,
                    game_count INTEGER NOT NULL DEFAULT 0,
                    updated_at INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (pid, position)
                );

                CREATE TABLE IF NOT EXISTS tp_role_ratings (
                    pid INTEGER NOT NULL,
                    role TEXT NOT NULL,
                    rating INTEGER NOT NULL DEFAULT 400,
                    game_count INTEGER NOT NULL DEFAULT 0,
                    updated_at INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (pid, role)
                );

                CREATE TABLE IF NOT EXISTS tp_match_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    room_id INTEGER NOT NULL DEFAULT 0,
                    match_id INTEGER NOT NULL DEFAULT 0,
                    pid INTEGER NOT NULL,
                    player_name TEXT NOT NULL DEFAULT '',
                    vs_com TEXT NOT NULL DEFAULT 'NO',
                    side TEXT NOT NULL DEFAULT 'HOME',
                    home_score INTEGER NOT NULL DEFAULT 0,
                    away_score INTEGER NOT NULL DEFAULT 0,
                    gameend_reason TEXT NOT NULL DEFAULT 'NORMAL_END',
                    played_at INTEGER NOT NULL DEFAULT 0
                );

                CREATE INDEX IF NOT EXISTS idx_tp_match_history_match_pid
                    ON tp_match_history (match_id, pid);

                CREATE TABLE IF NOT EXISTS tp_gamerelay_quality (
                    pid INTEGER NOT NULL,
                    gamerelay_index INTEGER NOT NULL DEFAULT 0,
                    quality INTEGER NOT NULL DEFAULT 20,
                    last_update INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (pid, gamerelay_index)
                );

                CREATE TABLE IF NOT EXISTS tp_gamerelay_match_quality (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    pid INTEGER NOT NULL,
                    match_quality TEXT NOT NULL DEFAULT '',
                    measured_at INTEGER NOT NULL DEFAULT 0
                );
                """
            )

    def set_position_rating(
        self,
        pid: int,
        position: str,
        rating: int,
        increment_game: bool = True,
    ) -> Dict[str, Any]:
        pid_i = int(pid)
        pos = str(position or '').strip().upper() or 'ALL'
        rating_i = int(rating)
        now = int(time.time())
        with self.lock, self._connect() as conn:
            row = conn.execute(
                'SELECT game_count FROM tp_position_ratings WHERE pid = ? AND position = ?',
                (pid_i, pos),
            ).fetchone()
            if row is None:
                game_count = 1
                conn.execute(
                    """
                    INSERT INTO tp_position_ratings (pid, position, rating, game_count, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (pid_i, pos, rating_i, game_count, now),
                )
            else:
                prev_count = int(row['game_count'])
                game_count = (prev_count + 1) if increment_game else max(1, prev_count)
                conn.execute(
                    """
                    UPDATE tp_position_ratings
                    SET rating = ?, game_count = ?, updated_at = ?
                    WHERE pid = ? AND position = ?
                    """,
                    (rating_i, game_count, now, pid_i, pos),
                )
            conn.commit()
        return {
            'pid': pid_i,
            'position': pos,
            'rating': rating_i,
            'game_count': game_count,
        }

    def set_role_rating(
        self,
        pid: int,
        role: str,
        rating: int,
        increment_game: bool = True,
    ) -> Dict[str, Any]:
        pid_i = int(pid)
        rl = str(role or '').strip().upper() or 'ALL'
        rating_i = int(rating)
        now = int(time.time())
        with self.lock, self._connect() as conn:
            row = conn.execute(
                'SELECT game_count FROM tp_role_ratings WHERE pid = ? AND role = ?',
                (pid_i, rl),
            ).fetchone()
            if row is None:
                game_count = 1
                conn.execute(
                    """
                    INSERT INTO tp_role_ratings (pid, role, rating, game_count, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (pid_i, rl, rating_i, game_count, now),
                )
            else:
                prev_count = int(row['game_count'])
                game_count = (prev_count + 1) if increment_game else max(1, prev_count)
                conn.execute(
                    """
                    UPDATE tp_role_ratings
                    SET rating = ?, game_count = ?, updated_at = ?
                    WHERE pid = ? AND role = ?
                    """,
                    (rating_i, game_count, now, pid_i, rl),
                )
            conn.commit()
        return {
            'pid': pid_i,
            'role': rl,
            'rating': rating_i,
            'game_count': game_count,
        }

    def get_position_rating(self, pid: int) -> Dict[str, Any]:
        pid_i = int(pid)
        with self.lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT position, rating, game_count
                FROM tp_position_ratings
                WHERE pid = ?
                ORDER BY rating DESC, game_count DESC, position ASC
                """,
                (pid_i,),
            ).fetchall()
        pos_rating_list = [
            {
                'position': str(r['position']),
                'rating': int(r['rating']),
                'game_count': int(r['game_count']),
            }
            for r in rows
        ]
        total_match_num = sum(item['game_count'] for item in pos_rating_list)
        if total_match_num > 0:
            total_rating = round(
                sum(item['rating'] * item['game_count'] for item in pos_rating_list) / total_match_num
            )
        elif pos_rating_list:
            total_rating = round(sum(item['rating'] for item in pos_rating_list) / len(pos_rating_list))
        else:
            total_rating = DEFAULT_TEAMPLAY_RATING
        return {
            'pos_rating_list': pos_rating_list,
            'total_position_rating': int(total_rating),
            'total_position_match_num': int(total_match_num),
        }

    def get_role_rating(self, pid: int) -> Dict[str, Any]:
        pid_i = int(pid)
        with self.lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT role, rating, game_count
                FROM tp_role_ratings
                WHERE pid = ?
                ORDER BY rating DESC, game_count DESC, role ASC
                """,
                (pid_i,),
            ).fetchall()
        role_rating = [
            {
                'role': str(r['role']),
                'rating': int(r['rating']),
                'game_count': int(r['game_count']),
            }
            for r in rows
        ]
        total_match_num = sum(item['game_count'] for item in role_rating)
        if total_match_num > 0:
            total_rating = round(
                sum(item['rating'] * item['game_count'] for item in role_rating) / total_match_num
            )
        elif role_rating:
            total_rating = round(sum(item['rating'] for item in role_rating) / len(role_rating))
        else:
            total_rating = DEFAULT_TEAMPLAY_RATING
        return {
            'role_rating': role_rating,
            'total_role_rating': int(total_rating),
            'total_role_match_num': int(total_match_num),
        }

    def get_room_best_players(self, room_pids: List[int]) -> Dict[str, List[Dict[str, int]]]:
        seen = set()
        pids: List[int] = []
        for raw_pid in room_pids:
            p_i = int(raw_pid)
            if p_i > 0 and p_i not in seen:
                seen.add(p_i)
                pids.append(p_i)
        if not pids:
            return {'position_best_player': [], 'role_best_player': []}

        pos_best: List[Dict[str, int]] = []
        role_best: List[Dict[str, int]] = []
        for p_i in pids:
            pr = self.get_position_rating(p_i)
            if pr['total_position_match_num'] > 0:
                pos_best.append({
                    'pid': p_i,
                    'rating': int(pr['total_position_rating']),
                    'game_count': int(pr['total_position_match_num']),
                })
            rr = self.get_role_rating(p_i)
            if rr['total_role_match_num'] > 0:
                role_best.append({
                    'pid': p_i,
                    'rating': int(rr['total_role_rating']),
                    'game_count': int(rr['total_role_match_num']),
                })

        pos_best.sort(key=lambda x: (-x['rating'], -x['game_count'], x['pid']))
        role_best.sort(key=lambda x: (-x['rating'], -x['game_count'], x['pid']))
        return {
            'position_best_player': pos_best,
            'role_best_player': role_best,
        }

    def get_player_overall_rating(self, pid: int) -> Tuple[int, int]:
        pr = self.get_position_rating(pid)
        if pr['total_position_match_num'] > 0:
            return int(pr['total_position_rating']), int(pr['total_position_match_num'])
        rr = self.get_role_rating(pid)
        if rr['total_role_match_num'] > 0:
            return int(rr['total_role_rating']), int(rr['total_role_match_num'])
        return DEFAULT_TEAMPLAY_RATING, 0

    def record_teamplay_match(
        self,
        room_id: int,
        match_id: int,
        pid: int,
        player_name: str,
        vs_com: str = 'NO',
        side: str = 'HOME',
        home_score: int = 0,
        away_score: int = 0,
        gameend_reason: str = 'NORMAL_END',
    ) -> None:
        match_id_i = int(match_id)
        pid_i = int(pid)
        now = int(time.time())
        with self.lock, self._connect() as conn:
            if match_id_i > 0:
                existing = conn.execute(
                    'SELECT 1 FROM tp_match_history WHERE match_id = ? AND pid = ? LIMIT 1',
                    (match_id_i, pid_i),
                ).fetchone()
                if existing is not None:
                    return
            conn.execute(
                """
                INSERT INTO tp_match_history (
                    room_id, match_id, pid, player_name, vs_com, side,
                    home_score, away_score, gameend_reason, played_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(room_id),
                    match_id_i,
                    pid_i,
                    str(player_name or ''),
                    str(vs_com or 'NO'),
                    str(side or 'HOME'),
                    int(home_score),
                    int(away_score),
                    str(gameend_reason or 'NORMAL_END'),
                    now,
                ),
            )
            conn.commit()

    def set_gamerelay_quality(self, pid: int, quality_list: Any) -> List[Dict[str, int]]:
        """Persist per-relay quality measurements from CMD_SET_GAMERELAY_QUALITY."""
        pid_i = int(pid)
        now = int(time.time())
        items = quality_list if isinstance(quality_list, list) else []
        with self.lock, self._connect() as conn:
            for entry in items:
                if not isinstance(entry, dict):
                    continue
                try:
                    gr_idx = int(entry.get('gamerelay_index', 0) or 0)
                except (TypeError, ValueError):
                    gr_idx = 0
                try:
                    quality = int(entry.get('quality', DEFAULT_GAMERELAY_QUALITY) or 0)
                except (TypeError, ValueError):
                    quality = DEFAULT_GAMERELAY_QUALITY
                try:
                    last_upd = int(entry.get('last_update', 0) or 0)
                except (TypeError, ValueError):
                    last_upd = 0
                if last_upd <= 0:
                    last_upd = now
                conn.execute(
                    """
                    INSERT INTO tp_gamerelay_quality (pid, gamerelay_index, quality, last_update)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(pid, gamerelay_index) DO UPDATE SET
                        quality = excluded.quality,
                        last_update = excluded.last_update
                    """,
                    (pid_i, gr_idx, quality, last_upd),
                )
            conn.commit()
            rows = conn.execute(
                """
                SELECT gamerelay_index, quality, last_update
                FROM tp_gamerelay_quality
                WHERE pid = ?
                ORDER BY gamerelay_index ASC
                """,
                (pid_i,),
            ).fetchall()
            return [
                {
                    'gamerelay_index': int(r['gamerelay_index']),
                    'quality': int(r['quality']),
                    'last_update': int(r['last_update']),
                }
                for r in rows
            ]

    def get_gamerelay_quality_list(self, pid: int) -> List[Dict[str, int]]:
        with self.lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT gamerelay_index, quality, last_update
                FROM tp_gamerelay_quality
                WHERE pid = ?
                ORDER BY gamerelay_index ASC
                """,
                (int(pid),),
            ).fetchall()
            return [
                {
                    'gamerelay_index': int(r['gamerelay_index']),
                    'quality': int(r['quality']),
                    'last_update': int(r['last_update']),
                }
                for r in rows
            ]

    def is_player_quality_bad(
        self,
        pid: int,
        threshold: int = GAMERELAY_QUALITY_THRESHOLD_2,
    ) -> bool:
        with self.lock, self._connect() as conn:
            row = conn.execute(
                'SELECT MAX(quality) AS max_q FROM tp_gamerelay_quality WHERE pid = ?',
                (int(pid),),
            ).fetchone()
            if row is None or row['max_q'] is None:
                return False
            return int(row['max_q']) > int(threshold)

    def record_gamerelay_match_quality(self, pid: int, match_quality: Any) -> None:
        with self.lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO tp_gamerelay_match_quality (pid, match_quality, measured_at)
                VALUES (?, ?, ?)
                """,
                (int(pid), str(match_quality if match_quality is not None else ''), int(time.time())),
            )
            conn.commit()
