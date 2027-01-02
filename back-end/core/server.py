import argparse
import datetime
import json
import logging
import os
import sqlite3
import ssl
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if base_dir not in sys.path:
    sys.path.insert(0, base_dir)

from config.config import DNS_CONFIG, GAME_CONFIG, SERVER_CONFIG, get_local_lan_ip, is_private_ipv4, select_advertise_ip
from core.error_tracker import ErrorTracker
from core.gate_server import PES2018GateServer
from game.competition_manager import OnlineCompetitionManager
from game.core_account_manager import CoreAccountManager
from game.division_manager import OnlineDivisionManager
from game.friendly_manager import FriendlyMatchManager
from game.lobby_manager import LobbyManager
from game.match_manager import MatchManager
from game.profile_store import PlayerProfileStore
from game.quickmatch_manager import QuickMatchManager
from game.subscription_store import SubscriptionStore
from game.teamplay_manager import TeamPlayManager
from network.dns_server import LocalDNS, SimpleDNSServer
from network.gamerelay_server import GameRelayHandler
from network.stun_server import STUNServer

os.makedirs('logs', exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s %(levelname)s %(message)s',
    handlers=[
        logging.FileHandler('logs/pes_server.log', encoding='utf-8'),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger('PES2018_SERVER')


class PES2018ServerState:
    def __init__(self, db_path=None, log_dir='logs', public_ip=None, local_ip=None):
        self.profiles = PlayerProfileStore(db_path=db_path)
        self.subscriptions = SubscriptionStore(db_path=db_path)
        self.divisions = OnlineDivisionManager(db_path=self.profiles.db_path)
        self.competitions = OnlineCompetitionManager(db_path=self.profiles.db_path)
        self.teamplay = TeamPlayManager(db_path=self.profiles.db_path)
        self.core_accounts = CoreAccountManager(db_path=self.profiles.db_path)
        self.friendly = FriendlyMatchManager(db_path=self.profiles.db_path)
        self.quickmatch = QuickMatchManager(db_path=self.profiles.db_path)
        self.lobbies = LobbyManager()
        self.matches = MatchManager()
        self.local_ip = (local_ip or DNS_CONFIG.get('local_ip') or '').strip() or get_local_lan_ip()
        self.public_ip = (public_ip or DNS_CONFIG.get('public_ip') or DNS_CONFIG.get('target_ip') or '').strip() or None
        if not self.public_ip and not is_private_ipv4(self.local_ip):
            self.public_ip = self.local_ip
        self.lan_ip = self.public_ip or self.local_ip
        self.gate_port = SERVER_CONFIG.get('gate_tcp_port', 15010)
        self.log_dir = log_dir
        os.makedirs(self.log_dir, exist_ok=True)
        self.error_tracker = ErrorTracker(log_dir=self.log_dir)
        self.ntl_log_path = os.path.join(self.log_dir, 'ntl_http_requests.jsonl')
        self.log_lock = threading.Lock()
        self.started_at = time.time()
        self.gate_server = None
        self.ncl_dispatcher = None
        self.shutdown_callback = None
        self.service_status = {
            'dns': False,
            'http_ntl': False,
            'gate_ncl': False,
            'stun': False,
            'internal_api': True,
        }

    def record_ntl_request(self, client_ip: str, method: str, full_path: str, headers: dict, raw_body: bytes) -> dict:
        body_utf8 = raw_body.decode('utf-8', errors='replace')
        parsed_payload = None

        # Attempt URL-encoded form parsing (e.g. req={...}) or direct JSON parsing
        try:
            if raw_body.strip().startswith((b'{', b'[')):
                parsed_payload = json.loads(body_utf8)
            elif b'=' in raw_body:
                qs_map = {k: v[0] if len(v) == 1 else v for k, v in parse_qs(body_utf8, keep_blank_values=True).items()}
                if 'req' in qs_map and isinstance(qs_map['req'], str):
                    req_val = qs_map['req'].strip()
                    try:
                        qs_map['req_json'] = json.loads(req_val)
                    except Exception:
                        try:
                            decoded_req = bytes.fromhex(req_val).decode('utf-8')
                            qs_map['req_decoded'] = decoded_req
                            qs_map['req_json'] = json.loads(decoded_req)
                        except Exception:
                            pass
                parsed_payload = qs_map
        except Exception:
            parsed_payload = None

        entry = {
            'timestamp': datetime.datetime.now().isoformat(),
            'client_ip': client_ip,
            'method': method,
            'path': full_path,
            'headers': headers,
            'body_size': len(raw_body),
            'body_utf8': body_utf8,
            'body_hex': raw_body.hex(),
            'parsed_payload': parsed_payload,
        }
        with self.log_lock:
            with open(self.ntl_log_path, 'a', encoding='utf-8') as f:
                f.write(json.dumps(entry) + '\n')

        print(
            f"[NTL HTTP] {method} {full_path} from {client_ip} ({len(raw_body)}B)\n"
            f"  Headers: {json.dumps(headers)}\n"
            f"  Body UTF8: {body_utf8}\n"
            f"  Body HEX : {raw_body.hex()}"
        )
        return entry

    def resolve_ip_for_client(self, client_ip: str = '') -> str:
        if self.public_ip:
            return select_advertise_ip(client_ip, public_ip=self.public_ip, local_ip=self.local_ip)
        return self.lan_ip

    def build_gate_info_text(self, client_ip: str = '') -> str:
        """
        Build Konami NTL GateInfo.php plain-text response verified against EBOOT.ELF @ va=0x012ed970..0x012ede70.
        PS3 libntl splits lines on '\\n' and keys on ':', checking:
          STATUS: 200, API_STATUS: 0, LOG_ACTIVE: 0, SERVER_TIME: <unix>, PUT_LOG_URL: <url>
        """
        http_port = SERVER_CONFIG.get('http_port', 80)
        adv_ip = self.resolve_ip_for_client(client_ip)
        base = f"http://{adv_ip}" if http_port == 80 else f"http://{adv_ip}:{http_port}"
        return (
            f"STATUS: 200\n"
            f"API_STATUS: 0\n"
            f"LOG_ACTIVE: 0\n"
            f"SERVER_TIME: {int(time.time())}\n"
            f"PUT_LOG_URL: {base}/ntl/api/PutLog.php\n"
        )

    def build_admin_consoles_payload(self) -> dict:
        """Build read-only snapshot of connected PS3 consoles, NCL rooms, and Quick Match queue for the web dashboard."""
        playing_states = ('SETENV', 'DATASYNC', 'MATCH', 'INGAME', 'PLAYING')
        consoles = []
        rooms = []
        quickmatch_queue = []
        quickmatch_active_matches = 0

        active_ips = set()
        active_sessions = set()
        enforce_socket_check = False
        if self.gate_server is not None and getattr(self.gate_server, 'running', False):
            enforce_socket_check = True
            with self.gate_server.clients_lock:
                for addr in self.gate_server.active_clients.keys():
                    if isinstance(addr, tuple) and addr:
                        active_ips.add(str(addr[0]))
                        if len(addr) > 1 and addr[1]:
                            active_sessions.add(f"{addr[0]}:{addr[1]}")
                    elif addr:
                        key_str = str(addr)
                        active_sessions.add(key_str)
                        active_ips.add(key_str.split(':', 1)[0])

        disp = self.ncl_dispatcher
        if disp is not None:
            with disp.lock:
                pid_map = {pid: dict(info) for pid, info in disp.pid_info.items()}
                raw_rooms = [dict(rm) for rm in disp.rooms.values()]
                qm_pids = list(disp.quickmatch_queue)
                qm_pairs = {pid: dict(pair) for pid, pair in disp.quickmatch_pairs.items()}

            unique_qm_matches = {
                int(pair['match_id'])
                for pair in qm_pairs.values()
                if isinstance(pair, dict) and 'match_id' in pair
            }
            quickmatch_active_matches = len(unique_qm_matches)

            for pid, info in pid_map.items():
                ip = str(info.get('ip') or '')
                sess_key = str(info.get('session_key') or ip)
                room_id = int(info.get('room_id') or 0)
                in_qm = pid in qm_pids
                in_qm_pair = pid in qm_pairs

                if enforce_socket_check and ip not in active_ips:
                    continue

                if room_id > 0:
                    rm_obj = next((r for r in raw_rooms if int(r.get('room_id', 0)) == room_id), None)
                    rm_state = str(rm_obj.get('status', '')).upper() if rm_obj else ''
                    rm_phase = str(rm_obj.get('game_phase', '')).upper() if rm_obj else ''
                    is_playing = rm_state in playing_states or rm_phase in playing_states
                    state_key = 'playing' if is_playing else 'waiting_room'
                    state_label = f"Bertanding di Room #{room_id}" if is_playing else f"Menunggu di Room #{room_id}"
                elif in_qm_pair:
                    state_key = 'playing'
                    state_label = 'Bertanding di Quick Match (1v1)'
                elif in_qm:
                    state_key = 'quick_match'
                    state_label = 'Mencari Lawan Quick Match'
                else:
                    state_key = 'online_menu'
                    state_label = 'Aktif di Menu Online'

                consoles.append({
                    'pid': int(pid),
                    'name': str(info.get('name') or f"PS3-{pid}"),
                    'ip': ip,
                    'room_id': room_id,
                    'state': state_key,
                    'state_label': state_label,
                    'nat_label': 'LAN Lokal' if is_private_ipv4(ip) else 'Publik Online',
                })

            for rm in raw_rooms:
                p_list = list(rm.get('players') or [])
                owner_pid = int(rm.get('owner_pid') or (p_list[0] if p_list else 0))
                raw_status = str(rm.get('status') or 'WAITING').upper()
                raw_phase = str(rm.get('game_phase') or '').upper()
                max_p = int(rm.get('max_players') or 2)
                is_playing = raw_status in playing_states or raw_phase in playing_states
                effective_phase = raw_phase if raw_phase in playing_states else (raw_status if is_playing else (raw_phase or raw_status))

                def _player_card(mpid: int) -> dict:
                    p = pid_map.get(int(mpid), {})
                    acct = f"ps3_{int(mpid)}"
                    prof = self.profiles.get_profile(acct) or {}
                    pref_team = str(prof.get('preferred_team') or '').strip()
                    return {
                        'pid': int(mpid),
                        'name': str(p.get('name') or f"PS3-{mpid}"),
                        'ip': str(p.get('ip') or '-'),
                        'team': f"Tim Profil: {pref_team}" if pref_team else 'Profil Lokal Aktif',
                        'is_owner': int(mpid) == owner_pid,
                    }

                def _build_side_card(side_pids: list) -> dict | None:
                    if not side_pids:
                        return None
                    card = _player_card(side_pids[0])
                    if len(side_pids) > 1:
                        extra_names = [
                            str(pid_map.get(int(mp), {}).get('name') or f"PS3-{mp}")
                            for mp in side_pids[1:]
                        ]
                        card['name'] = f"{card['name']} + {', '.join(extra_names)}"
                        card['team'] = f"Skuad Team Play ({len(side_pids)} pemain)"
                    return card

                entry_map = rm.get('entry_map') or {}
                if len(p_list) <= 2 and max_p <= 2:
                    home_pids = [p_list[0]] if len(p_list) >= 1 else []
                    away_pids = [p_list[1]] if len(p_list) >= 2 else []
                else:
                    home_pids = [
                        mp for mp in p_list
                        if str(entry_map.get(mp, {}).get('side', 'HOME')).upper() != 'AWAY'
                    ]
                    away_pids = [
                        mp for mp in p_list
                        if str(entry_map.get(mp, {}).get('side', 'HOME')).upper() == 'AWAY'
                    ]
                    if not home_pids and away_pids:
                        home_pids = [away_pids.pop(0)]

                home_card = _build_side_card(home_pids)
                away_card = _build_side_card(away_pids)
                lobby_id_str = str(rm.get('lobby_id') or '1')
                lobby_obj = self.lobbies.get_lobby(lobby_id_str)
                room_mode = str(rm.get('room_mode') or ('teamplay' if max_p > 2 else 'friendly'))
                default_lobby_name = (
                    f"G442 Team Play 0{rm.get('block_id', 1)}"
                    if room_mode == 'teamplay'
                    else (lobby_obj.room_name if lobby_obj else f"G442 Friendly 0{lobby_id_str}")
                )
                lobby_label = str(rm.get('lobby_name') or default_lobby_name)

                rooms.append({
                    'room_id': int(rm.get('room_id') or 0),
                    'room_name': str(rm.get('name') or ('Team Play Room' if room_mode == 'teamplay' else 'Friendly Match Room')),
                    'room_mode': room_mode,
                    'lobby_name': lobby_label,
                    'is_locked': str(rm.get('is_passwd') or 'NO').upper() == 'YES',
                    'status': 'playing' if is_playing else 'waiting',
                    'game_phase': effective_phase,
                    'status_label': f"Sedang Bertanding ({len(p_list)}/{max_p})" if is_playing else f"Menunggu Pemain ({len(p_list)}/{max_p})" if room_mode == 'teamplay' else f"Menunggu Lawan ({len(p_list)}/{max_p})",
                    'player_count': len(p_list),
                    'max_players': max_p,
                    'home': home_card,
                    'away': away_card,
                })

            for qpid in qm_pids:
                p = pid_map.get(int(qpid), {})
                quickmatch_queue.append({
                    'pid': int(qpid),
                    'name': str(p.get('name') or f"PS3-{qpid}"),
                    'ip': str(p.get('ip') or '-'),
                })

        return {
            'consoles': consoles,
            'rooms': rooms,
            'quickmatch_queue': quickmatch_queue,
            'quickmatch_active_matches': quickmatch_active_matches,
            'lobbies': self.lobbies.list_lobbies(),
        }

    def build_admin_overview_payload(self) -> dict:
        """Build unified overview payload for the Laravel dashboard home page."""
        live = self.build_admin_consoles_payload()
        rooms = live['rooms']
        playing_rooms = sum(1 for r in rooms if r.get('status') == 'playing')
        waiting_rooms = sum(1 for r in rooms if r.get('status') == 'waiting')
        qm_matches = int(live.get('quickmatch_active_matches') or 0)
        active_matches = max(len(self.matches.active_matches), playing_rooms + qm_matches)

        return {
            'status': 'online',
            'game': GAME_CONFIG['title'],
            'version': GAME_CONFIG['version'],
            'platform': GAME_CONFIG['platform'],
            'rental_name': GAME_CONFIG['rental_name'],
            'lan_ip': self.lan_ip,
            'gate_tcp_port': self.gate_port,
            'http_port': SERVER_CONFIG.get('http_port', 80),
            'api_port': SERVER_CONFIG.get('port', 5739),
            'stun_port': SERVER_CONFIG.get('stun_port', 3478),
            'dns_port': DNS_CONFIG.get('listen_port', 53),
            'uptime_seconds': max(0, int(time.time() - self.started_at)),
            'services': dict(self.service_status),
            'modes_enabled': GAME_CONFIG['modes_enabled'],
            'stats': {
                'connected_ps3': len(live['consoles']),
                'active_rooms': len(rooms),
                'waiting_rooms': waiting_rooms,
                'quickmatch_queue': len(live['quickmatch_queue']),
                'queued_players': len(live['quickmatch_queue']) + waiting_rooms,
                'active_matches': active_matches,
                'saved_profiles': self.profiles.count_profiles(),
                'subscription_summary': self.subscriptions.get_summary(),
            },
            'active_rooms': rooms[:5],
            'recent_logs': self.error_tracker.read_recent_entries(limit=5),
        }

    def build_admin_subscriptions_payload(self) -> dict:
        """Build PSN Online ID billing/trial/subscription overview enriched with live online state."""
        live = self.build_admin_consoles_payload()
        online_names = {str(c.get('name') or '').strip().lower() for c in live['consoles']}

        items = self.subscriptions.list_subscriptions()
        for item in items:
            pkey = str(item.get('psn_key') or '').lower()
            item['is_online_now'] = bool(pkey) and (pkey in online_names)

        return {
            'settings': self.subscriptions.get_settings(),
            'summary': self.subscriptions.get_summary(),
            'subscriptions': items,
        }

    def build_public_summary_payload(
        self,
        search_query: str = '',
        limit: int = 20,
        target_pid: int = 0,
    ) -> dict:
        """Read-only public summary aggregating all 5 online modes with zero IP/billing exposure."""
        q_raw = str(search_query or '').strip()
        q_low = q_raw.lower()
        lim = max(1, min(int(limit or 20), 50))
        t_pid = max(0, int(target_pid or 0))

        def _safe_all(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> list:
            try:
                return [dict(r) for r in conn.execute(sql, params).fetchall()]
            except sqlite3.OperationalError:
                return []

        def _safe_scalar(conn: sqlite3.Connection, sql: str, params: tuple = (), default: int = 0) -> int:
            try:
                row = conn.execute(sql, params).fetchone()
                return int(row[0]) if row and row[0] is not None else default
            except sqlite3.OperationalError:
                return default

        online_now = 0
        if self.ncl_dispatcher is not None:
            with self.ncl_dispatcher.lock:
                online_now = len(self.ncl_dispatcher.pid_info)

        conn = sqlite3.connect(self.profiles.db_path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA journal_mode=WAL;')
        try:
            # Build unified pid -> display name map (no IPs)
            name_map: dict[int, str] = {}
            for r in _safe_all(conn, 'SELECT pid, psn_id FROM psn_pid_bindings'):
                if int(r['pid']) > 0 and r['psn_id']:
                    name_map[int(r['pid'])] = str(r['psn_id'])
            for r in _safe_all(conn, 'SELECT pid, player_name FROM division_seasons'):
                p_id = int(r['pid'])
                if p_id > 0 and p_id not in name_map and r['player_name']:
                    name_map[p_id] = str(r['player_name'])
            for r in _safe_all(conn, 'SELECT pid, player_name FROM tp_match_history'):
                p_id = int(r['pid'])
                if p_id > 0 and p_id not in name_map and r['player_name']:
                    name_map[p_id] = str(r['player_name'])
            for r in _safe_all(conn, 'SELECT account_name, display_name FROM player_profiles'):
                acct = str(r.get('account_name') or '')
                if acct.startswith('ps3_'):
                    try:
                        p_id = int(acct[4:])
                        if p_id > 0 and p_id not in name_map and r['display_name']:
                            name_map[p_id] = str(r['display_name'])
                    except ValueError:
                        pass

            # Totals per mode
            div_matches = _safe_scalar(conn, 'SELECT COUNT(DISTINCT match_id) FROM division_match_history')
            qm_matches = _safe_scalar(conn, 'SELECT COUNT(*) FROM quickmatch_history')
            fr_matches = _safe_scalar(conn, 'SELECT COUNT(*) FROM friendly_match_history')
            comp_matches = _safe_scalar(conn, 'SELECT COUNT(*) FROM complg_matches')
            tp_matches = _safe_scalar(conn, 'SELECT COUNT(DISTINCT match_id) FROM tp_match_history WHERE match_id > 0')
            if tp_matches == 0:
                tp_matches = _safe_scalar(conn, 'SELECT COUNT(*) FROM tp_match_history')

            registered_players = max(
                len(name_map),
                _safe_scalar(conn, 'SELECT COUNT(*) FROM player_profiles'),
                _safe_scalar(conn, 'SELECT COUNT(*) FROM division_seasons'),
                _safe_scalar(conn, 'SELECT COUNT(*) FROM psn_pid_bindings'),
            )

            # Online Divisions leaderboard
            div_rows_all = _safe_all(
                conn,
                """
                SELECT pid, player_name, division, max_division, rating, manner,
                       total_wins, total_draws, total_losses, total_goals,
                       total_lost_goals, cont_win_max, season_points
                FROM division_seasons
                ORDER BY rating DESC, total_wins DESC, pid ASC
                """,
            )
            div_board = []
            for idx, r in enumerate(div_rows_all, start=1):
                p_id = int(r['pid'])
                pname = str(name_map.get(p_id) or r['player_name'] or f'PS3_{p_id}')
                if q_low and q_low not in pname.lower():
                    continue
                wins = int(r['total_wins'] or 0)
                draws = int(r['total_draws'] or 0)
                losses = int(r['total_losses'] or 0)
                goals = int(r['total_goals'] or 0)
                lost = int(r['total_lost_goals'] or 0)
                div_board.append({
                    'rank': idx,
                    'pid': p_id,
                    'name': pname,
                    'division': str(r['division'] or 'D12'),
                    'max_division': str(r['max_division'] or 'D12'),
                    'rating': int(r['rating'] or 400),
                    'manner': str(r['manner'] or 'A'),
                    'wins': wins,
                    'draws': draws,
                    'losses': losses,
                    'matches': wins + draws + losses,
                    'goals': goals,
                    'lost_goals': lost,
                    'goal_diff': goals - lost,
                    'cont_win_max': int(r['cont_win_max'] or 0),
                    'season_points': int(r['season_points'] or 0),
                })
                if len(div_board) >= lim:
                    break

            # Online Competitions (COMPLG & COMPEV)
            complg_out = []
            for c in _safe_all(conn, 'SELECT * FROM complg_competitions ORDER BY compe_id ASC'):
                cid = int(c['compe_id'])
                p_cnt = _safe_scalar(conn, 'SELECT COUNT(*) FROM complg_entries WHERE compe_id = ?', (cid,))
                m_cnt = _safe_scalar(conn, 'SELECT COUNT(*) FROM complg_matches WHERE compe_id = ?', (cid,))
                standings = []
                for idx, st in enumerate(
                    _safe_all(
                        conn,
                        """
                        SELECT pid, player_name, team_name, win_count, draw_count, lose_count,
                               point, score, loss
                        FROM complg_standings
                        WHERE compe_id = ?
                        ORDER BY point DESC, (score - loss) DESC, score DESC, pid ASC
                        LIMIT 10
                        """,
                        (cid,),
                    ),
                    start=1,
                ):
                    spid = int(st['pid'])
                    standings.append({
                        'rank': idx,
                        'pid': spid,
                        'name': str(name_map.get(spid) or st['player_name'] or f'PS3_{spid}'),
                        'team_name': str(st['team_name'] or ''),
                        'wins': int(st['win_count'] or 0),
                        'draws': int(st['draw_count'] or 0),
                        'losses': int(st['lose_count'] or 0),
                        'points': int(st['point'] or 0),
                        'goals': int(st['score'] or 0),
                        'lost_goals': int(st['loss'] or 0),
                    })
                top_scorers = [
                    {
                        'pid': int(ps['pid']),
                        'name': str(name_map.get(int(ps['pid'])) or ps['player_name'] or f"PS3_{ps['pid']}"),
                        'team_name': str(ps['team_name'] or ''),
                        'goals': int(ps['goals'] or 0),
                    }
                    for ps in _safe_all(
                        conn,
                        'SELECT pid, player_name, team_name, goals FROM complg_player_stats WHERE compe_id = ? AND goals > 0 ORDER BY goals DESC, pid ASC LIMIT 5',
                        (cid,),
                    )
                ]
                top_assists = [
                    {
                        'pid': int(ps['pid']),
                        'name': str(name_map.get(int(ps['pid'])) or ps['player_name'] or f"PS3_{ps['pid']}"),
                        'team_name': str(ps['team_name'] or ''),
                        'assists': int(ps['assists'] or 0),
                    }
                    for ps in _safe_all(
                        conn,
                        'SELECT pid, player_name, team_name, assists FROM complg_player_stats WHERE compe_id = ? AND assists > 0 ORDER BY assists DESC, pid ASC LIMIT 5',
                        (cid,),
                    )
                ]
                complg_out.append({
                    'compe_id': cid,
                    'compe_name': str(c['compe_name']),
                    'status': str(c['status']),
                    'is_pre_end': str(c.get('is_pre_end') or 'NO'),
                    'playoff_round': str(c.get('playoff_round') or 'NONE'),
                    'champion_name': str(c.get('champion_name') or ''),
                    'player_count': p_cnt,
                    'match_count': m_cnt,
                    'standings': standings,
                    'top_scorers': top_scorers,
                    'top_assists': top_assists,
                })

            compev_out = []
            for ev in _safe_all(conn, 'SELECT * FROM compev_competitions ORDER BY compe_id ASC'):
                ecid = int(ev['compe_id'])
                e_cnt = _safe_scalar(conn, 'SELECT COUNT(*) FROM compev_entries WHERE compe_id = ?', (ecid,))
                compev_out.append({
                    'compe_id': ecid,
                    'compe_name': str(ev['compe_name']),
                    'compe_mode': str(ev['compe_mode']),
                    'status': str(ev['status']),
                    'entry_count': e_cnt,
                    'clear_match_num': int(ev['clear_match_num'] or 3),
                    'clear_win_point': int(ev['clear_win_point'] or 4),
                })

            # Team Play 11v11 Leaderboard
            pos_by_pid: dict[int, dict] = {}
            for r in _safe_all(conn, 'SELECT pid, position, rating, game_count FROM tp_position_ratings'):
                p_id = int(r['pid'])
                cur = pos_by_pid.setdefault(p_id, {'best_position': '-', 'position_rating': 0, 'position_matches': 0})
                cur['position_matches'] += int(r['game_count'] or 0)
                if int(r['rating'] or 0) >= cur['position_rating']:
                    cur['position_rating'] = int(r['rating'] or 0)
                    cur['best_position'] = str(r['position'] or '-')

            role_by_pid: dict[int, dict] = {}
            for r in _safe_all(conn, 'SELECT pid, role, rating, game_count FROM tp_role_ratings'):
                p_id = int(r['pid'])
                cur = role_by_pid.setdefault(p_id, {'role_rating': 0, 'role_matches': 0})
                cur['role_matches'] += int(r['game_count'] or 0)
                if int(r['rating'] or 0) > cur['role_rating']:
                    cur['role_rating'] = int(r['rating'] or 0)

            tp_pids = sorted(
                set(pos_by_pid.keys()) | set(role_by_pid.keys()),
                key=lambda x: (
                    -max(pos_by_pid.get(x, {}).get('position_rating', 0), role_by_pid.get(x, {}).get('role_rating', 0)),
                    x,
                ),
            )
            tp_board = []
            for idx, p_id in enumerate(tp_pids, start=1):
                pname = str(name_map.get(p_id) or f'PS3_{p_id}')
                if q_low and q_low not in pname.lower():
                    continue
                pd = pos_by_pid.get(p_id, {'best_position': '-', 'position_rating': 400, 'position_matches': 0})
                rd = role_by_pid.get(p_id, {'role_rating': 400, 'role_matches': 0})
                tp_board.append({
                    'rank': idx,
                    'pid': p_id,
                    'name': pname,
                    'best_position': pd['best_position'],
                    'position_rating': pd['position_rating'],
                    'position_matches': pd['position_matches'],
                    'role_rating': rd['role_rating'],
                    'role_matches': rd['role_matches'],
                })
                if len(tp_board) >= lim:
                    break

            # Recent matches across all 5 modes
            merged_matches = []
            for r in _safe_all(
                conn,
                """
                SELECT match_id, pid, enemy_name, my_side, home_score, away_score, gameend_reason, played_at
                FROM division_match_history
                WHERE my_side = 'HOME' OR match_id NOT IN (SELECT match_id FROM division_match_history WHERE my_side = 'HOME')
                GROUP BY match_id
                ORDER BY played_at DESC
                LIMIT ?
                """,
                (lim,),
            ):
                p_id = int(r['pid'])
                pname = str(name_map.get(p_id) or f'PS3_{p_id}')
                ename = str(r['enemy_name'] or 'Lawan')
                home_n, away_n = (pname, ename) if str(r['my_side']).upper() == 'HOME' else (ename, pname)
                if q_low and q_low not in home_n.lower() and q_low not in away_n.lower():
                    continue
                merged_matches.append({
                    'mode_key': 'online_divisions',
                    'mode_label': 'Online Divisions',
                    'home_name': home_n,
                    'away_name': away_n,
                    'home_score': int(r['home_score'] or 0),
                    'away_score': int(r['away_score'] or 0),
                    'played_at': int(r['played_at'] or 0),
                    'reason': str(r['gameend_reason'] or 'NORMAL_END'),
                })

            for r in _safe_all(
                conn,
                'SELECT home_name, away_name, home_score, away_score, gameend_reason, played_at FROM quickmatch_history ORDER BY played_at DESC LIMIT ?',
                (lim,),
            ):
                hn, an = str(r['home_name'] or 'Home'), str(r['away_name'] or 'Away')
                if q_low and q_low not in hn.lower() and q_low not in an.lower():
                    continue
                merged_matches.append({
                    'mode_key': 'quick_match',
                    'mode_label': 'Quick Match',
                    'home_name': hn,
                    'away_name': an,
                    'home_score': int(r['home_score'] or 0),
                    'away_score': int(r['away_score'] or 0),
                    'played_at': int(r['played_at'] or 0),
                    'reason': str(r['gameend_reason'] or 'NORMAL_END'),
                })

            for r in _safe_all(
                conn,
                'SELECT home_name, away_name, home_score, away_score, gameend_reason, played_at FROM friendly_match_history ORDER BY played_at DESC LIMIT ?',
                (lim,),
            ):
                hn, an = str(r['home_name'] or 'Home'), str(r['away_name'] or 'Away')
                if q_low and q_low not in hn.lower() and q_low not in an.lower():
                    continue
                merged_matches.append({
                    'mode_key': 'friendly',
                    'mode_label': 'Friendly 1v1',
                    'home_name': hn,
                    'away_name': an,
                    'home_score': int(r['home_score'] or 0),
                    'away_score': int(r['away_score'] or 0),
                    'played_at': int(r['played_at'] or 0),
                    'reason': str(r['gameend_reason'] or 'NORMAL_END'),
                })

            for r in _safe_all(
                conn,
                """
                SELECT home_name, away_name,
                       (home_score_1st + home_score_2nd + home_score_ex1st + home_score_ex2nd) AS hs,
                       (away_score_1st + away_score_2nd + away_score_ex1st + away_score_ex2nd) AS aw,
                       gameend_reason, played_at
                FROM complg_matches
                ORDER BY played_at DESC
                LIMIT ?
                """,
                (lim,),
            ):
                hn, an = str(r['home_name'] or 'Home'), str(r['away_name'] or 'Away')
                if q_low and q_low not in hn.lower() and q_low not in an.lower():
                    continue
                merged_matches.append({
                    'mode_key': 'online_competition',
                    'mode_label': 'Competition',
                    'home_name': hn,
                    'away_name': an,
                    'home_score': int(r['hs'] or 0),
                    'away_score': int(r['aw'] or 0),
                    'played_at': int(r['played_at'] or 0),
                    'reason': str(r['gameend_reason'] or 'NORMAL_END'),
                })

            for r in _safe_all(
                conn,
                """
                SELECT match_id, room_id, player_name, side, vs_com, home_score, away_score, gameend_reason, played_at
                FROM tp_match_history
                GROUP BY CASE WHEN match_id > 0 THEN match_id ELSE id END
                ORDER BY played_at DESC
                LIMIT ?
                """,
                (lim,),
            ):
                pname = str(r['player_name'] or 'Team Play')
                other = 'COM' if str(r['vs_com']).upper() == 'YES' else f"Room #{int(r['room_id'] or 0)}"
                hn, an = (pname, other) if str(r['side']).upper() == 'HOME' else (other, pname)
                if q_low and q_low not in hn.lower() and q_low not in an.lower():
                    continue
                merged_matches.append({
                    'mode_key': 'teamplay',
                    'mode_label': 'Team Play 11v11',
                    'home_name': hn,
                    'away_name': an,
                    'home_score': int(r['home_score'] or 0),
                    'away_score': int(r['away_score'] or 0),
                    'played_at': int(r['played_at'] or 0),
                    'reason': str(r['gameend_reason'] or 'NORMAL_END'),
                })

            merged_matches.sort(key=lambda m: -int(m['played_at']))
            recent_matches = merged_matches[:lim]

            # Unified player detail card (when pid passed or search_query matches)
            resolved_pid = t_pid
            if resolved_pid <= 0 and q_low:
                exact = [p for p, n in name_map.items() if n.lower() == q_low]
                if exact:
                    resolved_pid = exact[0]
                else:
                    partial = [p for p, n in name_map.items() if q_low in n.lower()]
                    if partial:
                        resolved_pid = partial[0]

            player_detail = None
            if resolved_pid > 0:
                d_row_list = _safe_all(conn, 'SELECT * FROM division_seasons WHERE pid = ?', (resolved_pid,))
                d_row = d_row_list[0] if d_row_list else {}
                gp_val = _safe_scalar(conn, 'SELECT all_gp FROM core_gp_achievements WHERE pid = ?', (resolved_pid,), default=10000)

                def _wdl_pair(rows_in: list, pid_val: int) -> dict:
                    w = d = l = 0
                    for mr in rows_in:
                        hs_m, aw_m = int(mr['home_score'] or 0), int(mr['away_score'] or 0)
                        my_g, op_g = (hs_m, aw_m) if int(mr['home_pid']) == pid_val else (aw_m, hs_m)
                        if my_g > op_g:
                            w += 1
                        elif my_g < op_g:
                            l += 1
                        else:
                            d += 1
                    return {'matches': w + d + l, 'wins': w, 'draws': d, 'losses': l}

                qm_pd = _wdl_pair(
                    _safe_all(conn, 'SELECT home_pid, home_score, away_score FROM quickmatch_history WHERE home_pid = ? OR away_pid = ?', (resolved_pid, resolved_pid)),
                    resolved_pid,
                )
                fr_pd = _wdl_pair(
                    _safe_all(conn, 'SELECT home_pid, home_score, away_score FROM friendly_match_history WHERE home_pid = ? OR away_pid = ?', (resolved_pid, resolved_pid)),
                    resolved_pid,
                )
                tp_cnt = _safe_scalar(conn, 'SELECT COUNT(*) FROM tp_match_history WHERE pid = ?', (resolved_pid,))
                comp_ent = _safe_scalar(conn, 'SELECT COUNT(*) FROM complg_entries WHERE pid = ?', (resolved_pid,))
                comp_w = _safe_scalar(conn, 'SELECT COALESCE(SUM(win_count), 0) FROM complg_standings WHERE pid = ?', (resolved_pid,))
                comp_g = _safe_scalar(conn, 'SELECT COALESCE(SUM(score), 0) FROM complg_standings WHERE pid = ?', (resolved_pid,))

                dw = int(d_row.get('total_wins') or 0)
                dd = int(d_row.get('total_draws') or 0)
                dl = int(d_row.get('total_losses') or 0)
                player_detail = {
                    'pid': resolved_pid,
                    'name': str(name_map.get(resolved_pid) or d_row.get('player_name') or f'PS3_{resolved_pid}'),
                    'division': str(d_row.get('division') or 'D12'),
                    'max_division': str(d_row.get('max_division') or 'D12'),
                    'rating': int(d_row.get('rating') or 400),
                    'manner': str(d_row.get('manner') or 'A'),
                    'gp': int(gp_val),
                    'divisions': {
                        'matches': dw + dd + dl,
                        'wins': dw,
                        'draws': dd,
                        'losses': dl,
                        'goals': int(d_row.get('total_goals') or 0),
                        'lost_goals': int(d_row.get('total_lost_goals') or 0),
                    },
                    'quickmatch': qm_pd,
                    'friendly': fr_pd,
                    'teamplay': {
                        'matches': tp_cnt,
                        'position_rating': int(pos_by_pid.get(resolved_pid, {}).get('position_rating', 400)),
                        'role_rating': int(role_by_pid.get(resolved_pid, {}).get('role_rating', 400)),
                    },
                    'competition': {
                        'entries': comp_ent,
                        'wins': comp_w,
                        'goals': comp_g,
                    },
                }

            return {
                'generated_at': datetime.datetime.now().isoformat(),
                'server_online': True,
                'totals': {
                    'registered_players': registered_players,
                    'online_now': online_now,
                    'total_matches': div_matches + qm_matches + fr_matches + comp_matches + tp_matches,
                    'by_mode': {
                        'online_divisions': div_matches,
                        'quick_match': qm_matches,
                        'friendly': fr_matches,
                        'online_competition': comp_matches,
                        'teamplay': tp_matches,
                    },
                },
                'divisions_leaderboard': div_board,
                'competitions': {
                    'complg': complg_out,
                    'compev': compev_out,
                },
                'teamplay_leaderboard': tp_board,
                'recent_matches': recent_matches,
                'player_detail': player_detail,
            }
        finally:
            conn.close()

    def kick_psn_or_ip(self, psn_id: str = '', fallback_ip: str = '') -> bool:
        """Immediately disconnect an active PS3 matching psn_id or fallback IP from Gate TCP 12000."""
        target_ips = set()
        if fallback_ip:
            target_ips.add(str(fallback_ip).strip())

        clean_key = (psn_id or '').strip().lower()
        if clean_key and self.ncl_dispatcher is not None:
            with self.ncl_dispatcher.lock:
                for info in self.ncl_dispatcher.pid_info.values():
                    if str(info.get('name') or '').strip().lower() == clean_key and info.get('ip'):
                        target_ips.add(str(info['ip']))

        kicked = False
        for ip in target_ips:
            if not ip:
                continue
            if self.gate_server is not None:
                if self.gate_server.kick_ip(ip):
                    kicked = True
            elif self.ncl_dispatcher is not None:
                self.ncl_dispatcher.evict_player_session(ip)
                kicked = True
        return kicked


def _is_ps3_or_api_http_path(path: str) -> bool:
    """Return True for Konami PS3 NTL/WebAPI/Flow paths and internal Admin API paths (filters out internet bot 404 scans)."""
    clean = (path or '/').split('?', 1)[0]
    return clean.startswith(('/ntl', '/VT088', '/konami', '/api', '/pes'))


def make_handler(state: PES2018ServerState):
    class PES2018RequestHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            logger.info("%s - %s", self.address_string(), format % args)

        def _send_json(self, payload: dict, status: int = 200):
            if status >= 400 and (status != 404 or _is_ps3_or_api_http_path(self.path)):
                client_ip = self.client_address[0] if self.client_address else 'unknown'
                state.error_tracker.log_error(
                    category='HTTP_ERROR',
                    client_ip=client_ip,
                    message=f"HTTP {status} on {self.command} {self.path}",
                    details=payload,
                    include_context=False,
                )
            body = json.dumps(payload).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-cache, no-store, must-revalidate')
            self.end_headers()
            self.wfile.write(body)

        def _send_text(self, text: str, status: int = 200):
            if status >= 400 and (status != 404 or _is_ps3_or_api_http_path(self.path)):
                client_ip = self.client_address[0] if self.client_address else 'unknown'
                state.error_tracker.log_error(
                    category='HTTP_ERROR',
                    client_ip=client_ip,
                    message=f"HTTP {status} on {self.command} {self.path}: {text[:200]}",
                    include_context=False,
                )
            body = text.encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'text/plain; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_raw_body(self) -> bytes:
            length = int(self.headers.get('Content-Length', 0) or 0)
            if length <= 0:
                return b''
            return self.rfile.read(length)

        def _headers_dict(self) -> dict:
            return {k: v for k, v in self.headers.items()}

        def _handle_konami_ntl(self, method: str, raw_body: bytes):
            client_ip = self.client_address[0] if self.client_address else 'unknown'
            logger.info("[NTL] %s %s from %s", method, self.path, client_ip)
            state.record_ntl_request(client_ip, method, self.path, self._headers_dict(), raw_body)
            self._send_text(state.build_gate_info_text(client_ip=client_ip), status=200)

        def _handle_konami_id_api(self, method: str, raw_body: bytes):
            client_ip = self.client_address[0] if self.client_address else 'unknown'
            state.record_ntl_request(client_ip, method, self.path, self._headers_dict(), raw_body)
            qs = parse_qs(urlparse(self.path).query)
            if raw_body and b'=' in raw_body:
                body_qs = parse_qs(raw_body.decode('utf-8', errors='replace'))
                for k, v in body_qs.items():
                    qs.setdefault(k, v)
            msgid = (qs.get('msgid', [''])[0] or '').strip()
            rqid_raw = (qs.get('rqid', ['1'])[0] or '1').strip()
            try:
                rqid = int(rqid_raw)
            except ValueError:
                rqid = 1
            self._send_json({
                'msgid': msgid or 'KONAMIID_OK',
                'rqid': rqid,
                'result': 'NOERR',
                'is_registration': 'YES',
                'is_eula_agreement': 'YES',
                'is_blocked': 'NO',
            }, status=200)

        def _normalized_path_and_query(self):
            parsed = urlparse(self.path)
            raw_path = self.path.split('?', 1)[0]
            clean_path = '/' + raw_path.lstrip('/')
            if clean_path != '/':
                clean_path = clean_path.rstrip('/')
            return clean_path, parsed.query

        def _handle_webapi(self, method: str, raw_body: bytes):
            client_ip = self.client_address[0] if self.client_address else 'unknown'
            state.record_ntl_request(client_ip, method, self.path, self._headers_dict(), raw_body)
            _, query = self._normalized_path_and_query()
            params = {}
            if query:
                for k, v in parse_qs(query, keep_blank_values=True).items():
                    params[k] = v[0] if len(v) == 1 else v
            if raw_body:
                text = raw_body.decode('utf-8', errors='replace').strip()
                if text.startswith('{'):
                    try:
                        obj = json.loads(text)
                        if isinstance(obj, dict):
                            params.update(obj)
                    except Exception:
                        pass
                elif '=' in text:
                    for k, v in parse_qs(text, keep_blank_values=True).items():
                        params[k] = v[0] if len(v) == 1 else v

            msgid = str(params.get('msgid', '')).strip()
            try:
                rqid = int(params.get('rqid', 0))
            except (TypeError, ValueError):
                rqid = 0

            if msgid == 'CMD_SEND_AUTHORIZATION_CODE':
                online_id = str(params.get('onlineid_data', '')).strip() or None
                if online_id:
                    state.subscriptions.check_or_start_access(online_id, client_ip=client_ip)
                dispatcher = getattr(state, 'ncl_dispatcher', None)
                if dispatcher is not None:
                    player = dispatcher._get_or_assign_player(client_ip, hint_name=online_id)
                    account_id = int(player['account_id'])
                else:
                    try:
                        last_octet = int(client_ip.strip().split('.')[-1])
                    except (ValueError, IndexError):
                        last_octet = 1
                    account_id = 10000 + last_octet
                self._send_json({
                    'msgid': 'CMD_SEND_AUTHORIZATION_CODE',
                    'rqid': rqid,
                    'result': 'NOERR',
                    'account_id': account_id,
                }, status=200)
                return

            if msgid == 'CMD_GET_AVATAR_HTTP':
                try:
                    target_pid = int(str(params.get('pid', 0) or 0).strip())
                except (TypeError, ValueError):
                    target_pid = 0
                if target_pid <= 0:
                    dispatcher = getattr(state, 'ncl_dispatcher', None)
                    if dispatcher is not None:
                        p = dispatcher._get_or_assign_player(client_ip)
                        target_pid = int(p['pid'])
                av = state.core_accounts.get_avatar(target_pid)
                self._send_json({
                    'msgid': 'CMD_GET_AVATAR_HTTP',
                    'rqid': rqid,
                    'result': 'NOERR',
                    'avatar_data_size': int(av['avatar_data_size']),
                    'avatar_data': str(av['avatar_data']),
                    'avatar_md5': str(av['avatar_md5']),
                }, status=200)
                return

            dispatcher = getattr(state, 'ncl_dispatcher', None)
            if dispatcher is not None and msgid:
                params['rqid'] = rqid
                self._send_json(dispatcher.handle_rpc(params, client_ip=client_ip), status=200)
                return

            self._send_json({
                'msgid': msgid or 'WEBAPI_OK',
                'rqid': rqid,
                'result': 'NOERR',
            }, status=200)

        def do_GET(self):
            path, query = self._normalized_path_and_query()
            low_path = path.lower()

            # Konami NTL endpoints (e.g. /ntl/api/GateInfo.php)
            if low_path.startswith('/ntl/'):
                self._handle_konami_ntl('GET', b'')
                return

            # KonamiID JSON/HTTP API endpoints referenced in CMD_GET_URLLIST
            if low_path.startswith('/konamiid'):
                self._handle_konami_id_api('GET', b'')
                return

            # Konami PES 2018 PS3 news/eula/http_test/ad/trial/store/livedata endpoints (/VT088-*/)
            if low_path.startswith('/vt088-') or ('/info/' in low_path and low_path.endswith('.txt')):
                client_ip = self.client_address[0] if self.client_address else 'unknown'
                state.record_ntl_request(client_ip, 'GET', self.path, self._headers_dict(), b'')
                if '/livedata/' in low_path:
                    fname = os.path.basename(path)
                    ld_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'data', 'livedata'))
                    fpath = os.path.join(ld_dir, fname)
                    if fname and os.path.isfile(fpath):
                        with open(fpath, 'rb') as f:
                            payload = f.read()
                        logger.info("[LIVEDATA] Serving %s (%dB) to %s", fname, len(payload), client_ip)
                        self.send_response(200)
                        self.send_header('Content-Type', 'application/octet-stream')
                        self.send_header('Content-Length', str(len(payload)))
                        self.end_headers()
                        self.wfile.write(payload)
                        return
                    self._send_text('LiveData file not found', status=404)
                    return
                if '/datapack/' in low_path:
                    fname = os.path.basename(path)
                    dp_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'data', 'datapack'))
                    fpath = os.path.join(dp_dir, fname)
                    if fname and os.path.isfile(fpath):
                        fsize = os.path.getsize(fpath)
                        range_hdr = self.headers.get('Range', '')
                        start, end = 0, fsize - 1
                        status = 200
                        if range_hdr.startswith('bytes='):
                            try:
                                rspec = range_hdr[6:].split(',')[0].strip()
                                r_start, r_end = rspec.split('-', 1)
                                if r_start:
                                    start = int(r_start)
                                if r_end:
                                    end = min(int(r_end), fsize - 1)
                                if 0 <= start <= end < fsize:
                                    status = 206
                            except ValueError:
                                start, end, status = 0, fsize - 1, 200
                        length = (end - start) + 1
                        logger.info(
                            "[DATAPACK] Serving %s (%dB, status=%d, range=%d-%d) to %s",
                            fname, length, status, start, end, client_ip,
                        )
                        self.send_response(status)
                        self.send_header('Content-Type', 'application/octet-stream')
                        self.send_header('Accept-Ranges', 'bytes')
                        self.send_header('Content-Length', str(length))
                        if status == 206:
                            self.send_header('Content-Range', f'bytes {start}-{end}/{fsize}')
                        self.end_headers()
                        with open(fpath, 'rb') as f:
                            f.seek(start)
                            remaining = length
                            while remaining > 0:
                                chunk = f.read(min(65536, remaining))
                                if not chunk:
                                    break
                                self.wfile.write(chunk)
                                remaining -= len(chunk)
                        return
                    self._send_text('DataPack file not found', status=404)
                    return
                if low_path.endswith('.php') or low_path.endswith('.json'):
                    self._send_json({'result': 'NOERR', 'url_num': 0, 'ulist': []}, status=200)
                elif '/eula/' in low_path:
                    self._send_text(
                        "PES PS3 INDONESIA Local LAN Server Terms of Use.\r\n",
                        status=200,
                    )
                else:
                    sub_cfg = state.subscriptions.get_settings()
                    extra_notice = f"\r\n{sub_cfg['admin_contact']}\r\n" if sub_cfg.get('billing_enabled') else ""
                    self._send_text(
                        f"PES PS3 INDONESIA - Server Lokal PES 2018 (PS3) siap digunakan.{extra_notice}\r\n",
                        status=200,
                    )
                return

            if path in ('/', '/index'):
                self._send_text(
                    f"PES 2018 (PS3) Local Server - {GAME_CONFIG['rental_name']} is running"
                )
                return

            if path == '/api/admin/status':
                self._send_json({
                    'status': 'online',
                    'game': GAME_CONFIG['title'],
                    'version': GAME_CONFIG['version'],
                    'platform': GAME_CONFIG['platform'],
                    'rental_name': GAME_CONFIG['rental_name'],
                    'lan_ip': state.lan_ip,
                    'gate_tcp_port': state.gate_port,
                    'total_players': state.profiles.count_profiles(),
                    'active_lobbies': len(state.lobbies.active_lobbies),
                    'active_matches': len(state.matches.active_matches),
                    'modes_enabled': GAME_CONFIG['modes_enabled'],
                })
                return

            if path == '/api/admin/overview':
                self._send_json(state.build_admin_overview_payload())
                return

            if path == '/api/admin/consoles':
                self._send_json(state.build_admin_consoles_payload())
                return

            if path == '/api/admin/subscriptions':
                self._send_json(state.build_admin_subscriptions_payload())
                return

            if path == '/api/admin/competitions':
                self._send_json(state.competitions.list_admin_competitions())
                return

            if path == '/api/public/summary':
                qs = parse_qs(query)
                q_str = str(qs.get('q', [''])[0] or '').strip()
                try:
                    lim = int(qs.get('limit', ['20'])[0])
                except (TypeError, ValueError):
                    lim = 20
                try:
                    pid_q = int(qs.get('pid', ['0'])[0])
                except (TypeError, ValueError):
                    pid_q = 0
                self._send_json(state.build_public_summary_payload(search_query=q_str, limit=lim, target_pid=pid_q))
                return

            if path == '/api/admin/logs':
                qs = parse_qs(query)
                try:
                    limit = int(qs.get('limit', ['25'])[0])
                except (TypeError, ValueError):
                    limit = 25
                entries = state.error_tracker.read_recent_entries(limit=limit)
                self._send_json({
                    'entries': entries,
                    'count': len(entries),
                    'log_path': state.error_tracker.log_path,
                })
                return

            if path == '/api/lobbies':
                self._send_json({'lobbies': state.lobbies.list_lobbies()})
                return

            if path == '/api/profile':
                qs = parse_qs(query)
                account = qs.get('account_name', [None])[0]
                if account:
                    prof = state.profiles.get_profile(account)
                    if not prof:
                        self._send_json({'error': 'Profile not found'}, status=404)
                        return
                    self._send_json({'profile': prof})
                else:
                    self._send_json({'profiles': state.profiles.list_profiles()})
                return

            # Log unexpected GET requests from PS3 so we never miss unknown endpoints
            client_ip = self.client_address[0] if self.client_address else 'unknown'
            state.record_ntl_request(client_ip, 'GET', self.path, self._headers_dict(), b'')
            self._send_json({'error': f'Invalid path: {path}'}, status=404)

        def do_POST(self):
            path, _ = self._normalized_path_and_query()
            low_path = path.lower()
            raw_body = self._read_raw_body()

            # Konami NTL bootstrap endpoint: POST /ntl/api/GateInfo.php
            if low_path.startswith('/ntl/'):
                self._handle_konami_ntl('POST', raw_body)
                return

            # KonamiID JSON/HTTP API endpoints referenced in CMD_GET_URLLIST
            if low_path.startswith('/konamiid'):
                self._handle_konami_id_api('POST', raw_body)
                return

            # Konami WEB_API endpoint (e.g. POST //VT088-U1/webapi/ or POST // with msgid=...)
            if low_path.startswith('/vt088-') or '/webapi' in low_path:
                self._handle_webapi('POST', raw_body)
                return

            if path == '/':
                if b'msgid=' in raw_body:
                    self._handle_webapi('POST', raw_body)
                    return
                ctype = (self.headers.get('Content-Type') or '').lower()
                if 'application/x-www-form-urlencoded' in ctype or (raw_body and not raw_body.lstrip().startswith(b'{')):
                    client_ip = self.client_address[0] if self.client_address else 'unknown'
                    state.record_ntl_request(client_ip, 'POST', self.path, self._headers_dict(), raw_body[:512])
                    self._send_json({'status': 'ok'}, status=200)
                    return

            try:
                data = json.loads(raw_body.decode('utf-8')) if raw_body else {}
            except Exception:
                # Still log non-JSON POSTs in case PS3 hits an unknown path
                client_ip = self.client_address[0] if self.client_address else 'unknown'
                state.record_ntl_request(client_ip, 'POST', self.path, self._headers_dict(), raw_body)
                self._send_json({'error': 'Invalid JSON body'}, status=400)
                return

            if path == '/api/game/connect':
                version = str(data.get('version', ''))
                player_id = data.get('player_id')
                platform = str(data.get('platform', 'PS3')).upper()

                if not version or not player_id:
                    self._send_json({'error': 'Missing version or player_id'}, status=400)
                    return

                if version not in GAME_CONFIG['supported_versions']:
                    self._send_json({
                        'error': f"Unsupported game version '{version}'. Expected PES 2018 ({GAME_CONFIG['version']})."
                    }, status=400)
                    return

                profile = state.profiles.get_profile(player_id) or state.profiles.upsert_profile(player_id)
                self._send_json({
                    'status': 'connected',
                    'game': 'PES2018',
                    'platform': platform,
                    'server_time': datetime.datetime.now().isoformat(),
                    'matchmaking_url': f"http://{state.lan_ip}:{SERVER_CONFIG['port']}/api/lobbies",
                    'profile': profile,
                    'modes_enabled': GAME_CONFIG['modes_enabled'],
                })
                return

            if path == '/api/lobbies':
                room_name = data.get('name', 'Friendly Match PS3')
                mode = data.get('mode', 'friendly')
                host_player = data.get('player_id')
                max_players = 2 if mode in ('friendly', 'quick_match') else 22
                lobby_id = uuid.uuid4().hex[:8]
                lobby = state.lobbies.create_lobby(lobby_id, room_name, mode=mode, max_players=max_players)
                if host_player:
                    lobby.add_player(host_player, side='home')
                self._send_json({'status': 'created', 'lobby': lobby.to_dict()}, status=201)
                return

            if path == '/api/lobbies/join':
                lobby_id = data.get('lobby_id')
                player_id = data.get('player_id')
                lobby = state.lobbies.get_lobby(lobby_id) if lobby_id else None
                if not lobby or not player_id:
                    self._send_json({'error': 'Invalid lobby_id or player_id'}, status=400)
                    return
                if not lobby.add_player(player_id):
                    self._send_json({'error': 'Lobby is full'}, status=409)
                    return
                self._send_json({'status': 'joined', 'lobby': lobby.to_dict()})
                return

            if path == '/api/profile':
                account_name = data.get('account_name')
                if not account_name:
                    self._send_json({'error': 'account_name is required'}, status=400)
                    return
                prof = state.profiles.upsert_profile(
                    account_name=account_name,
                    display_name=data.get('display_name'),
                    preferred_team=data.get('preferred_team', ''),
                    formation=data.get('formation', '4-4-2'),
                    lineup=data.get('lineup', {}),
                )
                self._send_json({'status': 'saved', 'profile': prof})
                return

            if path == '/api/admin/subscriptions':
                action = str(data.get('action') or '').strip().lower()
                if action == 'update_settings':
                    updated_cfg = state.subscriptions.update_settings(
                        billing_enabled=bool(data['billing_enabled']) if 'billing_enabled' in data else None,
                        auto_trial_enabled=bool(data['auto_trial_enabled']) if 'auto_trial_enabled' in data else None,
                        trial_hours=int(data['trial_hours']) if 'trial_hours' in data else None,
                        admin_contact=str(data['admin_contact']) if 'admin_contact' in data else None,
                    )
                    self._send_json({'status': 'updated', 'settings': updated_cfg})
                    return

                psn_id = str(data.get('psn_id') or '').strip()
                if not psn_id:
                    self._send_json({'error': 'psn_id is required'}, status=400)
                    return

                if action == 'grant':
                    rec = state.subscriptions.grant_access(
                        psn_id=psn_id,
                        duration_days=int(data.get('duration_days') or 0),
                        duration_hours=int(data.get('duration_hours') or 0),
                        unlimited=bool(data.get('unlimited', False)),
                        plan_label=data.get('plan_label'),
                        notes=data.get('notes'),
                    )
                    self._send_json({'status': 'granted', 'subscription': rec})
                    return

                if action == 'block':
                    rec = state.subscriptions.block_access(psn_id=psn_id, notes=data.get('notes'))
                    kicked = state.kick_psn_or_ip(psn_id=psn_id, fallback_ip=rec.get('last_ip', ''))
                    self._send_json({'status': 'blocked', 'kicked': kicked, 'subscription': rec})
                    return

                if action == 'kick':
                    existing = state.subscriptions.get_subscription(psn_id) or {}
                    kicked = state.kick_psn_or_ip(psn_id=psn_id, fallback_ip=str(data.get('ip') or existing.get('last_ip') or ''))
                    self._send_json({'status': 'kicked', 'kicked': kicked})
                    return

                if action == 'delete':
                    deleted = state.subscriptions.delete_subscription(psn_id)
                    self._send_json({'status': 'deleted', 'deleted': deleted})
                    return

                self._send_json({'error': f"Unsupported action '{action}'"}, status=400)
                return

            if path == '/api/admin/competitions':
                action = str(data.get('action') or '').strip().lower()
                compe_id = int(data.get('compe_id') or 1)
                max_q = int(data.get('max_qualifiers') or 16)
                disp = getattr(state, 'ncl_dispatcher', None)
                if action == 'advance_playoff':
                    if disp is not None:
                        res = disp.advance_complg_to_playoff(compe_id, max_qualifiers=max_q)
                    else:
                        res = state.competitions.start_playoff(compe_id, max_qualifiers=max_q)
                    self._send_json({'status': 'advanced', 'result': res})
                    return

                if action == 'tick_scheduler':
                    now_opt = int(data['now']) if 'now' in data and data['now'] is not None else None
                    if disp is not None:
                        advanced = disp.tick_complg_scheduler(now=now_opt, max_qualifiers=max_q)
                    else:
                        advanced = []
                        for due_cid in state.competitions.get_due_qualifying_competitions(now=now_opt):
                            r = state.competitions.start_playoff(due_cid, max_qualifiers=max_q)
                            advanced.append({'compe_id': due_cid, **r})
                    self._send_json({'status': 'ok', 'advanced': advanced})
                    return

                if action == 'update_schedule':
                    updated = state.competitions.update_competition_schedule(
                        compe_id,
                        entry_end_time=int(data['entry_end_time']) if 'entry_end_time' in data and data['entry_end_time'] is not None else None,
                        match_end_time=int(data['match_end_time']) if 'match_end_time' in data and data['match_end_time'] is not None else None,
                        compe_end_time=int(data['compe_end_time']) if 'compe_end_time' in data and data['compe_end_time'] is not None else None,
                    )
                    if updated is None:
                        self._send_json({'error': f'Competition {compe_id} not found'}, status=404)
                        return
                    self._send_json({'status': 'updated', 'competition': updated})
                    return

                if action == 'reset':
                    dur = int(data.get('duration_seconds') or (30 * 86400))
                    res = state.competitions.reset_competition_to_qualifying(compe_id, duration_seconds=dur)
                    self._send_json({'status': 'reset', 'result': res})
                    return

                self._send_json({'error': f"Unsupported action '{action}'"}, status=400)
                return

            if path == '/api/admin/power':
                client_ip = self.client_address[0] if self.client_address else 'unknown'
                if client_ip not in ('127.0.0.1', '::1', 'localhost'):
                    self._send_json({'error': 'Power control is restricted to local host only'}, status=403)
                    return

                expected_secret = str(SERVER_CONFIG.get('secret_key') or '')
                provided_secret = str(data.get('secret') or '')
                if expected_secret and provided_secret != expected_secret:
                    self._send_json({'error': 'Invalid power control secret'}, status=403)
                    return

                action = str(data.get('action') or '').strip().lower()
                if action != 'stop':
                    self._send_json({'error': f"Unsupported power action '{action}'"}, status=400)
                    return

                cb = getattr(state, 'shutdown_callback', None)
                if not callable(cb):
                    self._send_json({'error': 'Shutdown callback unavailable'}, status=503)
                    return

                self._send_json({'status': 'stopping', 'pid': os.getpid()}, status=200)

                def _delayed_stop():
                    time.sleep(0.15)
                    cb()

                threading.Thread(target=_delayed_stop, daemon=True).start()
                return

            client_ip = self.client_address[0] if self.client_address else 'unknown'
            state.record_ntl_request(client_ip, 'POST', self.path, self._headers_dict(), raw_body)
            self._send_json({'error': f'Invalid path: {path}'}, status=404)

    return PES2018RequestHandler


