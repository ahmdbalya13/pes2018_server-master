"""
Konami NCL RPC Dispatcher & Stateful Session Router for PES 2018 (PS3).

All field names and MessagePack value types (str vs uint vs int vs list vs dict vs Base64 str)
are verified directly against the PowerPC64 response deserializers in PES 2018 PS3 EBOOT.ELF
(Patch 1.05.02, va=0x014f0000..0x01660000) and Online Server Store handlers (va=0x00b7ca44..0x00d10900).

handle_rpc() returns the direct reply for one request; events for other consoles
(room list, room players, entry, room state, notices, chat, game env) are queued in
pending_pushes and sent by the gate server right after the reply.
"""

import base64
import json
import logging
import re
import socket
import struct
import threading
import time
from typing import Any, Dict, List, Optional

from game.lobby_manager import LobbyManager
from game.match_manager import MatchManager
from config.logging_setup import log_error
from game.profile_store import PlayerProfileStore
from network.ncl_codec import decode_nested_map

logger = logging.getLogger('PES2018_NCL')

# Server roles returned by CMD_GET_SVRLIST, in order; svrgid = position (1-based).
_SVRLIST_ROLES = ('GATE', 'ACCOUNT', 'ACCOUNT', 'ACCOUNT', 'MENU', 'MENU')

# Network profiles carried in CMD_GET_SERVER_ENV 'proto_opt'.
_PROTO_OPT_LEVELS = (
    'CS', 'P2P', 'CS_HIGH_LEVEL', 'P2P_HIGH_LEVEL', 'CS_LOW_LEVEL', 'P2P_LOW_LEVEL',
    'CS_GIVE_UP_QUICKLY_LEVEL', 'P2P_GIVE_UP_QUICKLY_LEVEL',
)

# Commands verified in EBOOT.ELF to need only msgid/rqid/client/result. Anything else that
# reaches the generic acknowledgement is logged as UNHANDLED so missing handlers are visible.
_SIMPLE_ACK_COMMANDS = frozenset({
    'CMD_SEND_PSID',
    'CMD_CREATE_PLAYER',
    'CMD_SEND_HEARTBEAT',
    'CMD_SEND_ALIVE',
    'CMD_SET_GAMETEAM',
    'CMD_SEND_MATCH_TEAM_INFO',
    'CMD_SEND_GAME_RESULT',
})

# Match settings carried as the nested 'game_env' map by CMD_SET_GAMEENV (va=0x015d8fd4),
# CMD_WATCH_DECIDE_GAMEENV (va=0x0160b1c8) and the room list 'gameenv' (va=0x015bbf04).
# All three EBOOT parsers read these 8 fields; field -> type.
_GAMEENV_FIELDS = {
    'cpuLevel': str,
    'gametime': int,
    'injury': str,
    'ball_type': int,
    'exGame': str,
    'pkOnOff': str,
    'substitution': int,
    'limitTime': str,
}

# Room settings until the owner sends CMD_SET_GAMEENV: exactly what both rental PS3s sent
# (5 real CMD_SET_GAMEENV requests on 2026-12-06 all carried these values).
_DEFAULT_GAMEENV = {
    'cpuLevel': 'HARDEST',
    'gametime': 10,
    'injury': 'YES',
    'ball_type': 19,
    'exGame': 'NO',
    'pkOnOff': 'NO',
    'substitution': 3,
    'limitTime': 'MIDDLE',
}


def _build_proto_opt(with_key_exchange: bool) -> str:
    """
    Build the compact JSON string for CMD_GET_SERVER_ENV 'proto_opt'.

    Matched to the working community server: at login every profile only enables voice
    chat; once the PS3 is in online mode (Friendly Match / Quick Match) each profile also
    carries the P2P KeyExchangeEncryptionKey "PESSERVERKEY2018" (as a list of byte values).
    The EBOOT reads it into each profile's 'Domain' settings (va=0x00c8ad04..0x00c8f994).

    Args:
        with_key_exchange: True after CMD_JOIN_ONLINE_MODE, or in a room / Quick Match pair.

    Returns:
        JSON text without whitespace, e.g. '{"CS":{"OnlineSystem":{"VoiceChatEnable":true}},...}'.
    """
    level: Dict[str, Any] = {}
    if with_key_exchange:
        level['Domain'] = {'KeyExchangeEncryptionKey': list(b'PESSERVERKEY2018')}
    level['OnlineSystem'] = {'VoiceChatEnable': True}
    return json.dumps({name: level for name in _PROTO_OPT_LEVELS}, separators=(',', ':'))


_PROTO_OPT_LOBBY = _build_proto_opt(with_key_exchange=False)
_PROTO_OPT_IN_SESSION = _build_proto_opt(with_key_exchange=True)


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


def _parse_game_env(value: Any) -> Dict[str, Any]:
    """
    Read the nested 'game_env' struct of a PS3 request.

    Args:
        value: The request's 'game_env' field (raw MessagePack blob or dict).

    Returns:
        Only the known _GAMEENV_FIELDS that have the expected type (may be fewer than 8).
    """
    parsed = decode_nested_map(value) or {}
    out: Dict[str, Any] = {}
    for key, typ in _GAMEENV_FIELDS.items():
        val = parsed.get(key)
        if typ is int and isinstance(val, int) and not isinstance(val, bool):
            out[key] = val
        elif typ is str and isinstance(val, str):
            out[key] = str(val)
    return out


def _clip_text(value: Any, limit: int = 300) -> str:
    """
    Render a PS3 request field for a single log line.

    Args:
        value: Field value (str, bytes from the raw msgpack dialect, number or None).
        limit: Maximum characters kept; longer text is cut and marked with its full length.

    Returns:
        repr() of the (decoded) text, with newlines escaped so one record stays on one line.
    """
    if isinstance(value, (bytes, bytearray)):
        value = bytes(value).decode('utf-8', errors='replace')
    text = '' if value is None else str(value)
    if len(text) > limit:
        return repr(text[:limit]) + f'...(+{len(text) - limit} chars)'
    return repr(text)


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
    """Build an IPv4 ntl_sockaddr map {address_family: 1, sa_data: <Base64>} for P2P address fields."""
    return {
        'address_family': 1,
        'sa_data': encode_sockaddr_in_b64(ip_str, port),
    }


def make_empty_addr_dict() -> Dict[str, Any]:
    """Build an empty ntl_sockaddr map (address_family 0), used for 'relayed_addr' (no TURN relay)."""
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


