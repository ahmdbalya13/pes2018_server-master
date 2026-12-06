"""
PES 2018 (PS3) local server entry point - G442 Playstation.

`sudo python3 core/server.py` starts everything the PS3 needs on one machine:
  - HTTP API on SERVER_CONFIG['port'] (5739): admin status, profiles, legacy lobby API
  - HTTP on port 80: Konami NTL GateInfo.php, VT088-U1 static files, WEB_API, KonamiID
  - Gate TCP 12000: Konami NCL RPC (core/gate_server.py)
  - STUN UDP 3478 (network/stun_server.py)
  - DNS UDP 53 (network/dns_server.py)
  - Optional Linux IPv4 forwarding/NAT so PS3 consoles can use this PC as default router
Each part can be disabled with a --no-* flag.
"""

import argparse
import datetime
import json
import logging
import os
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if base_dir not in sys.path:
    sys.path.insert(0, base_dir)

from config.config import DNS_CONFIG, GAME_CONFIG, SERVER_CONFIG, get_local_lan_ip
from config.logging_setup import log_error, setup_logging
from core.gate_server import PES2018GateServer
from game.lobby_manager import LobbyManager
from game.match_manager import MatchManager
from game.profile_store import PlayerProfileStore
from network.dns_server import LocalDNS, SimpleDNSServer
from network.stun_server import STUNServer

logger = logging.getLogger('PES2018_SERVER')


class PES2018ServerState:
    """
    State shared by every listener of one server process (HTTP 5739/80, Gate 12000).

    Attributes:
        profiles: SQLite profile store.
        lobbies: Lobby manager.
        matches: Match manager.
        lan_ip: IP advertised to the PS3 consoles.
        gate_port: NCL gate TCP port.
        ncl_dispatcher: Set by PES2018GateServer so HTTP WEB_API calls reuse the NCL session state.
    """

    def __init__(self, db_path=None, log_dir='logs'):
        """
        Args:
            db_path: SQLite file; defaults to DATABASE_CONFIG['sqlite_path'].
            log_dir: Directory for ntl_http_requests.jsonl.
        """
        self.profiles = PlayerProfileStore(db_path=db_path)
        self.lobbies = LobbyManager()
        self.matches = MatchManager()
        self.lan_ip = DNS_CONFIG.get('target_ip') or get_local_lan_ip()
        self.gate_port = SERVER_CONFIG.get('gate_tcp_port', 12000)
        self.log_dir = log_dir
        os.makedirs(self.log_dir, exist_ok=True)
        self.ntl_log_path = os.path.join(self.log_dir, 'ntl_http_requests.jsonl')
        self.log_lock = threading.Lock()

    def record_ntl_request(self, client_ip: str, method: str, full_path: str, headers: dict, raw_body: bytes) -> dict:
        """
        Append one HTTP request from a PS3 to ntl_http_requests.jsonl and log it.

        URL-encoded bodies are parsed; a 'req' field holding JSON or hex-encoded JSON
        (as sent to GateInfo.php) is decoded into 'req_json'.

        Args:
            client_ip: PS3 IP.
            method: 'GET' or 'POST'.
            full_path: Request path including the query string.
            headers: Request headers.
            raw_body: Raw request body.

        Returns:
            The JSON entry that was written.
        """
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

        logger.info(
            "[NTL HTTP] %s %s from %s (%dB)\n  Headers: %s\n  Body UTF8: %s\n  Body HEX : %s",
            method, full_path, client_ip, len(raw_body), json.dumps(headers), body_utf8, raw_body.hex(),
        )
        return entry

    def build_gate_info_text(self) -> str:
        """
        Build Konami NTL GateInfo.php plain-text response verified against EBOOT.ELF @ va=0x012ed970..0x012ede70.
        PS3 libntl splits lines on '\\n' and keys on ':', checking:
          STATUS: 200, API_STATUS: 0, LOG_ACTIVE: 0, SERVER_TIME: <unix>, PUT_LOG_URL: <url>
        """
        http_port = SERVER_CONFIG.get('http_port', 80)
        base = f"http://{self.lan_ip}" if http_port == 80 else f"http://{self.lan_ip}:{http_port}"
        return (
            f"STATUS: 200\n"
            f"API_STATUS: 0\n"
            f"LOG_ACTIVE: 0\n"
            f"SERVER_TIME: {int(time.time())}\n"
            f"PUT_LOG_URL: {base}/ntl/api/PutLog.php\n"
        )