class _LinuxGatewayForwarder:
    """
    Enables Linux IPv4 forwarding + outbound NAT MASQUERADE (non-LAN destinations only)
    when PS3 consoles use this Ubuntu server IP (e.g. 192.168.1.10) as their Default Router.
    Preserves true PS3 LAN source IPs (e.g. 192.168.1.35, 192.168.1.48) for all local traffic.
    """

    def __init__(self, lan_ip: str, iface: str = None):
        self.lan_ip = lan_ip
        parts = lan_ip.strip().split('.')
        self.lan_cidr = f"{parts[0]}.{parts[1]}.{parts[2]}.0/24" if len(parts) == 4 else "192.168.1.0/24"
        self.iface = iface or self._detect_default_iface()
        self.active = False

    @staticmethod
    def _detect_default_iface() -> str:
        try:
            out = subprocess.check_output(['ip', 'route', 'show', 'default'], text=True, stderr=subprocess.DEVNULL)
            tokens = out.split()
            if 'dev' in tokens:
                idx = tokens.index('dev')
                if idx + 1 < len(tokens):
                    return tokens[idx + 1]
        except Exception:
            pass
        return 'enp2s0'

    def start(self):
        if not sys.platform.startswith('linux'):
            return
        if not is_private_ipv4(self.lan_ip):
            return
        if hasattr(os, 'geteuid') and os.geteuid() != 0:
            return
        cmds = [
            ['sysctl', '-q', '-w', 'net.ipv4.ip_forward=1'],
            ['sysctl', '-q', '-w', 'net.ipv4.conf.all.send_redirects=0'],
            ['sysctl', '-q', '-w', f'net.ipv4.conf.{self.iface}.send_redirects=0'],
            ['iptables', '-I', 'FORWARD', '1', '-s', self.lan_cidr, '-j', 'ACCEPT'],
            ['iptables', '-I', 'FORWARD', '1', '-d', self.lan_cidr, '-j', 'ACCEPT'],
            ['iptables', '-t', 'nat', '-A', 'POSTROUTING', '-s', self.lan_cidr, '!', '-d', self.lan_cidr, '-o', self.iface, '-j', 'MASQUERADE'],
        ]
        for c in cmds:
            subprocess.run(c, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.active = True
        print(f"[GATEWAY] IPv4 PSN/Internet forwarding active on {self.iface} for {self.lan_cidr} (Default Router = {self.lan_ip} ready)")

    def stop(self):
        if not self.active:
            return
        cmds = [
            ['iptables', '-t', 'nat', '-D', 'POSTROUTING', '-s', self.lan_cidr, '!', '-d', self.lan_cidr, '-o', self.iface, '-j', 'MASQUERADE'],
            ['iptables', '-D', 'FORWARD', '-s', self.lan_cidr, '-j', 'ACCEPT'],
            ['iptables', '-D', 'FORWARD', '-d', self.lan_cidr, '-j', 'ACCEPT'],
        ]
        for c in cmds:
            subprocess.run(c, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.active = False


class _ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def create_server(host=None, port=None, db_path=None, log_dir='logs', state=None):
    host = host or SERVER_CONFIG.get('host', '0.0.0.0')
    port = port if port is not None else SERVER_CONFIG.get('port', 5739)
    state = state or PES2018ServerState(db_path=db_path, log_dir=log_dir)
    srv = _ReusableThreadingHTTPServer((host, port), make_handler(state))
    if state.shutdown_callback is None:
        state.shutdown_callback = srv.shutdown
    return srv, state


if __name__ == '__main__':
    os.chdir(base_dir)
    os.makedirs('logs', exist_ok=True)
    parser = argparse.ArgumentParser(description="PES 2018 (PS3) Main, NTL HTTP, & Gate 12000 Server")
    parser.add_argument('--public-ip', default=None, help="Public VPS IPv4 address (e.g. 203.175.xx.xxx) advertised to external PS3 consoles")
    parser.add_argument('--no-port-80', action='store_true', help="Disable binding HTTP port 80 for /ntl/api/GateInfo.php")
    parser.add_argument('--no-port-443', action='store_true', help="Disable binding HTTPS port 443 for TLS 1.0-1.2 PS3 probes")
    parser.add_argument('--no-gate', action='store_true', help="Disable binding Gate TCP port 12000")
    parser.add_argument('--no-stun', action='store_true', help="Disable binding STUN UDP ports 3478 & 5740")
    parser.add_argument('--no-dns', action='store_true', help="Disable binding DNS UDP/TCP port 53")
    parser.add_argument('--no-gateway', action='store_true', help="Disable automatic Linux IPv4 gateway forwarding for PS3 Default Router")
    parser.add_argument('--gamerelay-diag', action='store_true', help="Enable passive UDP 3479 GameRelay packet logger (diagnostic only, no replies)")
    parser.add_argument('--iface', default=None, help="Linux network interface for gateway forwarding (auto-detected if omitted)")
    parser.add_argument('--gate-tls', action='store_true', help="Enable TLS 1.0-1.2 wrapper on Gate TCP port 12000")
    args = parser.parse_args()

    initial_state = PES2018ServerState(public_ip=args.public_ip)
    main_srv, shared_state = create_server(state=initial_state)
    shared_state.error_tracker.install_global_hooks()
    shared_state.error_tracker.log_session_start(
        f"advertise_ip={shared_state.lan_ip} public_ip={shared_state.public_ip} local_ip={shared_state.local_ip} "
        f"http={SERVER_CONFIG.get('http_port', 80)} api={main_srv.server_port} gate={shared_state.gate_port}"
    )
    print(f"[ERROR_TRACKER] Live single-file error log active at: {shared_state.error_tracker.log_path}")
    http80_srv = None
    https443_srv = None
    gate_srv = None
    stun_srvs = []
    dns_srv = None
    gw_fwd = None
    gamerelay_diag = None

    if not args.no_gateway and is_private_ipv4(shared_state.local_ip):
        gw_fwd = _LinuxGatewayForwarder(lan_ip=shared_state.local_ip, iface=args.iface)
        gw_fwd.start()

    if not args.no_port_80:
        http_port = SERVER_CONFIG.get('http_port', 80)
        try:
            http80_srv, _ = create_server(port=http_port, state=shared_state)
            threading.Thread(target=http80_srv.serve_forever, daemon=True).start()
            shared_state.service_status['http_ntl'] = True
            print(f"[NTL HTTP] Listening on 0.0.0.0:{http_port} for POST /ntl/api/GateInfo.php -> Gate {shared_state.lan_ip}:{shared_state.gate_port}")
        except PermissionError as e:
            print(f"[WARN] Cannot bind port {http_port} without root! Run with: sudo python3 core/server.py")
            shared_state.error_tracker.log_error('PORT_BIND_ERROR', f"Cannot bind HTTP port {http_port} without root", exc=e, include_context=False)
        except OSError as e:
            print(f"[WARN] Could not bind port {http_port}: {e}")
            shared_state.error_tracker.log_error('PORT_BIND_ERROR', f"Could not bind HTTP port {http_port}: {e}", exc=e, include_context=False)

    if not args.no_port_443:
        https_port = SERVER_CONFIG.get('https_port', 443)
        cert_file = Path('certs/server.crt')
        key_file = Path('certs/server.key')
        if cert_file.is_file() and key_file.is_file():
            try:
                https443_srv, _ = create_server(port=https_port, state=shared_state)
                ssl_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                ssl_ctx.load_cert_chain(str(cert_file), str(key_file))
                ssl_ctx.verify_mode = ssl.CERT_NONE
                ssl_ctx.minimum_version = ssl.TLSVersion.TLSv1
                ssl_ctx.maximum_version = ssl.TLSVersion.TLSv1_2
                https443_srv.socket = ssl_ctx.wrap_socket(https443_srv.socket, server_side=True)
                threading.Thread(target=https443_srv.serve_forever, daemon=True).start()
                print(f"[NTL HTTPS] Listening on 0.0.0.0:{https_port} (TLS 1.0-1.2)")
            except OSError as e:
                print(f"[WARN] Optional HTTPS port {https_port} not bound: {e}")

    if not args.no_gate:
        gate_srv = PES2018GateServer(
            port=shared_state.gate_port,
            use_tls=args.gate_tls,
            state=shared_state,
        )
        shared_state.gate_server = gate_srv
        def _run_gate():
            try:
                shared_state.service_status['gate_ncl'] = True
                gate_srv.start()
            except OSError as e:
                shared_state.service_status['gate_ncl'] = False
                print(f"[WARN] Could not bind Gate port {shared_state.gate_port}: {e}")
                shared_state.error_tracker.log_error('PORT_BIND_ERROR', f"Could not bind Gate port {shared_state.gate_port}: {e}", exc=e, include_context=False)
        threading.Thread(target=_run_gate, daemon=True).start()

    if not args.no_stun:
        stun_ports = []
        for sp in (SERVER_CONFIG.get('stun_port', 3478), 3479, SERVER_CONFIG.get('pes_stun_port', 5740)):
            if sp and sp not in stun_ports:
                stun_ports.append(int(sp))

        shared_state.service_status['stun'] = True
        gamerelay_handler = GameRelayHandler(
            log_dir=shared_state.log_dir,
            teamplay_room_lookup=getattr(
                getattr(shared_state, 'ncl_dispatcher', None),
                'get_teamplay_room_id_for_ip',
                None,
            ),
            guest_lookup=getattr(
                getattr(shared_state, 'ncl_dispatcher', None),
                'has_guest_for_ip',
                None,
            ),
        )
        for sp in stun_ports:
            non_stun = gamerelay_handler.handle_packet if sp == 3479 else None
            s_inst = STUNServer(port=sp, log_dir=shared_state.log_dir, non_stun_handler=non_stun)
            stun_srvs.append(s_inst)

            def _run_stun(server_obj=s_inst, port_num=sp):
                try:
                    server_obj.start()
                except OSError as e:
                    if port_num == SERVER_CONFIG.get('stun_port', 3478):
                        shared_state.service_status['stun'] = False
                    print(f"[WARN] Could not bind STUN port {port_num}: {e}")
                    shared_state.error_tracker.log_error('PORT_BIND_ERROR', f"Could not bind STUN port {port_num}: {e}", exc=e, include_context=False)

            threading.Thread(target=_run_stun, daemon=True).start()

    if args.gamerelay_diag:
        # Diagnostic mode requires --no-stun because 3479 cannot be bound twice.
        if args.no_stun:
            from network.gamerelay_diagnostic import GameRelayDiagnosticServer
            gamerelay_diag = GameRelayDiagnosticServer(port=3479, log_dir=shared_state.log_dir)
            threading.Thread(target=gamerelay_diag.start, daemon=True).start()
        else:
            print('[WARN] --gamerelay-diag ignored: STUN currently owns UDP 3479. Use --no-stun --gamerelay-diag.')

    if not args.no_dns:
        dns_host = DNS_CONFIG.get('listen_host', '0.0.0.0')
        dns_port = DNS_CONFIG.get('listen_port', 53)
        dns_resolver = LocalDNS(
            public_ip=shared_state.public_ip,
            local_ip=shared_state.local_ip,
        )
        dns_srv = SimpleDNSServer(dns_resolver, host=dns_host, port=dns_port)
        shared_state.service_status['dns'] = True
        def _run_dns():
            try:
                dns_srv.start()
            except PermissionError as e:
                shared_state.service_status['dns'] = False
                print(f"[WARN] Cannot bind DNS port {dns_port} without root! Run with: sudo python3 core/server.py")
                shared_state.error_tracker.log_error('PORT_BIND_ERROR', f"Cannot bind DNS port {dns_port} without root", exc=e, include_context=False)
            except OSError as e:
                shared_state.service_status['dns'] = False
                print(f"[WARN] Could not bind DNS port {dns_port}: {e}")
                shared_state.error_tracker.log_error('PORT_BIND_ERROR', f"Could not bind DNS port {dns_port}: {e}", exc=e, include_context=False)
        threading.Thread(target=_run_dns, daemon=True).start()

    pid_file_path = os.path.join(shared_state.log_dir, 'server.pid')
    try:
        with open(pid_file_path, 'w', encoding='utf-8') as pf:
            pf.write(str(os.getpid()))
    except OSError:
        pass

    shutdown_once = threading.Event()

    def _run_complg_scheduler():
        while not shutdown_once.wait(15.0):
            try:
                disp = getattr(shared_state, 'ncl_dispatcher', None)
                if disp is not None:
                    adv = disp.tick_complg_scheduler()
                    for item in adv:
                        if item.get('started'):
                            logger.info(
                                '[COMPLG_SCHEDULER] Auto-advanced compe_id=%s to Playoff (%s players)',
                                item.get('compe_id'),
                                len(item.get('qualified') or []),
                            )
            except Exception as exc:
                logger.warning('[COMPLG_SCHEDULER] Tick failed: %s', exc)

    threading.Thread(target=_run_complg_scheduler, daemon=True).start()

    def _graceful_shutdown():
        if shutdown_once.is_set():
            return
        shutdown_once.set()
        print("\nShutting down PES 2018 server...")
        shared_state.error_tracker.log_session_stop()
        if gw_fwd:
            gw_fwd.stop()
        if dns_srv:
            dns_srv.stop()
        for s_inst in stun_srvs:
            s_inst.stop()
        if gamerelay_diag:
            gamerelay_diag.stop()
        if gate_srv:
            gate_srv.stop()
        if https443_srv:
            https443_srv.shutdown()
        if http80_srv:
            http80_srv.shutdown()
        try:
            if os.path.exists(pid_file_path):
                os.remove(pid_file_path)
        except OSError:
            pass
        main_srv.shutdown()

    shared_state.shutdown_callback = _graceful_shutdown

    print(f"[SERVER] PES 2018 (PS3) API Server - {GAME_CONFIG['rental_name']} running on {shared_state.lan_ip}:{main_srv.server_port}")
    try:
        main_srv.serve_forever()
    except KeyboardInterrupt:
        _graceful_shutdown()
    finally:
        _graceful_shutdown()
