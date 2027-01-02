"""
Online Divisions (OC_RANK) SQLite Manager for PES 2018 (PS3).

Schema, enum values, and field types are reconstructed against /EBOOT.ELF
(Patch 1.05.02) via Ghidra MCP:
  - CMD_GET_DIVISION_INFO        req=0x01535a98  resp=0x01535fac  onrecv=0x00b6624c..0x00b66490
  - CMD_GET_DIVISION_POINT_INFO  req=0x015370a0  resp=0x015374e8
  - CMD_FINISH_SEASON            req=0x0151cb48  resp=0x0151cf94
  - CMD_GET_GAME_TEAM_LIST       req=0x0153bcac  resp=0x0153c284
  - CMD_GET_GAMERESULTS          req=0x0153f380  resp=0x0153f96c
  - CMD_SEND_GAME_RESULT         req=0x015c5428
  - CMD_REQ_GAMEADDPOINT         req=0x015b52d4
  - CMD_WATCH_GAMEADDPOINT       resp=0x0160d79c..0x0160e550
  - CMD_GET_DIVISION_RANKING*    resp=0x0161978c / 0x0161b360 (JSON over HTTP WEB_API)
  - CMD_GET_RANKING*             resp=0x01624cfc / 0x016269ac (JSON over HTTP WEB_API)
  - CMD_SEND_MATCH_ANALYZE       req=0x015c8590
  - CMD_GET_MATCH_ANALYZE        resp=0x01549068
  - CMD_SET_MATCHREJECTPID       req=0x015e339c
  - CMD_GET_MATCHREJECTLIST      resp=0x0154bc5c
"""

import contextlib
import json
import os
import sqlite3
import threading
import time
from typing import Any, Dict, List, Optional

from config.config import DATABASE_CONFIG


# Verified enum order in /EBOOT.ELF at 0x02271d80..0x02271dd8 & 0x022efaac..0x022efb04
DIVISION_ORDER = (
    'D12', 'D11', 'D10', 'D9', 'D8', 'D7',
    'D6', 'D5', 'D4', 'D3', 'D2', 'D1',
)

SEASON_MATCH_LIMIT = 10

# Season point thresholds (design defaults matching 10-match Online Divisions cadence;
# official Konami server-side table is not shipped inside EBOOT.ELF).
DIVISION_THRESHOLDS: Dict[str, Dict[str, int]] = {
    'D12': {'demotion': 0,    'promotion': 400,  'double': 1200},
    'D11': {'demotion': 400,  'promotion': 700,  'double': 1500},
    'D10': {'demotion': 700,  'promotion': 1000, 'double': 1800},
    'D9':  {'demotion': 1000, 'promotion': 1300, 'double': 2100},
    'D8':  {'demotion': 1300, 'promotion': 1600, 'double': 2400},
    'D7':  {'demotion': 1600, 'promotion': 1900, 'double': 2700},
    'D6':  {'demotion': 1900, 'promotion': 2200, 'double': 3000},
    'D5':  {'demotion': 2200, 'promotion': 2500, 'double': 3300},
    'D4':  {'demotion': 2500, 'promotion': 2800, 'double': 3600},
    'D3':  {'demotion': 2800, 'promotion': 3100, 'double': 3900},
    'D2':  {'demotion': 3100, 'promotion': 3500, 'double': 0},
    'D1':  {'demotion': 3500, 'promotion': 0,    'double': 0},
}

# Representative PES 2018 club & national team division points (stronger teams award fewer pts).
DEFAULT_DIVISION_TEAMS: List[Dict[str, Any]] = [
    {'team_id': 109, 'team_class': 'A', 'division_point': 300},  # Real Madrid
    {'team_id': 108, 'team_class': 'A', 'division_point': 300},  # FC Barcelona
    {'team_id': 114, 'team_class': 'A', 'division_point': 320},  # Paris Saint-Germain
    {'team_id': 120, 'team_class': 'A', 'division_point': 320},  # Juventus
    {'team_id': 45,  'team_class': 'A', 'division_point': 310},  # Brazil
    {'team_id': 8,   'team_class': 'A', 'division_point': 320},  # France
    {'team_id': 14,  'team_class': 'A', 'division_point': 310},  # Germany
    {'team_id': 26,  'team_class': 'A', 'division_point': 320},  # Spain
    {'team_id': 44,  'team_class': 'A', 'division_point': 320},  # Argentina
    {'team_id': 173, 'team_class': 'A', 'division_point': 340},  # Manchester City
    {'team_id': 100, 'team_class': 'A', 'division_point': 340},  # Manchester United
    {'team_id': 102, 'team_class': 'A', 'division_point': 340},  # Chelsea
    {'team_id': 101, 'team_class': 'B', 'division_point': 360},  # Arsenal
    {'team_id': 103, 'team_class': 'B', 'division_point': 360},  # Liverpool
    {'team_id': 172, 'team_class': 'B', 'division_point': 360},  # Atletico Madrid
    {'team_id': 126, 'team_class': 'B', 'division_point': 380},  # Borussia Dortmund
    {'team_id': 5,   'team_class': 'B', 'division_point': 380},  # England
    {'team_id': 121, 'team_class': 'B', 'division_point': 420},  # AC Milan
    {'team_id': 119, 'team_class': 'B', 'division_point': 420},  # Inter
    {'team_id': 116, 'team_class': 'C', 'division_point': 520},  # Ajax
    {'team_id': 124, 'team_class': 'C', 'division_point': 500},  # Roma
    {'team_id': 191, 'team_class': 'C', 'division_point': 540},  # Benfica
    {'team_id': 192, 'team_class': 'C', 'division_point': 540},  # FC Porto
    {'team_id': 327, 'team_class': 'C', 'division_point': 560},  # Napoli
    {'team_id': 179, 'team_class': 'D', 'division_point': 680},  # Tottenham / mid-tier
    {'team_id': 387, 'team_class': 'D', 'division_point': 720},  # Mid-tier club
    {'team_id': 4200, 'team_class': 'E', 'division_point': 850}, # Lower-tier club
]

