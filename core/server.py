import datetime
import json
import logging
import os
import sys
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if base_dir not in sys.path:
    sys.path.insert(0, base_dir)

from config.config import GAME_CONFIG, SERVER_CONFIG, get_local_lan_ip
from game.lobby_manager import LobbyManager
from game.match_manager import MatchManager
from game.profile_store import PlayerProfileStore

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
    def __init__(self, db_path=None):
        self.profiles = PlayerProfileStore(db_path=db_path)
        self.lobbies = LobbyManager()
        self.matches = MatchManager()
        self.lan_ip = get_local_lan_ip()


def make_handler(state: PES2018ServerState):
    class PES2018RequestHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            logger.info("%s - %s", self.address_string(), format % args)

        def _send_json(self, payload: dict, status: int = 200):
            body = json.dumps(payload).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-cache, no-store, must-revalidate')
            self.end_headers()
            self.wfile.write(body)

        def _send_text(self, text: str, status: int = 200):
            body = text.encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'text/plain; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self):
            length = int(self.headers.get('Content-Length', 0))
            if length <= 0:
                return {}
            raw = self.rfile.read(length)
            return json.loads(raw.decode('utf-8'))

        def do_GET(self):
            parsed = urlparse(self.path)
            path = parsed.path.rstrip('/') or '/'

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
                qs = parse_qs(parsed.query)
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

            self._send_json({'error': f'Invalid path: {parsed.path}'}, status=404)

        def do_POST(self):
            parsed = urlparse(self.path)
            path = parsed.path.rstrip('/')

            try:
                data = self._read_json()
            except Exception:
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

                # Create/update game profile (account name only, never PSN credentials)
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

            self._send_json({'error': f'Invalid path: {parsed.path}'}, status=404)

    return PES2018RequestHandler


def create_server(host=None, port=None, db_path=None):
    host = host or SERVER_CONFIG.get('host', '0.0.0.0')
    port = port if port is not None else SERVER_CONFIG.get('port', 5739)
    state = PES2018ServerState(db_path=db_path)
    return ThreadingHTTPServer((host, port), make_handler(state)), state


if __name__ == '__main__':
    srv, state = create_server()
    print(f"[SERVER] PES 2018 (PS3) Server - {GAME_CONFIG['rental_name']} running on {state.lan_ip}:{srv.server_port}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down PES 2018 server...")
        srv.shutdown()
