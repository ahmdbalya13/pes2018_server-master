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

    # Verified Session-1 S->C control replies from teamplay_komunitas.pcap
    # (same session key derived from REFERENCE_HANDSHAKE_259B):
    REFERENCE_LINK_7B = bytes.fromhex('d20e42c27f241b')      # pkt #26, #54, #112
    REFERENCE_LINK_8B = bytes.fromhex('8ec12ed773057ab0')    # pkt #29, #60
    REFERENCE_PONG_TAIL = bytes.fromhex('71f658c6dd927001f934c73b241cb476')  # pkt #36/#40/#43/#46/#50 unxor[6:22]
    REFERENCE_DATA_39B_TAIL = bytes.fromhex(
        '71f658c6dd927301f934c73b241cb4761dd7ea31da22cdf54fb38d6e7c196291'
    )  # pkt #56/#59/#65/#68/#73 unxor[6:38]
    REFERENCE_KEEPALIVE_13B_TAIL = bytes.fromhex('31f65ac6cb92')  # pkt #70 unxor[6:12]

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

    def build_ack_8b(self, client_20b: bytes) -> bytes:
        """
        Build the 8-byte ACK for a 20B client frame (teamplay_komunitas.pcap #32/#48/#83):
          unxor = [hdr0, 0x62, client_unxor[2:6], 0xf1, seed]
        """
        u = self.decode_wire_packet(client_20b)
        body = b'\x62' + u[2:6] + b'\xf1'
        return self.encode_wire_packet(0xBD, body, seed=0x91)

    def build_pong_23b(self, client_20b: bytes) -> bytes:
        """
        Build the 23-byte PONG/LinkUp reply for a 20B client frame
        (teamplay_komunitas.pcap #36/#40/#43/#46/#50):
          unxor = [hdr0, 0xe6, client_unxor[2:6], REFERENCE_PONG_TAIL, seed]
        """
        u = self.decode_wire_packet(client_20b)
        body = b'\xe6' + u[2:6] + self.REFERENCE_PONG_TAIL
        return self.encode_wire_packet(0xAD, body, seed=0xB9)

    def _next_server_seq_byte(self, addr: Tuple[str, int]) -> int:
        with self._lock:
            info = self._peers.setdefault(addr, {'first_seen': time.time(), 'last_seen': time.time()})
            seq = int(info.get('s_seq', 0)) + 1
            info['s_seq'] = seq
            return (seq & 0xFF) ^ 0xDB

    def _get_link_prefix(self, addr: Tuple[str, int], fallback: bytes = b'\x1f\xc5\x40') -> bytes:
        with self._lock:
            info = self._peers.get(addr) or {}
            return info.get('link_prefix') or fallback

    def _set_link_prefix(self, addr: Tuple[str, int], prefix: bytes) -> None:
        with self._lock:
            info = self._peers.setdefault(addr, {'first_seen': time.time(), 'last_seen': time.time()})
            info['link_prefix'] = prefix

    def build_data_39b(self, addr: Tuple[str, int]) -> bytes:
        """
        Build the 39-byte Server->Client reply observed right after client 35B
        (teamplay_komunitas.pcap #56/#59/#65/#68/#73):
          unxor = [hdr0, 0x45, link_prefix(3B), s_seq^0xDB, REFERENCE_DATA_39B_TAIL(32B), seed]
        """
        prefix = self._get_link_prefix(addr)
        seq_b = self._next_server_seq_byte(addr)
        body = b'\x45' + prefix + bytes([seq_b]) + self.REFERENCE_DATA_39B_TAIL
        return self.encode_wire_packet(0x97, body, seed=0x3B)

    def build_keepalive_13b(self, addr: Tuple[str, int]) -> bytes:
        """
        Build the 13-byte Server->Client reply observed in teamplay_komunitas.pcap #70:
          unxor = [hdr0, 0xb4, link_prefix(3B), s_seq^0xDB, REFERENCE_KEEPALIVE_13B_TAIL(6B), seed]
        """
        prefix = self._get_link_prefix(addr)
        seq_b = self._next_server_seq_byte(addr)
        body = b'\xb4' + prefix + bytes([seq_b]) + self.REFERENCE_KEEPALIVE_13B_TAIL
        return self.encode_wire_packet(0x9A, body, seed=0xBA)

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

        # Session-1 Link-Up control frames observed right after 7B -> 259B:
        #   - 24B client frame -> server sends 7B (#26) + 8B (#29)
        #   - 20B client ping/link frame (unxor[2:4] == 1f c5) -> server sends 8B ACK + 23B PONG
        if len(data) == 24:
            for resp, note in ((self.REFERENCE_LINK_7B, 'link_7b'), (self.REFERENCE_LINK_8B, 'link_8b')):
                send_fn(resp, addr)
                self.packets_out += 1
                self._log_packet('out', addr, resp, note=note)
            logging.info(f'[GameRelay:3479] Link-Up 24B -> 7B+8B for {addr[0]}:{addr[1]}')
            return True

        if len(data) == 20 and self.decode_wire_packet(data)[2:4] == b'\x1f\xc5':
            u = self.decode_wire_packet(data)
            self._set_link_prefix(addr, u[2:5])
            ack8 = self.build_ack_8b(data)
            pong23 = self.build_pong_23b(data)
            send_fn(ack8, addr)
            send_fn(pong23, addr)
            self.packets_out += 2
            self._log_packet('out', addr, ack8, note='ack_8b')
            self._log_packet('out', addr, pong23, note='pong_23b')
            logging.info(
                f'[GameRelay:3479] Ping/Link 20B -> 8B+23B for {addr[0]}:{addr[1]} '
                f'(seq=0x{u[5]:02x})'
            )
            return True

        # Active session frames after Link-Up (35B / 29B / 26B):
        # Reply with 39B (#56/#59/#65/#68/#73) and 13B (#70) so PS3 completes
        # GameRelay readiness and proceeds to CMD_SET_GAMEENV (room entry).
        if len(data) in (35, 29, 26):
            u = self.decode_wire_packet(data)
            if u[2:4] == b'\x1f\xc5':
                self._set_link_prefix(addr, u[2:5])
            resp39 = self.build_data_39b(addr)
            send_fn(resp39, addr)
            self.packets_out += 1
            self._log_packet('out', addr, resp39, note='data_39b')
            if len(data) == 26:
                resp13 = self.build_keepalive_13b(addr)
                send_fn(resp13, addr)
                self.packets_out += 1
                self._log_packet('out', addr, resp13, note='keepalive_13b')
            logging.info(
                f'[GameRelay:3479] Session {len(data)}B -> 39B for {addr[0]}:{addr[1]}'
            )
            return True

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