def make_handler(state: PES2018ServerState):
    """
    Build the HTTP request handler class bound to a shared server state.

    Args:
        state: Shared PES2018ServerState.

    Returns:
        A BaseHTTPRequestHandler subclass for ThreadingHTTPServer.
    """

    class PES2018RequestHandler(BaseHTTPRequestHandler):
        """Routes Konami NTL / VT088 / WEB_API / KonamiID requests and the local admin API."""

        def log_message(self, format, *args):
            """Send http.server's access log lines to the server log instead of stderr."""
            logger.info("%s - %s", self.address_string(), format % args)

        def _client_ip(self) -> str:
            """Return the requesting PS3's IP, or 'unknown'."""
            return self.client_address[0] if self.client_address else 'unknown'

        def _record(self, method: str, raw_body: bytes = b''):
            """Record this request in ntl_http_requests.jsonl."""
            state.record_ntl_request(self._client_ip(), method, self.path, self._headers_dict(), raw_body)

        def _send_json(self, payload: dict, status: int = 200):
            """Send a JSON response with no-cache headers."""
            body = json.dumps(payload).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-cache, no-store, must-revalidate')
            self.end_headers()
            self.wfile.write(body)

        def _send_text(self, text: str, status: int = 200):
            """Send a UTF-8 plain-text response."""
            body = text.encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'text/plain; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_raw_body(self) -> bytes:
            """Read the request body according to Content-Length (b'' when absent)."""
            length = int(self.headers.get('Content-Length', 0) or 0)
            if length <= 0:
                return b''
            return self.rfile.read(length)

        def _headers_dict(self) -> dict:
            """Return the request headers as a plain dict."""
            return {k: v for k, v in self.headers.items()}

        def _handle_konami_ntl(self, method: str, raw_body: bytes):
            """Answer /ntl/* (GateInfo.php) with the key:value text the PS3 libntl expects."""
            self._record(method, raw_body)
            self._send_text(state.build_gate_info_text(), status=200)

        def _handle_konami_id_api(self, method: str, raw_body: bytes):
            """Answer /konamiid/* calls: the account is registered, EULA accepted, not blocked."""
            self._record(method, raw_body)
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
            """
            Return (path, query) with duplicate leading slashes collapsed and the trailing
            slash removed, e.g. '//VT088-U1/webapi/?a=1' -> ('/VT088-U1/webapi', 'a=1').
            """
            parsed = urlparse(self.path)
            raw_path = self.path.split('?', 1)[0]
            clean_path = '/' + raw_path.lstrip('/')
            if clean_path != '/':
                clean_path = clean_path.rstrip('/')
            return clean_path, parsed.query

        def _handle_webapi(self, method: str, raw_body: bytes):
            """
            Handle Konami WEB_API calls (msgid=... in query, form or JSON body).

            CMD_SEND_AUTHORIZATION_CODE and CMD_GET_AVATAR_HTTP are answered here; every
            other msgid goes to the NCL dispatcher so HTTP and TCP 12000 share session state.
            """
            client_ip = self._client_ip()
            self._record(method, raw_body)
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
                self._send_json({
                    'msgid': 'CMD_GET_AVATAR_HTTP',
                    'rqid': rqid,
                    'result': 'NOERR',
                    'avatar_data_size': 0,
                    'avatar_data': '',
                    'avatar_md5': '',
                }, status=200)
                return

            dispatcher = getattr(state, 'ncl_dispatcher', None)
            if dispatcher is not None and msgid:
                params['rqid'] = rqid
                self._send_json(dispatcher.handle_rpc(params, client_ip=client_ip), status=200)
                return

            if msgid:
                log_error(logger, 'HTTP-003', "WEB_API %s from %s answered without NCL dispatcher (gate disabled?)",
                          msgid, client_ip, level=logging.WARNING)
            self._send_json({
                'msgid': msgid or 'WEBAPI_OK',
                'rqid': rqid,
                'result': 'NOERR',
            }, status=200)

        def _not_found(self, method: str, path: str, raw_body: bytes = b''):
            """Record and log an unknown path, then answer 404."""
            self._record(method, raw_body)
            log_error(logger, 'HTTP-002', "Unknown %s %s from %s", method, self.path, self._client_ip(),
                      level=logging.WARNING)
            self._send_json({'error': f'Invalid path: {path}'}, status=404)

        def do_GET(self):
            """Route GET requests (NTL, KonamiID, VT088 static files, admin API)."""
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

            # Konami PES 2018 PS3 news/eula/http_test/ad/trial/store static endpoints (/VT088-*/)
            if low_path.startswith('/vt088-') or ('/info/' in low_path and low_path.endswith('.txt')):
                self._record('GET')
                if low_path.endswith('.php') or low_path.endswith('.json'):
                    self._send_json({'result': 'NOERR', 'url_num': 0, 'ulist': []}, status=200)
                elif '/eula/' in low_path:
                    self._send_text(
                        "G442 Playstation Local LAN Server Terms of Use.\r\n",
                        status=200,
                    )
                else:
                    self._send_text(
                        "G442 Playstation - Server Lokal PES 2018 (PS3) siap digunakan.\r\n",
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
            self._not_found('GET', path)

        def do_POST(self):
            """Route POST requests (NTL, KonamiID, WEB_API, telemetry, admin/lobby/profile API)."""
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
                    # PS3 telemetry (e.g. pid=...&use_team_id_exhibition=...): record and acknowledge
                    self._record('POST', raw_body[:512])
                    self._send_json({'status': 'ok'}, status=200)
                    return

            try:
                data = json.loads(raw_body.decode('utf-8')) if raw_body else {}
            except Exception:
                # Still log non-JSON POSTs in case PS3 hits an unknown path
                self._record('POST', raw_body)
                log_error(logger, 'HTTP-001', "POST %s from %s: body is not valid JSON (%dB)",
                          self.path, self._client_ip(), len(raw_body), level=logging.WARNING)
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

            self._not_found('POST', path, raw_body)

    return PES2018RequestHandler


class _LinuxGatewayForwarder:
    """
    Enables Linux IPv4 forwarding + outbound NAT MASQUERADE (non-LAN destinations only)
    when PS3 consoles use this Ubuntu server IP (e.g. 192.168.1.10) as their Default Router.
    Preserves true PS3 LAN source IPs (e.g. 192.168.1.35, 192.168.1.48) for all local traffic.
    """

    def __init__(self, lan_ip: str, iface: str = None):
        """
        Args:
            lan_ip: This server's LAN IP; the /24 around it is treated as the local LAN.
            iface: Outbound interface for NAT; auto-detected from the default route if None.
        """
        self.lan_ip = lan_ip
        parts = lan_ip.strip().split('.')
        self.lan_cidr = f"{parts[0]}.{parts[1]}.{parts[2]}.0/24" if len(parts) == 4 else "192.168.1.0/24"
        self.iface = iface or self._detect_default_iface()
        self.active = False

    @staticmethod
    def _detect_default_iface() -> str:
        """Return the interface of the default route ('ip route'), or 'enp2s0' as fallback."""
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
        """Enable forwarding and add the iptables rules (Linux + root only; otherwise skipped)."""
        if not sys.platform.startswith('linux'):
            logger.info("[GATEWAY] Skipped: IPv4 forwarding is only configured on Linux")
            return
        if hasattr(os, 'geteuid') and os.geteuid() != 0:
            logger.info("[GATEWAY] Skipped: root is required for sysctl/iptables")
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
        logger.info("[GATEWAY] IPv4 PSN/Internet forwarding active on %s for %s (Default Router = %s ready)",
                    self.iface, self.lan_cidr, self.lan_ip)

    def stop(self):
        """Remove the iptables rules added by start() (net.ipv4.ip_forward is left as is)."""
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


def create_server(host=None, port=None, db_path=None, log_dir='logs', state=None):
    """
    Create a ThreadingHTTPServer for the PS3/admin HTTP routes.

    Args:
        host: Bind address (default SERVER_CONFIG['host']).
        port: Bind port (default SERVER_CONFIG['port']); 0 picks a free port.
        db_path: SQLite path when a new state is created.
        log_dir: Log directory when a new state is created.
        state: Existing PES2018ServerState to share (e.g. between ports 5739 and 80).

    Returns:
        (server, state). The server is not started yet.
    """
    host = host or SERVER_CONFIG.get('host', '0.0.0.0')
    port = port if port is not None else SERVER_CONFIG.get('port', 5739)
    state = state or PES2018ServerState(db_path=db_path, log_dir=log_dir)
    return ThreadingHTTPServer((host, port), make_handler(state)), state


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description="PES 2018 (PS3) Main, NTL HTTP, & Gate 12000 Server")
    parser.add_argument('--no-port-80', action='store_true', help="Disable binding HTTP port 80 for /ntl/api/GateInfo.php")
    parser.add_argument('--no-gate', action='store_true', help="Disable binding Gate TCP port 12000")
    parser.add_argument('--no-stun', action='store_true', help="Disable binding STUN UDP port 3478")
    parser.add_argument('--no-dns', action='store_true', help="Disable binding DNS UDP port 53")
    parser.add_argument('--no-gateway', action='store_true', help="Disable automatic Linux IPv4 gateway forwarding for PS3 Default Router")
    parser.add_argument('--iface', default=None, help="Linux network interface for gateway forwarding (auto-detected if omitted)")
    parser.add_argument('--gate-tls', action='store_true', help="Enable TLS 1.0-1.2 wrapper on Gate TCP port 12000")
    args = parser.parse_args()

    setup_logging()
    main_srv, shared_state = create_server()
    http80_srv = None
    gate_srv = None
    stun_srv = None
    dns_srv = None
    gw_fwd = None

    if not args.no_gateway:
        gw_fwd = _LinuxGatewayForwarder(lan_ip=shared_state.lan_ip, iface=args.iface)
        gw_fwd.start()

    if not args.no_port_80:
        http_port = SERVER_CONFIG.get('http_port', 80)
        try:
            http80_srv, _ = create_server(port=http_port, state=shared_state)
            threading.Thread(target=http80_srv.serve_forever, daemon=True).start()
            logger.info("[NTL HTTP] Listening on 0.0.0.0:%s for POST /ntl/api/GateInfo.php -> Gate %s:%s",
                        http_port, shared_state.lan_ip, shared_state.gate_port)
        except PermissionError:
            log_error(logger, 'SRV-001', "Cannot bind HTTP port %s without root! Run with: sudo python3 core/server.py",
                      http_port)
        except OSError as e:
            log_error(logger, 'SRV-001', "Could not bind HTTP port %s: %s", http_port, e)

    if not args.no_gate:
        gate_srv = PES2018GateServer(
            port=shared_state.gate_port,
            use_tls=args.gate_tls,
            state=shared_state,
        )

        def _run_gate():
            """Run the NCL gate server; a bind failure is logged instead of killing the thread."""
            try:
                gate_srv.start()
            except OSError as e:
                log_error(logger, 'SRV-001', "Could not bind Gate port %s: %s", shared_state.gate_port, e)
        threading.Thread(target=_run_gate, daemon=True).start()

    if not args.no_stun:
        stun_port = SERVER_CONFIG.get('stun_port', 3478)
        def _run_stun():
            """Run the STUN server; a bind failure is logged instead of killing the thread."""
            try:
                stun_srv.start()
            except OSError as e:
                log_error(logger, 'SRV-001', "Could not bind STUN port %s: %s", stun_port, e)
        stun_srv = STUNServer(port=stun_port, log_dir=shared_state.log_dir)
        threading.Thread(target=_run_stun, daemon=True).start()

    if not args.no_dns:
        dns_host = DNS_CONFIG.get('listen_host', '0.0.0.0')
        dns_port = DNS_CONFIG.get('listen_port', 53)
        dns_resolver = LocalDNS(target_ip=shared_state.lan_ip)
        dns_srv = SimpleDNSServer(dns_resolver, host=dns_host, port=dns_port)
        def _run_dns():
            """Run the DNS server; a bind failure is logged instead of killing the thread."""
            try:
                dns_srv.start()
            except PermissionError:
                log_error(logger, 'SRV-001', "Cannot bind DNS port %s without root! Run with: sudo python3 core/server.py",
                          dns_port)
            except OSError as e:
                log_error(logger, 'SRV-001', "Could not bind DNS port %s: %s", dns_port, e)
        threading.Thread(target=_run_dns, daemon=True).start()

    logger.info("[SERVER] PES 2018 (PS3) API Server - %s running on %s:%s",
                GAME_CONFIG['rental_name'], shared_state.lan_ip, main_srv.server_port)
    try:
        main_srv.serve_forever()
    except KeyboardInterrupt:
        logger.info("Shutting down PES 2018 server...")
        if gw_fwd:
            gw_fwd.stop()
        if dns_srv:
            dns_srv.stop()
        if stun_srv:
            stun_srv.stop()
        if gate_srv:
            gate_srv.stop()
        if http80_srv:
            http80_srv.shutdown()
        main_srv.shutdown()
