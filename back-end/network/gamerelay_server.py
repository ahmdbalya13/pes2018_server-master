import json
import logging
import os
import struct
import threading
import time
import zlib
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Deque, Dict, List, Optional, Set, Tuple

# Hardcoded inner RC4 key verified in /EBOOT.ELF at 0x02335514..0x02335523
INNER_KX_KEY = bytes.fromhex('a977d392db0e55b99d1641c2d4f82739')
OUTER_KX_KEY = b'PESSERVERKEY2018'
CBC_IV = 0xEA
SERVER_NODE_ID = 1

RETRANSMIT_INTERVAL_SECONDS = 0.20
CHANNEL_ACK_HEARTBEAT_SECONDS = 0.5
TICK_INTERVAL_SECONDS = 0.05
MAX_CHUNK_BYTES_PER_PACKET = 1000
MAX_RELIABLE_ITEM_LEN = 255
DIAG_LOG_LIMIT_PER_SESSION = 60
CH09_DIAG_LOG_LIMIT_PER_SESSION = 8

# Verified channel routing rules from /EBOOT.ELF (Sesi 5 & Sesi 6)
CONTROL_LINKUP_CHANNEL = 0x00
CONTROL_NEGOTIATOR_CHANNEL = 0x01
CONTROL_TOPOLOGY_CHANNEL = 0x05

UNICAST_2B_CHANNELS = frozenset({0x0E})
BROADCAST_2B_CHANNELS = frozenset({0x07, 0x08, 0x0A, 0x0C, 0x0F})
BROADCAST_RAW_CHANNELS = frozenset({0x09})
SINK_ONLY_CHANNELS = frozenset({0x06, 0x0B, 0x0D})

SendFn = Callable[[bytes, Tuple[str, int]], None]
OutgoingItem = Tuple[SendFn, Tuple[str, int], bytes, str]


def rc4_keystream(key: bytes, length: int) -> bytes:
    """Standard RC4 keystream generator."""
    if not key or length <= 0:
        return b''
    state = list(range(256))
    j = 0
    klen = len(key)
    for i in range(256):
        j = (j + state[i] + key[i % klen]) & 0xFF
        state[i], state[j] = state[j], state[i]
    out = bytearray(length)
    i = 0
    j = 0
    for idx in range(length):
        i = (i + 1) & 0xFF
        j = (j + state[i]) & 0xFF
        state[i], state[j] = state[j], state[i]
        out[idx] = state[(state[i] + state[j]) & 0xFF]
    return bytes(out)


def rc4_xor(data: bytes, key: bytes) -> bytes:
    """Standard RC4 encryption/decryption."""
    ks = rc4_keystream(key, len(data))
    return bytes(b ^ k for b, k in zip(data, ks))


def rc4_cbc_encrypt(plaintext: bytes, key: bytes, iv: int = CBC_IV) -> bytes:
    """
    GameRelay outer cipher (FUN_021a2e04):
      c[i] = p[i] ^ ks[i] ^ prev
      prev = c[i]
    """
    ks = rc4_keystream(key, len(plaintext))
    out = bytearray(len(plaintext))
    prev = iv & 0xFF
    for i, p in enumerate(plaintext):
        c = p ^ ks[i] ^ prev
        out[i] = c
        prev = c
    return bytes(out)


def rc4_cbc_decrypt(ciphertext: bytes, key: bytes, iv: int = CBC_IV) -> bytes:
    """
    GameRelay outer decipher (FUN_021a2ba4):
      p[i] = c[i] ^ ks[i] ^ prev
      prev = c[i]
    """
    ks = rc4_keystream(key, len(ciphertext))
    out = bytearray(len(ciphertext))
    prev = iv & 0xFF
    for i, c in enumerate(ciphertext):
        out[i] = c ^ ks[i] ^ prev
        prev = c
    return bytes(out)


def checksum16_ones_complement(buf: bytes) -> int:
    """16-bit big-endian one's-complement checksum (FUN_0219a18c / FUN_0219aaf8)."""
    total = 0
    length = len(buf)
    for i in range(0, length, 2):
        hi = buf[i]
        lo = buf[i + 1] if (i + 1) < length else 0
        total += (hi << 8) | lo
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return (~total) & 0xFFFF


def generate_session_key() -> bytes:
    """Generate a 256-byte SessionKey in range 0x00..0xFE (matches FUN_017f1904)."""
    return bytes(b % 255 for b in os.urandom(256))


def encode_key_exchange_259b(
    session_key_256: bytes,
    outer_key: bytes = OUTER_KX_KEY,
    rand6: Optional[int] = None,
) -> bytes:
    """Build a 259-byte Server->Client KeyExchange packet."""
    if len(session_key_256) != 256:
        raise ValueError(f'session_key_256 must be 256 bytes, got {len(session_key_256)}')
    enc_inner = rc4_xor(session_key_256, INNER_KX_KEY)
    r6 = (rand6 if rand6 is not None else os.urandom(1)[0]) & 0x3F
    flags = 0x80 | r6
    cs = checksum16_ones_complement(bytes([flags, 0, 0]) + enc_inner)
    pt = bytes([flags, (cs >> 8) & 0xFF, cs & 0xFF]) + enc_inner
    return rc4_cbc_encrypt(pt, outer_key, CBC_IV)


def decode_key_exchange_259b(
    raw: bytes,
    outer_key: bytes = OUTER_KX_KEY,
) -> Optional[bytes]:
    """Decode and verify a 259-byte KeyExchange packet, returning the 256B SessionKey."""
    if len(raw) != 259:
        return None
    pt = rc4_cbc_decrypt(raw, outer_key, CBC_IV)
    flags = pt[0]
    if (flags & 0x80) == 0 or (flags & 0x40) != 0:
        return None
    expected_cs = (pt[1] << 8) | pt[2]
    calc_cs = checksum16_ones_complement(bytes([flags, 0, 0]) + pt[3:])
    if expected_cs != calc_cs:
        return None
    return rc4_xor(pt[3:], INNER_KX_KEY)


def decode_state4_packet(raw: bytes, session_key_256: bytes) -> Optional[Tuple[int, bytes]]:
    """
    Decrypt and verify a State 4 GameRelay packet (FUN_021a2ba4 + FUN_0219a18c).
    Rejects packets with flags & 0x80 or invalid checksum / corrupt zlib stream.
    """
    if len(raw) < 4:
        return None
    pt = rc4_cbc_decrypt(raw, session_key_256, CBC_IV)
    flags = pt[0]
    if flags & 0x80:
        return None
    if flags & 0x40:
        try:
            unpacked = zlib.decompress(pt[1:])
        except zlib.error:
            return None
        if len(unpacked) < 2:
            return None
        expected_cs = (unpacked[0] << 8) | unpacked[1]
        body = unpacked[2:]
        calc_cs = checksum16_ones_complement(bytes([flags & ~0x40, 0, 0]) + body)
    else:
        expected_cs = (pt[1] << 8) | pt[2]
        body = pt[3:]
        calc_cs = checksum16_ones_complement(bytes([flags, 0, 0]) + body)
    if expected_cs != calc_cs:
        return None
    return flags, body