_TEAM_POINT_MAP: Dict[int, int] = {
    int(t['team_id']): int(t['division_point']) for t in DEFAULT_DIVISION_TEAMS
}

# Verified 42 tactical integer fields from CMD_GET_MATCH_ANALYZE / CMD_SEND_MATCH_ANALYZE
# (/EBOOT.ELF 0x01549394..0x01549a34 & 0x015c89f4..0x015c92f0).
MATCH_ANALYZE_INT_FIELDS = (
    'favorite_play_first',
    'favorite_play_second',
    'favorite_play_third',
    'posession',
    'pass_count',
    'pass_success_count',
    'cross_count',
    'cross_success_count',
    'pass_cut_count',
    'tackle_count',
    'tackle_success_count',
    'dribble_distance',
    'attack_time',
    'deffence_time',
    'pass_distance',
    'match_up_distance',
    'foul_count',
    'offside_count',
    'shoot_count',
    'inframe_shoot_count',
    'suffer_shoot_count',
    'suffer_inframe_shoot_count',
    'score_dribble_count',
    'score_pass_count',
    'score_cross_count',
    'score_through_pass_count',
    'score_set_play_count',
    'score_other',
    'score_loss_dribble_count',
    'score_loss_pass_count',
    'score_loss_cross_count',
    'score_loss_through_pass_count',
    'score_loss_set_play_count',
    'score_loss_other',
    'attack_area_left',
    'attack_area_middle',
    'attack_area_right',
    'concept_arrange_offence_first',
    'concept_arrange_offence_second',
    'concept_arrange_defence_first',
    'concept_arrange_defence_second',
)


def _to_int(val: Any, default: int = 0) -> int:
    if isinstance(val, bool):
        return int(val)
    if isinstance(val, int):
        return val
    try:
        return int(str(val).strip())
    except (TypeError, ValueError):
        return default


def get_team_division_point(team_id: int) -> int:
    """Return configured Division Points awarded for a win with team_id."""
    return _TEAM_POINT_MAP.get(int(team_id), 400)


def division_to_int(division: str) -> int:
    """Convert 'D12'..'D1' -> 12..1 (used by CMD_GET_PLAYERLIST)."""
    div = str(division or 'D12').strip().upper()
    if div.startswith('D'):
        try:
            n = int(div[1:])
            if 1 <= n <= 12:
                return n
        except ValueError:
            pass
    return 12


def _make_json_npid(name: str) -> Dict[str, Any]:
    return {
        'handler': {
            'data': str(name),
            'term': 0,
            'dummy': [0, 0, 0],
        },
        'opt': list(b'a5idps3\x00'),
        'reserved': [1, 0, 0, 0, 0, 0, 0, 0],
    }


def _make_psn_user_id(name: str) -> Dict[str, Any]:
    return {
        'account_id': 0,
        'online_id': str(name),
        'is_valid_cache': 'NO',
    }


