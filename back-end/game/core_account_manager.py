"""
Core Infrastructure, Account Persistence, Manner/Courtesy, Anti-Cheat, Follow & Avatar SQLite Manager
for PES 2018 (PS3).

Schema and enum values are verified against /EBOOT.ELF (Patch 1.05.02) via Ghidra MCP:
  - CMD_GET_GP_ACHIEVEMENT   0x01542010 (.rodata 0x022f43a0..0x022f43f8, 0x022f1388)
      req: pid
      resp: result, all_gp, all_achievement_bit_array (16 ints), pes_point
  - CMD_SET_GP_ACHIEVEMENT   0x015e13d8 (.rodata 0x022fd2b8..0x022fd320)
      req: pid, new_achievement_bit_array (16 ints)
      resp: result, all_gp, all_achievement_bit_array (16 ints)
  - CMD_SEND_ABNORMALEND     req=0x015c243c resp=0x015c2c24 (.rodata 0x022fba04..0x022fbd60)
      req: pid, reason, mode, phase, side, home_score, away_score, home_team_id, away_team_id,
           is_cheat, abnormalend_reason, communication_time, link_type, rtt_max/mean/var,
           rx_packet_loss_rate_max/mean, rx_recently_packet_loss_rate_max/mean,
           receive_idle_time, transport_rtt_max/mean/var, cursor_data_list, valid_controller
      resp: result
  - CMD_CHECK_CHEAT          req=0x0150c0a0 resp=0x0150c808 (.rodata 0x022f160c..0x022f16c8)
      req: pid, dlc_version, dlc_type, param_check_sum, entry_check_sum
      resp: result (NOERR or ERR_CHEAT 0x0227caa8)
  - CMD_GET_MANNER_WARN      req=0x01548114 resp=0x015485b8; OnRecv=0x00b724fc..0x00b728c0
      req: pid
      resp: result, warn_kind in {'NONE', 'DOWN_B', 'A_TO_B', 'DOWN_C', 'STILL_C'}
        (verified strings @ 0x02272230..0x02272248)
  - CMD_SET_AVATAR           req=0x015d4934 resp=0x015d5034 (.rodata 0x022fc85c..0x022fc8b8)
      req: pid, avatar_data_size, avatar_data, avatar_md5
      resp: result
  - CMD_GET_AVATAR_HTTP      req=0x0161847c resp=0x01618b9c (.rodata 0x022ff8f0..0x022ff990, urltype=AVATAR)
      req: msgid, rqid, urltype, client, pid
      resp: result, avatar_data_size, avatar_data, avatar_md5
  - CMD_GET_AVATAR           0x0227d9d8 (table-only @ 0x02280f6c; forward-compatible NCL fallback)
  - CMD_FOLLOW_USER          0x0227d9b0 / ERR_FOLLOW_USER_LOCKED 0x0227d9c0
  - CMD_GET_FOLLOW_LIST      0x0227e0a0
  - CMD_LOCK_FOLLOW_USER     0x0227f550
      (Follow commands have 0 callers in PS3 /EBOOT.ELF .text; implemented as forward-compatible SQLite handlers.)
"""

import base64
import contextlib
import hashlib
import json
import os
import sqlite3
import threading
import time
from typing import Any, Dict, List, Optional

from config.config import DATABASE_CONFIG


DEFAULT_INITIAL_GP = 10000
DEFAULT_ACHIEVEMENT_WORDS = 16
DEFAULT_GP_PER_NEW_BIT = 500
MAX_AVATAR_BYTES = 512 * 1024  # 512 KB safety cap
MANNER_WINDOW_SIZE = 10
VALID_MANNER_GRADES = ('AAA', 'AA', 'A', 'B', 'C')
VALID_WARN_KINDS = ('NONE', 'DOWN_B', 'A_TO_B', 'DOWN_C', 'STILL_C')


def _safe_int(val: Any, default: int = 0) -> int:
    if isinstance(val, bool):
        return int(val)
    if isinstance(val, int):
        return val
    try:
        return int(str(val).strip())
    except (TypeError, ValueError):
        return default


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def _normalize_bits(raw: Any) -> List[int]:
    if not isinstance(raw, list):
        return [0] * DEFAULT_ACHIEVEMENT_WORDS
    out: List[int] = []
    for item in raw[:DEFAULT_ACHIEVEMENT_WORDS]:
        out.append(_safe_int(item, 0) & 0xFFFFFFFF)
    while len(out) < DEFAULT_ACHIEVEMENT_WORDS:
        out.append(0)
    return out