def make_default_psn_user_id(name: str) -> Dict[str, Any]:
    """Build a 'psn_user_id' map with the display name as online_id and no real PSN account."""
    return {
        'account_id': 0,
        'online_id': str(name),
        'is_valid_cache': 'NO',
    }


def make_default_npid(name: str) -> Dict[str, Any]:
    """Build a placeholder SceNpId map ('npid') for a player name (handle truncated to 16 chars)."""
    return {
        'handler': {
            'data': str(name)[:16],
            'term': 0,
            'dummy': [0, 0, 0],
        },
        'opt': list(b'a5idps3\x00'),
        'reserved': [1, 0, 0, 0, 0, 0, 0, 0],
    }


def _parse_npid(value: Any) -> Optional[Dict[str, Any]]:
    """
    Read the PS3's own SceNpId from CMD_SET_CURRENTPLAYER 'npid' (nested blob, with 'handler'
    nested again) into the same shape make_default_npid() returns, so it can be echoed back.

    Real example (PS3 192.168.1.48): handler {data 'gaming442_', term 0, dummy [0,0,0]},
    opt = bytes of 'a0idps3' + 0x00, reserved [1,0,0,0,0,0,0,0]. 'opt' differs per console
    (192.168.1.35 sends 'a5idps3' + 0x00), so a fixed default is wrong for other consoles.

    Returns:
        The npid map, or None when the value is missing or not in that shape.
    """
    npid = decode_nested_map(value)
    handler = decode_nested_map(npid.get('handler')) if npid else None
    if not npid or not handler:
        return None

    def int_list(v: Any, size: int) -> Optional[List[int]]:
        ok = isinstance(v, list) and len(v) == size and all(isinstance(x, int) and 0 <= x <= 255 for x in v)
        return list(v) if ok else None

    data, term = handler.get('data'), handler.get('term')
    dummy = int_list(handler.get('dummy'), 3)
    opt, reserved = int_list(npid.get('opt'), 8), int_list(npid.get('reserved'), 8)
    if not isinstance(data, str) or not isinstance(term, int) or None in (dummy, opt, reserved):
        return None
    return {
        'handler': {'data': str(data), 'term': term, 'dummy': dummy},
        'opt': opt,
        'reserved': reserved,
    }


def _player_npid(p: Dict[str, Any]) -> Dict[str, Any]:
    """The npid to send for a player: its own (from CMD_SET_CURRENTPLAYER) if known, else the default."""
    own = p.get('npid')
    if own:
        return {'handler': dict(own['handler'], dummy=list(own['handler']['dummy'])),
                'opt': list(own['opt']), 'reserved': list(own['reserved'])}
    return make_default_npid(p['name'])


