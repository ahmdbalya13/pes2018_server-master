"""
Online Competition (COMPLG) SQLite Manager for PES 2018 (PS3).

Schema, enum values, and field types are verified against /EBOOT.ELF
(Patch 1.05.02) via Ghidra MCP:
  - CMD_GET_COMPLG_LIST              resp=0x01528b74  (includes `condition` STR)
  - CMD_GET_COMPLG_INFO              resp=0x01526ed0  (`gametime` ARRAY[STR], `condition` STR)
  - CMD_GET_COMPLG_TEAM_DATA         resp=0x0153228c  (preserves raw MessagePack v4 member blobs)
  - CMD_GET_COMPLG_MYRESULTS         resp=0x0152aa58  (home/away: team_id, team_name, nested score map)
  - CMD_GET_COMPLG_PRE_RESULTS       resp=0x01530fb4  (includes `start_rank` INT32)
  - CMD_GET_COMPLG_GOALRANKING       resp=0x01525e7c  (includes `start_rank` INT32)
  - CMD_GET_COMPLG_ASSISTRANKING     resp=0x01523c10  (includes `start_rank` INT32)
  - CMD_GET_COMPLG_TEAMRANKING       resp=0x015333c0
  - CMD_REQWATCHL_COMPLG_MATCHLIST   resp=0x015bab4c  (home/away: team_id, team_name, nested score map)
  - CMD_GET_COMPLG_PLAYOFF_RESULTS   resp=0x0152ee40  (`banner_file_name`, `game_result_1..4`)
  - CMD_GET_COMPLG_TOURNAMENT        resp=0x01534148  (`match_count` STR, `game_result_1..4`)
  - CMD_GET_COMPLG_PLAYOFF_MATCH_NTL resp=0x0152c4f4  (`match_count` STR)
  - CMD_GET_COMPLG_COMMENDATION_DATA resp=0x01524e0c
  - CMD_WATCH_COMPLG_MATCH_START     resp=0x01609fbc  (`is_match_start` STR, `time_limit` INT32)
"""

import contextlib
import json
import os
import sqlite3
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from config.config import DATABASE_CONFIG
from network.ncl_codec import msgpack_decode_one, msgpack_encode_ncl_rpc


PLAYOFF_ROUND_LABELS: Dict[int, str] = {
    1: 'BEST16',
    2: 'BEST8',
    3: 'BEST4',
    4: 'FINAL',
}

PLAYOFF_LOSER_RANK: Dict[int, int] = {
    1: 16,
    2: 8,
    3: 4,
    4: 2,
}


def _to_int(val: Any, default: int = 0) -> int:
    if isinstance(val, bool):
        return int(val)
    if isinstance(val, int):
        return val
    try:
        return int(str(val).strip())
    except (TypeError, ValueError):
        return default


def _clean_members(raw_members: Optional[List[Any]]) -> List[Any]:
    """Strip any legacy corrupted strings containing U+FFFD while preserving exact binary blobs."""
    out: List[Any] = []
    for m in raw_members or []:
        if isinstance(m, str) and '\ufffd' in m:
            continue
        out.append(bytes(m) if isinstance(m, bytearray) else m)
    return out


def _encode_members_blob(members: List[Any]) -> bytes:
    """Encode member entries via MessagePack v4 so binary bytes survive SQLite restart intact."""
    clean = _clean_members(members)
    return msgpack_encode_ncl_rpc({'member': clean})


def _decode_members_blob(blob: Any) -> List[Any]:
    if not blob:
        return []
    try:
        obj, _ = msgpack_decode_one(bytes(blob), 0)
        if isinstance(obj, dict) and isinstance(obj.get('member'), list):
            return _clean_members(obj['member'])
    except Exception:
        return []
    return []


