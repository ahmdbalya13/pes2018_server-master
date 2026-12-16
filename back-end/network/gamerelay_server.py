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
      1. Log every non-STUN UDP 3479 packet to logs/gamerelay_3479_packets.jsonl
         along with its decoded wire payload (backwards cumulative XOR).
      2. Respond to 7B (or 18B padded) GameRelay handshake probes with the
         wire-encoded 259-byte KeyExchange response observed in
         teamplay_komunitas.pcap (#18 7B -> #19 259B -> #20 24B).
      3. Maintain an active peer table and forward relay frames between peers.
    """

    PEER_TTL_SECONDS = 120.0

    # Verified 259-byte Server->Client KeyExchange response from
    # teamplay_komunitas.pcap (pkt #19, encrypted under PESSERVERKEY2018,
    # immediately accepted by PS3 192.168.1.35 which replied with 24B pkt #20).
    REFERENCE_HANDSHAKE_259B = bytes.fromhex(
        'c4db0cca366391103cc4306968abdc422c3a99657ada74db3af6ee225fab2d30'
        '688191d1adcec48885cfb464040b35d375aa71e2dd4df089597f48b142b82492'
        'cbd0ad7dddedf558a8d444423eb53ed5c7deeb8d2d68811df66adaa9e52baad0'
        '2dc07602b86895e9604c44e355fea2d14f5a82183d3a41ac7fe0928e36010049'
        'd327252fb175de487ee90331b6d64f63f4decd211f6e656ffd7ada0c1821496f'
        'acc958be4cf87d8b991853afb1da84e0e5b17f4d58da1f249e1e1cb6ffb7ba77'
        'b4080268bf24b0340ea3d81b543a2fac96f05003678d92fb7909af022cea755b'
        '8975e486843bb682f04d9e31ca047aa8d48a9ef0f2ef0f0365c10c872aa2b310'
        '189253'
    )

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
    def decode_wire_packet(data: bytes) -> bytes:
        """
        Reverse the backwards cumulative XOR wire layer observed on UDP 3479:
          plain[0]   = raw[0]
          plain[i]   = raw[i] ^ raw[i+1]  for i in 1..n-2
          plain[n-1] = raw[n-1]           (1-byte random seed)
        """
        if len(data) < 3:
            return data
        return (
            bytes([data[0]])
            + bytes(data[i] ^ data[i + 1] for i in range(1, len(data) - 1))
            + bytes([data[-1]])
        )

    @staticmethod
    def encode_wire_packet(header0: int, plain_body: bytes, seed: int) -> bytes:
        """
        Apply the backwards cumulative XOR wire layer:
          raw[n-1] = seed
          raw[i]   = plain_body[i-1] ^ raw[i+1]  for i = n-2 down to 1
          raw[0]   = header0
        """
        out = bytearray(len(plain_body) + 2)
        out[0] = header0 & 0xFF
        out[-1] = seed & 0xFF
        for i in range(len(plain_body), 0, -1):
            out[i] = plain_body[i - 1] ^ out[i + 1]
        return bytes(out)

    @staticmethod
    def is_handshake_probe(data: bytes) -> bool:
        """
        Handshake probe on UDP 3479:
          - 7B UDP payload from PS3 (observed in teamplay_komunitas.pcap #18 & #6722)
          - or 18B padded probe (7B nonce + 11B zero).
        """
        return len(data) == 7 or (len(data) == 18 and data[7:] == (b'\x00' * 11))

    @staticmethod
    def classify_packet(data: bytes) -> str:
        if len(data) == 7:
            unxor = GameRelayHandler.decode_wire_packet(data).hex()
            return f'gamerelay_probe_7B (raw={data.hex()}, unxor={unxor})'
        if len(data) == 18 and data[7:] == (b'\x00' * 11):
            return f'gamerelay_probe_18B (nonce={data[:7].hex()})'
        if len(data) == 259:
            return f'gamerelay_handshake_259B (hdr={data[:4].hex()}, seed={data[-1]:02x})'
        unxor = GameRelayHandler.decode_wire_packet(data)[:16].hex()
        return f'gamerelay_data_{len(data)}B (raw={data[:8].hex()}, unxor={unxor})'

    def build_handshake_response(self, probe: bytes) -> bytes:
        """
        Return the 259-byte wire-encoded KeyExchange response for a 7B/18B probe.
        Matches the exact format verified in teamplay_komunitas.pcap (#18 -> #19).
        """
        return self.REFERENCE_HANDSHAKE_259B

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
            self._log_packet('out', addr, resp, note='handshake_259b')
            logging.info(
                f'[GameRelay:3479] Handshake {len(data)}B -> {len(resp)}B for {addr[0]}:{addr[1]} '
                f'(nonce={data[:7].hex()})'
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