def encode_state4_packet(
    body: bytes,
    session_key_256: bytes,
    compress: bool = False,
    rand6: Optional[int] = None,
) -> bytes:
    """
    Frame and encrypt a State 4 GameRelay packet (FUN_0219aaf8 + FUN_021a2e04).
    Defaults to RAW (flags & 0x40 == 0) to guarantee strict compatibility with FUN_0219a18c.
    """
    base_flags = (rand6 if rand6 is not None else os.urandom(1)[0]) & 0x3F
    cs = checksum16_ones_complement(bytes([base_flags, 0, 0]) + body)
    cs_bytes = bytes([(cs >> 8) & 0xFF, cs & 0xFF])
    if compress:
        comp = zlib.compress(cs_bytes + body, level=9)
        if len(comp) + 1 < len(body) + 3:
            pt = bytes([base_flags | 0x40]) + comp
            return rc4_cbc_encrypt(pt, session_key_256, CBC_IV)
    pt = bytes([base_flags]) + cs_bytes + body
    return rc4_cbc_encrypt(pt, session_key_256, CBC_IV)


def parse_transport_body(
    body: bytes,
) -> Optional[Tuple[int, int, Optional[Tuple[int, int]], bytes]]:
    """Parse State 4 transport header: pkt_seq(u32), flags2(u8), optional pong(u32+u8)."""
    if len(body) < 5:
        return None
    pkt_seq, flags2 = struct.unpack('!IB', body[:5])
    if flags2 & 0x40:
        if len(body) < 10:
            return None
        pong = struct.unpack('!IB', body[5:10])
        rest = body[10:]
    else:
        pong = None
        rest = body[5:]
    return pkt_seq, flags2, pong, rest


def encode_transport_body(
    pkt_seq: int,
    chunks_bytes: bytes = b'',
    ping_req: bool = False,
    pong_seq: Optional[int] = None,
    pong_flag: int = 0,
) -> bytes:
    """Build State 4 transport header + concatenated channel chunks."""
    flags2 = (0x80 if ping_req else 0) | (0x40 if pong_seq is not None else 0)
    hdr = struct.pack('!IB', pkt_seq & 0xFFFFFFFF, flags2)
    if pong_seq is not None:
        hdr += struct.pack('!IB', pong_seq & 0xFFFFFFFF, pong_flag & 0xFF)
    return hdr + chunks_bytes


def parse_channel_chunks_ex(buf: bytes) -> Tuple[List[Dict[str, Any]], int]:
    """
    Parse concatenated ProtocolChannel chunks (0x017f968c, 0x017facc4, 0x017f8648, 0x017f910c).
    Returns (chunks, consumed_bytes) so callers can detect trailing or malformed bytes.
    Each entry dict contains: ch, ack_seq, reliable [(seq, bytes)], unrel0 [bytes], unrel1 [bytes].
    """
    chunks: List[Dict[str, Any]] = []
    pos = 0
    total = len(buf)
    while pos + 6 <= total:
        b0 = buf[pos]
        b1 = buf[pos + 1]
        ch = (b0 >> 4) & 0x0F
        if ((b1 >> 4) & 0x0F) != ch:
            break
        ch_flags = b1 & 0x0F
        ack_seq = struct.unpack('!I', buf[pos + 2 : pos + 6])[0]
        pos += 6

        reliable_items: List[Tuple[int, bytes]] = []
        if ch_flags & 0x02:
            if pos >= total:
                break
            seg_count = buf[pos] + 1
            pos += 1
            bad = False
            for _ in range(seg_count):
                if pos + 6 > total:
                    bad = True
                    break
                start_seq, seg_len_m1 = struct.unpack('!IH', buf[pos : pos + 6])
                pos += 6
                seg_len = seg_len_m1 + 1
                if pos + seg_len > total:
                    bad = True
                    break
                seg = buf[pos : pos + seg_len]
                pos += seg_len
                soff = 0
                cur_seq = start_seq
                while soff < seg_len:
                    ilen = seg[soff]
                    if ilen == 0 or soff + 1 + ilen > seg_len:
                        bad = True
                        break
                    reliable_items.append((cur_seq, seg[soff + 1 : soff + 1 + ilen]))
                    cur_seq = (cur_seq + 1) & 0xFFFFFFFF
                    soff += 1 + ilen
                if bad:
                    break
            if bad:
                break

        unrel0: List[bytes] = []
        unrel1: List[bytes] = []
        if ch_flags & 0x01:
            if pos >= total:
                break
            flags_u = buf[pos]
            pos += 1
            bad = False
            if flags_u & 0x80:
                if pos >= total:
                    break
                cnt = buf[pos] + 1
                pos += 1
                for _ in range(cnt):
                    if pos + 2 > total:
                        bad = True
                        break
                    mlen = struct.unpack('!H', buf[pos : pos + 2])[0] + 1
                    pos += 2
                    if pos + mlen > total:
                        bad = True
                        break
                    unrel0.append(buf[pos : pos + mlen])
                    pos += mlen
                if bad:
                    break
            if flags_u & 0x40:
                if pos >= total:
                    break
                cnt = buf[pos] + 1
                pos += 1
                for _ in range(cnt):
                    if pos + 2 > total:
                        bad = True
                        break
                    mlen = struct.unpack('!H', buf[pos : pos + 2])[0] + 1
                    pos += 2
                    if pos + mlen > total:
                        bad = True
                        break
                    unrel1.append(buf[pos : pos + mlen])
                    pos += mlen
                if bad:
                    break

        chunks.append({
            'ch': ch,
            'ack_seq': ack_seq,
            'reliable': reliable_items,
            'unrel0': unrel0,
            'unrel1': unrel1,
        })
    return chunks, pos


def parse_channel_chunks(buf: bytes) -> List[Dict[str, Any]]:
    """
    Parse concatenated ProtocolChannel chunks (0x017f968c, 0x017facc4, 0x017f8648, 0x017f910c).
    Each entry dict contains: ch, ack_seq, reliable [(seq, bytes)], unrel0 [bytes], unrel1 [bytes].
    """
    return parse_channel_chunks_ex(buf)[0]


def encode_channel_chunk(
    ch: int,
    ack_seq: int,
    reliable_segments: Optional[List[Tuple[int, List[bytes]]]] = None,
    unrel0: Optional[List[bytes]] = None,
    unrel1: Optional[List[bytes]] = None,
) -> bytes:
    """Encode a single ProtocolChannel chunk (supports ACK-only, bit 1 reliable, bit 0 unrel0/unrel1)."""
    has_rel = bool(reliable_segments)
    has_unrel = bool(unrel0) or bool(unrel1)
    ch_flags = (0x02 if has_rel else 0) | (0x01 if has_unrel else 0)
    ch_hi = (ch << 4) & 0xF0
    out = bytearray([ch_hi, ch_hi | ch_flags])
    out.extend(struct.pack('!I', ack_seq & 0xFFFFFFFF))

    if has_rel and reliable_segments is not None:
        if len(reliable_segments) > 256:
            raise ValueError('Too many reliable segments in a single chunk')
        out.append(len(reliable_segments) - 1)
        for start_seq, items in reliable_segments:
            seg = bytearray()
            for item in items:
                if not (1 <= len(item) <= MAX_RELIABLE_ITEM_LEN):
                    raise ValueError(f'Reliable item length must be 1..255, got {len(item)}')
                seg.append(len(item))
                seg.extend(item)
            out.extend(struct.pack('!IH', start_seq & 0xFFFFFFFF, len(seg) - 1))
            out.extend(seg)

    if has_unrel:
        flags_u = (0x80 if unrel0 else 0) | (0x40 if unrel1 else 0)
        out.append(flags_u)
        if unrel0:
            if len(unrel0) > 256:
                raise ValueError('Too many unrel0 items in a single chunk')
            out.append(len(unrel0) - 1)
            for msg in unrel0:
                if len(msg) < 1:
                    raise ValueError('Unreliable item must be non-empty')
                out.extend(struct.pack('!H', len(msg) - 1))
                out.extend(msg)
        if unrel1:
            if len(unrel1) > 256:
                raise ValueError('Too many unrel1 items in a single chunk')
            out.append(len(unrel1) - 1)
            for msg in unrel1:
                if len(msg) < 1:
                    raise ValueError('Unreliable item must be non-empty')
                out.extend(struct.pack('!H', len(msg) - 1))
                out.extend(msg)

    return bytes(out)