class OnlineDivisionManager:
    """Persistent SQLite storage & rules engine for PES 2018 Online Divisions (OC_RANK)."""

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
        with self.lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS division_seasons (
                    pid INTEGER PRIMARY KEY,
                    player_name TEXT NOT NULL DEFAULT '',
                    division TEXT NOT NULL DEFAULT 'D12',
                    max_division TEXT NOT NULL DEFAULT 'D12',
                    season_number INTEGER NOT NULL DEFAULT 1,
                    season_points INTEGER NOT NULL DEFAULT 0,
                    other_match_num INTEGER NOT NULL DEFAULT 10,
                    season_wins INTEGER NOT NULL DEFAULT 0,
                    season_draws INTEGER NOT NULL DEFAULT 0,
                    season_losses INTEGER NOT NULL DEFAULT 0,
                    total_wins INTEGER NOT NULL DEFAULT 0,
                    total_draws INTEGER NOT NULL DEFAULT 0,
                    total_losses INTEGER NOT NULL DEFAULT 0,
                    cont_win INTEGER NOT NULL DEFAULT 0,
                    cont_win_max INTEGER NOT NULL DEFAULT 0,
                    total_goals INTEGER NOT NULL DEFAULT 0,
                    total_lost_goals INTEGER NOT NULL DEFAULT 0,
                    rating INTEGER NOT NULL DEFAULT 400,
                    manner TEXT NOT NULL DEFAULT 'A',
                    favorite_team TEXT NOT NULL DEFAULT '',
                    favorite_player TEXT NOT NULL DEFAULT '',
                    intro TEXT NOT NULL DEFAULT '',
                    updated_at INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS division_match_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    pid INTEGER NOT NULL,
                    season_number INTEGER NOT NULL,
                    match_id INTEGER NOT NULL,
                    opponent_pid INTEGER NOT NULL,
                    enemy_name TEXT NOT NULL DEFAULT '',
                    my_team_id INTEGER NOT NULL DEFAULT 0,
                    enemy_team_id INTEGER NOT NULL DEFAULT 0,
                    home_score INTEGER NOT NULL DEFAULT 0,
                    away_score INTEGER NOT NULL DEFAULT 0,
                    my_side TEXT NOT NULL DEFAULT 'HOME',
                    enemy_side TEXT NOT NULL DEFAULT 'AWAY',
                    win_lose TEXT NOT NULL DEFAULT 'DRAW',
                    division_point INTEGER NOT NULL DEFAULT 0,
                    rating_before INTEGER NOT NULL DEFAULT 400,
                    rating_after INTEGER NOT NULL DEFAULT 400,
                    match_category TEXT NOT NULL DEFAULT 'RANKMATCH',
                    gameend_reason TEXT NOT NULL DEFAULT 'NORMAL_END',
                    ex_type TEXT NOT NULL DEFAULT 'NONE',
                    pk_flag TEXT NOT NULL DEFAULT 'NO',
                    played_at INTEGER NOT NULL DEFAULT 0,
                    UNIQUE(pid, match_id)
                );

                CREATE TABLE IF NOT EXISTS division_point_records (
                    pid INTEGER NOT NULL,
                    division_type TEXT NOT NULL,
                    best_point INTEGER NOT NULL DEFAULT 0,
                    updated_at INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(pid, division_type)
                );

                CREATE TABLE IF NOT EXISTS division_match_analyze (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    pid INTEGER NOT NULL,
                    analyze_data_type TEXT NOT NULL DEFAULT 'ONLINE_DIVISIONS',
                    payload_json TEXT NOT NULL,
                    created_at INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS match_reject_list (
                    pid INTEGER NOT NULL,
                    reject_pid INTEGER NOT NULL,
                    reject_name TEXT NOT NULL DEFAULT '',
                    created_at INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(pid, reject_pid)
                );

                CREATE TABLE IF NOT EXISTS division_track_records (
                    pid INTEGER PRIMARY KEY,
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    updated_at INTEGER NOT NULL DEFAULT 0
                );
                """
            )
            conn.commit()

    def _ensure_player_unlocked(self, conn: sqlite3.Connection, pid: int, name: str = '') -> sqlite3.Row:
        pid_i = int(pid)
        now = int(time.time())
        row = conn.execute('SELECT * FROM division_seasons WHERE pid = ?', (pid_i,)).fetchone()
        if row is None:
            conn.execute(
                """
                INSERT INTO division_seasons (pid, player_name, division, max_division,
                    season_number, season_points, other_match_num, rating, updated_at)
                VALUES (?, ?, 'D12', 'D12', 1, 0, ?, 400, ?)
                """,
                (pid_i, str(name or f'PS3_{pid_i}'), SEASON_MATCH_LIMIT, now),
            )
            conn.commit()
            row = conn.execute('SELECT * FROM division_seasons WHERE pid = ?', (pid_i,)).fetchone()
        elif name and str(name) != str(row['player_name']):
            conn.execute(
                'UPDATE division_seasons SET player_name = ?, updated_at = ? WHERE pid = ?',
                (str(name), now, pid_i),
            )
            conn.commit()
            row = conn.execute('SELECT * FROM division_seasons WHERE pid = ?', (pid_i,)).fetchone()
        return row

    def ensure_player(self, pid: int, name: str = '') -> Dict[str, Any]:
        with self.lock, self._connect() as conn:
            return dict(self._ensure_player_unlocked(conn, pid, name))

    def update_profile(
        self,
        pid: int,
        name: str = '',
        favorite_team: Optional[str] = None,
        favorite_player: Optional[str] = None,
        intro: Optional[str] = None,
    ) -> Dict[str, Any]:
        with self.lock, self._connect() as conn:
            row = self._ensure_player_unlocked(conn, pid, name)
            now = int(time.time())
            conn.execute(
                """
                UPDATE division_seasons
                SET favorite_team = ?, favorite_player = ?, intro = ?, updated_at = ?
                WHERE pid = ?
                """,
                (
                    str(favorite_team) if favorite_team is not None else row['favorite_team'],
                    str(favorite_player) if favorite_player is not None else row['favorite_player'],
                    str(intro) if intro is not None else row['intro'],
                    now,
                    int(pid),
                ),
            )
            conn.commit()
            return dict(self._ensure_player_unlocked(conn, pid, name))

    def set_player_manner(self, pid: int, manner: str, name: str = '') -> None:
        """Sync dynamic courtesy/manner grade into division_seasons.manner."""
        grade = str(manner or 'A').strip().upper()
        if grade not in ('AAA', 'AA', 'A', 'B', 'C'):
            grade = 'A'
        with self.lock, self._connect() as conn:
            self._ensure_player_unlocked(conn, pid, name)
            conn.execute(
                'UPDATE division_seasons SET manner = ?, updated_at = ? WHERE pid = ?',
                (grade, int(time.time()), int(pid)),
            )
            conn.commit()

    def get_player_stats(self, pid: int, name: str = '') -> Dict[str, Any]:
        with self.lock, self._connect() as conn:
            row = dict(self._ensure_player_unlocked(conn, pid, name))
            match_num = int(row['total_wins']) + int(row['total_draws']) + int(row['total_losses'])
            row['match_num'] = match_num
            row['rankmatch_stats'] = {
                'division': str(row['division']),
                'win_num': int(row['total_wins']),
                'lose_num': int(row['total_losses']),
                'draw_num': int(row['total_draws']),
                'match_num': match_num,
                'contWin_num': int(row['cont_win']),
                'contWinMax_num': int(row['cont_win_max']),
                'goal': int(row['total_goals']),
                'lostGoal': int(row['total_lost_goals']),
                'rating': int(row['rating']),
            }
            return row

    def get_division_info(self, pid: int, name: str = '') -> Dict[str, Any]:
        """Return division_info payload matching /EBOOT.ELF 0x01536870..0x01536e84."""
        with self.lock, self._connect() as conn:
            row = self._ensure_player_unlocked(conn, pid, name)
            div = str(row['division'])
            th = DIVISION_THRESHOLDS.get(div, DIVISION_THRESHOLDS['D12'])
            hist_rows = conn.execute(
                """
                SELECT * FROM division_match_history
                WHERE pid = ? AND season_number = ?
                ORDER BY id ASC
                """,
                (int(pid), int(row['season_number'])),
            ).fetchall()
            history_list = [
                {
                    'division_point': int(h['division_point']),
                    'enemy_team_id': int(h['enemy_team_id']),
                    'home_score': int(h['home_score']),
                    'away_score': int(h['away_score']),
                    'enemy_name': str(h['enemy_name']),
                    'is_finished_match': 'YES',
                    'win_lose': str(h['win_lose']),
                    'enemy_cpu_level': '',
                    'enemy_side': str(h['enemy_side']),
                }
                for h in hist_rows
            ]
            return {
                'division': div,
                'demotion_point': int(th['demotion']),
                'promotion_point': int(th['promotion']),
                'doublerank_promotion_point': int(th['double']),
                'other_match_num': int(row['other_match_num']),
                'match_record': {
                    'win_count': int(row['season_wins']),
                    'lose_count': int(row['season_losses']),
                    'draw_count': int(row['season_draws']),
                    'win_s_max': int(row['cont_win_max']),
                    'rating': int(row['rating']),
                },
                'match_history_list': history_list,
            }

    def get_division_point_info(self, pid: int, name: str = '') -> Dict[str, Any]:
        """Return CMD_GET_DIVISION_POINT_INFO payload matching /EBOOT.ELF 0x015374e8."""
        with self.lock, self._connect() as conn:
            self._ensure_player_unlocked(conn, pid, name)
            total_players = int(
                conn.execute('SELECT COUNT(*) AS cnt FROM division_seasons').fetchone()['cnt']
            )
            div_list = []
            for div in DIVISION_ORDER:
                rec = conn.execute(
                    'SELECT best_point FROM division_point_records WHERE pid = ? AND division_type = ?',
                    (int(pid), div),
                ).fetchone()
                best_pt = int(rec['best_point']) if rec else 0
                if best_pt > 0:
                    higher = int(
                        conn.execute(
                            'SELECT COUNT(*) AS cnt FROM division_point_records WHERE division_type = ? AND best_point > ?',
                            (div, best_pt),
                        ).fetchone()['cnt']
                    )
                    rank = higher + 1
                else:
                    rank = 0
                div_list.append({
                    'division_type': div,
                    'point': best_pt,
                    'rank': rank,
                })
            return {
                'server_num': max(total_players, 1),
                'division_list': div_list,
            }

    def get_team_list(self, team_class: str = '') -> List[Dict[str, Any]]:
        cls = str(team_class or '').strip().upper()
        if not cls or cls in ('ALL', 'NONE', 'ANY'):
            return [dict(t) for t in DEFAULT_DIVISION_TEAMS]
        filtered = [dict(t) for t in DEFAULT_DIVISION_TEAMS if t['team_class'] == cls]
        return filtered if filtered else [dict(t) for t in DEFAULT_DIVISION_TEAMS]

    def record_match_result(
        self,
        pid: int,
        player_name: str,
        match_id: int,
        opponent_pid: int,
        opponent_name: str,
        my_side: str,
        home_score: int,
        away_score: int,
        my_team_id: int,
        enemy_team_id: int,
        opponent_rating: int = 400,
        match_category: str = 'RANKMATCH',
        gameend_reason: str = 'NORMAL_END',
        ex_type: str = 'NONE',
        pk_flag: str = 'NO',
    ) -> Dict[str, Any]:
        """Idempotently record a match result for one player and return post-match summary."""
        pid_i = int(pid)
        mid_i = int(match_id)
        side = 'AWAY' if str(my_side).upper() == 'AWAY' else 'HOME'
        enemy_side = 'HOME' if side == 'AWAY' else 'AWAY'
        hs = max(0, _to_int(home_score, 0))
        aw = max(0, _to_int(away_score, 0))
        my_goals = hs if side == 'HOME' else aw
        opp_goals = aw if side == 'HOME' else hs
        now = int(time.time())

        if my_goals > opp_goals:
            win_lose = 'WIN'
        elif my_goals < opp_goals:
            win_lose = 'LOSE'
        else:
            win_lose = 'DRAW'

        with self.lock, self._connect() as conn:
            row = self._ensure_player_unlocked(conn, pid_i, player_name)
            existing = conn.execute(
                'SELECT * FROM division_match_history WHERE pid = ? AND match_id = ?',
                (pid_i, mid_i),
            ).fetchone()
            if existing is not None:
                prev_total = int(row['total_wins']) + int(row['total_draws']) + int(row['total_losses'])
                boost_type = 'ROOKIE' if prev_total <= 5 else ('CONTWIN' if int(row['cont_win']) >= 5 else 'NONE')
                return {
                    'pid': pid_i,
                    'rating': int(existing['rating_after']),
                    'oldrating': int(existing['rating_before']),
                    'rating_boost_type': boost_type,
                    'rating_boost_rate': 2 if boost_type != 'NONE' else 1,
                    'division_point': int(existing['division_point']),
                    'win_lose': str(existing['win_lose']),
                    'contWin_num': int(row['cont_win']),
                    'team_id': int(existing['my_team_id']),
                    'side': str(existing['my_side']),
                    'already_recorded': True,
                }

            old_rating = int(row['rating'])
            prev_match_num = int(row['total_wins']) + int(row['total_draws']) + int(row['total_losses'])
            base_team_pts = get_team_division_point(my_team_id)
            if win_lose == 'WIN':
                div_pts = base_team_pts
                actual_score = 1.0
                s_wins, s_draws, s_losses = 1, 0, 0
                new_cont = int(row['cont_win']) + 1
            elif win_lose == 'DRAW':
                div_pts = base_team_pts // 3
                actual_score = 0.5
                s_wins, s_draws, s_losses = 0, 1, 0
                new_cont = 0
            else:
                div_pts = 0
                actual_score = 0.0
                s_wins, s_draws, s_losses = 0, 0, 1
                new_cont = 0

            new_cont_max = max(int(row['cont_win_max']), new_cont)
            expected = 1.0 / (1.0 + 10.0 ** ((int(opponent_rating) - old_rating) / 400.0))
            delta = round(32.0 * (actual_score - expected))
            if prev_match_num < 5:
                boost_type = 'ROOKIE'
                boost_rate = 2
            elif new_cont >= 5:
                boost_type = 'CONTWIN'
                boost_rate = 2
            else:
                boost_type = 'NONE'
                boost_rate = 1
            new_rating = max(100, old_rating + (delta * boost_rate if delta > 0 else delta))

            new_season_pts = int(row['season_points']) + div_pts
            new_other_match = max(0, int(row['other_match_num']) - 1)
            season_num = int(row['season_number'])
            div = str(row['division'])

            conn.execute(
                """
                UPDATE division_seasons
                SET season_points = ?, other_match_num = ?,
                    season_wins = season_wins + ?, season_draws = season_draws + ?, season_losses = season_losses + ?,
                    total_wins = total_wins + ?, total_draws = total_draws + ?, total_losses = total_losses + ?,
                    cont_win = ?, cont_win_max = ?,
                    total_goals = total_goals + ?, total_lost_goals = total_lost_goals + ?,
                    rating = ?, updated_at = ?
                WHERE pid = ?
                """,
                (
                    new_season_pts, new_other_match,
                    s_wins, s_draws, s_losses,
                    s_wins, s_draws, s_losses,
                    new_cont, new_cont_max,
                    my_goals, opp_goals,
                    new_rating, now, pid_i,
                ),
            )
            conn.execute(
                """
                INSERT INTO division_match_history (
                    pid, season_number, match_id, opponent_pid, enemy_name,
                    my_team_id, enemy_team_id, home_score, away_score,
                    my_side, enemy_side, win_lose, division_point,
                    rating_before, rating_after, match_category, gameend_reason,
                    ex_type, pk_flag, played_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pid_i, season_num, mid_i, int(opponent_pid), str(opponent_name),
                    int(my_team_id), int(enemy_team_id), hs, aw,
                    side, enemy_side, win_lose, div_pts,
                    old_rating, new_rating, str(match_category), str(gameend_reason),
                    str(ex_type), str(pk_flag), now,
                ),
            )
            conn.execute(
                """
                INSERT INTO division_point_records (pid, division_type, best_point, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(pid, division_type) DO UPDATE SET
                    best_point = MAX(best_point, excluded.best_point),
                    updated_at = excluded.updated_at
                """,
                (pid_i, div, new_season_pts, now),
            )
            conn.commit()
            return {
                'pid': pid_i,
                'rating': new_rating,
                'oldrating': old_rating,
                'rating_boost_type': boost_type,
                'rating_boost_rate': boost_rate,
                'division_point': div_pts,
                'win_lose': win_lose,
                'contWin_num': new_cont,
                'team_id': int(my_team_id),
                'side': side,
                'already_recorded': False,
            }

    def finish_season(self, pid: int, name: str = '') -> Dict[str, Any]:
        """Evaluate promotion/relegation at end of 10-match season and reset for next season."""
        pid_i = int(pid)
        now = int(time.time())
        with self.lock, self._connect() as conn:
            row = self._ensure_player_unlocked(conn, pid_i, name)
            old_div = str(row['division'])
            pts = int(row['season_points'])
            th = DIVISION_THRESHOLDS.get(old_div, DIVISION_THRESHOLDS['D12'])
            idx = DIVISION_ORDER.index(old_div) if old_div in DIVISION_ORDER else 0

            outcome = 'STAY'
            if th['double'] > 0 and pts >= th['double']:
                new_idx = min(len(DIVISION_ORDER) - 1, idx + 2)
                outcome = 'DOUBLE_PROMOTION'
            elif th['promotion'] > 0 and pts >= th['promotion']:
                new_idx = min(len(DIVISION_ORDER) - 1, idx + 1)
                outcome = 'PROMOTION'
            elif th['demotion'] > 0 and pts < th['demotion']:
                new_idx = max(0, idx - 1)
                outcome = 'DEMOTION'
            else:
                new_idx = idx

            new_div = DIVISION_ORDER[new_idx]
            max_idx = DIVISION_ORDER.index(str(row['max_division'])) if str(row['max_division']) in DIVISION_ORDER else 0
            new_max_div = DIVISION_ORDER[max(max_idx, new_idx)]

            if pts > 0:
                conn.execute(
                    """
                    INSERT INTO division_point_records (pid, division_type, best_point, updated_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(pid, division_type) DO UPDATE SET
                        best_point = MAX(best_point, excluded.best_point),
                        updated_at = excluded.updated_at
                    """,
                    (pid_i, old_div, pts, now),
                )

            new_season = int(row['season_number']) + 1
            conn.execute(
                """
                UPDATE division_seasons
                SET division = ?, max_division = ?, season_number = ?,
                    season_points = 0, other_match_num = ?,
                    season_wins = 0, season_draws = 0, season_losses = 0,
                    updated_at = ?
                WHERE pid = ?
                """,
                (new_div, new_max_div, new_season, SEASON_MATCH_LIMIT, now, pid_i),
            )
            conn.commit()
            return {
                'old_division': old_div,
                'new_division': new_div,
                'season_points': pts,
                'outcome': outcome,
                'season_number': new_season,
                'other_match_num': SEASON_MATCH_LIMIT,
            }

    def get_game_results(
        self,
        pid: int,
        game_res_type: str = 'RANKMATCH',
        limit: int = 20,
        npid_lookup: Optional[Dict[int, Dict[str, Any]]] = None,
    ) -> List[Dict[str, Any]]:
        """Return CMD_GET_GAMERESULTS rlist entries matching /EBOOT.ELF 0x0153f96c."""
        with self.lock, self._connect() as conn:
            me = self._ensure_player_unlocked(conn, pid)
            rows = conn.execute(
                """
                SELECT * FROM division_match_history
                WHERE pid = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (int(pid), max(1, int(limit))),
            ).fetchall()

        rlist = []
        for h in rows:
            my_pid = int(h['pid'])
            opp_pid = int(h['opponent_pid'])
            my_name = str(me['player_name'])
            opp_name = str(h['enemy_name'])
            my_side = str(h['my_side'])
            opp_side = str(h['enemy_side'])
            hs = int(h['home_score'])
            aw = int(h['away_score'])

            home_team = int(h['my_team_id']) if my_side == 'HOME' else int(h['enemy_team_id'])
            away_team = int(h['enemy_team_id']) if my_side == 'HOME' else int(h['my_team_id'])

            def _p_entry(p_id: int, p_name: str, p_side: str) -> Dict[str, Any]:
                npid_val = (npid_lookup or {}).get(p_id) or {
                    'handler': {'data': p_name, 'term': 0, 'dummy': [0, 0, 0]},
                    'opt': b'a5idps3\x00',
                    'reserved': [1, 0, 0, 0, 0, 0, 0, 0],
                }
                return {
                    'pid': p_id,
                    'npid': npid_val,
                    'xuid': 0,
                    'xuid_one': 'NotImplement',
                    'psn_user_id': _make_psn_user_id(p_name),
                    'name': p_name,
                    'side': p_side,
                    'is_com': 'NO',
                    'cpu_level': 'NORMAL',
                    'is_beginner': 'NO',
                    'is_follow': 'NO',
                    'is_guest': 'NO',
                }

            players = (
                [_p_entry(my_pid, my_name, 'HOME'), _p_entry(opp_pid, opp_name, 'AWAY')]
                if my_side == 'HOME'
                else [_p_entry(opp_pid, opp_name, 'HOME'), _p_entry(my_pid, my_name, 'AWAY')]
            )
            rlist.append({
                'date': int(h['played_at']),
                'ex_type': str(h['ex_type']),
                'pk_flag': str(h['pk_flag']),
                'no_match': 'NO',
                'player': players,
                'team': [home_team, away_team],
                'score': {
                    'score_pk': [0, 0],
                    'score_1st': [hs, aw],
                    'score_2nd': [0, 0],
                    'score_ex1st': [0, 0],
                    'score_ex2nd': [0, 0],
                },
                'match_category': str(h['match_category'] or 'RANKMATCH'),
                'gameend_reason': str(h['gameend_reason'] or 'NORMAL_END'),
            })
        return rlist

    def get_recent_wdl(self, pid: int, limit: int = 5) -> List[Dict[str, Any]]:
        with self.lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT my_team_id, win_lose FROM division_match_history
                WHERE pid = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (int(pid), max(1, int(limit))),
            ).fetchall()
        if not rows:
            return [{'team_id': 0, 'game_result': ''}]
        return [
            {'team_id': int(r['my_team_id']), 'game_result': str(r['win_lose'])}
            for r in rows
        ]

    def _build_ranking_entry(self, row: sqlite3.Row, rank: int, point: int) -> Dict[str, Any]:
        name = str(row['player_name'])
        return {
            'user': {
                'pid': int(row['pid']),
                'name': name,
                'xuid': 0,
                'xuid_one': 'NotImplement',
                'psn_user_id': _make_psn_user_id(name),
                'npid': _make_json_npid(name),
                'division': str(row['division']),
                'favoriteTeam': str(row['favorite_team']),
                'favoritePlayer': str(row['favorite_player']),
                'intro': str(row['intro']),
                'manner': str(row['manner']),
                'match_record': {
                    'win_count': int(row['total_wins']),
                    'draw_count': int(row['total_draws']),
                    'lose_count': int(row['total_losses']),
                    'win_s_max': int(row['cont_win_max']),
                    'rating': int(row['rating']),
                },
            },
            'rank': int(rank),
            'point': int(point),
        }

    def get_division_ranking(
        self,
        division: str = 'D12',
        start_index: int = 0,
        limit: int = 50,
        target_pid: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Build JSON-safe response body for CMD_GET_DIVISION_RANKING* (0x0161978c / 0x0161b360)."""
        div = str(division or 'D12').strip().upper()
        if div not in DIVISION_ORDER:
            div = 'D12'
        with self.lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM division_seasons
                WHERE division = ?
                ORDER BY season_points DESC, rating DESC, pid ASC
                """,
                (div,),
            ).fetchall()

        total = len(rows)
        entries = [
            self._build_ranking_entry(r, idx + 1, int(r['season_points']))
            for idx, r in enumerate(rows)
        ]
        if target_pid is not None:
            t_idx = next((i for i, e in enumerate(entries) if e['user']['pid'] == int(target_pid)), None)
            if t_idx is None:
                return {'date': int(time.time()), 'rank_list': [], 'total_rank_num': total}
            s = max(0, t_idx - 5)
            sliced = entries[s:s + max(1, int(limit))]
        else:
            s = max(0, _to_int(start_index, 0))
            if s > 0 and s <= total:
                s -= 1  # PS3 start_index is often 1-based; fall back cleanly
            sliced = entries[s:s + max(1, int(limit))]
        return {
            'date': int(time.time()),
            'rank_list': sliced,
            'total_rank_num': total,
        }

    def get_overall_ranking(
        self,
        sort: str = 'RATING',
        order: str = 'DESC',
        start_index: int = 0,
        limit: int = 50,
        target_pid: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Build JSON-safe response body for CMD_GET_RANKING* (0x01624cfc / 0x016269ac)."""
        sort_key = str(sort or 'RATING').strip().upper()
        desc = str(order or 'DESC').strip().upper() != 'ASC'
        with self.lock, self._connect() as conn:
            rows = conn.execute('SELECT * FROM division_seasons').fetchall()

        def _metric(r: sqlite3.Row) -> float:
            if sort_key == 'WIN_NUM':
                return float(r['total_wins'])
            if sort_key == 'WIN_STRAIGHT':
                return float(r['cont_win_max'])
            if sort_key == 'WIN_RATE':
                tot = int(r['total_wins']) + int(r['total_draws']) + int(r['total_losses'])
                return (float(r['total_wins']) * 1000.0 / tot) if tot > 0 else 0.0
            return float(r['rating'])

        sorted_rows = sorted(rows, key=lambda r: (_metric(r), int(r['rating']), -int(r['pid'])), reverse=desc)
        total = len(sorted_rows)
        entries = [
            self._build_ranking_entry(r, idx + 1, int(round(_metric(r))))
            for idx, r in enumerate(sorted_rows)
        ]
        if target_pid is not None:
            t_idx = next((i for i, e in enumerate(entries) if e['user']['pid'] == int(target_pid)), None)
            if t_idx is None:
                return {'date': int(time.time()), 'rank_list': [], 'total_rank_num': total}
            s = max(0, t_idx - 5)
            sliced = entries[s:s + max(1, int(limit))]
        else:
            s = max(0, _to_int(start_index, 0))
            if s > 0 and s <= total:
                s -= 1
            sliced = entries[s:s + max(1, int(limit))]
        return {
            'date': int(time.time()),
            'rank_list': sliced,
            'total_rank_num': total,
        }

    def save_match_analyze(
        self,
        pid: int,
        analyze_data_type: str,
        analyze_data: Dict[str, Any],
    ) -> None:
        dtype = str(analyze_data_type or 'ONLINE_DIVISIONS')
        record: Dict[str, Any] = {
            'game_res': str(analyze_data.get('game_res') or 'DRAW'),
        }
        for field in MATCH_ANALYZE_INT_FIELDS:
            record[field] = _to_int(analyze_data.get(field), 0)
        ia = analyze_data.get('intercept_area', 0)
        record['intercept_area'] = ia if isinstance(ia, list) else _to_int(ia, 0)
        now = int(time.time())
        with self.lock, self._connect() as conn:
            self._ensure_player_unlocked(conn, pid)
            conn.execute(
                """
                INSERT INTO division_match_analyze (pid, analyze_data_type, payload_json, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (int(pid), dtype, json.dumps(record), now),
            )
            conn.execute(
                """
                DELETE FROM division_match_analyze
                WHERE pid = ? AND analyze_data_type = ? AND id NOT IN (
                    SELECT id FROM division_match_analyze
                    WHERE pid = ? AND analyze_data_type = ?
                    ORDER BY id DESC LIMIT 20
                )
                """,
                (int(pid), dtype, int(pid), dtype),
            )
            conn.commit()

    def get_match_analyze(
        self,
        target_pid: int,
        analyze_data_type: str = 'ONLINE_DIVISIONS',
        limit: int = 20,
    ) -> List[Dict[str, Any]]:
        dtype = str(analyze_data_type or 'ONLINE_DIVISIONS')
        with self.lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT payload_json FROM division_match_analyze
                WHERE pid = ? AND analyze_data_type = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (int(target_pid), dtype, max(1, int(limit))),
            ).fetchall()
        out = []
        for r in rows:
            try:
                out.append(json.loads(r['payload_json']))
            except Exception:
                continue
        return out

    def set_match_reject(self, pid: int, reject_pid: int, is_reject: bool, reject_name: str = '') -> None:
        p = int(pid)
        rp = int(reject_pid)
        if p == rp or rp <= 0:
            return
        with self.lock, self._connect() as conn:
            self._ensure_player_unlocked(conn, p)
            if is_reject:
                conn.execute(
                    """
                    INSERT INTO match_reject_list (pid, reject_pid, reject_name, created_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(pid, reject_pid) DO UPDATE SET
                        reject_name = CASE WHEN excluded.reject_name != '' THEN excluded.reject_name ELSE reject_name END
                    """,
                    (p, rp, str(reject_name), int(time.time())),
                )
            else:
                conn.execute(
                    'DELETE FROM match_reject_list WHERE pid = ? AND reject_pid = ?',
                    (p, rp),
                )
            conn.commit()

    def get_match_reject_list(self, pid: int) -> List[Dict[str, Any]]:
        with self.lock, self._connect() as conn:
            rows = conn.execute(
                'SELECT reject_pid, reject_name FROM match_reject_list WHERE pid = ? ORDER BY created_at DESC',
                (int(pid),),
            ).fetchall()
        return [{'pid': int(r['reject_pid']), 'name': str(r['reject_name'])} for r in rows]

    def is_rejected_pair(self, pid_a: int, pid_b: int) -> bool:
        a, b = int(pid_a), int(pid_b)
        with self.lock, self._connect() as conn:
            row = conn.execute(
                """
                SELECT 1 FROM match_reject_list
                WHERE (pid = ? AND reject_pid = ?) OR (pid = ? AND reject_pid = ?)
                LIMIT 1
                """,
                (a, b, b, a),
            ).fetchone()
        return row is not None

    def get_often_used_team_list(self, pid: int, limit: int = 10) -> Dict[str, Any]:
        """Return frequency-ranked team IDs & last used team ID from division_match_history."""
        pid_i = int(pid)
        lim = max(1, min(int(limit or 10), 50))
        with self.lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT my_team_id, COUNT(*) AS cnt, MAX(played_at) AS last_ts
                FROM division_match_history
                WHERE pid = ? AND my_team_id > 0
                GROUP BY my_team_id
                ORDER BY cnt DESC, last_ts DESC, my_team_id ASC
                LIMIT ?
                """,
                (pid_i, lim),
            ).fetchall()
            last_row = conn.execute(
                """
                SELECT my_team_id FROM division_match_history
                WHERE pid = ? AND my_team_id > 0
                ORDER BY played_at DESC, id DESC
                LIMIT 1
                """,
                (pid_i,),
            ).fetchone()
        team_ids = [int(r['my_team_id']) for r in rows]
        last_tid = int(last_row['my_team_id']) if last_row else 0
        return {
            'used_team_id_list': team_ids,
            'used_team_id_list_num': len(team_ids),
            'last_used_team_id': last_tid,
        }

    def get_herostats(
        self,
        pid: int,
        name: str = '',
        extra_matches: int = 0,
        extra_wins: int = 0,
        extra_losses: int = 0,
        extra_goals: int = 0,
        extra_lost_goals: int = 0,
    ) -> Dict[str, Any]:
        """Return the 13 exact CMD_GET_HEROSTATS fields verified at /EBOOT.ELF 0x022f4418."""
        pid_i = int(pid)
        with self.lock, self._connect() as conn:
            row = self._ensure_player_unlocked(conn, pid_i, name)
            last_row = conn.execute(
                """
                SELECT win_lose FROM division_match_history
                WHERE pid = ?
                ORDER BY played_at DESC, id DESC
                LIMIT 1
                """,
                (pid_i,),
            ).fetchone()
        div_wins = int(row['total_wins'])
        div_losses = int(row['total_losses'])
        div_draws = int(row['total_draws'])
        div_matches = div_wins + div_losses + div_draws
        last_wl = str(last_row['win_lose']).upper() if last_row else ''
        return {
            'total_match_num': div_matches + int(extra_matches),
            'is_current_match_win': 'YES' if last_wl == 'WIN' else 'NO',
            'is_current_match_lose': 'YES' if last_wl == 'LOSE' else 'NO',
            'division_match_num': div_matches,
            'division_win_num': div_wins,
            'myclub_division_match_num': 0,
            'myclub_division_win_num': 0,
            'myclub_division_sim_match_num': 0,
            'myclub_division_sim_win_num': 0,
            'total_win_num': div_wins + int(extra_wins),
            'total_lose_num': div_losses + int(extra_losses),
            'total_goal_num': int(row['total_goals']) + int(extra_goals),
            'total_lostgoal_num': int(row['total_lost_goals']) + int(extra_lost_goals),
        }

    def set_track_record(self, pid: int, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Persist forward-compatible CMD_SET_TRACKRECORD payload (merged JSON per pid)."""
        pid_i = int(pid)
        now = int(time.time())
        filtered = {
            str(k): v
            for k, v in (payload or {}).items()
            if str(k) not in ('msgid', 'rqid', 'client')
        }
        with self.lock, self._connect() as conn:
            cur = conn.execute(
                'SELECT payload_json FROM division_track_records WHERE pid = ?',
                (pid_i,),
            ).fetchone()
            merged: Dict[str, Any] = {}
            if cur and cur['payload_json']:
                try:
                    loaded = json.loads(cur['payload_json'])
                    if isinstance(loaded, dict):
                        merged.update(loaded)
                except Exception:
                    pass
            merged.update(filtered)
            conn.execute(
                """
                INSERT INTO division_track_records (pid, payload_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(pid) DO UPDATE SET
                    payload_json = excluded.payload_json,
                    updated_at = excluded.updated_at
                """,
                (pid_i, json.dumps(merged, default=str), now),
            )
            conn.commit()
            return merged

    def get_track_record(self, pid: int) -> Dict[str, Any]:
        with self.lock, self._connect() as conn:
            cur = conn.execute(
                'SELECT payload_json FROM division_track_records WHERE pid = ?',
                (int(pid),),
            ).fetchone()
            if cur and cur['payload_json']:
                try:
                    loaded = json.loads(cur['payload_json'])
                    if isinstance(loaded, dict):
                        return loaded
                except Exception:
                    pass
        return {}
