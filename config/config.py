"""
Central configuration for the PES 2018 (PS3) local rental server - G442 Playstation.

Every runtime module reads its ports, IPs and keys from here, so the LAN setup
(server IP, upstream DNS, SQLite path) only has to be changed in one place.
"""

import socket


def get_local_lan_ip() -> str:
    """
    Detect this PC's LAN IPv4 address (the address PS3 consoles should reach).

    Opens a UDP socket "towards" a public IP without sending any packet, then reads
    the local address the OS picked for that route.

    Returns:
        The LAN IP (e.g. '192.168.1.10'), or '127.0.0.1' when no route exists.
    """
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


# Game identity and phased rollout (Proposal Section 5).
GAME_CONFIG = {
    'title': 'Pro Evolution Soccer 2018',
    'version': '2018',
    'platform': 'PS3',
    'rental_name': 'G442 Playstation',
    'supported_versions': ['2018'],
    'modes_enabled': {
        'friendly_match': True,   # Tahap 2 target utama (PvP custom 1v1 antar-PS3)
        'quick_match': True,      # Tahap berikutnya
        'saved_lineup': True,     # Profil & lineup per akun rental (bukan kredensial PSN)
        'coop_11v_com': False,    # Tahap lanjutan (setelah Friendly Match stabil)
        'custom_11v11': False,    # Target jangka panjang
    },
}

# PES 2018 (PS3) / Konami domains answered with the local server IP by network/dns_server.py.
# Subdomains match too (e.g. 'konami.net' also covers 'ntl.service.konami.net').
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
    # IP Ubuntu Server G442 Playstation di jaringan LAN (ubah ke None untuk auto-detect)
    'target_ip': '192.168.1.10',
    'upstream_dns': '8.8.8.8',
    'research_mode': True,  # Tahap 1: catat semua query DNS PS3 ke logs/dns_discovery.jsonl
}

# Ports actually served by core/server.py (verified PS3 flow: DNS -> STUN -> HTTP 80 -> TCP 12000).
SERVER_CONFIG = {
    'host': '0.0.0.0',
    'port': 5739,               # Admin/legacy HTTP API (/api/admin/status, /api/profile, ...)
    'gate_tcp_port': 12000,     # Konami NCL Gate/Account/Menu (pes18-ps3us-gate.cs.konami.net:12000)
    'http_port': 80,            # Konami NTL HTTP (/ntl/api/GateInfo.php, /VT088-U1/...)
    'stun_port': 3478,          # STUN Binding (pes18-ps3us-stun.cs.konami.net)
}

# Local SQLite store: rental account name, formation and lineup only.
# PSN passwords, PSN e-mail and card data are never stored.
DATABASE_CONFIG = {
    'sqlite_path': 'data/pes2018_rental.db',
}

# Ports opened by the Stage 1 traffic probe (pes_analyzer.py --probe).
RESEARCH_PROBE_PORTS = {
    'tcp': [443, 5740, 5743, 10000, 12000, 15010, 50137],
    'udp': [3658, 5730, 5731, 5739, 5740],
}

# Konami NCL (Gate TCP 12000) framing & Blowfish settings.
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
