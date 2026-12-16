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

    # Verified Session-1 S->C packet sequence (#26..#148) from
    # teamplay_komunitas.pcap (100% valid under REFERENCE_HANDSHAKE_259B's
    # session key, with original raw[0] header/checksum bytes intact).
    REFERENCE_SESSION_S2C = (
        bytes.fromhex('d20e42c27f241b'),  # #26 (7B)
        bytes.fromhex('8ec12ed773057ab0'),  # #29 (8B)
        bytes.fromhex('bd42203ffaba6091'),  # #32 (8B)
        bytes.fromhex('adf01609cc8c5524d28a4c910373728bbf7843677bcfb9'),  # #36 (23B)
        bytes.fromhex('b7e10718dd9d4534c29a5c811363629baf6853776bdfa9'),  # #40 (23B)
        bytes.fromhex('b2d83e21e4a47b0afca462bf2d5d5ca591566d4955e197'),  # #43 (23B)
        bytes.fromhex('a9f7110ecb8b5524d28a4c910373728bbf7843677bcfb9'),  # #46 (23B)
        bytes.fromhex('a34b2936f3b36e9f'),  # #48 (8B)
        bytes.fromhex('aaf5130cc9895524d28a4c910373728bbf7843677bcfb9'),  # #50 (23B)
        bytes.fromhex('d20e42c27f241b'),  # #54 (7B)
        bytes.fromhex('9780c5da1f5f8cfd0b539548daa9a85165a299bda115637ea94372a88a47b2fd4ec3add1c8aa3b'),  # #56 (39B)
        bytes.fromhex('b481c4db1e5e8cfd0b539548daa9a85165a299bda115637ea94372a88a47b2fd4ec3add1c8aa3b'),  # #59 (39B)
        bytes.fromhex('8ec12ed773057ab0'),  # #60 (8B)
        bytes.fromhex('bd42203ffaba6091'),  # #63 (8B)
        bytes.fromhex('a480c5da1f5f8eff0951974ad8abaa5367a09bbfa317617cab4170aa8845b0ff4cc1afd3caa839'),  # #65 (39B)
        bytes.fromhex('a897d2cd084898e91f47815ccebdbc4571b68da9b501776abd5766bc9e53a6e95ad7b9c5dcbe2f'),  # #68 (39B)
        bytes.fromhex('9a41f5ea2f6fb8897f25e328ba'),  # #70 (13B)
        bytes.fromhex('b9f5b0af6a2afc8d7b23e538aad9d82115d2e9cdd165130ed93302d8fa37c28d3eb3dda1b8da4b'),  # #73 (39B)
        bytes.fromhex('afbf302feaaa7f0ef8a066bb295a5ba296516a4e52e6908d58b283597be6410ebd305e203bc95d0b5a2e3597e0'),  # #77 (45B)
        bytes.fromhex('9f901f00c5855120d68e48950774758cb87f44607cc8bea3769cad7755c86f20931e700e15e7732574001bb9ce'),  # #81 (45B)
        bytes.fromhex('b95d3f20e5a56e9f'),  # #83 (8B)
        bytes.fromhex('8f72fee12464aedf2971b76af88b8a734780bb9f8337415c89635288aa3790df6ce18ff1ea188cda8bffe44631'),  # #86 (45B)
        bytes.fromhex('9a9b140bce8e4736c0985e831162639aae6952766adea8b5608abb6143de79368508661803f1653362160dafd8'),  # #90 (45B)
        bytes.fromhex('b782756aafef2756a0f83ee3710203face0932160abec8d500eadb0123'),  # #94 (29B)
        bytes.fromhex('8982c8d712529dec1a428459cbb8b94074b388acb004726fb85263b99855a0ef5cd0bec2dbb923'),  # #97 (39B)
        bytes.fromhex('b697ddc2074789f80e56904ddfacad5460a79cb8a410667bac4677ad8c41b4fb48c4aad6cfad37'),  # #101 (39B)
        bytes.fromhex('a067e9f63373be8f7923e51486'),  # #102 (13B)
        bytes.fromhex('a7b9f3ec2969a5d4227abc61f38081784c8bb094883c4a57806a5b81a06d98d764e886fae3811b'),  # #106 (39B)
        bytes.fromhex('8678332ce9a96a1bedb573ae3c4f4eb783447f5b47f385984fa5944e6fa25718ab2749352c4ed4'),  # #110 (39B)
        bytes.fromhex('d20e42c27f241b'),  # #112 (7B)
        bytes.fromhex('a56a0817d29250a1'),  # #114 (8B)
        bytes.fromhex('998e7966a3e32253a5fd3be6740706ffcb0c37130fbbcdd005efde0425'),  # #116 (29B)
        bytes.fromhex('8ec12ed773057ab0'),  # #117 (8B)
        bytes.fromhex('bd42203ffaba6091'),  # #121 (8B)
        bytes.fromhex('a4a3e8f73272b2c3356dab76e497966f5b9ca7839f2b5d40977d4c96b67b8ec172fd93eff6940f'),  # #122 (39B)
        bytes.fromhex('afb0fbe42161a6d72179bf62f083827b4f88b3978b3f495483695882a26f9ad566e987fbe2801b'),  # #126 (39B)
        bytes.fromhex('be91dac5004086f701599f42d0a3a25b6fa893b7ab1f6974a34978a2824fbaf546c9a7dbc2a03b'),  # #130 (39B)
        bytes.fromhex('9b9ad1ce0b4b8eff0951974ad8abaa5367a09bbfa317617cab4170aa8a47b2fd4ec1afd3caa833'),  # #134 (39B)
        bytes.fromhex('ae6a0a15d090546593c90f9002'),  # #136 (13B)
        bytes.fromhex('b0897e61a4e41f6e98c006db493a3bc2f6310a2e3286f0ed38d2e33919'),  # #139 (29B)
        bytes.fromhex('a7b2455a9fdf2554a2fa3ce1730001f8cc0b301408bccad702e8d90323'),  # #143 (29B)
        bytes.fromhex('a36f0d12d7976e9f'),  # #146 (8B)
        bytes.fromhex('bf84736ca9e9116096ce08d5473435ccf83f04203c88fee336dced3717'),  # #148 (29B)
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
            with self._lock:
                self._peers[addr]['replay_idx'] = 0
                self._peers[addr]['s_seq'] = 0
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

        # Drive the verified Session-1 S->C sequence (#26..#148) with original
        # raw[0] header/checksum bytes intact so PS3 validates every frame.
        is_session_frame = (
            len(data) in (24, 27, 35, 29, 26)
            or (len(data) == 20 and self.decode_wire_packet(data)[2:4] == b'\x1f\xc5')
        )
        if is_session_frame:
            with self._lock:
                info = self._peers.setdefault(addr, {'first_seen': now, 'last_seen': now})
                idx = int(info.get('replay_idx', 0))
                if idx < len(self.REFERENCE_SESSION_S2C):
                    resp = self.REFERENCE_SESSION_S2C[idx]
                    info['replay_idx'] = idx + 1
                else:
                    # Keep session alive after #148 by cycling the last 4 frames
                    resp = self.REFERENCE_SESSION_S2C[-4 + (idx % 4)]
                    info['replay_idx'] = idx + 1
            send_fn(resp, addr)
            self.packets_out += 1
            self._log_packet('out', addr, resp, note=f'session_s2c_{idx}')
            logging.info(
                f'[GameRelay:3479] Session {len(data)}B -> S2C[{idx}] ({len(resp)}B) for {addr[0]}:{addr[1]}'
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