class CoreAccountManager:
    """Persistent SQLite WAL storage for GP/achievements, courtesy/manner, anti-cheat, follow list, and avatars."""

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
        default_bits_json = json.dumps([0] * DEFAULT_ACHIEVEMENT_WORDS)
        with self.lock, self._connect() as conn:
            conn.executescript(
                f"""
                CREATE TABLE IF NOT EXISTS core_gp_achievements (
                    pid INTEGER PRIMARY KEY,
                    all_gp INTEGER NOT NULL DEFAULT {DEFAULT_INITIAL_GP},
                    pes_point INTEGER NOT NULL DEFAULT 0,
                    achievement_bits_json TEXT NOT NULL DEFAULT '{default_bits_json}',
                    updated_at INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS core_manner_stats (
                    pid INTEGER PRIMARY KEY,
                    total_matches INTEGER NOT NULL DEFAULT 0,
                    normal_ends INTEGER NOT NULL DEFAULT 0,
                    abnormal_ends INTEGER NOT NULL DEFAULT 0,
                    cheat_flags INTEGER NOT NULL DEFAULT 0,
                    is_banned INTEGER NOT NULL DEFAULT 0,
                    recent_window_json TEXT NOT NULL DEFAULT '[]',
                    manner_grade TEXT NOT NULL DEFAULT 'A',
                    pending_warn_kind TEXT NOT NULL DEFAULT 'NONE',
                    updated_at INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS core_abnormal_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    pid INTEGER NOT NULL,
                    mode TEXT NOT NULL DEFAULT '',
                    phase TEXT NOT NULL DEFAULT '',
                    reason TEXT NOT NULL DEFAULT '',
                    abnormalend_reason TEXT NOT NULL DEFAULT '',
                    is_cheat INTEGER NOT NULL DEFAULT 0,
                    rtt_mean REAL NOT NULL DEFAULT 0,
                    loss_mean REAL NOT NULL DEFAULT 0,
                    created_at INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS core_cheat_checks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    pid INTEGER NOT NULL,
                    dlc_version TEXT NOT NULL DEFAULT '',
                    dlc_type TEXT NOT NULL DEFAULT '',
                    param_check_sum TEXT NOT NULL DEFAULT '',
                    entry_check_sum TEXT NOT NULL DEFAULT '',
                    result TEXT NOT NULL DEFAULT 'NOERR',
                    created_at INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS core_follows (
                    follower_pid INTEGER NOT NULL,
                    target_pid INTEGER NOT NULL,
                    target_name TEXT NOT NULL DEFAULT '',
                    created_at INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (follower_pid, target_pid)
                );

                CREATE TABLE IF NOT EXISTS core_follow_settings (
                    pid INTEGER PRIMARY KEY,
                    is_locked INTEGER NOT NULL DEFAULT 0,
                    updated_at INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS core_avatars (
                    pid INTEGER PRIMARY KEY,
                    avatar_data_size INTEGER NOT NULL DEFAULT 0,
                    avatar_data TEXT NOT NULL DEFAULT '',
                    avatar_md5 TEXT NOT NULL DEFAULT '',
                    updated_at INTEGER NOT NULL DEFAULT 0
                );
                """
            )
            conn.commit()

    # ------------------------------------------------------------------
    # 1. GP & Achievements
    # ------------------------------------------------------------------
    def _ensure_gp_unlocked(self, conn: sqlite3.Connection, pid: int) -> sqlite3.Row:
        row = conn.execute(
            'SELECT * FROM core_gp_achievements WHERE pid = ?',
            (int(pid),),
        ).fetchone()
        if row is None:
            now = int(time.time())
            conn.execute(
                """
                INSERT INTO core_gp_achievements (pid, all_gp, pes_point, achievement_bits_json, updated_at)
                VALUES (?, ?, 0, ?, ?)
                """,
                (int(pid), DEFAULT_INITIAL_GP, json.dumps([0] * DEFAULT_ACHIEVEMENT_WORDS), now),
            )
            row = conn.execute(
                'SELECT * FROM core_gp_achievements WHERE pid = ?',
                (int(pid),),
            ).fetchone()
        return row

    def get_gp_achievement(self, pid: int) -> Dict[str, Any]:
        with self.lock, self._connect() as conn:
            row = self._ensure_gp_unlocked(conn, pid)
            conn.commit()
            try:
                bits = _normalize_bits(json.loads(row['achievement_bits_json']))
            except (TypeError, ValueError, json.JSONDecodeError):
                bits = [0] * DEFAULT_ACHIEVEMENT_WORDS
            return {
                'all_gp': int(row['all_gp']),
                'all_achievement_bit_array': bits,
                'pes_point': int(row['pes_point']),
            }

    def set_gp_achievement(
        self,
        pid: int,
        new_bits: Any,
        gp_per_new_bit: int = DEFAULT_GP_PER_NEW_BIT,
    ) -> Dict[str, Any]:
        with self.lock, self._connect() as conn:
            row = self._ensure_gp_unlocked(conn, pid)
            try:
                cur_bits = _normalize_bits(json.loads(row['achievement_bits_json']))
            except (TypeError, ValueError, json.JSONDecodeError):
                cur_bits = [0] * DEFAULT_ACHIEVEMENT_WORDS

            if isinstance(new_bits, list) and len(new_bits) > 0:
                incoming = _normalize_bits(new_bits)
            else:
                incoming = [0] * DEFAULT_ACHIEVEMENT_WORDS

            merged: List[int] = []
            newly_unlocked = 0
            for old_w, inc_w in zip(cur_bits, incoming):
                new_only = (inc_w & ~old_w) & 0xFFFFFFFF
                newly_unlocked += bin(new_only).count('1')
                merged.append((old_w | inc_w) & 0xFFFFFFFF)

            new_gp = int(row['all_gp']) + (newly_unlocked * max(0, int(gp_per_new_bit)))
            now = int(time.time())
            conn.execute(
                """
                UPDATE core_gp_achievements
                SET all_gp = ?, achievement_bits_json = ?, updated_at = ?
                WHERE pid = ?
                """,
                (new_gp, json.dumps(merged), now, int(pid)),
            )
            conn.commit()
            return {
                'all_gp': new_gp,
                'all_achievement_bit_array': merged,
                'pes_point': int(row['pes_point']),
                'newly_unlocked_bits': newly_unlocked,
            }

    def add_gp(self, pid: int, delta_gp: int, delta_pes_point: int = 0) -> Dict[str, Any]:
        with self.lock, self._connect() as conn:
            row = self._ensure_gp_unlocked(conn, pid)
            new_gp = max(0, int(row['all_gp']) + int(delta_gp))
            new_pes = max(0, int(row['pes_point']) + int(delta_pes_point))
            now = int(time.time())
            conn.execute(
                """
                UPDATE core_gp_achievements
                SET all_gp = ?, pes_point = ?, updated_at = ?
                WHERE pid = ?
                """,
                (new_gp, new_pes, now, int(pid)),
            )
            conn.commit()
            try:
                bits = _normalize_bits(json.loads(row['achievement_bits_json']))
            except (TypeError, ValueError, json.JSONDecodeError):
                bits = [0] * DEFAULT_ACHIEVEMENT_WORDS
            return {
                'all_gp': new_gp,
                'all_achievement_bit_array': bits,
                'pes_point': new_pes,
            }

    # ------------------------------------------------------------------
    # 2. Courtesy / Manner Grade, Abnormal End & Anti-Cheat
    # ------------------------------------------------------------------
    def _ensure_manner_unlocked(self, conn: sqlite3.Connection, pid: int) -> sqlite3.Row:
        row = conn.execute(
            'SELECT * FROM core_manner_stats WHERE pid = ?',
            (int(pid),),
        ).fetchone()
        if row is None:
            now = int(time.time())
            conn.execute(
                """
                INSERT INTO core_manner_stats
                    (pid, total_matches, normal_ends, abnormal_ends, cheat_flags, is_banned,
                     recent_window_json, manner_grade, pending_warn_kind, updated_at)
                VALUES (?, 0, 0, 0, 0, 0, '[]', 'A', 'NONE', ?)
                """,
                (int(pid), now),
            )
            row = conn.execute(
                'SELECT * FROM core_manner_stats WHERE pid = ?',
                (int(pid),),
            ).fetchone()
        return row

    @staticmethod
    def _parse_window(raw_json: str) -> List[str]:
        try:
            data = json.loads(raw_json)
            if isinstance(data, list):
                return [str(x).upper() for x in data if str(x).upper() in ('N', 'A', 'C')][-MANNER_WINDOW_SIZE:]
        except (TypeError, ValueError, json.JSONDecodeError):
            pass
        return []

    @staticmethod
    def _compute_manner_grade(normal_ends: int, recent_window: List[str], cheat_flags: int = 0) -> str:
        if 'C' in recent_window:
            return 'C'
        n = len(recent_window)
        if n == 0:
            return 'A'
        abn = recent_window.count('A') + recent_window.count('C')
        rate = (n - abn) / float(n)
        if abn >= 2 and rate < 0.50:
            return 'C'
        if abn >= 2 and rate < 0.70:
            return 'B'
        if int(normal_ends) >= 10 and abn == 0:
            return 'AAA'
        if int(normal_ends) >= 5 and rate >= 0.90 and abn <= 1:
            return 'AA'
        return 'A'

    @staticmethod
    def _compute_warn_transition(old_grade: str, new_grade: str, is_bad_event: bool) -> str:
        if new_grade == 'C':
            return 'STILL_C' if old_grade == 'C' else 'DOWN_C'
        if new_grade == 'B' and old_grade == 'A':
            return 'A_TO_B'
        if new_grade == 'B' and old_grade in ('AAA', 'AA'):
            return 'DOWN_B'
        if is_bad_event and new_grade == 'B' and old_grade == 'B':
            return 'DOWN_B'
        return 'NONE'

    def _row_to_manner_dict(self, row: sqlite3.Row) -> Dict[str, Any]:
        return {
            'manner_grade': str(row['manner_grade']),
            'pending_warn_kind': str(row['pending_warn_kind']),
            'total_matches': int(row['total_matches']),
            'normal_ends': int(row['normal_ends']),
            'abnormal_ends': int(row['abnormal_ends']),
            'cheat_flags': int(row['cheat_flags']),
            'is_banned': bool(row['is_banned']),
            'recent_window': self._parse_window(row['recent_window_json']),
        }

    def get_manner_state(self, pid: int) -> Dict[str, Any]:
        with self.lock, self._connect() as conn:
            row = self._ensure_manner_unlocked(conn, pid)
            conn.commit()
            return self._row_to_manner_dict(row)

    def record_normal_match(self, pid: int) -> Dict[str, Any]:
        with self.lock, self._connect() as conn:
            row = self._ensure_manner_unlocked(conn, pid)
            window = self._parse_window(row['recent_window_json'])
            window.append('N')
            window = window[-MANNER_WINDOW_SIZE:]
            total_matches = int(row['total_matches']) + 1
            normal_ends = int(row['normal_ends']) + 1
            cheat_flags = int(row['cheat_flags'])
            new_grade = self._compute_manner_grade(normal_ends, window, cheat_flags)
            pending_warn = str(row['pending_warn_kind'])
            if new_grade in ('AAA', 'AA', 'A'):
                pending_warn = 'NONE'
            now = int(time.time())
            conn.execute(
                """
                UPDATE core_manner_stats
                SET total_matches = ?, normal_ends = ?, recent_window_json = ?,
                    manner_grade = ?, pending_warn_kind = ?, updated_at = ?
                WHERE pid = ?
                """,
                (total_matches, normal_ends, json.dumps(window), new_grade, pending_warn, now, int(pid)),
            )
            conn.commit()
            updated = self._ensure_manner_unlocked(conn, pid)
            return self._row_to_manner_dict(updated)

    def record_abnormal_end(self, pid: int, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        data = payload or {}
        reason = str(data.get('reason') or data.get('gameend_reason') or '')
        abn_reason = str(data.get('abnormalend_reason') or '')
        raw_cheat = data.get('is_cheat', '')
        is_cheat = (
            raw_cheat is True
            or raw_cheat == 1
            or str(raw_cheat).strip().upper() in ('YES', 'TRUE', '1')
            or reason.strip().upper() == 'CHEAT'
        )
        now = int(time.time())

        with self.lock, self._connect() as conn:
            row = self._ensure_manner_unlocked(conn, pid)
            conn.execute(
                """
                INSERT INTO core_abnormal_events
                    (pid, mode, phase, reason, abnormalend_reason, is_cheat, rtt_mean, loss_mean, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(pid),
                    str(data.get('mode') or ''),
                    str(data.get('phase') or ''),
                    reason,
                    abn_reason,
                    1 if is_cheat else 0,
                    _safe_float(data.get('rtt_mean'), 0.0),
                    _safe_float(data.get('rx_packet_loss_rate_mean'), 0.0),
                    now,
                ),
            )
            old_grade = str(row['manner_grade'])
            window = self._parse_window(row['recent_window_json'])
            window.append('C' if is_cheat else 'A')
            window = window[-MANNER_WINDOW_SIZE:]
            total_matches = int(row['total_matches']) + 1
            normal_ends = int(row['normal_ends'])
            abnormal_ends = int(row['abnormal_ends']) + 1
            cheat_flags = int(row['cheat_flags']) + (1 if is_cheat else 0)
            new_grade = self._compute_manner_grade(normal_ends, window, cheat_flags)
            warn_kind = self._compute_warn_transition(old_grade, new_grade, is_bad_event=True)
            conn.execute(
                """
                UPDATE core_manner_stats
                SET total_matches = ?, abnormal_ends = ?, cheat_flags = ?,
                    recent_window_json = ?, manner_grade = ?, pending_warn_kind = ?, updated_at = ?
                WHERE pid = ?
                """,
                (total_matches, abnormal_ends, cheat_flags, json.dumps(window), new_grade, warn_kind, now, int(pid)),
            )
            conn.commit()
            updated = self._ensure_manner_unlocked(conn, pid)
            return self._row_to_manner_dict(updated)

    def set_player_banned(self, pid: int, banned: bool) -> None:
        with self.lock, self._connect() as conn:
            self._ensure_manner_unlocked(conn, pid)
            conn.execute(
                'UPDATE core_manner_stats SET is_banned = ?, updated_at = ? WHERE pid = ?',
                (1 if banned else 0, int(time.time()), int(pid)),
            )
            conn.commit()

    def record_cheat_check(
        self,
        pid: int,
        dlc_version: str = '',
        dlc_type: str = '',
        param_check_sum: str = '',
        entry_check_sum: str = '',
    ) -> str:
        # Never block local patched PS3 checksums by default; only return ERR_CHEAT if explicitly banned.
        now = int(time.time())
        with self.lock, self._connect() as conn:
            row = self._ensure_manner_unlocked(conn, pid)
            result = 'ERR_CHEAT' if int(row['is_banned']) == 1 else 'NOERR'
            conn.execute(
                """
                INSERT INTO core_cheat_checks
                    (pid, dlc_version, dlc_type, param_check_sum, entry_check_sum, result, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (int(pid), str(dlc_version), str(dlc_type), str(param_check_sum), str(entry_check_sum), result, now),
            )
            conn.commit()
            return result

    def consume_manner_warn(self, pid: int) -> str:
        with self.lock, self._connect() as conn:
            row = self._ensure_manner_unlocked(conn, pid)
            grade = str(row['manner_grade'])
            pending = str(row['pending_warn_kind'])
            if pending not in VALID_WARN_KINDS:
                pending = 'NONE'
            if pending == 'NONE' and grade == 'C':
                conn.commit()
                return 'STILL_C'
            if pending in ('DOWN_B', 'A_TO_B', 'DOWN_C'):
                conn.execute(
                    "UPDATE core_manner_stats SET pending_warn_kind = 'NONE', updated_at = ? WHERE pid = ?",
                    (int(time.time()), int(pid)),
                )
                conn.commit()
                return pending
            conn.commit()
            return pending

    # ------------------------------------------------------------------
    # 3. Follow / Friend List (forward-compatible SQLite handlers)
    # ------------------------------------------------------------------
    def set_follow_lock(self, pid: int, is_locked: bool) -> bool:
        now = int(time.time())
        with self.lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO core_follow_settings (pid, is_locked, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(pid) DO UPDATE SET is_locked = excluded.is_locked, updated_at = excluded.updated_at
                """,
                (int(pid), 1 if is_locked else 0, now),
            )
            conn.commit()
            return bool(is_locked)

    def is_follow_locked(self, pid: int) -> bool:
        with self.lock, self._connect() as conn:
            row = conn.execute(
                'SELECT is_locked FROM core_follow_settings WHERE pid = ?',
                (int(pid),),
            ).fetchone()
            return bool(row and int(row['is_locked']) == 1)

    def follow_user(
        self,
        follower_pid: int,
        target_pid: int,
        is_follow: bool = True,
        target_name: str = '',
    ) -> str:
        fpid = int(follower_pid)
        tpid = int(target_pid)
        if tpid <= 0:
            return 'NOERR'
        with self.lock, self._connect() as conn:
            if is_follow:
                if fpid != tpid:
                    lock_row = conn.execute(
                        'SELECT is_locked FROM core_follow_settings WHERE pid = ?',
                        (tpid,),
                    ).fetchone()
                    if lock_row and int(lock_row['is_locked']) == 1:
                        return 'ERR_FOLLOW_USER_LOCKED'
                conn.execute(
                    """
                    INSERT INTO core_follows (follower_pid, target_pid, target_name, created_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(follower_pid, target_pid) DO UPDATE SET
                        target_name = CASE WHEN excluded.target_name != '' THEN excluded.target_name ELSE core_follows.target_name END
                    """,
                    (fpid, tpid, str(target_name or ''), int(time.time())),
                )
            else:
                conn.execute(
                    'DELETE FROM core_follows WHERE follower_pid = ? AND target_pid = ?',
                    (fpid, tpid),
                )
            conn.commit()
            return 'NOERR'

    def get_follow_list(self, follower_pid: int) -> List[Dict[str, Any]]:
        with self.lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT target_pid, target_name, created_at
                FROM core_follows
                WHERE follower_pid = ?
                ORDER BY created_at ASC, target_pid ASC
                """,
                (int(follower_pid),),
            ).fetchall()
            return [
                {
                    'pid': int(r['target_pid']),
                    'name': str(r['target_name']),
                    'created_at': int(r['created_at']),
                }
                for r in rows
            ]

    # ------------------------------------------------------------------
    # 4. Custom Avatar Upload & Fetch
    # ------------------------------------------------------------------
    def set_avatar(
        self,
        pid: int,
        avatar_data_size: int,
        avatar_data: Any,
        avatar_md5: str = '',
    ) -> Dict[str, Any]:
        if isinstance(avatar_data, (bytes, bytearray)):
            raw_bytes = bytes(avatar_data)[:MAX_AVATAR_BYTES]
            data_str = base64.b64encode(raw_bytes).decode('ascii')
            calc_size = len(raw_bytes)
            calc_md5 = hashlib.md5(raw_bytes).hexdigest()
        else:
            data_str = str(avatar_data or '')
            # Guard string size safely (allow base64 overhead over MAX_AVATAR_BYTES)
            max_str_len = int(MAX_AVATAR_BYTES * 4 / 3) + 64
            if len(data_str) > max_str_len:
                data_str = data_str[:max_str_len]
            raw_for_hash = data_str.encode('utf-8', errors='replace')
            calc_size = len(raw_for_hash)
            calc_md5 = hashlib.md5(raw_for_hash).hexdigest()

        final_size = int(avatar_data_size) if int(avatar_data_size or 0) > 0 else calc_size
        final_md5 = str(avatar_md5).strip() or calc_md5
        now = int(time.time())

        with self.lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO core_avatars (pid, avatar_data_size, avatar_data, avatar_md5, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(pid) DO UPDATE SET
                    avatar_data_size = excluded.avatar_data_size,
                    avatar_data = excluded.avatar_data,
                    avatar_md5 = excluded.avatar_md5,
                    updated_at = excluded.updated_at
                """,
                (int(pid), final_size, data_str, final_md5, now),
            )
            conn.commit()
            return {
                'avatar_data_size': final_size,
                'avatar_data': data_str,
                'avatar_md5': final_md5,
            }

    def get_avatar(self, pid: int) -> Dict[str, Any]:
        with self.lock, self._connect() as conn:
            row = conn.execute(
                'SELECT avatar_data_size, avatar_data, avatar_md5 FROM core_avatars WHERE pid = ?',
                (int(pid),),
            ).fetchone()
            if row is None:
                return {
                    'avatar_data_size': 0,
                    'avatar_data': '',
                    'avatar_md5': '',
                }
            return {
                'avatar_data_size': int(row['avatar_data_size']),
                'avatar_data': str(row['avatar_data']),
                'avatar_md5': str(row['avatar_md5']),
            }
