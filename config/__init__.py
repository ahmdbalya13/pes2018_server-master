"""PES 2018 (PS3) configuration package."""
from config.config import (
    GAME_CONFIG,
    PES2018_DOMAINS,
    DNS_CONFIG,
    SERVER_CONFIG,
    NETWORK_CONFIG,
    DATABASE_CONFIG,
    RESEARCH_PROBE_PORTS,
    get_local_lan_ip,
)

__all__ = [
    'GAME_CONFIG',
    'PES2018_DOMAINS',
    'DNS_CONFIG',
    'SERVER_CONFIG',
    'NETWORK_CONFIG',
    'DATABASE_CONFIG',
    'RESEARCH_PROBE_PORTS',
    'get_local_lan_ip',
]
