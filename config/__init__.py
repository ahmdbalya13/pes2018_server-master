"""PES 2018 (PS3) configuration package; re-exports everything from config.config."""

from config.config import (
    DATABASE_CONFIG,
    DNS_CONFIG,
    GAME_CONFIG,
    NCL_CONFIG,
    PES2018_DOMAINS,
    RESEARCH_PROBE_PORTS,
    SERVER_CONFIG,
    get_local_lan_ip,
)

__all__ = [
    'DATABASE_CONFIG',
    'DNS_CONFIG',
    'GAME_CONFIG',
    'NCL_CONFIG',
    'PES2018_DOMAINS',
    'RESEARCH_PROBE_PORTS',
    'SERVER_CONFIG',
    'get_local_lan_ip',
]