def make_default_xsession_info() -> Dict[str, Any]:
    """Build an empty Xbox 'xsession_info' map; the shared NCL schema requires it even on PS3."""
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
    """Build an empty Xbox 'xnaddr' map; the shared NCL schema requires it even on PS3."""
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
    ):
        """
        Args:
            lan_ip: Server IP advertised in CMD_GET_SVRLIST, URL lists and game relay info.
            gate_port: NCL TCP port advertised for GATE/ACCOUNT/MENU (normally 12000).
            http_port: Port used to build the HTTP URLs in CMD_GET_URLLIST.
            profiles: Shared SQLite profile store (a default one is created if omitted).
            lobbies: Shared lobby manager; two Friendly Match lobbies are pre-seeded if empty.
            matches: Shared match manager.
        """
        self.lan_ip = lan_ip
        self.gate_port = int(gate_port)
        self.http_port = int(http_port)
        self.profiles = profiles or PlayerProfileStore()
        self.lobbies = lobbies or LobbyManager()
        self.matches = matches or MatchManager()
        self.lock = threading.Lock()

        # Pre-seed Friendly Match lobbies for G442 Playstation if none exist yet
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

    def _queue_push_pid(self, target_pid: int, msg: Dict[str, Any]) -> None:
        """Queue a push for the PS3 that owns target_pid (ignored if that pid is unknown)."""
        with self.lock:
            p = self.pid_info.get(int(target_pid))
            if p and p.get('ip'):
                self.pending_pushes.setdefault(p['ip'], []).append(msg)

    def _push_to_room_unlocked(self, rm: Dict[str, Any], msg: Dict[str, Any]) -> None:
        """
        Queue a copy of msg for every connected member of a room. Caller must hold self.lock.

        Args:
            rm: Room dict from self.rooms.
            msg: Push message; each member gets its own shallow copy.
        """
        for mpid in rm['players']:
            peer = self.pid_info.get(mpid)
            if peer and peer.get('ip'):
                self.pending_pushes.setdefault(peer['ip'], []).append(dict(msg))

    def _watch_matching_msg(self, pair: Dict[str, Any], rqid: int, fallback: Dict[str, Any]) -> Dict[str, Any]:
        """
        Build CMD_WATCH_MATCHING (state FOUND) for a Quick Match pair. Caller must hold self.lock.

        Args:
            pair: quickmatch_pairs entry ({'pids': [owner_pid, other_pid], 'match_id': int}).
            rqid: rqid to put in the message (the recipient's CMD_START_MATCHING rqid).
            fallback: Player dict used if a member pid is unknown.

        Returns:
            The push map with both members (fields read by the parser at va=0x0160f1a8).
        """
        members = []
        for idx, mpid in enumerate(pair['pids']):
            mp = self.pid_info.get(mpid, fallback)
            members.append({
                'matching_order': idx + 1,
                'is_owner': 'YES' if idx == 0 else 'NO',
                'pid': int(mp['pid']),
                'pname': str(mp['name']),
                'host_addr': mp['host_addr'],
                'reflexive_addr': mp['reflexive_addr'],
                'relayed_addr': mp['relayed_addr'],
                'ntl_nat_type': int(mp.get('ntl_nat_type', 1)),
                'has_guestplayer': 'NO',
                'xsession_info': make_default_xsession_info(),
                'xuid': 0,
                'xuid_one': '0',
                'psn_user_id': make_default_psn_user_id(mp['name']),
                'npid': _player_npid(mp),
                'rating': 400,
                'ml_team_name': '',
                'ml_base_team_id': 0,
                'manner': 'A',
                'region': 'REGION_NA',
                'team_power_lv': 3,
                'league': 0,
                'team_power': 1500,
                'xnaddr': make_default_xnaddr(),
                'division': 'D12',
                'guest_info': {
                    'name': '',
                    'is_platform_guest': 'NO',
                    'guest_xuid': 0,
                    'guest_xuid_one': '0',
                    'guest_psn_user_id': make_default_psn_user_id(''),
                },
                'side': 'HOME' if idx == 0 else 'AWAY',
                'retry_num': 0,
                'base_team_id': 101,
                'team_name': 'FC BARCELONA',
                'hometown_info': {'area': 0, 'country': 0, 'region': 0, 'city': 0},
                'game_result_wdl': {'win': 0, 'draw': 0, 'lose': 0},
                'is_pes_league_mode': 'NO',
            })
        return {
            'msgid': 'CMD_WATCH_MATCHING',
            'rqid': rqid,
            'result': 'NOERR',
            'player_num': len(members),
            'member': members,
            'matching_state': 'FOUND',
            'is_special_match': 'NO',
            'special_match_rate': 100,
            'ping': 5,
            'is_first_rookie_match': 'NO',
        }
        return {
            'msgid': 'CMD_WATCH_MATCHING',
            'rqid': rqid,
            'result': 'NOERR',
            'player_num': len(members),
            'member': members,
            'matching_state': 'FOUND',
            'is_special_match': 'NO',
            'special_match_rate': 100,
            'ping': 5,
            'is_first_rookie_match': 'NO',
        }

    def pop_all_pending_pushes(self) -> Dict[str, List[Dict[str, Any]]]:
        """
        Take every queued push and clear the queue.

        Returns:
            {client_ip: [push_map, ...]} in queue order; {} when nothing is pending.
        """
        with self.lock:
            if not self.pending_pushes:
                return {}
            out = dict(self.pending_pushes)
            self.pending_pushes.clear()
            return out

    # ------------------------------------------------------------------
    # Push message builders (shared by several handlers)
    # ------------------------------------------------------------------
    @staticmethod
    def _entry_game_push(entries: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Build a CMD_WATCH_ENTRY_GAME push carrying the room's ready/entry table."""
        return {
            'msgid': 'CMD_WATCH_ENTRY_GAME',
            'rqid': 1,
            'client': 'NETCLIENT',
            'result': 'NOERR',
            'entry_count': len(entries),
            'entrygame': entries,
        }

    @staticmethod
    def _roomstate_push(owner_pid: int, state: str, event: str = 'StateChanged') -> Dict[str, Any]:
        """Build a CMD_WATCH_ROOMSTATE push (event 'StateChanged' or 'OwnerChanged')."""
        return {
            'msgid': 'CMD_WATCH_ROOMSTATE',
            'rqid': 1,
            'client': 'NETCLIENT',
            'result': 'NOERR',
            'event': event,
            'owner_pid': int(owner_pid),
            'state': state,
        }

    @staticmethod
    def _roomlist_push(watcher: Dict[str, Any], list_type: str, item: Dict[str, Any]) -> Dict[str, Any]:
        """
        Build a CMD_REQWATCHL_ROOMLIST push for one room.

        Args:
            watcher: pid_info of the receiver; its stored watch rqid is echoed.
            list_type: 'ADD', 'UPDATE' or 'DEL'.
            item: Room entry from _build_roomlist_item.
        """
        return {
            'msgid': 'CMD_REQWATCHL_ROOMLIST',
            'rqid': int(watcher.get('roomlist_watch_rqid', 1)),
            'client': 'NETCLIENT',
            'result': 'NOERR',
            'list_type': list_type,
            'list_num': 1,
            'list_key_name': 'room_id',
            'list_data': [item],
        }

    @staticmethod
    def _roomplayerlist_push(watcher: Dict[str, Any], list_type: str, item: Dict[str, Any]) -> Dict[str, Any]:
        """
        Build a CMD_REQWATCHL_ROOMPLAYERLIST_NTL push for one room member.

        Args:
            watcher: pid_info of the receiver; its stored watch rqid is echoed.
            list_type: 'ADD' or 'DEL'.
            item: Player entry from _build_roomplayer_item.
        """
        return {
            'msgid': 'CMD_REQWATCHL_ROOMPLAYERLIST_NTL',
            'rqid': int(watcher.get('roomplayerlist_watch_rqid', 1)),
            'client': 'NETCLIENT',
            'result': 'NOERR',
            'list_type': list_type,
            'list_num': 1,
            'list_key_name': 'pid',
            'list_data': [item],
        }

    @staticmethod
    def _decide_gameenv_push(game_env: Dict[str, Any]) -> Dict[str, Any]:
        """Build a CMD_WATCH_DECIDE_GAMEENV push with the room's match settings."""
        return {
            'msgid': 'CMD_WATCH_DECIDE_GAMEENV',
            'rqid': 1,
            'client': 'NETCLIENT',
            'result': 'NOERR',
            'game_env': game_env,
        }

    # ------------------------------------------------------------------
    # Room / player list entries
    # ------------------------------------------------------------------
    def _build_roomlist_item(self, rm: Dict[str, Any]) -> Dict[str, Any]:
        """Build one CMD_REQWATCHL_ROOMLIST entry (15 keys) from a room dict."""
        gamers = [
            {
                'game_no': idx,
                'pid': int(mpid),
                'is_room_owner': 'YES' if mpid == rm['owner_pid'] else 'NO',
                'side': self._member_side(rm, mpid, idx),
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

    @staticmethod
    def _member_side(rm: Optional[Dict[str, Any]], pid: int, idx: int) -> str:
        """Team side of a room member: from CMD_ENTRY_GAME if known, else owner HOME / others AWAY."""
        side = ((rm or {}).get('entry_map', {}).get(pid) or {}).get('side')
        return str(side) if side else ('HOME' if idx == 0 else 'AWAY')

    def _build_roomplayer_item(
        self, mp: Dict[str, Any], idx: int, owner_pid: int, side: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Build one CMD_REQWATCHL_ROOMPLAYERLIST_NTL entry, including the P2P addresses.

        Verified @ va=0x015bdac4..0x015bf21c: the reply parser reads 'side' right after
        'is_owner', so it is always sent.

        Args:
            mp: pid_info of the member.
            idx: Member position in the room (entry number).
            owner_pid: Current room owner, to set 'is_owner'.
            side: 'HOME' / 'AWAY'; default owner (idx 0) HOME, others AWAY.
        """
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
            'side': side or ('HOME' if idx == 0 else 'AWAY'),
            'xuid': 0,
            'xuid_one': 'NotImplement',
            'is_quality_bad': 'NO',
            'has_guest': 'NO',
            'psn_user_id': make_default_psn_user_id(mp['name']),
            'xnaddr': make_default_xnaddr(),
            'npid': _player_npid(mp),
        }

    def _build_room_entries(self, rm: Optional[Dict[str, Any]], fallback_pid: int) -> List[Dict[str, Any]]:
        """
        Build the 'entrygame' table: one row per member, gameNum 1 when that member is ready.

        Args:
            rm: Room dict, or None when the caller is not in a room.
            fallback_pid: pid listed alone when rm is None.
        """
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

    def _push_roomlist_watch_unlocked(self, list_type: str, item: Dict[str, Any], exclude_ips=()) -> None:
        """
        Notify every PS3 watching the room list about one room change. Caller must hold self.lock.

        Args:
            list_type: 'ADD', 'UPDATE' or 'DEL'.
            item: Room entry from _build_roomlist_item.
            exclude_ips: IPs that must not receive this push (usually the caller).
        """
        for p in self.pid_info.values():
            if p.get('watching_roomlist') and p.get('ip') and p['ip'] not in exclude_ips:
                self.pending_pushes.setdefault(p['ip'], []).append(self._roomlist_push(p, list_type, item))

    def _http_base(self) -> str:
        """Return the base HTTP URL of this server, e.g. 'http://192.168.1.10'."""
        if self.http_port == 80:
            return f"http://{self.lan_ip}"
        return f"http://{self.lan_ip}:{self.http_port}"

    def _get_or_assign_player(self, client_ip: str, hint_name: Optional[str] = None) -> Dict[str, Any]:
        """
        Return the session record of the PS3 at client_ip, creating it on first contact.

        Identity comes from the IP: pid = 10000 + last octet (192.168.1.106 -> 10106), so each
        console needs a fixed IP (DHCP reservation). The SQLite profile 'ps3_<pid>' is created
        or renamed here as well.

        Args:
            client_ip: PS3 source IP.
            hint_name: Display name sent by CMD_CREATE_PLAYER / CMD_SET_CURRENTPLAYER / WEB_API.

        Returns:
            The mutable pid_info dict (pid, name, ip, P2P addresses, room/lobby state, ...).
        """
        with self.lock:
            if client_ip in self.ip_to_pid:
                pid = self.ip_to_pid[client_ip]
            else:
                # Deterministic per-PS3 LAN PID (e.g. 192.168.1.106 -> 10106) so each rental PS3 unit is unique
                try:
                    last_octet = int(client_ip.strip().split('.')[-1])
                except (ValueError, IndexError):
                    last_octet = len(self.ip_to_pid) + 1
                pid = 10000 + last_octet
                while pid in self.pid_info and self.pid_info[pid]['ip'] != client_ip:
                    pid += 1000
                self.ip_to_pid[client_ip] = pid

            default_name = hint_name or f"G442_PS3_{pid % 1000:03d}"
            acct_key = f"ps3_{pid}"
            prof = self.profiles.get_profile(acct_key)
            if not prof:
                prof = self.profiles.upsert_profile(account_name=acct_key, display_name=default_name)
            elif hint_name and hint_name != prof.get('display_name'):
                prof = self.profiles.upsert_profile(
                    account_name=acct_key,
                    display_name=hint_name,
                    preferred_team=prof.get('preferred_team', ''),
                    formation=prof.get('formation', '4-4-2'),
                    lineup=prof.get('lineup', {}),
                )

            pinfo = self.pid_info.setdefault(pid, {
                'pid': pid,
                'account_id': str(pid),
                'name': prof.get('display_name') or default_name,
                'ip': client_ip,
                'udp_port': 5730,
                'host_addr': make_addr_dict(client_ip, 5730),
                'reflexive_addr': make_addr_dict(client_ip, 5730),
                'relayed_addr': make_empty_addr_dict(),
                'ntl_nat_type': 270532785,
                'lang': 'US',
                'lobby_id': 1,
                'room_id': 0,
                'watching_roomlist': False,
                'roomlist_watch_rqid': 1,
                'roomplayerlist_watch_rqid': 1,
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
            if hint_name:
                pinfo['name'] = hint_name
            return pinfo

    def build_url_list(self) -> List[Dict[str, str]]:
        """
        Build the CMD_GET_URLLIST 'ulist': every HTTP endpoint type pointed at this server.

        Kept at 12 items (MessagePack fixarray 0x9c) and ~840B on the wire (< 1024B) so the
        reply fits without compression and covers all Friendly Match HTTP lookups.
        """
        base = self._http_base()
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

    def handle_rpc(self, rpc: Dict[str, Any], client_ip: str = '127.0.0.1') -> Dict[str, Any]:
        """
        Handle one decoded NCL (or HTTP WEB_API) RPC and return its reply.

        Sections: 1. GATE bootstrap, 2. account/login/menu, 3. Friendly Match lobby & rooms,
        4. P2P endpoint exchange & match coordination, 5. Quick Match, 6. generic acknowledgement.
        Events for other consoles are queued in pending_pushes (see pop_all_pending_pushes).

        Args:
            rpc: Request map; must contain 'msgid', usually 'rqid'.
            client_ip: Source IP of the PS3, which determines the caller's identity.

        Returns:
            Reply map with msgid, rqid (echoed) and result 'NOERR' plus command-specific fields.
            Unknown commands still get a bare NOERR reply but are logged as UNHANDLED.
        """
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

        # The PS3 attaches its own error code when it gives up on something the server sent
        # (seen: CMD_LEAVE_ROOM error_code=VZLN128 right after entering a new room).
        client_error = rpc.get('error_code')
        if isinstance(client_error, str) and client_error.strip() and client_error != 'NotImplement':
            log_error(
                logger, 'NCL-002',
                "PS3 %s (pid %s) reported error %s in %s (rqid=%s, room_id=%s): it rejected a reply "
                "or push sent to it just before",
                client_ip, player['pid'], client_error, msgid, rqid, player.get('room_id', 0),
                level=logging.WARNING,
            )

        # ------------------------------------------------------------------
        # 1. GATE & BOOTSTRAP COMMANDS
        # ------------------------------------------------------------------
        if msgid == 'CMD_GET_SVRLIST':
            # EBOOT.ELF @ va=0x02600a00..0x02600a14 defines 3 PS3 server roles: GATE, ACCOUNT, MENU.
            # OnlineLoginTaskConnectAccount (@ va=0x00b49054) increments retry_idx and aborts with QIMJ174
            # if retry_idx >= account_count (e.g. if OnlineSystemClient is still finishing GATE disconnect
            # for 1-2 frames). Providing 3 ACCOUNT entries (<=5 max) gives it clean retry headroom.
            svrlist = [
                {
                    'svrtype': svrtype,
                    'svraddr': self.lan_ip,
                    'svrport': self.gate_port,
                    'player_num': len(self.pid_info),
                    'max_player_num': 100,
                    'svrgid': svrgid,
                }
                for svrgid, svrtype in enumerate(_SVRLIST_ROLES, start=1)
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
            ulist = self.build_url_list()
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
            # trafikomunitas.pcap 296B zlib-compressed with PESSERVERKEY2018 for online play).
            # A real PS3 asks for the server env only twice: at menu login and right after
            # CMD_JOIN_ONLINE_MODE, never again before creating/joining a room. So the P2P key
            # must already be in the reply after CMD_JOIN_ONLINE_MODE; keying it on room_id
            # alone meant the PS3 never got it (and left every new room with VZLN128).
            in_session = (
                bool(player.get('online_mode'))
                or bool(player.get('room_id'))
                or (player['pid'] in self.quickmatch_pairs)
            )
            proto_opt = _PROTO_OPT_IN_SESSION if in_session else _PROTO_OPT_LOBBY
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
            # Verified @ va=0x015a0b4c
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
            return {
                'msgid': 'CMD_GET_KONAMIID_FUNCTIONAL_BLOCKADE',
                'rqid': rqid,
                'result': 'NOERR',
                'is_blocked': 'NO',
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
            own_npid = _parse_npid(rpc.get('npid'))
            if own_npid:
                player['npid'] = own_npid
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
                'title': 'G442 Playstation',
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
            lid = player.get('lobby_id')
            lob = self.lobbies.get_lobby(str(lid)) if lid else None
            if lob:
                lob.remove_player(str(player['pid']))
            return {
                'msgid': 'CMD_LEAVE_LOBBY',
                'rqid': rqid,
                'result': 'NOERR',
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
            return {
                'msgid': 'CMD_LEAVE_BLOCK',
                'rqid': rqid,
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
            return {
                'msgid': 'CMD_GET_GAMERELAY',
                'rqid': rqid,
                'result': 'NOERR',
                'gamerelay': {
                    'gamerelay_index': 0,
                    'ip_addr': self.lan_ip,
                    'port': 5743,
                    'sg_identifier': 'G442',
                    'grid': 0,
                },
                'game_sycom': 'NO',
            }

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
                room_id = self.next_room_id
                self.next_room_id += 1
                room_name = str(rpc.get('name') or f"Room {player['name']}")
                max_p = _to_int(rpc.get('max_players'), 2) or 2
                password = str(rpc.get('password') or '')
                room = {
                    'room_id': room_id,
                    'room_number': room_id,
                    'name': room_name,
                    'owner_pid': player['pid'],
                    'owner_name': player['name'],
                    'owner_lang': player.get('lang', 'US'),
                    'max_players': max_p,
                    'is_passwd': 'YES' if password else 'NO',
                    'password': password,
                    'is_invite_limit': str(rpc.get('is_invite_limit') or 'NO'),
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
                    'match_id': self.next_match_id,
                    'gameenv': dict(_DEFAULT_GAMEENV),
                }
                self.next_match_id += 1
                self.rooms[room_id] = room
                player['room_id'] = room_id
                room_item = self._build_roomlist_item(room)
                # The creator is still watching the room list (CMD_REQWATCHL_ROOMLIST just before),
                # so it gets its own new room too, like a joiner gets the room-list UPDATE for the
                # room it joins (community server, trafikomunitas.pcap rqid=74).
                if player.get('watching_roomlist'):
                    self.pending_pushes.setdefault(client_ip, []).append(self._roomlist_push(player, 'ADD', room_item))
                player['watching_roomlist'] = False
                self._push_roomlist_watch_unlocked('ADD', room_item, exclude_ips=(client_ip,))

            return {
                'msgid': 'CMD_CREATEJOIN_ROOM',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'room_id': room_id,
            }

        if msgid == 'CMD_JOIN_ROOM_NTL':
            room_id = _to_int(rpc.get('room_id'), 0) or next(iter(self.rooms.keys()), 101)
            with self.lock:
                room = self.rooms.get(room_id)
                is_new_joiner = False
                if room:
                    if player['pid'] not in room['players']:
                        room['players'].append(player['pid'])
                        is_new_joiner = True
                    room.setdefault('entry_map', {})[player['pid']] = {'entry': 'FALSE', 'side': 'AWAY'}
                player['room_id'] = room_id
                owner_pid = room['owner_pid'] if room else player['pid']
                owner = self.pid_info.get(owner_pid, player)

                if room:
                    entries = self._build_room_entries(room, player['pid'])
                    room_item = self._build_roomlist_item(room)
                    joiner_idx = room['players'].index(player['pid'])
                    joiner_pitem = self._build_roomplayer_item(
                        player, joiner_idx, owner_pid, self._member_side(room, player['pid'], joiner_idx),
                    )

                    # Pushes to joiner (matched to trafikomunitas.pcap rqid=74)
                    joiner_queue = self.pending_pushes.setdefault(client_ip, [])
                    joiner_queue.append(self._entry_game_push(entries))
                    joiner_queue.append(self._roomlist_push(player, 'UPDATE', room_item))
                    joiner_queue.append(self._decide_gameenv_push(dict(room['gameenv'])))
                    player['watching_roomlist'] = False

                    # Real-time cross-PS3 pushes to existing room member(s) (e.g. PS3 #1 Room Owner)
                    if is_new_joiner:
                        for mpid in room['players']:
                            if mpid == player['pid']:
                                continue
                            peer = self.pid_info.get(mpid)
                            if not peer or not peer.get('ip'):
                                continue
                            peer_queue = self.pending_pushes.setdefault(peer['ip'], [])
                            peer_queue.append(self._roomplayerlist_push(peer, 'ADD', joiner_pitem))
                            peer_queue.append(self._entry_game_push(entries))

                    self._push_roomlist_watch_unlocked('UPDATE', room_item, exclude_ips=(client_ip,))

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
                    'psn_user_id': make_default_psn_user_id(owner['name']),
                    'host_addr': owner['host_addr'],
                    'reflexive_addr': owner['reflexive_addr'],
                    'relayed_addr': owner['relayed_addr'],
                    'ntl_nat_type': int(owner.get('ntl_nat_type', 270532785)),
                    'npid': _player_npid(owner),
                },
            }

        if msgid == 'CMD_LEAVE_ROOM':
            with self.lock:
                rid = player.get('room_id', 0)
                if rid in self.rooms:
                    rm = self.rooms[rid]
                    old_owner_pid = rm['owner_pid']
                    leaver_idx = rm['players'].index(player['pid']) if player['pid'] in rm['players'] else 0
                    leaver_pitem = self._build_roomplayer_item(
                        player, leaver_idx, old_owner_pid, self._member_side(rm, player['pid'], leaver_idx),
                    )
                    if player['pid'] in rm['players']:
                        rm['players'].remove(player['pid'])
                    rm.get('entry_map', {}).pop(player['pid'], None)

                    if not rm['players']:
                        del_item = self._build_roomlist_item(rm)
                        del self.rooms[rid]
                        self._push_roomlist_watch_unlocked('DEL', del_item, exclude_ips=(client_ip,))
                    else:
                        owner_changed = False
                        if rm['owner_pid'] == player['pid']:
                            rm['owner_pid'] = rm['players'][0]
                            new_owner = self.pid_info.get(rm['owner_pid'], player)
                            rm['owner_name'] = new_owner['name']
                            rm['owner_lang'] = new_owner.get('lang', 'US')
                            owner_changed = True
                        rm['status'] = 'WAITING'
                        entries = self._build_room_entries(rm, rm['players'][0])
                        upd_item = self._build_roomlist_item(rm)
                        for mpid in rm['players']:
                            peer = self.pid_info.get(mpid)
                            if not peer or not peer.get('ip'):
                                continue
                            peer_queue = self.pending_pushes.setdefault(peer['ip'], [])
                            peer_queue.append(self._roomplayerlist_push(peer, 'DEL', leaver_pitem))
                            peer_queue.append(self._entry_game_push(entries))
                            if owner_changed:
                                peer_queue.append(
                                    self._roomstate_push(rm['owner_pid'], str(rm['status']), event='OwnerChanged')
                                )
                        self._push_roomlist_watch_unlocked('UPDATE', upd_item, exclude_ips=(client_ip,))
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
                    self._push_roomlist_watch_unlocked('UPDATE', self._build_roomlist_item(rm))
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
                list_data = [self._build_roomlist_item(rm) for rm in self.rooms.values()]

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
                if rm is None and rid and player.get('room_id') != rid:
                    # Room is gone (e.g. its last member left). Seen 2026-12-06 10:19:54: PS3 .35 kept
                    # asking for deleted room 101 every 3 s and was told it was the room's only member.
                    pids = []
                else:
                    pids = list(rm['players']) if rm else [player['pid']]
                owner_pid = rm['owner_pid'] if rm else player['pid']
                plist = [
                    self._build_roomplayer_item(
                        self.pid_info.get(mpid, player), idx, owner_pid, self._member_side(rm, mpid, idx),
                    )
                    for idx, mpid in enumerate(pids)
                ]
                in_this_room = (player.get('room_id') == rid and rid != 0)
                if in_this_room:
                    player['roomplayerlist_watch_rqid'] = rqid
                    # Creator skips CMD_JOIN_ROOM_NTL, so push initial CMD_WATCH_ENTRY_GAME when alone in room
                    if len(pids) == 1:
                        entries = self._build_room_entries(rm, player['pid'])
                        self.pending_pushes.setdefault(client_ip, []).append(self._entry_game_push(entries))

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
            rid = player.get('room_id', 0)
            rm = self.rooms.get(rid)
            return {
                'msgid': 'CMD_WATCH_ROOMSTATE',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'event': 'StateChanged',
                'owner_pid': int(rm['owner_pid']) if rm else int(player['pid']),
                'state': str(rm['status']) if rm else 'WAITING',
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
                rid = player.get('room_id', 0)
                rm = self.rooms.get(rid)
                if rm:
                    for mpid in rm['players']:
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
                rid = player.get('room_id', 0)
                rm = self.rooms.get(rid)
                if rm:
                    rm.setdefault('entry_map', {})[player['pid']] = {
                        'entry': entry_str,
                        'side': side_str,
                    }
                    entries = self._build_room_entries(rm, player['pid'])
                    self._push_to_room_unlocked(rm, self._entry_game_push(entries))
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
                rid = player.get('room_id', 0)
                rm = self.rooms.get(rid)
                entries = self._build_room_entries(rm, player['pid'])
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
                    rid = player.get('room_id', 0)
                    rm = self.rooms.get(rid)
                    targets = [mpid for mpid in (rm['players'] if rm else []) if mpid != player['pid']]
                for tpid in targets:
                    peer = self.pid_info.get(tpid)
                    if peer and peer.get('ip'):
                        self.pending_pushes.setdefault(peer['ip'], []).append({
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
                rid = player.get('room_id', 0)
                rm = self.rooms.get(rid)
                targets = list(rm['players']) if rm else []
                for tpid in targets:
                    peer = self.pid_info.get(tpid)
                    if peer and peer.get('ip'):
                        self.pending_pushes.setdefault(peer['ip'], []).append({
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
                rid = player.get('room_id', 0)
                rm = self.rooms.get(rid)
                if rm and rm.get('status') != 'SETENV':
                    rm['status'] = 'SETENV'
                    self._push_to_room_unlocked(rm, self._roomstate_push(rm['owner_pid'], 'SETENV'))
                    self._push_roomlist_watch_unlocked('UPDATE', self._build_roomlist_item(rm))
            return {
                'msgid': msgid,
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_CHANGE_GAMEPHASE':
            phase = str(rpc.get('phase') or '')
            with self.lock:
                rid = player.get('room_id', 0)
                rm = self.rooms.get(rid)
                if rm:
                    rm['game_phase'] = phase
                    if player['pid'] == rm['owner_pid']:
                        if phase in ('SETENV', 'DATASYNC') and rm.get('status') != 'SETENV':
                            rm['status'] = 'SETENV'
                            self._push_to_room_unlocked(rm, self._roomstate_push(rm['owner_pid'], 'SETENV'))
                            self._push_roomlist_watch_unlocked('UPDATE', self._build_roomlist_item(rm))
                        elif phase == 'WAIT' and rm.get('status') != 'WAITING':
                            rm['status'] = 'WAITING'
                            self._push_to_room_unlocked(rm, self._roomstate_push(rm['owner_pid'], 'WAITING'))
                            self._push_roomlist_watch_unlocked('UPDATE', self._build_roomlist_item(rm))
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
            # CMD_WATCH_MATCHING is a push (its parser va=0x0160f1a8 sits with the other WATCH_*
            # push parsers), so the PS3 never asks for the result: once two PS3s are queued, both
            # are told here. Each push carries the rqid of that PS3's own CMD_START_MATCHING.
            with self.lock:
                player['matching_rqid'] = rqid
                if player['pid'] not in self.quickmatch_queue and player['pid'] not in self.quickmatch_pairs:
                    self.quickmatch_queue.append(player['pid'])
                logger.info("[QUICKMATCH] %s (pid %s) started matching (type=%s, rqid=%s, queue=%s)",
                            client_ip, player['pid'], rpc.get('matching_type'), rqid, self.quickmatch_queue)
                if len(self.quickmatch_queue) >= 2:
                    p1 = self.quickmatch_queue.pop(0)
                    p2 = self.quickmatch_queue.pop(0)
                    pair_info = {'pids': [p1, p2], 'match_id': self.next_match_id}
                    self.next_match_id += 1
                    self.quickmatch_pairs[p1] = pair_info
                    self.quickmatch_pairs[p2] = pair_info
                    for mpid in (p1, p2):
                        peer = self.pid_info.get(mpid)
                        if peer and peer.get('ip'):
                            self.pending_pushes.setdefault(peer['ip'], []).append(
                                self._watch_matching_msg(pair_info, int(peer.get('matching_rqid', 1)), peer))
                    logger.info("[QUICKMATCH] paired pid %s (owner) with pid %s, match_id %s",
                                p1, p2, pair_info['match_id'])
            return {
                'msgid': 'CMD_START_MATCHING',
                'rqid': rqid,
                'result': 'NOERR',
            }

        if msgid == 'CMD_CANCEL_MATCHING':
            with self.lock:
                if player['pid'] in self.quickmatch_queue:
                    self.quickmatch_queue.remove(player['pid'])
                self.quickmatch_pairs.pop(player['pid'], None)
            return {
                'msgid': 'CMD_CANCEL_MATCHING',
                'rqid': rqid,
                'result': 'NOERR',
            }

        if msgid == 'CMD_WATCH_MATCHING_CONDITION':
            return {
                'msgid': 'CMD_WATCH_MATCHING_CONDITION',
                'rqid': rqid,
                'result': 'NOERR',
                'rating_min': 0,
                'rating_max': 9999,
                'manner_min': 'C',
                'manner_max': 'AAA',
            }

        if msgid == 'CMD_WATCH_MATCHING':
            # Normally pushed by CMD_START_MATCHING; answered the same way if a PS3 does ask.
            with self.lock:
                pair = self.quickmatch_pairs.get(player['pid'])
                if pair:
                    return self._watch_matching_msg(pair, rqid, player)
                return {
                    'msgid': 'CMD_WATCH_MATCHING',
                    'rqid': rqid,
                    'result': 'NOERR',
                    'player_num': 1,
                    'member': [],
                    'matching_state': 'SEARCHING',
                    'is_special_match': 'NO',
                    'special_match_rate': 100,
                    'ping': 5,
                    'is_first_rookie_match': 'NO',
                }

        if msgid == 'CMD_SEND_MATCHING_RESULT':
            # Sent after the P2P attempt with the matched opponent (request va=0x015ca774: member,
            # vs_member, error_code, game_sycom, gamerelay_ip_addr/port; reply: result only).
            # A non-empty error_code is already logged as NCL-002 above.
            vs = rpc.get('vs_member')
            vs_map = vs if isinstance(vs, dict) else decode_nested_map(vs)
            vs_pid = vs_map.get('pid') if isinstance(vs_map, dict) else None
            logger.info("[QUICKMATCH] %s (pid %s) matching result vs pid %s: error_code=%r game_sycom=%r",
                        client_ip, player['pid'], vs_pid, rpc.get('error_code'), rpc.get('game_sycom'))
            return self._simple_ack(msgid, rqid, rpc)

        if msgid == 'CMD_REQWATCHL_BLOCK_MATCH_LIST':
            # Matches being played in the block (reply va=0x015b8bd8: room_name, home, away, score_*,
            # game_phase, match_id, room_number). This server does not track running matches yet.
            return {
                'msgid': msgid,
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'list_type': 'ADD',
                'list_num': 0,
                'list_key_name': 'match_id',
                'list_data': [],
            }

        if msgid == 'CMD_LOGIN':
            # A fresh login is back at the menu: no P2P key until CMD_JOIN_ONLINE_MODE again
            # (also clears the mode of a PS3 that was switched off without leaving online mode).
            player.pop('online_mode', None)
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

        if msgid == 'CMD_WATCH_GAMERELAY_CHECK_RES':
            return {
                'msgid': 'CMD_WATCH_GAMERELAY_CHECK_RES',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'error_code': 'NOERR',
            }

        if msgid == 'CMD_SET_GAMEENV':
            # Verified @ va=0x015d8fd4..0x015d9d28: the settings arrive nested in 'game_env'
            # (the 8 _GAMEENV_FIELDS). They are stored on the room and pushed back in full,
            # because CMD_WATCH_DECIDE_GAMEENV (va=0x0160b1c8) reads the same 8 fields.
            # Sending only some of them made the PS3 leave its new room with VZLN128.
            game_env = _parse_game_env(rpc.get('game_env'))
            if len(game_env) < len(_GAMEENV_FIELDS):
                log_error(
                    logger, 'NCL-003',
                    "CMD_SET_GAMEENV from %s: game_env has %d of %d fields (%s); missing ones keep the room value",
                    client_ip, len(game_env), len(_GAMEENV_FIELDS), sorted(game_env), level=logging.WARNING,
                )
            game_env_update = dict(_DEFAULT_GAMEENV)
            with self.lock:
                rid = player.get('room_id', 0)
                rm = self.rooms.get(rid)
                if rm:
                    rm['gameenv'].update(game_env)
                    game_env_update = dict(rm['gameenv'])
                    targets = [self.pid_info.get(mpid) for mpid in rm['players']]
                else:
                    game_env_update.update(game_env)
                    targets = [player]

                for peer in targets:
                    if peer and peer.get('ip'):
                        self.pending_pushes.setdefault(peer['ip'], []).append(
                            self._decide_gameenv_push(game_env_update)
                        )
            return {
                'msgid': 'CMD_SET_GAMEENV',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
            }

        if msgid == 'CMD_WATCH_DECIDE_GAMEENV':
            rid = player.get('room_id', 0)
            rm = self.rooms.get(rid)
            return {
                'msgid': 'CMD_WATCH_DECIDE_GAMEENV',
                'rqid': rqid,
                'client': 'NETCLIENT',
                'result': 'NOERR',
                'game_env': dict(rm['gameenv']) if rm else dict(_DEFAULT_GAMEENV),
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

        if msgid == 'CMD_JOIN_ONLINE_MODE':
            # Reply is a bare NOERR (verified simple command). Remember the mode: from now on
            # CMD_GET_SERVER_ENV carries the P2P KeyExchangeEncryptionKey (see that handler).
            player['online_mode'] = str(rpc.get('online_mode') or 'FREE')
            logger.info("[ONLINE] %s (pid %s) joined online mode %s", client_ip, player['pid'], player['online_mode'])
            return self._simple_ack(msgid, rqid, rpc)

        if msgid == 'CMD_LEAVE_ONLINE_MODE':
            # Verified @ va=0x015ae9f8..0x015af368 (request: pid, online_mode; reply: result only).
            # No entry in the command error table, so NOERR is the only reply. A real PS3 sends it
            # after CMD_LEAVE_BLOCK + CMD_LEAVE_LOBBY when backing out of the online menu.
            # Safety net: a PS3 that left online mode must not stay in the Quick Match queue or a
            # lobby, or another console could be paired with (or see) a player who is gone.
            player.pop('online_mode', None)
            with self.lock:
                if player['pid'] in self.quickmatch_queue:
                    self.quickmatch_queue.remove(player['pid'])
                self.quickmatch_pairs.pop(player['pid'], None)
            lid = player.get('lobby_id')
            lob = self.lobbies.get_lobby(str(lid)) if lid else None
            if lob:
                lob.remove_player(str(player['pid']))
            logger.info(
                "[ONLINE] %s (pid %s) left online mode %s (room_id=%s)",
                client_ip, player['pid'], rpc.get('online_mode'), player.get('room_id', 0),
            )
            return self._simple_ack(msgid, rqid, rpc)

        # ------------------------------------------------------------------
        # Client reports and checks. Verified in EBOOT.ELF: each reply parser reads only
        # msgid, rqid and result, so a bare NOERR is the complete success reply. The
        # request content is written to the log because it is useful for diagnosis.
        # ------------------------------------------------------------------
        if msgid == 'CMD_SEND_LOG':
            # Verified @ va=0x01aba9c4..0x01abb600 (request: pid, title, log; reply: result only).
            # Error table @ va=0x02282280 lists only ERR_DATABASE, with no message for the player.
            logger.info(
                "[PS3 LOG] from %s (pid %s): title=%s log=%s",
                client_ip, player['pid'], _clip_text(rpc.get('title'), 120), _clip_text(rpc.get('log'), 2000),
            )
            return self._simple_ack(msgid, rqid, rpc)

        if msgid == 'CMD_CHECK_CHEAT':
            # Verified @ va=0x0150c070..0x0150cc38 (request: pid, dlc_version, dlc_type,
            # param_check_sum, entry_check_sum; reply: result only). Error table @ va=0x02280bb8:
            # ERR_DATABASE / ERR_PARAMCHECK_FAILED. NOERR = data accepted (no anti-cheat on LAN).
            # Different checksums between two PS3s mean different option files/DLC, which can
            # make a P2P match desync, so they are logged for comparison.
            logger.info(
                "[CHECK_CHEAT] %s (pid %s): dlc_version=%s dlc_type=%s param_check_sum=%s entry_check_sum=%s",
                client_ip, player['pid'], rpc.get('dlc_version'), rpc.get('dlc_type'),
                rpc.get('param_check_sum'), rpc.get('entry_check_sum'),
            )
            return self._simple_ack(msgid, rqid, rpc)

        if msgid == 'CMD_CHECK_STRING':
            # Verified @ va=0x0150d648..0x0150e1c8 (request: str; reply: result only).
            # Error table @ va=0x02280bdc: ERR_NGWORD rejects the text. No word filter on LAN: NOERR.
            logger.info("[CHECK_STRING] %s (pid %s): str=%s", client_ip, player['pid'], _clip_text(rpc.get('str'), 200))
            return self._simple_ack(msgid, rqid, rpc)

        # ------------------------------------------------------------------
        # 6. GENERIC ACKNOWLEDGEMENT
        #    Correct for the verified simple commands in _SIMPLE_ACK_COMMANDS. Any other
        #    msgid also gets a bare NOERR (so the PS3 does not time out), but is logged as
        #    UNHANDLED: a PS3 that stalls after such a reply needs a real handler for it.
        # ------------------------------------------------------------------
        if msgid not in _SIMPLE_ACK_COMMANDS:
            log_error(
                logger, 'NCL-001',
                "UNHANDLED NCL RPC %s (rqid=%s) from %s, fields=%s",
                msgid or '<empty msgid>', rqid, client_ip, sorted(str(k) for k in rpc.keys()),
                level=logging.WARNING,
            )
        return self._simple_ack(msgid, rqid, rpc)

    @staticmethod
    def _simple_ack(msgid: str, rqid: int, rpc: Dict[str, Any]) -> Dict[str, Any]:
        """
        Build the bare success reply: msgid and rqid echoed, the request's client tag, result NOERR.

        Args:
            msgid: Command name being answered.
            rqid: Request id to echo.
            rpc: The request map (its 'client' tag is echoed, default 'NETCLIENT').

        Returns:
            {'msgid', 'rqid', 'client', 'result': 'NOERR'}.
        """
        return {
            'msgid': msgid,
            'rqid': rqid,
            'client': str(rpc.get('client') or 'NETCLIENT'),
            'result': 'NOERR',
        }
