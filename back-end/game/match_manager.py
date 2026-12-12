import logging
from dataclasses import dataclass
from typing import Dict, List, Optional


@dataclass
class Match:
    match_id: int
    mode: str  # 'friendly', 'quick_match', 'coop_11v_com', 'custom_11v11'
    home_team: Dict
    away_team: Dict
    score: List[int]
    status: str
    game_time: int = 0
    possession: str = 'home'


class MatchManager:
    """
    Match Manager for PES 2018 (PS3) - PES PS3 INDONESIA.
    Primary target: Friendly Match (1v1 PvP custom antar-PS3).
    """

    SUPPORTED_MODES = ('friendly', 'quick_match', 'coop_11v_com', 'custom_11v11')

    def __init__(self):
        self.matches: Dict[int, Match] = {}
        self.active_matches: Dict[int, Match] = {}
        self.logger = logging.getLogger('match_manager')
        self.match_events = {}
        self.formations = {'home': '4-4-2', 'away': '4-4-2'}
        self.match_settings = {}

    def create_match(self, players: List[Dict], mode: str = 'friendly') -> int:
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
        if match_id in self.matches:
            match = self.matches[match_id]
            match.status = 'in_progress'
            self.active_matches[match_id] = match
            self.logger.info(f"PES 2018 Match {match_id} ({match.mode}) started")
            return True
        return False

    def update_match_state(self, match_id: int, state_update: Dict) -> bool:
        if match_id in self.active_matches:
            match = self.active_matches[match_id]
            if 'score' in state_update:
                match.score = state_update['score']
            if 'game_time' in state_update:
                match.game_time = state_update['game_time']
            if 'possession' in state_update:
                match.possession = state_update['possession']
            return True
        return False

    def update_formation(self, match_id: int, team: str, formation: str) -> bool:
        if match_id in self.matches:
            self.formations[team] = formation
            self.logger.info(f"Team {team} changed formation to {formation}")
            return True
        return False

    def add_match_event(self, match_id: int, event_type: str, event_data: Dict) -> bool:
        if match_id in self.active_matches:
            if match_id not in self.match_events:
                self.match_events[match_id] = []
            event = {
                'type': event_type,
                'time': self.active_matches[match_id].game_time,
                'data': event_data,
            }
            self.match_events[match_id].append(event)
            return True
        return False

    def initialize_match(self, match_id: int, settings: Dict) -> bool:
        if match_id in self.matches:
            self.match_settings[match_id] = settings
            self.matches[match_id].status = 'initializing'
            return True
        return False

    def synchronize_players(self, match_id: int) -> Optional[Dict]:
        if match_id in self.matches:
            return {
                'type': 'sync_required',
                'match_id': match_id,
                'settings': self.match_settings.get(match_id, {}),
            }
        return None
