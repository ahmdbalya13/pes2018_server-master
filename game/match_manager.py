"""Match records for the admin status page (active match count) and the phased match modes."""

import logging
from dataclasses import dataclass
from typing import Dict, List


@dataclass
class Match:
    """One match between two sides; each side is {'players': [...], 'rating': float}."""
    match_id: int
    mode: str  # 'friendly', 'quick_match', 'coop_11v_com', 'custom_11v11'
    home_team: Dict
    away_team: Dict
    score: List[int]
    status: str


class MatchManager:
    """
    Match Manager for PES 2018 (PS3) - G442 Playstation.
    Primary target: Friendly Match (1v1 PvP custom antar-PS3).
    """

    SUPPORTED_MODES = ('friendly', 'quick_match', 'coop_11v_com', 'custom_11v11')

    def __init__(self):
        """Start with no matches; active_matches holds the ones that were started."""
        self.matches: Dict[int, Match] = {}
        self.active_matches: Dict[int, Match] = {}
        self.logger = logging.getLogger('match_manager')

    def create_match(self, players: List[Dict], mode: str = 'friendly') -> int:
        """
        Create a match in 'waiting' state and split the players into two sides.

        friendly / quick_match need exactly 2 players; coop_11v_com puts everyone against
        COM; custom_11v11 (2-22 players) alternates players by rating.

        Args:
            players: Player dicts, optionally with a 'rating' (default 1000).
            mode: One of SUPPORTED_MODES.

        Returns:
            The new match id.

        Raises:
            ValueError: For an unknown mode or a wrong number of players.
        """
        if mode not in self.SUPPORTED_MODES:
            raise ValueError(f"Unsupported match mode: {mode}")

        if mode in ('friendly', 'quick_match'):
            if len(players) != 2:
                raise ValueError(f"{mode} requires exactly 2 players (1v1 PS3)")
            home_team = [players[0]]
            away_team = [players[1]]
            home_avg = players[0].get('rating', 1000)
            away_avg = players[1].get('rating', 1000)
        elif mode == 'coop_11v_com':
            if len(players) < 1:
                raise ValueError("coop_11v_com requires at least 1 player")
            home_team = list(players)
            away_team = [{'player_id': 'COM', 'rating': 1000}]
            home_avg = sum(p.get('rating', 1000) for p in home_team) / len(home_team)
            away_avg = 1000
        else:  # custom_11v11
            if len(players) < 2 or len(players) > 22:
                raise ValueError("custom_11v11 requires 2 to 22 players")
            sorted_players = sorted(players, key=lambda p: p.get('rating', 1000), reverse=True)
            home_team = [p for i, p in enumerate(sorted_players) if i % 2 == 0]
            away_team = [p for i, p in enumerate(sorted_players) if i % 2 == 1]
            home_avg = sum(p.get('rating', 1000) for p in home_team) / max(len(home_team), 1)
            away_avg = sum(p.get('rating', 1000) for p in away_team) / max(len(away_team), 1)

        match_id = len(self.matches) + 1
        match = Match(
            match_id=match_id,
            mode=mode,
            home_team={'players': home_team, 'rating': home_avg},
            away_team={'players': away_team, 'rating': away_avg},
            score=[0, 0],
            status='waiting',
        )
        self.matches[match_id] = match
        return match_id

    def start_match(self, match_id: int) -> bool:
        """Mark a match as in progress; returns False if the id is unknown."""
        if match_id in self.matches:
            match = self.matches[match_id]
            match.status = 'in_progress'
            self.active_matches[match_id] = match
            self.logger.info("PES 2018 Match %s (%s) started", match_id, match.mode)
            return True
        return False