class OnlineCompetitionManager:
    """Persistent SQLite storage & Qualifying Round engine for PES 2018 Online Competition (COMPLG)."""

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
        try:
            yield conn
        finally:
            conn.close()

    def _init_db(self) -> None:
        now = int(time.time())
        with self.lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS complg_competitions (
                    compe_id INTEGER PRIMARY KEY,
                    compe_name TEXT NOT NULL,
                    compe_kind TEXT NOT NULL DEFAULT 'LEAGUE',
                    compe_license TEXT NOT NULL DEFAULT 'NO_LICENSE',
                    category TEXT NOT NULL DEFAULT 'KONAMI_CHAMPIONSHIP',
                    status TEXT NOT NULL DEFAULT 'STARTED',
                    entry_start_time INTEGER NOT NULL DEFAULT 0,
                    entry_end_time INTEGER NOT NULL DEFAULT 0,
                    match_start_time INTEGER NOT NULL DEFAULT 0,
                    match_end_time INTEGER NOT NULL DEFAULT 0,
                    compe_end_time INTEGER NOT NULL DEFAULT 0,
                    player_capacity INTEGER NOT NULL DEFAULT 1000,
                    guest_count INTEGER NOT NULL DEFAULT 0,
                    banner_file_name TEXT NOT NULL DEFAULT '',
                    use_national TEXT NOT NULL DEFAULT 'YES',
                    use_club TEXT NOT NULL DEFAULT 'YES',
                    gametime_json TEXT NOT NULL DEFAULT '["MIDDLE"]',
                    condition TEXT NOT NULL DEFAULT 'CONDITION_NORMAL',
                    is_coach_mode TEXT NOT NULL DEFAULT 'NO',
                    is_random_selection TEXT NOT NULL DEFAULT 'NO',
                    is_e_sports TEXT NOT NULL DEFAULT 'NO',
                    is_equalization TEXT NOT NULL DEFAULT 'NO',
                    is_myclub INTEGER NOT NULL DEFAULT 0,
                    usable_ball_pre_json TEXT NOT NULL DEFAULT '[19]',
                    usable_ball_playoff_json TEXT NOT NULL DEFAULT '[19]',
                    usable_ball_final_json TEXT NOT NULL DEFAULT '[19]',
                    champion_pid INTEGER NOT NULL DEFAULT 0,
                    champion_name TEXT NOT NULL DEFAULT '',
                    champion_team_id INTEGER NOT NULL DEFAULT 0,
                    champion_team_name TEXT NOT NULL DEFAULT '',
                    is_pre_end TEXT NOT NULL DEFAULT 'NO',
                    playoff_round TEXT NOT NULL DEFAULT 'NONE',
                    updated_at INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS complg_entries (
                    pid INTEGER NOT NULL,
                    is_myclub INTEGER NOT NULL DEFAULT 0,
                    compe_id INTEGER NOT NULL,
                    player_name TEXT NOT NULL DEFAULT '',
                    team_id INTEGER NOT NULL DEFAULT 101,
                    team_name TEXT NOT NULL DEFAULT '',
                    members_blob BLOB,
                    joined_at INTEGER NOT NULL DEFAULT 0,
                    updated_at INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(pid, is_myclub)
                );

                CREATE TABLE IF NOT EXISTS complg_standings (
                    compe_id INTEGER NOT NULL,
                    pid INTEGER NOT NULL,
                    player_name TEXT NOT NULL DEFAULT '',
                    team_id INTEGER NOT NULL DEFAULT 101,
                    team_name TEXT NOT NULL DEFAULT '',
                    win_count INTEGER NOT NULL DEFAULT 0,
                    lose_count INTEGER NOT NULL DEFAULT 0,
                    draw_count INTEGER NOT NULL DEFAULT 0,
                    point INTEGER NOT NULL DEFAULT 0,
                    score INTEGER NOT NULL DEFAULT 0,
                    loss INTEGER NOT NULL DEFAULT 0,
                    continuous_win INTEGER NOT NULL DEFAULT 0,
                    update_date INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(compe_id, pid)
                );

                CREATE TABLE IF NOT EXISTS complg_matches (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    compe_id INTEGER NOT NULL,
                    match_id INTEGER NOT NULL,
                    home_pid INTEGER NOT NULL,
                    home_name TEXT NOT NULL DEFAULT '',
                    home_team_id INTEGER NOT NULL DEFAULT 101,
                    home_team_name TEXT NOT NULL DEFAULT '',
                    home_rating INTEGER NOT NULL DEFAULT 400,
                    home_score_1st INTEGER NOT NULL DEFAULT 0,
                    home_score_2nd INTEGER NOT NULL DEFAULT 0,
                    home_score_ex1st INTEGER NOT NULL DEFAULT 0,
                    home_score_ex2nd INTEGER NOT NULL DEFAULT 0,
                    home_score_pk INTEGER NOT NULL DEFAULT 0,
                    away_pid INTEGER NOT NULL,
                    away_name TEXT NOT NULL DEFAULT '',
                    away_team_id INTEGER NOT NULL DEFAULT 101,
                    away_team_name TEXT NOT NULL DEFAULT '',
                    away_rating INTEGER NOT NULL DEFAULT 400,
                    away_score_1st INTEGER NOT NULL DEFAULT 0,
                    away_score_2nd INTEGER NOT NULL DEFAULT 0,
                    away_score_ex1st INTEGER NOT NULL DEFAULT 0,
                    away_score_ex2nd INTEGER NOT NULL DEFAULT 0,
                    away_score_pk INTEGER NOT NULL DEFAULT 0,
                    gameend_reason TEXT NOT NULL DEFAULT 'NORMAL_END',
                    game_phase TEXT NOT NULL DEFAULT 'FINISH',
                    game_count INTEGER NOT NULL DEFAULT 1,
                    played_at INTEGER NOT NULL DEFAULT 0,
                    UNIQUE(compe_id, match_id)
                );

                CREATE TABLE IF NOT EXISTS complg_player_stats (
                    compe_id INTEGER NOT NULL,
                    pid INTEGER NOT NULL,
                    player_name TEXT NOT NULL DEFAULT '',
                    team_id INTEGER NOT NULL DEFAULT 101,
                    team_name TEXT NOT NULL DEFAULT '',
                    goals INTEGER NOT NULL DEFAULT 0,
                    assists INTEGER NOT NULL DEFAULT 0,
                    yellow_cards INTEGER NOT NULL DEFAULT 0,
                    red_cards INTEGER NOT NULL DEFAULT 0,
                    injuries INTEGER NOT NULL DEFAULT 0,
                    updated_at INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(compe_id, pid)
                );

                CREATE TABLE IF NOT EXISTS complg_match_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    compe_id INTEGER NOT NULL,
                    match_id INTEGER NOT NULL DEFAULT 0,
                    event_type TEXT NOT NULL,
                    pid INTEGER NOT NULL DEFAULT 0,
                    side TEXT NOT NULL DEFAULT '',
                    gameplayer_id INTEGER NOT NULL DEFAULT 0,
                    assist_pid INTEGER NOT NULL DEFAULT 0,
                    assist_gameplayer_id INTEGER NOT NULL DEFAULT 0,
                    card_kind TEXT NOT NULL DEFAULT '',
                    injury_json TEXT NOT NULL DEFAULT '',
                    gtimer INTEGER NOT NULL DEFAULT 0,
                    created_at INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS complg_playoff_players (
                    compe_id INTEGER NOT NULL,
                    slot INTEGER NOT NULL,
                    pid INTEGER NOT NULL,
                    player_name TEXT NOT NULL DEFAULT '',
                    team_id INTEGER NOT NULL DEFAULT 101,
                    team_name TEXT NOT NULL DEFAULT '',
                    rating INTEGER NOT NULL DEFAULT 400,
                    pre_rank INTEGER NOT NULL DEFAULT 0,
                    last_result INTEGER NOT NULL DEFAULT 0,
                    nickname_id INTEGER NOT NULL DEFAULT 0,
                    is_eliminated INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(compe_id, slot)
                );

                CREATE TABLE IF NOT EXISTS complg_playoff_matches (
                    compe_id INTEGER NOT NULL,
                    round_no INTEGER NOT NULL,
                    match_idx INTEGER NOT NULL,
                    home_pid INTEGER NOT NULL DEFAULT 0,
                    away_pid INTEGER NOT NULL DEFAULT 0,
                    win_pid INTEGER NOT NULL DEFAULT 0,
                    is_end TEXT NOT NULL DEFAULT 'NO',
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
                    is_pk INTEGER NOT NULL DEFAULT 0,
                    is_draw INTEGER NOT NULL DEFAULT 0,
                    updated_at INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(compe_id, round_no, match_idx)
                );

                CREATE TABLE IF NOT EXISTS compev_competitions (
                    compe_id INTEGER PRIMARY KEY,
                    compe_mode TEXT NOT NULL DEFAULT 'ONLINE_CHALLENGE',
                    compe_name TEXT NOT NULL,
                    compe_kind TEXT NOT NULL DEFAULT 'ONLINE_CHALLENGE',
                    compe_license TEXT NOT NULL DEFAULT 'NO_LICENSE',
                    compe_start_time INTEGER NOT NULL DEFAULT 0,
                    compe_end_time INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'STARTED',
                    entry_type TEXT NOT NULL DEFAULT 'OPEN',
                    entry_national_id INTEGER NOT NULL DEFAULT 0,
                    entry_team_id INTEGER NOT NULL DEFAULT 0,
                    entry_player_num INTEGER NOT NULL DEFAULT 0,
                    entry_teamspirit_min INTEGER NOT NULL DEFAULT 0,
                    entry_teamspirit_max INTEGER NOT NULL DEFAULT 99,
                    entry_teamstrength_min INTEGER NOT NULL DEFAULT 0,
                    entry_teamstrength_max INTEGER NOT NULL DEFAULT 9999,
                    entry_coach_id INTEGER NOT NULL DEFAULT 0,
                    banner_file_name TEXT NOT NULL DEFAULT '',
                    ad_file_name TEXT NOT NULL DEFAULT '',
                    logo_file_name TEXT NOT NULL DEFAULT '',
                    compe_cpu_level TEXT NOT NULL DEFAULT 'NORMAL',
                    clear_match_num INTEGER NOT NULL DEFAULT 3,
                    clear_win_point INTEGER NOT NULL DEFAULT 4,
                    usable_ball_id INTEGER NOT NULL DEFAULT 19,
                    updated_at INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS compev_entries (
                    pid INTEGER NOT NULL,
                    compe_mode TEXT NOT NULL DEFAULT 'ONLINE_CHALLENGE',
                    compe_id INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'NOW_PLAY',
                    cleared_count INTEGER NOT NULL DEFAULT 0,
                    match_history_json TEXT NOT NULL DEFAULT '[]',
                    joined_at INTEGER NOT NULL DEFAULT 0,
                    updated_at INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(pid, compe_mode)
                );
                """
            )
            # Safe schema migration for DBs created before Fase 4
            existing_cols = {
                str(r[1])
                for r in conn.execute('PRAGMA table_info(complg_competitions)').fetchall()
            }
            if 'is_pre_end' not in existing_cols:
                conn.execute("ALTER TABLE complg_competitions ADD COLUMN is_pre_end TEXT NOT NULL DEFAULT 'NO'")
            if 'playoff_round' not in existing_cols:
                conn.execute("ALTER TABLE complg_competitions ADD COLUMN playoff_round TEXT NOT NULL DEFAULT 'NONE'")
            cnt = conn.execute('SELECT COUNT(*) FROM complg_competitions').fetchone()[0]
            if cnt == 0:
                entry_start = now - 3600
                entry_end = now + 30 * 86400
                match_start = now - 1800
                match_end = now + 30 * 86400
                compe_end = now + 31 * 86400
                seed_rows = [
                    (1, 'G442 LAN Cup', entry_start, entry_end, match_start, match_end, compe_end, now),
                    (2, 'G442 Championship', entry_start, entry_end, match_start, match_end, compe_end, now),
                ]
                conn.executemany(
                    """
                    INSERT INTO complg_competitions (
                        compe_id, compe_name, compe_kind, compe_license, category, status,
                        entry_start_time, entry_end_time, match_start_time, match_end_time,
                        compe_end_time, player_capacity, guest_count, banner_file_name,
                        use_national, use_club, gametime_json, condition,
                        is_coach_mode, is_random_selection, is_e_sports, is_equalization,
                        is_myclub, usable_ball_pre_json, usable_ball_playoff_json,
                        usable_ball_final_json, updated_at
                    ) VALUES (
                        ?, ?, 'LEAGUE', 'NO_LICENSE', 'KONAMI_CHAMPIONSHIP', 'STARTED',
                        ?, ?, ?, ?, ?, 1000, 0, '',
                        'YES', 'YES', '["MIDDLE"]', 'CONDITION_NORMAL',
                        'NO', 'NO', 'NO', 'NO',
                        0, '[19]', '[19]', '[19]', ?
                    )
                    """,
                    seed_rows,
                )
            ev_cnt = conn.execute('SELECT COUNT(*) FROM compev_competitions').fetchone()[0]
            if ev_cnt == 0:
                ev_start = now - 3600
                ev_end = now + 30 * 86400
                conn.executemany(
                    """
                    INSERT INTO compev_competitions (
                        compe_id, compe_mode, compe_name, compe_kind, compe_license,
                        compe_start_time, compe_end_time, status, clear_match_num,
                        clear_win_point, usable_ball_id, updated_at
                    ) VALUES (?, ?, ?, ?, 'NO_LICENSE', ?, ?, 'STARTED', ?, ?, 19, ?)
                    """,
                    [
                        (101, 'ONLINE_CHALLENGE', 'G442 Online Challenge Cup', 'ONLINE_CHALLENGE', ev_start, ev_end, 3, 4, now),
                        (102, 'VSCOM_CHALLENGE', 'G442 VS COM Challenge Cup', 'VSCOM_CHALLENGE', ev_start, ev_end, 3, 6, now),
                    ],
                )
            conn.commit()

    def _refresh_active_window_unlocked(self, conn: sqlite3.Connection, row: sqlite3.Row) -> Dict[str, Any]:
        """Keep seeded active competitions open across long-running LAN servers when < 2 entrants."""
        d = dict(row)
        now = int(time.time())
        if (
            str(d.get('status')) == 'STARTED'
            and str(d.get('is_pre_end') or 'NO') == 'NO'
            and self._count_entries_unlocked(conn, int(d['compe_id'])) < 2
            and (
                int(d.get('entry_end_time') or 0) <= now
                or int(d.get('match_end_time') or 0) <= now
            )
        ):
            d['entry_start_time'] = now - 3600
            d['entry_end_time'] = now + 30 * 86400
            d['match_start_time'] = now - 1800
            d['match_end_time'] = now + 30 * 86400
            d['compe_end_time'] = now + 31 * 86400
            d['updated_at'] = now
            conn.execute(
                """
                UPDATE complg_competitions
                SET entry_start_time = ?, entry_end_time = ?,
                    match_start_time = ?, match_end_time = ?,
                    compe_end_time = ?, updated_at = ?
                WHERE compe_id = ?
                """,
                (
                    d['entry_start_time'], d['entry_end_time'],
                    d['match_start_time'], d['match_end_time'],
                    d['compe_end_time'], now, d['compe_id'],
                ),
            )
            conn.commit()
        return d

    def _count_entries_unlocked(self, conn: sqlite3.Connection, compe_id: int) -> int:
        row = conn.execute(
            'SELECT COUNT(*) FROM complg_entries WHERE compe_id = ?',
            (int(compe_id),),
        ).fetchone()
        return int(row[0]) if row else 0

    def _parse_json_list(self, raw: Any, default: List[Any]) -> List[Any]:
        try:
            parsed = json.loads(raw) if isinstance(raw, str) else raw
            if isinstance(parsed, list):
                return parsed
        except Exception:
            pass
        return list(default)

    def _build_list_item(self, d: Dict[str, Any], player_num: int) -> Dict[str, Any]:
        return {
            'compe_license': str(d['compe_license']),
            'compe_id': int(d['compe_id']),
            'entry_start_time': int(d['entry_start_time']),
            'entry_end_time': int(d['entry_end_time']),
            'match_start_time': int(d['match_start_time']),
            'match_end_time': int(d['match_end_time']),
            'compe_end_time': int(d['compe_end_time']),
            'compe_name': str(d['compe_name']),
            'status': str(d['status']),
            'category': str(d['category']),
            'entry_limit': [],
            'entry_limit_division': [],
            'entry_limit_rating_min': 0,
            'entry_limit_rating_max': 99999,
            'entry_limit_team_level_min': 0,
            'entry_limit_team_level_max': 99999,
            'player_capacity': int(d['player_capacity']),
            'player_num': int(player_num),
            'guest_count': int(d['guest_count']),
            'banner_file_name': str(d['banner_file_name']),
            'is_coach_mode': str(d['is_coach_mode']),
            'is_random_selection': str(d['is_random_selection']),
            'condition': str(d['condition']),
        }

    def list_competitions(self, compe_list_kind: str = 'NOW_PLAY', compe_kind: str = '') -> List[Dict[str, Any]]:
        kind_filter = str(compe_list_kind or '').strip().upper()
        cat_filter = str(compe_kind or '').strip()
        now = int(time.time())
        result: List[Dict[str, Any]] = []
        with self.lock, self._connect() as conn:
            rows = conn.execute('SELECT * FROM complg_competitions ORDER BY compe_id ASC').fetchall()
            for row in rows:
                d = self._refresh_active_window_unlocked(conn, row)
                status = str(d['status']).upper()
                est = int(d['entry_start_time'])
                eet = int(d['entry_end_time'])

                if kind_filter in ('NOW_PLAY', ''):
                    if status not in ('STARTED', 'ENTRY_CLOSED'):
                        continue
                elif kind_filter == 'ENTRY_OK':
                    if not (status in ('CREATED', 'PERMITSTART', 'STARTED') and est <= now <= eet):
                        continue
                elif kind_filter == 'PLAN':
                    if not (status in ('CREATED', 'PERMITSTART') or est > now):
                        continue
                elif kind_filter in ('PAST', 'END'):
                    if status not in ('MATCH_CLOSED', 'END_PLAYOFF', 'CLEARED'):
                        continue
                else:
                    continue

                if cat_filter and cat_filter.upper() not in ('ALL', 'LEAGUE', 'NOTIMPLEMENT'):
                    cf = cat_filter.upper()
                    if str(d['category']).upper() != cf and str(d['compe_kind']).upper() != cf:
                        continue

                pnum = self._count_entries_unlocked(conn, int(d['compe_id']))
                result.append(self._build_list_item(d, pnum))
        return result

    def get_competition_info(self, compe_id: int) -> Dict[str, Any]:
        cid = _to_int(compe_id, 1) or 1
        with self.lock, self._connect() as conn:
            row = conn.execute('SELECT * FROM complg_competitions WHERE compe_id = ?', (cid,)).fetchone()
            if row is None:
                row = conn.execute('SELECT * FROM complg_competitions ORDER BY compe_id ASC LIMIT 1').fetchone()
            d = self._refresh_active_window_unlocked(conn, row)
            pnum = self._count_entries_unlocked(conn, int(d['compe_id']))

        gametime = [str(g) for g in self._parse_json_list(d.get('gametime_json'), ['MIDDLE'])]
        ball_pre = [int(b) for b in self._parse_json_list(d.get('usable_ball_pre_json'), [19])]
        ball_po = [int(b) for b in self._parse_json_list(d.get('usable_ball_playoff_json'), [19])]
        ball_fin = [int(b) for b in self._parse_json_list(d.get('usable_ball_final_json'), [19])]

        return {
            'compe_kind': str(d['compe_kind']),
            'compe_license': str(d['compe_license']),
            'compe_id': int(d['compe_id']),
            'entry_start_time': int(d['entry_start_time']),
            'entry_end_time': int(d['entry_end_time']),
            'match_start_time': int(d['match_start_time']),
            'match_end_time': int(d['match_end_time']),
            'compe_end_time': int(d['compe_end_time']),
            'compe_name': str(d['compe_name']),
            'status': str(d['status']),
            'category': str(d['category']),
            'entry_limit': [],
            'entry_limit_division': [],
            'entry_limit_rating_min': 0,
            'entry_limit_rating_max': 99999,
            'entry_limit_team_level_min': 0,
            'entry_limit_team_level_max': 99999,
            'player_capacity': int(d['player_capacity']),
            'player_num': int(pnum),
            'guest_count': int(d['guest_count']),
            'banner_file_name': str(d['banner_file_name']),
            'use_national': str(d['use_national']),
            'use_club': str(d['use_club']),
            'useable_team_size': 0,
            'useable_team_id': [],
            'ad_file_name': '',
            'logo_file_name': '',
            'usable_ball_pre_num': len(ball_pre),
            'usable_ball_pre_list': ball_pre,
            'usable_ball_playoff_num': len(ball_po),
            'usable_ball_playoff_list': ball_po,
            'usable_ball_final_num': len(ball_fin),
            'usable_ball_final_list': ball_fin,
            'gametime': gametime,
            'is_coach_mode': str(d['is_coach_mode']),
            'is_random_selection': str(d['is_random_selection']),
            'condition': str(d['condition']),
            'reward_list': [],
            'is_e_sports': str(d['is_e_sports']),
            'is_equalization': str(d['is_equalization']),
        }

    def get_my_entry_compe_id(self, pid: int, is_myclub: bool = False) -> int:
        with self.lock, self._connect() as conn:
            row = conn.execute(
                'SELECT compe_id FROM complg_entries WHERE pid = ? AND is_myclub = ?',
                (int(pid), 1 if is_myclub else 0),
            ).fetchone()
            return int(row['compe_id']) if row else 0

    def _ensure_standing_unlocked(
        self,
        conn: sqlite3.Connection,
        compe_id: int,
        pid: int,
        player_name: str,
        team_id: int = 101,
        team_name: str = '',
    ) -> None:
        cid, pid_i = int(compe_id or 1), int(pid)
        now = int(time.time())
        tname = str(team_name or player_name)
        row = conn.execute(
            'SELECT pid, team_id, team_name FROM complg_standings WHERE compe_id = ? AND pid = ?',
            (cid, pid_i),
        ).fetchone()
        if row is None:
            conn.execute(
                """
                INSERT INTO complg_standings (
                    compe_id, pid, player_name, team_id, team_name, update_date
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (cid, pid_i, str(player_name), int(team_id or 101), tname, now),
            )
        else:
            new_tid = int(team_id) if team_id else int(row['team_id'])
            new_tname = str(team_name) if team_name else str(row['team_name'] or player_name)
            conn.execute(
                """
                UPDATE complg_standings
                SET player_name = ?, team_id = ?, team_name = ?
                WHERE compe_id = ? AND pid = ?
                """,
                (str(player_name), new_tid, new_tname, cid, pid_i),
            )

    def join_competition(
        self,
        pid: int,
        player_name: str,
        compe_id: int,
        default_team_id: int = 101,
        default_team_name: str = '',
        is_myclub: bool = False,
    ) -> bool:
        """Register or re-enter player in compe_id. Returns True iff >=11 valid team members are saved."""
        pid_i = int(pid)
        cid = int(compe_id or 1)
        mc = 1 if is_myclub else 0
        now = int(time.time())
        with self.lock, self._connect() as conn:
            existing = conn.execute(
                'SELECT * FROM complg_entries WHERE pid = ? AND is_myclub = ?',
                (pid_i, mc),
            ).fetchone()
            if existing is not None and int(existing['compe_id']) == cid:
                team_id = int(existing['team_id'] or default_team_id or 101)
                team_name = str(existing['team_name'] or default_team_name or player_name)
                members_blob = existing['members_blob'] or _encode_members_blob([])
                conn.execute(
                    """
                    UPDATE complg_entries
                    SET player_name = ?, updated_at = ?
                    WHERE pid = ? AND is_myclub = ?
                    """,
                    (str(player_name), now, pid_i, mc),
                )
            else:
                team_id = int(default_team_id or 101)
                team_name = str(default_team_name or player_name)
                members_blob = _encode_members_blob([])
                conn.execute(
                    """
                    INSERT INTO complg_entries (
                        pid, is_myclub, compe_id, player_name, team_id, team_name,
                        members_blob, joined_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(pid, is_myclub) DO UPDATE SET
                        compe_id = excluded.compe_id,
                        player_name = excluded.player_name,
                        team_id = excluded.team_id,
                        team_name = excluded.team_name,
                        members_blob = excluded.members_blob,
                        joined_at = excluded.joined_at,
                        updated_at = excluded.updated_at
                    """,
                    (pid_i, mc, cid, str(player_name), team_id, team_name, members_blob, now, now),
                )
            self._ensure_standing_unlocked(conn, cid, pid_i, str(player_name), team_id, team_name)
            conn.commit()
            members = _decode_members_blob(members_blob)
            return len(members) >= 11

    def abstain_competition(self, pid: int, is_myclub: bool = False) -> int:
        pid_i = int(pid)
        mc = 1 if is_myclub else 0
        with self.lock, self._connect() as conn:
            row = conn.execute(
                'SELECT compe_id FROM complg_entries WHERE pid = ? AND is_myclub = ?',
                (pid_i, mc),
            ).fetchone()
            old_cid = int(row['compe_id']) if row else 0
            conn.execute('DELETE FROM complg_entries WHERE pid = ? AND is_myclub = ?', (pid_i, mc))
            if old_cid:
                conn.execute('DELETE FROM complg_standings WHERE compe_id = ? AND pid = ?', (old_cid, pid_i))
            conn.commit()
            return old_cid

    def set_team(
        self,
        pid: int,
        player_name: str,
        compe_id: int,
        team_id: int,
        team_name: str,
        members: List[Any],
        is_myclub: bool = False,
    ) -> List[Any]:
        pid_i = int(pid)
        mc = 1 if is_myclub else 0
        tid = int(team_id or 101)
        tname = str(team_name or player_name)
        clean = _clean_members(members)
        blob = _encode_members_blob(clean)
        now = int(time.time())
        with self.lock, self._connect() as conn:
            existing = conn.execute(
                'SELECT compe_id FROM complg_entries WHERE pid = ? AND is_myclub = ?',
                (pid_i, mc),
            ).fetchone()
            cid = int(compe_id or (existing['compe_id'] if existing else 1) or 1)
            conn.execute(
                """
                INSERT INTO complg_entries (
                    pid, is_myclub, compe_id, player_name, team_id, team_name,
                    members_blob, joined_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(pid, is_myclub) DO UPDATE SET
                    compe_id = excluded.compe_id,
                    player_name = excluded.player_name,
                    team_id = excluded.team_id,
                    team_name = excluded.team_name,
                    members_blob = excluded.members_blob,
                    updated_at = excluded.updated_at
                """,
                (pid_i, mc, cid, str(player_name), tid, tname, blob, now, now),
            )
            self._ensure_standing_unlocked(conn, cid, pid_i, str(player_name), tid, tname)
            conn.commit()
        return clean

    def get_team_data(self, pid: int, is_myclub: bool = False) -> Dict[str, Any]:
        pid_i = int(pid)
        mc = 1 if is_myclub else 0
        with self.lock, self._connect() as conn:
            row = conn.execute(
                'SELECT * FROM complg_entries WHERE pid = ? AND is_myclub = ?',
                (pid_i, mc),
            ).fetchone()
            if row is None and not is_myclub:
                return {'compe_id': 0, 'team_id': 101, 'team_name': '', 'member': []}
            if row is None:
                return {'compe_id': 0, 'team_id': 101, 'team_name': '', 'member': []}
            return {
                'compe_id': int(row['compe_id']),
                'team_id': int(row['team_id']),
                'team_name': str(row['team_name']),
                'member': _decode_members_blob(row['members_blob']),
            }

    def get_player_count(self, compe_id: int) -> int:
        with self.lock, self._connect() as conn:
            return self._count_entries_unlocked(conn, int(compe_id))

    def get_ranked_standings(self, compe_id: int) -> List[Dict[str, Any]]:
        cid = int(compe_id or 1)
        with self.lock, self._connect() as conn:
            entries = conn.execute(
                'SELECT pid, player_name, team_id, team_name FROM complg_entries WHERE compe_id = ?',
                (cid,),
            ).fetchall()
            changed = False
            for e in entries:
                exists = conn.execute(
                    'SELECT 1 FROM complg_standings WHERE compe_id = ? AND pid = ?',
                    (cid, int(e['pid'])),
                ).fetchone()
                if exists is None:
                    self._ensure_standing_unlocked(
                        conn, cid, int(e['pid']), str(e['player_name']),
                        int(e['team_id']), str(e['team_name']),
                    )
                    changed = True
            if changed:
                conn.commit()
            rows = conn.execute(
                """
                SELECT * FROM complg_standings
                WHERE compe_id = ?
                ORDER BY point DESC, (score - loss) DESC, score DESC, win_count DESC, pid ASC
                """,
                (cid,),
            ).fetchall()
            return [dict(r) for r in rows]

    def record_match_result(
        self,
        compe_id: int,
        match_id: int,
        home_pid: int,
        home_name: str,
        home_team_id: int,
        home_team_name: str,
        home_rating: int,
        away_pid: int,
        away_name: str,
        away_team_id: int,
        away_team_name: str,
        away_rating: int,
        home_score: int,
        away_score: int,
        gameend_reason: str = 'NORMAL_END',
        game_phase: str = 'FINISH',
        home_score_parts: Optional[Dict[str, int]] = None,
        away_score_parts: Optional[Dict[str, int]] = None,
    ) -> bool:
        """Idempotently record a completed competition match and update both players' standings."""
        cid = int(compe_id or 1)
        mid = int(match_id or 0)
        h_pid, a_pid = int(home_pid), int(away_pid)
        h_sc, a_sc = int(home_score), int(away_score)
        now = int(time.time())

        hp = home_score_parts or {}
        ap = away_score_parts or {}
        h_s1 = _to_int(hp.get('score_1st'), h_sc)
        h_s2 = _to_int(hp.get('score_2nd'), 0)
        h_ex1 = _to_int(hp.get('score_ex1st'), 0)
        h_ex2 = _to_int(hp.get('score_ex2nd'), 0)
        h_pk = _to_int(hp.get('score_pk'), 0)
        a_s1 = _to_int(ap.get('score_1st'), a_sc)
        a_s2 = _to_int(ap.get('score_2nd'), 0)
        a_ex1 = _to_int(ap.get('score_ex1st'), 0)
        a_ex2 = _to_int(ap.get('score_ex2nd'), 0)
        a_pk = _to_int(ap.get('score_pk'), 0)

        with self.lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO complg_matches (
                    compe_id, match_id,
                    home_pid, home_name, home_team_id, home_team_name, home_rating,
                    home_score_1st, home_score_2nd, home_score_ex1st, home_score_ex2nd, home_score_pk,
                    away_pid, away_name, away_team_id, away_team_name, away_rating,
                    away_score_1st, away_score_2nd, away_score_ex1st, away_score_ex2nd, away_score_pk,
                    gameend_reason, game_phase, game_count, played_at
                ) VALUES (
                    ?, ?,
                    ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?,
                    ?, ?, 1, ?
                )
                """,
                (
                    cid, mid,
                    h_pid, str(home_name), int(home_team_id or 101), str(home_team_name or home_name), int(home_rating or 400),
                    h_s1, h_s2, h_ex1, h_ex2, h_pk,
                    a_pid, str(away_name), int(away_team_id or 101), str(away_team_name or away_name), int(away_rating or 400),
                    a_s1, a_s2, a_ex1, a_ex2, a_pk,
                    str(gameend_reason or 'NORMAL_END'), str(game_phase or 'FINISH'), now,
                ),
            )
            if cur.rowcount == 0:
                return False

            self._ensure_standing_unlocked(conn, cid, h_pid, str(home_name), int(home_team_id or 101), str(home_team_name or home_name))
            self._ensure_standing_unlocked(conn, cid, a_pid, str(away_name), int(away_team_id or 101), str(away_team_name or away_name))

            if h_sc > a_sc:
                h_w, h_l, h_d, h_pt = 1, 0, 0, 3
                a_w, a_l, a_d, a_pt = 0, 1, 0, 0
                conn.execute(
                    """
                    UPDATE complg_standings
                    SET win_count = win_count + ?, lose_count = lose_count + ?,
                        draw_count = draw_count + ?, point = point + ?,
                        score = score + ?, loss = loss + ?,
                        continuous_win = continuous_win + 1, update_date = ?
                    WHERE compe_id = ? AND pid = ?
                    """,
                    (h_w, h_l, h_d, h_pt, h_sc, a_sc, now, cid, h_pid),
                )
                conn.execute(
                    """
                    UPDATE complg_standings
                    SET win_count = win_count + ?, lose_count = lose_count + ?,
                        draw_count = draw_count + ?, point = point + ?,
                        score = score + ?, loss = loss + ?,
                        continuous_win = 0, update_date = ?
                    WHERE compe_id = ? AND pid = ?
                    """,
                    (a_w, a_l, a_d, a_pt, a_sc, h_sc, now, cid, a_pid),
                )
            elif a_sc > h_sc:
                conn.execute(
                    """
                    UPDATE complg_standings
                    SET win_count = win_count + 1, point = point + 3,
                        score = score + ?, loss = loss + ?,
                        continuous_win = continuous_win + 1, update_date = ?
                    WHERE compe_id = ? AND pid = ?
                    """,
                    (a_sc, h_sc, now, cid, a_pid),
                )
                conn.execute(
                    """
                    UPDATE complg_standings
                    SET lose_count = lose_count + 1,
                        score = score + ?, loss = loss + ?,
                        continuous_win = 0, update_date = ?
                    WHERE compe_id = ? AND pid = ?
                    """,
                    (h_sc, a_sc, now, cid, h_pid),
                )
            else:
                for p_side, sc_for, sc_ag in ((h_pid, h_sc, a_sc), (a_pid, a_sc, h_sc)):
                    conn.execute(
                        """
                        UPDATE complg_standings
                        SET draw_count = draw_count + 1, point = point + 1,
                            score = score + ?, loss = loss + ?,
                            continuous_win = 0, update_date = ?
                        WHERE compe_id = ? AND pid = ?
                        """,
                        (sc_for, sc_ag, now, cid, p_side),
                    )
            conn.commit()
            return True

    def get_match_history(self, compe_id: int, pid: Optional[int] = None, limit: int = 20) -> List[Dict[str, Any]]:
        cid = int(compe_id or 1)
        lim = max(1, int(limit or 20))
        with self.lock, self._connect() as conn:
            if pid is not None:
                pid_i = int(pid)
                rows = conn.execute(
                    """
                    SELECT * FROM complg_matches
                    WHERE compe_id = ? AND (home_pid = ? OR away_pid = ?)
                    ORDER BY played_at DESC, id DESC
                    LIMIT ?
                    """,
                    (cid, pid_i, pid_i, lim),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM complg_matches
                    WHERE compe_id = ?
                    ORDER BY played_at DESC, id DESC
                    LIMIT ?
                    """,
                    (cid, lim),
                ).fetchall()
            return [dict(r) for r in rows]

    def get_team_ranking(self, compe_id: int) -> List[Dict[str, Any]]:
        ranked = self.get_ranked_standings(compe_id)
        team_counts: Dict[int, Dict[str, Any]] = {}
        for r in ranked:
            tid = int(r['team_id'])
            tc = team_counts.setdefault(tid, {'team_id': tid, 'team_name': str(r['team_name']), 'user_num': 0})
            tc['user_num'] += 1
        t_list = sorted(team_counts.values(), key=lambda x: (-x['user_num'], x['team_id']))
        for idx, item in enumerate(t_list, start=1):
            item['rank'] = idx
        return t_list

    def get_commendation_data(self, compe_id: int) -> Dict[str, Any]:
        cid = int(compe_id or 1)
        info = self.get_competition_info(cid)
        with self.lock, self._connect() as conn:
            comp_row = conn.execute(
                'SELECT champion_pid, champion_name, champion_team_id, champion_team_name FROM complg_competitions WHERE compe_id = ?',
                (cid,),
            ).fetchone()
        if comp_row and int(comp_row['champion_pid'] or 0) > 0:
            return {
                'compe_name': info['compe_name'],
                'pid': int(comp_row['champion_pid']),
                'name': str(comp_row['champion_name']),
                'team_id': int(comp_row['champion_team_id'] or 101),
                'team_name': str(comp_row['champion_team_name'] or comp_row['champion_name']),
            }
        ranked = self.get_ranked_standings(cid)
        if ranked:
            top = ranked[0]
            return {
                'compe_name': info['compe_name'],
                'pid': int(top['pid']),
                'name': str(top['player_name']),
                'team_id': int(top['team_id'] or 101),
                'team_name': str(top['team_name'] or top['player_name']),
            }
        return {
            'compe_name': info['compe_name'],
            'pid': 0,
            'name': '',
            'team_id': 0,
            'team_name': '',
        }

    # ------------------------------------------------------------------
    # FASE 3: Match Events (Goals / Assists / Cards / Injuries) & Rankings
    # ------------------------------------------------------------------
    def _upsert_player_stat_unlocked(
        self,
        conn: sqlite3.Connection,
        compe_id: int,
        pid: int,
        player_name: str = '',
        delta_goals: int = 0,
        delta_assists: int = 0,
        delta_yellow: int = 0,
        delta_red: int = 0,
        delta_injury: int = 0,
    ) -> None:
        if pid <= 0:
            return
        cid, pid_i = int(compe_id or 1), int(pid)
        now = int(time.time())
        st = conn.execute(
            'SELECT player_name, team_id, team_name FROM complg_standings WHERE compe_id = ? AND pid = ?',
            (cid, pid_i),
        ).fetchone()
        p_name = str(player_name or (st['player_name'] if st else f'PS3_{pid_i}'))
        t_id = int(st['team_id']) if st else 101
        t_name = str(st['team_name']) if st else p_name
        conn.execute(
            """
            INSERT INTO complg_player_stats (
                compe_id, pid, player_name, team_id, team_name,
                goals, assists, yellow_cards, red_cards, injuries, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(compe_id, pid) DO UPDATE SET
                player_name = CASE WHEN excluded.player_name != '' THEN excluded.player_name ELSE complg_player_stats.player_name END,
                team_id = excluded.team_id,
                team_name = excluded.team_name,
                goals = complg_player_stats.goals + excluded.goals,
                assists = complg_player_stats.assists + excluded.assists,
                yellow_cards = complg_player_stats.yellow_cards + excluded.yellow_cards,
                red_cards = complg_player_stats.red_cards + excluded.red_cards,
                injuries = complg_player_stats.injuries + excluded.injuries,
                updated_at = excluded.updated_at
            """,
            (cid, pid_i, p_name, t_id, t_name, delta_goals, delta_assists, delta_yellow, delta_red, delta_injury, now),
        )

    def _update_member_stat_unlocked(
        self,
        conn: sqlite3.Connection,
        pid: int,
        gameplayer_id: int,
        delta_goal: int = 0,
        delta_assist: int = 0,
        card_kind: str = '',
        injury_data: Any = None,
        is_myclub: bool = False,
    ) -> bool:
        """Update a footballer's stats inside complg_entries.members_blob without corrupting other blobs."""
        gp_id = int(gameplayer_id or 0)
        if pid <= 0 or gp_id <= 0:
            return False
        pid_i = int(pid)
        mc = 1 if is_myclub else 0
        row = conn.execute(
            'SELECT members_blob FROM complg_entries WHERE pid = ? AND is_myclub = ?',
            (pid_i, mc),
        ).fetchone()
        if row is None or not row['members_blob']:
            return False

        members = _decode_members_blob(row['members_blob'])
        if not members:
            return False

        ck = str(card_kind or '').upper()
        updated = False
        new_members: List[Any] = []
        for entry in members:
            is_raw_bytes = isinstance(entry, (bytes, bytearray))
            m_obj: Any = None
            if is_raw_bytes:
                try:
                    decoded, consumed = msgpack_decode_one(bytes(entry), 0)
                    if isinstance(decoded, dict) and consumed == len(entry):
                        m_obj = decoded
                except Exception:
                    m_obj = None
            elif isinstance(entry, dict):
                m_obj = dict(entry)

            if isinstance(m_obj, dict) and _to_int(m_obj.get('gameplayer_id'), -1) == gp_id:
                if delta_goal:
                    m_obj['goal'] = _to_int(m_obj.get('goal'), 0) + int(delta_goal)
                if delta_assist:
                    m_obj['assist'] = _to_int(m_obj.get('assist'), 0) + int(delta_assist)
                if 'YELLOW' in ck:
                    m_obj['now_yellow_card_count'] = _to_int(m_obj.get('now_yellow_card_count'), 0) + 1
                    m_obj['total_yellow_card'] = _to_int(m_obj.get('total_yellow_card'), 0) + 1
                elif 'RED' in ck:
                    m_obj['now_red_card_count'] = _to_int(m_obj.get('now_red_card_count'), 0) + 1
                    m_obj['total_red_card'] = _to_int(m_obj.get('total_red_card'), 0) + 1
                if injury_data is not None:
                    was_inj_bytes = isinstance(m_obj.get('injury_data'), (bytes, bytearray))
                    if isinstance(injury_data, dict):
                        m_obj['injury_data'] = msgpack_encode_ncl_rpc(injury_data) if was_inj_bytes else injury_data
                    elif isinstance(injury_data, (bytes, bytearray)):
                        m_obj['injury_data'] = bytes(injury_data)
                new_members.append(msgpack_encode_ncl_rpc(m_obj) if is_raw_bytes else m_obj)
                updated = True
            else:
                new_members.append(entry)

        if updated:
            conn.execute(
                'UPDATE complg_entries SET members_blob = ?, updated_at = ? WHERE pid = ? AND is_myclub = ?',
                (_encode_members_blob(new_members), int(time.time()), pid_i, mc),
            )
        return updated

    def record_goal_event(
        self,
        compe_id: int,
        match_id: int,
        goal_pid: int,
        goal_name: str = '',
        goal_gameplayer_id: int = 0,
        assist_pid: int = 0,
        assist_name: str = '',
        assist_gameplayer_id: int = 0,
        goal_side: str = '',
        gtimer: int = 0,
    ) -> None:
        cid = int(compe_id or 1)
        now = int(time.time())
        with self.lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO complg_match_events (
                    compe_id, match_id, event_type, pid, side,
                    gameplayer_id, assist_pid, assist_gameplayer_id, gtimer, created_at
                ) VALUES (?, ?, 'GOAL', ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cid, int(match_id or 0), int(goal_pid or 0), str(goal_side or ''),
                    int(goal_gameplayer_id or 0), int(assist_pid or 0),
                    int(assist_gameplayer_id or 0), int(gtimer or 0), now,
                ),
            )
            if goal_pid and int(goal_pid) > 0:
                self._upsert_player_stat_unlocked(conn, cid, int(goal_pid), goal_name, delta_goals=1)
                self._update_member_stat_unlocked(conn, int(goal_pid), int(goal_gameplayer_id or 0), delta_goal=1)
            if assist_pid and int(assist_pid) > 0:
                self._upsert_player_stat_unlocked(conn, cid, int(assist_pid), assist_name, delta_assists=1)
                self._update_member_stat_unlocked(conn, int(assist_pid), int(assist_gameplayer_id or 0), delta_assist=1)
            conn.commit()

    def record_foul_event(
        self,
        compe_id: int,
        match_id: int,
        card_pid: int = 0,
        card_name: str = '',
        card_gameplayer_id: int = 0,
        card_kind: str = '',
        injury_pid: int = 0,
        injury_name: str = '',
        injury_gameplayer_id: int = 0,
        injury_data: Any = None,
        gtimer: int = 0,
    ) -> None:
        cid = int(compe_id or 1)
        ck = str(card_kind or '').upper()
        now = int(time.time())
        inj_json = ''
        if isinstance(injury_data, dict):
            inj_json = json.dumps(injury_data)
        elif isinstance(injury_data, (bytes, bytearray)):
            inj_json = bytes(injury_data).hex()
        with self.lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO complg_match_events (
                    compe_id, match_id, event_type, pid, gameplayer_id,
                    card_kind, injury_json, gtimer, created_at
                ) VALUES (?, ?, 'FOUL', ?, ?, ?, ?, ?, ?)
                """,
                (
                    cid, int(match_id or 0),
                    int(card_pid or injury_pid or 0),
                    int(card_gameplayer_id or injury_gameplayer_id or 0),
                    ck, inj_json, int(gtimer or 0), now,
                ),
            )
            if card_pid and int(card_pid) > 0 and ck:
                dy = 1 if 'YELLOW' in ck else 0
                dr = 1 if 'RED' in ck else 0
                if dy or dr:
                    self._upsert_player_stat_unlocked(conn, cid, int(card_pid), card_name, delta_yellow=dy, delta_red=dr)
                    self._update_member_stat_unlocked(conn, int(card_pid), int(card_gameplayer_id or 0), card_kind=ck)
            if injury_pid and int(injury_pid) > 0:
                self._upsert_player_stat_unlocked(conn, cid, int(injury_pid), injury_name, delta_injury=1)
                self._update_member_stat_unlocked(
                    conn, int(injury_pid), int(injury_gameplayer_id or 0),
                    injury_data=injury_data,
                )
            conn.commit()

    def get_goal_ranking(self, compe_id: int, start_rank: int = 1, get_count: int = 50) -> Tuple[int, List[Dict[str, Any]]]:
        cid = int(compe_id or 1)
        sr = max(1, int(start_rank or 1))
        cnt = max(1, int(get_count or 50))
        with self.lock, self._connect() as conn:
            standings = {
                int(r['pid']): dict(r)
                for r in conn.execute('SELECT * FROM complg_standings WHERE compe_id = ?', (cid,)).fetchall()
            }
            stats = {
                int(r['pid']): dict(r)
                for r in conn.execute('SELECT * FROM complg_player_stats WHERE compe_id = ?', (cid,)).fetchall()
            }
        all_pids = set(standings.keys()) | set(stats.keys())
        rows: List[Dict[str, Any]] = []
        for pid_i in all_pids:
            st = standings.get(pid_i) or {}
            ps = stats.get(pid_i) or {}
            score_val = max(int(st.get('score') or 0), int(ps.get('goals') or 0))
            rows.append({
                'pid': pid_i,
                'player_name': str(ps.get('player_name') or st.get('player_name') or f'PS3_{pid_i}'),
                'team_id': int(ps.get('team_id') or st.get('team_id') or 101),
                'team_name': str(ps.get('team_name') or st.get('team_name') or ''),
                'score': score_val,
            })
        rows.sort(key=lambda x: (-x['score'], x['pid']))
        for idx, item in enumerate(rows, start=1):
            item['rank'] = idx
        return len(rows), rows[sr - 1 : sr - 1 + cnt]

    def get_assist_ranking(self, compe_id: int, start_rank: int = 1, get_count: int = 50) -> Tuple[int, List[Dict[str, Any]]]:
        cid = int(compe_id or 1)
        sr = max(1, int(start_rank or 1))
        cnt = max(1, int(get_count or 50))
        with self.lock, self._connect() as conn:
            standings = {
                int(r['pid']): dict(r)
                for r in conn.execute('SELECT * FROM complg_standings WHERE compe_id = ?', (cid,)).fetchall()
            }
            stats = conn.execute(
                'SELECT * FROM complg_player_stats WHERE compe_id = ? AND assists > 0 ORDER BY assists DESC, pid ASC',
                (cid,),
            ).fetchall()
        rows: List[Dict[str, Any]] = []
        for idx, r in enumerate(stats, start=1):
            pid_i = int(r['pid'])
            st = standings.get(pid_i) or {}
            rows.append({
                'rank': idx,
                'pid': pid_i,
                'player_name': str(r['player_name'] or st.get('player_name') or f'PS3_{pid_i}'),
                'team_id': int(r['team_id'] or st.get('team_id') or 101),
                'team_name': str(r['team_name'] or st.get('team_name') or ''),
                'assist': int(r['assists'] or 0),
            })
        return len(rows), rows[sr - 1 : sr - 1 + cnt]

    # ------------------------------------------------------------------
    # FASE 4: Playoff Knockout Bracket & Phase Transitions
    # ------------------------------------------------------------------
    def get_is_pre_end(self, compe_id: int) -> str:
        cid = int(compe_id or 1)
        with self.lock, self._connect() as conn:
            row = conn.execute(
                'SELECT is_pre_end FROM complg_competitions WHERE compe_id = ?',
                (cid,),
            ).fetchone()
            return str(row['is_pre_end']) if row and row['is_pre_end'] else 'NO'

    def is_playoff_active(self, compe_id: int) -> bool:
        cid = int(compe_id or 1)
        with self.lock, self._connect() as conn:
            row = conn.execute(
                'SELECT status, is_pre_end, playoff_round FROM complg_competitions WHERE compe_id = ?',
                (cid,),
            ).fetchone()
            if row is None:
                return False
            return (
                str(row['is_pre_end']) == 'YES'
                and str(row['playoff_round']) != 'NONE'
                and str(row['status']) != 'END_PLAYOFF'
            )

    def is_playoff_eligible(self, compe_id: int, pid: int) -> bool:
        cid, pid_i = int(compe_id or 1), int(pid)
        with self.lock, self._connect() as conn:
            comp = conn.execute(
                'SELECT is_pre_end FROM complg_competitions WHERE compe_id = ?',
                (cid,),
            ).fetchone()
            if comp is None or str(comp['is_pre_end']) != 'YES':
                return True
            po = conn.execute(
                'SELECT is_eliminated FROM complg_playoff_players WHERE compe_id = ? AND pid = ?',
                (cid, pid_i),
            ).fetchone()
            return po is not None and int(po['is_eliminated'] or 0) == 0

    def start_playoff(
        self,
        compe_id: int,
        max_qualifiers: int = 16,
        ratings_by_pid: Optional[Dict[int, int]] = None,
    ) -> Dict[str, Any]:
        """Close Qualifying Round and seed a power-of-2 knockout bracket (16, 8, 4, or 2 players)."""
        cid = int(compe_id or 1)
        ranked = self.get_ranked_standings(cid)
        limit = max(2, min(16, int(max_qualifiers or 16)))
        cap = min(len(ranked), limit)
        bracket_size = 0
        for sz in (16, 8, 4, 2):
            if sz <= cap:
                bracket_size = sz
                break
        if bracket_size < 2:
            return {'started': False, 'reason': 'NOT_ENOUGH_PLAYERS', 'compe_id': cid}

        round_no = {16: 1, 8: 2, 4: 3, 2: 4}[bracket_size]
        round_label = PLAYOFF_ROUND_LABELS[round_no]
        ratings = ratings_by_pid or {}
        now = int(time.time())

        qualified = ranked[:bracket_size]
        disqualified = [(int(r['pid']), idx) for idx, r in enumerate(ranked[bracket_size:], start=bracket_size + 1)]
        created_matches: List[Dict[str, Any]] = []

        with self.lock, self._connect() as conn:
            conn.execute('DELETE FROM complg_playoff_players WHERE compe_id = ?', (cid,))
            conn.execute('DELETE FROM complg_playoff_matches WHERE compe_id = ?', (cid,))
            for slot, r in enumerate(qualified):
                p_id = int(r['pid'])
                conn.execute(
                    """
                    INSERT INTO complg_playoff_players (
                        compe_id, slot, pid, player_name, team_id, team_name,
                        rating, pre_rank, last_result, nickname_id, is_eliminated
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, 0, 0)
                    """,
                    (
                        cid, slot, p_id, str(r['player_name']),
                        int(r['team_id']), str(r['team_name']),
                        int(ratings.get(p_id, 400)), slot + 1,
                    ),
                )
            num_matches = bracket_size // 2
            for m_idx in range(num_matches):
                h_pid = int(qualified[m_idx]['pid'])
                a_pid = int(qualified[bracket_size - 1 - m_idx]['pid'])
                conn.execute(
                    """
                    INSERT INTO complg_playoff_matches (
                        compe_id, round_no, match_idx, home_pid, away_pid, win_pid,
                        is_end, updated_at
                    ) VALUES (?, ?, ?, ?, ?, 0, 'NO', ?)
                    """,
                    (cid, round_no, m_idx, h_pid, a_pid, now),
                )
                created_matches.append({'round_no': round_no, 'match_idx': m_idx, 'home_pid': h_pid, 'away_pid': a_pid})

            conn.execute(
                """
                UPDATE complg_competitions
                SET status = 'ENTRY_CLOSED', is_pre_end = 'YES', playoff_round = ?, updated_at = ?
                WHERE compe_id = ?
                """,
                (round_label, now, cid),
            )
            conn.commit()

        return {
            'started': True,
            'compe_id': cid,
            'round_no': round_no,
            'bracket_size': bracket_size,
            'match_count': round_label,
            'qualified_pids': [int(r['pid']) for r in qualified],
            'disqualified': disqualified,
            'matches': created_matches,
        }

    def record_playoff_match_result(
        self,
        compe_id: int,
        home_pid: int,
        away_pid: int,
        home_score: int,
        away_score: int,
        home_score_parts: Optional[Dict[str, int]] = None,
        away_score_parts: Optional[Dict[str, int]] = None,
        is_pk: bool = False,
    ) -> Dict[str, Any]:
        """Record a knockout match result, eliminate loser, and advance bracket or crown champion."""
        cid = int(compe_id or 1)
        p1, p2 = int(home_pid), int(away_pid)
        now = int(time.time())

        with self.lock, self._connect() as conn:
            match = conn.execute(
                """
                SELECT * FROM complg_playoff_matches
                WHERE compe_id = ? AND is_end = 'NO'
                  AND ((home_pid = ? AND away_pid = ?) OR (home_pid = ? AND away_pid = ?))
                ORDER BY round_no ASC, match_idx ASC
                LIMIT 1
                """,
                (cid, p1, p2, p2, p1),
            ).fetchone()
            if match is None:
                return {'recorded': False, 'reason': 'MATCH_NOT_FOUND'}

            round_no = int(match['round_no'])
            match_idx = int(match['match_idx'])
            bh_pid = int(match['home_pid'])
            ba_pid = int(match['away_pid'])

            swapped = (p1 == ba_pid and p2 == bh_pid)
            bh_sc = int(away_score if swapped else home_score)
            ba_sc = int(home_score if swapped else away_score)
            bhp = (away_score_parts if swapped else home_score_parts) or {}
            bap = (home_score_parts if swapped else away_score_parts) or {}

            h_s1 = _to_int(bhp.get('score_1st'), bh_sc)
            h_s2 = _to_int(bhp.get('score_2nd'), 0)
            h_ex1 = _to_int(bhp.get('score_ex1st'), 0)
            h_ex2 = _to_int(bhp.get('score_ex2nd'), 0)
            h_pk = _to_int(bhp.get('score_pk'), 0)
            a_s1 = _to_int(bap.get('score_1st'), ba_sc)
            a_s2 = _to_int(bap.get('score_2nd'), 0)
            a_ex1 = _to_int(bap.get('score_ex1st'), 0)
            a_ex2 = _to_int(bap.get('score_ex2nd'), 0)
            a_pk = _to_int(bap.get('score_pk'), 0)

            pk_flag = bool(is_pk or h_pk > 0 or a_pk > 0)
            is_draw_flag = (bh_sc == ba_sc and not pk_flag)
            if bh_sc > ba_sc:
                win_pid, lose_pid = bh_pid, ba_pid
            elif ba_sc > bh_sc:
                win_pid, lose_pid = ba_pid, bh_pid
            elif h_pk > a_pk:
                win_pid, lose_pid = bh_pid, ba_pid
            elif a_pk > h_pk:
                win_pid, lose_pid = ba_pid, bh_pid
            else:
                # Bracket seed tiebreak so knockout always advances
                win_pid, lose_pid = bh_pid, ba_pid

            conn.execute(
                """
                UPDATE complg_playoff_matches
                SET win_pid = ?, is_end = 'YES',
                    home_score_1st = ?, home_score_2nd = ?, home_score_ex1st = ?, home_score_ex2nd = ?, home_score_pk = ?,
                    away_score_1st = ?, away_score_2nd = ?, away_score_ex1st = ?, away_score_ex2nd = ?, away_score_pk = ?,
                    is_pk = ?, is_draw = ?, updated_at = ?
                WHERE compe_id = ? AND round_no = ? AND match_idx = ?
                """,
                (
                    win_pid,
                    h_s1, h_s2, h_ex1, h_ex2, h_pk,
                    a_s1, a_s2, a_ex1, a_ex2, a_pk,
                    1 if pk_flag else 0, 1 if is_draw_flag else 0, now,
                    cid, round_no, match_idx,
                ),
            )
            loser_rank = PLAYOFF_LOSER_RANK.get(round_no, 16)
            conn.execute(
                """
                UPDATE complg_playoff_players
                SET is_eliminated = 1, last_result = ?
                WHERE compe_id = ? AND pid = ?
                """,
                (loser_rank, cid, lose_pid),
            )

            remaining = conn.execute(
                "SELECT COUNT(*) FROM complg_playoff_matches WHERE compe_id = ? AND round_no = ? AND is_end = 'NO'",
                (cid, round_no),
            ).fetchone()[0]

            round_advanced = False
            new_match_count = PLAYOFF_ROUND_LABELS.get(round_no, 'NONE')
            competition_ended = False
            champion_pid = 0
            runner_up_pid = 0

            if int(remaining) == 0:
                if round_no < 4:
                    round_rows = conn.execute(
                        'SELECT win_pid FROM complg_playoff_matches WHERE compe_id = ? AND round_no = ? ORDER BY match_idx ASC',
                        (cid, round_no),
                    ).fetchall()
                    winners = [int(r['win_pid']) for r in round_rows]
                    next_round = round_no + 1
                    for ni in range(0, len(winners) - 1, 2):
                        conn.execute(
                            """
                            INSERT INTO complg_playoff_matches (
                                compe_id, round_no, match_idx, home_pid, away_pid, win_pid,
                                is_end, updated_at
                            ) VALUES (?, ?, ?, ?, ?, 0, 'NO', ?)
                            """,
                            (cid, next_round, ni // 2, winners[ni], winners[ni + 1], now),
                        )
                    new_match_count = PLAYOFF_ROUND_LABELS[next_round]
                    conn.execute(
                        'UPDATE complg_competitions SET playoff_round = ?, updated_at = ? WHERE compe_id = ?',
                        (new_match_count, now, cid),
                    )
                    round_advanced = True
                else:
                    competition_ended = True
                    champion_pid = win_pid
                    runner_up_pid = lose_pid
                    new_match_count = 'NONE'
                    conn.execute(
                        'UPDATE complg_playoff_players SET last_result = 1, is_eliminated = 0 WHERE compe_id = ? AND pid = ?',
                        (cid, champion_pid),
                    )
                    champ_row = conn.execute(
                        'SELECT player_name, team_id, team_name FROM complg_playoff_players WHERE compe_id = ? AND pid = ?',
                        (cid, champion_pid),
                    ).fetchone()
                    c_name = str(champ_row['player_name']) if champ_row else ''
                    c_tid = int(champ_row['team_id']) if champ_row else 101
                    c_tname = str(champ_row['team_name']) if champ_row else c_name
                    conn.execute(
                        """
                        UPDATE complg_competitions
                        SET status = 'END_PLAYOFF', playoff_round = 'NONE',
                            champion_pid = ?, champion_name = ?,
                            champion_team_id = ?, champion_team_name = ?,
                            updated_at = ?
                        WHERE compe_id = ?
                        """,
                        (champion_pid, c_name, c_tid, c_tname, now, cid),
                    )
            conn.commit()

        return {
            'recorded': True,
            'compe_id': cid,
            'round_no': round_no,
            'win_pid': win_pid,
            'lose_pid': lose_pid,
            'is_pk': pk_flag,
            'is_draw': is_draw_flag,
            'round_advanced': round_advanced,
            'new_match_count': new_match_count,
            'competition_ended': competition_ended,
            'champion_pid': champion_pid,
            'runner_up_pid': runner_up_pid,
        }

    def get_playoff_state(self, compe_id: int, pid: int = 0) -> Dict[str, Any]:
        """Return full persisted Playoff state including game_result_1..4 and open round pairings."""
        cid = int(compe_id or 1)
        pid_i = int(pid or 0)
        info = self.get_competition_info(cid)
        ranked = self.get_ranked_standings(cid)

        with self.lock, self._connect() as conn:
            comp_row = conn.execute(
                'SELECT is_pre_end, playoff_round FROM complg_competitions WHERE compe_id = ?',
                (cid,),
            ).fetchone()
            is_pre_end = str(comp_row['is_pre_end']) if comp_row and comp_row['is_pre_end'] else 'NO'
            match_count = str(comp_row['playoff_round']) if comp_row and comp_row['playoff_round'] else 'NONE'
            p_rows = conn.execute(
                'SELECT * FROM complg_playoff_players WHERE compe_id = ? ORDER BY slot ASC',
                (cid,),
            ).fetchall()
            m_rows = conn.execute(
                'SELECT * FROM complg_playoff_matches WHERE compe_id = ? ORDER BY round_no ASC, match_idx ASC',
                (cid,),
            ).fetchall()

        players = [dict(r) for r in p_rows]
        players_by_pid = {int(p['pid']): p for p in players}
        game_results: Dict[int, List[Dict[str, Any]]] = {1: [], 2: [], 3: [], 4: []}
        active_matches: List[Dict[str, Any]] = []

        for mr in m_rows:
            rn = int(mr['round_no'])
            item = {
                'is_end': str(mr['is_end']),
                'home_score': {
                    'score_1st': int(mr['home_score_1st'] or 0),
                    'score_2nd': int(mr['home_score_2nd'] or 0),
                    'score_ex1st': int(mr['home_score_ex1st'] or 0),
                    'score_ex2nd': int(mr['home_score_ex2nd'] or 0),
                    'score_pk': int(mr['home_score_pk'] or 0),
                },
                'away_score': {
                    'score_1st': int(mr['away_score_1st'] or 0),
                    'score_2nd': int(mr['away_score_2nd'] or 0),
                    'score_ex1st': int(mr['away_score_ex1st'] or 0),
                    'score_ex2nd': int(mr['away_score_ex2nd'] or 0),
                    'score_pk': int(mr['away_score_pk'] or 0),
                },
                'home_pid': int(mr['home_pid'] or 0),
                'away_pid': int(mr['away_pid'] or 0),
                'win_pid': int(mr['win_pid'] or 0),
            }
            if rn in game_results:
                game_results[rn].append(item)
            if str(mr['is_end']) == 'NO' and PLAYOFF_ROUND_LABELS.get(rn) == match_count:
                active_matches.append({
                    'round_no': rn,
                    'match_idx': int(mr['match_idx']),
                    'home_pid': int(mr['home_pid'] or 0),
                    'away_pid': int(mr['away_pid'] or 0),
                    'home': players_by_pid.get(int(mr['home_pid'] or 0), {}),
                    'away': players_by_pid.get(int(mr['away_pid'] or 0), {}),
                })

        my_pre_rank = 0
        for idx, r in enumerate(ranked, start=1):
            if int(r['pid']) == pid_i:
                my_pre_rank = idx
                break
        my_result = 0
        if pid_i in players_by_pid:
            my_pre_rank = int(players_by_pid[pid_i]['pre_rank'] or my_pre_rank)
            my_result = int(players_by_pid[pid_i]['last_result'] or 0)

        return {
            'compe_name': info['compe_name'],
            'banner_file_name': info['banner_file_name'],
            'is_pre_end': is_pre_end,
            'match_count': match_count,
            'entry_count': len(ranked),
            'player_list': players,
            'game_result_1': game_results[1],
            'game_result_2': game_results[2],
            'game_result_3': game_results[3],
            'game_result_4': game_results[4],
            'active_matches': active_matches,
            'my_result': my_result,
            'my_pre_rank': my_pre_rank,
        }

    # ------------------------------------------------------------------
    # COMPLG Auto-Scheduler & Admin API Helpers
    # ------------------------------------------------------------------
    def get_due_qualifying_competitions(self, now: Optional[int] = None) -> List[int]:
        """Return compe_id list whose qualifying window elapsed and have >= 2 entrants/standings."""
        ts = int(now if now is not None else time.time())
        due: List[int] = []
        with self.lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT compe_id FROM complg_competitions
                WHERE status = 'STARTED'
                  AND is_pre_end = 'NO'
                  AND match_end_time > 0
                  AND match_end_time <= ?
                ORDER BY compe_id ASC
                """,
                (ts,),
            ).fetchall()
            for r in rows:
                cid = int(r['compe_id'])
                e_cnt = conn.execute(
                    'SELECT COUNT(*) FROM complg_entries WHERE compe_id = ?',
                    (cid,),
                ).fetchone()[0]
                s_cnt = conn.execute(
                    'SELECT COUNT(*) FROM complg_standings WHERE compe_id = ?',
                    (cid,),
                ).fetchone()[0]
                if int(e_cnt) >= 2 or int(s_cnt) >= 2:
                    due.append(cid)
        return due

    def update_competition_schedule(
        self,
        compe_id: int,
        *,
        entry_end_time: Optional[int] = None,
        match_end_time: Optional[int] = None,
        compe_end_time: Optional[int] = None,
    ) -> Optional[Dict[str, Any]]:
        cid = int(compe_id)
        now = int(time.time())
        with self.lock, self._connect() as conn:
            row = conn.execute(
                'SELECT * FROM complg_competitions WHERE compe_id = ?',
                (cid,),
            ).fetchone()
            if row is None:
                return None
            updates: List[str] = ['updated_at = ?']
            params: List[Any] = [now]
            if entry_end_time is not None:
                updates.append('entry_end_time = ?')
                params.append(int(entry_end_time))
            if match_end_time is not None:
                updates.append('match_end_time = ?')
                params.append(int(match_end_time))
            if compe_end_time is not None:
                updates.append('compe_end_time = ?')
                params.append(int(compe_end_time))
            params.append(cid)
            conn.execute(
                f"UPDATE complg_competitions SET {', '.join(updates)} WHERE compe_id = ?",
                tuple(params),
            )
            conn.commit()
            updated = conn.execute(
                'SELECT * FROM complg_competitions WHERE compe_id = ?',
                (cid,),
            ).fetchone()
            return dict(updated) if updated else None

    def reset_competition_to_qualifying(
        self,
        compe_id: int,
        duration_seconds: int = 30 * 86400,
    ) -> Dict[str, Any]:
        cid = int(compe_id)
        now = int(time.time())
        dur = max(60, int(duration_seconds or (30 * 86400)))
        with self.lock, self._connect() as conn:
            row = conn.execute(
                'SELECT compe_id FROM complg_competitions WHERE compe_id = ?',
                (cid,),
            ).fetchone()
            if row is None:
                return {'reset': False, 'error': 'not_found', 'compe_id': cid}
            for tbl in (
                'complg_playoff_players',
                'complg_playoff_matches',
                'complg_standings',
                'complg_matches',
                'complg_player_stats',
                'complg_match_events',
                'complg_entries',
            ):
                conn.execute(f'DELETE FROM {tbl} WHERE compe_id = ?', (cid,))
            conn.execute(
                """
                UPDATE complg_competitions
                SET status = 'STARTED',
                    is_pre_end = 'NO',
                    playoff_round = 'NONE',
                    champion_pid = 0,
                    champion_name = '',
                    champion_team_id = 0,
                    champion_team_name = '',
                    entry_start_time = ?,
                    entry_end_time = ?,
                    match_start_time = ?,
                    match_end_time = ?,
                    compe_end_time = ?,
                    updated_at = ?
                WHERE compe_id = ?
                """,
                (now - 3600, now + dur, now - 1800, now + dur, now + dur + 86400, now, cid),
            )
            conn.commit()
        return {
            'reset': True,
            'compe_id': cid,
            'status': 'STARTED',
            'is_pre_end': 'NO',
            'playoff_round': 'NONE',
        }

    def list_admin_competitions(self) -> Dict[str, Any]:
        with self.lock, self._connect() as conn:
            complg_rows = conn.execute(
                'SELECT * FROM complg_competitions ORDER BY compe_id ASC'
            ).fetchall()
            complg_out: List[Dict[str, Any]] = []
            for r in complg_rows:
                cid = int(r['compe_id'])
                p_cnt = conn.execute('SELECT COUNT(*) FROM complg_entries WHERE compe_id = ?', (cid,)).fetchone()[0]
                m_cnt = conn.execute('SELECT COUNT(*) FROM complg_matches WHERE compe_id = ?', (cid,)).fetchone()[0]
                po_cnt = conn.execute('SELECT COUNT(*) FROM complg_playoff_players WHERE compe_id = ?', (cid,)).fetchone()[0]
                complg_out.append({
                    'compe_id': cid,
                    'compe_name': str(r['compe_name']),
                    'status': str(r['status']),
                    'is_pre_end': str(r['is_pre_end']),
                    'playoff_round': str(r['playoff_round']),
                    'entry_end_time': int(r['entry_end_time'] or 0),
                    'match_end_time': int(r['match_end_time'] or 0),
                    'compe_end_time': int(r['compe_end_time'] or 0),
                    'player_count': int(p_cnt),
                    'match_count': int(m_cnt),
                    'playoff_player_count': int(po_cnt),
                    'champion_name': str(r['champion_name'] or ''),
                })

            compev_rows = conn.execute(
                'SELECT * FROM compev_competitions ORDER BY compe_id ASC'
            ).fetchall()
            compev_out: List[Dict[str, Any]] = []
            for r in compev_rows:
                ecid = int(r['compe_id'])
                e_cnt = conn.execute(
                    'SELECT COUNT(*) FROM compev_entries WHERE compe_id = ?',
                    (ecid,),
                ).fetchone()[0]
                compev_out.append({
                    'compe_id': ecid,
                    'compe_name': str(r['compe_name']),
                    'compe_mode': str(r['compe_mode']),
                    'status': str(r['status']),
                    'entry_count': int(e_cnt),
                    'clear_match_num': int(r['clear_match_num']),
                    'clear_win_point': int(r['clear_win_point']),
                })
        return {'complg': complg_out, 'compev': compev_out}

    # ------------------------------------------------------------------
    # COMPEV (Event / Challenge Cup Competitions)
    # Verified in /EBOOT.ELF .rodata 0x022f20f8..0x022f28d4
    # ------------------------------------------------------------------
    def _build_compev_info_dict(
        self,
        row_d: Dict[str, Any],
        entry_count: int,
        is_cleared: str = 'NO',
    ) -> Dict[str, Any]:
        return {
            'compe_id': int(row_d['compe_id']),
            'compe_kind': str(row_d['compe_kind']),
            'compe_license': str(row_d['compe_license']),
            'compe_start_time': int(row_d['compe_start_time']),
            'compe_end_time': int(row_d['compe_end_time']),
            'compe_name': str(row_d['compe_name']),
            'status': str(row_d['status']),
            'entry_type': str(row_d['entry_type']),
            'entry_national_id': int(row_d['entry_national_id']),
            'entry_team_id': int(row_d['entry_team_id']),
            'entry_player_num': int(entry_count),
            'entry_teamspirit_min': int(row_d['entry_teamspirit_min']),
            'entry_teamspirit_max': int(row_d['entry_teamspirit_max']),
            'entry_teamstrength_min': int(row_d['entry_teamstrength_min']),
            'entry_teamstrength_max': int(row_d['entry_teamstrength_max']),
            'entry_coach_id': int(row_d['entry_coach_id']),
            'banner_file_name': str(row_d['banner_file_name']),
            'compe_cpu_level': str(row_d['compe_cpu_level']),
            'add_limit_vscom_win_rate': 0,
            'add_limit_rating_min': 0,
            'add_limit_rating_max': 99999,
            'is_squad_bonus': 'NO',
            'add_limit_match_num_min': 0,
            'add_limit_match_num_max': 99999,
            'is_cleared': str(is_cleared or 'NO'),
            'is_coop_match': 'NO',
            'entry_base_team_list': [],
        }

    def _resolve_compev_mode(self, compe_mode: str = '') -> str:
        m = str(compe_mode or '').strip().upper()
        return m if m else 'ONLINE_CHALLENGE'

    def list_compev(self, pid: int, compe_mode: str = '', compe_list_kind: str = '') -> List[Dict[str, Any]]:
        pid_i = int(pid)
        mode_q = str(compe_mode or '').strip().upper()
        with self.lock, self._connect() as conn:
            rows = []
            if mode_q:
                rows = conn.execute(
                    'SELECT * FROM compev_competitions WHERE UPPER(compe_mode) = ? ORDER BY compe_id ASC',
                    (mode_q,),
                ).fetchall()
            if not rows:
                rows = conn.execute('SELECT * FROM compev_competitions ORDER BY compe_id ASC').fetchall()
            out: List[Dict[str, Any]] = []
            for r in rows:
                d = dict(r)
                ecid = int(d['compe_id'])
                e_cnt = conn.execute(
                    'SELECT COUNT(*) FROM compev_entries WHERE compe_id = ?',
                    (ecid,),
                ).fetchone()[0]
                pe = conn.execute(
                    'SELECT cleared_count FROM compev_entries WHERE pid = ? AND UPPER(compe_mode) = ?',
                    (pid_i, str(d['compe_mode']).upper()),
                ).fetchone()
                is_cleared = 'YES' if (pe and int(pe['cleared_count'] or 0) > 0) else 'NO'
                out.append(self._build_compev_info_dict(d, int(e_cnt), is_cleared=is_cleared))
            return out

    def get_compev_info(self, pid: int, compe_id: int, compe_mode: str = '') -> Dict[str, Any]:
        pid_i = int(pid)
        cid = int(compe_id or 0)
        with self.lock, self._connect() as conn:
            row = conn.execute('SELECT * FROM compev_competitions WHERE compe_id = ?', (cid,)).fetchone()
            if row is None:
                row = conn.execute('SELECT * FROM compev_competitions ORDER BY compe_id ASC LIMIT 1').fetchone()
            if row is None:
                return {}
            d = dict(row)
            ecid = int(d['compe_id'])
            e_cnt = conn.execute(
                'SELECT COUNT(*) FROM compev_entries WHERE compe_id = ?',
                (ecid,),
            ).fetchone()[0]
            mode_key = self._resolve_compev_mode(compe_mode or d['compe_mode'])
            pe = conn.execute(
                'SELECT cleared_count FROM compev_entries WHERE pid = ? AND compe_mode = ?',
                (pid_i, mode_key),
            ).fetchone()
            cleared_count = int(pe['cleared_count']) if pe else 0
            info = self._build_compev_info_dict(d, int(e_cnt), is_cleared='YES' if cleared_count > 0 else 'NO')
            return {
                'compe_info': info,
                'clear_match_num': int(d['clear_match_num']),
                'clear_win_point': int(d['clear_win_point']),
                'ad_file_name': str(d['ad_file_name']),
                'logo_file_name': str(d['logo_file_name']),
                'event_compe_reward_list': [],
                'cleared_count': cleared_count,
                'event_compe_reward_info': {},
                'usable_ball_id': int(d['usable_ball_id']),
            }

    def get_compev_myentry(self, pid: int, compe_mode: str = '') -> int:
        pid_i = int(pid)
        mode_q = str(compe_mode or '').strip().upper()
        with self.lock, self._connect() as conn:
            if mode_q:
                row = conn.execute(
                    'SELECT compe_id FROM compev_entries WHERE pid = ? AND compe_mode = ? AND compe_id > 0',
                    (pid_i, mode_q),
                ).fetchone()
            else:
                row = conn.execute(
                    'SELECT compe_id FROM compev_entries WHERE pid = ? AND compe_id > 0 ORDER BY updated_at DESC LIMIT 1',
                    (pid_i,),
                ).fetchone()
            return int(row['compe_id']) if row else 0

    def join_compev(self, pid: int, compe_id: int, compe_mode: str = '') -> Dict[str, Any]:
        pid_i = int(pid)
        now = int(time.time())
        with self.lock, self._connect() as conn:
            row = conn.execute(
                'SELECT * FROM compev_competitions WHERE compe_id = ?',
                (int(compe_id or 0),),
            ).fetchone()
            if row is None:
                row = conn.execute('SELECT * FROM compev_competitions ORDER BY compe_id ASC LIMIT 1').fetchone()
            if row is None:
                return {'compe_id': 0, 'status': 'NONE'}
            cid = int(row['compe_id'])
            mode_key = self._resolve_compev_mode(compe_mode or row['compe_mode'])
            prev = conn.execute(
                'SELECT cleared_count FROM compev_entries WHERE pid = ? AND compe_mode = ?',
                (pid_i, mode_key),
            ).fetchone()
            cleared_cnt = int(prev['cleared_count']) if prev else 0
            conn.execute(
                """
                INSERT INTO compev_entries (
                    pid, compe_mode, compe_id, status, cleared_count,
                    match_history_json, joined_at, updated_at
                ) VALUES (?, ?, ?, 'NOW_PLAY', ?, '[]', ?, ?)
                ON CONFLICT(pid, compe_mode) DO UPDATE SET
                    compe_id = excluded.compe_id,
                    status = 'NOW_PLAY',
                    match_history_json = '[]',
                    updated_at = excluded.updated_at
                """,
                (pid_i, mode_key, cid, cleared_cnt, now, now),
            )
            conn.commit()
            return {'compe_id': cid, 'compe_mode': mode_key, 'status': 'NOW_PLAY', 'cleared_count': cleared_cnt}

    def leave_compev(self, pid: int, compe_mode: str = '') -> None:
        pid_i = int(pid)
        now = int(time.time())
        mode_q = str(compe_mode or '').strip().upper()
        with self.lock, self._connect() as conn:
            if mode_q:
                conn.execute(
                    """
                    UPDATE compev_entries
                    SET compe_id = 0, status = 'NONE', match_history_json = '[]', updated_at = ?
                    WHERE pid = ? AND compe_mode = ?
                    """,
                    (now, pid_i, mode_q),
                )
            else:
                conn.execute(
                    """
                    UPDATE compev_entries
                    SET compe_id = 0, status = 'NONE', match_history_json = '[]', updated_at = ?
                    WHERE pid = ?
                    """,
                    (now, pid_i),
                )
            conn.commit()

    def reentry_compev(self, pid: int, compe_id: int = 0, compe_mode: str = '') -> Dict[str, Any]:
        pid_i = int(pid)
        now = int(time.time())
        with self.lock, self._connect() as conn:
            mode_key = self._resolve_compev_mode(compe_mode)
            prev = conn.execute(
                'SELECT * FROM compev_entries WHERE pid = ? AND compe_mode = ?',
                (pid_i, mode_key),
            ).fetchone()
            target_cid = int(compe_id or (prev['compe_id'] if prev else 0))
            if target_cid <= 0:
                first_cup = conn.execute('SELECT compe_id FROM compev_competitions ORDER BY compe_id ASC LIMIT 1').fetchone()
                target_cid = int(first_cup['compe_id']) if first_cup else 101
            cleared_cnt = int(prev['cleared_count']) if prev else 0
            conn.execute(
                """
                INSERT INTO compev_entries (
                    pid, compe_mode, compe_id, status, cleared_count,
                    match_history_json, joined_at, updated_at
                ) VALUES (?, ?, ?, 'NOW_PLAY', ?, '[]', ?, ?)
                ON CONFLICT(pid, compe_mode) DO UPDATE SET
                    compe_id = excluded.compe_id,
                    status = 'NOW_PLAY',
                    match_history_json = '[]',
                    updated_at = excluded.updated_at
                """,
                (pid_i, mode_key, target_cid, cleared_cnt, now, now),
            )
            conn.commit()
            return {'compe_id': target_cid, 'compe_mode': mode_key, 'status': 'NOW_PLAY', 'cleared_count': cleared_cnt}

    def get_compev_mainmenu_info(self, pid: int, compe_mode: str = '') -> Dict[str, Any]:
        pid_i = int(pid)
        mode_q = str(compe_mode or '').strip().upper()
        with self.lock, self._connect() as conn:
            if mode_q:
                row = conn.execute(
                    'SELECT * FROM compev_entries WHERE pid = ? AND compe_mode = ?',
                    (pid_i, mode_q),
                ).fetchone()
            else:
                row = conn.execute(
                    'SELECT * FROM compev_entries WHERE pid = ? ORDER BY updated_at DESC LIMIT 1',
                    (pid_i,),
                ).fetchone()
            if row is None:
                return {'status': 'NONE', 'match_history': [], 'cleared_count': 0}
            hist = self._parse_json_list(row['match_history_json'], [])
            return {
                'status': str(row['status'] or 'NONE'),
                'match_history': hist,
                'cleared_count': int(row['cleared_count'] or 0),
            }

    def sync_compev_progress(
        self,
        pid: int,
        compe_mode: str = '',
        match_entry: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        pid_i = int(pid)
        now = int(time.time())
        with self.lock, self._connect() as conn:
            mode_key = self._resolve_compev_mode(compe_mode)
            entry = conn.execute(
                'SELECT * FROM compev_entries WHERE pid = ? AND compe_mode = ?',
                (pid_i, mode_key),
            ).fetchone()
            if entry is None:
                return {'status': 'NONE', 'match_history': [], 'cleared_count': 0}
            cid = int(entry['compe_id'] or 0)
            cup = conn.execute(
                'SELECT clear_match_num, clear_win_point FROM compev_competitions WHERE compe_id = ?',
                (cid,),
            ).fetchone()
            clear_match_num = int(cup['clear_match_num']) if cup else 3
            clear_win_point = int(cup['clear_win_point']) if cup else 4

            hist = self._parse_json_list(entry['match_history_json'], [])
            status = str(entry['status'] or 'NOW_PLAY')
            cleared_cnt = int(entry['cleared_count'] or 0)

            if isinstance(match_entry, dict) and any(
                k in match_entry for k in ('home_score', 'away_score', 'win_lose')
            ):
                hs = _to_int(match_entry.get('home_score'), 0)
                aw = _to_int(match_entry.get('away_score'), 0)
                wl = str(match_entry.get('win_lose') or '').strip().upper()
                if not wl:
                    wl = 'WIN' if hs > aw else ('LOSE' if aw > hs else 'DRAW')
                div_pt = _to_int(match_entry.get('division_point'), 3 if wl == 'WIN' else (1 if wl == 'DRAW' else 0))
                hist.append({
                    'division_point': div_pt,
                    'enemy_team_id': _to_int(match_entry.get('enemy_team_id'), 0),
                    'home_score': hs,
                    'away_score': aw,
                    'enemy_side': str(match_entry.get('enemy_side') or 'AWAY'),
                    'enemy_name': str(match_entry.get('enemy_name') or 'OPPONENT'),
                    'is_finished_match': str(match_entry.get('is_finished_match') or 'YES'),
                    'win_lose': wl,
                    'enemy_cpu_level': str(match_entry.get('enemy_cpu_level') or 'NORMAL'),
                })
                pts = sum(
                    3 if str(it.get('win_lose', '')).upper() == 'WIN'
                    else (1 if str(it.get('win_lose', '')).upper() == 'DRAW' else 0)
                    for it in hist
                )
                if pts >= clear_win_point and status != 'CLEARED':
                    status = 'CLEARED'
                    cleared_cnt += 1
                elif len(hist) >= clear_match_num and pts < clear_win_point and status == 'NOW_PLAY':
                    status = 'FAILED'

                conn.execute(
                    """
                    UPDATE compev_entries
                    SET status = ?, cleared_count = ?, match_history_json = ?, updated_at = ?
                    WHERE pid = ? AND compe_mode = ?
                    """,
                    (status, cleared_cnt, json.dumps(hist), now, pid_i, mode_key),
                )
                conn.commit()
            return {
                'status': status,
                'match_history': hist,
                'cleared_count': cleared_cnt,
            }
