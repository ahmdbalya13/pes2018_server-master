"""
Konami NCL RPC Dispatcher & Stateful Session Router for PES 2018 (PS3).

All field names and MessagePack value types (str vs uint vs int vs list vs dict vs Base64 str)
are verified directly against the PowerPC64 response deserializers in PES 2018 PS3 EBOOT.ELF
(Patch 1.05.02, va=0x014f0000..0x01660000) and Online Server Store handlers (va=0x00b7ca44..0x00d10900).
"""

import base64
import json
import logging
import os
import re
import socket
import struct
import threading
import time
from typing import Any, Dict, List, Optional

from config.config import select_advertise_ip
from game.competition_manager import OnlineCompetitionManager
from game.core_account_manager import CoreAccountManager
from game.division_manager import OnlineDivisionManager, division_to_int
from game.friendly_manager import FriendlyMatchManager
from game.lobby_manager import LobbyManager
from game.match_manager import MatchManager
from game.profile_store import PlayerProfileStore
from game.quickmatch_manager import QuickMatchManager
from game.subscription_store import SubscriptionStore
from game.teamplay_manager import (
    DEFAULT_GAMERELAY_QUALITY,
    GAMERELAY_QUALITY_THRESHOLD_1,
    GAMERELAY_QUALITY_THRESHOLD_2,
    TEAMLOBBY_GAME_RATING_BORDER_HARD,
    TEAMLOBBY_GAME_RATING_BORDER_NORMAL,
    TeamPlayManager,
)


logger = logging.getLogger('PES2018_NCL_RPC')


def _to_int(value: Any, default: int = 0) -> int:
    """Convert PS3 request field (int, numeric str, or missing) to int without raising."""
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def encode_sockaddr_in_b64(ip_str: str, port: int) -> str:
    """
    Encode Konami PS3 ntl_sockaddr sa_data (14 bytes: BE port + 2 zero pad + IPv4 + 6 zero pad) as Base64.
    Verified against real PS3 CMD_SEND_IPANDPORT_NTL captures (e.g. BXAAAMCoASMAAAAAAAA=).
    """
    try:
        ip_bytes = socket.inet_aton(ip_str)
    except OSError:
        ip_bytes = socket.inet_aton('127.0.0.1')
    sa_data = struct.pack('>H2x4s6x', int(port) & 0xFFFF, ip_bytes)
    return base64.b64encode(sa_data).decode('ascii')


def make_addr_dict(ip_str: str, port: int) -> Dict[str, Any]:
    return {
        'address_family': 1,
        'sa_data': encode_sockaddr_in_b64(ip_str, port),
    }


def make_empty_addr_dict() -> Dict[str, Any]:
    return {
        'address_family': 0,
        'sa_data': 'AAAAAAAAAAAAAAAAAAA=',
    }


def _extract_addr_dict(raw_val: Any) -> Optional[Dict[str, Any]]:
    """Extract {address_family, sa_data} from either a dict or a PS3 raw-MessagePack string/bytes."""
    if isinstance(raw_val, dict):
        return raw_val
    if isinstance(raw_val, (bytes, bytearray)):
        raw_val = raw_val.decode('latin1')
    if isinstance(raw_val, str) and 'sa_data' in raw_val:
        m = re.search(r'sa_data.*?([A-Za-z0-9+/]{16,28}=*)', raw_val)
        if m:
            fam = 1
            mf = re.search(r'address_family(.)', raw_val, re.DOTALL)
            if mf and ord(mf.group(1)) <= 16:
                fam = ord(mf.group(1))
            return {'address_family': fam, 'sa_data': m.group(1)}
    return None


def make_default_psn_user_id(pid: int, name: str) -> Dict[str, Any]:
    return {
        'account_id': 0,
        'online_id': str(name),
        'is_valid_cache': 'NO',
    }


def make_default_npid(name: str, opt: bytes = b'a5idps3\x00') -> Dict[str, Any]:
    return {
        'handler': {
            'data': str(name)[:16],
            'term': 0,
            'dummy': [0, 0, 0],
        },
        'opt': bytes(opt),
        'reserved': [1, 0, 0, 0, 0, 0, 0, 0],
    }


def _extract_npid_dict(raw_val: Any, fallback_name: str) -> Optional[Dict[str, Any]]:
    """Extract {handler, opt, reserved} from either a dict or a PS3 raw-MessagePack string/bytes."""
    if isinstance(raw_val, dict):
        opt = raw_val.get('opt', b'a5idps3\x00')
        if isinstance(opt, str):
            opt = opt.encode('latin1')
        elif isinstance(opt, (list, bytearray)):
            opt = bytes(opt)
        handler = raw_val.get('handler') if isinstance(raw_val.get('handler'), dict) else {}
        return {
            'handler': {
                'data': str(handler.get('data') or fallback_name)[:16],
                'term': int(handler.get('term', 0)),
                'dummy': list(handler.get('dummy', [0, 0, 0])),
            },
            'opt': bytes(opt),
            'reserved': list(raw_val.get('reserved', [1, 0, 0, 0, 0, 0, 0, 0])),
        }
    if isinstance(raw_val, (bytes, bytearray)):
        raw_val = raw_val.decode('latin1')
    if isinstance(raw_val, str) and 'opt' in raw_val:
        m = re.search(r'opt.?([A-Za-z0-9_]{2,12}\x00)', raw_val)
        if m:
            return make_default_npid(fallback_name, opt=m.group(1).encode('ascii'))
    return None


def make_default_xsession_info() -> Dict[str, Any]:
    return {
        'xnkid_ab': [],
        'xnkey_ab': [],
        'ina': 0,
        'ina_online': 0,
        'port_online': 0,
        'ab_enet': [],
        'ab_online': [],
    }


def make_default_xnaddr() -> Dict[str, Any]:
    return {
        'ina': 0,
        'ina_online': 0,
        'port_online': 0,
        'ab_enet': [0] * 6,
        'ab_online': [0] * 20,
    }