def _seq_before(a: int, b: int) -> bool:
    """Modular 32-bit strict less-than: True if seq a is strictly before seq b."""
    diff = (b - a) & 0xFFFFFFFF
    return 0 < diff < 0x80000000


def _seq_at_or_after(a: int, b: int) -> bool:
    """Modular 32-bit >=: True if seq a is at or after seq b."""
    diff = (a - b) & 0xFFFFFFFF
    return diff < 0x80000000


@dataclass
class _ChannelState:
    rx_next_seq: int = 0
    rx_ooo: Dict[int, bytes] = field(default_factory=dict)
    tx_next_seq: int = 0
    tx_unacked: Dict[int, Tuple[bytes, float]] = field(default_factory=dict)
    ack_dirty: bool = False
    last_s2c_chunk_at: float = 0.0


@dataclass
class _ClientSession:
    addr: Tuple[str, int]
    session_key: bytes
    node_id: int
    room_id: Optional[int]
    first_seen: float
    last_seen: float
    server_node_id: int = SERVER_NODE_ID
    tx_pkt_seq: int = 0
    pending_pongs: Deque[int] = field(default_factory=deque)
    opened_channels: Set[int] = field(default_factory=lambda: {0, 1})
    channels: Dict[int, _ChannelState] = field(
        default_factory=lambda: {0: _ChannelState(), 1: _ChannelState()}
    )
    link_syn_received: bool = False
    last_topology_payload: Optional[bytes] = None
    ch05_closed: bool = False
    pending_before_open: Dict[int, Deque[bytes]] = field(default_factory=dict)
    diag_logs: int = 0
    ch09_diag_logs: int = 0
    send_fn: Optional[SendFn] = None


