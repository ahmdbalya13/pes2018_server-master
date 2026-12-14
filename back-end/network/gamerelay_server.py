import hashlib
import json
import logging
import os
import threading
import time
from datetime import datetime
from typing import Any, Callable, Dict, Optional, Tuple


class GameRelayHandler:
    """
    Active UDP 3479 GameRelay handler multiplexed alongside STUN.

    Responsibilities:
      1. Log every non-STUN UDP 3479 packet to logs/gamerelay_3479_packets.jsonl.
      2. Respond to 18-byte GameRelay handshake probes (7B nonce + 11B zero)
         with a 259-byte (3B header + 256B session blob) handshake response.
      3. Maintain an active peer table and forward relay frames between peers.
    """

    PEER_TTL_SECONDS = 120.0

    def __init__(self, log_dir: Optional[str] = None, session_key: bytes = b'PESSERVERKEY2018'):
        self.log_dir = log_dir
        self.session_key = session_key
        self._lock = threading.Lock()
        self._peers: Dict[Tuple[str, int], Dict[str, Any]] = {}
        self.packets_in = 0
        self.packets_out = 0
        self.handshakes = 0
        self.relayed_packets = 0
        self._log_path: Optional[str] = None
        if log_dir:
            os.makedirs(log_dir, exist_ok=True)
            self._log_path = os.path.join(log_dir, 'gamerelay_3479_packets.jsonl')

    @staticmethod
    def is_handshake_probe(data: bytes) -> bool:
        """18B probe: 7B nonce followed by 11 zero bytes."""
        return len(data) == 18 and data[7:] == (b'\x00' * 11)

    @staticmethod
    def is_ping_probe_7b(data: bytes) -> bool:
        """7B UDP probe observed from PS3 Team Play right after CMD_GET_GAMERELAY."""
        return len(data) == 7

    @staticmethod
    def classify_packet(data: bytes) -> str:
        if len(data) == 7:
            k = data[6]
            decoded = bytes(b ^ k for b in data).hex()
            return f'gamerelay_ping_7B (raw={data.hex()}, xor_k={decoded})'
        if len(data) == 18 and data[7:] == (b'\x00' * 11):
            return f'gamerelay_probe_18B (nonce={data[:7].hex()})'
        if len(data) == 259:
            return f'gamerelay_handshake_259B (hdr={data[:3].hex()})'
        return f'gamerelay_data_{len(data)}B (prefix={data[:8].hex()})'

    def build_handshake_response(self, probe: bytes) -> bytes:
        """
        Build a 259-byte GameRelay handshake response (3B header + 256B session blob)
        derived deterministically from the 7B client nonce and server session key.
        """
        nonce = probe[:7]
        header = b'\x02\x00\x01'
        blob_chunks = []
        for idx in range(8):
            digest = hashlib.sha256(self.session_key + nonce + bytes([idx])).digest()
            blob_chunks.append(digest)
        blob = b''.join(blob_chunks)[:256]
        return header + blob

    def _log_packet(self, direction: str, addr: Tuple[str, int], data: bytes, note: str = '') -> None:
        if not self._log_path:
            return
        entry = {
            'timestamp': datetime.now().isoformat(),
            'direction': direction,
            'ip': addr[0],
            'port': addr[1],
            'size': len(data),
            'classification': self.classify_packet(data),
            'hex_prefix': data[:64].hex(),
        }
        if note:
            entry['note'] = note
        try:
            with self._lock:
                with open(self._log_path, 'a', encoding='utf-8') as f:
                    f.write(json.dumps(entry, ensure_ascii=False) + '\n')
        except Exception as exc:
            logging.debug(f'[GameRelay:3479] Failed to write JSONL log: {exc}')

    def _touch_peer(self, addr: Tuple[str, int], now: float, nonce: Optional[bytes] = None) -> None:
        with self._lock:
            stale = [k for k, v in self._peers.items() if (now - v['last_seen']) > self.PEER_TTL_SECONDS]
            for k in stale:
                self._peers.pop(k, None)
            info = self._peers.setdefault(addr, {'first_seen': now})
            info['last_seen'] = now
            if nonce is not None:
                info['nonce'] = nonce.hex()

    def get_active_peers(self, exclude: Optional[Tuple[str, int]] = None) -> list:
        now = time.time()
        with self._lock:
            return [
                addr for addr, info in self._peers.items()
                if (now - info['last_seen']) <= self.PEER_TTL_SECONDS and addr != exclude
            ]

    def handle_packet(
        self,
        data: bytes,
        addr: Tuple[str, int],
        send_fn: Callable[[bytes, Tuple[str, int]], None],
    ) -> bool:
        """
        Handle a non-STUN UDP packet arriving on port 3479.
        Returns True if handled.
        """
        now = time.time()
        self.packets_in += 1
        self._log_packet('in', addr, data)

        if self.is_handshake_probe(data):
            self._touch_peer(addr, now, nonce=data[:7])
            resp = self.build_handshake_response(data)
            send_fn(resp, addr)
            self.packets_out += 1
            self.handshakes += 1
            self._log_packet('out', addr, resp, note='handshake_response')
            logging.info(
                f'[GameRelay:3479] Handshake 18B -> 259B for {addr[0]}:{addr[1]} '
                f'(nonce={data[:7].hex()})'
            )
            return True

        if self.is_ping_probe_7b(data):
            self._touch_peer(addr, now, nonce=data)
            send_fn(data, addr)
            self.packets_out += 1
            self._log_packet('out', addr, data, note='ping_7b_echo')
            logging.info(
                f'[GameRelay:3479] Echoed 7B probe for {addr[0]}:{addr[1]} '
                f'(hex={data.hex()})'
            )
            return True

        self._touch_peer(addr, now)
        peers = self.get_active_peers(exclude=addr)
        if peers:
            for peer_addr in peers:
                try:
                    send_fn(data, peer_addr)
                    self.packets_out += 1
                    self.relayed_packets += 1
                    self._log_packet('out', peer_addr, data, note=f'relay_from={addr[0]}:{addr[1]}')
                except Exception as exc:
                    logging.debug(f'[GameRelay:3479] Relay to {peer_addr} failed: {exc}')
            return True

        logging.info(
            f'[GameRelay:3479] Logged {len(data)}B packet from {addr[0]}:{addr[1]} '
            f'(no active peer to relay yet)'
        )
        return True
