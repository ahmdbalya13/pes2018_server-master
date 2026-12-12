import ipaddress
import os
import socket


def get_local_lan_ip() -> str:
    """Detect the host's primary outbound IPv4 address (returns public IP directly if running on a non-NAT VPS)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def is_private_ipv4(ip_str: str) -> bool:
    """Return True if ip_str is an RFC1918 / loopback / link-local IPv4 address."""
    try:
        addr = ipaddress.ip_address(str(ip_str).strip())
        return addr.version == 4 and (addr.is_private or addr.is_loopback or addr.is_link_local)
    except ValueError:
        return False


def same_private_24_subnet(ip_a: str, ip_b: str) -> bool:
    """Return True when both IPs are private IPv4 addresses in the same /24 LAN subnet."""
    if not (is_private_ipv4(ip_a) and is_private_ipv4(ip_b)):
        return False
    parts_a = str(ip_a).strip().split('.')
    parts_b = str(ip_b).strip().split('.')
    return len(parts_a) == 4 and len(parts_b) == 4 and parts_a[:3] == parts_b[:3]


def select_advertise_ip(client_ip: str, public_ip: str = None, local_ip: str = None) -> str:
    """
    Split-horizon IP selector:
    - Same-LAN PS3 clients (e.g. 192.168.1.x talking to 192.168.1.10) receive local_ip for direct LAN speed.
    - External / internet PS3 clients receive public_ip (e.g. VPS IP 103.127.133.14) whenever configured/detected.
    """
    loc = (local_ip or '').strip() or get_local_lan_ip()
    pub = (public_ip or '').strip()
    if not pub and not is_private_ipv4(loc):
        pub = loc

    if pub:
        if client_ip and same_private_24_subnet(client_ip, loc):
            return loc
        if client_ip in ('127.0.0.1', '::1', 'localhost') and is_private_ipv4(loc):
            return pub
        return pub

    return loc


# Proposal: PES 2018 (PS3) Local Rental Server - PES PS3 INDONESIA
GAME_CONFIG = {
    'title': 'Pro Evolution Soccer 2018',
    'version': '2018',
    'platform': 'PS3',
    'rental_name': 'PES PS3 INDONESIA',
    'supported_versions': ['2018'],
    # Phased rollout per Proposal Section 5
    'modes_enabled': {
        'friendly_match': True,      # Friendly Match Lobby (PvP 1v1 antar-PS3)
        'team_play': True,           # Team Play Lobby (hingga 22 pemain + GameRelay UDP 3479)
        'quick_match': True,         # Antrean Matchmaking Otomatis 1v1
        'online_division': True,     # Online Division (OC_RANK)
        'online_competition': True,  # Online Competition (COMPE)
        'saved_lineup': True,        # Profil & formasi pemain SQLite
        'coop_11v_com': False,
        'custom_11v11': True,
    },
}

# Known and discovered PES 2018 (PS3) / Konami domains to intercept & log
PES2018_DOMAINS = [
    'pes18-ps3us-stun.cs.konami.net',
    'pes18-ps3us-gate.cs.konami.net',
    'pes18-ps3eu-stun.cs.konami.net',
    'pes18-ps3eu-gate.cs.konami.net',
    'pes18-ps3jp-stun.cs.konami.net',
    'pes18-ps3.konamionline.com',
    'pes18-ps3-gate.cs.konami.net',
    'pes18-ps3-stun.cs.konami.net',
    'pes18-ps3-lobby.cs.konami.net',
    'ntleu.service.konami.net',
    'ntl.service.konami.net',
    'ntlus.service.konami.net',
    'ntljp.service.konami.net',
    'cs.konami.net',
    'konamionline.com',
    'konami.net',
    'konami-server.com',
    'pes-teamplay.com',
]

DNS_CONFIG = {
    'listen_host': '0.0.0.0',
    'listen_port': 53,
    # Set PES_PUBLIC_IP (misal IP Publik VPS 103.127.133.14) di environment atau isi di bawah.
    # Jika None, otomatis mendeteksi IP publik VPS atau IP LAN aktif mesin ini.
    'target_ip': os.environ.get('PES_PUBLIC_IP') or os.environ.get('PES_SERVER_IP') or None,
    'public_ip': os.environ.get('PES_PUBLIC_IP') or None,
    'local_ip': os.environ.get('PES_LOCAL_IP') or None,
    'upstream_dns': '8.8.8.8',
    'upstream_dns_list': ['8.8.8.8', '1.1.1.1', '8.8.4.4'],
    'enable_tcp_dns': True,
    'research_mode': True,  # Stage 1: log all DNS queries from PS3
}

# Server Configuration
SERVER_CONFIG = {
    'host': '0.0.0.0',
    'port': 5739,               # Main HTTP API / Lobby TCP port
    'gate_tcp_port': 12000,     # Discovered PES 2018 PS3 Gate TCP port (pes18-ps3us-gate.cs.konami.net:12000)
    'auth_port': 50137,         # PS3-compatible TLS/Auth port
    'http_port': 80,            # Konami NTL HTTP port (/ntl/api/GateInfo.php)
    'https_port': 443,          # Stage 1 HTTPS probe/mock
    'stun_port': 3478,          # Standard STUN port
    'pes_stun_port': 5740,      # Konami STUN/Gate port
    'game_port': 5743,          # Match coordination port
    'udp_port1': 5730,          # PES PS3 default UDP port
    'udp_port2': 5731,          # PES PS3 secondary UDP port
    'p2p_udp_port': 3658,       # PS3 P2P / PSN UDP port
    'max_players': 2,           # Friendly Match 1v1 default (up to 22 for 11v11)
    'max_players_per_team': 11,
    'secret_key': 'g442-pes2018-ps3-local-server',
    'positions': [
        'GK', 'LB', 'CB1', 'CB2', 'RB',
        'LM', 'CM1', 'CM2', 'RM',
        'CF1', 'CF2'
    ],
}

# Network Configuration (PS3 uses TLS 1.0 - 1.2, not TLS 1.3)
NETWORK_CONFIG = {
    'buffer_size': 4096,
    'ssl': {
        'enabled': True,
        'certfile': 'certs/server.crt',
        'keyfile': 'certs/server.key',
        'min_tls': 'TLSv1',
        'max_tls': 'TLSv1_2',
    },
    'stun_servers': [
        {'host': '0.0.0.0', 'port': 3478},
        {'host': '0.0.0.0', 'port': 5740},
    ],
    'dns_servers': ['8.8.8.8', '8.8.4.4'],
}

# Local SQLite Database Configuration (no WordPress/MySQL or PSN credentials)
DATABASE_CONFIG = {
    'engine': 'sqlite',
    'sqlite_path': 'data/pes2018_rental.db',
    'store_psn_credentials': False,
}

# Stage 1 & 2 Traffic Probe Ports (for PES 2018 PS3 protocol discovery)
RESEARCH_PROBE_PORTS = {
    'tcp': [443, 5740, 5743, 10000, 12000, 15010, 50137],
    'udp': [3658, 5730, 5731, 5739, 5740],
}

# Konami NCL (Gate TCP Port 12000) Framing & Blowfish Configuration
# Extracted from PES 2018 PS3 EBOOT.ELF (Patch 1.05.02, SHA-256 6a9ad970790983834a1055f8c034776f62fa44a47ba1928fcee8449d0fbb9bbe)
# Static 56-byte (448-bit) Blowfish key at va=0x02600a14 (file=0x025f0a14), loaded at va=0x00ce3a6c..0x00ce3a78
NCL_CONFIG = {
    'xor_mask_hex': '5b9f2e64',
    'blowfish_key_hex': (
        'd8890af066c96b40d701aefc436ff9fec98998167a74483d3914730c5c01c03c'
        'e28e86e589c4a185f8540651d2eca36b5c1a40eec5e9daae'
    ),
    'blowfish_endian': 'big',   # Standard Big-Endian ('>II'), verified against P-box @ va=0x0261f18c
    'md5_mode': 'header8_plus_cipher',
}
