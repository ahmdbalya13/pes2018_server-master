"""
Lightweight classifier for raw packets seen by the gate server and the Stage 1 probe:
HTTP, TLS ClientHello (with version and SNI), STUN, and known ASCII signatures.
"""

import binascii
import json
from datetime import datetime


TLS_VERSIONS = {
    b'\x03\x00': 'SSL 3.0',
    b'\x03\x01': 'TLS 1.0',
    b'\x03\x02': 'TLS 1.1',
    b'\x03\x03': 'TLS 1.2',
    b'\x03\x04': 'TLS 1.3',
}


def extract_tls_sni(data: bytes):
    """
    Extract the SNI hostname from a TLS ClientHello.

    Args:
        data: Start of a TCP stream.

    Returns:
        The server name, or None if data is not a ClientHello or has no SNI extension.
    """
    try:
        if len(data) < 43 or data[0] != 0x16 or data[5] != 0x01:
            return None
        pos = 43  # Skip record(5) + handshake(4) + version(2) + random(32)
        if pos >= len(data):
            return None
        session_id_len = data[pos]
        pos += 1 + session_id_len
        if pos + 2 > len(data):
            return None
        cipher_len = int.from_bytes(data[pos:pos + 2], 'big')
        pos += 2 + cipher_len
        if pos + 1 > len(data):
            return None
        comp_len = data[pos]
        pos += 1 + comp_len
        if pos + 2 > len(data):
            return None
        ext_end = pos + 2 + int.from_bytes(data[pos:pos + 2], 'big')
        pos += 2
        while pos + 4 <= ext_end and pos + 4 <= len(data):
            ext_type = int.from_bytes(data[pos:pos + 2], 'big')
            ext_len = int.from_bytes(data[pos + 2:pos + 4], 'big')
            pos += 4
            if ext_type == 0x0000 and pos + 5 <= len(data):
                name_len = int.from_bytes(data[pos + 3:pos + 5], 'big')
                if pos + 5 + name_len <= len(data):
                    return data[pos + 5:pos + 5 + name_len].decode('utf-8', errors='replace')
            pos += ext_len
    except Exception:
        return None
    return None


class PESPacketDecoder:
    """Classify raw payloads (HTTP / TLS / STUN / Konami signatures) for logging."""

    def __init__(self):
        """Set up the ASCII signatures searched for (case-insensitive)."""
        self.known_patterns = {
            b'PS3': 'PS3 Client Signature',
            b'PES2018': 'PES 2018 Signature',
            b'WE2018': 'Winning Eleven / PES 2018',
            b'KONAMI': 'Konami Protocol Data',
            b'NTL': 'Konami NTL Service',
            b'TEAMPLAYLOBBY': 'Team Play Lobby Request',
            b'FRIENDLY': 'Friendly Match Request',
            b'AUTH': 'Authentication Request',
            b'MATCHMAKING': 'Matchmaking Data',
        }

    def decode_hex(self, hex_string: str):
        """Convert a hex string (spaces allowed) to bytes; returns None if it is not valid hex."""
        try:
            return binascii.unhexlify(hex_string.replace(' ', '').strip())
        except Exception:
            return None

    def analyze_bytes(self, decoded: bytes) -> dict:
        """
        Classify a payload.

        Args:
            decoded: Raw bytes.

        Returns:
            Dict with timestamp, size, type, tls_version, sni, patterns_found and hex_preview
            (first 64 bytes). type stays 'Unknown' when nothing matches.
        """
        results = {
            'timestamp': datetime.now().isoformat(),
            'size': len(decoded),
            'type': 'Unknown',
            'tls_version': None,
            'sni': None,
            'patterns_found': [],
            'hex_preview': decoded[:64].hex(),
        }

        if not decoded:
            return results

        # Check HTTP
        for method in (b'GET ', b'POST ', b'HEAD ', b'PUT ', b'HTTP/'):
            if decoded.startswith(method):
                results['type'] = 'HTTP'
                break

        # Check TLS Handshake (0x16) or TLS AppData (0x17)
        if len(decoded) >= 3 and decoded[0] in (0x16, 0x17) and decoded[1] == 0x03:
            ver = TLS_VERSIONS.get(decoded[1:3], f"TLS 0x{decoded[1:3].hex()}")
            results['tls_version'] = ver
            if decoded[0] == 0x16 and len(decoded) > 5 and decoded[5] == 0x01:
                results['type'] = f'TLS ClientHello ({ver})'
                results['sni'] = extract_tls_sni(decoded)
            else:
                results['type'] = f'TLS Record ({ver})'

        # Check STUN Binding Request/Response (magic cookie 0x2112A442)
        if len(decoded) >= 20 and decoded[4:8] == b'\x21\x12\xa4\x42':
            results['type'] = 'STUN'

        upper_decoded = decoded.upper()
        for pattern, ptype in self.known_patterns.items():
            if pattern in upper_decoded:
                results['patterns_found'].append(ptype)
                if results['type'] == 'Unknown':
                    results['type'] = ptype

        return results

    def analyze_packet(self, payload_hex: str):
        """Hex-string variant of analyze_bytes; returns 'Invalid hex data' for bad input."""
        decoded = self.decode_hex(payload_hex)
        if not decoded:
            return "Invalid hex data"
        return self.analyze_bytes(decoded)


if __name__ == "__main__":
    decoder = PESPacketDecoder()
    sample = "16030100220100001e0303" + "00" * 24
    print(json.dumps(decoder.analyze_packet(sample), indent=2))
