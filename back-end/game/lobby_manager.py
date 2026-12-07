import logging
import time
from typing import Dict, Optional


class SimpleLobby:
    def __init__(self, lobby_id: str, room_name: str, mode: str = 'friendly', max_players: int = 2):
        self.lobby_id = lobby_id
        self.room_name = room_name
        self.mode = mode
        self.max_players = max_players
        self.players: Dict[str, Dict] = {}
        self.status = 'waiting'
        self.created_at = time.time()

    def add_player(self, player_id: str, side: Optional[str] = None) -> bool:
        if player_id in self.players:
            return True
        if len(self.players) >= self.max_players:
            return False
        if side is None:
            side = 'home' if len(self.players) == 0 else 'away'
        self.players[player_id] = {
            'side': side,
            'ready': False,
            'joined_at': time.time(),
        }
        return True

    def set_ready(self, player_id: str, ready: bool = True) -> bool:
        if player_id in self.players:
            self.players[player_id]['ready'] = ready
            return True
        return False

    def remove_player(self, player_id: str) -> bool:
        if player_id in self.players:
            del self.players[player_id]
            return True
        return False

    def to_dict(self) -> Dict:
        return {
            'lobby_id': self.lobby_id,
            'name': self.room_name,
            'mode': self.mode,
            'players': list(self.players.keys()),
            'player_count': len(self.players),
            'max_players': self.max_players,
            'status': self.status,
        }


class LobbyManager:
    """Lobby Manager for PES 2018 (PS3) - Friendly Match (1v1) & phased modes."""

    def __init__(self):
        self.logger = logging.getLogger('lobby_manager')
        self.active_lobbies: Dict[str, SimpleLobby] = {}

    def create_lobby(self, lobby_id: str, lobby_name: str, mode: str = 'friendly', max_players: int = 2) -> SimpleLobby:
        lobby = SimpleLobby(
            lobby_id=lobby_id,
            room_name=lobby_name,
            mode=mode,
            max_players=max_players,
        )
        self.active_lobbies[lobby_id] = lobby
        self.logger.info(f"Created PES 2018 lobby: {lobby_name} (ID: {lobby_id}, mode={mode})")
        return lobby

    def remove_lobby(self, lobby_id: str):
        if lobby_id in self.active_lobbies:
            del self.active_lobbies[lobby_id]
            self.logger.info(f"Removed lobby {lobby_id}")

    def get_lobby(self, lobby_id: str) -> Optional[SimpleLobby]:
        return self.active_lobbies.get(lobby_id)

    def list_lobbies(self) -> Dict[str, Dict]:
        return {lid: lobby.to_dict() for lid, lobby in self.active_lobbies.items()}
