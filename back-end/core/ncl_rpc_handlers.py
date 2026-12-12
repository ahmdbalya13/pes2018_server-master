"""
Konami NCL RPC Dispatcher & Stateful Session Router for PES 2018 (PS3).

All field names and MessagePack value types (str vs uint vs int vs list vs dict vs Base64 str)
are verified directly against the PowerPC64 response deserializers in PES 2018 PS3 EBOOT.ELF
(Patch 1.05.02, va=0x014f0000..0x01660000) and Online Server Store handlers (va=0x00b7ca44..0x00d10900).
"""

import base64
import re
import socket
import struct
import threading
import time
from typing import Any, Dict, List, Optional

from config.config import select_advertise_ip
from game.lobby_manager import LobbyManager
from game.match_manager import MatchManager
from game.profile_store import PlayerProfileStore
from game.subscription_store import SubscriptionStore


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
        lan_ip: str = '192.168.1.10',
        gate_port: int = 12000,
        http_port: int = 80,
        profiles: Optional[PlayerProfileStore] = None,
        lobbies: Optional[LobbyManager] = None,
        matches: Optional[MatchManager] = None,
        subscriptions: Optional[SubscriptionStore] = None,
        public_ip: Optional[str] = None,
        local_ip: Optional[str] = None,
    ):
        self.lan_ip = lan_ip
        self.public_ip = (public_ip or '').strip() or None
        self.local_ip = (local_ip or '').strip() or lan_ip
        self.gate_port = int(gate_port)
        self.http_port = int(http_port)
        self.profiles = profiles or PlayerProfileStore()
        self.lobbies = lobbies or LobbyManager()
        self.matches = matches or MatchManager()
        self.subscriptions = subscriptions or SubscriptionStore(db_path=self.profiles.db_path)
        self.lock = threading.Lock()

        # Pre-seed separate Friendly Match (1v1) and Team Play (up to 22p) lobbies
        if not self.lobbies.active_lobbies:
            self.lobbies.create_lobby('1', 'G442 Friendly 01', mode='friendly', max_players=100)
            self.lobbies.create_lobby('2', 'G442 Friendly 02', mode='friendly', max_players=100)
            self.lobbies.create_lobby('3', 'G442 Team Play 01', mode='teamplay', max_players=100)
            self.lobbies.create_lobby('4', 'G442 Team Play 02', mode='teamplay', max_players=100)

        # Runtime NCL session state keyed by session (ip:port or ip), pid, and PSN ID
        self.ip_to_pid: Dict[str, int] = {}
        self.session_to_pid: Dict[str, int] = {}
        self.pid_by_psn: Dict[str, int] = {}
        self.pid_info: Dict[int, Dict[str, Any]] = {}
        self.rooms: Dict[int, Dict[str, Any]] = {}
        self.next_room_id: int = 101
        self.next_match_id: int = 1001
        self.quickmatch_queue: List[int] = []
        self.quickmatch_pairs: Dict[int, Dict[str, Any]] = {}
        self.pending_pushes: Dict[str, List[Dict[str, Any]]] = {}

    @staticmethod
    def _session_key(client_ip: str, client_port: Optional[int] = None) -> str:
        return f"{client_ip}:{client_port}" if client_port else client_ip

    @staticmethod
    def _push_target(peer: Optional[Dict[str, Any]]) -> str:
        if not peer:
            return ''
        return str(peer.get('session_key') or peer.get('ip') or '')

    def _queue_push(self, target_key: str, msg: Dict[str, Any]) -> None:
        with self.lock:
            self.pending_pushes.setdefault(target_key, []).append(msg)

    def _queue_push_pid(self, target_pid: int, msg: Dict[str, Any]) -> None:
        with self.lock:
            p = self.pid_info.get(int(target_pid))
            target = self._push_target(p)
            if target:
                self.pending_pushes.setdefault(target, []).append(msg)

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

    @staticmethod
    def _detect_online_mode_bucket(rpc: Dict[str, Any]) -> Optional[str]:
        """Classify an RPC mode hint into 'friendly' (1v1) or 'teamplay' (multi-player) when present."""
        for key in ('online_mode', 'mode', 'lobby_type', 'lobby_kind', 'block_type', 'kind', 'matching_type'):
            val = rpc.get(key)
            if isinstance(val, str) and val.strip():
                u = val.strip().upper()
                if any(tok in u for tok in ('TEAM', 'LEGEND', '11', 'MULTI', 'COOP')):
                    return 'teamplay'
                if any(tok in u for tok in ('FREE', 'FRIEND', 'ONLINE_LOBBY', '1ON1', 'MATCH_LOBBY')):
                    return 'friendly'
        return None

    def _infer_room_mode(self, player: Dict[str, Any], max_p: int, rpc: Dict[str, Any]) -> str:
        """Determine display/operational mode ('friendly' vs 'teamplay') for a newly created room."""
        bucket = player.get('online_mode_bucket')
        if bucket in ('friendly', 'teamplay'):
            return str(bucket)
        lid = int(player.get('lobby_id') or 1)
        lob = self.lobbies.get_lobby(str(lid))
        if lob and getattr(lob, 'mode', '') == 'teamplay':
            return 'teamplay'
        if int(player.get('block_id') or 1) == 3:
            return 'teamplay'
        if (
            max_p > 2
            or str(rpc.get('is_anyplayers') or 'NO') == 'YES'
            or str(rpc.get('is_select_gk') or 'NO') == 'YES'
            or str(rpc.get('vs_com') or 'NO') == 'YES'
            or str(rpc.get('use_original_player') or rpc.get('is_original_player') or 'NO') == 'YES'
            or _to_int(rpc.get('auto_start_num'), 0) > 0
        ):
            return 'teamplay'
        return 'friendly'

    @staticmethod
    def _room_matches_player_scope(rm: Dict[str, Any], viewer: Dict[str, Any]) -> bool:
        """Isolate rooms so Friendly Match and Team Play (and separate Lobbies/Blocks) never leak into each other."""
        if rm.get('online_mode_bucket') != viewer.get('online_mode_bucket'):
            return False
        if int(rm.get('lobby_id') or 1) != int(viewer.get('lobby_id') or 1):
            return False
        if int(rm.get('block_id') or 1) != int(viewer.get('block_id') or 1):
            return False
        return True

    def _build_blocks_for_player_unlocked(self, player: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Build mode-aware Block list with accurate per-block player counts."""
        bucket = player.get('online_mode_bucket')
        lid = int(player.get('lobby_id') or 1)
        if bucket == 'teamplay':
            defs = [(1, 'G442 Team Play 01'), (2, 'G442 Team Play 02')]
        elif bucket == 'friendly':
            defs = [(1, 'G442 Friendly 01'), (2, 'G442 Friendly 02')]
        else:
            defs = [
                (1, 'G442 Block 01 - Friendly'),
                (2, 'G442 Block 02 - Friendly'),
                (3, 'G442 Block 03 - Team Play'),
            ]
        blocks = []
        for bid, bname in defs:
            cnt = sum(
                1 for p in self.pid_info.values()
                if p.get('online_mode_bucket') == bucket
                and int(p.get('lobby_id') or 1) == lid
                and int(p.get('block_id') or 1) == bid
            )
            blocks.append({
                'block_id': bid,
                'name': bname,
                'player_num': cnt,
                'max_player_num': 100,
            })
        return blocks

    _ACTIVE_ROOM_STATES = ('SETENV', 'DATASYNC', 'PLAYING', 'PLAY', 'STARTED')
    _LOBBY_PHASES = ('WAIT', 'WAITING', 'LOBBY', 'ROOM')

    def _reset_room_state_unlocked(self, rm: Dict[str, Any]) -> bool:
        """Return a room to a clean WAITING lobby state (no push). True if a finished/started match was cleared.

        Clears stale match state so a rematch or an invited joiner never inherits the previous match:
        status/phase back to WAITING, fresh match_id, and every member's ready flag back to FALSE.
        """
        was_active = (
            str(rm.get('status') or '').upper() in self._ACTIVE_ROOM_STATES
            or str(rm.get('game_phase') or '').upper() in self._ACTIVE_ROOM_STATES
        )
        if was_active:
            rm['match_id'] = self.next_match_id
            self.next_match_id += 1
            entry_map = rm.setdefault('entry_map', {})
            for mpid in rm['players']:
                side = str((entry_map.get(mpid) or {}).get('side') or 'HOME')
                entry_map[mpid] = {'entry': 'FALSE', 'side': side}
        rm['status'] = 'WAITING'
        rm['game_phase'] = 'WAIT'
        rm['member_phase'] = {mpid: 'WAIT' for mpid in rm['players']}
        return was_active

    def _reset_room_to_waiting_unlocked(self, rm: Dict[str, Any]) -> None:
        """Reset room state and notify every member plus roomlist watchers."""
        self._reset_room_state_unlocked(rm)
        room_item = self._build_roomlist_item(rm)
        for mpid in rm['players']:
            peer = self.pid_info.get(mpid)
            peer_target = self._push_target(peer)
            if not peer or not peer_target:
                continue
            entries = self._build_room_entries(rm, mpid)
            self.pending_pushes.setdefault(peer_target, []).append({
                'msgid': 'CMD_WATCH_ROOMSTATE',
                'rqid': 1,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'event': 'StateChanged',
                'owner_pid': int(rm['owner_pid']),
                'state': 'WAITING',
            })
            self.pending_pushes.setdefault(peer_target, []).append({
                'msgid': 'CMD_WATCH_ENTRY_GAME',
                'rqid': 1,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'entry_count': len(entries),
                'entrygame': entries,
            })
            self.pending_pushes.setdefault(peer_target, []).append({
                'msgid': 'CMD_REQWATCHL_ROOMLIST',
                'rqid': int(peer.get('roomlist_watch_rqid', 1)),
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'list_type': 'UPDATE',
                'list_num': 1,
                'list_key_name': 'room_id',
                'list_data': [room_item],
            })
        self._push_roomlist_watch_unlocked('UPDATE', room_item, room=rm)

    def _detach_player_from_room_unlocked(self, player: Dict[str, Any]) -> None:
        """Remove player from their current room (notifying peers & scoped watchers) before switching/leaving."""
        rid = int(player.get('room_id') or 0)
        leaver_target = self._push_target(player)
        if rid in self.rooms:
            rm = self.rooms[rid]
            old_owner_pid = rm['owner_pid']
            leaver_idx = rm['players'].index(player['pid']) if player['pid'] in rm['players'] else 0
            leaver_pitem = self._build_roomplayer_item(player, leaver_idx, old_owner_pid)
            if player['pid'] in rm['players']:
                rm['players'].remove(player['pid'])
            rm.get('entry_map', {}).pop(player['pid'], None)

            if not rm['players']:
                del_item = self._build_roomlist_item(rm)
                del self.rooms[rid]
                self._push_roomlist_watch_unlocked('DEL', del_item, exclude_ips=(leaver_target,), room=rm)
            else:
                owner_changed = False
                if rm['owner_pid'] == player['pid']:
                    rm['owner_pid'] = rm['players'][0]
                    new_owner = self.pid_info.get(rm['owner_pid'], player)
                    rm['owner_name'] = new_owner['name']
                    rm['owner_lang'] = new_owner.get('lang', 'US')
                    owner_changed = True
                self._reset_room_state_unlocked(rm)
                entries = self._build_room_entries(rm, rm['players'][0])
                upd_item = self._build_roomlist_item(rm)
                for mpid in rm['players']:
                    peer = self.pid_info.get(mpid)
                    peer_target = self._push_target(peer)
                    if not peer or not peer_target:
                        continue
                    self.pending_pushes.setdefault(peer_target, []).append({
                        'msgid': 'CMD_REQWATCHL_ROOMPLAYERLIST_NTL',
                        'rqid': int(peer.get('roomplayerlist_watch_rqid', 1)),
                        'client': 'NETCLIENT',
                        'result': 'NOERR',
                        'list_type': 'DEL',
                        'list_num': 1,
                        'list_key_name': 'pid',
                        'list_data': [leaver_pitem],
                    })
                    self.pending_pushes.setdefault(peer_target, []).append({
                        'msgid': 'CMD_WATCH_ENTRY_GAME',
                        'rqid': 1,
                        'client': 'NETCLIENT',
                        'result': 'NOERR',
                        'entry_count': len(entries),
                        'entrygame': entries,
                    })
                    if owner_changed:
                        self.pending_pushes.setdefault(peer_target, []).append({
                            'msgid': 'CMD_WATCH_ROOMSTATE',
                            'rqid': 1,
                            'client': 'NETCLIENT',
                            'result': 'NOERR',
                            'event': 'OwnerChanged',
                            'owner_pid': int(rm['owner_pid']),
                            'state': str(rm['status']),
                        })
                self._push_roomlist_watch_unlocked('UPDATE', upd_item, exclude_ips=(leaver_target,), room=rm)
        player['room_id'] = 0

    def release_session_socket(self, session_key: str) -> None:
        """Mark a closed TCP socket (e.g. GATE/ACCOUNT handoff to MENU) as unclaimed without erasing the player's pid."""
        with self.lock:
            pid = self.session_to_pid.pop(session_key, None)
            if pid is not None:
                pinfo = self.pid_info.get(pid)
                if pinfo and pinfo.get('session_key') == session_key:
                    pinfo['session_key'] = pinfo.get('ip', '')

    def evict_player_session(self, target_key: str) -> None:
        """Cleanly remove a kicked/expired PS3 session (ip:port or ip) from active rooms and Quick Match queues."""
        with self.lock:
            target_pids = []
            if target_key in self.session_to_pid:
                target_pids.append(self.session_to_pid[target_key])
            elif ':' not in str(target_key):
                for pid, pinfo in self.pid_info.items():
                    if str(pinfo.get('ip') or '') == target_key:
                        target_pids.append(pid)
                if not target_pids and target_key in self.ip_to_pid:
                    target_pids.append(self.ip_to_pid[target_key])

            for pid in list(dict.fromkeys(target_pids)):
                self._cleanup_quickmatch_unlocked(pid, unpair_opponent=True)
                pinfo = self.pid_info.get(pid)
                if not pinfo:
                    continue
                self._detach_player_from_room_unlocked(pinfo)
                pinfo['watching_roomlist'] = False

    def _build_complg_entries(self) -> List[Dict[str, Any]]:
        """Build active Online Competition definitions (matching competition_komunitas.pcap)."""
        now = int(time.time())
        entry_start = now - 3600
        entry_end = now + 30 * 86400
        match_start = now - 1800
        match_end = now + 30 * 86400
        compe_end = now + 31 * 86400

        def _entry_count(cid: int) -> int:
            return sum(1 for p in self.pid_info.values() if int(p.get('complg_entry_id', 0)) == cid)

        return [
            {
                'compe_license': 'NO_LICENSE',
                'compe_id': 1,
                'entry_start_time': entry_start,
                'entry_end_time': entry_end,
                'match_start_time': match_start,
                'match_end_time': match_end,
                'compe_end_time': compe_end,
                'compe_name': 'G442 LAN Cup',
                'status': 'STARTED',
                'category': 'KONAMI_CHAMPIONSHIP',
                'entry_limit': [],
                'entry_limit_division': [],
                'entry_limit_rating_min': 0,
                'entry_limit_rating_max': 99999,
                'entry_limit_team_level_min': 0,
                'entry_limit_team_level_max': 99999,
                'player_capacity': 1000,
                'player_num': _entry_count(1),
                'guest_count': 0,
                'banner_file_name': '',
                'is_coach_mode': 'NO',
                'is_random_selection': 'NO',
            },
            {
                'compe_license': 'NO_LICENSE',
                'compe_id': 2,
                'entry_start_time': entry_start,
                'entry_end_time': entry_end,
                'match_start_time': match_start,
                'match_end_time': match_end,
                'compe_end_time': compe_end,
                'compe_name': 'G442 Championship',
                'status': 'STARTED',
                'category': 'KONAMI_CHAMPIONSHIP',
                'entry_limit': [],
                'entry_limit_division': [],
                'entry_limit_rating_min': 0,
                'entry_limit_rating_max': 99999,
                'entry_limit_team_level_min': 0,
                'entry_limit_team_level_max': 99999,
                'player_capacity': 1000,
                'player_num': _entry_count(2),
                'guest_count': 0,
                'banner_file_name': '',
                'is_coach_mode': 'NO',
                'is_random_selection': 'NO',
            },
        ]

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
            members.append({
                'matching_order': idx + 1,
                'is_owner': 'YES' if idx == 0 else 'NO',
                'pid': int(mp['pid']),
                'pname': str(mp['name']),
                'host_addr': mp['host_addr'],
                'reflexive_addr': mp['reflexive_addr'],
                'relayed_addr': mp['relayed_addr'],
                'ntl_nat_type': int(mp.get('ntl_nat_type', 1)),
                'has_guestplayer': str(qmp.get('has_guestplayer', 'NO')),
                'xsession_info': make_default_xsession_info(),
                'xuid': 0,
                'xuid_one': '0',
                'psn_user_id': make_default_psn_user_id(mp['pid'], mp['name']),
                'npid': mp.get('npid') or make_default_npid(mp['name']),
                'rating': _to_int(qmp.get('rating'), 400),
                'ml_team_name': str(qmp.get('ml_team_name', '')),
                'ml_base_team_id': _to_int(qmp.get('ml_base_team_id'), 0),
                'manner': str(qmp.get('manner', 'A')),
                'region': str(qmp.get('region', 'REGION_NA')),
                'team_power_lv': str(qmp.get('team_power_lv', '3')),
                'league': str(qmp.get('league', '0')),
                'team_power': _to_int(qmp.get('team_power'), 1500),
                'xnaddr': make_default_xnaddr(),
                'division': str(qmp.get('division', 'D12')),
                'guest_info': {
                    'name': '',
                    'is_platform_guest': 'NO',
                    'guest_xuid': 0,
                    'guest_xuid_one': '0',
                    'guest_psn_user_id': make_default_psn_user_id(0, ''),
                },
                'side': 'HOME' if idx == 0 else 'AWAY',
                'retry_num': 0,
                'base_team_id': _to_int(qmp.get('base_team_id'), 101),
                'team_name': str(qmp.get('team_name', 'FC BARCELONA')),
                'hometown_info': {'nation_id': 0, 'label': '', 'name': ''},
                'game_result_wdl': [{'team_id': 0, 'game_result': ''}],
                'is_pes_league_mode': str(qmp.get('is_pes_league_mode', 'NO')),
            })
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

    _RPC_ENVELOPE_KEYS = frozenset({
        'msgid', 'rqid', 'client', 'result', 'room_id', 'pid', 'game_env', 'gameenv',
    })

    @classmethod
    def _merge_gameenv_from_rpc(
        cls,
        current_env: Dict[str, Any],
        rpc: Dict[str, Any],
        include_top_level: bool = True,
    ) -> Dict[str, Any]:
        """Merge nested game_env/gameenv dicts and custom match rule fields without resetting previous changes."""
        merged = dict(current_env) if isinstance(current_env, dict) else {'gametime': 10, 'pkOnOff': 'ON'}
        merged.setdefault('gametime', 10)
        merged.setdefault('pkOnOff', 'ON')

        for nested_key in ('game_env', 'gameenv'):
            nested = rpc.get(nested_key)
            if isinstance(nested, dict):
                for k, v in nested.items():
                    if v is not None:
                        merged[str(k)] = v

        if include_top_level:
            for k, v in rpc.items():
                if k not in cls._RPC_ENVELOPE_KEYS and v is not None:
                    merged[str(k)] = v

        if 'gametime' in merged:
            merged['gametime'] = _to_int(merged['gametime'], 10) or 10

        return merged

    def _build_roomlist_item(self, rm: Dict[str, Any]) -> Dict[str, Any]:
        gamers = [
            {
                'game_no': idx,
                'pid': int(mpid),
                'is_room_owner': 'YES' if mpid == rm['owner_pid'] else 'NO',
                'enter_no': idx,
            }
            for idx, mpid in enumerate(rm['players'])
        ]
        return {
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

    def _build_roomplayer_item(self, mp: Dict[str, Any], idx: int, owner_pid: int) -> Dict[str, Any]:
        return {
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
            'xuid': 0,
            'xuid_one': 'NotImplement',
            'is_quality_bad': 'NO',
            'has_guest': 'NO',
            'psn_user_id': make_default_psn_user_id(mp['pid'], mp['name']),
            'xnaddr': make_default_xnaddr(),
            'npid': mp.get('npid') or make_default_npid(mp['name']),
        }

    def _build_room_entries(self, rm: Optional[Dict[str, Any]], fallback_pid: int) -> List[Dict[str, Any]]:
        pids = list(rm['players']) if rm else [fallback_pid]
        entry_map = rm.get('entry_map', {}) if rm else {}
        entries = []
        for idx, mpid in enumerate(pids):
            st = entry_map.get(mpid, {})
            is_ready = st.get('entry') == 'TRUE'
            entries.append({
                'pid': int(mpid),
                'entryNum': idx,
                'gameNum': 1 if is_ready else 0,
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
            target = self._push_target(p)
            if not (p.get('watching_roomlist') and target and target not in exclude_ips and p.get('ip') not in exclude_ips):
                continue
            if room is not None and not self._room_matches_player_scope(room, p):
                continue
            self.pending_pushes.setdefault(target, []).append({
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

    def _allocate_pid_unlocked(self, client_ip: str) -> int:
        try:
            last_octet = int(client_ip.strip().split('.')[-1])
        except (ValueError, IndexError):
            last_octet = len(self.pid_info) + 1
        pid = 10000 + last_octet
        while pid in self.pid_info:
            pid += 1000
        return pid

    def _get_or_assign_player(
        self,
        client_ip: str,
        hint_name: Optional[str] = None,
        client_port: Optional[int] = None,
    ) -> Dict[str, Any]:
        session_key = self._session_key(client_ip, client_port)
        clean_hint = hint_name.strip() if isinstance(hint_name, str) and hint_name.strip() else None
        psn_key = clean_hint.lower() if clean_hint and self.subscriptions.is_real_psn_id(clean_hint) else None

        with self.lock:
            pid = self.session_to_pid.get(session_key)
            if pid is not None and psn_key and client_port is None:
                if psn_key in self.pid_by_psn and self.pid_by_psn[psn_key] != pid:
                    existing_pid = self.pid_by_psn[psn_key]
                    existing_info = self.pid_info.get(existing_pid, {})
                    existing_sk = str(existing_info.get('session_key') or '')
                    if ':' not in existing_sk or existing_sk not in self.session_to_pid:
                        pid = existing_pid
                        self.session_to_pid[session_key] = pid
                elif psn_key not in self.pid_by_psn:
                    cur_name = str(self.pid_info.get(pid, {}).get('name') or '').strip().lower()
                    if cur_name and self.subscriptions.is_real_psn_id(cur_name) and cur_name != psn_key:
                        pid = None

            if pid is None:
                if psn_key and psn_key in self.pid_by_psn and client_port is None:
                    pid = self.pid_by_psn[psn_key]
                elif client_port is None:
                    if not psn_key and client_ip in self.ip_to_pid:
                        pid = self.ip_to_pid[client_ip]
                    else:
                        pid = self._allocate_pid_unlocked(client_ip)
                else:
                    # Prefer an active in-progress login (http/gate/account) on this IP (newest first)
                    # so ACCOUNT CMD_LOGIN and MENU CMD_LOGIN + CMD_SET_CURRENTPLAYER always share the exact same pid.
                    in_progress = [
                        cand_pid for cand_pid, cand in self.pid_info.items()
                        if cand.get('ip') == client_ip and cand.get('stage', 'http') in ('http', 'gate', 'account')
                    ]
                    if in_progress:
                        unclaimed = in_progress[-1]
                    else:
                        unclaimed = next(
                            (
                                cand_pid for cand_pid, cand in self.pid_info.items()
                                if cand.get('ip') == client_ip
                                and str(cand.get('session_key') or '') not in self.session_to_pid
                            ),
                            None,
                        )
                    pid = unclaimed if unclaimed is not None else self._allocate_pid_unlocked(client_ip)
                    if unclaimed is not None:
                        old_sk = str(self.pid_info[pid].get('session_key') or '')
                        if old_sk and old_sk != session_key:
                            self.session_to_pid.pop(old_sk, None)

                self.session_to_pid[session_key] = pid
                self.ip_to_pid[client_ip] = pid

            if psn_key:
                self.pid_by_psn[psn_key] = pid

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

            pinfo = self.pid_info.setdefault(pid, {
                'pid': pid,
                'account_id': str(pid),
                'name': prof.get('display_name') or default_name,
                'ip': client_ip,
                'session_key': session_key,
                'stage': 'http',
                'udp_port': 5730,
                'host_addr': make_addr_dict(client_ip, 5730),
                'reflexive_addr': make_addr_dict(client_ip, 5730),
                'relayed_addr': make_empty_addr_dict(),
                'ntl_nat_type': 270532785,
                'lang': 'US',
                'online_mode_bucket': None,
                'lobby_id': 1,
                'block_id': 1,
                'room_id': 0,
                'watching_roomlist': False,
                'roomlist_watch_rqid': 1,
                'roomplayerlist_watch_rqid': 1,
                'watch_matching_rqid': None,
                'qm_profile': {},
                'achievements': [0] * 16,
                'gameplan_data': '',
                'gameplan_data_size': 0,
                'qm_options': {
                    'is_pass_level': 'NO',
                    'rating_level': 'NO',
                    'team_class': 'NO',
                    'ping_level': 'NO',
                    'is_team_power_lv': 'NO',
                    'is_league': 'NO',
                },
            })
            old_ip = pinfo.get('ip')
            pinfo['ip'] = client_ip
            pinfo['session_key'] = session_key
            if old_ip != client_ip:
                pinfo['host_addr'] = make_addr_dict(client_ip, int(pinfo.get('udp_port') or 5730))
                pinfo['reflexive_addr'] = make_addr_dict(client_ip, int(pinfo.get('udp_port') or 5730))
            if clean_hint:
                pinfo['name'] = clean_hint
            return pinfo

    def build_url_list(self, client_ip: str = '') -> List[Dict[str, str]]:
        # Keep 12 items (MessagePack fixarray 0x9c) and ~840B (< 1024B) total wire frame
        # so the response fits cleanly without compression and covers all Friendly Match HTTP lookups.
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
        ]

    def handle_rpc(self, rpc: Dict[str, Any], client_ip: str = '127.0.0.1', client_port: Optional[int] = None) -> Dict[str, Any]:
        msgid = str(rpc.get('msgid', ''))
        rqid = _to_int(rpc.get('rqid'), 1)
        now = int(time.time())
        session_key = self._session_key(client_ip, client_port)

        hint_name = None
        if isinstance(rpc.get('name'), str) and rpc['name'].strip() and msgid in ('CMD_CREATE_PLAYER', 'CMD_SET_CURRENTPLAYER'):
            hint_name = rpc['name'].strip()
        player = self._get_or_assign_player(client_ip, hint_name=hint_name, client_port=client_port)
        if client_port:
            if msgid == 'CMD_GET_SVRLIST':
                player['stage'] = 'gate'
            elif msgid in ('CMD_LOGIN', 'CMD_CREATE_PLAYER', 'CMD_SET_CURRENTPLAYER', 'CMD_GET_URLLIST'):
                if player.get('stage') != 'menu':
                    player['stage'] = 'account'
            elif msgid not in ('CMD_DISCONNECT',):
                player['stage'] = 'menu'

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
                self.evict_player_session(session_key)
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
            ulist = self.build_url_list(client_ip=client_ip)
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
            return {
                'msgid': 'CMD_GET_SVRVERSION',
                'rqid': rqid,
                'result': 'NOERR',
                'version': '1.00',
                'patch_version': str(rpc.get('patch_version') or '1.05.02'),
                'dlc_version': str(rpc.get('dlc_version') or '0.00'),
                'livedata_version': str(rpc.get('livedata_version') or '0'),
                'eula_version': '0.00',
                'eula_myclub_version': '0.00',
            }

        if msgid == 'CMD_GET_DLC_FILELIST':
            # Verified @ va=0x0161ca00 (JsonCpp over FLOW HTTP): dlcfile_list_count + dlcfile_list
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
                'announce_info': 'G442 Playstation - Local LAN Online Server Active.',
                'announce_basic_info': {
                    'announce_type': 'INFO',
                    'title': 'G442 Playstation',
                    'announce_id': 1,
                    'date': now,
                },
            }

        if msgid == 'CMD_DISCONNECT':
            with self.lock:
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
            in_session = bool(player.get('room_id'))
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
            # player_data is a single map (not a list) and division is an int.
            pdata = {
                'pid': int(player['pid']),
                'date': now,
                'match_num': 0,
                'point': 1000,
                'division': 1,
                'name': str(player['name']),
                'rating': 400,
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
            return {
                'msgid': 'CMD_GET_MANNER_WARN',
                'rqid': rqid,
                'result': 'NOERR',
                'warn_kind': 'NONE',
            }

        if msgid == 'CMD_GET_ONLINE_AD_FILE':
            return {
                'msgid': 'CMD_GET_ONLINE_AD_FILE',
                'rqid': rqid,
                'result': 'NOERR',
                'ad_banner_file_name': '',
                'ad_signage_file_name': '',
            }

        if msgid == 'CMD_GET_MATCHREJECTLIST':
            return {
                'msgid': 'CMD_GET_MATCHREJECTLIST',
                'rqid': rqid,
                'result': 'NOERR',
                'reject_list': [],
                'reject_list_num': 0,
            }

        if msgid == 'CMD_JOIN_ONLINE_MODE':
            detected_bucket = self._detect_online_mode_bucket(rpc)
            with self.lock:
                self._detach_player_from_room_unlocked(player)
                self._cleanup_quickmatch_unlocked(player['pid'], unpair_opponent=True)
                player['online_mode_bucket'] = detected_bucket
                player['watching_roomlist'] = False
                player['block_id'] = 1
                if detected_bucket == 'teamplay' and int(player.get('lobby_id') or 1) not in (3, 4):
                    player['lobby_id'] = 3
                elif detected_bucket == 'friendly' and int(player.get('lobby_id') or 1) not in (1, 2):
                    player['lobby_id'] = 1
            return {
                'msgid': 'CMD_JOIN_ONLINE_MODE',
                'rqid': rqid,
                'client': str(rpc.get('client') or 'NETCLIENT'),
                'result': 'NOERR',
            }

        if msgid == 'CMD_LEAVE_ONLINE_MODE':
            with self.lock:
                self._detach_player_from_room_unlocked(player)
                self._cleanup_quickmatch_unlocked(player['pid'], unpair_opponent=True)
                player['online_mode_bucket'] = None
                player['watching_roomlist'] = False
                player['lobby_id'] = 1
                player['block_id'] = 1
            return {
                'msgid': 'CMD_LEAVE_ONLINE_MODE',
                'rqid': rqid,
                'client': str(rpc.get('client') or 'NETCLIENT'),
                'result': 'NOERR',
            }

        if msgid == 'CMD_GET_OFTEN_USED_TEAM_LIST':
            return {
                'msgid': 'CMD_GET_OFTEN_USED_TEAM_LIST',
                'rqid': rqid,
                'result': 'NOERR',
                'used_team_id_list': [],
                'used_team_id_list_num': 0,
                'last_used_team_id': 0,
            }

        if msgid == 'CMD_GET_GP_ACHIEVEMENT':
            return {
                'msgid': 'CMD_GET_GP_ACHIEVEMENT',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'all_gp': 10000,
                'all_achievement_bit_array': list(player.get('achievements', [0] * 16)),
                'pes_point': 0,
            }

        if msgid == 'CMD_SET_GP_ACHIEVEMENT':
            if isinstance(rpc.get('new_achievement_bit_array'), list) and len(rpc['new_achievement_bit_array']) == 16:
                cur_ach = list(player.get('achievements', [0] * 16))
                player['achievements'] = [int(a) | int(b) for a, b in zip(cur_ach, rpc['new_achievement_bit_array'])]
            return {
                'msgid': 'CMD_SET_GP_ACHIEVEMENT',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'all_gp': 10000,
                'all_achievement_bit_array': list(player.get('achievements', [0] * 16)),
            }

        if msgid == 'CMD_GET_ROLE_RATING':
            return {
                'msgid': 'CMD_GET_ROLE_RATING',
                'rqid': rqid,
                'result': 'NOERR',
                'role_rating': [],
                'total_role_rating': 400,
                'total_role_match_num': 0,
            }

        if msgid == 'CMD_GET_POSITION_RATING':
            return {
                'msgid': 'CMD_GET_POSITION_RATING',
                'rqid': rqid,
                'result': 'NOERR',
                'pos_rating_list': [],
                'total_position_rating': 400,
                'total_position_match_num': 0,
            }

        if msgid == 'CMD_SET_PLAYERPROFILE':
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
            return {
                'msgid': 'CMD_GET_PLAYERINFO',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'name': str(target['name']),
                'xuid': 0,
                'xuid_one': 'NotImplement',
                'psn_user_id': {
                    'account_id': 0,
                    'online_id': str(target['name']),
                    'is_valid_cache': 'NO',
                },
                'favoriteTeam': '',
                'favoritePlayer': '',
                'intro': '',
                'rankmatch_stats': {
                    'division': 'D10',
                    'win_num': 0,
                    'lose_num': 0,
                    'draw_num': 0,
                    'match_num': 0,
                    'contWin_num': 0,
                    'contWinMax_num': 0,
                    'goal': 0,
                    'lostGoal': 0,
                    'rating': 400,
                },
            }

        if msgid == 'CMD_GET_DIVISION_INFO':
            target_pid = _to_int(rpc.get('pid'), 0) or int(player['pid'])
            target = self.pid_info.get(target_pid, player)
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
                'division_info': {
                    'division': 'D10',
                    'demotion_point': 7,
                    'promotion_point': 16,
                    'doublerank_promotion_point': 24,
                    'other_match_num': 0,
                    'match_record': {
                        'win_count': 0,
                        'lose_count': 0,
                        'draw_count': 0,
                        'win_s_max': 0,
                        'rating': 400,
                    },
                    'match_history_list': [],
                },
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

        if msgid == 'CMD_GET_COMPLG_MYENTRY_COMPEID':
            return {
                'msgid': 'CMD_GET_COMPLG_MYENTRY_COMPEID',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'compe_id': int(player.get('complg_entry_id', 0)),
            }

        if msgid == 'CMD_GET_COMPLG_LIST':
            compe_list_kind = str(rpc.get('compe_list_kind', 'NOW_PLAY'))
            compe_kind = str(rpc.get('compe_kind', 'KONAMI_CHAMPIONSHIP'))
            with self.lock:
                entries = self._build_complg_entries() if compe_list_kind in ('NOW_PLAY', 'ENTRY_OK', 'PLAN', '') else []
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
            with self.lock:
                entries = self._build_complg_entries()
            entry = next((e for e in entries if e['compe_id'] == cid), entries[0])
            compe_data = {
                'compe_kind': 'LEAGUE',
                'compe_license': entry['compe_license'],
                'compe_id': entry['compe_id'],
                'entry_start_time': entry['entry_start_time'],
                'entry_end_time': entry['entry_end_time'],
                'match_start_time': entry['match_start_time'],
                'match_end_time': entry['match_end_time'],
                'compe_end_time': entry['compe_end_time'],
                'compe_name': entry['compe_name'],
                'status': entry['status'],
                'category': entry['category'],
                'entry_limit': entry['entry_limit'],
                'entry_limit_division': entry['entry_limit_division'],
                'entry_limit_rating_min': entry['entry_limit_rating_min'],
                'entry_limit_rating_max': entry['entry_limit_rating_max'],
                'entry_limit_team_level_min': entry['entry_limit_team_level_min'],
                'entry_limit_team_level_max': entry['entry_limit_team_level_max'],
                'player_capacity': entry['player_capacity'],
                'player_num': entry['player_num'],
                'guest_count': 0,
                'banner_file_name': '',
                'use_national': 'YES',
                'use_club': 'YES',
                'useable_team_size': 0,
                'useable_team_id': [],
                'ad_file_name': '',
                'logo_file_name': '',
            }
            return {
                'msgid': 'CMD_GET_COMPLG_INFO',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'compe_data': compe_data,
            }

        if msgid == 'CMD_JOIN_COMPLG':
            cid = _to_int(rpc.get('compe_id'), 1)
            with self.lock:
                player['complg_entry_id'] = cid
            return {
                'msgid': 'CMD_JOIN_COMPLG',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'is_select_team': 'NO',
            }

        if msgid == 'CMD_ABSTAIN_COMPLG':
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
            team_id = _to_int(rpc.get('team_id'), 101)
            team_name = str(rpc.get('team_name') or player['name'])
            members = list(rpc.get('member') or [])
            with self.lock:
                player['complg_team'] = {
                    'team_id': team_id,
                    'team_name': team_name,
                    'member': members,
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
            target_pid = _to_int(rpc.get('pid'), 0) or int(player['pid'])
            target = self.pid_info.get(target_pid, player)
            ct = target.get('complg_team') or {}
            members = list(ct.get('member') or [])
            return {
                'msgid': 'CMD_GET_COMPLG_TEAM_DATA',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'pid': int(target['pid']),
                'team_id': int(ct.get('team_id', 101)),
                'team_name': str(ct.get('team_name') or target['name']),
                'name': str(target['name']),
                'xuid': 0,
                'xuid_one': 'NotImplement',
                'psn_user_id': make_default_psn_user_id(target['pid'], target['name']),
                'member_num': len(members),
                'member': members,
            }

        if msgid == 'CMD_GET_COMPLG_MYRESULTS':
            ct = player.get('complg_team') or {}
            return {
                'msgid': 'CMD_GET_COMPLG_MYRESULTS',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'my_rank': 1,
                'team_id': int(ct.get('team_id', 101)),
                'team_name': str(ct.get('team_name') or player['name']),
                'match_result_num': 0,
                'match_result_list': [],
            }

        if msgid == 'CMD_REQWATCH_COMPLG_PLAYERNUM':
            cid = _to_int(rpc.get('compe_id'), 0) or int(player.get('complg_entry_id', 0))
            with self.lock:
                if cid:
                    pnum = sum(1 for p in self.pid_info.values() if int(p.get('complg_entry_id', 0)) == cid)
                else:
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
        # 3. FRIENDLY MATCH & TEAM PLAY LOBBY / ROOM MANAGEMENT (ISOLATED SCOPES)
        # ------------------------------------------------------------------
        if msgid == 'CMD_GET_LOBBYLIST':
            # Verified @ va=0x01546b50
            detected = self._detect_online_mode_bucket(rpc)
            with self.lock:
                self._detach_player_from_room_unlocked(player)
                for _lob in self.lobbies.active_lobbies.values():
                    _lob.remove_player(str(player['pid']))
                player['watching_roomlist'] = False
                if detected is not None:
                    player['online_mode_bucket'] = detected
                bucket = player.get('online_mode_bucket')
                lobby_items = []
                for idx, (lid, lob) in enumerate(self.lobbies.active_lobbies.items(), start=1):
                    lob_mode = getattr(lob, 'mode', 'friendly')
                    if bucket in ('friendly', 'teamplay') and lob_mode != bucket:
                        continue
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
            is_tp = (
                player.get('online_mode_bucket') == 'teamplay'
                or int(player.get('lobby_id') or 1) in (3, 4)
                or int(player.get('block_id') or 1) == 3
            )
            return {
                'msgid': 'CMD_GET_LOBBYINFO',
                'rqid': rqid,
                'result': 'NOERR',
                'has_info': 'NO',
                'title': 'G442 Playstation',
                'sentence_intro': 'Server Team Play Lobby (Multi-PS3)' if is_tp else 'Server Friendly Match 1v1',
                'sentence_info': 'Pilih atau buat Room sesuai mode permainan Anda.',
            }

        if msgid == 'CMD_JOIN_LOBBY':
            lid = _to_int(rpc.get('lobby_id'), 1) or 1
            detected = self._detect_online_mode_bucket(rpc)
            with self.lock:
                old_lid = player.get('lobby_id')
                if old_lid and old_lid != lid:
                    old_lob = self.lobbies.get_lobby(str(old_lid))
                    if old_lob:
                        old_lob.remove_player(str(player['pid']))
                self._detach_player_from_room_unlocked(player)
                player['lobby_id'] = lid
                player['watching_roomlist'] = False
                if detected is not None:
                    player['online_mode_bucket'] = detected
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
                self._detach_player_from_room_unlocked(player)
                lid = player.get('lobby_id')
                lob = self.lobbies.get_lobby(str(lid)) if lid else None
                if lob:
                    lob.remove_player(str(player['pid']))
                player['watching_roomlist'] = False
                self._cleanup_quickmatch_unlocked(player['pid'], unpair_opponent=True)
            return {
                'msgid': 'CMD_LEAVE_LOBBY',
                'rqid': rqid,
                'result': 'NOERR',
            }

        if msgid == 'CMD_GET_BLOCKLIST':
            # Verified @ va=0x0151da7c..0x0151e220: count + bklist ([{block_id, name, player_num, max_player_num}])
            detected = self._detect_online_mode_bucket(rpc)
            with self.lock:
                if detected is not None:
                    player['online_mode_bucket'] = detected
                blocks = self._build_blocks_for_player_unlocked(player)
            return {
                'msgid': 'CMD_GET_BLOCKLIST',
                'rqid': rqid,
                'result': 'NOERR',
                'count': len(blocks),
                'bklist': blocks,
            }

        if msgid == 'CMD_JOIN_BLOCK':
            bid = _to_int(rpc.get('block_id'), 1) or 1
            detected = self._detect_online_mode_bucket(rpc)
            with self.lock:
                self._detach_player_from_room_unlocked(player)
                if detected is not None:
                    player['online_mode_bucket'] = detected
                player['block_id'] = bid
                player['watching_roomlist'] = False
            return {
                'msgid': 'CMD_JOIN_BLOCK',
                'rqid': rqid,
                'result': 'NOERR',
            }

        if msgid == 'CMD_LEAVE_BLOCK':
            with self.lock:
                self._detach_player_from_room_unlocked(player)
                player['block_id'] = 1
                player['watching_roomlist'] = False
            return {
                'msgid': 'CMD_LEAVE_BLOCK',
                'rqid': rqid,
                'result': 'NOERR',
            }

        if msgid == 'CMD_REQWATCH_BLOCK':
            with self.lock:
                bid = int(player.get('block_id') or 1)
                blocks = self._build_blocks_for_player_unlocked(player)
                blk = next((b for b in blocks if b['block_id'] == bid), blocks[0])
            return {
                'msgid': 'CMD_REQWATCH_BLOCK',
                'rqid': rqid,
                'result': 'NOERR',
                'block': {
                    'block_id': int(blk['block_id']),
                    'block_user_count': int(blk['player_num']),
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
            if player.get('room_id'):
                # Team Play Lobby (MULTI) expects gamerelay alongside game_sycom=P2P (teamplay_komunitas.pcap rqid=231)
                resp['gamerelay'] = {
                    'gamerelay_index': 0,
                    'grid': 1,
                    'ip_addr': self.resolve_ip_for_client(client_ip),
                    'port': 3479,
                    'sg_identifier': '',
                }
            return resp

        if msgid == 'CMD_GET_GAMERELAY_QUALITYCHECKLIST':
            return {
                'msgid': 'CMD_GET_GAMERELAY_QUALITYCHECKLIST',
                'rqid': rqid,
                'result': 'NOERR',
                'quality_check_data_list': [],
                'quality_check_data_num': 0,
                'quality_threshold_1': 150,
                'quality_threshold_2': 300,
                'quality_list': [],
                'quality_list_num': 0,
            }

        if msgid in ('CMD_SET_GAMERELAY_QUALITY', 'CMD_SET_GAMERELAY_MATCH_QUALITY'):
            return {
                'msgid': msgid,
                'rqid': rqid,
                'result': 'NOERR',
            }

        if msgid == 'CMD_CREATEJOIN_ROOM':
            with self.lock:
                self._detach_player_from_room_unlocked(player)
                detected = self._detect_online_mode_bucket(rpc)
                if detected is not None:
                    player['online_mode_bucket'] = detected
                room_id = self.next_room_id
                self.next_room_id += 1
                room_name = str(rpc.get('name') or f"Room {player['name']}")
                max_p = _to_int(rpc.get('max_players'), 2) or 2
                password = str(rpc.get('password') or '')
                initial_gameenv = self._merge_gameenv_from_rpc(
                    {'gametime': 10, 'pkOnOff': 'ON'},
                    rpc,
                    include_top_level=False,
                )
                for env_key in ('gametime', 'pkOnOff', 'exTime', 'subNum', 'injury', 'condition'):
                    if rpc.get(env_key) is not None:
                        initial_gameenv[env_key] = (
                            _to_int(rpc[env_key], 10) if env_key == 'gametime' else rpc[env_key]
                        )
                lid = int(player.get('lobby_id') or 1)
                bid = int(player.get('block_id') or 1)
                room_mode = self._infer_room_mode(player, max_p, rpc)
                lob_obj = self.lobbies.get_lobby(str(lid))
                if room_mode == 'teamplay':
                    lobby_label = lob_obj.room_name if (lob_obj and getattr(lob_obj, 'mode', '') == 'teamplay') else f"G442 Team Play 0{min(bid, 2)}"
                else:
                    lobby_label = lob_obj.room_name if lob_obj else f"G442 Friendly 0{min(bid, 2)}"
                room = {
                    'room_id': room_id,
                    'room_number': room_id,
                    'name': room_name,
                    'online_mode_bucket': player.get('online_mode_bucket'),
                    'room_mode': room_mode,
                    'lobby_id': lid,
                    'block_id': bid,
                    'lobby_name': lobby_label,
                    'owner_pid': player['pid'],
                    'owner_name': player['name'],
                    'owner_lang': player.get('lang', 'US'),
                    'max_players': max_p,
                    'is_passwd': 'YES' if password else 'NO',
                    'password': password,
                    'is_invite_limit': str(rpc.get('is_invite_limit') or 'NO'),
                    'vs_com': str(rpc.get('vs_com') or 'NO'),
                    'is_original_player': str(rpc.get('use_original_player') or rpc.get('is_original_player') or 'NO'),
                    'is_anyplayers': str(rpc.get('is_anyplayers') or 'NO'),
                    'is_select_gk': str(rpc.get('is_select_gk') or 'NO'),
                    'auto_start_num': _to_int(rpc.get('auto_start_num'), 0),
                    'game_rating_limit': str(rpc.get('game_rating_limit') or 'NONE'),
                    'status': 'WAITING',
                    'game_phase': 'WAIT',
                    'players': [player['pid']],
                    'entry_map': {player['pid']: {'entry': 'FALSE', 'side': 'HOME'}},
                    'match_id': self.next_match_id,
                    'gameenv': initial_gameenv,
                }
                self.next_match_id += 1
                self.rooms[room_id] = room
                player['room_id'] = room_id
                player['watching_roomlist'] = False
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
            with self.lock:
                req_rid = _to_int(rpc.get('room_id'), 0)
                if req_rid:
                    room_id = req_rid
                else:
                    scoped_ids = [
                        r_id for r_id, r_obj in self.rooms.items()
                        if self._room_matches_player_scope(r_obj, player)
                    ]
                    room_id = scoped_ids[0] if scoped_ids else 0
                room = self.rooms.get(room_id)
                if room is None:
                    return {
                        'msgid': 'CMD_JOIN_ROOM_NTL',
                        'rqid': rqid,
                        'client': 'NETCLIENT',
                        'result': 'ERR_FAIL',
                    }
                if (
                    player['pid'] not in room['players']
                    and len(room['players']) >= int(room.get('max_players') or 2)
                ):
                    return {
                        'msgid': 'CMD_JOIN_ROOM_NTL',
                        'rqid': rqid,
                        'client': 'NETCLIENT',
                        'result': 'ERR_FAIL',
                    }
                if (
                    player['pid'] not in room['players']
                    and room.get('is_passwd') == 'YES'
                    and room.get('password')
                    and rpc.get('password') is not None
                    and str(rpc.get('password')) != str(room['password'])
                ):
                    return {
                        'msgid': 'CMD_JOIN_ROOM_NTL',
                        'rqid': rqid,
                        'client': 'NETCLIENT',
                        'result': 'ERR_PASSWD',
                    }

                if int(player.get('room_id') or 0) not in (0, room_id):
                    self._detach_player_from_room_unlocked(player)

                is_new_joiner = False
                if player['pid'] not in room['players']:
                    # A room with at most one occupant cannot be mid-match: clear any stale
                    # PLAYING/SETENV state so an invited friend never auto-starts the old match.
                    if len(room['players']) <= 1 and (
                        str(room.get('status') or '').upper() != 'WAITING'
                        or str(room.get('game_phase') or 'WAIT').upper() not in self._LOBBY_PHASES
                    ):
                        self._reset_room_to_waiting_unlocked(room)
                    room['players'].append(player['pid'])
                    room.setdefault('member_phase', {})[player['pid']] = 'WAIT'
                    is_new_joiner = True
                default_side = 'HOME' if (len(room['players']) % 2 == 1 and int(room.get('max_players') or 2) > 2) else 'AWAY'
                room.setdefault('entry_map', {}).setdefault(player['pid'], {'entry': 'FALSE', 'side': default_side})
                player['room_id'] = room_id
                owner_pid = room['owner_pid']
                owner = self.pid_info.get(owner_pid, player)

                entries = self._build_room_entries(room, player['pid'])
                room_item = self._build_roomlist_item(room)
                joiner_idx = room['players'].index(player['pid'])
                joiner_pitem = self._build_roomplayer_item(player, joiner_idx, owner_pid)

                # Pushes to joiner (matched to trafikomunitas.pcap rqid=74)
                self.pending_pushes.setdefault(session_key, []).append({
                    'msgid': 'CMD_WATCH_ENTRY_GAME',
                    'rqid': 1,
                    'client': 'NETCLIENT',
                    'result': 'NOERR',
                    'entry_count': len(entries),
                    'entrygame': entries,
                })
                self.pending_pushes.setdefault(session_key, []).append({
                    'msgid': 'CMD_REQWATCHL_ROOMLIST',
                    'rqid': int(player.get('roomlist_watch_rqid', 1)),
                    'client': 'NETCLIENT',
                    'result': 'NOERR',
                    'list_type': 'UPDATE',
                    'list_num': 1,
                    'list_key_name': 'room_id',
                    'list_data': [room_item],
                })
                self.pending_pushes.setdefault(session_key, []).append({
                    'msgid': 'CMD_WATCH_DECIDE_GAMEENV',
                    'rqid': 1,
                    'client': 'NETCLIENT',
                    'result': 'NOERR',
                    'game_env': dict(room['gameenv']),
                })
                player['watching_roomlist'] = False

                # Real-time cross-PS3 pushes to existing room member(s)
                if is_new_joiner:
                    for mpid in room['players']:
                        if mpid == player['pid']:
                            continue
                        peer = self.pid_info.get(mpid)
                        peer_target = self._push_target(peer)
                        if not peer or not peer_target:
                            continue
                        self.pending_pushes.setdefault(peer_target, []).append({
                            'msgid': 'CMD_REQWATCHL_ROOMPLAYERLIST_NTL',
                            'rqid': int(peer.get('roomplayerlist_watch_rqid', 1)),
                            'client': 'NETCLIENT',
                            'result': 'NOERR',
                            'list_type': 'ADD',
                            'list_num': 1,
                            'list_key_name': 'pid',
                            'list_data': [joiner_pitem],
                        })
                        self.pending_pushes.setdefault(peer_target, []).append({
                            'msgid': 'CMD_WATCH_ENTRY_GAME',
                            'rqid': 1,
                            'client': 'NETCLIENT',
                            'result': 'NOERR',
                            'entry_count': len(entries),
                            'entrygame': entries,
                        })

                self._push_roomlist_watch_unlocked('UPDATE', room_item, exclude_ips=(session_key,), room=room)

            return {
                'msgid': 'CMD_JOIN_ROOM_NTL',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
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
                if int(player.get('room_id') or 0) in self.rooms:
                    self._detach_player_from_room_unlocked(player)
                else:
                    self._cleanup_quickmatch_unlocked(player['pid'], unpair_opponent=True)
                    player['room_id'] = 0
            return {
                'msgid': 'CMD_LEAVE_ROOM',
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
                    if 'password' in rpc and rpc.get('password') is not None:
                        pwd = str(rpc['password'])
                        rm['password'] = pwd
                        if 'is_passwd' not in rpc:
                            rm['is_passwd'] = 'YES' if pwd else 'NO'
                    if rpc.get('is_passwd') in ('YES', 'NO'):
                        rm['is_passwd'] = str(rpc['is_passwd'])
                        if rm['is_passwd'] == 'NO':
                            rm['password'] = ''
                    for opt_key in ('is_invite_limit', 'vs_com', 'is_anyplayers', 'is_select_gk', 'game_rating_limit'):
                        if rpc.get(opt_key) is not None:
                            rm[opt_key] = str(rpc[opt_key])
                    if rpc.get('use_original_player') is not None or rpc.get('is_original_player') is not None:
                        rm['is_original_player'] = str(
                            rpc.get('use_original_player') if rpc.get('use_original_player') is not None else rpc.get('is_original_player')
                        )
                    if rpc.get('auto_start_num') is not None:
                        rm['auto_start_num'] = _to_int(rpc.get('auto_start_num'), rm['auto_start_num'])
                    if isinstance(rpc.get('game_env'), dict) or isinstance(rpc.get('gameenv'), dict):
                        rm['gameenv'] = self._merge_gameenv_from_rpc(rm['gameenv'], rpc, include_top_level=False)

                    updated_item = self._build_roomlist_item(rm)
                    self._push_roomlist_watch_unlocked('UPDATE', updated_item, room=rm)
                    for mpid in rm['players']:
                        peer = self.pid_info.get(mpid)
                        if peer and peer.get('ip') and not peer.get('watching_roomlist'):
                            self.pending_pushes.setdefault(self._push_target(peer), []).append({
                                'msgid': 'CMD_REQWATCHL_ROOMLIST',
                                'rqid': int(peer.get('roomlist_watch_rqid', 1)),
                                'client': 'NETCLIENT',
                                'result': 'NOERR',
                                'list_type': 'UPDATE',
                                'list_num': 1,
                                'list_key_name': 'room_id',
                                'list_data': [updated_item],
                            })
            return {
                'msgid': 'CMD_SET_ROOM_OPTION',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_GET_ROOM_OPTION':
            with self.lock:
                rid = _to_int(rpc.get('room_id'), 0) or player.get('room_id', 0)
                rm = self.rooms.get(rid)
                resp_opt: Dict[str, Any] = {
                    'msgid': 'CMD_GET_ROOM_OPTION',
                    'rqid': rqid,
                    'client': 'NETCLIENT',
                    'result': 'NOERR',
                }
                if rm:
                    resp_opt.update(self._build_roomlist_item(rm))
                    resp_opt['use_original_player'] = str(rm.get('is_original_player', 'NO'))
                    resp_opt['game_rating_limit'] = str(rm.get('game_rating_limit', 'NONE'))
                    resp_opt['vs_com'] = str(rm.get('vs_com', 'NO'))
                    resp_opt['game_env'] = dict(rm['gameenv'])
                return resp_opt

        if msgid == 'CMD_REQWATCHL_ROOMLIST':
            detected = self._detect_online_mode_bucket(rpc)
            with self.lock:
                if detected is not None:
                    player['online_mode_bucket'] = detected
                player['watching_roomlist'] = True
                player['roomlist_watch_rqid'] = rqid
                list_data = [
                    self._build_roomlist_item(rm)
                    for rm in self.rooms.values()
                    if self._room_matches_player_scope(rm, player)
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
                plist = [
                    self._build_roomplayer_item(self.pid_info.get(mpid, player), idx, owner_pid)
                    for idx, mpid in enumerate(pids)
                ]
                in_this_room = (player.get('room_id') == rid and rid != 0)
                if in_this_room:
                    player['roomplayerlist_watch_rqid'] = rqid
                    # Creator skips CMD_JOIN_ROOM_NTL, so push initial CMD_WATCH_ENTRY_GAME when alone in room
                    if len(pids) == 1:
                        entries = self._build_room_entries(rm, player['pid'])
                        self.pending_pushes.setdefault(session_key, []).append({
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
                            self.pending_pushes.setdefault(self._push_target(peer), []).append({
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
                'gameNum': 1 if entry_str == 'TRUE' else 0,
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
            with self.lock:
                if isinstance(raw_targets, list) and raw_targets:
                    targets = [_to_int(x, 0) for x in raw_targets if _to_int(x, 0)]
                else:
                    sess = self._get_active_session_unlocked(player)
                    targets = [mpid for mpid in (sess['players'] if sess else []) if mpid != player['pid']]
                for tpid in targets:
                    peer = self.pid_info.get(tpid)
                    if peer and peer.get('ip'):
                        self.pending_pushes.setdefault(self._push_target(peer), []).append({
                            'msgid': 'CMD_WATCH_NOTICE',
                            'rqid': rqid,
                            'client': 'NETCLIENT',
                            'result': 'NOERR',
                            'data': notice_data,
                        })
            return {
                'msgid': 'CMD_SEND_NOTICE',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_SEND_TEXTCHAT':
            with self.lock:
                sess = self._get_active_session_unlocked(player)
                targets = list(sess['players']) if sess else []
                for tpid in targets:
                    peer = self.pid_info.get(tpid)
                    if peer and peer.get('ip'):
                        self.pending_pushes.setdefault(self._push_target(peer), []).append({
                            'msgid': 'CMD_WATCH_TEXTCHAT',
                            'rqid': 1,
                            'client': 'NETCLIENT',
                            'result': 'NOERR',
                            'pid': int(player['pid']),
                            'name': str(player['name']),
                            'text': str(rpc.get('text') or ''),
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
                if sess and sess.get('status') != 'SETENV':
                    sess['status'] = 'SETENV'
                    for mpid in sess['players']:
                        peer = self.pid_info.get(mpid)
                        if peer and peer.get('ip'):
                            self.pending_pushes.setdefault(self._push_target(peer), []).append({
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
                    sess.setdefault('member_phase', {})[player['pid']] = phase
                    is_real_room = sess is self.rooms.get(int(player.get('room_id') or 0))
                    if (
                        is_real_room
                        and phase.upper() in self._LOBBY_PHASES
                        and str(sess.get('status') or '').upper() != 'WAITING'
                    ):
                        # Match finished: the owner OR every member back in the lobby reopens the room.
                        everyone_in_lobby = all(
                            str(sess['member_phase'].get(mpid, '')).upper() in self._LOBBY_PHASES
                            for mpid in sess['players']
                        )
                        if player['pid'] == sess['owner_pid'] or everyone_in_lobby:
                            self._reset_room_to_waiting_unlocked(sess)
                    if player['pid'] == sess['owner_pid']:
                        if phase in ('SETENV', 'DATASYNC') and sess.get('status') != 'SETENV':
                            sess['status'] = 'SETENV'
                            for mpid in sess['players']:
                                peer = self.pid_info.get(mpid)
                                if peer and peer.get('ip'):
                                    self.pending_pushes.setdefault(self._push_target(peer), []).append({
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
                        elif phase == 'WAIT' and sess.get('status') != 'WAITING':
                            sess['status'] = 'WAITING'
                            for mpid in sess['players']:
                                peer = self.pid_info.get(mpid)
                                if peer and peer.get('ip'):
                                    self.pending_pushes.setdefault(self._push_target(peer), []).append({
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
                        elif phase == 'WAITING' and sess.get('status') != 'WAITING':
                            # Room is now waiting - send UPDATE to all players with current status
                            sess['status'] = 'WAITING'
                            room_item = self._build_roomlist_item(sess)
                            for mpid in sess['players']:
                                peer = self.pid_info.get(mpid)
                                if peer and peer.get('ip'):
                                    self.pending_pushes.setdefault(self._push_target(peer), []).append({
                                        'msgid': 'CMD_REQWATCHL_ROOMLIST',
                                        'rqid': int(peer.get('roomlist_watch_rqid', 1)),
                                        'client': 'NETCLIENT',
                                        'result': 'NOERR',
                                        'list_type': 'UPDATE',
                                        'list_num': 1,
                                        'list_key_name': 'room_id',
                                        'list_data': [room_item],
                                    })
                            if not sess.get('is_quickmatch'):
                                self._push_roomlist_watch_unlocked('UPDATE', room_item, room=sess)
                        elif phase == 'PLAY' and sess.get('status') != 'PLAYING':
                            # Room is now playing - send UPDATE to all players with current status
                            sess['status'] = 'PLAYING'
                            room_item = self._build_roomlist_item(sess)
                            for mpid in sess['players']:
                                peer = self.pid_info.get(mpid)
                                if peer and peer.get('ip'):
                                    self.pending_pushes.setdefault(self._push_target(peer), []).append({
                                        'msgid': 'CMD_WATCH_ROOMSTATE',
                                        'rqid': 1,
                                        'client': 'NETCLIENT',
                                        'result': 'NOERR',
                                        'event': 'StateChanged',
                                        'owner_pid': int(sess['owner_pid']),
                                        'state': 'PLAYING',
                                    })
                                    self.pending_pushes.setdefault(self._push_target(peer), []).append({
                                        'msgid': 'CMD_REQWATCHL_ROOMLIST',
                                        'rqid': int(peer.get('roomlist_watch_rqid', 1)),
                                        'client': 'NETCLIENT',
                                        'result': 'NOERR',
                                        'list_type': 'UPDATE',
                                        'list_num': 1,
                                        'list_key_name': 'room_id',
                                        'list_data': [room_item],
                                    })
                            if not sess.get('is_quickmatch'):
                                self._push_roomlist_watch_unlocked('UPDATE', room_item, room=sess)
            return {
                'msgid': 'CMD_CHANGE_GAMEPHASE',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_GET_MATCHID':
            rid = player.get('room_id', 0)
            rm = self.rooms.get(rid)
            mid = str(rm['match_id'] if rm else self.next_match_id)
            return {
                'msgid': 'CMD_GET_MATCHID',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'match_id': mid,
            }

        if msgid == 'CMD_SET_GAMEPLAN':
            if isinstance(rpc.get('gameplan_data'), str):
                player['gameplan_data'] = rpc['gameplan_data']
                player['gameplan_data_size'] = _to_int(rpc.get('gameplan_data_size'), 0) or len(rpc['gameplan_data'])
            return {
                'msgid': 'CMD_SET_GAMEPLAN',
                'rqid': rqid,
                'result': 'NOERR',
            }

        if msgid == 'CMD_GET_GAMEPLAN':
            return {
                'msgid': 'CMD_GET_GAMEPLAN',
                'rqid': rqid,
                'result': 'NOERR',
                'gameplan_data': str(player.get('gameplan_data', '')),
                'gameplan_data_size': int(player.get('gameplan_data_size', 0)),
            }

        if msgid == 'CMD_GET_GAME_TEAM_LIST':
            return {
                'msgid': 'CMD_GET_GAME_TEAM_LIST',
                'rqid': rqid,
                'result': 'NOERR',
                'team_list': [],
                'team_list_num': 0,
            }

        # ------------------------------------------------------------------
        # 5. QUICK MATCH (1v1 LAN MATCHMAKING)
        # ------------------------------------------------------------------
        if msgid == 'CMD_GET_QUICKMATCHOPTION':
            # Verified @ va=0x01596c5c: all 6 option fields are STR
            opts = player['qm_options']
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
            for k in ('is_pass_level', 'rating_level', 'team_class', 'ping_level', 'is_team_power_lv', 'is_league'):
                if isinstance(rpc.get(k), str):
                    player['qm_options'][k] = rpc[k]
            return {
                'msgid': 'CMD_SET_QUICKMATCHOPTION',
                'rqid': rqid,
                'result': 'NOERR',
            }

        if msgid == 'CMD_START_MATCHING':
            with self.lock:
                self._cleanup_quickmatch_unlocked(player['pid'], unpair_opponent=True)
                player['watch_matching_rqid'] = None
                player['start_matching_rqid'] = rqid
                qmp = player.setdefault('qm_profile', {})
                for k in (
                    'base_team_id', 'team_name', 'team_power', 'team_power_lv',
                    'ml_team_name', 'ml_base_team_id', 'league', 'is_pes_league_mode',
                    'has_guestplayer', 'division', 'rating', 'manner', 'region',
                ):
                    if k in rpc and rpc[k] is not None:
                        qmp[k] = rpc[k]

                matching_type = str(rpc.get('matching_type', 'OC_QUICK'))
                compe_id = int(player.get('complg_entry_id', 0)) if matching_type == 'COMPE' else 0
                player['matching_key'] = (matching_type, compe_id)

                if player['pid'] not in self.quickmatch_queue:
                    self.quickmatch_queue.append(player['pid'])
                # Drop any disconnected/stale queue entries before pairing
                self.quickmatch_queue = [qpid for qpid in self.quickmatch_queue if qpid in self.pid_info]
                same_mode = [
                    qpid for qpid in self.quickmatch_queue
                    if self.pid_info[qpid].get('matching_key', ('OC_QUICK', 0)) == player['matching_key']
                ]
                if len(same_mode) >= 2:
                    p1 = same_mode[0]
                    p2 = same_mode[1]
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
                    }
                    self.next_match_id += 1
                    self.quickmatch_pairs[p1] = pair_info
                    self.quickmatch_pairs[p2] = pair_info

                    # Push CMD_WATCH_MATCHING (FOUND then FINISH) to BOTH p1 and p2
                    for mpid in (p1, p2):
                        peer = self.pid_info.get(mpid)
                        if peer and peer.get('ip'):
                            watch_rqid = int(peer.get('watch_matching_rqid') or peer.get('start_matching_rqid', 1))
                            pushes = self.pending_pushes.setdefault(self._push_target(peer), [])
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
            return {
                'msgid': 'CMD_START_MATCHING',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_CANCEL_MATCHING':
            with self.lock:
                self._cleanup_quickmatch_unlocked(player['pid'], unpair_opponent=True)
            return {
                'msgid': 'CMD_CANCEL_MATCHING',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_WATCH_MATCHING_CONDITION':
            return {
                'msgid': 'CMD_WATCH_MATCHING_CONDITION',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'rating_min': 0,
                'rating_max': 9999,
                'manner_min': 'C',
                'manner_max': 'AAA',
            }

        if msgid == 'CMD_WATCH_MATCHING':
            with self.lock:
                player['watch_matching_rqid'] = rqid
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
                                self.pending_pushes.setdefault(self._push_target(peer), []).append({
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
                if sess:
                    sess['gameenv'] = self._merge_gameenv_from_rpc(sess.get('gameenv', {}), rpc, include_top_level=True)
                    game_env_update = dict(sess['gameenv'])
                    player['last_gameenv'] = dict(game_env_update)
                    if not sess.get('is_quickmatch'):
                        updated_item = self._build_roomlist_item(sess)
                        self._push_roomlist_watch_unlocked('UPDATE', updated_item, room=sess)
                        for mpid in sess['players']:
                            peer = self.pid_info.get(mpid)
                            if peer and peer.get('ip') and not peer.get('watching_roomlist'):
                                self.pending_pushes.setdefault(self._push_target(peer), []).append({
                                    'msgid': 'CMD_REQWATCHL_ROOMLIST',
                                    'rqid': int(peer.get('roomlist_watch_rqid', 1)),
                                    'client': 'NETCLIENT',
                                    'result': 'NOERR',
                                    'list_type': 'UPDATE',
                                    'list_num': 1,
                                    'list_key_name': 'room_id',
                                    'list_data': [updated_item],
                                })
                    targets = [self.pid_info.get(mpid) for mpid in sess['players']]
                else:
                    base_env = player.get('last_gameenv') or {'gametime': 10, 'pkOnOff': 'ON'}
                    game_env_update = self._merge_gameenv_from_rpc(base_env, rpc, include_top_level=True)
                    player['last_gameenv'] = dict(game_env_update)
                    targets = [player]

                for peer in targets:
                    if peer and peer.get('ip'):
                        watch_rqid = int(peer.get('decide_gameenv_rqid', 1) or 1)
                        self.pending_pushes.setdefault(self._push_target(peer), []).append({
                            'msgid': 'CMD_WATCH_DECIDE_GAMEENV',
                            'rqid': watch_rqid,
                            'client': 'NETCLIENT',
                            'result': 'NOERR',
                            'game_env': dict(game_env_update),
                        })
            return {
                'msgid': 'CMD_SET_GAMEENV',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'game_env': dict(game_env_update),
            }

        if msgid in ('CMD_WATCH_DECIDE_GAMEENV', 'CMD_GET_GAMEENV', 'CMD_GET_DECIDE_GAMEENV'):
            with self.lock:
                if msgid == 'CMD_WATCH_DECIDE_GAMEENV':
                    player['decide_gameenv_rqid'] = rqid
                sess = self._get_active_session_unlocked(player)
                current_env = (
                    dict(sess['gameenv'])
                    if sess and isinstance(sess.get('gameenv'), dict)
                    else dict(player.get('last_gameenv') or {'gametime': 10, 'pkOnOff': 'ON'})
                )
                return {
                    'msgid': msgid,
                    'rqid': rqid,
                    'client': 'NETCLIENT',
                    'result': 'NOERR',
                    'game_env': current_env,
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
        return {
            'msgid': msgid,
            'rqid': rqid,
            'client': str(rpc.get('client') or 'NETCLIENT'),
            'result': 'NOERR',
        }