class GameRelayHandler:
    """
    Dynamic per-client UDP 3479 GameRelay handler multiplexed alongside STUN.

    Implements the verified PES 2018 PS3 NTL GameRelay protocol:
      - Dynamic 259-byte KeyExchange (inner RC4 + outer RC4+CBC) with unique
        256-byte SessionKey per client endpoint.
      - State 4 RC4+CBC framing (RAW + ZLIB decode with checksum validation;
        RAW encode S->C).
      - Transport Ping/Pong (0x80/0x40), ProtocolChannel reliable (bit 1) &
        unreliable (bit 0: type 0 FIFO / type 1) chunking, and periodic
        retransmission tick.
      - Dynamic Ch 0x05 per-recipient node topology synced per Team Play room.
      - Full channel routing rules for 0x06..0x0f (Lobby, Voice, & Match 11v11).
    """

    PEER_TTL_SECONDS = 30.0
    INNER_KX_KEY = INNER_KX_KEY
    OUTER_KX_KEY = OUTER_KX_KEY
    CBC_IV = CBC_IV
    SERVER_NODE_ID = SERVER_NODE_ID
    RETRANSMIT_INTERVAL_SECONDS = RETRANSMIT_INTERVAL_SECONDS
    TICK_INTERVAL_SECONDS = TICK_INTERVAL_SECONDS

    # Verified 259-byte Server->Client KeyExchange response from
    # teamplay_komunitas.pcap (pkt #19 of komunitas_3479.pcap, Session 1).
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

    def __init__(
        self,
        log_dir: Optional[str] = None,
        session_key: bytes = OUTER_KX_KEY,
        teamplay_room_lookup: Optional[Callable[[str], Optional[int]]] = None,
        guest_lookup: Optional[Callable[[str], bool]] = None,
        enable_tick_thread: bool = True,
    ):
        self.log_dir = log_dir
        self.session_key = session_key
        self.teamplay_room_lookup = teamplay_room_lookup
        self.guest_lookup = guest_lookup
        self._enable_tick_thread = enable_tick_thread
        self._lock = threading.Lock()
        self._peers: Dict[Tuple[str, int], Dict[str, Any]] = {}
        self._sessions: Dict[Tuple[str, int], _ClientSession] = {}
        self._next_node_id: int = 2
        self.packets_in = 0
        self.packets_out = 0
        self.handshakes = 0
        self.relayed_packets = 0
        self._log_path: Optional[str] = None
        if log_dir:
            os.makedirs(log_dir, exist_ok=True)
            self._log_path = os.path.join(log_dir, 'gamerelay_3479_packets.jsonl')
        self._stop_event = threading.Event()
        self._tick_thread: Optional[threading.Thread] = None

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
          - 7B UDP payload from PS3 (observed in teamplay_komunitas.pcap #428)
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

    def _lookup_room_id(self, ip: str) -> Optional[int]:
        if self.teamplay_room_lookup is None:
            return None
        try:
            rid = self.teamplay_room_lookup(ip)
            return rid if rid is not None else None
        except Exception as exc:
            logging.debug('[GameRelay:3479] Team Play room lookup failed: %s', exc)
            return None

    def _has_local_guest(self, ip: str) -> bool:
        if self.guest_lookup is None:
            return False
        try:
            return bool(self.guest_lookup(ip))
        except Exception as exc:
            logging.debug('[GameRelay:3479] Guest lookup failed: %s', exc)
            return False

    def _allocate_node_id_unlocked(
        self,
        room_id: Optional[int],
        avoid_node_id: Optional[int] = None,
    ) -> int:
        used_global = {self.SERVER_NODE_ID} | {s.node_id for s in self._sessions.values()}
        if room_id is not None:
            used_room = {self.SERVER_NODE_ID} | {
                s.node_id for s in self._sessions.values() if s.room_id == room_id
            }
        else:
            used_room = used_global
        start = self._next_node_id if 2 <= self._next_node_id <= 31 else 2
        candidates = [2 + ((start - 2 + offset) % 30) for offset in range(30)]
        chosen: Optional[int] = None
        for pool, avoid in (
            (used_global, avoid_node_id),
            (used_global, None),
            (used_room, avoid_node_id),
            (used_room, None),
        ):
            for candidate in candidates:
                if candidate not in pool and (avoid is None or candidate != avoid):
                    chosen = candidate
                    break
            if chosen is not None:
                break
        if chosen is None:
            chosen = 31
        self._next_node_id = 2 + ((chosen - 2 + 1) % 30)
        return chosen

    def _ensure_tick_thread(self) -> None:
        if not self._enable_tick_thread or self._stop_event.is_set():
            return
        with self._lock:
            if self._tick_thread is None or not self._tick_thread.is_alive():
                self._tick_thread = threading.Thread(target=self._tick_loop, daemon=True)
                self._tick_thread.start()

    def _tick_loop(self) -> None:
        while not self._stop_event.wait(self.TICK_INTERVAL_SECONDS):
            try:
                self.tick()
            except Exception as exc:
                logging.debug('[GameRelay:3479] Tick error: %s', exc)

    def stop(self) -> None:
        """Stop the internal periodic retransmission/cleanup thread."""
        self._stop_event.set()
        t = self._tick_thread
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=1.0)

    def get_active_peers(self, exclude: Optional[Tuple[str, int]] = None) -> list:
        now = time.time()
        with self._lock:
            return [
                addr for addr, info in self._peers.items()
                if (now - info['last_seen']) <= self.PEER_TTL_SECONDS and addr != exclude
            ]

    def _log_diag_unlocked(
        self,
        sess: _ClientSession,
        level: int,
        msg: str,
        *args: Any,
    ) -> None:
        if sess.diag_logs < DIAG_LOG_LIMIT_PER_SESSION:
            sess.diag_logs += 1
            logging.log(level, msg, *args)

    def _enqueue_reliable_unlocked(self, sess: _ClientSession, ch: int, item: bytes) -> None:
        ch_state = sess.channels.setdefault(ch, _ChannelState())
        seq = ch_state.tx_next_seq
        ch_state.tx_next_seq = (seq + 1) & 0xFFFFFFFF
        ch_state.tx_unacked[seq] = (item, 0.0)

    def _build_topology_item_unlocked(self, sess: _ClientSession) -> bytes:
        entries = [0x00 | (sess.server_node_id & 0x1F), 0xC0 | (sess.node_id & 0x1F)]
        if sess.room_id is not None:
            others = sorted(
                (
                    other for other in self._sessions.values()
                    if (
                        other is not sess
                        and other.room_id == sess.room_id
                        and CONTROL_TOPOLOGY_CHANNEL in other.opened_channels
                    )
                ),
                key=lambda s: s.node_id,
            )
            for other in others:
                entries.append(0x80 | (other.node_id & 0x1F))
        return bytes(entries)

    def _refresh_session_topology_unlocked(
        self,
        member: _ClientSession,
        now: float,
        outgoing: List[OutgoingItem],
        flush_targets: Optional[Set[Tuple[str, int]]] = None,
    ) -> None:
        if CONTROL_TOPOLOGY_CHANNEL not in member.opened_channels:
            return
        topo = self._build_topology_item_unlocked(member)
        if member.last_topology_payload != topo:
            member.last_topology_payload = topo
            self._enqueue_reliable_unlocked(member, CONTROL_TOPOLOGY_CHANNEL, topo)
            logging.info(
                '[GameRelay:3479] Topology update -> %s:%s (node=%s, room=%s): %s',
                member.addr[0], member.addr[1], member.node_id, member.room_id, topo.hex(),
            )
            if flush_targets is not None:
                flush_targets.add(member.addr)
            elif member.send_fn is not None:
                self._flush_session_unlocked(member, now, outgoing, include_retransmits=False)

    def _sync_room_topology_unlocked(
        self,
        room_id: Optional[int],
        now: float,
        outgoing: List[OutgoingItem],
        flush_targets: Optional[Set[Tuple[str, int]]] = None,
    ) -> None:
        if room_id is None:
            return
        for member in list(self._sessions.values()):
            if member.room_id != room_id:
                continue
            self._refresh_session_topology_unlocked(member, now, outgoing, flush_targets=flush_targets)

    def _prune_stale_unlocked(self, now: float) -> Set[int]:
        dirty_rooms: Set[int] = set()
        stale_addrs = [
            addr for addr, info in self._peers.items()
            if (now - info['last_seen']) > self.PEER_TTL_SECONDS
        ]
        for addr in stale_addrs:
            self._peers.pop(addr, None)
        stale_sess_addrs = [
            addr for addr, sess in self._sessions.items()
            if (now - sess.last_seen) > self.PEER_TTL_SECONDS
        ]
        for addr in stale_sess_addrs:
            removed = self._sessions.pop(addr, None)
            if removed is not None and removed.room_id is not None:
                dirty_rooms.add(removed.room_id)
        return dirty_rooms

    def _group_contiguous_segments(
        self, items_by_seq: List[Tuple[int, bytes]]
    ) -> List[Tuple[int, List[bytes]]]:
        """Group sorted (seq, bytes) tuples into contiguous reliable segments."""
        segments: List[Tuple[int, List[bytes]]] = []
        for seq, item in items_by_seq:
            if not segments:
                segments.append((seq, [item]))
                continue
            seg_start, seg_items = segments[-1]
            expected_next = (seg_start + len(seg_items)) & 0xFFFFFFFF
            if seq == expected_next:
                seg_items.append(item)
            else:
                segments.append((seq, [item]))
        return segments

    def _flush_session_unlocked(
        self,
        sess: _ClientSession,
        now: float,
        outgoing: List[OutgoingItem],
        include_retransmits: bool = False,
    ) -> None:
        if sess.send_fn is None:
            return
        send_fn = sess.send_fn

        # Gather per-channel chunks to emit
        chunks_to_pack: List[bytes] = []
        sent_rel_keys: List[Tuple[int, int]] = []

        for ch in sorted(sess.channels.keys()):
            ch_state = sess.channels[ch]
            pending_items: List[Tuple[int, bytes]] = []
            for seq, (item, last_sent) in sorted(ch_state.tx_unacked.items()):
                if last_sent == 0.0 or (
                    include_retransmits and (now - last_sent) >= self.RETRANSMIT_INTERVAL_SECONDS
                ):
                    pending_items.append((seq, item))

            if not pending_items and not ch_state.ack_dirty:
                continue

            if not pending_items:
                chunks_to_pack.append(encode_channel_chunk(ch, ch_state.rx_next_seq))
                ch_state.ack_dirty = False
                ch_state.last_s2c_chunk_at = now
                continue

            # Split reliable items into chunks staying within MAX_CHUNK_BYTES_PER_PACKET
            batch: List[Tuple[int, bytes]] = []
            batch_bytes = 7
            for seq, item in pending_items:
                item_cost = 1 + len(item) + (6 if not batch else 0)
                if batch and (batch_bytes + item_cost) > MAX_CHUNK_BYTES_PER_PACKET:
                    segs = self._group_contiguous_segments(batch)
                    chunks_to_pack.append(
                        encode_channel_chunk(ch, ch_state.rx_next_seq, reliable_segments=segs)
                    )
                    batch = [(seq, item)]
                    batch_bytes = 7 + 6 + 1 + len(item)
                else:
                    batch.append((seq, item))
                    batch_bytes += item_cost
                sent_rel_keys.append((ch, seq))
            if batch:
                segs = self._group_contiguous_segments(batch)
                chunks_to_pack.append(
                    encode_channel_chunk(ch, ch_state.rx_next_seq, reliable_segments=segs)
                )
            ch_state.ack_dirty = False
            ch_state.last_s2c_chunk_at = now

        # Pack chunks into one or more UDP packets
        if chunks_to_pack:
            cur = bytearray()
            for chunk in chunks_to_pack:
                if cur and (len(cur) + len(chunk)) > MAX_CHUNK_BYTES_PER_PACKET:
                    pong_seq = sess.pending_pongs.popleft() if sess.pending_pongs else None
                    body = encode_transport_body(sess.tx_pkt_seq, bytes(cur), pong_seq=pong_seq)
                    sess.tx_pkt_seq = (sess.tx_pkt_seq + 1) & 0xFFFFFFFF
                    pkt = encode_state4_packet(body, sess.session_key, compress=False)
                    outgoing.append((send_fn, sess.addr, pkt, 'state4_chunks'))
                    cur = bytearray()
                cur.extend(chunk)
            if cur:
                pong_seq = sess.pending_pongs.popleft() if sess.pending_pongs else None
                body = encode_transport_body(sess.tx_pkt_seq, bytes(cur), pong_seq=pong_seq)
                sess.tx_pkt_seq = (sess.tx_pkt_seq + 1) & 0xFFFFFFFF
                pkt = encode_state4_packet(body, sess.session_key, compress=False)
                outgoing.append((send_fn, sess.addr, pkt, 'state4_chunks'))

        # Drain any remaining standalone Pongs
        while sess.pending_pongs:
            pong_seq = sess.pending_pongs.popleft()
            body = encode_transport_body(sess.tx_pkt_seq, b'', pong_seq=pong_seq)
            sess.tx_pkt_seq = (sess.tx_pkt_seq + 1) & 0xFFFFFFFF
            pkt = encode_state4_packet(body, sess.session_key, compress=False)
            outgoing.append((send_fn, sess.addr, pkt, 'state4_pong'))

        for ch, seq in sent_rel_keys:
            ch_state = sess.channels.get(ch)
            if ch_state is not None and seq in ch_state.tx_unacked:
                item, _ = ch_state.tx_unacked[seq]
                ch_state.tx_unacked[seq] = (item, now)

    def _emit_unreliable_unlocked(
        self,
        target: _ClientSession,
        ch: int,
        delivery: str,
        payload: bytes,
        now: float,
        outgoing: List[OutgoingItem],
    ) -> None:
        if target.send_fn is None:
            return
        ch_state = target.channels.setdefault(ch, _ChannelState())
        unrel0 = [payload] if delivery == 'unrel0' else None
        unrel1 = [payload] if delivery == 'unrel1' else None
        chunk = encode_channel_chunk(ch, ch_state.rx_next_seq, unrel0=unrel0, unrel1=unrel1)
        ch_state.ack_dirty = False
        ch_state.last_s2c_chunk_at = now
        pong_seq = target.pending_pongs.popleft() if target.pending_pongs else None
        body = encode_transport_body(target.tx_pkt_seq, chunk, pong_seq=pong_seq)
        target.tx_pkt_seq = (target.tx_pkt_seq + 1) & 0xFFFFFFFF
        pkt = encode_state4_packet(body, target.session_key, compress=False)
        outgoing.append((target.send_fn, target.addr, pkt, f'relay_{delivery}_ch{ch:02x}'))

    def _forward_to_target_unlocked(
        self,
        target: _ClientSession,
        ch: int,
        delivery: str,
        payload: bytes,
        now: float,
        outgoing: List[OutgoingItem],
        flush_targets: Set[Tuple[str, int]],
    ) -> None:
        if delivery == 'reliable' and len(payload) <= MAX_RELIABLE_ITEM_LEN:
            self._enqueue_reliable_unlocked(target, ch, payload)
            flush_targets.add(target.addr)
        elif delivery == 'reliable':
            # Oversized reliable payload (>255B item limit): emit via unrel0
            self._emit_unreliable_unlocked(target, ch, 'unrel0', payload, now, outgoing)
        else:
            self._emit_unreliable_unlocked(target, ch, delivery, payload, now, outgoing)
        self.relayed_packets += 1

    def _handle_control_or_data_unlocked(
        self,
        sess: _ClientSession,
        ch: int,
        item: bytes,
        delivery: str,
        now: float,
        rooms_to_sync: Set[int],
        flush_targets: Set[Tuple[str, int]],
        outgoing: List[OutgoingItem],
    ) -> None:
        # Ch 0x00: NTL LinkUp
        if ch == CONTROL_LINKUP_CHANNEL:
            if item == b'\x80' and not sess.link_syn_received:
                sess.link_syn_received = True
                self._enqueue_reliable_unlocked(sess, CONTROL_LINKUP_CHANNEL, b'\x90')
            elif item == b'\x08':
                # LinkUp keepalive ping (bit 4) -> reply keepalive pong (bit 5) per 0x017e7860..0x017e787c
                self._enqueue_reliable_unlocked(sess, CONTROL_LINKUP_CHANNEL, b'\x04')
            elif item != b'\x10':
                self._log_diag_unlocked(
                    sess, logging.INFO,
                    '[GameRelay:3479] LinkUp ch=0x00 %s from %s:%s (node=%s, len=%d, hex=%s)',
                    delivery, sess.addr[0], sess.addr[1], sess.node_id, len(item), item[:32].hex(),
                )
            return

        # Ch 0x01: NTL Negotiator
        if ch == CONTROL_NEGOTIATOR_CHANNEL:
            if len(item) < 2:
                self._log_diag_unlocked(
                    sess, logging.INFO,
                    '[GameRelay:3479] Negotiator unknown ch=0x01 from %s:%s (node=%s, hex=%s)',
                    sess.addr[0], sess.addr[1], sess.node_id, item[:32].hex(),
                )
                return
            cmd, target_ch = item[0], item[1]
            if cmd == 0x80:  # OPEN
                if (
                    target_ch not in sess.opened_channels
                    and target_ch not in (CONTROL_LINKUP_CHANNEL, CONTROL_NEGOTIATOR_CHANNEL)
                ):
                    sess.channels[target_ch] = _ChannelState()
                sess.opened_channels.add(target_ch)
                ch_state = sess.channels.setdefault(target_ch, _ChannelState())
                ch_state.last_s2c_chunk_at = 0.0
                self._enqueue_reliable_unlocked(
                    sess, CONTROL_NEGOTIATOR_CHANNEL, bytes([0x90, target_ch])
                )
                logging.info(
                    '[GameRelay:3479] OPEN ch=0x%02x from %s:%s (node=%s, room=%s)',
                    target_ch, sess.addr[0], sess.addr[1], sess.node_id, sess.room_id,
                )
                if target_ch == CONTROL_TOPOLOGY_CHANNEL:
                    sess.ch05_closed = False
                    if self.teamplay_room_lookup is not None:
                        rid = self._lookup_room_id(sess.addr[0])
                        if rid != sess.room_id:
                            old_rid = sess.room_id
                            sess.room_id = rid
                            peer_info = self._peers.get(sess.addr)
                            if peer_info is not None:
                                peer_info['room_id'] = rid
                            logging.info(
                                '[GameRelay:3479] Room update for %s:%s (node=%s): %s -> %s',
                                sess.addr[0], sess.addr[1], sess.node_id, old_rid, rid,
                            )
                            if old_rid is not None:
                                rooms_to_sync.add(old_rid)
                    self._refresh_session_topology_unlocked(
                        sess, now, outgoing, flush_targets=flush_targets
                    )
                    if sess.room_id is not None:
                        rooms_to_sync.add(sess.room_id)
                buffered = sess.pending_before_open.pop(target_ch, None)
                if buffered:
                    for payload in buffered:
                        self._forward_to_target_unlocked(
                            sess, target_ch, 'reliable', payload, now, outgoing, flush_targets
                        )
                    logging.info(
                        '[GameRelay:3479] Flushed %d buffered reliable item(s) on ch=0x%02x to %s:%s (node=%s)',
                        len(buffered), target_ch, sess.addr[0], sess.addr[1], sess.node_id,
                    )
            elif cmd == 0x40:  # CLOSE (ACK-only, no reply message per PCAP #1769..#1826)
                sess.opened_channels.discard(target_ch)
                sess.pending_before_open.pop(target_ch, None)
                if target_ch not in (CONTROL_LINKUP_CHANNEL, CONTROL_NEGOTIATOR_CHANNEL):
                    sess.channels.pop(target_ch, None)
                else:
                    closed_state = sess.channels.get(target_ch)
                    if closed_state is not None:
                        closed_state.last_s2c_chunk_at = 0.0
                logging.info(
                    '[GameRelay:3479] CLOSE ch=0x%02x from %s:%s (node=%s, room=%s)',
                    target_ch, sess.addr[0], sess.addr[1], sess.node_id, sess.room_id,
                )
                if target_ch == CONTROL_TOPOLOGY_CHANNEL:
                    sess.ch05_closed = True
                    sess.last_topology_payload = None
                    if sess.room_id is not None:
                        rooms_to_sync.add(sess.room_id)
            else:
                self._log_diag_unlocked(
                    sess, logging.INFO,
                    '[GameRelay:3479] Negotiator unknown ch=0x01 from %s:%s (node=%s, hex=%s)',
                    sess.addr[0], sess.addr[1], sess.node_id, item[:32].hex(),
                )
            return

        # Ch 0x05: Server-authoritative topology channel
        if ch == CONTROL_TOPOLOGY_CHANNEL:
            self._log_diag_unlocked(
                sess, logging.INFO,
                '[GameRelay:3479] C->S ch=0x05 %s from %s:%s (node=%s, len=%d, hex=%s)',
                delivery, sess.addr[0], sess.addr[1], sess.node_id, len(item), item[:32].hex(),
            )
            return

        # Ch 0x06, 0x0b, 0x0d: Server-Direct sink-only channels (NEVER forward)
        if ch in SINK_ONLY_CHANNELS:
            self._log_diag_unlocked(
                sess, logging.INFO,
                '[GameRelay:3479] Sink ch=0x%02x %s from %s:%s (node=%s, len=%d, hex=%s)',
                ch, delivery, sess.addr[0], sess.addr[1], sess.node_id, len(item), item[:32].hex(),
            )
            return

        # Data forwarding requires a valid Team Play room_id
        if sess.room_id is None:
            self._log_diag_unlocked(
                sess, logging.INFO,
                '[GameRelay:3479] Drop ch=0x%02x %s from %s:%s (node=%s, room=None, len=%d, hex=%s)',
                ch, delivery, sess.addr[0], sess.addr[1], sess.node_id, len(item), item[:32].hex(),
            )
            return

        # Ch 0x0e: Peer-relayed unicast (mode=1)
        if ch in UNICAST_2B_CHANNELS:
            if len(item) < 2:
                self._log_diag_unlocked(
                    sess, logging.INFO,
                    '[GameRelay:3479] Short unicast ch=0x%02x %s from %s:%s (node=%s, len=%d, hex=%s)',
                    ch, delivery, sess.addr[0], sess.addr[1], sess.node_id, len(item), item[:32].hex(),
                )
                return
            hdr = (item[0] << 8) | item[1]
            if (hdr & 0x8000) == 0:
                self._log_diag_unlocked(
                    sess, logging.INFO,
                    '[GameRelay:3479] Unicast ch=0x%02x no-dst hdr=0x%04x %s from %s:%s (node=%s, len=%d, hex=%s)',
                    ch, hdr, delivery, sess.addr[0], sess.addr[1], sess.node_id, len(item), item[:32].hex(),
                )
                return
            dst_node_id = (hdr >> 9) & 0x1F
            body = item[2:]
            out_hdr = 0x4000 | ((sess.node_id & 0x1F) << 4)
            out_payload = bytes([(out_hdr >> 8) & 0xFF, out_hdr & 0xFF]) + body
            matched = False
            for target in self._sessions.values():
                if (
                    target is not sess
                    and target.room_id == sess.room_id
                    and target.node_id == dst_node_id
                ):
                    matched = True
                    if ch in target.opened_channels:
                        self._forward_to_target_unlocked(
                            target, ch, delivery, out_payload, now, outgoing, flush_targets
                        )
                        logging.info(
                            '[GameRelay:3479] Relay ch=0x%02x %s %s(node=%s)->%s(node=%s) room=%s len=%s',
                            ch, delivery, sess.addr[0], sess.node_id,
                            target.addr[0], target.node_id, sess.room_id, len(out_payload),
                        )
                    elif delivery == 'reliable':
                        target.pending_before_open.setdefault(ch, deque(maxlen=64)).append(out_payload)
                        logging.info(
                            '[GameRelay:3479] Buffered reliable ch=0x%02x %s(node=%s)->%s(node=%s) room=%s len=%s (awaiting OPEN)',
                            ch, sess.addr[0], sess.node_id,
                            target.addr[0], target.node_id, sess.room_id, len(out_payload),
                        )
                    break
            if not matched:
                room_nodes = sorted(
                    s.node_id for s in self._sessions.values() if s.room_id == sess.room_id
                )
                self._log_diag_unlocked(
                    sess, logging.INFO,
                    '[GameRelay:3479] Unmatched unicast ch=0x%02x %s from %s:%s (node=%s->dst=%s, room=%s, nodes=%s, len=%d, hex=%s)',
                    ch, delivery, sess.addr[0], sess.addr[1], sess.node_id, dst_node_id,
                    sess.room_id, room_nodes, len(item), item[:32].hex(),
                )
            return

        # Ch 0x07, 0x08, 0x0a, 0x0c, 0x0f: Broadcast with 2B src header (mode=2/3)
        if ch in BROADCAST_2B_CHANNELS:
            out_hdr = 0x4000 | ((sess.node_id & 0x1F) << 4)
            out_payload = bytes([(out_hdr >> 8) & 0xFF, out_hdr & 0xFF]) + item
            matched = 0
            for target in self._sessions.values():
                if target is not sess and target.room_id == sess.room_id:
                    matched += 1
                    if ch in target.opened_channels:
                        self._forward_to_target_unlocked(
                            target, ch, delivery, out_payload, now, outgoing, flush_targets
                        )
                        if ch in (0x0A, 0x0C, 0x0F):
                            logging.info(
                                '[GameRelay:3479] Relay ch=0x%02x %s %s(node=%s)->%s(node=%s) room=%s len=%s',
                                ch, delivery, sess.addr[0], sess.node_id,
                                target.addr[0], target.node_id, sess.room_id, len(out_payload),
                            )
                    elif delivery == 'reliable':
                        target.pending_before_open.setdefault(ch, deque(maxlen=64)).append(out_payload)
                        logging.info(
                            '[GameRelay:3479] Buffered reliable ch=0x%02x %s(node=%s)->%s(node=%s) room=%s len=%s (awaiting OPEN)',
                            ch, sess.addr[0], sess.node_id,
                            target.addr[0], target.node_id, sess.room_id, len(out_payload),
                        )
            if matched == 0:
                self._log_diag_unlocked(
                    sess, logging.INFO,
                    '[GameRelay:3479] Unmatched bcast ch=0x%02x %s from %s:%s (node=%s, room=%s, len=%d, hex=%s)',
                    ch, delivery, sess.addr[0], sess.addr[1], sess.node_id,
                    sess.room_id, len(item), item[:32].hex(),
                )
            return

        # Ch 0x09: Match 60Hz commands (mode=0)
        # MUST echo back to sender as well as peers (0x00d0dbcc, 0x01902fc4, 0x0190357c,
        # 0x01903a84, 0x01903d94: self slot uses state=2 and local loopback=0).
        # For 1-player-per-PS3 (extra_flag=0 at 0x018ffb78 -> *(Ch9Mgr+0x3c)=0 at 0x00d0d918),
        # C->S sends raw command bytes with NO 1B header (0x00d0c5bc..0x00d0c5d0, 0x00d0c090),
        # including 1-byte commands 0xFB (0x01904b28) and 0xDF (0x01904cac).
        # S->C Ch9_Recv (0x00d0cb20, 0x00d0ccbc -> 0x00d14114..0x00d14160) ALWAYS requires
        # a 1-byte header: (src_node_id << 3) | (extra_byte >> 5), routing extra_byte=0
        # to slot 0 of src_node_id (0x01903cf0).
        if ch in BROADCAST_RAW_CHANNELS:
            if not item:
                return
            # For >1 local player (guest active, extra_flag > 0 per 0x00d14348..0x00d14374),
            # C->S already prepends 1B header: (self_node_id << 3) | (extra_slot & 0x07).
            # Preserve extra_slot instead of double-prepending.
            if (
                self._has_local_guest(sess.addr[0])
                and len(item) >= 2
                and ((item[0] >> 3) & 0x1F) == (sess.node_id & 0x1F)
            ):
                extra_slot = item[0] & 0x07
                out_item = bytes([((sess.node_id & 0x1F) << 3) | extra_slot]) + item[1:]
            else:
                out_item = bytes([(sess.node_id & 0x1F) << 3]) + item
            for target in self._sessions.values():
                if target.room_id == sess.room_id:
                    if ch in target.opened_channels:
                        self._forward_to_target_unlocked(
                            target, ch, delivery, out_item, now, outgoing, flush_targets
                        )
                        if sess.ch09_diag_logs < CH09_DIAG_LOG_LIMIT_PER_SESSION:
                            sess.ch09_diag_logs += 1
                            logging.info(
                                '[GameRelay:3479] Relay ch=0x%02x %s %s(node=%s)->%s(node=%s) room=%s len=%s hex=%s',
                                ch, delivery, sess.addr[0], sess.node_id,
                                target.addr[0], target.node_id, sess.room_id, len(out_item), out_item[:16].hex(),
                            )
                        else:
                            logging.debug(
                                '[GameRelay:3479] Relay ch=0x%02x %s %s(node=%s)->%s(node=%s) room=%s len=%s',
                                ch, delivery, sess.addr[0], sess.node_id,
                                target.addr[0], target.node_id, sess.room_id, len(out_item),
                            )
                    elif delivery == 'reliable':
                        target.pending_before_open.setdefault(ch, deque(maxlen=64)).append(out_item)
                        logging.info(
                            '[GameRelay:3479] Buffered reliable ch=0x%02x %s(node=%s)->%s(node=%s) room=%s len=%s (awaiting OPEN)',
                            ch, sess.addr[0], sess.node_id,
                            target.addr[0], target.node_id, sess.room_id, len(out_item),
                        )
            return

        self._log_diag_unlocked(
            sess, logging.WARNING,
            '[GameRelay:3479] Unknown ch=0x%02x %s from %s:%s (node=%s, len=%d, hex=%s)',
            ch, delivery, sess.addr[0], sess.addr[1], sess.node_id, len(item), item[:32].hex(),
        )

    def _send_outgoing(self, outgoing: List[OutgoingItem]) -> None:
        for send_fn, dst, payload, note in outgoing:
            try:
                send_fn(payload, dst)
                self.packets_out += 1
                self._log_packet('out', dst, payload, note=note)
            except Exception as exc:
                logging.debug('[GameRelay:3479] Send to %s failed: %s', dst, exc)

    def tick(self, now: Optional[float] = None) -> None:
        """
        Periodic maintenance tick:
          1. Remove expired sessions and refresh Ch 0x05 topology for remaining room peers.
          2. Re-check room_id lookup for active sessions whose room was initially None.
          3. Retransmit un-ACKed reliable chunks and flush pending Pongs/ACKs.
        """
        ts = time.time() if now is None else now
        outgoing: List[OutgoingItem] = []
        with self._lock:
            dirty_rooms = self._prune_stale_unlocked(ts)
            flush_targets: Set[Tuple[str, int]] = set()
            if self.teamplay_room_lookup is not None:
                for sess in list(self._sessions.values()):
                    new_rid = self._lookup_room_id(sess.addr[0])
                    if new_rid != sess.room_id:
                        old_rid = sess.room_id
                        sess.room_id = new_rid
                        peer_info = self._peers.get(sess.addr)
                        if peer_info is not None:
                            peer_info['room_id'] = new_rid
                        logging.info(
                            '[GameRelay:3479] Room update for %s:%s (node=%s): %s -> %s',
                            sess.addr[0], sess.addr[1], sess.node_id, old_rid, new_rid,
                        )
                        if old_rid is not None:
                            dirty_rooms.add(old_rid)
                        if new_rid is not None:
                            dirty_rooms.add(new_rid)
                        elif CONTROL_TOPOLOGY_CHANNEL in sess.opened_channels:
                            self._refresh_session_topology_unlocked(
                                sess, ts, outgoing, flush_targets=flush_targets
                            )
            for rid in dirty_rooms:
                self._sync_room_topology_unlocked(rid, ts, outgoing, flush_targets=flush_targets)
            for sess in list(self._sessions.values()):
                self._flush_session_unlocked(sess, ts, outgoing, include_retransmits=True)
        self._send_outgoing(outgoing)

    def handle_packet(
        self,
        data: bytes,
        addr: Tuple[str, int],
        send_fn: SendFn,
    ) -> bool:
        """
        Handle a non-STUN UDP packet arriving on port 3479.
        Returns True if handled.
        """
        now = time.time()
        self.packets_in += 1
        self._log_packet('in', addr, data)

        if self.is_handshake_probe(data):
            outgoing: List[OutgoingItem] = []
            with self._lock:
                dirty_rooms = self._prune_stale_unlocked(now)
                old_sess = self._sessions.pop(addr, None)
                if old_sess is not None and old_sess.room_id is not None:
                    dirty_rooms.add(old_sess.room_id)
                retired_addrs = [
                    other_addr for other_addr, other_sess in self._sessions.items()
                    if other_addr[0] == addr[0] and other_addr != addr and other_sess.ch05_closed
                ]
                for retired_addr in retired_addrs:
                    retired = self._sessions.pop(retired_addr, None)
                    self._peers.pop(retired_addr, None)
                    if retired is not None and retired.room_id is not None:
                        dirty_rooms.add(retired.room_id)
                room_id = self._lookup_room_id(addr[0])
                node_id = self._allocate_node_id_unlocked(
                    room_id,
                    avoid_node_id=(old_sess.node_id if old_sess is not None else None),
                )
                skey = generate_session_key()
                sess = _ClientSession(
                    addr=addr,
                    session_key=skey,
                    node_id=node_id,
                    room_id=room_id,
                    first_seen=now,
                    last_seen=now,
                    send_fn=send_fn,
                )
                self._sessions[addr] = sess
                self._peers[addr] = {
                    'first_seen': now,
                    'last_seen': now,
                    'nonce': data[:7].hex(),
                    'node_id': node_id,
                    'room_id': room_id,
                }
                resp = encode_key_exchange_259b(skey, outer_key=self.session_key)
                self.handshakes += 1
                outgoing.append((send_fn, addr, resp, 'handshake_259b'))
                flush_targets: Set[Tuple[str, int]] = set()
                for rid in dirty_rooms:
                    self._sync_room_topology_unlocked(
                        rid, now, outgoing, flush_targets=flush_targets
                    )
                for target_addr in flush_targets:
                    target = self._sessions.get(target_addr)
                    if target is not None:
                        self._flush_session_unlocked(target, now, outgoing, include_retransmits=False)

            self._send_outgoing(outgoing)
            self._ensure_tick_thread()
            logging.info(
                f'[GameRelay:3479] Handshake {len(data)}B -> {len(resp)}B for {addr[0]}:{addr[1]} '
                f'(node_id={node_id}, room={room_id}, nonce={data[:7].hex()})'
            )
            return True

        outgoing = []
        with self._lock:
            sess = self._sessions.get(addr)
            if sess is None:
                logging.info(
                    f'[GameRelay:3479] Ignored {len(data)}B packet from unknown peer {addr[0]}:{addr[1]}'
                )
                return True

            sess.last_seen = now
            sess.send_fn = send_fn
            peer_info = self._peers.setdefault(addr, {'first_seen': now})
            peer_info['last_seen'] = now

            rooms_to_sync: Set[int] = set()
            flush_targets: Set[Tuple[str, int]] = {addr}

            if self.teamplay_room_lookup is not None:
                new_rid = self._lookup_room_id(addr[0])
                if new_rid != sess.room_id:
                    old_rid = sess.room_id
                    sess.room_id = new_rid
                    peer_info['room_id'] = new_rid
                    logging.info(
                        '[GameRelay:3479] Room update for %s:%s (node=%s): %s -> %s',
                        sess.addr[0], sess.addr[1], sess.node_id, old_rid, new_rid,
                    )
                    if old_rid is not None:
                        rooms_to_sync.add(old_rid)
                    if new_rid is not None:
                        rooms_to_sync.add(new_rid)
                    elif CONTROL_TOPOLOGY_CHANNEL in sess.opened_channels:
                        self._refresh_session_topology_unlocked(
                            sess, now, outgoing, flush_targets=flush_targets
                        )

            decoded = decode_state4_packet(data, sess.session_key)
            if decoded is None:
                self._log_diag_unlocked(
                    sess, logging.WARNING,
                    '[GameRelay:3479] Decode FAIL %s:%s (node=%s, len=%d, raw=%s)',
                    addr[0], addr[1], sess.node_id, len(data), data[:32].hex(),
                )
                return True

            _flags, body = decoded
            transport = parse_transport_body(body)
            if transport is None:
                self._log_diag_unlocked(
                    sess, logging.WARNING,
                    '[GameRelay:3479] Transport parse FAIL %s:%s (node=%s, len=%d, body=%s)',
                    addr[0], addr[1], sess.node_id, len(body), body[:32].hex(),
                )
                return True

            pkt_seq, flags2, _pong, chunks_raw = transport
            if flags2 & 0x80:
                sess.pending_pongs.append(pkt_seq)

            chunks, consumed = parse_channel_chunks_ex(chunks_raw)
            if consumed != len(chunks_raw):
                self._log_diag_unlocked(
                    sess, logging.WARNING,
                    '[GameRelay:3479] Chunk trailing/parse STOP %s:%s (node=%s, consumed=%d/%d, raw=%s)',
                    addr[0], addr[1], sess.node_id, consumed, len(chunks_raw), chunks_raw[:64].hex(),
                )
            for chunk in chunks:
                ch = chunk['ch']
                client_ack = chunk['ack_seq']
                ch_state = sess.channels.setdefault(ch, _ChannelState())

                # Prune acknowledged reliable transmissions
                acked_seqs = [
                    seq for seq in ch_state.tx_unacked
                    if _seq_before(seq, client_ack)
                ]
                for seq in acked_seqs:
                    ch_state.tx_unacked.pop(seq, None)

                # Prime/refresh S->C chunk header on opened non-LinkUp/Negotiator channels
                # so ProtocolChannel sets has_received_peer_ack (+0x220 = 1) per 0x017d5d24..0x017d5d3c.
                if (
                    ch in sess.opened_channels
                    and ch not in (CONTROL_LINKUP_CHANNEL, CONTROL_NEGOTIATOR_CHANNEL)
                    and (
                        ch_state.last_s2c_chunk_at == 0.0
                        or (now - ch_state.last_s2c_chunk_at) >= CHANNEL_ACK_HEARTBEAT_SECONDS
                    )
                ):
                    ch_state.ack_dirty = True

                # Buffer and drain reliable items in order
                reliable_items = chunk['reliable']
                if reliable_items:
                    ch_state.ack_dirty = True
                    for seq, item in reliable_items:
                        if _seq_before(seq, ch_state.rx_next_seq):
                            self._log_diag_unlocked(
                                sess, logging.INFO,
                                '[GameRelay:3479] Dup reliable ch=0x%02x seq=%d < rx_next=%d from %s:%s (node=%s, len=%d, hex=%s)',
                                ch, seq, ch_state.rx_next_seq,
                                addr[0], addr[1], sess.node_id, len(item), item[:32].hex(),
                            )
                        elif _seq_at_or_after(seq, ch_state.rx_next_seq):
                            if seq != ch_state.rx_next_seq:
                                self._log_diag_unlocked(
                                    sess, logging.INFO,
                                    '[GameRelay:3479] OOO reliable ch=0x%02x seq=%d (expected %d) from %s:%s (node=%s, len=%d, hex=%s)',
                                    ch, seq, ch_state.rx_next_seq,
                                    addr[0], addr[1], sess.node_id, len(item), item[:32].hex(),
                                )
                            ch_state.rx_ooo.setdefault(seq, item)
                    while ch_state.rx_next_seq in ch_state.rx_ooo:
                        item = ch_state.rx_ooo.pop(ch_state.rx_next_seq)
                        ch_state.rx_next_seq = (ch_state.rx_next_seq + 1) & 0xFFFFFFFF
                        self._handle_control_or_data_unlocked(
                            sess, ch, item, 'reliable', now, rooms_to_sync, flush_targets, outgoing
                        )

                # Dispatch unreliable items immediately (preserving type 0 / type 1)
                for item in chunk['unrel0']:
                    self._handle_control_or_data_unlocked(
                        sess, ch, item, 'unrel0', now, rooms_to_sync, flush_targets, outgoing
                    )
                for item in chunk['unrel1']:
                    self._handle_control_or_data_unlocked(
                        sess, ch, item, 'unrel1', now, rooms_to_sync, flush_targets, outgoing
                    )

            for rid in rooms_to_sync:
                self._sync_room_topology_unlocked(rid, now, outgoing, flush_targets=flush_targets)

            for target_addr in flush_targets:
                target = self._sessions.get(target_addr)
                if target is not None:
                    self._flush_session_unlocked(target, now, outgoing, include_retransmits=False)

        self._send_outgoing(outgoing)
        return True
