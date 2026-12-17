"""Diagnostic listener for Konami NTL GameRelay traffic on UDP 3479.

This listener is intentionally read-only. It logs non-STUN packets so the team can
collect real handshake samples without guessing a response. It does NOT replace
STUNServer and does NOT send any reply.

Once the 18B datagram (7B nonce + 11B zero padding) -> 259B exchange formula is
proven from captures or dynamic debugging, a real handler can be implemented here
without touching Friendly 1v1.
"""

import json
import logging
import os
import socket
import sys
import threading
from datetime import datetime

_ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT_DIR not in sys.path:
    sys.path.insert(0, _ROOT_DIR)


class GameRelayDiagnosticServer:
    """Passive UDP 3479 capture helper for NTL GameRelay handshake research."""

    def __init__(self, host='0.0.0.0', port=3479, log_dir='logs'):
        self.host = host
        self.port = int(port)
        self.log_dir = log_dir
        self.sock = None
        self.running = False
        self.lock = threading.Lock()
        self.jsonl_path = os.path.join(self.log_dir, 'gamerelay_3479_packets.jsonl')
        os.makedirs(self.log_dir, exist_ok=True)
        self.logger = logging.getLogger('PES2018_GAMERELAY_DIAG')
        self.logger.setLevel(logging.INFO)
        if not self.logger.handlers:
            fh = logging.FileHandler(os.path.join(self.log_dir, f'gamerelay_3479_{datetime.now():%Y-%m-%d}.log'), encoding='utf-8')
            fh.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))
            self.logger.addHandler(fh)

    @staticmethod
    def is_stun_packet(data: bytes) -> bool:
        return len(data) >= 20 and data[:2] in (b'\x00\x01', b'\x01\x01')

    @staticmethod
    def classify_packet(data: bytes) -> dict:
        """Classify observed UDP 3479 packets using verified community pcap lengths.

        Verified from teamplay_komunitas.pcap:
          - probe: UDP.length 18 = 7B nonce + 11B zero padding
          - response: UDP.length 259 = 3B session header + 256B blob
        """
        is_probe = len(data) == 18 and data[7:] == b'\x00' * 11
        is_response = len(data) == 259
        tags = []
        if GameRelayDiagnosticServer.is_stun_packet(data):
            tags.append('STUN')
        if is_probe:
            tags.append('PROBE18')
        if is_response:
            tags.append('RESP259')
        if not tags:
            tags.append('NON-STUN')
        return {
            'is_stun': GameRelayDiagnosticServer.is_stun_packet(data),
            'is_probe_18b': is_probe,
            'is_response_259b': is_response,
            'meaningful_nonce': data[:7].hex() if is_probe else None,
            'zero_padding_ok': is_probe,
            'header3': data[:3].hex() if is_response else None,
            'blob_len': len(data) - 3 if is_response else None,
            'tags': tags,
        }

    def _log_packet(self, addr, data: bytes) -> None:
        cls = self.classify_packet(data)
        entry = {
            'timestamp': datetime.now().isoformat(),
            'client_ip': addr[0],
            'client_port': addr[1],
            'size': len(data),
            'hex': data.hex(),
            **cls,
        }
        with self.lock:
            with open(self.jsonl_path, 'a', encoding='utf-8') as f:
                f.write(json.dumps(entry) + '\n')
        tag = '/'.join(cls['tags'])
        detail = cls['meaningful_nonce'] if cls['is_probe_18b'] else (cls['header3'] if cls['is_response_259b'] else data[:16].hex())
        self.logger.info('UDP %s:%s -> %dB (%s) %s', addr[0], addr[1], len(data), tag, detail)
        print(f"[GAMERELAY_DIAG] {addr[0]}:{addr[1]} -> {len(data)}B ({tag}) {detail}")

    def handle_packet(self, data: bytes, addr) -> None:
        # Read-only by design: never sendto(). Existing STUN handler remains authoritative.
        self._log_packet(addr, data)

    def start(self) -> None:
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind((self.host, self.port))
        self.sock.settimeout(1.0)
        self.running = True
        print(f"[GAMERELAY_DIAG] Passive listener on {self.host}:{self.port} -> {self.jsonl_path}")
        self.logger.info('Passive GameRelay diagnostic listener started on %s:%s', self.host, self.port)
        try:
            while self.running:
                try:
                    data, addr = self.sock.recvfrom(2048)
                except socket.timeout:
                    continue
                except OSError:
                    if not self.running:
                        break
                    raise
                self.handle_packet(data, addr)
        except KeyboardInterrupt:
            print("\nShutting down GameRelay diagnostic listener...")
        finally:
            self.stop()

    def stop(self) -> None:
        self.running = False
        if self.sock:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None