class PES2018NCLDispatcher:
    """
    Stateful dispatcher for GATE, ACCOUNT, and MENU NCL RPC commands on TCP port 12000.
    Integrates with PlayerProfileStore (SQLite), LobbyManager, and MatchManager so two or more
    PS3 consoles on a local rental LAN can log in, enter Friendly Match lobbies or Quick Match,
    and exchange LAN P2P endpoints.
    """

    def __init__(
        self,
        lan_ip: str = '103.127.133.14',
        gate_port: int = 12000,
        http_port: int = 80,
        profiles: Optional[PlayerProfileStore] = None,
        lobbies: Optional[LobbyManager] = None,
        matches: Optional[MatchManager] = None,
        subscriptions: Optional[SubscriptionStore] = None,
        divisions: Optional[OnlineDivisionManager] = None,
        competitions: Optional[OnlineCompetitionManager] = None,
        teamplay: Optional[TeamPlayManager] = None,
        core_accounts: Optional[CoreAccountManager] = None,
        friendly: Optional[FriendlyMatchManager] = None,
        quickmatch: Optional[QuickMatchManager] = None,
        public_ip: Optional[str] = None,
        local_ip: Optional[str] = None,
        enable_gamerelay_quality_probe: bool = False,
    ):
        self.lan_ip = lan_ip
        self.public_ip = (public_ip or '').strip() or None
        self.local_ip = (local_ip or '').strip() or None
        self.enable_gamerelay_quality_probe = bool(enable_gamerelay_quality_probe)
        self.gate_port = int(gate_port)
        self.http_port = int(http_port)
        self.profiles = profiles or PlayerProfileStore()
        self.lobbies = lobbies or LobbyManager()
        self.matches = matches or MatchManager()
        self.subscriptions = subscriptions or SubscriptionStore(db_path=self.profiles.db_path)
        self.divisions = divisions or OnlineDivisionManager(db_path=self.profiles.db_path)
        self.competitions = competitions or OnlineCompetitionManager(db_path=self.profiles.db_path)
        self.teamplay = teamplay or TeamPlayManager(db_path=self.profiles.db_path)
        self.core_accounts = core_accounts or CoreAccountManager(db_path=self.profiles.db_path)
        self.friendly = friendly or FriendlyMatchManager(db_path=self.profiles.db_path)
        self.quickmatch = quickmatch or QuickMatchManager(db_path=self.profiles.db_path)
        self.lock = threading.Lock()

        # Pre-seed Friendly Match lobbies for PES PS3 INDONESIA if none exist yet
        if not self.lobbies.active_lobbies:
            self.lobbies.create_lobby('1', 'G442 Friendly 01', mode='friendly', max_players=100)
            self.lobbies.create_lobby('2', 'G442 Friendly 02', mode='friendly', max_players=100)

        # Runtime NCL session state keyed by client IP / pid
        self.ip_to_pid: Dict[str, int] = {}
        self.pid_info: Dict[int, Dict[str, Any]] = {}
        self.rooms: Dict[int, Dict[str, Any]] = {}
        self.next_room_id: int = 101
        self.next_match_id: int = 1001
        self.quickmatch_queue: List[int] = []
        self.quickmatch_pairs: Dict[int, Dict[str, Any]] = {}
        self.pending_pushes: Dict[str, List[Dict[str, Any]]] = {}
        # Online Competition (COMPLG) Qualifying Round state is persisted in self.competitions (SQLite).

    @staticmethod
    def _is_teamplay_room(room: Optional[Dict[str, Any]]) -> bool:
        """Return True only for multi-player Team Play rooms, never for 1v1 Friendly Match."""
        if not room:
            return False
        mode = str(room.get('room_mode') or room.get('mode') or '').strip().lower()
        if mode in ('teamplay', 'team_play', 'multi', 'custom_11v11', '11v11'):
            return True
        try:
            return int(room.get('max_players') or 0) > 2
        except (TypeError, ValueError):
            return False

    def _get_player_room(self, player: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Return the player's active NCL room without acquiring/assuming locks."""
        rid = player.get('room_id', 0)
        if rid in self.rooms:
            return self.rooms[rid]
        try:
            return self.rooms.get(int(rid))
        except (TypeError, ValueError):
            return None

    def _is_teamplay_session(self, player: Dict[str, Any]) -> bool:
        """Team Play detection used to isolate 11v11 fixes from Friendly 1v1 / Quick Match."""
        if str(player.get('online_mode') or '').strip().upper() == 'MULTI':
            return True
        mode = str(player.get('room_mode') or player.get('mode') or player.get('game_mode') or '').strip().lower()
        if mode in ('teamplay', 'team_play', 'multi', 'custom_11v11', '11v11'):
            return True
        room = self._get_player_room(player)
        if self._is_teamplay_room(room):
            return True
        try:
            return int(player.get('max_players') or 0) > 2
        except (TypeError, ValueError):
            return False

    def _room_visible_to_player(self, rm: Dict[str, Any], player: Dict[str, Any]) -> bool:
        """Isolate Friendly 1v1 vs Team Play rooms (and lobby/block IDs when both are non-zero)."""
        rm_is_tp = self._is_teamplay_room(rm)
        player_is_tp = (
            str(player.get('online_mode') or '').strip().upper() == 'MULTI'
            or str(player.get('room_mode') or '').strip().lower() in ('teamplay', 'team_play', 'multi', 'custom_11v11', '11v11')
        )
        if rm_is_tp != player_is_tp:
            return False
        rm_lid = _to_int(rm.get('lobby_id'), 0)
        p_lid = _to_int(player.get('lobby_id'), 0)
        if rm_lid > 0 and p_lid > 0 and rm_lid != p_lid:
            return False
        rm_bid = _to_int(rm.get('block_id'), 0)
        p_bid = _to_int(player.get('block_id'), 0)
        if rm_bid > 0 and p_bid > 0 and rm_bid != p_bid:
            return False
        return True

    def get_teamplay_room_id_for_ip(self, client_ip: str) -> Optional[int]:
        """Resolve a connected client's current Team Play room for UDP shadow diagnostics."""
        with self.lock:
            pid = self.ip_to_pid.get(client_ip)
            player = self.pid_info.get(pid) if pid is not None else None
            if not player or not self._is_teamplay_session(player):
                return None
            room_id = _to_int(player.get('room_id'), 0)
            room = self.rooms.get(room_id)
            if not room or not self._is_teamplay_room(room):
                return None
            if pid not in room.get('players', []):
                return None
            return room_id

    def has_guest_for_ip(self, client_ip: str) -> bool:
        """Return True if the connected client currently has a 2nd-controller local guest enabled."""
        with self.lock:
            pid = self.ip_to_pid.get(client_ip)
            player = self.pid_info.get(pid) if pid is not None else None
            if not player:
                return False
            return str(player.get('has_guest', 'NO')).strip().upper() in ('YES', 'TRUE', '1')

    @staticmethod
    def _is_qm_filter_active(val: Any) -> bool:
        norm = str(val or '').strip().upper()
        return norm not in (
            '', 'NO', 'NONE', 'ANY', 'FALSE', '0', 'OFF', 'NO_LIMIT', 'NOTIMPLEMENT',
            'PING_LEVEL_NONE', 'RATING_LEVEL_NONE',
            'PASS_LEVEL_NONE', 'PASS_LEVEL_ANY',
            'TEAM_POWER_NONE', 'TEAM_POWER_ANY',
        )

    @staticmethod
    def _parse_level_1_to_5(val: Any) -> Optional[int]:
        if isinstance(val, int) and not isinstance(val, bool):
            return val if 1 <= val <= 5 else None
        s = str(val or '').strip().upper()
        if not s:
            return None
        m = re.search(r'([1-5])$', s)
        if not m:
            return None
        if s in ('1', '2', '3', '4', '5') or 'LV' in s or 'PING_LEVEL_' in s:
            return int(m.group(1))
        return None

    def _compute_matching_condition_unlocked(self, player: Dict[str, Any]) -> Dict[str, Any]:
        f = player.get('qm_filters') or {}
        opts = player.get('qm_options') or {}
        retry_num = max(0, _to_int(f.get('retry_num'), 0))
        rl_raw = f.get('rating_level') if f.get('rating_level') not in (None, '') else opts.get('rating_level')
        rating_level = str(rl_raw or 'NO').strip().upper()
        is_good_rep = str(f.get('is_good_reputation') or 'NO').strip().upper()

        if self._is_qm_filter_active(rating_level) and retry_num < 3:
            my_rating = int(self.divisions.get_player_stats(int(player['pid']), str(player['name']))['rating'])
            if rating_level in ('RATING_LEVEL_1', 'STRICT', 'SAME', 'NARROW', 'LV1', '1'):
                base = 100
            elif rating_level == 'RATING_LEVEL_3':
                base = 250
            elif rating_level == 'RATING_LEVEL_4':
                base = 400
            else:
                base = 150
            delta = base + (100 * retry_num)
            rating_min = max(0, my_rating - delta)
            rating_max = min(9999, my_rating + delta)
        else:
            rating_min = 0
            rating_max = 9999

        manner_min = 'A' if (self._is_qm_filter_active(is_good_rep) and retry_num < 3) else 'C'
        return {
            'rating_min': rating_min,
            'rating_max': rating_max,
            'manner_min': manner_min,
            'manner_max': 'AAA',
        }

    def _one_way_qm_compatible_unlocked(self, seeker: Dict[str, Any], cand: Dict[str, Any]) -> bool:
        f = seeker.get('qm_filters') or {}
        opts = seeker.get('qm_options') or {}
        retry_num = max(0, _to_int(f.get('retry_num'), 0))
        if retry_num >= 3:
            return True

        cand_f = cand.get('qm_filters') or {}
        s_prof = seeker.get('qm_profile') or {}
        c_prof = cand.get('qm_profile') or {}

        # 1. Pass assistance level
        is_pl = f.get('is_pass_level') if f.get('is_pass_level') not in (None, '') else opts.get('is_pass_level')
        if self._is_qm_filter_active(is_pl):
            pl_s = str(f.get('pass_level') or '').strip().upper()
            pl_c = str(cand_f.get('pass_level') or '').strip().upper()
            if pl_s and pl_c and pl_s != pl_c:
                return False

        # 2. Rating level (progressive widening via retry_num)
        rl = f.get('rating_level') if f.get('rating_level') not in (None, '') else opts.get('rating_level')
        if self._is_qm_filter_active(rl):
            cond = self._compute_matching_condition_unlocked(seeker)
            cand_rating = int(self.divisions.get_player_stats(int(cand['pid']), str(cand['name']))['rating'])
            if cand_rating < int(cond['rating_min']) or cand_rating > int(cond['rating_max']):
                return False

        # 3. Team class type
        tc = f.get('use_team_class_type') if f.get('use_team_class_type') not in (None, '') else opts.get('team_class')
        if self._is_qm_filter_active(tc):
            ct_s = str(f.get('class_type') or '').strip().upper()
            ct_c = str(cand_f.get('class_type') or '').strip().upper()
            if ct_s and ct_c and ct_s != ct_c:
                return False

        # 4. Team power level (TEAM_POWER_LV1..5 / 1..5)
        tp = f.get('is_team_power_lv') if f.get('is_team_power_lv') not in (None, '') else opts.get('is_team_power_lv')
        if self._is_qm_filter_active(tp):
            lv_s = self._parse_level_1_to_5(s_prof.get('team_power_lv'))
            lv_c = self._parse_level_1_to_5(c_prof.get('team_power_lv'))
            if lv_s is not None and lv_c is not None and abs(lv_s - lv_c) > retry_num:
                return False

        # 5. Good reputation (courtesy rating A/AA/AAA)
        if self._is_qm_filter_active(f.get('is_good_reputation')):
            cand_manner = str(
                self.divisions.get_player_stats(int(cand['pid']), str(cand['name'])).get('manner', 'AAA')
            ).strip().upper()
            if cand_manner not in ('AAA', 'AA', 'A'):
                return False

        # 6. League filter
        lg_opt = f.get('is_league') if f.get('is_league') not in (None, '') else opts.get('is_league')
        if self._is_qm_filter_active(lg_opt):
            lg_s = str(s_prof.get('league') or '').strip().upper()
            lg_c = str(c_prof.get('league') or '').strip().upper()
            if lg_s and lg_c and lg_s != lg_c:
                return False

        # 7. Ping / GameRelay quality level (only reject when candidate has a measured entry)
        pl_opt = f.get('ping_level') if f.get('ping_level') not in (None, '') else opts.get('ping_level')
        if self._is_qm_filter_active(pl_opt):
            ping_lv = self._parse_level_1_to_5(pl_opt)
            if ping_lv is not None:
                max_ms = {5: 50, 4: 100, 3: 150, 2: 250, 1: 400}[ping_lv] + (100 * retry_num)
                q_rows = self.teamplay.get_gamerelay_quality_list(int(cand['pid']))
                if q_rows and any(int(r.get('quality', 0)) > max_ms for r in q_rows):
                    return False

        return True

    def _candidates_compatible_unlocked(self, p1_pid: int, p2_pid: int) -> bool:
        p1 = self.pid_info.get(p1_pid)
        p2 = self.pid_info.get(p2_pid)
        if not p1 or not p2:
            return False
        if self.divisions.is_rejected_pair(p1_pid, p2_pid):
            return False
        return (
            self._one_way_qm_compatible_unlocked(p1, p2)
            and self._one_way_qm_compatible_unlocked(p2, p1)
        )

    def _queue_push(self, client_ip: str, msg: Dict[str, Any]) -> None:
        with self.lock:
            self.pending_pushes.setdefault(client_ip, []).append(msg)

    def _queue_push_pid(self, target_pid: int, msg: Dict[str, Any]) -> None:
        with self.lock:
            p = self.pid_info.get(int(target_pid))
            if p and p.get('ip'):
                self.pending_pushes.setdefault(p['ip'], []).append(msg)

    def _get_active_session_unlocked(self, player: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Return active Friendly Match room OR Quick Match pair session for the player."""
        rid = player.get('room_id', 0)
        if rid in self.rooms:
            return self.rooms[rid]
        return self.quickmatch_pairs.get(player['pid'])

    def _cleanup_quickmatch_unlocked(self, pid: int, unpair_opponent: bool = False) -> None:
        """Remove pid from quickmatch_queue and quickmatch_pairs without touching Friendly Match rooms."""
        if pid in self.quickmatch_queue:
            self.quickmatch_queue.remove(pid)
        pair = self.quickmatch_pairs.pop(pid, None)
        if pair and unpair_opponent:
            for mpid in pair.get('pids', []):
                if mpid != pid and self.quickmatch_pairs.get(mpid) is pair:
                    self.quickmatch_pairs.pop(mpid, None)

    def evict_player_session(self, client_ip: str) -> None:
        """Cleanly remove a kicked/expired PS3 client from active rooms and Quick Match queues."""
        with self.lock:
            pid = self.ip_to_pid.get(client_ip)
            if not pid:
                return
            self._cleanup_quickmatch_unlocked(pid, unpair_opponent=True)
            pinfo = self.pid_info.get(pid)
            if not pinfo:
                return
            rid = int(pinfo.get('room_id') or 0)
            if rid in self.rooms:
                rm = self.rooms[rid]
                old_owner_pid = rm['owner_pid']
                leaver_idx = rm['players'].index(pid) if pid in rm['players'] else 0
                leaver_side = str((rm.get('entry_map') or {}).get(pid, {}).get('side') or ('HOME' if leaver_idx == 0 else 'AWAY'))
                leaver_pitem = self._build_roomplayer_item(pinfo, leaver_idx, old_owner_pid, side=leaver_side)
                if pid in rm['players']:
                    rm['players'].remove(pid)
                rm.get('entry_map', {}).pop(pid, None)
                rm.get('pending_entry_notify_pids', set()).discard(pid)
                if not rm['players']:
                    was_active = rm.get('status') in ('SETENV', 'PLAYING', 'DATASYNC')
                    del_item = self._build_roomlist_item(rm)
                    del self.rooms[rid]
                    self._push_roomlist_watch_unlocked('DEL', del_item, exclude_ips=(client_ip,), room=rm)
                    if was_active:
                        self._push_block_match_list_unlocked('DEL', rm, exclude_ips=(client_ip,))
                else:
                    was_active = rm.get('status') in ('SETENV', 'PLAYING', 'DATASYNC')
                    owner_changed = False
                    new_owner = self.pid_info.get(rm['owner_pid'], pinfo)
                    if rm['owner_pid'] == pid:
                        rm['owner_pid'] = rm['players'][0]
                        new_owner = self.pid_info.get(rm['owner_pid'], pinfo)
                        rm['owner_name'] = new_owner['name']
                        rm['owner_lang'] = new_owner.get('lang', 'US')
                        owner_changed = True
                    rm['status'] = 'WAITING'
                    rm['game_phase'] = 'WAIT'
                    if was_active:
                        self._push_block_match_list_unlocked('DEL', rm, exclude_ips=(client_ip,))
                    entries = self._build_room_entries(rm, rm['players'][0])
                    new_owner_pitem = None
                    if owner_changed:
                        new_owner_side = str((rm.get('entry_map') or {}).get(rm['owner_pid'], {}).get('side') or 'HOME')
                        new_owner_pitem = self._build_roomplayer_item(new_owner, 0, rm['owner_pid'], side=new_owner_side)
                    for mpid in rm['players']:
                        peer = self.pid_info.get(mpid)
                        if not peer or not peer.get('ip'):
                            continue
                        peer_ip = peer['ip']
                        self.pending_pushes.setdefault(peer_ip, []).append({
                            'msgid': 'CMD_REQWATCHL_ROOMPLAYERLIST_NTL',
                            'rqid': int(peer.get('roomplayerlist_watch_rqid', 1)),
                            'client': 'NETCLIENT',
                            'result': 'NOERR',
                            'list_type': 'DEL',
                            'list_num': 1,
                            'list_key_name': 'pid',
                            'list_data': [leaver_pitem],
                        })
                        self.pending_pushes.setdefault(peer_ip, []).append({
                            'msgid': 'CMD_WATCH_ENTRY_GAME',
                            'rqid': 1,
                            'client': 'NETCLIENT',
                            'result': 'NOERR',
                            'entry_count': len(entries),
                            'entrygame': entries,
                        })
                        if owner_changed and new_owner_pitem is not None:
                            self.pending_pushes.setdefault(peer_ip, []).append({
                                'msgid': 'CMD_REQWATCHL_ROOMPLAYERLIST_NTL',
                                'rqid': int(peer.get('roomplayerlist_watch_rqid', 1)),
                                'client': 'NETCLIENT',
                                'result': 'NOERR',
                                'list_type': 'UPDATE',
                                'list_num': 1,
                                'list_key_name': 'pid',
                                'list_data': [new_owner_pitem],
                            })
                            self.pending_pushes.setdefault(peer_ip, []).append({
                                'msgid': 'CMD_WATCH_ROOMSTATE',
                                'rqid': 1,
                                'client': 'NETCLIENT',
                                'result': 'NOERR',
                                'event': 'OwnerChanged',
                                'owner_pid': int(rm['owner_pid']),
                                'state': str(rm['status']),
                            })
                    self._push_roomlist_watch_unlocked('UPDATE', self._build_roomlist_item(rm), exclude_ips=(client_ip,), room=rm)
            pinfo['room_id'] = 0
            pinfo['watching_roomlist'] = False

    def _format_complg_match_record(
        self,
        rec: Dict[str, Any],
        fallback_player: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Format a complg_matches DB row per /EBOOT.ELF 0x0152aa58 & 0x015bab4c.

        Each side (`home`/`away`) exposes `team_id` (INT32), `team_name` (STR), and
        `score` as a nested map `{score_1st, score_2nd, score_ex1st, score_ex2nd, score_pk}`.
        """
        def _side(prefix: str) -> Dict[str, Any]:
            spid = int(rec.get(f'{prefix}_pid') or 0)
            sname = str(rec.get(f'{prefix}_name') or '')
            pinfo = self.pid_info.get(spid) or {}
            return {
                'name': sname or str(pinfo.get('name') or fallback_player.get('name') or ''),
                'pid': spid,
                'npid': pinfo.get('npid') or make_default_npid(sname),
                'xuid': 0,
                'xuid_one': '0',
                'psn_user_id': make_default_psn_user_id(spid, sname),
                'rating': _to_int(rec.get(f'{prefix}_rating'), 400),
                'is_guest_player': 'NO',
                'team_id': int(rec.get(f'{prefix}_team_id') or 101),
                'team_name': str(rec.get(f'{prefix}_team_name') or sname),
                'score': {
                    'score_1st': int(rec.get(f'{prefix}_score_1st') or 0),
                    'score_2nd': int(rec.get(f'{prefix}_score_2nd') or 0),
                    'score_ex1st': int(rec.get(f'{prefix}_score_ex1st') or 0),
                    'score_ex2nd': int(rec.get(f'{prefix}_score_ex2nd') or 0),
                    'score_pk': int(rec.get(f'{prefix}_score_pk') or 0),
                },
            }

        return {
            'match_id': int(rec.get('match_id') or 0),
            'home': _side('home'),
            'away': _side('away'),
            'date': int(rec.get('played_at') or int(time.time())),
            'gameend_reason': str(rec.get('gameend_reason') or 'NORMAL_END'),
            'game_phase': str(rec.get('game_phase') or 'FINISH'),
            'game_count': int(rec.get('game_count') or 1),
        }

    def advance_complg_to_playoff(self, compe_id: int, max_qualifiers: int = 16) -> Dict[str, Any]:
        """Close Qualifying Round, seed knockout bracket, and notify online players."""
        cid = int(compe_id or 1)
        with self.lock:
            ratings: Dict[int, int] = {}
            for p_id, pinfo in self.pid_info.items():
                ratings[int(p_id)] = _to_int(
                    (pinfo.get('qm_profile') or {}).get('rating'),
                    int(self.divisions.get_player_stats(int(p_id), str(pinfo.get('name', '')))['rating']),
                )
            res = self.competitions.start_playoff(cid, max_qualifiers=max_qualifiers, ratings_by_pid=ratings)
            if not res.get('started'):
                return res

            disq_map = {int(dpid): int(prk) for dpid, prk in (res.get('disqualified') or [])}
            for p_id, pinfo in self.pid_info.items():
                entry_id = int(pinfo.get('complg_entry_id', 0)) or self.competitions.get_my_entry_compe_id(int(p_id), is_myclub=False)
                if entry_id != cid:
                    continue
                ip = pinfo.get('ip')
                if not ip:
                    continue
                self.pending_pushes.setdefault(ip, []).append({
                    'msgid': 'CMD_WATCH_COMPLG_END_PRE',
                    'rqid': 1,
                    'client': 'NETCLIENT',
                    'result': 'NOERR',
                    'is_pre_end': 'YES',
                })
                if int(p_id) in disq_map:
                    watches = pinfo.get('event_watches') or {}
                    if 'CMD_WATCH_COMPLG_END' in watches:
                        self.pending_pushes.setdefault(ip, []).append({
                            'msgid': 'CMD_WATCH_COMPLG_END',
                            'rqid': int(watches['CMD_WATCH_COMPLG_END'] or 1),
                            'client': 'NETCLIENT',
                            'result': 'NOERR',
                            'end_kind': 'NORMAL_END',
                            'is_disqualified': 'YES',
                            'my_last_result': disq_map[int(p_id)],
                        })
            return res

    def tick_complg_scheduler(
        self,
        now: Optional[int] = None,
        max_qualifiers: int = 16,
    ) -> List[Dict[str, Any]]:
        """Automatically advance any Online Competition whose qualifying window has elapsed."""
        due_ids = self.competitions.get_due_qualifying_competitions(now=now)
        results: List[Dict[str, Any]] = []
        for cid in due_ids:
            res = self.advance_complg_to_playoff(cid, max_qualifiers=max_qualifiers)
            results.append({'compe_id': cid, **res})
        return results

    def _record_complg_match_result_unlocked(
        self,
        pair: Dict[str, Any],
        caller: Dict[str, Any],
        rpc: Dict[str, Any],
    ) -> None:
        """Record a completed Online Competition match (Qualifying or Playoff) idempotently."""
        cid = int(
            pair.get('compe_id')
            or caller.get('complg_entry_id')
            or self.competitions.get_my_entry_compe_id(int(caller['pid']), is_myclub=False)
            or 1
        )
        if pair.get('complg_recorded'):
            return
        pids = list(pair.get('pids') or [])
        if len(pids) < 2:
            return
        p_home = self.pid_info.get(pids[0])
        p_away = self.pid_info.get(pids[1])
        if not p_home or not p_away:
            return
        h_score = _to_int(rpc.get('home_score'), 0)
        a_score = _to_int(rpc.get('away_score'), 0)
        game_phase = str(rpc.get('game_phase') or 'FINISH').upper()
        err_code = str(rpc.get('error_code') or '')
        abn_reason = str(rpc.get('abnormalend_reason') or '')
        end_reason = str(rpc.get('gameend_reason') or '')
        if game_phase in ('ENTRY', 'GAMELOAD', 'WAIT', 'SETENV', 'DATASYNC') and (
            err_code not in ('', 'NOERR')
            or abn_reason not in ('', 'NOERR', 'NotImplement')
            or end_reason == 'NotImplement'
        ):
            return
        reason = end_reason or 'NORMAL_END'

        ht_data = self.competitions.get_team_data(int(p_home['pid']), is_myclub=False)
        at_data = self.competitions.get_team_data(int(p_away['pid']), is_myclub=False)
        h_qmp = p_home.setdefault('qm_profile', {})
        a_qmp = p_away.setdefault('qm_profile', {})

        h_tid = int(ht_data.get('team_id') or h_qmp.get('base_team_id') or 101)
        h_tname = str(ht_data.get('team_name') or h_qmp.get('team_name') or p_home['name'])
        a_tid = int(at_data.get('team_id') or a_qmp.get('base_team_id') or 101)
        a_tname = str(at_data.get('team_name') or a_qmp.get('team_name') or p_away['name'])
        h_old_r = _to_int(h_qmp.get('rating'), 400)
        a_old_r = _to_int(a_qmp.get('rating'), 400)

        h_pk = _to_int(rpc.get('home_score_pk'), 0)
        a_pk = _to_int(rpc.get('away_score_pk'), 0)
        h_parts = {
            'score_1st': _to_int(rpc.get('home_score_1st'), h_score),
            'score_2nd': _to_int(rpc.get('home_score_2nd'), 0),
            'score_ex1st': _to_int(rpc.get('home_score_ex1st'), 0),
            'score_ex2nd': _to_int(rpc.get('home_score_ex2nd'), 0),
            'score_pk': h_pk,
        }
        a_parts = {
            'score_1st': _to_int(rpc.get('away_score_1st'), a_score),
            'score_2nd': _to_int(rpc.get('away_score_2nd'), 0),
            'score_ex1st': _to_int(rpc.get('away_score_ex1st'), 0),
            'score_ex2nd': _to_int(rpc.get('away_score_ex2nd'), 0),
            'score_pk': a_pk,
        }

        pair['complg_recorded'] = True
        if self.competitions.is_playoff_active(cid):
            pk_flag = str(rpc.get('pk_flag') or 'NO').upper() == 'YES' or h_pk > 0 or a_pk > 0
            po_res = self.competitions.record_playoff_match_result(
                compe_id=cid,
                home_pid=int(p_home['pid']),
                away_pid=int(p_away['pid']),
                home_score=h_score,
                away_score=a_score,
                home_score_parts=h_parts,
                away_score_parts=a_parts,
                is_pk=pk_flag,
            )
            if po_res.get('recorded'):
                for p_obj in (p_home, p_away):
                    watches = p_obj.get('event_watches') or {}
                    ip = p_obj.get('ip')
                    if ip and 'CMD_WATCH_COMPLG_END_MATCH' in watches:
                        self.pending_pushes.setdefault(ip, []).append({
                            'msgid': 'CMD_WATCH_COMPLG_END_MATCH',
                            'rqid': int(watches['CMD_WATCH_COMPLG_END_MATCH'] or 1),
                            'client': 'NETCLIENT',
                            'result': 'NOERR',
                            'win_pid': int(po_res['win_pid']),
                            'end_kind': 'NORMAL_END',
                            'is_pk': 'YES' if po_res['is_pk'] else 'NO',
                            'is_draw': 'YES' if po_res['is_draw'] else 'NO',
                            'is_degradeNum': 'NO',
                        })
                if po_res.get('competition_ended'):
                    champ_pid = int(po_res['champion_pid'])
                    ru_pid = int(po_res['runner_up_pid'])
                    po_state = self.competitions.get_playoff_state(cid)
                    res_by_pid = {int(pp['pid']): int(pp['last_result']) for pp in po_state['player_list']}
                    for mp_id, mp_info in self.pid_info.items():
                        watches = mp_info.get('event_watches') or {}
                        ip = mp_info.get('ip')
                        entry_id = int(mp_info.get('complg_entry_id', 0)) or self.competitions.get_my_entry_compe_id(int(mp_id), is_myclub=False)
                        if entry_id != cid or not ip or 'CMD_WATCH_COMPLG_END' not in watches:
                            continue
                        my_last = 1 if int(mp_id) == champ_pid else (2 if int(mp_id) == ru_pid else res_by_pid.get(int(mp_id), 0))
                        self.pending_pushes.setdefault(ip, []).append({
                            'msgid': 'CMD_WATCH_COMPLG_END',
                            'rqid': int(watches['CMD_WATCH_COMPLG_END'] or 1),
                            'client': 'NETCLIENT',
                            'result': 'NOERR',
                            'end_kind': 'END_PLAYOFF',
                            'is_disqualified': 'NO',
                            'my_last_result': int(my_last),
                        })
        else:
            self.competitions.record_match_result(
                compe_id=cid,
                match_id=int(pair.get('match_id') or 0),
                home_pid=int(p_home['pid']),
                home_name=str(p_home['name']),
                home_team_id=h_tid,
                home_team_name=h_tname,
                home_rating=h_old_r,
                away_pid=int(p_away['pid']),
                away_name=str(p_away['name']),
                away_team_id=a_tid,
                away_team_name=a_tname,
                away_rating=a_old_r,
                home_score=h_score,
                away_score=a_score,
                gameend_reason=reason,
                game_phase='FINISH',
                home_score_parts=h_parts,
                away_score_parts=a_parts,
            )

        # Compute ELO rating_compe delta & populate CMD_WATCH_GAMEADDPOINT for both sides
        exp_h = 1.0 / (1.0 + 10.0 ** ((a_old_r - h_old_r) / 400.0))
        if h_score > a_score:
            sh, sa, winner_side = 1.0, 0.0, 'HOME'
        elif a_score > h_score:
            sh, sa, winner_side = 0.0, 1.0, 'AWAY'
        else:
            sh, sa, winner_side = 0.5, 0.5, 'DRAW'
        k_factor = 32
        h_new_r = max(100, int(round(h_old_r + k_factor * (sh - exp_h))))
        a_new_r = max(100, int(round(a_old_r + k_factor * (sa - (1.0 - exp_h)))))
        h_qmp['rating'] = h_new_r
        a_qmp['rating'] = a_new_r

        ranked = self.competitions.get_ranked_standings(cid)
        cw_map = {int(r['pid']): int(r['continuous_win']) for r in ranked}
        ap_list = []
        for p_obj, old_r, new_r, tid, side in (
            (p_home, h_old_r, h_new_r, h_tid, 'HOME'),
            (p_away, a_old_r, a_new_r, a_tid, 'AWAY'),
        ):
            ap_list.append({
                'pid': int(p_obj['pid']),
                'pes_pname': {
                    'name': str(p_obj['name']),
                    'npid': p_obj.get('npid') or make_default_npid(p_obj['name']),
                    'xuid': 0,
                    'xuid_one': 'NotImplement',
                    'psn_user_id': make_default_psn_user_id(p_obj['pid'], p_obj['name']),
                },
                'rating_type': 'RANKMATCH',
                'rating': int(new_r),
                'oldrating': int(old_r),
                'rating_boost_type': 'NONE',
                'rating_boost_rate': 1,
                'rating_compe': int(new_r - old_r),
                'team_id': int(tid),
                'side': side,
                'contWin_num': int(cw_map.get(int(p_obj['pid']), 0)),
            })
        addpoint_payload = {
            'msgid': 'CMD_WATCH_GAMEADDPOINT',
            'rqid': 1,
            'client': 'NETCLIENT',
            'result': 'NOERR',
            'player_count': len(ap_list),
            'player_list': ap_list,
            'winner_side': winner_side,
            'gameend_reason': reason,
        }
        pair['addpoint_payload'] = addpoint_payload
        p_home['last_addpoint_payload'] = addpoint_payload
        p_away['last_addpoint_payload'] = addpoint_payload

    def _build_quickmatch_found_payload(
        self,
        pair: Dict[str, Any],
        rqid: int,
        fallback_player: Optional[Dict[str, Any]] = None,
        matching_state: str = 'FINISH',
    ) -> Dict[str, Any]:
        """Build CMD_WATCH_MATCHING FOUND/FINISH response/push from paired players."""
        members = []
        for idx, mpid in enumerate(pair['pids']):
            mp = self.pid_info.get(mpid, fallback_player)
            if not mp:
                continue
            qmp = mp.get('qm_profile', {})
            div_stats = self.divisions.get_player_stats(int(mp['pid']), str(mp['name']))
            recent_wdl = self.divisions.get_recent_wdl(int(mp['pid']), limit=5)
            has_guest_val = str(mp.get('has_guest') or qmp.get('has_guestplayer') or 'NO').strip().upper()
            has_guest_flag = 'YES' if has_guest_val in ('YES', 'TRUE', '1') else 'NO'
            member_item: Dict[str, Any] = {
                'matching_order': idx + 1,
                'is_owner': 'YES' if idx == 0 else 'NO',
                'pid': int(mp['pid']),
                'pname': str(mp['name']),
                'host_addr': mp['host_addr'],
                'reflexive_addr': mp['reflexive_addr'],
                'relayed_addr': mp['relayed_addr'],
                'ntl_nat_type': int(mp.get('ntl_nat_type', 1)),
                'has_guestplayer': has_guest_flag,
                'xsession_info': make_default_xsession_info(),
                'xuid': 0,
                'xuid_one': '0',
                'psn_user_id': make_default_psn_user_id(mp['pid'], mp['name']),
                'npid': mp.get('npid') or make_default_npid(mp['name']),
                'rating': _to_int(qmp.get('rating'), int(div_stats['rating'])),
                'ml_team_name': str(qmp.get('ml_team_name', '')),
                'ml_base_team_id': _to_int(qmp.get('ml_base_team_id'), 0),
                'manner': str(qmp.get('manner') or div_stats['manner'] or 'A'),
                'region': str(qmp.get('region', 'REGION_NA')),
                'team_power_lv': str(qmp.get('team_power_lv', '3')),
                'league': str(qmp.get('league', '0')),
                'team_power': _to_int(qmp.get('team_power'), 1500),
                'xnaddr': make_default_xnaddr(),
                'division': str(qmp.get('division') or div_stats['division'] or 'D12'),
                'side': 'HOME' if idx == 0 else 'AWAY',
                'retry_num': 0,
                'base_team_id': _to_int(qmp.get('base_team_id'), 101),
                'team_name': str(qmp.get('team_name', 'FC BARCELONA')),
                'hometown_info': {'nation_id': 0, 'label': '', 'name': ''},
                'game_result_wdl': recent_wdl,
                'is_pes_league_mode': str(qmp.get('is_pes_league_mode', 'NO')),
            }
            if has_guest_flag == 'YES':
                member_item['guest_info'] = self._normalize_guest_info(mp.get('guest_info'), str(mp['name']))
            else:
                member_item['guest_info'] = {
                    'name': '',
                    'is_platform_guest': 'NO',
                    'guest_xuid': 0,
                    'guest_xuid_one': '0',
                    'guest_psn_user_id': make_default_psn_user_id(0, ''),
                }
            members.append(member_item)
        return {
            'msgid': 'CMD_WATCH_MATCHING',
            'rqid': rqid,
            'client': 'NETCLIENT',
            'result': 'NOERR',
            'player_num': len(members),
            'member': members,
            'matching_state': matching_state,
            'is_pes_league_mode': 'NO',
            'is_special_match': 'NO',
            'special_match_rate': 0,
            'ping': 0,
            'is_first_rookie_match': 'NO',
        }

    def pop_pending_pushes(self, client_ip: str) -> List[Dict[str, Any]]:
        with self.lock:
            return self.pending_pushes.pop(client_ip, [])

    def pop_all_pending_pushes(self) -> Dict[str, List[Dict[str, Any]]]:
        with self.lock:
            if not self.pending_pushes:
                return {}
            out = dict(self.pending_pushes)
            self.pending_pushes.clear()
            return out

    def _load_livedata_manifest(self) -> Optional[Dict[str, Any]]:
        if os.environ.get('PES_DISABLE_LIVEDATA', '').strip().lower() in ('1', 'true', 'yes'):
            return None
        base_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'data', 'livedata'))
        manifest_path = os.path.join(base_dir, 'manifest.json')
        if not os.path.isfile(manifest_path):
            return None
        try:
            with open(manifest_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            if not data.get('enabled'):
                return None
            fname = os.path.basename(str(data.get('filename') or ''))
            fpath = os.path.join(base_dir, fname)
            if not fname or not os.path.isfile(fpath):
                return None
            return {
                'version': str(data.get('version') or '1'),
                'filename': fname,
                'size': int(data.get('size') or os.path.getsize(fpath)),
                'md5': str(data.get('md5') or ''),
                'sha256': str(data.get('sha256') or ''),
            }
        except Exception:
            return None

    def _load_datapack_manifest(self) -> Optional[Dict[str, Any]]:
        if os.environ.get('PES_DISABLE_DATAPACK', '').strip().lower() in ('1', 'true', 'yes'):
            return None
        base_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'data', 'datapack'))
        manifest_path = os.path.join(base_dir, 'manifest.json')
        if not os.path.isfile(manifest_path):
            return None
        try:
            with open(manifest_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            if not data.get('enabled'):
                return None
            raw_files = data.get('files') or []
            files = []
            for entry in raw_files:
                fname = os.path.basename(str(entry.get('filename') or ''))
                fpath = os.path.join(base_dir, fname)
                if not fname or not os.path.isfile(fpath):
                    continue
                files.append({
                    'filename': fname,
                    'size': int(entry.get('size') or os.path.getsize(fpath)),
                    'md5': str(entry.get('md5') or ''),
                    'sha256': str(entry.get('sha256') or ''),
                    'dlc_version': str(entry.get('dlc_version') or '100'),
                    'required_program_version': int(entry.get('required_program_version') or 0),
                })
            if not files:
                return None
            return {
                'version': str(data.get('version') or '1.00'),
                'files': files,
            }
        except Exception:
            return None

    def _build_roomlist_item(self, rm: Dict[str, Any]) -> Dict[str, Any]:
        entry_map = rm.get('entry_map') or {}
        gamers = [
            {
                'game_no': idx,
                'pid': int(mpid),
                'is_room_owner': 'YES' if mpid == rm['owner_pid'] else 'NO',
                'side': str(entry_map.get(mpid, {}).get('side') or ('HOME' if idx == 0 else 'AWAY')),
                'enter_no': idx,
            }
            for idx, mpid in enumerate(rm['players'])
        ]
        item: Dict[str, Any] = {
            'room_id': int(rm['room_id']),
            'status': str(rm['status']),
            'name': str(rm['name']),
            'gamer_num': len(gamers),
            'gamer': gamers,
            'is_passwd': str(rm['is_passwd']),
            'max_players': int(rm['max_players']),
            'is_invite_limit': str(rm['is_invite_limit']),
            'owner_lang': str(rm['owner_lang']),
            'room_user_count': len(rm['players']),
            'is_anyplayers': str(rm['is_anyplayers']),
            'is_select_gk': str(rm['is_select_gk']),
            'auto_start_num': int(rm['auto_start_num']),
            'room_number': int(rm['room_number']),
            'gameenv': dict(rm['gameenv']),
        }
        if self._is_teamplay_room(rm):
            owner_pid = int(rm['owner_pid'])
            owner = self.pid_info.get(owner_pid)
            owner_name = str(owner['name']) if owner else str(rm.get('owner_name') or '')
            owner_npid = (owner.get('npid') if owner else None) or make_default_npid(owner_name)
            item['game_phase'] = str(rm.get('game_phase') or 'WAIT')
            item['vs_com'] = str(rm.get('vs_com') or 'NO')
            item['is_original_player'] = str(rm.get('is_original_player') or 'NO')
            item['game_rating_limit'] = str(rm.get('game_rating_limit') or 'NONE')
            item['owner_pname'] = {
                'name': owner_name,
                'npid': owner_npid,
                'xuid': 0,
                'xuid_one': 'NotImplement',
                'psn_user_id': make_default_psn_user_id(owner_pid, owner_name),
            }
        return item

    @staticmethod
    def _normalize_guest_info(raw_guest: Any, fallback_name: str = '') -> Dict[str, Any]:
        """Normalize incoming guest_info per /EBOOT.ELF CMD_SET_GUEST (0x015e1d58..0x015e21f8)."""
        g = raw_guest if isinstance(raw_guest, dict) else {}
        g_name = str(g.get('name') or (f'{fallback_name} (Guest)' if fallback_name else 'Guest')).strip()
        raw_psn = g.get('guest_psn_user_id') if isinstance(g.get('guest_psn_user_id'), dict) else {}
        g_psn = {
            'account_id': _to_int(raw_psn.get('account_id'), 0),
            'online_id': str(raw_psn.get('online_id') or g_name),
            'is_valid_cache': str(raw_psn.get('is_valid_cache') or 'NO'),
        }
        is_plat = str(g.get('is_platform_guest') or 'NO').strip().upper()
        return {
            'name': g_name,
            'is_platform_guest': 'YES' if is_plat in ('YES', 'TRUE', '1') else 'NO',
            'guest_xuid': _to_int(g.get('guest_xuid'), 0),
            'guest_xuid_one': str(g.get('guest_xuid_one') or 'NotImplement'),
            'guest_psn_user_id': g_psn,
        }

    def _build_block_match_item(self, rm: Dict[str, Any]) -> Dict[str, Any]:
        """Build CMD_REQWATCHL_BLOCK_MATCH_LIST entry verified at /EBOOT.ELF 0x015b93ec..0x015ba2b8."""
        entry_map = rm.get('entry_map') or {}
        teams_map = rm.get('teams') or {}
        players = list(rm.get('players') or [])
        home_pid = 0
        away_pid = 0
        for mpid in players:
            side = str((entry_map.get(mpid) or {}).get('side') or '').upper()
            if side == 'HOME' and home_pid == 0:
                home_pid = int(mpid)
            elif side == 'AWAY' and away_pid == 0:
                away_pid = int(mpid)
        if home_pid == 0 and players:
            home_pid = int(players[0])
        if away_pid == 0:
            for mpid in players:
                if int(mpid) != home_pid:
                    away_pid = int(mpid)
                    break

        def _side_entry(spid: int, score_key: str) -> Dict[str, Any]:
            pinfo = self.pid_info.get(int(spid)) or {} if spid else {}
            sname = str(pinfo.get('name') or '')
            tid = _to_int(teams_map.get(int(spid)), 101) if spid else 0
            s_obj = (rm.get('live_score') or {}).get(score_key)
            if isinstance(s_obj, dict):
                score_map = {
                    'score_1st': _to_int(s_obj.get('score_1st'), 0),
                    'score_2nd': _to_int(s_obj.get('score_2nd'), 0),
                    'score_ex1st': _to_int(s_obj.get('score_ex1st'), 0),
                    'score_ex2nd': _to_int(s_obj.get('score_ex2nd'), 0),
                    'score_pk': _to_int(s_obj.get('score_pk'), 0),
                }
            else:
                score_map = {
                    'score_1st': _to_int(s_obj, 0),
                    'score_2nd': 0,
                    'score_ex1st': 0,
                    'score_ex2nd': 0,
                    'score_pk': 0,
                }
            return {
                'name': sname,
                'pid': int(spid),
                'xuid': 0,
                'xuid_one': 'NotImplement',
                'psn_user_id': make_default_psn_user_id(int(spid), sname),
                'npid': (pinfo.get('npid') if pinfo else None) or make_default_npid(sname),
                'team_id': tid,
                'score': score_map,
            }

        return {
            'room_id': int(rm.get('room_id') or 0),
            'room_number': int(rm.get('room_number') or 0),
            'room_name': str(rm.get('name') or ''),
            'match_id': int(rm.get('match_id') or 0),
            'game_phase': str(rm.get('game_phase') or rm.get('status') or 'SETENV'),
            'home': _side_entry(home_pid, 'home'),
            'away': _side_entry(away_pid, 'away'),
        }

    def _push_block_match_list_unlocked(
        self,
        list_type: str,
        rm: Dict[str, Any],
        exclude_ips=(),
    ) -> None:
        item = self._build_block_match_item(rm)
        for p in self.pid_info.values():
            if not (p.get('watching_block_match_list') and p.get('ip') and p['ip'] not in exclude_ips):
                continue
            if not self._room_visible_to_player(rm, p):
                continue
            self.pending_pushes.setdefault(p['ip'], []).append({
                'msgid': 'CMD_REQWATCHL_BLOCK_MATCH_LIST',
                'rqid': int(p.get('block_match_watch_rqid', 1)),
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'list_type': str(list_type),
                'list_num': 1,
                'list_key_name': 'room_id',
                'list_data': [item],
            })

    def _build_roomplayer_item(self, mp: Dict[str, Any], idx: int, owner_pid: int, side: str = 'HOME') -> Dict[str, Any]:
        has_guest_str = 'YES' if str(mp.get('has_guest', 'NO')).strip().upper() in ('YES', 'TRUE', '1') else 'NO'
        item: Dict[str, Any] = {
            'host_addr': mp['host_addr'],
            'reflexive_addr': mp['reflexive_addr'],
            'relayed_addr': mp['relayed_addr'],
            'ntl_nat_type': int(mp.get('ntl_nat_type', 270532785)),
            'pid': int(mp['pid']),
            'room_player_id': int(mp['pid']),
            'room_entry_no': idx,
            'game_entry_no': idx,
            'name': str(mp['name']),
            'lang': str(mp.get('lang', 'US')),
            'is_owner': 'YES' if mp['pid'] == owner_pid else 'NO',
            'side': str(side or ('HOME' if idx == 0 else 'AWAY')),
            'xuid': 0,
            'xuid_one': 'NotImplement',
            'is_quality_bad': 'YES' if self.teamplay.is_player_quality_bad(int(mp['pid'])) else 'NO',
            'has_guest': has_guest_str,
            'psn_user_id': make_default_psn_user_id(mp['pid'], mp['name']),
            'xnaddr': make_default_xnaddr(),
            'npid': mp.get('npid') or make_default_npid(mp['name']),
        }
        # Only attach guest_info when a 2nd-controller guest is active so 2-player frames stay < 700B
        if has_guest_str == 'YES':
            item['guest_info'] = self._normalize_guest_info(mp.get('guest_info'), str(mp['name']))
        return item

    def _build_room_entries(self, rm: Optional[Dict[str, Any]], fallback_pid: int) -> List[Dict[str, Any]]:
        if not rm:
            return []
        pids = list(rm.get('players', []))
        # Only Quick Match auto-enters paired players. Both Friendly 1v1 and Team Play
        # (MOMLobbyCmdEntryGame @ 0x00c49988, RoomData::UpdateEntryPlayers @ 0x00bf00f0)
        # track explicit CMD_ENTRY_GAME readiness via entry_map; forcing Team Play players
        # into entrygame triggers premature MOMROOM_START_COUNTDOWN(reason=1) / CMD_SET_GAMEMEMBER.
        if rm.get('is_quickmatch'):
            return [
                {'pid': int(mpid), 'entryNum': idx, 'gameNum': 0}
                for idx, mpid in enumerate(pids)
            ]
        entry_map = rm.get('entry_map', {})
        entries = []
        for mpid in pids:
            st = entry_map.get(mpid, {})
            if str(st.get('entry', 'FALSE')).upper() == 'TRUE':
                entries.append({
                    'pid': int(mpid),
                    'entryNum': len(entries),
                    'gameNum': 0,
                })
        return entries

    def _push_roomlist_watch_unlocked(
        self,
        list_type: str,
        item: Dict[str, Any],
        exclude_ips=(),
        room: Optional[Dict[str, Any]] = None,
    ) -> None:
        for p in self.pid_info.values():
            if not (p.get('watching_roomlist') and p.get('ip') and p['ip'] not in exclude_ips):
                continue
            if room is not None and not self._room_visible_to_player(room, p):
                continue
            self.pending_pushes.setdefault(p['ip'], []).append({
                'msgid': 'CMD_REQWATCHL_ROOMLIST',
                'rqid': int(p.get('roomlist_watch_rqid', 1)),
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'list_type': list_type,
                'list_num': 1,
                'list_key_name': 'room_id',
                'list_data': [item],
            })

    def resolve_ip_for_client(self, client_ip: str = '') -> str:
        if self.public_ip:
            return select_advertise_ip(client_ip, public_ip=self.public_ip, local_ip=self.local_ip)
        return self.lan_ip

    def _http_base(self, client_ip: str = '') -> str:
        host_ip = self.resolve_ip_for_client(client_ip)
        if self.http_port == 80:
            return f"http://{host_ip}"
        return f"http://{host_ip}:{self.http_port}"

    def _get_or_assign_player(self, client_ip: str, hint_name: Optional[str] = None) -> Dict[str, Any]:
        with self.lock:
            clean_hint = (hint_name or '').strip()
            is_real_psn = bool(clean_hint) and not clean_hint.upper().startswith('G442_PS3_')
            try:
                last_octet = int(client_ip.strip().split('.')[-1])
            except (ValueError, IndexError):
                last_octet = len(self.ip_to_pid) + 1
            ip_default_pid = 10000 + last_octet

            preserved_temp: Optional[Dict[str, Any]] = None
            if is_real_psn:
                prev_ip_pid = self.ip_to_pid.get(client_ip)
                preferred = prev_ip_pid if prev_ip_pid is not None else ip_default_pid
                pid = self.profiles.resolve_or_bind_pid(clean_hint, preferred_pid=preferred, client_ip=client_ip)
                if prev_ip_pid is not None and prev_ip_pid != pid:
                    old_temp = self.pid_info.get(prev_ip_pid)
                    if old_temp is not None:
                        if str(old_temp.get('name', '')).upper().startswith('G442_PS3_'):
                            preserved_temp = old_temp
                            other_ips = [ip for ip, p in self.ip_to_pid.items() if ip != client_ip and p == prev_ip_pid]
                            if not other_ips:
                                self.pid_info.pop(prev_ip_pid, None)
                old_bound = self.pid_info.get(pid)
                if old_bound is not None and old_bound.get('ip') and old_bound.get('ip') != client_ip:
                    old_ip = str(old_bound['ip'])
                    if self.ip_to_pid.get(old_ip) == pid:
                        self.ip_to_pid.pop(old_ip, None)
                self.ip_to_pid[client_ip] = pid
            elif client_ip in self.ip_to_pid:
                pid = self.ip_to_pid[client_ip]
            else:
                # Deterministic per-PS3 LAN PID (e.g. 192.168.1.106 -> 10106) before PSN ID login
                pid = ip_default_pid
                while pid in self.pid_info and self.pid_info[pid]['ip'] != client_ip:
                    pid += 1000
                self.ip_to_pid[client_ip] = pid

            default_name = clean_hint or f"G442_PS3_{pid % 1000:03d}"
            acct_key = f"ps3_{pid}"
            prof = self.profiles.get_profile(acct_key)
            if not prof:
                prof = self.profiles.upsert_profile(account_name=acct_key, display_name=default_name)
            elif clean_hint and clean_hint != prof.get('display_name'):
                prof = self.profiles.upsert_profile(
                    account_name=acct_key,
                    display_name=clean_hint,
                    preferred_team=prof.get('preferred_team', ''),
                    formation=prof.get('formation', '4-4-2'),
                    lineup=prof.get('lineup', {}),
                )

            init_port = int(preserved_temp.get('udp_port', 5730)) if preserved_temp else 5730
            init_host_addr = (
                dict(preserved_temp['host_addr'])
                if preserved_temp and isinstance(preserved_temp.get('host_addr'), dict)
                else make_addr_dict(client_ip, init_port)
            )
            init_refl_addr = (
                dict(preserved_temp['reflexive_addr'])
                if preserved_temp and isinstance(preserved_temp.get('reflexive_addr'), dict)
                else make_addr_dict(client_ip, init_port)
            )
            init_lang = str(preserved_temp.get('lang', 'US')) if preserved_temp else 'US'

            pinfo = self.pid_info.setdefault(pid, {
                'pid': pid,
                'account_id': str(pid),
                'name': prof.get('display_name') or default_name,
                'ip': client_ip,
                'udp_port': init_port,
                'host_addr': init_host_addr,
                'reflexive_addr': init_refl_addr,
                'relayed_addr': make_empty_addr_dict(),
                'ntl_nat_type': 270532785,
                'lang': init_lang,
                'lobby_id': 1,
                'room_id': 0,
                'watching_roomlist': False,
                'watching_block_match_list': False,
                'block_match_watch_rqid': 1,
                'has_guest': 'NO',
                'guest_info': None,
                'roomlist_watch_rqid': 1,
                'roomplayerlist_watch_rqid': 1,
                'watch_matching_rqid': None,
                'qm_profile': {},
                'qm_filters': {},
                'achievements': [0] * 16,
                'gameplan_data': '',
                'gameplan_data_size': 0,
                'qm_options': self.quickmatch.get_options(pid),
            })
            if pinfo.get('ip') != client_ip:
                pinfo['ip'] = client_ip
                pinfo['host_addr'] = make_addr_dict(client_ip, int(pinfo.get('udp_port', 5730)))
                pinfo['reflexive_addr'] = make_addr_dict(client_ip, int(pinfo.get('udp_port', 5730)))
            if clean_hint:
                pinfo['name'] = clean_hint
            return pinfo

    def build_url_list(self, client_ip: str = '') -> List[Dict[str, str]]:
        # Includes RANK/DIVISION_RANK HTTP WebAPI endpoints (verified in /EBOOT.ELF
        # 0x0161906c..0x01627854 & teamplay_komunitas_backend.pcap). Compressed frame < 1024B.
        base = self._http_base(client_ip)
        return [
            {'type': 'EULA_PES', 'url': f'{base}/VT088-U1/eula/eula_pes.txt'},
            {'type': 'EULA_MYCLUB', 'url': f'{base}/VT088-U1/eula/eula_myclub.txt'},
            {'type': 'EULA_KONAMIID', 'url': f'{base}/VT088-U1/eula/eula_konamiid.txt'},
            {'type': 'HTTP_TEST', 'url': f'{base}/VT088-U1/http_test'},
            {'type': 'WEB_API', 'url': f'{base}/VT088-U1/webapi/'},
            {'type': 'AVATAR', 'url': f'{base}/VT088-U1/webapi/'},
            {'type': 'FLOW', 'url': f'{base}/VT088-U1/flow/'},
            {'type': 'LIVE_UPDATE', 'url': f'{base}/VT088-U1/liveupdate/'},
            {'type': 'TOPMENU', 'url': f'{base}/VT088-U1/topmenu/'},
            {'type': 'TOPINFO', 'url': f'{base}/VT088-U1/info/info_us.txt'},
            {'type': 'KONAMIID', 'url': f'{base}/konamiid/api/'},
            {'type': 'ADFILE', 'url': f'{base}/VT088-U1/ad/'},
            {'type': 'RANK', 'url': f'{base}/VT088-U1/webapi/'},
            {'type': 'RANK_BYID', 'url': f'{base}/VT088-U1/webapi/'},
            {'type': 'DIVISION_RANK', 'url': f'{base}/VT088-U1/webapi/'},
            {'type': 'DIVISION_RANK_BYID', 'url': f'{base}/VT088-U1/webapi/'},
        ]

    def handle_rpc(self, rpc: Dict[str, Any], client_ip: str = '127.0.0.1') -> Dict[str, Any]:
        msgid = str(rpc.get('msgid', ''))
        rqid = _to_int(rpc.get('rqid'), 1)
        now = int(time.time())

        hint_name = None
        if isinstance(rpc.get('name'), str) and rpc['name'].strip() and msgid in ('CMD_CREATE_PLAYER', 'CMD_SET_CURRENTPLAYER'):
            hint_name = rpc['name'].strip()
        # Identity is ALWAYS derived from the TCP source IP (one rental PS3 = one pid).
        # A 'pid' field inside a request may refer to the opponent (e.g. CMD_GET_IPANDPORT_NTL),
        # so it must never switch the caller's identity.
        player = self._get_or_assign_player(client_ip, hint_name=hint_name)

        # Enforce 12-hour free trial / paid subscription & auto-kick on session and heartbeat commands
        enforced_cmds = (
            'CMD_SET_CURRENTPLAYER',
            'CMD_CREATE_ROOM',
            'CMD_CREATEJOIN_ROOM',
            'CMD_JOIN_ROOM_NTL',
            'CMD_START_MATCHING',
            'CMD_SEND_HEARTBEAT',
            'CMD_SEND_ALIVE',
        )
        if hint_name or msgid in enforced_cmds:
            sub_access = self.subscriptions.check_or_start_access(player.get('name'), client_ip=client_ip)
            if msgid in enforced_cmds and not sub_access['allowed']:
                self.evict_player_session(client_ip)
                return {
                    'msgid': msgid,
                    'rqid': rqid,
                    'client': str(rpc.get('client') or 'NETCLIENT'),
                    'result': 'ERR_AUTH',
                    '_force_disconnect': True,
                    '_kick_reason': f"{sub_access['psn_id']} ({sub_access['effective_status']})",
                }

        # ------------------------------------------------------------------
        # 1. GATE & BOOTSTRAP COMMANDS
        # ------------------------------------------------------------------
        if msgid == 'CMD_GET_SVRLIST':
            # EBOOT.ELF @ va=0x02600a00..0x02600a14 defines 3 PS3 server roles: GATE, ACCOUNT, MENU.
            # OnlineLoginTaskConnectAccount (@ va=0x00b49054) increments retry_idx and aborts with QIMJ174
            # if retry_idx >= account_count (e.g. if OnlineSystemClient is still finishing GATE disconnect
            # for 1-2 frames). Providing 3 ACCOUNT entries (<=5 max) gives it clean retry headroom.
            adv_ip = self.resolve_ip_for_client(client_ip)
            svrlist = [
                {
                    'svrtype': 'GATE',
                    'svraddr': adv_ip,
                    'svrport': self.gate_port,
                    'player_num': len(self.pid_info),
                    'max_player_num': 100,
                    'svrgid': 1,
                },
                {
                    'svrtype': 'ACCOUNT',
                    'svraddr': adv_ip,
                    'svrport': self.gate_port,
                    'player_num': len(self.pid_info),
                    'max_player_num': 100,
                    'svrgid': 2,
                },
                {
                    'svrtype': 'ACCOUNT',
                    'svraddr': adv_ip,
                    'svrport': self.gate_port,
                    'player_num': len(self.pid_info),
                    'max_player_num': 100,
                    'svrgid': 3,
                },
                {
                    'svrtype': 'ACCOUNT',
                    'svraddr': adv_ip,
                    'svrport': self.gate_port,
                    'player_num': len(self.pid_info),
                    'max_player_num': 100,
                    'svrgid': 4,
                },
                {
                    'svrtype': 'MENU',
                    'svraddr': adv_ip,
                    'svrport': self.gate_port,
                    'player_num': len(self.pid_info),
                    'max_player_num': 100,
                    'svrgid': 5,
                },
                {
                    'svrtype': 'MENU',
                    'svraddr': adv_ip,
                    'svrport': self.gate_port,
                    'player_num': len(self.pid_info),
                    'max_player_num': 100,
                    'svrgid': 6,
                },
            ]
            return {
                'msgid': 'CMD_GET_SVRLIST',
                'rqid': rqid,
                'result': 'NOERR',
                'server_num': len(svrlist),
                'svrlist': svrlist,
            }

        if msgid in ('CMD_GET_URLLIST', 'CMD_GET_TRIAL_URLLIST'):
            # Verified @ va=0x015a1c24 & 0x00b7f000: requires url_num (int) + ulist ([{'type': str, 'url': str}])
            ulist = self.build_url_list(client_ip)
            return {
                'msgid': msgid,
                'rqid': rqid,
                'result': 'NOERR',
                'url_num': len(ulist),
                'ulist': ulist,
            }

        if msgid == 'CMD_GET_SVRVERSION':
            # Verified @ va=0x0159f95c & 0x00b7d5b0: ALL 6 version fields MUST be strings!
            # 'version' is checked against "1.00" (@ va=0x00b7d948).
            ld_manifest = self._load_livedata_manifest()
            ld_ver = ld_manifest['version'] if ld_manifest else str(rpc.get('livedata_version') or '0')
            dp_manifest = self._load_datapack_manifest()
            dp_ver = dp_manifest['version'] if dp_manifest else str(rpc.get('dlc_version') or '0.00')
            return {
                'msgid': 'CMD_GET_SVRVERSION',
                'rqid': rqid,
                'result': 'NOERR',
                'version': '1.00',
                'patch_version': str(rpc.get('patch_version') or '1.05.02'),
                'dlc_version': dp_ver,
                'livedata_version': ld_ver,
                'eula_version': '0.00',
                'eula_myclub_version': '0.00',
            }

        if msgid == 'CMD_GET_DLC_FILELIST':
            # Verified @ va=0x0161ca00 (JsonCpp over FLOW HTTP): dlcfile_list_count + dlcfile_list
            # Each item: name, size (int), url, hash (32-hex MD5 or 64-hex SHA256), dlc_version (numeric str), required_program_version (int)
            file_type = str(rpc.get('file_type') or 'LIVEDATA').upper()
            if file_type == 'LIVEDATA':
                ld_manifest = self._load_livedata_manifest()
                if ld_manifest:
                    base = self._http_base(client_ip)
                    item = {
                        'name': ld_manifest['filename'],
                        'size': int(ld_manifest['size']),
                        'url': f"{base}/VT088-U1/livedata/{ld_manifest['filename']}",
                        'hash': ld_manifest['md5'] or ld_manifest['sha256'],
                        'dlc_version': ld_manifest['version'],
                        'required_program_version': 0,
                    }
                    return {
                        'msgid': 'CMD_GET_DLC_FILELIST',
                        'rqid': rqid,
                        'result': 'NOERR',
                        'dlcfile_list_count': 1,
                        'dlcfile_list': [item],
                    }
            elif file_type == 'CPK':
                dp_manifest = self._load_datapack_manifest()
                if dp_manifest:
                    base = self._http_base(client_ip)
                    items = [
                        {
                            'name': entry['filename'],
                            'size': int(entry['size']),
                            'url': f"{base}/VT088-U1/datapack/{entry['filename']}",
                            'hash': entry['md5'] or entry['sha256'],
                            'dlc_version': entry['dlc_version'],
                            'required_program_version': int(entry['required_program_version']),
                        }
                        for entry in dp_manifest['files']
                    ]
                    return {
                        'msgid': 'CMD_GET_DLC_FILELIST',
                        'rqid': rqid,
                        'result': 'NOERR',
                        'dlcfile_list_count': len(items),
                        'dlcfile_list': items,
                    }
            return {
                'msgid': 'CMD_GET_DLC_FILELIST',
                'rqid': rqid,
                'result': 'NOERR',
                'dlcfile_list_count': 0,
                'dlcfile_list': [],
            }

        if msgid == 'CMD_GET_SVRTIME':
            return {
                'msgid': 'CMD_GET_SVRTIME',
                'rqid': rqid,
                'result': 'NOERR',
                'date': now,
            }

        if msgid in ('CMD_GET_GLOBALINFOTITLELIST', 'CMD_GET_PRIVATEINFOTITLELIST'):
            # Verified @ va=0x01541248 & 0x01595e5c:
            # Konami's EBOOT.ELF spells "annnounce_info_list_num" with THREE 'n's!
            return {
                'msgid': msgid,
                'rqid': rqid,
                'result': 'NOERR',
                'announce_info_list': [],
                'annnounce_info_list_num': 0,
            }

        if msgid == 'CMD_GET_INFOBODY':
            return {
                'msgid': 'CMD_GET_INFOBODY',
                'rqid': rqid,
                'result': 'NOERR',
                'announce_info': 'PES PS3 INDONESIA - Local LAN Online Server Active.',
                'announce_basic_info': {
                    'announce_type': 'INFO',
                    'title': 'PES PS3 INDONESIA',
                    'announce_id': 1,
                    'date': now,
                },
            }

        if msgid == 'CMD_DISCONNECT':
            with self.lock:
                player['watching_block_match_list'] = False
                self._cleanup_quickmatch_unlocked(player['pid'], unpair_opponent=True)
            return {
                'msgid': 'CMD_DISCONNECT',
                'rqid': rqid,
                'result': 'NOERR',
            }

        # ------------------------------------------------------------------
        # 2. ACCOUNT, AUTHENTICATION & ONLINE MENU LOGIN
        # ------------------------------------------------------------------
        if msgid == 'CMD_GET_SERVER_ENV':
            # Matched to working community server (komunitas_live.pcap 584B at login;
            # trafikomunitas.pcap 296B zlib-compressed with PESSERVERKEY2018 inside Friendly Match rooms;
            # quickmatch_komunitas.pcap uses standard proto_opt without KeyExchangeEncryptionKey in Quick Match).
            in_session = bool(player.get('room_id')) or self._is_teamplay_session(player)
            if in_session:
                proto_opt = (
                    '{"CS":{"Domain":{"KeyExchangeEncryptionKey":[80,69,83,83,69,82,86,69,82,75,69,89,50,48,49,56]},"OnlineSystem":{"VoiceChatEnable":true}},'
                    '"P2P":{"Domain":{"KeyExchangeEncryptionKey":[80,69,83,83,69,82,86,69,82,75,69,89,50,48,49,56]},"OnlineSystem":{"VoiceChatEnable":true}},'
                    '"CS_HIGH_LEVEL":{"Domain":{"KeyExchangeEncryptionKey":[80,69,83,83,69,82,86,69,82,75,69,89,50,48,49,56]},"OnlineSystem":{"VoiceChatEnable":true}},'
                    '"P2P_HIGH_LEVEL":{"Domain":{"KeyExchangeEncryptionKey":[80,69,83,83,69,82,86,69,82,75,69,89,50,48,49,56]},"OnlineSystem":{"VoiceChatEnable":true}},'
                    '"CS_LOW_LEVEL":{"Domain":{"KeyExchangeEncryptionKey":[80,69,83,83,69,82,86,69,82,75,69,89,50,48,49,56]},"OnlineSystem":{"VoiceChatEnable":true}},'
                    '"P2P_LOW_LEVEL":{"Domain":{"KeyExchangeEncryptionKey":[80,69,83,83,69,82,86,69,82,75,69,89,50,48,49,56]},"OnlineSystem":{"VoiceChatEnable":true}},'
                    '"CS_GIVE_UP_QUICKLY_LEVEL":{"Domain":{"KeyExchangeEncryptionKey":[80,69,83,83,69,82,86,69,82,75,69,89,50,48,49,56]},"OnlineSystem":{"VoiceChatEnable":true}},'
                    '"P2P_GIVE_UP_QUICKLY_LEVEL":{"Domain":{"KeyExchangeEncryptionKey":[80,69,83,83,69,82,86,69,82,75,69,89,50,48,49,56]},"OnlineSystem":{"VoiceChatEnable":true}}}'
                )
            else:
                proto_opt = '{"CS":{"OnlineSystem":{"VoiceChatEnable":true}},"P2P":{"OnlineSystem":{"VoiceChatEnable":true}},"CS_HIGH_LEVEL":{"OnlineSystem":{"VoiceChatEnable":true}},"P2P_HIGH_LEVEL":{"OnlineSystem":{"VoiceChatEnable":true}},"CS_LOW_LEVEL":{"OnlineSystem":{"VoiceChatEnable":true}},"P2P_LOW_LEVEL":{"OnlineSystem":{"VoiceChatEnable":true}},"CS_GIVE_UP_QUICKLY_LEVEL":{"OnlineSystem":{"VoiceChatEnable":true}},"P2P_GIVE_UP_QUICKLY_LEVEL":{"OnlineSystem":{"VoiceChatEnable":true}}}'
            return {
                'msgid': 'CMD_GET_SERVER_ENV',
                'rqid': rqid,
                'client': str(rpc.get('client') or 'NotImplement'),
                'result': 'NOERR',
                'proto_opt': proto_opt,
                'teamlobby_game_rating_border_normal': TEAMLOBBY_GAME_RATING_BORDER_NORMAL,
                'teamlobby_game_rating_border_hard': TEAMLOBBY_GAME_RATING_BORDER_HARD,
            }

        if msgid == 'CMD_GET_MAINTENANCE_INFO':
            # Verified @ va=0x01547b50
            return {
                'msgid': 'CMD_GET_MAINTENANCE_INFO',
                'rqid': rqid,
                'result': 'NOERR',
                'maintenance_warn': 'NO',
                'maintenance_time': 0,
            }

        if msgid == 'CMD_GET_URGENT_ANNOUNCEMENT':
            # Verified @ va=0x015a0b4c — show in-game TV notification if PSN subscription/trial expired
            sub_access = self.subscriptions.check_or_start_access(player.get('name'), client_ip=client_ip)
            if not sub_access['allowed']:
                return {
                    'msgid': 'CMD_GET_URGENT_ANNOUNCEMENT',
                    'rqid': rqid,
                    'result': 'NOERR',
                    'is_announcement': 'YES',
                    'announcement_data': {
                        'online_mode': 'ALL',
                        'announcement_type': 'URGENT',
                        'announcement_id': 1,
                        'read_check': 'NO',
                        'title': 'Masa Aktif Server Habis',
                        'body': f"ID PSN: {sub_access['psn_id']} ({sub_access['remaining_label']}). {sub_access['admin_contact']}",
                    },
                }
            return {
                'msgid': 'CMD_GET_URGENT_ANNOUNCEMENT',
                'rqid': rqid,
                'result': 'NOERR',
                'is_announcement': 'NO',
                'announcement_data': {
                    'online_mode': 'ALL',
                    'announcement_type': 'NONE',
                    'announcement_id': 0,
                    'read_check': 'NO',
                    'title': '',
                    'body': '',
                },
            }

        if msgid == 'CMD_GET_CHALLENGECODE':
            # Verified @ va=0x0151eb0c: Base64-encoded challenge string
            chal = base64.b64encode(b'G442PES2018CHAL!').decode('ascii')
            return {
                'msgid': 'CMD_GET_CHALLENGECODE',
                'rqid': rqid,
                'result': 'NOERR',
                'challenge_code': chal,
            }

        if msgid == 'CMD_AUTH_NPTICKET':
            # Verified @ va=0x01507e9c: account_id MUST be str
            return {
                'msgid': 'CMD_AUTH_NPTICKET',
                'rqid': rqid,
                'result': 'NOERR',
                'account_id': str(player['account_id']),
            }

        if msgid == 'CMD_GET_IS_KONAMIID_REGISTRATION_AGE':
            return {
                'msgid': 'CMD_GET_IS_KONAMIID_REGISTRATION_AGE',
                'rqid': rqid,
                'result': 'NOERR',
                'is_registration': 'YES',
                'is_eula_agreement': 'YES',
            }

        if msgid == 'CMD_GET_KONAMIID_FUNCTIONAL_BLOCKADE':
            sub_access = self.subscriptions.check_or_start_access(player.get('name'), client_ip=client_ip)
            return {
                'msgid': 'CMD_GET_KONAMIID_FUNCTIONAL_BLOCKADE',
                'rqid': rqid,
                'result': 'NOERR',
                'is_blocked': 'NO' if sub_access['allowed'] else 'YES',
            }

        if msgid == 'CMD_GET_PLAYERLIST':
            # Matched to working community server (komunitas_room.pcap, 208B):
            # player_data is a single map (not a list) and division is an int (1..12).
            dstats = self.divisions.get_player_stats(int(player['pid']), str(player['name']))
            pdata = {
                'pid': int(player['pid']),
                'date': now,
                'match_num': int(dstats['match_num']),
                'point': int(dstats['season_points']),
                'division': division_to_int(dstats['division']),
                'name': str(player['name']),
                'rating': int(dstats['rating']),
            }
            return {
                'msgid': 'CMD_GET_PLAYERLIST',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'player_count': 1,
                'player_data': pdata,
            }

        if msgid == 'CMD_SET_CURRENTPLAYER':
            # Verified @ va=0x015d76ec & 0x00b92f04:
            # Setting key_size=0 and key='' keeps the static 56-byte Blowfish session cipher active!
            if isinstance(rpc.get('lang'), str):
                player['lang'] = rpc['lang']
            extracted_npid = _extract_npid_dict(rpc.get('npid'), player['name'])
            if extracted_npid:
                player['npid'] = extracted_npid
            return {
                'msgid': 'CMD_SET_CURRENTPLAYER',
                'rqid': rqid,
                'result': 'NOERR',
                'useable_team_size': 0,
                'useable_team_id': [],
                'mailcount': 0,
                'newmail': 'NO',
                'chat_probi': 'NO',
                'camera_probi': 'NO',
                'voice_probi': 'NO',
                'band_probi': 'NO',
                'green_ping': 100,
                'green_band': 512,
                'green_loss': 2,
                'yellow_ping': 250,
                'yellow_band': 256,
                'yellow_loss': 5,
                'red_ping': 500,
                'red_band': 128,
                'red_loss': 10,
                'green_delay': 0,
                'yellow_delay': 1,
                'red_delay': 2,
                'p2ptimeout': 30,
                'lossframe_match': 300,
                'invite_num': 0,
                'check_lobbygame_ping_diff': 500,
                'check_game_ping_max': 1000,
                'delay_frame_2players': 0,
                'delay_frame_4players': 1,
                'max_input_delay_frames': 3,
                'key': '',
                'key_size': 0,
            }

        if msgid == 'CMD_GET_MANNER_WARN':
            # Verified in /EBOOT.ELF 0x015485b8 & OnRecv 0x00b724fc..0x00b728c0:
            # warn_kind enum values: NONE, DOWN_B, A_TO_B, DOWN_C, STILL_C
            warn_kind = self.core_accounts.consume_manner_warn(int(player['pid']))
            return {
                'msgid': 'CMD_GET_MANNER_WARN',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'warn_kind': warn_kind,
            }

        if msgid == 'CMD_SEND_ABNORMALEND':
            # Verified in /EBOOT.ELF req=0x015c243c resp=0x015c2c24 (.rodata 0x022fba04..0x022fbd60)
            mstate = self.core_accounts.record_abnormal_end(int(player['pid']), rpc)
            self.divisions.set_player_manner(int(player['pid']), mstate['manner_grade'], name=str(player['name']))
            return {
                'msgid': 'CMD_SEND_ABNORMALEND',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_CHECK_CHEAT':
            # Verified in /EBOOT.ELF req=0x0150c0a0 resp=0x0150c808 (.rodata 0x022f160c..0x022f16c8)
            res = self.core_accounts.record_cheat_check(
                int(player['pid']),
                dlc_version=str(rpc.get('dlc_version') or ''),
                dlc_type=str(rpc.get('dlc_type') or ''),
                param_check_sum=str(rpc.get('param_check_sum') or ''),
                entry_check_sum=str(rpc.get('entry_check_sum') or ''),
            )
            return {
                'msgid': 'CMD_CHECK_CHEAT',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': res,
            }

        if msgid == 'CMD_SET_AVATAR':
            # Verified in /EBOOT.ELF req=0x015d4934 resp=0x015d5034 (.rodata 0x022fc85c..0x022fc8b8)
            self.core_accounts.set_avatar(
                int(player['pid']),
                avatar_data_size=_to_int(rpc.get('avatar_data_size'), 0),
                avatar_data=rpc.get('avatar_data', ''),
                avatar_md5=str(rpc.get('avatar_md5') or ''),
            )
            return {
                'msgid': 'CMD_SET_AVATAR',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_GET_AVATAR':
            # Table-only in PS3 /EBOOT.ELF (0x02280f6c); forward-compatible NCL fallback sharing SQLite store
            target_pid = _to_int(rpc.get('pid'), 0) or int(player['pid'])
            av = self.core_accounts.get_avatar(target_pid)
            return {
                'msgid': 'CMD_GET_AVATAR',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'avatar_data_size': int(av['avatar_data_size']),
                'avatar_data': str(av['avatar_data']),
                'avatar_md5': str(av['avatar_md5']),
            }

        if msgid == 'CMD_LOCK_FOLLOW_USER':
            # Forward-compatible SQLite handler (0 callers in PS3 /EBOOT.ELF .text)
            raw_lock = rpc.get('is_lock', rpc.get('is_locked', 'YES'))
            is_locked = str(raw_lock).strip().upper() in ('YES', 'TRUE', '1') or raw_lock is True or raw_lock == 1
            self.core_accounts.set_follow_lock(int(player['pid']), is_locked)
            return {
                'msgid': 'CMD_LOCK_FOLLOW_USER',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_FOLLOW_USER':
            # Forward-compatible SQLite handler (0 callers in PS3 /EBOOT.ELF .text; ERR_FOLLOW_USER_LOCKED @ 0x0227d9c0)
            target_pid = _to_int(rpc.get('follow_pid') or rpc.get('target_pid') or rpc.get('pid'), 0)
            raw_follow = rpc.get('is_follow', 'YES')
            is_follow = str(raw_follow).strip().upper() in ('YES', 'TRUE', '1') or raw_follow is True or raw_follow == 1
            target_peer = self.pid_info.get(target_pid)
            target_name = str(target_peer['name']) if target_peer else ''
            res = self.core_accounts.follow_user(
                int(player['pid']),
                target_pid,
                is_follow=is_follow,
                target_name=target_name,
            )
            return {
                'msgid': 'CMD_FOLLOW_USER',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': res,
            }

        if msgid == 'CMD_GET_FOLLOW_LIST':
            # Forward-compatible SQLite handler (0 callers in PS3 /EBOOT.ELF .text)
            raw_follows = self.core_accounts.get_follow_list(int(player['pid']))
            follow_list = []
            for entry in raw_follows:
                fpid = int(entry['pid'])
                peer = self.pid_info.get(fpid)
                fname = str(peer['name']) if peer else (entry['name'] or f'PS3_{fpid}')
                follow_list.append({
                    'pid': fpid,
                    'npid': (peer.get('npid') if peer else None) or make_default_npid(fname),
                    'xuid': 0,
                    'xuid_one': 'NotImplement',
                    'psn_user_id': make_default_psn_user_id(fpid, fname),
                    'pname': fname,
                })
            return {
                'msgid': 'CMD_GET_FOLLOW_LIST',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'follow_list': follow_list,
                'follow_list_num': len(follow_list),
            }

        if msgid == 'CMD_GET_ONLINE_AD_FILE':
            return {
                'msgid': 'CMD_GET_ONLINE_AD_FILE',
                'rqid': rqid,
                'result': 'NOERR',
                'ad_banner_file_name': '',
                'ad_signage_file_name': '',
            }

        if msgid == 'CMD_SET_MATCHREJECTPID':
            rej_pid = _to_int(rpc.get('reject_pid'), 0)
            is_rej = str(rpc.get('is_reject', 'YES')).strip().upper() in ('YES', 'TRUE', '1')
            rej_peer = self.pid_info.get(rej_pid)
            rej_name = str(rej_peer['name']) if rej_peer else ''
            self.divisions.set_match_reject(int(player['pid']), rej_pid, is_rej, reject_name=rej_name)
            return {
                'msgid': 'CMD_SET_MATCHREJECTPID',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_GET_MATCHREJECTLIST':
            # Verified in /EBOOT.ELF 0x0154bc5c: reject_list entries carry pid, npid, xuid, xuid_one, psn_user_id, pname
            raw_rej = self.divisions.get_match_reject_list(int(player['pid']))
            reject_list = []
            for entry in raw_rej:
                rpid = int(entry['pid'])
                peer = self.pid_info.get(rpid)
                rname = str(peer['name']) if peer else (entry['name'] or f'PS3_{rpid}')
                reject_list.append({
                    'pid': rpid,
                    'npid': (peer.get('npid') if peer else None) or make_default_npid(rname),
                    'xuid': 0,
                    'xuid_one': 'NotImplement',
                    'psn_user_id': make_default_psn_user_id(rpid, rname),
                    'pname': rname,
                })
            return {
                'msgid': 'CMD_GET_MATCHREJECTLIST',
                'rqid': rqid,
                'result': 'NOERR',
                'reject_list': reject_list,
                'reject_list_num': len(reject_list),
            }

        if msgid == 'CMD_GET_OFTEN_USED_TEAM_LIST':
            # Verified in /EBOOT.ELF: factory=0x02271270, .rodata=0x022f86b4, .text=0x01581500
            target_pid = _to_int(rpc.get('pid'), 0) or int(player['pid'])
            often = self.divisions.get_often_used_team_list(target_pid, limit=10)
            return {
                'msgid': 'CMD_GET_OFTEN_USED_TEAM_LIST',
                'rqid': rqid,
                'result': 'NOERR',
                'used_team_id_list': list(often['used_team_id_list']),
                'used_team_id_list_num': int(often['used_team_id_list_num']),
                'last_used_team_id': int(often['last_used_team_id']),
            }

        if msgid == 'CMD_GET_HEROSTATS':
            # Verified in /EBOOT.ELF: factory=0x02270ae4, .rodata=0x022f4418..0x022f457f
            target_pid = _to_int(rpc.get('pid'), 0) or int(player['pid'])
            target_name = str(self.pid_info.get(target_pid, player).get('name') or player['name'])
            qm_hist = self.quickmatch.get_quickmatch_history(target_pid, limit=100)
            ex_matches = len(qm_hist)
            ex_wins = 0
            ex_losses = 0
            ex_goals = 0
            ex_lost = 0
            for qh in qm_hist:
                hs_q, aw_q = int(qh['home_score']), int(qh['away_score'])
                if int(qh['home_pid']) == target_pid:
                    my_g, opp_g = hs_q, aw_q
                else:
                    my_g, opp_g = aw_q, hs_q
                ex_goals += my_g
                ex_lost += opp_g
                if my_g > opp_g:
                    ex_wins += 1
                elif my_g < opp_g:
                    ex_losses += 1
            hs_data = self.divisions.get_herostats(
                target_pid,
                name=target_name,
                extra_matches=ex_matches,
                extra_wins=ex_wins,
                extra_losses=ex_losses,
                extra_goals=ex_goals,
                extra_lost_goals=ex_lost,
            )
            return {
                'msgid': 'CMD_GET_HEROSTATS',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                **hs_data,
            }

        if msgid == 'CMD_SET_TRACKRECORD':
            # Verified in /EBOOT.ELF: cmd-table 0x022829e8 (w2=0xffffffff, uncompiled).
            # Forward-compatible SQLite persistence.
            self.divisions.set_track_record(int(player['pid']), rpc)
            return {
                'msgid': 'CMD_SET_TRACKRECORD',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_GET_GP_ACHIEVEMENT':
            # Verified in /EBOOT.ELF 0x01542010 (.rodata 0x022f43a0..0x022f43f8, 0x022f1388)
            gp_data = self.core_accounts.get_gp_achievement(int(player['pid']))
            player['achievements'] = list(gp_data['all_achievement_bit_array'])
            return {
                'msgid': 'CMD_GET_GP_ACHIEVEMENT',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'all_gp': int(gp_data['all_gp']),
                'all_achievement_bit_array': list(gp_data['all_achievement_bit_array']),
                'pes_point': int(gp_data['pes_point']),
            }

        if msgid == 'CMD_SET_GP_ACHIEVEMENT':
            # Verified in /EBOOT.ELF 0x015e13d8 (.rodata 0x022fd2b8..0x022fd320)
            new_bits = rpc.get('new_achievement_bit_array')
            gp_data = self.core_accounts.set_gp_achievement(int(player['pid']), new_bits)
            player['achievements'] = list(gp_data['all_achievement_bit_array'])
            return {
                'msgid': 'CMD_SET_GP_ACHIEVEMENT',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'all_gp': int(gp_data['all_gp']),
                'all_achievement_bit_array': list(gp_data['all_achievement_bit_array']),
            }

        if msgid == 'CMD_CHECK_STRING':
            return {
                'msgid': 'CMD_CHECK_STRING',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_SET_POSITION_RATING':
            # Verified in /EBOOT.ELF 0x015f27ec (.rodata 0x022fdcac): pid, position, rating
            pos = str(rpc.get('position') or 'ALL')
            rating = _to_int(rpc.get('rating'), 400)
            self.teamplay.set_position_rating(int(player['pid']), pos, rating)
            return {
                'msgid': 'CMD_SET_POSITION_RATING',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_SET_ROLE_RATING':
            # Verified in /EBOOT.ELF 0x015f3f10 (.rodata 0x022fdd7c): pid, role, rating
            role = str(rpc.get('role') or 'ALL')
            rating = _to_int(rpc.get('rating'), 400)
            self.teamplay.set_role_rating(int(player['pid']), role, rating)
            return {
                'msgid': 'CMD_SET_ROLE_RATING',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_GET_ROLE_RATING':
            # Verified in /EBOOT.ELF 0x01598754
            target_pid = _to_int(rpc.get('target_pid'), 0) or _to_int(rpc.get('pid'), 0) or int(player['pid'])
            rr = self.teamplay.get_role_rating(target_pid)
            return {
                'msgid': 'CMD_GET_ROLE_RATING',
                'rqid': rqid,
                'result': 'NOERR',
                'role_rating': rr['role_rating'],
                'total_role_rating': rr['total_role_rating'],
                'total_role_match_num': rr['total_role_match_num'],
            }

        if msgid == 'CMD_GET_POSITION_RATING':
            # Verified in /EBOOT.ELF 0x01594ef8
            target_pid = _to_int(rpc.get('target_pid'), 0) or _to_int(rpc.get('pid'), 0) or int(player['pid'])
            pr = self.teamplay.get_position_rating(target_pid)
            return {
                'msgid': 'CMD_GET_POSITION_RATING',
                'rqid': rqid,
                'result': 'NOERR',
                'pos_rating_list': pr['pos_rating_list'],
                'total_position_rating': pr['total_position_rating'],
                'total_position_match_num': pr['total_position_match_num'],
            }

        if msgid == 'CMD_GET_ROOM_BESTPLAYER':
            # Verified in /EBOOT.ELF 0x015995e8 (0x022f9db4 / 0x022f9ddc):
            # both position_best_player and role_best_player are arrays of {pid, rating, game_count}
            rid = _to_int(rpc.get('room_id'), 0) or _to_int(player.get('room_id'), 0)
            with self.lock:
                rm = self.rooms.get(rid)
                room_pids = list(rm['players']) if rm else [int(player['pid'])]
            bp = self.teamplay.get_room_best_players(room_pids)
            return {
                'msgid': 'CMD_GET_ROOM_BESTPLAYER',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'position_best_player': bp['position_best_player'],
                'role_best_player': bp['role_best_player'],
            }

        if msgid == 'CMD_SET_PLAYERPROFILE':
            self.divisions.update_profile(
                int(player['pid']),
                name=str(player['name']),
                favorite_team=str(rpc['favoriteTeam']) if 'favoriteTeam' in rpc and rpc['favoriteTeam'] is not None else None,
                favorite_player=str(rpc['favoritePlayer']) if 'favoritePlayer' in rpc and rpc['favoritePlayer'] is not None else None,
                intro=str(rpc['intro']) if 'intro' in rpc and rpc['intro'] is not None else None,
            )
            return {
                'msgid': 'CMD_SET_PLAYERPROFILE',
                'rqid': rqid,
                'result': 'NOERR',
                'error_favorite_team': 'NOERR',
                'error_favorite_player': 'NOERR',
                'error_intro': 'NOERR',
            }

        if msgid == 'CMD_GET_PLAYERINFO':
            target_pid = _to_int(rpc.get('pid'), 0) or int(player['pid'])
            target = self.pid_info.get(target_pid, player)
            dstats = self.divisions.get_player_stats(int(target['pid']), str(target['name']))
            pos_r = self.teamplay.get_position_rating(int(target['pid']))
            role_r = self.teamplay.get_role_rating(int(target['pid']))
            resp: Dict[str, Any] = {
                'msgid': 'CMD_GET_PLAYERINFO',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'name': str(target['name']),
                'xuid': 0,
                'xuid_one': 'NotImplement',
                'psn_user_id': make_default_psn_user_id(target['pid'], target['name']),
                'favoriteTeam': str(dstats['favorite_team']),
                'favoritePlayer': str(dstats['favorite_player']),
                'intro': str(dstats['intro']),
                'manner': str(dstats['manner']),
                'rankmatch_stats': dict(dstats['rankmatch_stats']),
            }
            if (
                self._is_teamplay_session(player)
                or self._is_teamplay_session(target)
                or pos_r['total_position_match_num'] > 0
                or role_r['total_role_match_num'] > 0
            ):
                resp['position_rating'] = pos_r['pos_rating_list']
                resp['total_position_rating'] = pos_r['total_position_rating']
                resp['total_position_match_num'] = pos_r['total_position_match_num']
                resp['role_rating'] = role_r['role_rating']
                resp['total_role_rating'] = role_r['total_role_rating']
                resp['total_role_match_num'] = role_r['total_role_match_num']
            return resp

        if msgid == 'CMD_GET_DIVISION_INFO':
            # Verified in /EBOOT.ELF 0x01535fac & 0x00b6624c..0x00b66490:
            # other_match_num (+0x58) is REMAINING matches in the 10-match season (0 triggers end_season!).
            # is_season_end is a request field (0x01535eb8), NOT a response field.
            target_pid = _to_int(rpc.get('pid'), 0) or int(player['pid'])
            target = self.pid_info.get(target_pid, player)
            div_info = self.divisions.get_division_info(int(target['pid']), str(target['name']))
            return {
                'msgid': 'CMD_GET_DIVISION_INFO',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'name': str(target['name']),
                'xuid': 0,
                'xuid_one': 'NotImplement',
                'psn_user_id': make_default_psn_user_id(target['pid'], target['name']),
                'npid': target.get('npid') or make_default_npid(target['name']),
                'division_info': div_info,
            }

        if msgid == 'CMD_GET_DIVISION_POINT_INFO':
            # Verified in /EBOOT.ELF 0x015374e8
            target_pid = _to_int(rpc.get('pid'), 0) or int(player['pid'])
            target = self.pid_info.get(target_pid, player)
            pt_info = self.divisions.get_division_point_info(int(target['pid']), str(target['name']))
            return {
                'msgid': 'CMD_GET_DIVISION_POINT_INFO',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'server_num': pt_info['server_num'],
                'division_list': pt_info['division_list'],
            }

        if msgid == 'CMD_FINISH_SEASON':
            # Verified in /EBOOT.ELF 0x0151cf94: response contains only header + result.
            self.divisions.finish_season(int(player['pid']), str(player['name']))
            return {
                'msgid': 'CMD_FINISH_SEASON',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_GET_GAMERESULTS':
            # Verified in /EBOOT.ELF 0x0153f96c
            target_pid = _to_int(rpc.get('pid'), 0) or int(player['pid'])
            game_res_type = str(rpc.get('game_res_type') or 'RANKMATCH')
            npid_map = {
                pid_k: p_v.get('npid')
                for pid_k, p_v in self.pid_info.items()
                if p_v.get('npid')
            }
            if game_res_type.strip().upper() in ('FRIENDLY', 'LOBBY', 'MATCHLOBBY'):
                rows = self.friendly.get_friendly_history(target_pid, limit=20)
                rlist = []
                for h in rows:
                    h_pid, a_pid = int(h['home_pid']), int(h['away_pid'])
                    h_name, a_name = str(h['home_name']), str(h['away_name'])

                    def _f_player(fp_id: int, fp_name: str, fp_side: str, fp_guest: int) -> Dict[str, Any]:
                        return {
                            'pid': fp_id,
                            'npid': npid_map.get(fp_id) or make_default_npid(fp_name),
                            'xuid': 0,
                            'xuid_one': 'NotImplement',
                            'psn_user_id': make_default_psn_user_id(fp_id, fp_name),
                            'name': fp_name,
                            'side': fp_side,
                            'is_com': 'NO',
                            'cpu_level': 'NORMAL',
                            'is_beginner': 'NO',
                            'is_follow': 'NO',
                            'is_guest': 'YES' if fp_guest else 'NO',
                        }

                    rlist.append({
                        'date': int(h['played_at']),
                        'ex_type': 'NONE',
                        'pk_flag': 'YES' if (int(h['home_score_pk']) or int(h['away_score_pk'])) else 'NO',
                        'no_match': 'NO',
                        'player': [
                            _f_player(h_pid, h_name, 'HOME', int(h['has_guest_home'])),
                            _f_player(a_pid, a_name, 'AWAY', int(h['has_guest_away'])),
                        ],
                        'team': [int(h['home_team_id']), int(h['away_team_id'])],
                        'score': {
                            'score_1st': [int(h['home_score_1st']), int(h['away_score_1st'])],
                            'score_2nd': [int(h['home_score_2nd']), int(h['away_score_2nd'])],
                            'score_ex1st': [int(h['home_score_ex1st']), int(h['away_score_ex1st'])],
                            'score_ex2nd': [int(h['home_score_ex2nd']), int(h['away_score_ex2nd'])],
                            'score_pk': [int(h['home_score_pk']), int(h['away_score_pk'])],
                        },
                        'match_category': 'FRIENDLY',
                        'gameend_reason': str(h['gameend_reason'] or 'NORMAL_END'),
                    })
            elif game_res_type.strip().upper() in ('QUICKMATCH', 'OC_QUICK', 'QUICK'):
                rows = self.quickmatch.get_quickmatch_history(target_pid, limit=20)
                rlist = []
                for h in rows:
                    h_pid, a_pid = int(h['home_pid']), int(h['away_pid'])
                    h_name, a_name = str(h['home_name']), str(h['away_name'])

                    def _q_player(qp_id: int, qp_name: str, qp_side: str, qp_guest: int) -> Dict[str, Any]:
                        return {
                            'pid': qp_id,
                            'npid': npid_map.get(qp_id) or make_default_npid(qp_name),
                            'xuid': 0,
                            'xuid_one': 'NotImplement',
                            'psn_user_id': make_default_psn_user_id(qp_id, qp_name),
                            'name': qp_name,
                            'side': qp_side,
                            'is_com': 'NO',
                            'cpu_level': 'NORMAL',
                            'is_beginner': 'NO',
                            'is_follow': 'NO',
                            'is_guest': 'YES' if qp_guest else 'NO',
                        }

                    rlist.append({
                        'date': int(h['played_at']),
                        'ex_type': str(h['ex_type'] or 'NONE'),
                        'pk_flag': str(h['pk_flag'] or ('YES' if (int(h['home_score_pk']) or int(h['away_score_pk'])) else 'NO')),
                        'no_match': 'NO',
                        'player': [
                            _q_player(h_pid, h_name, 'HOME', int(h['has_guest_home'])),
                            _q_player(a_pid, a_name, 'AWAY', int(h['has_guest_away'])),
                        ],
                        'team': [int(h['home_team_id']), int(h['away_team_id'])],
                        'score': {
                            'score_1st': [int(h['home_score_1st']), int(h['away_score_1st'])],
                            'score_2nd': [int(h['home_score_2nd']), int(h['away_score_2nd'])],
                            'score_ex1st': [int(h['home_score_ex1st']), int(h['away_score_ex1st'])],
                            'score_ex2nd': [int(h['home_score_ex2nd']), int(h['away_score_ex2nd'])],
                            'score_pk': [int(h['home_score_pk']), int(h['away_score_pk'])],
                        },
                        'match_category': 'QUICKMATCH',
                        'gameend_reason': str(h['gameend_reason'] or 'NORMAL_END'),
                    })
            else:
                rlist = self.divisions.get_game_results(target_pid, game_res_type=game_res_type, npid_lookup=npid_map)
            return {
                'msgid': 'CMD_GET_GAMERESULTS',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'rlist_num': len(rlist),
                'rlist': rlist,
            }

        if msgid == 'CMD_GET_GAME_SCORE':
            # Verified in /EBOOT.ELF req=0x0153acac resp=0x0153b0f4..0x0153b6e0
            # Returns live match score if player is in an active match with live_score;
            # otherwise returns persisted latest Friendly Match score breakdown from SQLite.
            with self.lock:
                sess = self._get_active_session_unlocked(player)
                ls = sess.get('live_score') if sess else None
            if isinstance(ls, dict):
                hs, aw = _to_int(ls.get('home'), 0), _to_int(ls.get('away'), 0)
                return {
                    'msgid': 'CMD_GET_GAME_SCORE',
                    'rqid': rqid,
                    'client': 'NETCLIENT',
                    'result': 'NOERR',
                    'home_score': hs,
                    'away_score': aw,
                    'team': 'HOME',
                    'score': {
                        'score_1st': hs,
                        'score_2nd': 0,
                        'score_ex1st': 0,
                        'score_ex2nd': 0,
                        'score_pk': 0,
                    },
                }
            target_pid = _to_int(rpc.get('pid'), 0) or int(player['pid'])
            gs = self.friendly.get_last_score_for_pid(target_pid)
            return {
                'msgid': 'CMD_GET_GAME_SCORE',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'team': int(gs['team']),
                'score': dict(gs['score']),
            }

        if msgid == 'CMD_GET_RANDOMSELECTION_LOTTERY_LIST':
            # Verified in /EBOOT.ELF req=0x01597594 resp=0x01597ab4..0x01598150
            target_pid = _to_int(rpc.get('pid'), 0) or int(player['pid'])
            compe_id = _to_int(rpc.get('compe_id'), 0)
            round_id = _to_int(rpc.get('round_id'), 0)
            lot = self.friendly.get_random_selection_lottery(
                target_pid,
                compe_id=compe_id,
                round_id=round_id,
            )
            return {
                'msgid': 'CMD_GET_RANDOMSELECTION_LOTTERY_LIST',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'gameplayer_list': list(lot['gameplayer_list']),
                'gameplayer_list_num': int(lot['gameplayer_list_num']),
                'trade_num': int(lot['trade_num']),
            }

        if msgid in ('CMD_GET_DIVISION_RANKING', 'CMD_GET_DIVISION_RANKING_BYID', 'CMD_GET_DIVISION_RANKING_BYID_CLIENT'):
            # Verified in /EBOOT.ELF 0x0161978c / 0x0161b360 (JSON over HTTP WEB_API)
            div = str(rpc.get('division') or 'D12')
            start_idx = _to_int(rpc.get('start_index'), 0)
            target_pid = _to_int(rpc.get('pid'), 0) if 'BYID' in msgid else 0
            data = self.divisions.get_division_ranking(
                division=div,
                start_index=start_idx,
                target_pid=target_pid or None,
            )
            return {
                'msgid': msgid,
                'rqid': rqid,
                'result': 'NOERR',
                'date': data['date'],
                'rank_list': data['rank_list'],
                'total_rank_num': data['total_rank_num'],
            }

        if msgid in ('CMD_GET_RANKING', 'CMD_GET_RANKING_BYID', 'CMD_GET_RANKING_BYID_CLIENT'):
            # Verified in /EBOOT.ELF 0x01624cfc / 0x016269ac (JSON over HTTP WEB_API)
            sort_key = str(rpc.get('sort') or 'RATING')
            order = str(rpc.get('order') or 'DESC')
            start_idx = _to_int(rpc.get('start_index'), 0)
            target_pid = _to_int(rpc.get('pid'), 0) if 'BYID' in msgid else 0
            data = self.divisions.get_overall_ranking(
                sort=sort_key,
                order=order,
                start_index=start_idx,
                target_pid=target_pid or None,
            )
            return {
                'msgid': msgid,
                'rqid': rqid,
                'result': 'NOERR',
                'date': data['date'],
                'rank_list': data['rank_list'],
                'total_rank_num': data['total_rank_num'],
            }

        if msgid == 'CMD_SEND_MATCH_ANALYZE':
            # Verified in /EBOOT.ELF 0x015c8590
            dtype = str(rpc.get('analyze_data_type') or 'ONLINE_DIVISIONS')
            raw_adata = rpc.get('analyze_data')
            adata: Dict[str, Any] = {}
            if isinstance(raw_adata, dict):
                adata = raw_adata
            elif isinstance(raw_adata, str) and raw_adata.strip().startswith('{'):
                try:
                    parsed = json.loads(raw_adata)
                    if isinstance(parsed, dict):
                        adata = parsed
                except Exception:
                    adata = {}
            self.divisions.save_match_analyze(int(player['pid']), dtype, adata)
            return {
                'msgid': 'CMD_SEND_MATCH_ANALYZE',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_GET_MATCH_ANALYZE':
            # Verified in /EBOOT.ELF 0x01549068
            target_pid = _to_int(rpc.get('target_pid'), 0) or _to_int(rpc.get('pid'), 0) or int(player['pid'])
            dtype = str(rpc.get('analyze_data_type') or 'ONLINE_DIVISIONS')
            alist = self.divisions.get_match_analyze(target_pid, analyze_data_type=dtype)
            return {
                'msgid': 'CMD_GET_MATCH_ANALYZE',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'analyze_data_size': len(alist),
                'analyze_data_list': alist,
            }

        if msgid == 'CMD_WATCH_GAMEADDPOINT':
            # Verified in /EBOOT.ELF 0x0160d79c..0x0160e550
            with self.lock:
                player['watch_gameaddpoint_rqid'] = rqid
                cached = player.get('last_addpoint_payload')
                if isinstance(cached, dict):
                    return {**cached, 'rqid': rqid}
            return {
                'msgid': 'CMD_WATCH_GAMEADDPOINT',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'player_count': 0,
                'player_list': [],
                'winner_side': 'DRAW',
                'gameend_reason': 'NORMAL_END',
            }

        if msgid == 'CMD_REQ_GAMEADDPOINT':
            # Verified in /EBOOT.ELF 0x015b52d4: triggers CMD_WATCH_GAMEADDPOINT push
            with self.lock:
                push_rqid = int(player.get('watch_gameaddpoint_rqid') or 1)
                cached = player.get('last_addpoint_payload')
                if isinstance(cached, dict):
                    payload = {**cached, 'rqid': push_rqid}
                else:
                    dstats = self.divisions.get_player_stats(int(player['pid']), str(player['name']))
                    payload = {
                        'msgid': 'CMD_WATCH_GAMEADDPOINT',
                        'rqid': push_rqid,
                        'client': 'NETCLIENT',
                        'result': 'NOERR',
                        'player_count': 1,
                        'player_list': [{
                            'pid': int(player['pid']),
                            'pes_pname': {
                                'name': str(player['name']),
                                'npid': player.get('npid') or make_default_npid(player['name']),
                                'xuid': 0,
                                'xuid_one': 'NotImplement',
                                'psn_user_id': make_default_psn_user_id(player['pid'], player['name']),
                            },
                            'rating_type': 'RANKMATCH',
                            'rating': int(dstats['rating']),
                            'oldrating': int(dstats['rating']),
                            'rating_boost_type': 'NONE',
                            'rating_boost_rate': 1,
                            'rating_compe': 0,
                            'team_id': _to_int(player.get('qm_profile', {}).get('base_team_id'), 101),
                            'side': 'HOME',
                            'contWin_num': int(dstats['cont_win']),
                        }],
                        'winner_side': 'DRAW',
                        'gameend_reason': 'NORMAL_END',
                    }
                self.pending_pushes.setdefault(client_ip, []).append(payload)
            return {
                'msgid': 'CMD_REQ_GAMEADDPOINT',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_SEND_MATCHING_RESULT':
            logger.info('[CMD_SEND_MATCHING_RESULT] pid=%s ip=%s error=%s', player.get('pid'), client_ip, rpc.get('error_code'))
            return {
                'msgid': 'CMD_SEND_MATCHING_RESULT',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_JOIN_COMPLG_MODE':
            return {
                'msgid': 'CMD_JOIN_COMPLG_MODE',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_LEAVE_COMPLG_MODE':
            return {
                'msgid': 'CMD_LEAVE_COMPLG_MODE',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        # ------------------------------------------------------------------
        # COMPEV (Event / Challenge Cup Competitions — 10 RPCs)
        # Verified in /EBOOT.ELF .rodata 0x022f20f8..0x022f28d4, 0x022fa57c..0x022fa8b8
        # ------------------------------------------------------------------
        if msgid == 'CMD_JOIN_COMPEV_MODE':
            player['compev_mode'] = str(rpc.get('compe_mode') or 'ONLINE_CHALLENGE').strip().upper()
            return {
                'msgid': 'CMD_JOIN_COMPEV_MODE',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_LEAVE_COMPEV_MODE':
            player.pop('compev_mode', None)
            return {
                'msgid': 'CMD_LEAVE_COMPEV_MODE',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_GET_COMPEV_LIST':
            target_pid = _to_int(rpc.get('pid'), 0) or int(player['pid'])
            compe_mode = str(rpc.get('compe_mode') or player.get('compev_mode') or '')
            list_kind = str(rpc.get('compe_list_kind') or '')
            cups = self.competitions.list_compev(target_pid, compe_mode=compe_mode, compe_list_kind=list_kind)
            return {
                'msgid': 'CMD_GET_COMPEV_LIST',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'compe_num': len(cups),
                'compe_list': cups,
            }

        if msgid == 'CMD_GET_COMPEV_INFO':
            target_pid = _to_int(rpc.get('pid'), 0) or int(player['pid'])
            compe_mode = str(rpc.get('compe_mode') or player.get('compev_mode') or '')
            compe_id = _to_int(rpc.get('compe_id'), 0)
            compe_data = self.competitions.get_compev_info(target_pid, compe_id=compe_id, compe_mode=compe_mode)
            return {
                'msgid': 'CMD_GET_COMPEV_INFO',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'compe_data': compe_data,
            }

        if msgid == 'CMD_GET_COMPEV_MAINMENU_INFO':
            target_pid = _to_int(rpc.get('target_pid'), 0) or _to_int(rpc.get('pid'), 0) or int(player['pid'])
            compe_mode = str(rpc.get('compe_mode') or player.get('compev_mode') or '')
            compe_log = self.competitions.get_compev_mainmenu_info(target_pid, compe_mode=compe_mode)
            return {
                'msgid': 'CMD_GET_COMPEV_MAINMENU_INFO',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'compe_log': compe_log,
            }

        if msgid == 'CMD_GET_COMPEV_MYENTRY_COMPEID':
            target_pid = _to_int(rpc.get('pid'), 0) or int(player['pid'])
            compe_mode = str(rpc.get('compe_mode') or player.get('compev_mode') or '')
            cid = self.competitions.get_compev_myentry(target_pid, compe_mode=compe_mode)
            return {
                'msgid': 'CMD_GET_COMPEV_MYENTRY_COMPEID',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'compe_id': int(cid),
            }

        if msgid == 'CMD_JOIN_COMPEV':
            target_pid = _to_int(rpc.get('pid'), 0) or int(player['pid'])
            compe_mode = str(rpc.get('compe_mode') or player.get('compev_mode') or '')
            compe_id = _to_int(rpc.get('compe_id'), 0)
            entry = self.competitions.join_compev(target_pid, compe_id=compe_id, compe_mode=compe_mode)
            player['compev_entry_id'] = int(entry.get('compe_id') or 0)
            return {
                'msgid': 'CMD_JOIN_COMPEV',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_LEAVE_COMPEV':
            target_pid = _to_int(rpc.get('pid'), 0) or int(player['pid'])
            compe_mode = str(rpc.get('compe_mode') or player.get('compev_mode') or '')
            self.competitions.leave_compev(target_pid, compe_mode=compe_mode)
            player['compev_entry_id'] = 0
            return {
                'msgid': 'CMD_LEAVE_COMPEV',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_REENTRY_COMPEV':
            target_pid = _to_int(rpc.get('pid'), 0) or int(player['pid'])
            compe_mode = str(rpc.get('compe_mode') or player.get('compev_mode') or '')
            compe_id = _to_int(rpc.get('compe_id'), 0)
            entry = self.competitions.reentry_compev(target_pid, compe_id=compe_id, compe_mode=compe_mode)
            player['compev_entry_id'] = int(entry.get('compe_id') or 0)
            return {
                'msgid': 'CMD_REENTRY_COMPEV',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_SYNC_COMPEV_PROGRESS':
            target_pid = _to_int(rpc.get('pid'), 0) or int(player['pid'])
            compe_mode = str(rpc.get('compe_mode') or player.get('compev_mode') or '')
            match_entry = rpc.get('match_result') if isinstance(rpc.get('match_result'), dict) else rpc
            compe_log = self.competitions.sync_compev_progress(
                target_pid,
                compe_mode=compe_mode,
                match_entry=match_entry,
            )
            return {
                'msgid': 'CMD_SYNC_COMPEV_PROGRESS',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'compe_log': compe_log,
            }

        if msgid == 'CMD_GET_COMPLG_MYENTRY_COMPEID':
            is_myclub = str(rpc.get('is_myclub', 'NO')).upper() == 'YES'
            cid = self.competitions.get_my_entry_compe_id(int(player['pid']), is_myclub=is_myclub)
            return {
                'msgid': 'CMD_GET_COMPLG_MYENTRY_COMPEID',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'compe_id': int(cid),
            }

        if msgid == 'CMD_GET_COMPLG_LIST':
            compe_list_kind = str(rpc.get('compe_list_kind', 'NOW_PLAY'))
            compe_kind = str(rpc.get('compe_kind', 'KONAMI_CHAMPIONSHIP'))
            entries = self.competitions.list_competitions(
                compe_list_kind=compe_list_kind,
                compe_kind=compe_kind,
            )
            return {
                'msgid': 'CMD_GET_COMPLG_LIST',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'compe_list_kind': compe_list_kind,
                'compe_kind': compe_kind,
                'compe_num': len(entries),
                'compe_list': entries,
            }

        if msgid == 'CMD_GET_COMPLG_INFO':
            cid = _to_int(rpc.get('compe_id'), 1)
            compe_data = self.competitions.get_competition_info(cid)
            return {
                'msgid': 'CMD_GET_COMPLG_INFO',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'compe_data': compe_data,
            }

        if msgid == 'CMD_JOIN_COMPLG':
            cid = _to_int(rpc.get('compe_id'), 1)
            is_myclub = str(rpc.get('is_myclub', 'NO')).upper() == 'YES'
            qmp = player.get('qm_profile') or {}
            has_valid_team = self.competitions.join_competition(
                pid=int(player['pid']),
                player_name=str(player['name']),
                compe_id=cid,
                default_team_id=_to_int(qmp.get('base_team_id'), 101),
                default_team_name=str(qmp.get('team_name') or player['name']),
                is_myclub=is_myclub,
            )
            if not is_myclub:
                with self.lock:
                    player['complg_entry_id'] = cid
            return {
                'msgid': 'CMD_JOIN_COMPLG',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'is_select_team': 'YES' if has_valid_team else 'NO',
            }

        if msgid == 'CMD_ABSTAIN_COMPLG':
            is_myclub = str(rpc.get('is_myclub', 'NO')).upper() == 'YES'
            self.competitions.abstain_competition(int(player['pid']), is_myclub=is_myclub)
            if not is_myclub:
                with self.lock:
                    player['complg_entry_id'] = 0
                    player.pop('complg_team', None)
            return {
                'msgid': 'CMD_ABSTAIN_COMPLG',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_LEAVE_COMPLG':
            return {
                'msgid': 'CMD_LEAVE_COMPLG',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_SET_COMPLG_TEAM':
            is_myclub = str(rpc.get('is_myclub', 'NO')).upper() == 'YES'
            team_id = _to_int(rpc.get('team_id'), 101)
            team_name = str(rpc.get('team_name') or player['name'])
            raw_members = list(rpc.get('member') or [])
            with self.lock:
                cid = int(
                    _to_int(rpc.get('compe_id'), 0)
                    or player.get('complg_entry_id', 0)
                    or self.competitions.get_my_entry_compe_id(int(player['pid']), is_myclub=is_myclub)
                    or 1
                )
            clean_members = self.competitions.set_team(
                pid=int(player['pid']),
                player_name=str(player['name']),
                compe_id=cid,
                team_id=team_id,
                team_name=team_name,
                members=raw_members,
                is_myclub=is_myclub,
            )
            with self.lock:
                if not is_myclub:
                    player['complg_entry_id'] = cid
                    player['complg_team'] = {
                        'compe_id': cid,
                        'team_id': team_id,
                        'team_name': team_name,
                        'member': clean_members,
                    }
                qmp = player.setdefault('qm_profile', {})
                qmp['base_team_id'] = team_id
                qmp['team_name'] = team_name
            return {
                'msgid': 'CMD_SET_COMPLG_TEAM',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_GET_COMPLG_TEAM_DATA':
            is_myclub = str(rpc.get('is_myclub', 'NO')).upper() == 'YES'
            target_pid = _to_int(rpc.get('pid'), 0) or int(player['pid'])
            target = self.pid_info.get(target_pid, player)
            ct = self.competitions.get_team_data(target_pid, is_myclub=is_myclub)
            members = list(ct.get('member') or [])
            tname = str(ct.get('team_name') or target['name'])
            return {
                'msgid': 'CMD_GET_COMPLG_TEAM_DATA',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'pid': int(target_pid),
                'team_id': int(ct.get('team_id', 101)),
                'team_name': tname,
                'name': str(target['name']),
                'xuid': 0,
                'xuid_one': 'NotImplement',
                'psn_user_id': make_default_psn_user_id(target_pid, target['name']),
                'member_num': len(members),
                'member': members,
            }

        if msgid == 'CMD_GET_COMPLG_MYRESULTS':
            pid_i = int(player['pid'])
            cid = (
                _to_int(rpc.get('compe_id'), 0)
                or int(player.get('complg_entry_id', 0))
                or self.competitions.get_my_entry_compe_id(pid_i, is_myclub=False)
                or 1
            )
            ranked = self.competitions.get_ranked_standings(cid)
            my_rank = 1
            for idx, r in enumerate(ranked, start=1):
                if int(r['pid']) == pid_i:
                    my_rank = idx
                    break
            raw_hist = self.competitions.get_match_history(cid, pid=pid_i, limit=50)
            history = [self._format_complg_match_record(rec, player) for rec in raw_hist]
            ct = self.competitions.get_team_data(pid_i, is_myclub=False)
            return {
                'msgid': 'CMD_GET_COMPLG_MYRESULTS',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'my_rank': my_rank,
                'team_id': int(ct.get('team_id', 101)),
                'team_name': str(ct.get('team_name') or player['name']),
                'match_result_num': len(history),
                'match_result_list': history,
            }

        if msgid == 'CMD_GET_COMPLG_PRE_RESULTS':
            pid_i = int(player['pid'])
            cid = (
                _to_int(rpc.get('compe_id'), 0)
                or int(player.get('complg_entry_id', 0))
                or self.competitions.get_my_entry_compe_id(pid_i, is_myclub=False)
                or 1
            )
            comp_info = self.competitions.get_competition_info(cid)
            ranked = self.competitions.get_ranked_standings(cid)
            start_rank = max(1, _to_int(rpc.get('start_rank'), 1))
            get_count = max(1, _to_int(rpc.get('get_count'), 50))
            slice_rows = ranked[start_rank - 1 : start_rank - 1 + get_count]
            rank_list = []
            for offset_i, r in enumerate(slice_rows):
                rk = start_rank + offset_i
                r_pid = int(r['pid'])
                r_name = str(r['player_name'])
                pinfo = self.pid_info.get(r_pid, {})
                rank_list.append({
                    'rank': rk,
                    'rank_by_team': rk,
                    'team_id': int(r['team_id']),
                    'team_name': str(r['team_name']),
                    'pid': r_pid,
                    'npid': pinfo.get('npid') or make_default_npid(r_name),
                    'xuid': 0,
                    'xuid_one': '0',
                    'psn_user_id': make_default_psn_user_id(r_pid, r_name),
                    'name': r_name,
                    'win_count': int(r['win_count']),
                    'lose_count': int(r['lose_count']),
                    'draw_count': int(r['draw_count']),
                    'point': int(r['point']),
                    'ml_point': int(r['point']),
                    'score': int(r['score']),
                    'loss': int(r['loss']),
                    'scorediff': int(r['score']) - int(r['loss']),
                    'update_date': int(r['update_date']),
                    'rating': _to_int(pinfo.get('qm_profile', {}).get('rating'), 400),
                    'continuous_win': int(r['continuous_win']),
                    'is_qualifier': 'YES' if rk <= 16 else 'NO',
                })
            return {
                'msgid': 'CMD_GET_COMPLG_PRE_RESULTS',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'compe_name': comp_info['compe_name'],
                'date': now,
                'start_rank': start_rank,
                'rank_count': len(ranked),
                'rank_num': len(rank_list),
                'rank_list': rank_list,
            }

        if msgid == 'CMD_GET_COMPLG_TEAMRANKING':
            pid_i = int(player['pid'])
            cid = (
                _to_int(rpc.get('compe_id'), 0)
                or int(player.get('complg_entry_id', 0))
                or self.competitions.get_my_entry_compe_id(pid_i, is_myclub=False)
                or 1
            )
            t_list = self.competitions.get_team_ranking(cid)
            return {
                'msgid': 'CMD_GET_COMPLG_TEAMRANKING',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'rank_list_num': len(t_list),
                'rank_list': t_list,
            }

        if msgid == 'CMD_ADD_SCORE':
            # Verified in /EBOOT.ELF 0x0227d240 & rodata 0x022f11b0..0x022f1270
            with self.lock:
                sess = self._get_active_session_unlocked(player)
                goal_side = str(rpc.get('goal_side') or '').upper()
                if sess is not None:
                    ls = sess.setdefault('live_score', {'home': 0, 'away': 0})
                    if goal_side == 'AWAY':
                        ls['away'] = int(ls.get('away', 0)) + 1
                    else:
                        ls['home'] = int(ls.get('home', 0)) + 1
                mtype = str(sess.get('matching_type', '')) if sess else ''
                cid = 0
                if sess and ('COMPE' in mtype or 'COMPLG' in mtype):
                    cid = int(sess.get('compe_id') or player.get('complg_entry_id', 0) or 1)
                elif int(player.get('complg_entry_id', 0)) > 0:
                    cid = int(player['complg_entry_id'])
                if cid:
                    pids = list(sess.get('pids') or []) if sess else []
                    fallback_goal_pid = (
                        int(pids[1]) if (goal_side == 'AWAY' and len(pids) >= 2)
                        else (int(pids[0]) if pids else int(player['pid']))
                    )
                    g_pid = _to_int(rpc.get('goal_player_pid'), 0) or fallback_goal_pid
                    a_pid = _to_int(rpc.get('assist_player_pid'), 0)
                    g_gp = _to_int(rpc.get('goal_gameplayer_id'), 0)
                    a_gp = _to_int(rpc.get('assist_gameplayer_id'), 0)
                    g_name = str(self.pid_info.get(g_pid, {}).get('name') or '')
                    a_name = str(self.pid_info.get(a_pid, {}).get('name') or '')
                    self.competitions.record_goal_event(
                        compe_id=cid,
                        match_id=int(sess.get('match_id') or 0) if sess else 0,
                        goal_pid=g_pid,
                        goal_name=g_name,
                        goal_gameplayer_id=g_gp,
                        assist_pid=a_pid,
                        assist_name=a_name,
                        assist_gameplayer_id=a_gp,
                        goal_side=goal_side or 'HOME',
                        gtimer=_to_int(rpc.get('gtimer'), 0),
                    )
            return {
                'msgid': 'CMD_ADD_SCORE',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_ADD_FOUL':
            # Verified in /EBOOT.ELF 0x0227d130 & rodata 0x022f0fa0..0x022f1090
            with self.lock:
                sess = self._get_active_session_unlocked(player)
                mtype = str(sess.get('matching_type', '')) if sess else ''
                cid = 0
                if sess and ('COMPE' in mtype or 'COMPLG' in mtype):
                    cid = int(sess.get('compe_id') or player.get('complg_entry_id', 0) or 1)
                elif int(player.get('complg_entry_id', 0)) > 0:
                    cid = int(player['complg_entry_id'])
                if cid:
                    c_pid = _to_int(rpc.get('card_pid'), 0)
                    c_gp = _to_int(rpc.get('card_gameplayer_id'), 0)
                    c_kind = str(rpc.get('card_kind') or '')
                    i_pid = _to_int(rpc.get('injury_pid'), 0)
                    i_gp = _to_int(rpc.get('injury_gameplayer_id'), 0)
                    i_data = rpc.get('injury_data')
                    self.competitions.record_foul_event(
                        compe_id=cid,
                        match_id=int(sess.get('match_id') or 0) if sess else 0,
                        card_pid=c_pid,
                        card_name=str(self.pid_info.get(c_pid, {}).get('name') or ''),
                        card_gameplayer_id=c_gp,
                        card_kind=c_kind,
                        injury_pid=i_pid,
                        injury_name=str(self.pid_info.get(i_pid, {}).get('name') or ''),
                        injury_gameplayer_id=i_gp,
                        injury_data=i_data,
                        gtimer=_to_int(rpc.get('gtimer'), 0),
                    )
            return {
                'msgid': 'CMD_ADD_FOUL',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid in ('CMD_GET_COMPLG_GOALRANKING', 'CMD_GET_COMPLG_ASSISTRANKING'):
            pid_i = int(player['pid'])
            cid = (
                _to_int(rpc.get('compe_id'), 0)
                or int(player.get('complg_entry_id', 0))
                or self.competitions.get_my_entry_compe_id(pid_i, is_myclub=False)
                or 1
            )
            start_rank = max(1, _to_int(rpc.get('start_rank'), 1))
            get_count = max(1, _to_int(rpc.get('get_count'), 50))
            is_goal = (msgid == 'CMD_GET_COMPLG_GOALRANKING')
            total_cnt, rows = (
                self.competitions.get_goal_ranking(cid, start_rank, get_count)
                if is_goal
                else self.competitions.get_assist_ranking(cid, start_rank, get_count)
            )
            rank_list = []
            for r in rows:
                r_pid = int(r['pid'])
                r_name = str(r['player_name'])
                pinfo = self.pid_info.get(r_pid, {})
                entry = {
                    'rank': int(r['rank']),
                    'team_id': int(r['team_id']),
                    'team_name': str(r['team_name']),
                    'pid': r_pid,
                    'npid': pinfo.get('npid') or make_default_npid(r_name),
                    'xuid': 0,
                    'xuid_one': '0',
                    'psn_user_id': make_default_psn_user_id(r_pid, r_name),
                    'name': r_name,
                }
                if is_goal:
                    entry['score'] = int(r['score'])
                else:
                    entry['assist'] = int(r['assist'])
                rank_list.append(entry)
            return {
                'msgid': msgid,
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'date': now,
                'start_rank': start_rank,
                'rank_count': int(total_cnt),
                'rank_num': len(rank_list),
                'rank_list': rank_list,
            }

        if msgid == 'CMD_REQWATCHL_COMPLG_MATCHLIST':
            pid_i = int(player['pid'])
            cid = (
                _to_int(rpc.get('compe_id'), 0)
                or int(player.get('complg_entry_id', 0))
                or self.competitions.get_my_entry_compe_id(pid_i, is_myclub=False)
                or 1
            )
            raw_matches = self.competitions.get_match_history(cid, limit=20)
            matches = [self._format_complg_match_record(rec, player) for rec in raw_matches]
            return {
                'msgid': 'CMD_REQWATCHL_COMPLG_MATCHLIST',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'list_type': 'ADD',
                'list_num': len(matches),
                'list_key_name': 'match_id',
                'list_data': matches,
            }

        if msgid == 'CMD_GET_COMPLG_PLAYOFF_RESULTS':
            # Verified in /EBOOT.ELF 0x0152ee40
            pid_i = int(player['pid'])
            cid = (
                _to_int(rpc.get('compe_id'), 0)
                or int(player.get('complg_entry_id', 0))
                or self.competitions.get_my_entry_compe_id(pid_i, is_myclub=False)
                or 1
            )
            po = self.competitions.get_playoff_state(cid, pid_i)
            po_players = []
            for pp in po['player_list']:
                pp_pid = int(pp['pid'])
                pp_name = str(pp['player_name'])
                pinfo = self.pid_info.get(pp_pid, {})
                po_players.append({
                    'name': pp_name,
                    'pid': pp_pid,
                    'npid': pinfo.get('npid') or make_default_npid(pp_name),
                    'xuid': 0,
                    'xuid_one': '0',
                    'psn_user_id': make_default_psn_user_id(pp_pid, pp_name),
                    'rating': int(pp['rating'] or 400),
                    'team_id': int(pp['team_id'] or 101),
                    'team_name': str(pp['team_name'] or pp_name),
                    'last_result': int(pp['last_result'] or 0),
                    'nickname_id': int(pp['nickname_id'] or 0),
                })
            ct = self.competitions.get_team_data(pid_i, is_myclub=False)
            return {
                'msgid': 'CMD_GET_COMPLG_PLAYOFF_RESULTS',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'compe_name': po['compe_name'],
                'banner_file_name': po['banner_file_name'],
                'entry_count': po['entry_count'],
                'player_list_num': len(po_players),
                'player_list': po_players,
                'game_result_1': po['game_result_1'],
                'game_result_2': po['game_result_2'],
                'game_result_3': po['game_result_3'],
                'game_result_4': po['game_result_4'],
                'my_result': po['my_result'],
                'my_pre_rank': po['my_pre_rank'],
                'my_team_id': int(ct.get('team_id', 101)),
            }

        if msgid == 'CMD_GET_COMPLG_TOURNAMENT':
            # Verified in /EBOOT.ELF 0x01534148 (`match_count` is STR)
            pid_i = int(player['pid'])
            cid = (
                _to_int(rpc.get('compe_id'), 0)
                or int(player.get('complg_entry_id', 0))
                or self.competitions.get_my_entry_compe_id(pid_i, is_myclub=False)
                or 1
            )
            po = self.competitions.get_playoff_state(cid, pid_i)
            po_players = []
            for pp in po['player_list']:
                pp_pid = int(pp['pid'])
                pp_name = str(pp['player_name'])
                pinfo = self.pid_info.get(pp_pid, {})
                po_players.append({
                    'name': pp_name,
                    'pid': pp_pid,
                    'npid': pinfo.get('npid') or make_default_npid(pp_name),
                    'xuid': 0,
                    'xuid_one': '0',
                    'psn_user_id': make_default_psn_user_id(pp_pid, pp_name),
                    'rating': int(pp['rating'] or 400),
                    'team_id': int(pp['team_id'] or 101),
                    'team_name': str(pp['team_name'] or pp_name),
                    'last_result': int(pp['last_result'] or 0),
                    'nickname_id': int(pp['nickname_id'] or 0),
                })
            return {
                'msgid': 'CMD_GET_COMPLG_TOURNAMENT',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'match_count': str(po['match_count']),
                'player_list_num': len(po_players),
                'player_list': po_players,
                'game_result_1': po['game_result_1'],
                'game_result_2': po['game_result_2'],
                'game_result_3': po['game_result_3'],
                'game_result_4': po['game_result_4'],
            }

        if msgid == 'CMD_GET_COMPLG_PLAYOFF_MATCH_NTL':
            # Verified in /EBOOT.ELF 0x0152c4f4 (`match_count` is STR)
            pid_i = int(player['pid'])
            cid = (
                _to_int(rpc.get('compe_id'), 0)
                or int(player.get('complg_entry_id', 0))
                or self.competitions.get_my_entry_compe_id(pid_i, is_myclub=False)
                or 1
            )
            po = self.competitions.get_playoff_state(cid, pid_i)
            match_table = []
            for am in po['active_matches']:
                def _po_ntl_side(side_pid: int, side_row: Dict[str, Any]) -> Dict[str, Any]:
                    pinfo = self.pid_info.get(int(side_pid)) or {}
                    sname = str(pinfo.get('name') or side_row.get('player_name') or '')
                    qmp = pinfo.get('qm_profile') or {}
                    return {
                        'name': sname,
                        'pid': int(side_pid),
                        'xuid': 0,
                        'xuid_one': '0',
                        'psn_user_id': make_default_psn_user_id(int(side_pid), sname),
                        'team_id': int(side_row.get('team_id') or qmp.get('base_team_id') or 101),
                        'team_name': str(side_row.get('team_name') or qmp.get('team_name') or sname),
                        'host_addr': pinfo.get('host_addr') or make_empty_addr_dict(),
                        'reflexive_addr': pinfo.get('reflexive_addr') or make_empty_addr_dict(),
                        'relayed_addr': pinfo.get('relayed_addr') or make_empty_addr_dict(),
                        'ntl_nat_type': int(pinfo.get('ntl_nat_type', 1)),
                        'xsession_info': make_default_xsession_info(),
                        'has_guestplayer': str(qmp.get('has_guestplayer', 'NO')),
                        'ml_team_type': 'NotImplement',
                    }
                match_table.append({
                    'home': _po_ntl_side(am['home_pid'], am['home']),
                    'away': _po_ntl_side(am['away_pid'], am['away']),
                })
            return {
                'msgid': 'CMD_GET_COMPLG_PLAYOFF_MATCH_NTL',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'match_count': str(po['match_count']),
                'match_table_num': len(match_table),
                'match_table': match_table,
            }

        if msgid == 'CMD_GET_COMPLG_COMMENDATION_DATA':
            # Verified in /EBOOT.ELF 0x01524e0c
            pid_i = int(player['pid'])
            cid = (
                _to_int(rpc.get('compe_id'), 0)
                or int(player.get('complg_entry_id', 0))
                or self.competitions.get_my_entry_compe_id(pid_i, is_myclub=False)
                or 1
            )
            comm = self.competitions.get_commendation_data(cid)
            c_pid = int(comm['pid'])
            c_name = str(comm['name'])
            pinfo = self.pid_info.get(c_pid, {}) if c_pid else {}
            return {
                'msgid': 'CMD_GET_COMPLG_COMMENDATION_DATA',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'compe_name': str(comm['compe_name']),
                'name': c_name,
                'pid': c_pid,
                'npid': pinfo.get('npid') or make_default_npid(c_name),
                'xuid': 0,
                'xuid_one': '0',
                'psn_user_id': make_default_psn_user_id(c_pid, c_name),
                'team_id': int(comm['team_id']),
                'team_name': str(comm['team_name']),
            }

        if msgid == 'CMD_GET_COMPLG_PLAYOFF_PLAY_OK':
            pid_i = int(player['pid'])
            cid = (
                _to_int(rpc.get('compe_id'), 0)
                or int(player.get('complg_entry_id', 0))
                or self.competitions.get_my_entry_compe_id(pid_i, is_myclub=False)
                or 1
            )
            ok = self.competitions.is_playoff_eligible(cid, pid_i)
            return {
                'msgid': 'CMD_GET_COMPLG_PLAYOFF_PLAY_OK',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR' if ok else 'ERR_COMPE_NOT_PLAYOFF_ENTRY',
            }

        if msgid in (
            'CMD_WATCH_COMPLG_ABORT',
            'CMD_WATCH_COMPLG_END',
            'CMD_WATCH_COMPLG_END_MATCH',
            'CMD_WATCH_SERVERMATCHEND',
        ):
            with self.lock:
                watches = player.setdefault('event_watches', {})
                watches[msgid] = rqid
            return {
                '_no_reply': True,
                'msgid': msgid,
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_WATCH_COMPLG_END_PRE':
            pid_i = int(player['pid'])
            cid = (
                _to_int(rpc.get('compe_id'), 0)
                or int(player.get('complg_entry_id', 0))
                or self.competitions.get_my_entry_compe_id(pid_i, is_myclub=False)
                or 1
            )
            return {
                'msgid': 'CMD_WATCH_COMPLG_END_PRE',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'is_pre_end': self.competitions.get_is_pre_end(cid),
            }

        if msgid == 'CMD_WATCH_COMPLG_MATCH_START':
            # Verified in /EBOOT.ELF 0x01609fbc (0x0160a440..0x0160a48c): includes `time_limit` INT32
            return {
                'msgid': 'CMD_WATCH_COMPLG_MATCH_START',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'is_match_start': 'YES',
                'time_limit': 60,
            }

        if msgid == 'CMD_WATCH_COMPLG_MATCH_START_TIME':
            return {
                'msgid': 'CMD_WATCH_COMPLG_MATCH_START_TIME',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'is_waiting_time': 'NO',
                'match_start_time': now - 60,
            }

        if msgid == 'CMD_REQWATCH_COMPLG_PLAYERNUM':
            pid_i = int(player['pid'])
            cid = (
                _to_int(rpc.get('compe_id'), 0)
                or int(player.get('complg_entry_id', 0))
                or self.competitions.get_my_entry_compe_id(pid_i, is_myclub=False)
            )
            if cid:
                pnum = self.competitions.get_player_count(cid)
            else:
                with self.lock:
                    pnum = len(self.pid_info)
            return {
                'msgid': 'CMD_REQWATCH_COMPLG_PLAYERNUM',
                'rqid': rqid,
                'client': 'NotImplement',
                'result': 'NOERR',
                'player_num': max(1, pnum),
            }

        if msgid == 'CMD_GET_STORE_PRODUCT_LIST':
            return {
                'msgid': 'CMD_GET_STORE_PRODUCT_LIST',
                'rqid': rqid,
                'result': 'NOERR',
                'product_list': [],
            }

        if msgid == 'CMD_GET_STORE_TRANSACTION_STATE':
            return {
                'msgid': 'CMD_GET_STORE_TRANSACTION_STATE',
                'rqid': rqid,
                'result': 'NOERR',
                'state': 'NONE',
                'product_id': '',
                'use_num': 0,
                'possession_num': 0,
                'live_transaction_id': '',
                'transaction_id': '',
                'used_present_product_id_list': [],
            }

        if msgid == 'CMD_GET_MATCH_ANALYZE_ENV':
            return {
                'msgid': 'CMD_GET_MATCH_ANALYZE_ENV',
                'rqid': rqid,
                'result': 'NOERR',
                'posession': [],
                'passtype': [],
            }

        if msgid == 'CMD_GET_DMM_NOTIFICATION':
            return {
                'msgid': 'CMD_GET_DMM_NOTIFICATION',
                'rqid': rqid,
                'result': 'NOERR',
                'info_list': [],
                'info_list_num': 0,
            }

        if msgid == 'CMD_GET_DMM_ONLINE_NEWS':
            return {
                'msgid': 'CMD_GET_DMM_ONLINE_NEWS',
                'rqid': rqid,
                'result': 'NOERR',
                'news_info': [],
            }

        # ------------------------------------------------------------------
        # 3. FRIENDLY MATCH LOBBY & ROOM MANAGEMENT (1v1 LAN)
        # ------------------------------------------------------------------
        if msgid == 'CMD_GET_LOBBYLIST':
            # Verified @ va=0x01546b50
            lobby_items = []
            for idx, (lid, lob) in enumerate(self.lobbies.active_lobbies.items(), start=1):
                try:
                    num_id = int(lid)
                except ValueError:
                    num_id = idx
                lobby_items.append({
                    'lobby_id': num_id,
                    'name': lob.room_name,
                    'player_num': len(lob.players),
                    'player_num_max': lob.max_players,
                    'gamerelay_index': 0,
                })
            return {
                'msgid': 'CMD_GET_LOBBYLIST',
                'rqid': rqid,
                'result': 'NOERR',
                'lobby_list_num': len(lobby_items),
                'lobby_list': lobby_items,
            }

        if msgid == 'CMD_GET_LOBBYINFO':
            # Verified @ va=0x01545abc: all fields except rqid are STR
            return {
                'msgid': 'CMD_GET_LOBBYINFO',
                'rqid': rqid,
                'result': 'NOERR',
                'has_info': 'NO',
                'title': 'PES PS3 INDONESIA',
                'sentence_intro': 'Server Lokal Friendly Match 1v1',
                'sentence_info': 'Pilih atau buat Match Room untuk bermain antar-PS3.',
            }

        if msgid == 'CMD_JOIN_LOBBY':
            lid = _to_int(rpc.get('lobby_id'), 1) or 1
            player['lobby_id'] = lid
            lob = self.lobbies.get_lobby(str(lid))
            if lob:
                lob.add_player(str(player['pid']))
            return {
                'msgid': 'CMD_JOIN_LOBBY',
                'rqid': rqid,
                'result': 'NOERR',
                'gamerelay_web_url': '',
            }

        if msgid == 'CMD_LEAVE_LOBBY':
            with self.lock:
                player['watching_block_match_list'] = False
                lid = player.get('lobby_id')
                lob = self.lobbies.get_lobby(str(lid)) if lid else None
                if lob:
                    lob.remove_player(str(player['pid']))
                self._cleanup_quickmatch_unlocked(player['pid'], unpair_opponent=True)
            return {
                'msgid': 'CMD_LEAVE_LOBBY',
                'rqid': rqid,
                'result': 'NOERR',
            }

        if msgid == 'CMD_GET_BLOCKLIST':
            # Verified @ va=0x0151da7c..0x0151e220: count + bklist ([{block_id, name, player_num, max_player_num}])
            blocks = [
                {
                    'block_id': 1,
                    'name': 'G442 Block 01',
                    'player_num': len(self.pid_info),
                    'max_player_num': 100,
                }
            ]
            return {
                'msgid': 'CMD_GET_BLOCKLIST',
                'rqid': rqid,
                'result': 'NOERR',
                'count': len(blocks),
                'bklist': blocks,
            }

        if msgid == 'CMD_JOIN_BLOCK':
            player['block_id'] = _to_int(rpc.get('block_id'), 1) or 1
            return {
                'msgid': 'CMD_JOIN_BLOCK',
                'rqid': rqid,
                'result': 'NOERR',
            }

        if msgid == 'CMD_LEAVE_BLOCK':
            player['block_id'] = 0
            player['watching_block_match_list'] = False
            return {
                'msgid': 'CMD_LEAVE_BLOCK',
                'rqid': rqid,
                'result': 'NOERR',
            }

        if msgid == 'CMD_REQWATCHL_BLOCK_MATCH_LIST':
            # Verified in /EBOOT.ELF req=0x015b8c08 resp=0x015b9054..0x015ba3f0
            with self.lock:
                player['watching_block_match_list'] = True
                player['block_match_watch_rqid'] = rqid
                items = [
                    self._build_block_match_item(rm)
                    for rm in self.rooms.values()
                    if rm.get('status') in ('SETENV', 'PLAYING', 'DATASYNC') and self._room_visible_to_player(rm, player)
                ]
            return {
                'msgid': 'CMD_REQWATCHL_BLOCK_MATCH_LIST',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'list_type': 'ADD',
                'list_num': len(items),
                'list_key_name': 'room_id',
                'list_data': items,
            }

        if msgid == 'CMD_WATCHEND_LOBBY_MATCH_LIST':
            # Verified string @ /EBOOT.ELF 0x02280710
            player['watching_block_match_list'] = False
            return {
                'msgid': 'CMD_WATCHEND_LOBBY_MATCH_LIST',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_SET_GUEST':
            # Verified in /EBOOT.ELF req=0x015e19f8..0x015e21f8 resp=0x015e2354
            raw_has = rpc.get('has_guestplayer', rpc.get('has_guest', 'NO'))
            has_guest = 'YES' if str(raw_has).strip().upper() in ('YES', 'TRUE', '1') or raw_has is True or raw_has == 1 else 'NO'
            with self.lock:
                player['has_guest'] = has_guest
                if has_guest == 'YES':
                    player['guest_info'] = self._normalize_guest_info(rpc.get('guest_info'), str(player['name']))
                else:
                    player['guest_info'] = None
                player.setdefault('qm_profile', {})['has_guestplayer'] = has_guest
                rm = self._get_player_room(player)
                if rm:
                    idx = rm['players'].index(player['pid']) if player['pid'] in rm['players'] else 0
                    side = str((rm.get('entry_map') or {}).get(player['pid'], {}).get('side') or ('HOME' if idx == 0 else 'AWAY'))
                    pitem = self._build_roomplayer_item(player, idx, rm['owner_pid'], side=side)
                    for mpid in rm['players']:
                        if mpid == player['pid']:
                            continue
                        peer = self.pid_info.get(mpid)
                        if peer and peer.get('ip'):
                            self.pending_pushes.setdefault(peer['ip'], []).append({
                                'msgid': 'CMD_REQWATCHL_ROOMPLAYERLIST_NTL',
                                'rqid': int(peer.get('roomplayerlist_watch_rqid', 1)),
                                'client': 'NETCLIENT',
                                'result': 'NOERR',
                                'list_type': 'UPDATE',
                                'list_num': 1,
                                'list_key_name': 'pid',
                                'list_data': [pitem],
                            })
            return {
                'msgid': 'CMD_SET_GUEST',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_LOST_GUEST':
            # Verified string @ /EBOOT.ELF 0x022862d4
            with self.lock:
                player['has_guest'] = 'NO'
                player['guest_info'] = None
                player.setdefault('qm_profile', {})['has_guestplayer'] = 'NO'
                rm = self._get_player_room(player)
                if rm:
                    idx = rm['players'].index(player['pid']) if player['pid'] in rm['players'] else 0
                    side = str((rm.get('entry_map') or {}).get(player['pid'], {}).get('side') or ('HOME' if idx == 0 else 'AWAY'))
                    pitem = self._build_roomplayer_item(player, idx, rm['owner_pid'], side=side)
                    for mpid in rm['players']:
                        if mpid == player['pid']:
                            continue
                        peer = self.pid_info.get(mpid)
                        if peer and peer.get('ip'):
                            self.pending_pushes.setdefault(peer['ip'], []).append({
                                'msgid': 'CMD_REQWATCHL_ROOMPLAYERLIST_NTL',
                                'rqid': int(peer.get('roomplayerlist_watch_rqid', 1)),
                                'client': 'NETCLIENT',
                                'result': 'NOERR',
                                'list_type': 'UPDATE',
                                'list_num': 1,
                                'list_key_name': 'pid',
                                'list_data': [pitem],
                            })
            return {
                'msgid': 'CMD_LOST_GUEST',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_REQWATCH_BLOCK':
            return {
                'msgid': 'CMD_REQWATCH_BLOCK',
                'rqid': rqid,
                'result': 'NOERR',
                'block': {
                    'block_id': 1,
                    'block_user_count': len(self.pid_info),
                },
            }

        if msgid == 'CMD_GET_GAMERELAY':
            resp = {
                'msgid': 'CMD_GET_GAMERELAY',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'game_sycom': 'P2P',
            }
            # Team Play 11v11 uses game_sycom='P2P' with a nested 'gamerelay' object
            # (verified directly from teamplay_komunitas.pcap frames #44 and #89).
            # Friendly 1v1 and Quick Match keep the proven P2P response without any relay object.
            if self._is_teamplay_session(player):
                advertise_ip = self.resolve_ip_for_client(client_ip)
                resp['game_sycom'] = 'P2P'
                resp['gamerelay'] = {
                    'gamerelay_index': _to_int(rpc.get('gamerelay_index'), 0),
                    'grid': _to_int(rpc.get('grid'), 1) or 1,
                    'ip_addr': str(rpc.get('ip_addr') or advertise_ip),
                    'port': _to_int(rpc.get('port'), 3479) or 3479,
                    'sg_identifier': str(rpc.get('sg_identifier') or ''),
                }
            return resp

        if msgid == 'CMD_GET_GAMERELAY_QUALITYCHECKLIST':
            # Verified in /EBOOT.ELF req=0x0153e4a0 resp=0x0153e8ec (.rodata 0x022f4000..0x022f4134).
            # Default safe mode (enable_gamerelay_quality_probe=False) keeps quality_check_data_list=[]
            # so live PS3 consoles never stall probing UDP 3479 if RTC differs from server time.
            qlist = self.teamplay.get_gamerelay_quality_list(int(player['pid']))
            if self.enable_gamerelay_quality_probe:
                advertise_ip = self.resolve_ip_for_client(client_ip)
                qc_data_list = [
                    {
                        'gamerelay_index': 0,
                        'ip_addr': advertise_ip,
                        'port': 3479,
                        'sg_identifier': '',
                        'grid': 1,
                    }
                ]
                if not qlist:
                    qlist = [
                        {
                            'gamerelay_index': 0,
                            'quality': DEFAULT_GAMERELAY_QUALITY,
                            'last_update': now,
                        }
                    ]
            else:
                qc_data_list = []
            return {
                'msgid': 'CMD_GET_GAMERELAY_QUALITYCHECKLIST',
                'rqid': rqid,
                'result': 'NOERR',
                'quality_check_data_list': qc_data_list,
                'quality_check_data_num': len(qc_data_list),
                'quality_threshold_1': GAMERELAY_QUALITY_THRESHOLD_1,
                'quality_threshold_2': GAMERELAY_QUALITY_THRESHOLD_2,
                'quality_list': qlist,
                'quality_list_num': len(qlist),
            }

        if msgid == 'CMD_SET_GAMERELAY_QUALITY':
            # Verified in /EBOOT.ELF req=0x015dfde0 resp=0x015e078c (.rodata 0x022fd288..0x022fd2a8)
            self.teamplay.set_gamerelay_quality(int(player['pid']), rpc.get('quality_list'))
            return {
                'msgid': 'CMD_SET_GAMERELAY_QUALITY',
                'rqid': rqid,
                'result': 'NOERR',
            }

        if msgid == 'CMD_SET_GAMERELAY_MATCH_QUALITY':
            # Verified in /EBOOT.ELF req=0x015df494 resp=0x015df94c (.rodata 0x022fd23c)
            self.teamplay.record_gamerelay_match_quality(int(player['pid']), rpc.get('match_quality', ''))
            return {
                'msgid': 'CMD_SET_GAMERELAY_MATCH_QUALITY',
                'rqid': rqid,
                'result': 'NOERR',
            }

        if msgid == 'CMD_SET_GAMERELAY_ERROR':
            logger.warning(
                '[CMD_SET_GAMERELAY_ERROR] pid=%s ip=%s room_id=%s rpc=%r',
                player.get('pid'), client_ip, player.get('room_id'), rpc,
            )
            with self.lock:
                sess = self._get_active_session_unlocked(player)
                if sess and not sess.get('is_quickmatch') and sess.get('status') != 'WAITING':
                    sess['status'] = 'WAITING'
                    sess['game_phase'] = 'WAIT'
                    self._push_block_match_list_unlocked('DEL', sess)
                    for mpid in sess.get('players', []):
                        prev_side = sess.get('entry_map', {}).get(mpid, {}).get('side', 'HOME')
                        sess.setdefault('entry_map', {})[mpid] = {'entry': 'FALSE', 'side': prev_side}
                    entries = self._build_room_entries(sess, player['pid'])
                    for mpid in sess.get('players', []):
                        peer = self.pid_info.get(mpid)
                        if peer and peer.get('ip'):
                            self.pending_pushes.setdefault(peer['ip'], []).append({
                                'msgid': 'CMD_WATCH_ENTRY_GAME',
                                'rqid': 1,
                                'client': 'NETCLIENT',
                                'result': 'NOERR',
                                'entry_count': len(entries),
                                'entrygame': entries,
                            })
                            self.pending_pushes.setdefault(peer['ip'], []).append({
                                'msgid': 'CMD_WATCH_ROOMSTATE',
                                'rqid': 1,
                                'client': 'NETCLIENT',
                                'result': 'NOERR',
                                'event': 'StateChanged',
                                'owner_pid': int(sess['owner_pid']),
                                'state': 'WAITING',
                            })
                    self._push_roomlist_watch_unlocked('UPDATE', self._build_roomlist_item(sess), room=sess)
            return {
                'msgid': 'CMD_SET_GAMERELAY_ERROR',
                'rqid': rqid,
                'client': str(rpc.get('client') or 'NETCLIENT'),
                'result': 'NOERR',
            }

        if msgid == 'CMD_CREATEJOIN_ROOM':
            with self.lock:
                room_id = self.next_room_id
                self.next_room_id += 1
                room_name = str(rpc.get('name') or f"Room {player['name']}")
                max_p = _to_int(rpc.get('max_players'), 2) or 2
                password = str(rpc.get('password') or '')
                initial_env: Dict[str, Any] = {
                    'gametime': 10,
                    'pkOnOff': 'ON',
                }
                if isinstance(rpc.get('game_env'), dict):
                    initial_env.update({str(k): v for k, v in rpc['game_env'].items() if v is not None})
                room = {
                    'room_id': room_id,
                    'room_number': room_id,
                    'name': room_name,
                    'lobby_id': _to_int(player.get('lobby_id'), 0),
                    'block_id': _to_int(player.get('block_id'), 0),
                    'owner_pid': player['pid'],
                    'owner_name': player['name'],
                    'owner_lang': player.get('lang', 'US'),
                    'max_players': max_p,
                    'room_mode': 'teamplay' if (max_p > 2 or self._is_teamplay_session(player)) else 'friendly',
                    'is_passwd': 'YES' if password else 'NO',
                    'password': password,
                    'is_invite_limit': str(rpc.get('is_invite_limit') or 'NO'),
                    'enable_guest': str(rpc.get('enable_guest') or 'NO'),
                    'vs_com': str(rpc.get('vs_com') or 'NO'),
                    'is_original_player': str(rpc.get('use_original_player') or 'NO'),
                    'is_anyplayers': str(rpc.get('is_anyplayers') or 'NO'),
                    'is_select_gk': str(rpc.get('is_select_gk') or 'NO'),
                    'auto_start_num': _to_int(rpc.get('auto_start_num'), 0),
                    'game_rating_limit': str(rpc.get('game_rating_limit') or 'NONE'),
                    'status': 'WAITING',
                    'game_phase': 'WAIT',
                    'players': [player['pid']],
                    'entry_map': {player['pid']: {'entry': 'FALSE', 'side': 'HOME'}},
                    'kicked_pids': set(),
                    'side_leaders': {},
                    'match_id': self.next_match_id,
                    'gameenv': initial_env,
                }
                self.next_match_id += 1
                self.rooms[room_id] = room
                player['room_id'] = room_id
                room_item = self._build_roomlist_item(room)
                self._push_roomlist_watch_unlocked('ADD', room_item, room=room)

            return {
                'msgid': 'CMD_CREATEJOIN_ROOM',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'room_id': room_id,
            }

        if msgid == 'CMD_JOIN_ROOM_NTL':
            req_rid = _to_int(rpc.get('room_id'), 0)
            with self.lock:
                room_id = req_rid if req_rid > 0 else next(iter(self.rooms.keys()), 0)
                room = self.rooms.get(room_id)
                if room is None:
                    player['room_id'] = 0
                    if room_id > 0:
                        self.pending_pushes.setdefault(client_ip, []).append({
                            'msgid': 'CMD_REQWATCHL_ROOMLIST',
                            'rqid': int(player.get('roomlist_watch_rqid', 1)),
                            'client': 'NETCLIENT',
                            'result': 'NOERR',
                            'list_type': 'DEL',
                            'list_num': 1,
                            'list_key_name': 'room_id',
                            'list_data': [{'room_id': int(room_id)}],
                        })
                    return {
                        'msgid': 'CMD_JOIN_ROOM_NTL',
                        'rqid': rqid,
                        'client': 'NETCLIENT',
                        'result': 'ERR_ROOMNOTFOUND',
                    }
                if player['pid'] in (room.get('kicked_pids') or set()):
                    return {
                        'msgid': 'CMD_JOIN_ROOM_NTL',
                        'rqid': rqid,
                        'client': 'NETCLIENT',
                        'result': 'ERR_JOINKICKEDROOM',
                    }
                if (
                    room.get('is_passwd') == 'YES'
                    and room.get('password')
                    and player['pid'] not in room['players']
                    and str(rpc.get('password') or '') != str(room['password'])
                ):
                    return {
                        'msgid': 'CMD_JOIN_ROOM_NTL',
                        'rqid': rqid,
                        'client': 'NETCLIENT',
                        'result': 'ERR_PASSWDINCORRECT',
                    }
                if (
                    player['pid'] not in room['players']
                    and len(room['players']) >= int(room.get('max_players') or 2)
                ):
                    return {
                        'msgid': 'CMD_JOIN_ROOM_NTL',
                        'rqid': rqid,
                        'client': 'NETCLIENT',
                        'result': 'ERR_ROOMISFULL',
                    }
                if self._is_teamplay_room(room) and player['pid'] not in room['players']:
                    rlim = str(room.get('game_rating_limit') or 'NONE').strip().upper()
                    border = 0
                    if rlim == 'NORMAL':
                        border = TEAMLOBBY_GAME_RATING_BORDER_NORMAL
                    elif rlim == 'HARD':
                        border = TEAMLOBBY_GAME_RATING_BORDER_HARD
                    if border > 0:
                        p_rating, _ = self.teamplay.get_player_overall_rating(int(player['pid']))
                        if p_rating < border:
                            return {
                                'msgid': 'CMD_JOIN_ROOM_NTL',
                                'rqid': rqid,
                                'client': 'NETCLIENT',
                                'result': 'ERR_RATING_NOTMET',
                            }
                is_new_joiner = False
                # Guard against stale SETENV/entry=TRUE from a previous match when host is alone
                if len(room['players']) <= 1 and room.get('status') != 'WAITING':
                    room['status'] = 'WAITING'
                    room['game_phase'] = 'WAIT'
                    for mpid in room['players']:
                        room.setdefault('entry_map', {})[mpid] = {
                            'entry': 'FALSE',
                            'side': room.get('entry_map', {}).get(mpid, {}).get('side', 'HOME'),
                        }
                if player['pid'] not in room['players']:
                    room['players'].append(player['pid'])
                    is_new_joiner = True
                room.setdefault('entry_map', {})[player['pid']] = {'entry': 'FALSE', 'side': 'AWAY'}
                player['room_id'] = room_id
                owner_pid = room['owner_pid']
                owner = self.pid_info.get(owner_pid, player)

                entries = self._build_room_entries(room, player['pid'])
                room_item = self._build_roomlist_item(room)
                joiner_idx = room['players'].index(player['pid'])
                joiner_side = str((room.get('entry_map') or {}).get(player['pid'], {}).get('side') or 'AWAY')
                joiner_pitem = self._build_roomplayer_item(player, joiner_idx, owner_pid, side=joiner_side)

                # Pushes to joiner (matched to trafikomunitas.pcap rqid=74)
                self.pending_pushes.setdefault(client_ip, []).append({
                    'msgid': 'CMD_WATCH_ENTRY_GAME',
                    'rqid': 1,
                    'client': 'NETCLIENT',
                    'result': 'NOERR',
                    'entry_count': len(entries),
                    'entrygame': entries,
                })
                self.pending_pushes.setdefault(client_ip, []).append({
                    'msgid': 'CMD_REQWATCHL_ROOMLIST',
                    'rqid': int(player.get('roomlist_watch_rqid', 1)),
                    'client': 'NETCLIENT',
                    'result': 'NOERR',
                    'list_type': 'UPDATE',
                    'list_num': 1,
                    'list_key_name': 'room_id',
                    'list_data': [room_item],
                })
                # In Friendly 1v1 (trafikomunitas.pcap rqid=74), push CMD_WATCH_DECIDE_GAMEENV
                # on join. In Team Play (11v11), pushing it immediately on room join forces
                # the joining PS3 straight into Select Side before the host starts the match.
                if not self._is_teamplay_session(player):
                    self.pending_pushes.setdefault(client_ip, []).append({
                        'msgid': 'CMD_WATCH_DECIDE_GAMEENV',
                        'rqid': 1,
                        'client': 'NETCLIENT',
                        'result': 'NOERR',
                        'game_env': dict(room['gameenv']),
                    })
                player['watching_roomlist'] = False

                # Real-time cross-PS3 pushes to existing room member(s) (e.g. PS3 #1 Room Owner)
                if is_new_joiner:
                    is_tp_room = self._is_teamplay_room(room)
                    if is_tp_room:
                        # Defer CMD_WATCH_ENTRY_GAME to existing Team Play peers until the
                        # joiner calls CMD_REQWATCHL_ROOMPLAYERLIST_NTL (after CMD_GET_GAMERELAY
                        # and UDP 3479 connect), avoiding premature CMD_SET_GAMEMEMBER -> XWSF143.
                        room.setdefault('pending_entry_notify_pids', set()).add(player['pid'])
                    for mpid in room['players']:
                        if mpid == player['pid']:
                            continue
                        peer = self.pid_info.get(mpid)
                        if not peer or not peer.get('ip'):
                            continue
                        peer_ip = peer['ip']
                        self.pending_pushes.setdefault(peer_ip, []).append({
                            'msgid': 'CMD_REQWATCHL_ROOMPLAYERLIST_NTL',
                            'rqid': int(peer.get('roomplayerlist_watch_rqid', 1)),
                            'client': 'NETCLIENT',
                            'result': 'NOERR',
                            'list_type': 'ADD',
                            'list_num': 1,
                            'list_key_name': 'pid',
                            'list_data': [joiner_pitem],
                        })
                        if not is_tp_room:
                            self.pending_pushes.setdefault(peer_ip, []).append({
                                'msgid': 'CMD_WATCH_ENTRY_GAME',
                                'rqid': 1,
                                'client': 'NETCLIENT',
                                'result': 'NOERR',
                                'entry_count': len(entries),
                                'entrygame': entries,
                            })

                self._push_roomlist_watch_unlocked('UPDATE', room_item, exclude_ips=(client_ip,), room=room)
                room_stat_str = str(room.get('status') or 'WAITING')

            return {
                'msgid': 'CMD_JOIN_ROOM_NTL',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'room_stat': room_stat_str,
                'room_owner': {
                    'name': str(owner['name']),
                    'pid': int(owner['pid']),
                    'xuid': 0,
                    'xuid_one': 'NotImplement',
                    'psn_user_id': make_default_psn_user_id(owner['pid'], owner['name']),
                    'host_addr': owner['host_addr'],
                    'reflexive_addr': owner['reflexive_addr'],
                    'relayed_addr': owner['relayed_addr'],
                    'ntl_nat_type': int(owner.get('ntl_nat_type', 270532785)),
                    'npid': owner.get('npid') or make_default_npid(owner['name']),
                },
            }

        if msgid == 'CMD_LEAVE_ROOM':
            with self.lock:
                rid = player.get('room_id', 0)
                if rid in self.rooms:
                    rm = self.rooms[rid]
                    old_owner_pid = rm['owner_pid']
                    leaver_idx = rm['players'].index(player['pid']) if player['pid'] in rm['players'] else 0
                    leaver_side = str((rm.get('entry_map') or {}).get(player['pid'], {}).get('side') or ('HOME' if leaver_idx == 0 else 'AWAY'))
                    leaver_pitem = self._build_roomplayer_item(player, leaver_idx, old_owner_pid, side=leaver_side)
                    if player['pid'] in rm['players']:
                        rm['players'].remove(player['pid'])
                    rm.get('entry_map', {}).pop(player['pid'], None)
                    rm.get('pending_entry_notify_pids', set()).discard(player['pid'])

                    if not rm['players']:
                        was_active = rm.get('status') in ('SETENV', 'PLAYING', 'DATASYNC')
                        del_item = self._build_roomlist_item(rm)
                        del self.rooms[rid]
                        self._push_roomlist_watch_unlocked('DEL', del_item, room=rm)
                        if was_active:
                            self._push_block_match_list_unlocked('DEL', rm)
                        if player.get('roomlist_watch_rqid') and not player.get('watching_roomlist'):
                            self.pending_pushes.setdefault(client_ip, []).append({
                                'msgid': 'CMD_REQWATCHL_ROOMLIST',
                                'rqid': int(player.get('roomlist_watch_rqid', 1)),
                                'client': 'NETCLIENT',
                                'result': 'NOERR',
                                'list_type': 'DEL',
                                'list_num': 1,
                                'list_key_name': 'room_id',
                                'list_data': [del_item],
                            })
                        for other in self.pid_info.values():
                            oip = other.get('ip')
                            if (
                                oip
                                and oip != client_ip
                                and int(other.get('room_id') or 0) == 0
                                and other.get('roomlist_watch_rqid')
                                and not other.get('watching_roomlist')
                            ):
                                self.pending_pushes.setdefault(oip, []).append({
                                    'msgid': 'CMD_REQWATCHL_ROOMLIST',
                                    'rqid': int(other.get('roomlist_watch_rqid', 1)),
                                    'client': 'NETCLIENT',
                                    'result': 'NOERR',
                                    'list_type': 'DEL',
                                    'list_num': 1,
                                    'list_key_name': 'room_id',
                                    'list_data': [del_item],
                                })
                    else:
                        owner_changed = False
                        new_owner_pitem = None
                        if rm['owner_pid'] == player['pid']:
                            rm['owner_pid'] = rm['players'][0]
                            new_owner = self.pid_info.get(rm['owner_pid'], player)
                            rm['owner_name'] = new_owner['name']
                            rm['owner_lang'] = new_owner.get('lang', 'US')
                            owner_changed = True
                            new_owner_side = str((rm.get('entry_map') or {}).get(rm['owner_pid'], {}).get('side') or 'HOME')
                            new_owner_pitem = self._build_roomplayer_item(new_owner, 0, rm['owner_pid'], side=new_owner_side)
                        was_active = rm.get('status') in ('SETENV', 'PLAYING', 'DATASYNC')
                        rm['status'] = 'WAITING'
                        if was_active:
                            self._push_block_match_list_unlocked('DEL', rm)
                        entries = self._build_room_entries(rm, rm['players'][0])
                        upd_item = self._build_roomlist_item(rm)
                        for mpid in rm['players']:
                            peer = self.pid_info.get(mpid)
                            if not peer or not peer.get('ip'):
                                continue
                            peer_ip = peer['ip']
                            self.pending_pushes.setdefault(peer_ip, []).append({
                                'msgid': 'CMD_REQWATCHL_ROOMPLAYERLIST_NTL',
                                'rqid': int(peer.get('roomplayerlist_watch_rqid', 1)),
                                'client': 'NETCLIENT',
                                'result': 'NOERR',
                                'list_type': 'DEL',
                                'list_num': 1,
                                'list_key_name': 'pid',
                                'list_data': [leaver_pitem],
                            })
                            self.pending_pushes.setdefault(peer_ip, []).append({
                                'msgid': 'CMD_WATCH_ENTRY_GAME',
                                'rqid': 1,
                                'client': 'NETCLIENT',
                                'result': 'NOERR',
                                'entry_count': len(entries),
                                'entrygame': entries,
                            })
                            if owner_changed:
                                if new_owner_pitem is not None:
                                    self.pending_pushes.setdefault(peer_ip, []).append({
                                        'msgid': 'CMD_REQWATCHL_ROOMPLAYERLIST_NTL',
                                        'rqid': int(peer.get('roomplayerlist_watch_rqid', 1)),
                                        'client': 'NETCLIENT',
                                        'result': 'NOERR',
                                        'list_type': 'UPDATE',
                                        'list_num': 1,
                                        'list_key_name': 'pid',
                                        'list_data': [new_owner_pitem],
                                    })
                                self.pending_pushes.setdefault(peer_ip, []).append({
                                    'msgid': 'CMD_WATCH_ROOMSTATE',
                                    'rqid': 1,
                                    'client': 'NETCLIENT',
                                    'result': 'NOERR',
                                    'event': 'OwnerChanged',
                                    'owner_pid': int(rm['owner_pid']),
                                    'state': str(rm['status']),
                                })
                        player['room_id'] = 0
                        player['watching_roomlist'] = bool(player.get('roomlist_watch_rqid'))
                        self._push_roomlist_watch_unlocked('UPDATE', upd_item, room=rm)
                else:
                    self._cleanup_quickmatch_unlocked(player['pid'], unpair_opponent=True)
                player['room_id'] = 0
                player['watching_roomlist'] = bool(player.get('roomlist_watch_rqid'))
            return {
                'msgid': 'CMD_LEAVE_ROOM',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_SEND_KICK_REQUEST':
            # Verified error strings in /EBOOT.ELF 0x0227f958..0x0227f9dc & push Kicked @ 0x022ff72c
            target_pid = (
                _to_int(rpc.get('target_pid'), 0)
                or _to_int(rpc.get('kick_pid'), 0)
                or _to_int(rpc.get('pid'), 0)
            )
            with self.lock:
                rid = int(player.get('room_id') or 0)
                rm = self.rooms.get(rid)
                if rm is None:
                    return {
                        'msgid': 'CMD_SEND_KICK_REQUEST',
                        'rqid': rqid,
                        'client': 'NETCLIENT',
                        'result': 'ERR_ROOMNOTFOUND',
                    }
                if int(player['pid']) != int(rm['owner_pid']):
                    return {
                        'msgid': 'CMD_SEND_KICK_REQUEST',
                        'rqid': rqid,
                        'client': 'NETCLIENT',
                        'result': 'ERR_SELECTROOMOWNER',
                    }
                if target_pid <= 0:
                    return {
                        'msgid': 'CMD_SEND_KICK_REQUEST',
                        'rqid': rqid,
                        'client': 'NETCLIENT',
                        'result': 'ERR_DIFFROOMUSER',
                    }
                if target_pid == int(player['pid']):
                    return {
                        'msgid': 'CMD_SEND_KICK_REQUEST',
                        'rqid': rqid,
                        'client': 'NETCLIENT',
                        'result': 'ERR_SELECTOWN',
                    }
                if target_pid == int(rm['owner_pid']):
                    return {
                        'msgid': 'CMD_SEND_KICK_REQUEST',
                        'rqid': rqid,
                        'client': 'NETCLIENT',
                        'result': 'ERR_SELECTROOMOWNER',
                    }
                if target_pid not in rm['players']:
                    return {
                        'msgid': 'CMD_SEND_KICK_REQUEST',
                        'rqid': rqid,
                        'client': 'NETCLIENT',
                        'result': 'ERR_DIFFROOMUSER',
                    }
                if str(rm.get('status') or 'WAITING').upper() != 'WAITING':
                    return {
                        'msgid': 'CMD_SEND_KICK_REQUEST',
                        'rqid': rqid,
                        'client': 'NETCLIENT',
                        'result': 'ERR_EXISTINGAMEUSER',
                    }

                rm.setdefault('kicked_pids', set()).add(target_pid)
                target_idx = rm['players'].index(target_pid)
                target_side = str((rm.get('entry_map') or {}).get(target_pid, {}).get('side') or 'AWAY')
                target_info = self.pid_info.get(target_pid)
                target_pitem = (
                    self._build_roomplayer_item(target_info, target_idx, rm['owner_pid'], side=target_side)
                    if target_info
                    else None
                )
                rm['players'].remove(target_pid)
                rm.get('entry_map', {}).pop(target_pid, None)
                rm.get('pending_entry_notify_pids', set()).discard(target_pid)
                if target_info:
                    target_info['room_id'] = 0
                    target_info['watching_roomlist'] = bool(target_info.get('roomlist_watch_rqid'))
                    if target_info.get('ip'):
                        self.pending_pushes.setdefault(target_info['ip'], []).append({
                            'msgid': 'CMD_WATCH_ROOMSTATE',
                            'rqid': 1,
                            'client': 'NETCLIENT',
                            'result': 'NOERR',
                            'event': 'Kicked',
                            'owner_pid': int(rm['owner_pid']),
                            'state': str(rm['status']),
                        })
                entries = self._build_room_entries(rm, rm['owner_pid'])
                upd_item = self._build_roomlist_item(rm)
                for mpid in rm['players']:
                    peer = self.pid_info.get(mpid)
                    if not peer or not peer.get('ip'):
                        continue
                    peer_ip = peer['ip']
                    if target_pitem is not None:
                        self.pending_pushes.setdefault(peer_ip, []).append({
                            'msgid': 'CMD_REQWATCHL_ROOMPLAYERLIST_NTL',
                            'rqid': int(peer.get('roomplayerlist_watch_rqid', 1)),
                            'client': 'NETCLIENT',
                            'result': 'NOERR',
                            'list_type': 'DEL',
                            'list_num': 1,
                            'list_key_name': 'pid',
                            'list_data': [target_pitem],
                        })
                    self.pending_pushes.setdefault(peer_ip, []).append({
                        'msgid': 'CMD_WATCH_ENTRY_GAME',
                        'rqid': 1,
                        'client': 'NETCLIENT',
                        'result': 'NOERR',
                        'entry_count': len(entries),
                        'entrygame': entries,
                    })
                self._push_roomlist_watch_unlocked('UPDATE', upd_item, room=rm)
            return {
                'msgid': 'CMD_SEND_KICK_REQUEST',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_SET_ROOM_OPTION':
            with self.lock:
                rid = _to_int(rpc.get('room_id'), 0) or player.get('room_id', 0)
                rm = self.rooms.get(rid)
                if rm:
                    if rpc.get('name'):
                        rm['name'] = str(rpc['name'])
                    if rpc.get('max_players') is not None:
                        rm['max_players'] = _to_int(rpc.get('max_players'), rm['max_players'])
                        rm['room_mode'] = 'teamplay' if int(rm['max_players']) > 2 else 'friendly'
                    if 'password' in rpc:
                        pw = str(rpc.get('password') or '')
                        rm['password'] = pw
                        rm['is_passwd'] = 'YES' if pw else 'NO'
                    if 'is_invite_limit' in rpc and rpc.get('is_invite_limit') is not None:
                        rm['is_invite_limit'] = str(rpc['is_invite_limit'])
                    if 'is_anyplayers' in rpc and rpc.get('is_anyplayers') is not None:
                        rm['is_anyplayers'] = str(rpc['is_anyplayers'])
                    if 'is_select_gk' in rpc and rpc.get('is_select_gk') is not None:
                        rm['is_select_gk'] = str(rpc['is_select_gk'])
                    if 'auto_start_num' in rpc and rpc.get('auto_start_num') is not None:
                        rm['auto_start_num'] = _to_int(rpc.get('auto_start_num'), rm.get('auto_start_num', 0))
                    if 'vs_com' in rpc and rpc.get('vs_com') is not None:
                        rm['vs_com'] = str(rpc['vs_com'])
                    if 'use_original_player' in rpc and rpc.get('use_original_player') is not None:
                        rm['is_original_player'] = str(rpc['use_original_player'])
                    if 'game_rating_limit' in rpc and rpc.get('game_rating_limit') is not None:
                        rm['game_rating_limit'] = str(rpc['game_rating_limit'])
                    self._push_roomlist_watch_unlocked('UPDATE', self._build_roomlist_item(rm), room=rm)
            return {
                'msgid': 'CMD_SET_ROOM_OPTION',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_REQWATCHL_ROOMLIST':
            with self.lock:
                player['watching_roomlist'] = True
                player['roomlist_watch_rqid'] = rqid
                list_data = [
                    self._build_roomlist_item(rm)
                    for rm in self.rooms.values()
                    if self._room_visible_to_player(rm, player)
                ]

            return {
                'msgid': 'CMD_REQWATCHL_ROOMLIST',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'list_type': 'ADD',
                'list_num': len(list_data),
                'list_key_name': 'room_id',
                'list_data': list_data,
            }

        if msgid == 'CMD_REQWATCHL_ROOMPLAYERLIST_NTL':
            rid = _to_int(rpc.get('room_id'), 0) or _to_int(player.get('room_id'), 0)
            with self.lock:
                rm = self.rooms.get(rid)
                pids = list(rm['players']) if rm else [player['pid']]
                owner_pid = rm['owner_pid'] if rm else player['pid']
                entry_map = (rm.get('entry_map') or {}) if rm else {}
                plist = [
                    self._build_roomplayer_item(
                        self.pid_info.get(mpid, player),
                        idx,
                        owner_pid,
                        side=str(entry_map.get(mpid, {}).get('side') or ('HOME' if idx == 0 else 'AWAY')),
                    )
                    for idx, mpid in enumerate(pids)
                ]
                in_this_room = (player.get('room_id') == rid and rid != 0)
                if in_this_room and rm is not None:
                    player['roomplayerlist_watch_rqid'] = rqid
                    # In Team Play, release the deferred CMD_WATCH_ENTRY_GAME push to existing
                    # room peers once the joiner has finished connecting and asks for player list.
                    if self._is_teamplay_room(rm):
                        pending_notify = rm.get('pending_entry_notify_pids')
                        if pending_notify and player['pid'] in pending_notify:
                            pending_notify.discard(player['pid'])
                            entries = self._build_room_entries(rm, player['pid'])
                            for mpid in rm['players']:
                                if mpid == player['pid']:
                                    continue
                                peer = self.pid_info.get(mpid)
                                if peer and peer.get('ip'):
                                    self.pending_pushes.setdefault(peer['ip'], []).append({
                                        'msgid': 'CMD_WATCH_ENTRY_GAME',
                                        'rqid': 1,
                                        'client': 'NETCLIENT',
                                        'result': 'NOERR',
                                        'entry_count': len(entries),
                                        'entrygame': entries,
                                    })
                    # Creator skips CMD_JOIN_ROOM_NTL, so push initial CMD_WATCH_ENTRY_GAME when alone in room
                    if len(pids) == 1:
                        entries = self._build_room_entries(rm, player['pid'])
                        self.pending_pushes.setdefault(client_ip, []).append({
                            'msgid': 'CMD_WATCH_ENTRY_GAME',
                            'rqid': 1,
                            'client': 'NETCLIENT',
                            'result': 'NOERR',
                            'entry_count': len(entries),
                            'entrygame': entries,
                        })

            return {
                'msgid': 'CMD_REQWATCHL_ROOMPLAYERLIST_NTL',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'list_type': 'ADD',
                'list_num': len(plist),
                'list_key_name': 'pid',
                'list_data': plist,
            }

        if msgid == 'CMD_WATCH_ROOMSTATE':
            with self.lock:
                sess = self._get_active_session_unlocked(player)
                return {
                    'msgid': 'CMD_WATCH_ROOMSTATE',
                    'rqid': rqid,
                    'client': 'NETCLIENT',
                    'result': 'NOERR',
                    'event': 'StateChanged',
                    'owner_pid': int(sess['owner_pid']) if sess else int(player['pid']),
                    'state': str(sess['status']) if sess else 'WAITING',
                }

        # ------------------------------------------------------------------
        # 4. P2P ENDPOINT EXCHANGE & MATCH COORDINATION
        # ------------------------------------------------------------------
        if msgid == 'CMD_SEND_IPANDPORT_NTL':
            parsed_host = _extract_addr_dict(rpc.get('host_addr'))
            parsed_refl = _extract_addr_dict(rpc.get('reflexive_addr'))
            parsed_relay = _extract_addr_dict(rpc.get('relayed_addr'))
            if parsed_host:
                player['host_addr'] = parsed_host
            if parsed_refl:
                player['reflexive_addr'] = parsed_refl
            if parsed_relay:
                player['relayed_addr'] = parsed_relay
            if 'ntl_nat_type' in rpc:
                player['ntl_nat_type'] = int(rpc['ntl_nat_type'])
            return {
                'msgid': 'CMD_SEND_IPANDPORT_NTL',
                'rqid': rqid,
                'result': 'NOERR',
            }

        if msgid == 'CMD_GET_IPANDPORT_NTL':
            target_pid = (
                _to_int(rpc.get('target_pid'), 0)
                or _to_int(rpc.get('pid'), 0)
                or player['pid']
            )
            if target_pid == player['pid']:
                # Look up opponent in same room or quickmatch pair
                with self.lock:
                    sess = self._get_active_session_unlocked(player)
                    if sess:
                        for mpid in sess['players']:
                            if mpid != player['pid']:
                                target_pid = mpid
                                break
            peer = self.pid_info.get(target_pid, player)
            return {
                'msgid': 'CMD_GET_IPANDPORT_NTL',
                'rqid': rqid,
                'result': 'NOERR',
                'host_addr': peer['host_addr'],
                'reflexive_addr': peer['reflexive_addr'],
                'relayed_addr': peer['relayed_addr'],
                'ntl_nat_type': int(peer.get('ntl_nat_type', 1)),
                'pid': int(peer['pid']),
            }

        if msgid == 'CMD_ENTRY_GAME':
            entry_str = str(rpc.get('entry') or 'FALSE')
            side_str = str(rpc.get('side') or 'HOME')
            with self.lock:
                sess = self._get_active_session_unlocked(player)
                if sess:
                    sess.setdefault('entry_map', {})[player['pid']] = {
                        'entry': entry_str,
                        'side': side_str,
                    }
                    entries = self._build_room_entries(sess, player['pid'])
                    for mpid in sess['players']:
                        peer = self.pid_info.get(mpid)
                        if peer and peer.get('ip'):
                            self.pending_pushes.setdefault(peer['ip'], []).append({
                                'msgid': 'CMD_WATCH_ENTRY_GAME',
                                'rqid': 1,
                                'client': 'NETCLIENT',
                                'result': 'NOERR',
                                'entry_count': len(entries),
                                'entrygame': entries,
                            })
            return {
                'msgid': 'CMD_ENTRY_GAME',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'entryflag': entry_str,
                'gameNum': 0,
            }

        if msgid in ('CMD_GET_ENTRY_GAME', 'CMD_WATCH_ENTRY_GAME'):
            with self.lock:
                sess = self._get_active_session_unlocked(player)
                entries = self._build_room_entries(sess, player['pid'])
            return {
                'msgid': msgid,
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'entry_count': len(entries),
                'entrygame': entries,
            }

        if msgid == 'CMD_SEND_SYSTEM_NOTICE':
            notice_data = str(rpc.get('data') or '')
            pid_list = rpc.get('pid_list') or []
            for raw_target in pid_list:
                tpid = _to_int(raw_target, 0)
                if tpid:
                    self._queue_push_pid(tpid, {
                        'msgid': 'CMD_WATCH_SYSTEM_NOTICE',
                        'rqid': rqid,
                        'client': 'NETCLIENT',
                        'result': 'NOERR',
                        'data': notice_data,
                    })
            return {
                'msgid': 'CMD_SEND_SYSTEM_NOTICE',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_SEND_NOTICE':
            notice_data = str(rpc.get('data') or '')
            raw_targets = rpc.get('pid_list')
            logger.info(
                '[CMD_SEND_NOTICE] sender_pid=%s sender_ip=%s pid_list_raw=%r data=%r',
                player.get('pid'), client_ip, raw_targets, notice_data,
            )
            with self.lock:
                if isinstance(raw_targets, list) and raw_targets:
                    # Verified in /EBOOT.ELF (0x00c22d10): CMD_WATCH_NOTICE receiver is the
                    # sole setter of room_data+0xb0 = 1 (is_countdown_active). Host explicitly
                    # includes its own PID in pid_list when self-delivery is required (e.g.
                    # MOMROOM_START_COUNTDOWN), whereas peer-only notices omit sender PID.
                    seen_pids = set()
                    targets = []
                    for x in raw_targets:
                        tpid = _to_int(x, 0)
                        if tpid and tpid not in seen_pids:
                            seen_pids.add(tpid)
                            targets.append(tpid)
                else:
                    sess = self._get_active_session_unlocked(player)
                    targets = [mpid for mpid in (sess['players'] if sess else []) if mpid != player['pid']]
                logger.info('[CMD_SEND_NOTICE] sender_pid=%s targets=%r', player.get('pid'), targets)
                for tpid in targets:
                    peer = self.pid_info.get(tpid)
                    if peer and peer.get('ip'):
                        target_ip = peer['ip']
                        logger.info(
                            '[CMD_SEND_NOTICE] sender_pid=%s target_pid=%s target_ip=%s',
                            player.get('pid'), tpid, target_ip,
                        )
                        if tpid != player['pid'] and target_ip == client_ip:
                            logger.warning(
                                '[CMD_SEND_NOTICE] target IP matches sender IP: sender_pid=%s sender_ip=%s target_pid=%s',
                                player.get('pid'), client_ip, tpid,
                            )
                        self.pending_pushes.setdefault(peer['ip'], []).append({
                            'msgid': 'CMD_WATCH_NOTICE',
                            'rqid': rqid,
                            'client': 'NETCLIENT',
                            'result': 'NOERR',
                            'data': notice_data,
                        })
                    else:
                        logger.warning(
                            '[CMD_SEND_NOTICE] target not found or has no IP: sender_pid=%s sender_ip=%s target_pid=%s peer=%r',
                            player.get('pid'), client_ip, tpid, peer,
                        )
            return {
                'msgid': 'CMD_SEND_NOTICE',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_SEND_TEXTCHAT':
            # Verified in /EBOOT.ELF 0x022fc7f8 (req: channel, statement, list_flg, list_pid)
            # and 0x01616ca0 / 0x022ff820 (CMD_WATCH_TEXTCHAT: channel, from_pid, name, statement)
            statement = str(rpc.get('statement') if rpc.get('statement') is not None else (rpc.get('text') or ''))
            channel = str(rpc.get('channel') or 'ROOM')
            raw_list_flg = rpc.get('list_flg')
            use_pid_list = str(raw_list_flg).strip().upper() in ('YES', 'TRUE', '1') or raw_list_flg is True or raw_list_flg == 1
            raw_list_pid = rpc.get('list_pid')
            with self.lock:
                if use_pid_list and isinstance(raw_list_pid, list) and raw_list_pid:
                    targets = [_to_int(x, 0) for x in raw_list_pid if _to_int(x, 0)]
                else:
                    sess = self._get_active_session_unlocked(player)
                    targets = list(sess['players']) if sess else [player['pid']]
                for tpid in targets:
                    peer = self.pid_info.get(tpid)
                    if peer and peer.get('ip'):
                        self.pending_pushes.setdefault(peer['ip'], []).append({
                            'msgid': 'CMD_WATCH_TEXTCHAT',
                            'rqid': 1,
                            'client': 'NETCLIENT',
                            'result': 'NOERR',
                            'channel': channel,
                            'from_pid': int(player['pid']),
                            'name': str(player['name']),
                            'statement': statement,
                        })
            return {
                'msgid': 'CMD_SEND_TEXTCHAT',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid in ('CMD_SET_GAMEMEMBER', 'CMD_SET_GAMEMEMBERENV'):
            with self.lock:
                sess = self._get_active_session_unlocked(player)
                if sess:
                    env_changed = False
                    if msgid == 'CMD_SET_GAMEMEMBERENV' and isinstance(rpc.get('envlist'), list):
                        # Verified in /EBOOT.ELF 0x015db294 (0x022fd004): envlist[{pid, side, sideLeader}]
                        for item in rpc['envlist']:
                            if not isinstance(item, dict):
                                continue
                            mpid = _to_int(item.get('pid'), 0)
                            side = str(item.get('side') or '').strip().upper()
                            side_leader = item.get('sideLeader')
                            if mpid > 0 and side:
                                em = sess.setdefault('entry_map', {}).setdefault(mpid, {'entry': 'FALSE', 'side': side})
                                em['side'] = side
                                env_changed = True
                            if mpid > 0 and (
                                str(side_leader).strip().upper() in ('YES', 'TRUE', '1')
                                or side_leader is True
                                or side_leader == 1
                            ):
                                sess.setdefault('side_leaders', {})[side or 'HOME'] = mpid
                                env_changed = True
                    status_changed = sess.get('status') != 'SETENV'
                    if status_changed:
                        if not sess.get('is_quickmatch'):
                            sess['match_id'] = self.next_match_id
                            self.next_match_id += 1
                        sess['status'] = 'SETENV'
                        for mpid in sess['players']:
                            peer = self.pid_info.get(mpid)
                            if peer and peer.get('ip'):
                                self.pending_pushes.setdefault(peer['ip'], []).append({
                                    'msgid': 'CMD_WATCH_ROOMSTATE',
                                    'rqid': 1,
                                    'client': 'NETCLIENT',
                                    'result': 'NOERR',
                                    'event': 'StateChanged',
                                    'owner_pid': int(sess['owner_pid']),
                                    'state': 'SETENV',
                                })
                    if (status_changed or env_changed) and not sess.get('is_quickmatch'):
                        self._push_roomlist_watch_unlocked('UPDATE', self._build_roomlist_item(sess), room=sess)
                    if status_changed and not sess.get('is_quickmatch'):
                        self._push_block_match_list_unlocked('ADD', sess)
            return {
                'msgid': msgid,
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_CHANGE_GAMEPHASE':
            phase = str(rpc.get('phase') or '')
            with self.lock:
                sess = self._get_active_session_unlocked(player)
                if sess:
                    sess['game_phase'] = phase
                    if player['pid'] == sess['owner_pid']:
                        if phase in ('SETENV', 'DATASYNC') and sess.get('status') != 'SETENV':
                            sess['status'] = 'SETENV'
                            for mpid in sess['players']:
                                peer = self.pid_info.get(mpid)
                                if peer and peer.get('ip'):
                                    self.pending_pushes.setdefault(peer['ip'], []).append({
                                        'msgid': 'CMD_WATCH_ROOMSTATE',
                                        'rqid': 1,
                                        'client': 'NETCLIENT',
                                        'result': 'NOERR',
                                        'event': 'StateChanged',
                                        'owner_pid': int(sess['owner_pid']),
                                        'state': 'SETENV',
                                    })
                            if not sess.get('is_quickmatch'):
                                self._push_roomlist_watch_unlocked('UPDATE', self._build_roomlist_item(sess), room=sess)
                                self._push_block_match_list_unlocked('ADD', sess)
                        elif phase == 'WAIT' and (
                            sess.get('status') != 'WAITING'
                            or any(
                                str(e.get('entry', 'FALSE')).upper() == 'TRUE'
                                for e in sess.get('entry_map', {}).values()
                            )
                        ):
                            was_active = sess.get('status') in ('SETENV', 'PLAYING', 'DATASYNC')
                            sess['status'] = 'WAITING'
                            sess['game_phase'] = 'WAIT'
                            for mpid in sess.get('players', []):
                                prev_side = sess.get('entry_map', {}).get(mpid, {}).get('side', 'HOME')
                                sess.setdefault('entry_map', {})[mpid] = {'entry': 'FALSE', 'side': prev_side}
                            entries = self._build_room_entries(sess, player['pid'])
                            for mpid in sess['players']:
                                peer = self.pid_info.get(mpid)
                                if peer and peer.get('ip'):
                                    self.pending_pushes.setdefault(peer['ip'], []).append({
                                        'msgid': 'CMD_WATCH_ENTRY_GAME',
                                        'rqid': 1,
                                        'client': 'NETCLIENT',
                                        'result': 'NOERR',
                                        'entry_count': len(entries),
                                        'entrygame': entries,
                                    })
                                    self.pending_pushes.setdefault(peer['ip'], []).append({
                                        'msgid': 'CMD_WATCH_ROOMSTATE',
                                        'rqid': 1,
                                        'client': 'NETCLIENT',
                                        'result': 'NOERR',
                                        'event': 'StateChanged',
                                        'owner_pid': int(sess['owner_pid']),
                                        'state': 'WAITING',
                                    })
                            if not sess.get('is_quickmatch'):
                                self._push_roomlist_watch_unlocked('UPDATE', self._build_roomlist_item(sess), room=sess)
                                if was_active:
                                    self._push_block_match_list_unlocked('DEL', sess)
                        elif not sess.get('is_quickmatch') and sess.get('status') in ('SETENV', 'PLAYING', 'DATASYNC'):
                            self._push_block_match_list_unlocked('UPDATE', sess)
            return {
                'msgid': 'CMD_CHANGE_GAMEPHASE',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid in ('CMD_SEND_GAME_RESULT', 'CMD_LEAVE_GAME'):
            # Verified from teamplay_komunitas.pcap (#57/#61) and /EBOOT.ELF
            # (MOMLobbyRoomMain singleton 0x026005a4 stays alive through Match 1):
            # - Always push CMD_WATCH_ENTRY_GAME BEFORE CMD_WATCH_ROOMSTATE(WAITING)
            #   so the client clears is_entered=0 before this+0x88 transitions to 0.
            # - In Team Play, CMD_SEND_GAME_RESULT arrives while players are still in
            #   the Match/Result scene, so defer CMD_WATCH_ROOMSTATE(WAITING) until
            #   each PS3 actually returns to lobby via CMD_LEAVE_GAME.
            if msgid == 'CMD_SEND_GAME_RESULT':
                _gr_reason = str(rpc.get('gameend_reason') or 'NORMAL_END').strip().upper()
                _mstate = None
                if _gr_reason in ('', 'NORMAL_END'):
                    _mstate = self.core_accounts.record_normal_match(int(player['pid']))
                elif _gr_reason in ('DISCONN', 'CHEAT', 'DEGRADE', 'DISCONN_P2P', 'DISCONN_SC'):
                    _mstate = self.core_accounts.record_abnormal_end(
                        int(player['pid']),
                        {'reason': _gr_reason, 'is_cheat': 'YES' if _gr_reason == 'CHEAT' else 'NO'},
                    )
                if _mstate is not None:
                    self.divisions.set_player_manner(int(player['pid']), _mstate['manner_grade'], name=str(player['name']))
            with self.lock:
                sess = self._get_active_session_unlocked(player)
                if sess and sess.get('is_quickmatch'):
                    mtype = str(sess.get('matching_type', ''))
                    if msgid == 'CMD_SEND_GAME_RESULT' and 'COMPE' in mtype:
                        self._record_complg_match_result_unlocked(sess, player, rpc)
                    elif msgid == 'CMD_SEND_GAME_RESULT' and mtype == 'OC_RANK':
                        pids = list(sess.get('pids', []))
                        if len(pids) >= 2:
                            home_pid, away_pid = int(pids[0]), int(pids[1])
                            home_p = self.pid_info.get(home_pid, player)
                            away_p = self.pid_info.get(away_pid, player)
                            hs = _to_int(rpc.get('home_score'), 0)
                            aw = _to_int(rpc.get('away_score'), 0)
                            ht = _to_int(rpc.get('home_team_id'), 0) or _to_int(home_p.get('qm_profile', {}).get('base_team_id'), 101)
                            at = _to_int(rpc.get('away_team_id'), 0) or _to_int(away_p.get('qm_profile', {}).get('base_team_id'), 101)
                            reason = str(rpc.get('gameend_reason') or 'NORMAL_END')
                            ex_type = str(rpc.get('ex_type') or 'NONE')
                            pk_flag = str(rpc.get('pk_flag') or 'NO')
                            mid = int(sess.get('match_id') or self.next_match_id)

                            home_old_r = int(self.divisions.get_player_stats(home_pid, str(home_p['name']))['rating'])
                            away_old_r = int(self.divisions.get_player_stats(away_pid, str(away_p['name']))['rating'])
                            h_res = self.divisions.record_match_result(
                                pid=home_pid, player_name=str(home_p['name']), match_id=mid,
                                opponent_pid=away_pid, opponent_name=str(away_p['name']),
                                my_side='HOME', home_score=hs, away_score=aw,
                                my_team_id=ht, enemy_team_id=at, opponent_rating=away_old_r,
                                match_category='RANKMATCH', gameend_reason=reason,
                                ex_type=ex_type, pk_flag=pk_flag,
                            )
                            a_res = self.divisions.record_match_result(
                                pid=away_pid, player_name=str(away_p['name']), match_id=mid,
                                opponent_pid=home_pid, opponent_name=str(home_p['name']),
                                my_side='AWAY', home_score=hs, away_score=aw,
                                my_team_id=at, enemy_team_id=ht, opponent_rating=home_old_r,
                                match_category='RANKMATCH', gameend_reason=reason,
                                ex_type=ex_type, pk_flag=pk_flag,
                            )
                            winner_side = 'HOME' if hs > aw else ('AWAY' if aw > hs else 'DRAW')
                            ap_list = []
                            for p_obj, res in ((home_p, h_res), (away_p, a_res)):
                                ap_list.append({
                                    'pid': int(p_obj['pid']),
                                    'pes_pname': {
                                        'name': str(p_obj['name']),
                                        'npid': p_obj.get('npid') or make_default_npid(p_obj['name']),
                                        'xuid': 0,
                                        'xuid_one': 'NotImplement',
                                        'psn_user_id': make_default_psn_user_id(p_obj['pid'], p_obj['name']),
                                    },
                                    'rating_type': 'RANKMATCH',
                                    'rating': int(res['rating']),
                                    'oldrating': int(res['oldrating']),
                                    'rating_boost_type': str(res['rating_boost_type']),
                                    'rating_boost_rate': int(res['rating_boost_rate']),
                                    'rating_compe': 0,
                                    'team_id': int(res['team_id']),
                                    'side': str(res['side']),
                                    'contWin_num': int(res['contWin_num']),
                                })
                            addpoint_payload = {
                                'msgid': 'CMD_WATCH_GAMEADDPOINT',
                                'rqid': 1,
                                'client': 'NETCLIENT',
                                'result': 'NOERR',
                                'player_count': len(ap_list),
                                'player_list': ap_list,
                                'winner_side': winner_side,
                                'gameend_reason': reason,
                            }
                            sess['addpoint_payload'] = addpoint_payload
                            home_p['last_addpoint_payload'] = addpoint_payload
                            away_p['last_addpoint_payload'] = addpoint_payload
                    elif msgid == 'CMD_SEND_GAME_RESULT':
                        pids = list(sess.get('pids', []))
                        if len(pids) >= 2:
                            home_pid, away_pid = int(pids[0]), int(pids[1])
                            home_p = self.pid_info.get(home_pid, player)
                            away_p = self.pid_info.get(away_pid, player)
                            hs = _to_int(rpc.get('home_score'), 0)
                            aw = _to_int(rpc.get('away_score'), 0)
                            ht = _to_int(rpc.get('home_team_id'), 0) or _to_int(home_p.get('qm_profile', {}).get('base_team_id'), 101)
                            at = _to_int(rpc.get('away_team_id'), 0) or _to_int(away_p.get('qm_profile', {}).get('base_team_id'), 101)
                            reason = str(rpc.get('gameend_reason') or 'NORMAL_END')
                            ex_type = str(rpc.get('ex_type') or 'NONE')
                            pk_flag = str(rpc.get('pk_flag') or 'NO')
                            mid = int(sess.get('match_id') or self.next_match_id)
                            sb = rpc.get('score') if isinstance(rpc.get('score'), dict) else None
                            gh = str((home_p.get('qm_profile') or {}).get('has_guestplayer') or home_p.get('has_guest') or 'NO').strip().upper() in ('YES', 'TRUE', '1')
                            ga = str((away_p.get('qm_profile') or {}).get('has_guestplayer') or away_p.get('has_guest') or 'NO').strip().upper() in ('YES', 'TRUE', '1')
                            self.quickmatch.record_quickmatch_result(
                                match_id=mid,
                                matching_type=mtype or 'OC_QUICK',
                                home_pid=home_pid,
                                home_name=str(home_p.get('name') or ''),
                                home_team_id=ht,
                                away_pid=away_pid,
                                away_name=str(away_p.get('name') or ''),
                                away_team_id=at,
                                home_score=hs,
                                away_score=aw,
                                score_breakdown=sb,
                                has_guest_home=gh,
                                has_guest_away=ga,
                                gameend_reason=reason,
                                ex_type=ex_type,
                                pk_flag=pk_flag,
                            )
                    self._cleanup_quickmatch_unlocked(player['pid'], unpair_opponent=False)
                elif sess and not sess.get('is_quickmatch'):
                    is_tp = self._is_teamplay_room(sess)
                    if is_tp:
                        if msgid == 'CMD_SEND_GAME_RESULT':
                            p_side = str((sess.get('entry_map') or {}).get(player['pid'], {}).get('side') or 'HOME')
                            self.teamplay.record_teamplay_match(
                                room_id=int(sess.get('room_id') or 0),
                                match_id=int(sess.get('match_id') or 0),
                                pid=int(player['pid']),
                                player_name=str(player.get('name') or ''),
                                vs_com=str(sess.get('vs_com') or 'NO'),
                                side=p_side,
                                home_score=_to_int(rpc.get('home_score'), 0),
                                away_score=_to_int(rpc.get('away_score'), 0),
                                gameend_reason=str(rpc.get('gameend_reason') or 'NORMAL_END'),
                            )
                            if sess.get('status') != 'WAITING':
                                sess['status'] = 'WAITING'
                                sess['game_phase'] = 'WAIT'
                                for mpid in sess.get('players', []):
                                    prev_side = sess.get('entry_map', {}).get(mpid, {}).get('side', 'HOME')
                                    sess.setdefault('entry_map', {})[mpid] = {'entry': 'FALSE', 'side': prev_side}
                                entries = self._build_room_entries(sess, player['pid'])
                                for mpid in sess.get('players', []):
                                    peer = self.pid_info.get(mpid)
                                    if peer and peer.get('ip'):
                                        self.pending_pushes.setdefault(peer['ip'], []).append({
                                            'msgid': 'CMD_WATCH_ENTRY_GAME',
                                            'rqid': 1,
                                            'client': 'NETCLIENT',
                                            'result': 'NOERR',
                                            'entry_count': len(entries),
                                            'entrygame': entries,
                                        })
                                self._push_roomlist_watch_unlocked('UPDATE', self._build_roomlist_item(sess), room=sess)
                        else:  # CMD_LEAVE_GAME
                            if sess.get('status') != 'WAITING':
                                sess['status'] = 'WAITING'
                                sess['game_phase'] = 'WAIT'
                                for mpid in sess.get('players', []):
                                    prev_side = sess.get('entry_map', {}).get(mpid, {}).get('side', 'HOME')
                                    sess.setdefault('entry_map', {})[mpid] = {'entry': 'FALSE', 'side': prev_side}
                                entries = self._build_room_entries(sess, player['pid'])
                                for mpid in sess.get('players', []):
                                    peer = self.pid_info.get(mpid)
                                    if peer and peer.get('ip'):
                                        self.pending_pushes.setdefault(peer['ip'], []).append({
                                            'msgid': 'CMD_WATCH_ENTRY_GAME',
                                            'rqid': 1,
                                            'client': 'NETCLIENT',
                                            'result': 'NOERR',
                                            'entry_count': len(entries),
                                            'entrygame': entries,
                                        })
                                self._push_roomlist_watch_unlocked('UPDATE', self._build_roomlist_item(sess), room=sess)
                            else:
                                own_entry = sess.get('entry_map', {}).get(player['pid'], {})
                                if str(own_entry.get('entry', 'FALSE')).upper() == 'TRUE':
                                    prev_side = own_entry.get('side', 'HOME')
                                    sess.setdefault('entry_map', {})[player['pid']] = {'entry': 'FALSE', 'side': prev_side}
                                    entries = self._build_room_entries(sess, player['pid'])
                                    for mpid in sess.get('players', []):
                                        peer = self.pid_info.get(mpid)
                                        if peer and peer.get('ip'):
                                            self.pending_pushes.setdefault(peer['ip'], []).append({
                                                'msgid': 'CMD_WATCH_ENTRY_GAME',
                                                'rqid': 1,
                                                'client': 'NETCLIENT',
                                                'result': 'NOERR',
                                                'entry_count': len(entries),
                                                'entrygame': entries,
                                            })
                            self.pending_pushes.setdefault(client_ip, []).append({
                                'msgid': 'CMD_WATCH_ROOMSTATE',
                                'rqid': 1,
                                'client': 'NETCLIENT',
                                'result': 'NOERR',
                                'event': 'StateChanged',
                                'owner_pid': int(sess['owner_pid']),
                                'state': 'WAITING',
                            })
                    else:
                        if msgid == 'CMD_SEND_GAME_RESULT':
                            rm_players = list(sess.get('players') or [])
                            entry_map = sess.get('entry_map') or {}
                            teams_map = sess.get('teams') or {}
                            home_pid = int(sess.get('owner_pid') or (rm_players[0] if rm_players else player['pid']))
                            away_pid = 0
                            for mpid in rm_players:
                                mside = str((entry_map.get(mpid) or {}).get('side') or '').upper()
                                if mside == 'HOME':
                                    home_pid = int(mpid)
                                    break
                            for mpid in rm_players:
                                if int(mpid) != home_pid:
                                    away_pid = int(mpid)
                                    break
                            home_p = self.pid_info.get(home_pid, player)
                            away_p = self.pid_info.get(away_pid, {}) if away_pid else {}
                            h_team = _to_int(rpc.get('home_team_id'), 0) or _to_int(teams_map.get(home_pid), 101)
                            a_team = _to_int(rpc.get('away_team_id'), 0) or _to_int(teams_map.get(away_pid), 101)
                            hs = _to_int(rpc.get('home_score'), 0)
                            aw = _to_int(rpc.get('away_score'), 0)
                            self.friendly.record_friendly_match(
                                match_id=int(sess.get('match_id') or 0),
                                room_id=int(sess.get('room_id') or 0),
                                room_name=str(sess.get('name') or ''),
                                lobby_id=_to_int(sess.get('lobby_id'), 1),
                                block_id=_to_int(sess.get('block_id'), 1),
                                home_pid=home_pid,
                                home_name=str(home_p.get('name') or ''),
                                home_team_id=h_team,
                                away_pid=away_pid,
                                away_name=str(away_p.get('name') or ''),
                                away_team_id=a_team,
                                home_score=hs,
                                away_score=aw,
                                home_score_1st=_to_int(rpc['home_score_1st'], hs) if 'home_score_1st' in rpc else None,
                                home_score_2nd=_to_int(rpc.get('home_score_2nd'), 0),
                                home_score_ex1st=_to_int(rpc.get('home_score_ex1st'), 0),
                                home_score_ex2nd=_to_int(rpc.get('home_score_ex2nd'), 0),
                                home_score_pk=_to_int(rpc.get('home_score_pk'), 0),
                                away_score_1st=_to_int(rpc['away_score_1st'], aw) if 'away_score_1st' in rpc else None,
                                away_score_2nd=_to_int(rpc.get('away_score_2nd'), 0),
                                away_score_ex1st=_to_int(rpc.get('away_score_ex1st'), 0),
                                away_score_ex2nd=_to_int(rpc.get('away_score_ex2nd'), 0),
                                away_score_pk=_to_int(rpc.get('away_score_pk'), 0),
                                gameend_reason=str(rpc.get('gameend_reason') or 'NORMAL_END'),
                                has_guest_home=str(home_p.get('has_guest', 'NO')).upper() == 'YES',
                                has_guest_away=str(away_p.get('has_guest', 'NO')).upper() == 'YES',
                            )
                        if sess.get('status') != 'WAITING':
                            was_active = sess.get('status') in ('SETENV', 'PLAYING', 'DATASYNC')
                            sess['status'] = 'WAITING'
                            sess['game_phase'] = 'WAIT'
                            for mpid in sess.get('players', []):
                                prev_side = sess.get('entry_map', {}).get(mpid, {}).get('side', 'HOME')
                                sess.setdefault('entry_map', {})[mpid] = {'entry': 'FALSE', 'side': prev_side}
                            entries = self._build_room_entries(sess, player['pid'])
                            for mpid in sess.get('players', []):
                                peer = self.pid_info.get(mpid)
                                if peer and peer.get('ip'):
                                    self.pending_pushes.setdefault(peer['ip'], []).append({
                                        'msgid': 'CMD_WATCH_ENTRY_GAME',
                                        'rqid': 1,
                                        'client': 'NETCLIENT',
                                        'result': 'NOERR',
                                        'entry_count': len(entries),
                                        'entrygame': entries,
                                    })
                                    self.pending_pushes.setdefault(peer['ip'], []).append({
                                        'msgid': 'CMD_WATCH_ROOMSTATE',
                                        'rqid': 1,
                                        'client': 'NETCLIENT',
                                        'result': 'NOERR',
                                        'event': 'StateChanged',
                                        'owner_pid': int(sess['owner_pid']),
                                        'state': 'WAITING',
                                    })
                            self._push_roomlist_watch_unlocked('UPDATE', self._build_roomlist_item(sess), room=sess)
                            if was_active:
                                self._push_block_match_list_unlocked('DEL', sess)
                        else:
                            own_entry = sess.get('entry_map', {}).get(player['pid'], {})
                            if str(own_entry.get('entry', 'FALSE')).upper() == 'TRUE':
                                prev_side = own_entry.get('side', 'HOME')
                                sess.setdefault('entry_map', {})[player['pid']] = {'entry': 'FALSE', 'side': prev_side}
                                entries = self._build_room_entries(sess, player['pid'])
                                for mpid in sess.get('players', []):
                                    peer = self.pid_info.get(mpid)
                                    if peer and peer.get('ip'):
                                        self.pending_pushes.setdefault(peer['ip'], []).append({
                                            'msgid': 'CMD_WATCH_ENTRY_GAME',
                                            'rqid': 1,
                                            'client': 'NETCLIENT',
                                            'result': 'NOERR',
                                            'entry_count': len(entries),
                                            'entrygame': entries,
                                        })
            return {
                'msgid': msgid,
                'rqid': rqid,
                'client': str(rpc.get('client') or 'NETCLIENT'),
                'result': 'NOERR',
            }

        if msgid == 'CMD_GET_MATCHID':
            with self.lock:
                sess = self._get_active_session_unlocked(player)
                mid = str(sess['match_id'] if sess and sess.get('match_id') else self.next_match_id)
            return {
                'msgid': 'CMD_GET_MATCHID',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'match_id': mid,
            }

        if msgid == 'CMD_SET_GAMEPLAN':
            gp_data = rpc.get('gameplan_data')
            if isinstance(gp_data, (str, bytes, bytearray)):
                gp_val = bytes(gp_data) if isinstance(gp_data, bytearray) else gp_data
                gp_size = _to_int(rpc.get('gameplan_data_size'), 0) or len(gp_val)
                mode_key = str(rpc.get('mode') or 'DEFAULT')
                player['gameplan_data'] = gp_val
                player['gameplan_data_size'] = gp_size
                player.setdefault('gameplans_by_mode', {})[mode_key] = (gp_val, gp_size)
            return {
                'msgid': 'CMD_SET_GAMEPLAN',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_GET_GAMEPLAN':
            target_pid = _to_int(rpc.get('pid'), 0) or int(player['pid'])
            target = self.pid_info.get(target_pid, player)
            mode_key = str(rpc.get('mode') or 'DEFAULT')
            by_mode = target.get('gameplans_by_mode') or {}
            if mode_key in by_mode:
                gp_val, gp_size = by_mode[mode_key]
            else:
                gp_val = target.get('gameplan_data', '')
                gp_size = int(target.get('gameplan_data_size', 0))
            return {
                'msgid': 'CMD_GET_GAMEPLAN',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'gameplan_data': gp_val if isinstance(gp_val, (str, bytes)) else str(gp_val),
                'gameplan_data_size': int(gp_size),
            }

        if msgid == 'CMD_GET_GAME_TEAM_LIST':
            # Verified in /EBOOT.ELF 0x0153c284 (OnlineQuickGetDivisionTeamList @ 0x00da50f8)
            tlist = self.divisions.get_team_list(str(rpc.get('team_class') or ''))
            return {
                'msgid': 'CMD_GET_GAME_TEAM_LIST',
                'rqid': rqid,
                'result': 'NOERR',
                'team_list': tlist,
                'team_list_num': len(tlist),
            }

        # ------------------------------------------------------------------
        # 5. QUICK MATCH (1v1 LAN MATCHMAKING)
        # ------------------------------------------------------------------
        if msgid == 'CMD_GET_QUICKMATCHOPTION':
            # Verified @ va=0x01596c5c: all 6 option fields are STR
            opts = self.quickmatch.get_options(int(player['pid']))
            player['qm_options'] = dict(opts)
            return {
                'msgid': 'CMD_GET_QUICKMATCHOPTION',
                'rqid': rqid,
                'result': 'NOERR',
                'is_pass_level': opts['is_pass_level'],
                'rating_level': opts['rating_level'],
                'team_class': opts['team_class'],
                'ping_level': opts['ping_level'],
                'is_team_power_lv': opts['is_team_power_lv'],
                'is_league': opts['is_league'],
            }

        if msgid == 'CMD_SET_QUICKMATCHOPTION':
            updated = self.quickmatch.set_options(int(player['pid']), rpc)
            player['qm_options'] = dict(updated)
            return {
                'msgid': 'CMD_SET_QUICKMATCHOPTION',
                'rqid': rqid,
                'result': 'NOERR',
            }

        if msgid == 'CMD_GET_BEGINNERRATING':
            # Verified in /EBOOT.ELF: string @ 0x0227da18 (cmd-table 0x02280f9c idx 135),
            # 0 .text references in 0x00010000..0x02000000. Forward-compatible handler.
            target_pid = _to_int(rpc.get('pid'), 0) or int(player['pid'])
            target_name = str(self.pid_info.get(target_pid, player).get('name') or player['name'])
            stats = self.divisions.get_player_stats(target_pid, target_name)
            total_matches = int(stats.get('match_num', 0)) + self.quickmatch.count_quickmatch_matches(target_pid)
            return {
                'msgid': 'CMD_GET_BEGINNERRATING',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'rating': int(stats['rating']),
                'is_beginner': 'YES' if total_matches < 5 else 'NO',
            }

        if msgid == 'CMD_START_MATCHING':
            with self.lock:
                self._cleanup_quickmatch_unlocked(player['pid'], unpair_opponent=True)
                player['matching_cancelled'] = False
                player['watch_matching_rqid'] = None
                player['start_matching_rqid'] = rqid
                qmp = player.setdefault('qm_profile', {})
                for k in (
                    'base_team_id', 'team_name', 'team_power', 'team_power_lv',
                    'ml_team_name', 'ml_base_team_id', 'league', 'is_pes_league_mode',
                    'has_guestplayer', 'guest_info', 'division', 'rating', 'manner', 'region',
                ):
                    if k in rpc and rpc[k] is not None:
                        qmp[k] = rpc[k]

                qmf = {}
                for k in (
                    'pass_level', 'is_pass_level', 'is_coach_mode',
                    'rating_level', 'ping_level', 'class_type',
                    'use_team_class_type', 'is_team_power_lv',
                    'retry_num', 'is_good_reputation', 'is_league',
                ):
                    if k in rpc and rpc[k] is not None:
                        qmf[k] = rpc[k]
                player['qm_filters'] = qmf

                matching_type = str(rpc.get('matching_type', 'OC_QUICK'))
                compe_id = (
                    int(player.get('complg_entry_id', 0))
                    or self.competitions.get_my_entry_compe_id(int(player['pid']), is_myclub=False)
                    if ('COMPE' in matching_type or 'COMPLG' in matching_type)
                    else 0
                )
                player['matching_key'] = (matching_type, compe_id)

                if player['pid'] not in self.quickmatch_queue:
                    self.quickmatch_queue.append(player['pid'])
                # Drop any disconnected/stale queue entries before pairing
                self.quickmatch_queue = [qpid for qpid in self.quickmatch_queue if qpid in self.pid_info]
                same_mode = [
                    qpid for qpid in self.quickmatch_queue
                    if self.pid_info[qpid].get('matching_key', ('OC_QUICK', 0)) == player['matching_key']
                ]
                paired_pair = None
                for i in range(len(same_mode)):
                    for j in range(i + 1, len(same_mode)):
                        cand1, cand2 = same_mode[i], same_mode[j]
                        if self._candidates_compatible_unlocked(cand1, cand2):
                            paired_pair = (cand1, cand2)
                            break
                    if paired_pair is not None:
                        break
                if paired_pair is not None:
                    p1, p2 = paired_pair
                    self.quickmatch_queue.remove(p1)
                    self.quickmatch_queue.remove(p2)
                    pair_info = {
                        'pids': [p1, p2],
                        'players': [p1, p2],
                        'owner_pid': p1,
                        'match_id': self.next_match_id,
                        'status': 'WAITING',
                        'entry_map': {},
                        'game_phase': 'WAIT',
                        'gameenv': {'gametime': 10, 'pkOnOff': 'ON'},
                        'is_quickmatch': True,
                        'matching_type': matching_type,
                        'compe_id': compe_id,
                    }
                    self.next_match_id += 1
                    self.quickmatch_pairs[p1] = pair_info
                    self.quickmatch_pairs[p2] = pair_info

                    # Push CMD_WATCH_MATCHING (FOUND then FINISH) to BOTH p1 and p2
                    for mpid in (p1, p2):
                        peer = self.pid_info.get(mpid)
                        if peer and peer.get('ip'):
                            watch_rqid = int(peer.get('watch_matching_rqid') or peer.get('start_matching_rqid', 1))
                            pushes = self.pending_pushes.setdefault(peer['ip'], [])
                            pushes.append(
                                self._build_quickmatch_found_payload(
                                    pair_info, rqid=watch_rqid, fallback_player=peer, matching_state='FOUND'
                                )
                            )
                            pushes.append(
                                self._build_quickmatch_found_payload(
                                    pair_info, rqid=watch_rqid, fallback_player=peer, matching_state='FINISH'
                                )
                            )
            # Online Division (OC_RANK): push SEARCHING when waiting for opponent
            # so PS3 doesn't hang on loading screen with no response.
            if matching_type == 'OC_RANK' and paired_pair is None:
                watch_rqid = int(player.get('watch_matching_rqid') or player.get('start_matching_rqid', 1))
                pushes = self.pending_pushes.setdefault(player['ip'], [])
                pushes.append({
                    'msgid': 'CMD_WATCH_MATCHING',
                    'rqid': watch_rqid,
                    'client': 'NETCLIENT',
                    'result': 'NOERR',
                    'player_num': 1,
                    'member': [],
                    'matching_state': 'SEARCHING',
                    'is_pes_league_mode': 'NO',
                    'is_special_match': 'NO',
                    'special_match_rate': 0,
                    'ping': 0,
                    'is_first_rookie_match': 'NO',
                })
            return {
                'msgid': 'CMD_START_MATCHING',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_CANCEL_MATCHING':
            with self.lock:
                old_pair = self.quickmatch_pairs.get(player['pid'])
                peer_pids = [mpid for mpid in (old_pair.get('pids', []) if old_pair else []) if mpid != player['pid']]
                self._cleanup_quickmatch_unlocked(player['pid'], unpair_opponent=True)
                player['matching_cancelled'] = True
                watch_rqid = int(player.get('watch_matching_rqid') or player.get('start_matching_rqid') or rqid)
                cancel_push = {
                    'msgid': 'CMD_WATCH_MATCHING',
                    'rqid': watch_rqid,
                    'client': 'NETCLIENT',
                    'result': 'NOERR',
                    'player_num': 0,
                    'member': [],
                    'matching_state': 'CANCEL',
                    'is_pes_league_mode': 'NO',
                    'is_special_match': 'NO',
                    'special_match_rate': 0,
                    'ping': 0,
                    'is_first_rookie_match': 'NO',
                }
                self.pending_pushes.setdefault(player['ip'], []).append(cancel_push)
                for opid in peer_pids:
                    peer = self.pid_info.get(opid)
                    if peer and peer.get('ip'):
                        peer['matching_cancelled'] = True
                        peer_rqid = int(peer.get('watch_matching_rqid') or peer.get('start_matching_rqid') or 1)
                        self.pending_pushes.setdefault(peer['ip'], []).append({
                            **cancel_push,
                            'rqid': peer_rqid,
                        })
            return {
                'msgid': 'CMD_CANCEL_MATCHING',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid in ('CMD_CANCEL_COOP_MATCHING', 'CMD_CANCEL_COOP_GROUP_MATCHING'):
            watch_cmd = 'CMD_WATCH_COOP_GROUP_MATCHING' if 'GROUP' in msgid else 'CMD_WATCH_COOP_MATCHING'
            with self.lock:
                self._cleanup_quickmatch_unlocked(player['pid'], unpair_opponent=True)
                player['matching_cancelled'] = True
                watch_rqid = int(player.get('watch_matching_rqid') or player.get('start_matching_rqid') or rqid)
                self.pending_pushes.setdefault(player['ip'], []).append({
                    'msgid': watch_cmd,
                    'rqid': watch_rqid,
                    'client': 'NETCLIENT',
                    'result': 'NOERR',
                    'player_num': 0,
                    'member': [],
                    'matching_state': 'CANCEL',
                })
            return {
                'msgid': msgid,
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_WATCH_MATCHING_CONDITION':
            with self.lock:
                cond = self._compute_matching_condition_unlocked(player)
            return {
                'msgid': 'CMD_WATCH_MATCHING_CONDITION',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'rating_min': int(cond['rating_min']),
                'rating_max': int(cond['rating_max']),
                'manner_min': str(cond['manner_min']),
                'manner_max': str(cond['manner_max']),
            }

        if msgid == 'CMD_WATCH_MATCHING':
            with self.lock:
                player['watch_matching_rqid'] = rqid
                if player.get('matching_cancelled'):
                    return {
                        'msgid': 'CMD_WATCH_MATCHING',
                        'rqid': rqid,
                        'client': 'NETCLIENT',
                        'result': 'NOERR',
                        'player_num': 0,
                        'member': [],
                        'matching_state': 'CANCEL',
                        'is_pes_league_mode': 'NO',
                        'is_special_match': 'NO',
                        'special_match_rate': 0,
                        'ping': 0,
                        'is_first_rookie_match': 'NO',
                    }
                pair = self.quickmatch_pairs.get(player['pid'])
                if pair:
                    return self._build_quickmatch_found_payload(pair, rqid=rqid, fallback_player=player)

                return {
                    'msgid': 'CMD_WATCH_MATCHING',
                    'rqid': rqid,
                    'client': 'NETCLIENT',
                    'result': 'NOERR',
                    'player_num': 1,
                    'member': [],
                    'matching_state': 'SEARCHING',
                    'is_pes_league_mode': 'NO',
                    'is_special_match': 'NO',
                    'special_match_rate': 100,
                    'ping': 5,
                    'is_first_rookie_match': 'NO',
                }

        if msgid == 'CMD_LOGIN':
            return {
                'msgid': 'CMD_LOGIN',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'account_id': int(player['pid']),
            }

        if msgid == 'CMD_GET_PLAYER_PARAMETERLIST':
            plist_req = rpc.get('player_list') or []
            return {
                'msgid': 'CMD_GET_PLAYER_PARAMETERLIST',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'param_playerlist': [''] * len(plist_req),
            }

        if msgid == 'CMD_SET_GAMERELAY_CHECK_RES':
            with self.lock:
                pair = self.quickmatch_pairs.get(player['pid'])
                if pair:
                    checked = pair.setdefault('relay_check_pids', set())
                    checked.add(player['pid'])
                    if all(mpid in checked for mpid in pair.get('pids', [])):
                        for mpid in pair['pids']:
                            peer = self.pid_info.get(mpid)
                            if peer and peer.get('ip'):
                                push_rqid = int(peer.get('watch_matching_rqid') or peer.get('start_matching_rqid', rqid))
                                self.pending_pushes.setdefault(peer['ip'], []).append({
                                    'msgid': 'CMD_WATCH_GAMERELAY_CHECK_RES',
                                    'rqid': push_rqid,
                                    'client': 'NETCLIENT',
                                    'result': 'NOERR',
                                    'error_code': 'NOERR',
                                })
            return {
                'msgid': 'CMD_SET_GAMERELAY_CHECK_RES',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_WATCH_GAMERELAY_CHECK_RES':
            return {
                'msgid': 'CMD_WATCH_GAMERELAY_CHECK_RES',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'error_code': 'NOERR',
            }

        if msgid == 'CMD_SET_GAMEENV':
            with self.lock:
                sess = self._get_active_session_unlocked(player)
                merged_env = dict(sess.get('gameenv') or {'gametime': 10, 'pkOnOff': 'ON'}) if sess else {'gametime': 10, 'pkOnOff': 'ON'}
                if isinstance(rpc.get('game_env'), dict):
                    merged_env.update({str(k): v for k, v in rpc['game_env'].items() if v is not None})
                if isinstance(rpc.get('gametime'), int):
                    merged_env['gametime'] = int(rpc['gametime'])
                if isinstance(rpc.get('pkOnOff'), str):
                    merged_env['pkOnOff'] = str(rpc['pkOnOff'])
                game_env_update = dict(merged_env)
                if sess:
                    sess['gameenv'] = merged_env
                    if not sess.get('is_quickmatch'):
                        self._push_roomlist_watch_unlocked('UPDATE', self._build_roomlist_item(sess), room=sess)
                    targets = [self.pid_info.get(mpid) for mpid in sess['players']]
                else:
                    targets = [player]

                for peer in targets:
                    if peer and peer.get('ip'):
                        self.pending_pushes.setdefault(peer['ip'], []).append({
                            'msgid': 'CMD_WATCH_DECIDE_GAMEENV',
                            'rqid': 1,
                            'client': 'NETCLIENT',
                            'result': 'NOERR',
                            'game_env': game_env_update,
                        })
            return {
                'msgid': 'CMD_SET_GAMEENV',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_WATCH_DECIDE_GAMEENV':
            with self.lock:
                sess = self._get_active_session_unlocked(player)
                return {
                    'msgid': 'CMD_WATCH_DECIDE_GAMEENV',
                    'rqid': rqid,
                    'client': 'NETCLIENT',
                    'result': 'NOERR',
                    'game_env': dict(sess['gameenv']) if sess else {'gametime': 10, 'pkOnOff': 'ON'},
                }

        if msgid == 'CMD_SET_GAMETEAM':
            team_id = _to_int(rpc.get('team_id'), 0)
            with self.lock:
                sess = self._get_active_session_unlocked(player)
                if sess and team_id > 0:
                    sess.setdefault('teams', {})[int(player['pid'])] = team_id
                    if not sess.get('is_quickmatch') and sess.get('status') in ('SETENV', 'PLAYING', 'DATASYNC'):
                        self._push_block_match_list_unlocked('UPDATE', sess)
            return {
                'msgid': 'CMD_SET_GAMETEAM',
                'rqid': rqid,
                'client': str(rpc.get('client') or 'NETCLIENT'),
                'result': 'NOERR',
            }

        if msgid == 'CMD_SET_LANGUAGE':
            if isinstance(rpc.get('lang'), str) and rpc['lang'].strip():
                player['lang'] = rpc['lang'].strip()
            return {
                'msgid': 'CMD_SET_LANGUAGE',
                'rqid': rqid,
                'client': str(rpc.get('client') or 'NETCLIENT'),
                'result': 'NOERR',
            }

        # ------------------------------------------------------------------
        # 6. DEFAULT ACKNOWLEDGEMENT FOR SIMPLE COMMANDS
        #    (Verified @ EBOOT.ELF: CMD_SEND_PSID, CMD_CREATE_PLAYER,
        #     CMD_JOIN_ONLINE_MODE, CMD_SEND_HEARTBEAT, CMD_SEND_ALIVE,
        #     CMD_SET_GAMETEAM, CMD_SEND_MATCH_TEAM_INFO, CMD_SEND_GAME_RESULT)
        # ------------------------------------------------------------------
        if msgid == 'CMD_JOIN_ONLINE_MODE':
            online_mode = str(rpc.get('online_mode') or '').strip().upper()
            if online_mode:
                player['online_mode'] = online_mode
            return {
                'msgid': msgid,
                'rqid': rqid,
                'client': str(rpc.get('client') or 'NETCLIENT'),
                'result': 'NOERR',
            }

        if msgid == 'CMD_LEAVE_ONLINE_MODE':
            player.pop('online_mode', None)
            return {
                'msgid': msgid,
                'rqid': rqid,
                'client': str(rpc.get('client') or 'NETCLIENT'),
                'result': 'NOERR',
            }

        return {
            'msgid': msgid,
            'rqid': rqid,
            'client': str(rpc.get('client') or 'NETCLIENT'),
            'result': 'NOERR',
        }
