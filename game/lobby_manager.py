"""Friendly Match lobbies (PES 2018 PS3) used by CMD_GET_LOBBYLIST / CMD_JOIN_LOBBY and /api/lobbies."""

import logging
import time
from typing import Dict, Optional


class SimpleLobby:
    """One lobby with a player limit; players are keyed by pid / account string."""

    def __init__(self, lobby_id: str, room_name: str, mode: str = 'friendly', max_players: int = 2):
        """
        Args:
            lobby_id: Unique lobby id (numeric strings are shown to the PS3 as lobby_id).
            room_name: Name shown in the lobby list.
            mode: 'friendly', 'quick_match', ...
            max_players: Maximum number of players.
        """
        self.lobby_id = lobby_id
        self.room_name = room_name
        self.mode = mode
        self.max_players = max_players
        self.players: Dict[str, Dict] = {}
        self.status = 'waiting'
        self.created_at = time.time()

    def add_player(self, player_id: str, side: Optional[str] = None) -> bool:
        """
        Add a player (adding one who is already in is a no-op success).

        Args:
            player_id: Player key.
            side: 'home' or 'away'; the first player is home, later ones away, when omitted.

        Returns:
            False if the lobby is full, otherwise True.
        """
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

    def remove_player(self, player_id: str) -> bool:
        """Remove a player; returns False if they were not in the lobby."""
        if player_id in self.players:
            del self.players[player_id]
            return True
        return False

    def to_dict(self) -> Dict:
        """Return a JSON-friendly summary for the HTTP API."""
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
        """Start with no lobbies (the NCL dispatcher pre-seeds two Friendly Match lobbies)."""
        self.logger = logging.getLogger('lobby_manager')
        self.active_lobbies: Dict[str, SimpleLobby] = {}

    def create_lobby(self, lobby_id: str, lobby_name: str, mode: str = 'friendly', max_players: int = 2) -> SimpleLobby:
        """Create (or replace) a lobby and return it."""
        lobby = SimpleLobby(
            lobby_id=lobby_id,
            room_name=lobby_name,
            mode=mode,
            max_players=max_players,
        )
        self.active_lobbies[lobby_id] = lobby
        self.logger.info("Created PES 2018 lobby: %s (ID: %s, mode=%s)", lobby_name, lobby_id, mode)
        return lobby

    def get_lobby(self, lobby_id: str) -> Optional[SimpleLobby]:
        """Return the lobby with this id, or None."""
        return self.active_lobbies.get(lobby_id)

    def list_lobbies(self) -> Dict[str, Dict]:
        """Return {lobby_id: summary} for every lobby."""
        return {lid: lobby.to_dict() for lid, lobby in self.active_lobbies.items()}
