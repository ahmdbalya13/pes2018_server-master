"""
Konami NCL (Network Client Layer) Frame Codec for PES 2018 (PS3) Gate Server (TCP 12000).

Pipeline documented & verified from live PS3 packets:
  Wire TCP Frame <-> Repeating XOR (5B 9F 2E 64) <-> 24B Header (flags, len, seq, 16B MD5)
                 <-> Blowfish-ECB (8B blocks) <-> Inner Header + MessagePack (msgid / rqid)
"""

import hashlib
import struct
import zlib
from typing import Any, Dict, List, Optional, Tuple

NCL_XOR_MASK = b'\x5b\x9f\x2e\x64'
NCL_HEADER_SIZE = 24
NCL_INNER_HEADER_SIZE = 9  # struct '>IIB': (body_len, uncompressed_len, is_zlib_compressed)
NCL_VALID_FLAGS = (0x0060, 0x0000, 0x0020, 0x0040)  # outer-header flag values seen from PS3


# ---------------------------------------------------------------------------
# 1. Wire XOR Layer (5B 9F 2E 64)
# ---------------------------------------------------------------------------

def ncl_xor(data: bytes, mask: bytes = NCL_XOR_MASK) -> bytes:
    """Apply repeating 4-byte Konami NCL wire XOR mask."""
    mlen = len(mask)
    return bytes(b ^ mask[i % mlen] for i, b in enumerate(data))


# ---------------------------------------------------------------------------
# 2. Pure-Python Standard & Little-Endian Blowfish (Schneier Specification)
# ---------------------------------------------------------------------------

def _arctan_inv(x: int, scale: int) -> int:
    """
    Compute arctan(1/x) * scale with integer arithmetic (Taylor series).

    Used by Machin's formula to derive the hex digits of pi for the Blowfish tables.

    Args:
        x: Denominator of the arctan argument (5 or 239 for Machin's formula).
        scale: Fixed-point scale factor (a power of 16).

    Returns:
        floor(arctan(1/x) * scale), accurate to a few units in the last place.
    """
    x2 = x * x
    term = scale // x
    total = term
    k = 1
    while term:
        term //= x2
        step = term // (2 * k + 1)
        if k & 1:
            total -= step
        else:
            total += step
        k += 1
    return total


def _generate_blowfish_pi_tables() -> Tuple[List[int], List[List[int]]]:
    """
    Generate the standard Blowfish initial P-array (18 words) and S-boxes (4 x 256 words).

    Schneier's tables are the fractional hex digits of pi, so they are computed here
    instead of being pasted as ~1000 literal constants.

    Returns:
        (p_init, s_init) where p_init is a list of 18 ints and s_init is 4 lists of 256 ints.
    """
    total_words = 18 + 4 * 256  # 1042 32-bit words = 4168 bytes = 8336 hex digits
    hex_digits = total_words * 8
    guard = 24
    scale = 16 ** (hex_digits + guard)
    pi_scaled = 4 * (4 * _arctan_inv(5, scale) - _arctan_inv(239, scale))
    frac = pi_scaled - 3 * scale
    hex_str = f"{frac:0{hex_digits + guard}x}"[:hex_digits]
    raw = bytes.fromhex(hex_str)
    words = list(struct.unpack(f'>{total_words}I', raw))
    p_init = words[:18]
    s_init = [words[18 + i * 256: 18 + (i + 1) * 256] for i in range(4)]
    return p_init, s_init


_BF_P_INIT, _BF_S_INIT = _generate_blowfish_pi_tables()


class BlowfishCipher:
    """
    Pure-Python Blowfish ECB implementation supporting both standard big-endian ('>II')
    and 32-bit word little-endian ('<II') block packing.

    PES 2018 PS3 uses big-endian with the static 56-byte key from NCL_CONFIG.
    """

    def __init__(self, key: bytes, endian: str = 'big'):
        """
        Run the Blowfish key schedule.

        Args:
            key: Raw key bytes, 1 to 72 bytes long.
            endian: 'big' ('>II', standard) or 'little' ('<II') block word order.

        Raises:
            ValueError: If the key is empty or longer than 72 bytes.
        """
        if not key or len(key) > 72:
            raise ValueError("Blowfish key must be between 1 and 72 bytes")
        self.endian = endian
        self._pack_fmt = '>II' if endian == 'big' else '<II'
        self.P = list(_BF_P_INIT)
        self.S = [list(box) for box in _BF_S_INIT]

        key_len = len(key)
        j = 0
        for i in range(18):
            word = 0
            for _ in range(4):
                word = ((word << 8) | key[j]) & 0xFFFFFFFF
                j = (j + 1) % key_len
            self.P[i] ^= word

        l_val, r_val = 0, 0
        for i in range(0, 18, 2):
            l_val, r_val = self._encrypt_lr(l_val, r_val)
            self.P[i] = l_val
            self.P[i + 1] = r_val

        for s_idx in range(4):
            box = self.S[s_idx]
            for i in range(0, 256, 2):
                l_val, r_val = self._encrypt_lr(l_val, r_val)
                box[i] = l_val
                box[i + 1] = r_val

    def _f(self, x: int) -> int:
        """Blowfish round function F: ((S0[a] + S1[b]) ^ S2[c]) + S3[d] mod 2^32."""
        s0, s1, s2, s3 = self.S
        h = (s0[(x >> 24) & 0xFF] + s1[(x >> 16) & 0xFF]) & 0xFFFFFFFF
        h ^= s2[(x >> 8) & 0xFF]
        return (h + s3[x & 0xFF]) & 0xFFFFFFFF

    def _encrypt_lr(self, l_val: int, r_val: int) -> Tuple[int, int]:
        """Encrypt one 64-bit block given as two 32-bit halves (16 Feistel rounds)."""
        p = self.P
        for i in range(16):
            l_val ^= p[i]
            r_val ^= self._f(l_val)
            l_val, r_val = r_val, l_val
        l_val, r_val = r_val, l_val
        r_val ^= p[16]
        l_val ^= p[17]
        return l_val, r_val

    def _decrypt_lr(self, l_val: int, r_val: int) -> Tuple[int, int]:
        """Decrypt one 64-bit block given as two 32-bit halves (P-array applied in reverse)."""
        p = self.P
        for i in range(17, 1, -1):
            l_val ^= p[i]
            r_val ^= self._f(l_val)
            l_val, r_val = r_val, l_val
        l_val, r_val = r_val, l_val
        r_val ^= p[1]
        l_val ^= p[0]
        return l_val, r_val

    def encrypt_ecb(self, data: bytes) -> bytes:
        """
        Encrypt data in ECB mode.

        Args:
            data: Plaintext; zero-padded to a multiple of 8 bytes if needed.

        Returns:
            Ciphertext with the same (padded) length.
        """
        if len(data) % 8 != 0:
            pad_len = 8 - (len(data) % 8)
            data = data + (b'\x00' * pad_len)
        out = bytearray(len(data))
        fmt = self._pack_fmt
        for off in range(0, len(data), 8):
            l_val, r_val = struct.unpack_from(fmt, data, off)
            l_val, r_val = self._encrypt_lr(l_val, r_val)
            struct.pack_into(fmt, out, off, l_val, r_val)
        return bytes(out)

    def decrypt_ecb(self, data: bytes) -> bytes:
        """
        Decrypt data in ECB mode.

        Args:
            data: Ciphertext whose length is a multiple of 8 bytes.

        Returns:
            Plaintext (any zero padding is kept).

        Raises:
            ValueError: If the length is not a multiple of 8.
        """
        if len(data) % 8 != 0:
            raise ValueError("Ciphertext length must be a multiple of 8 bytes")
        out = bytearray(len(data))
        fmt = self._pack_fmt
        for off in range(0, len(data), 8):
            l_val, r_val = struct.unpack_from(fmt, data, off)
            l_val, r_val = self._decrypt_lr(l_val, r_val)
            struct.pack_into(fmt, out, off, l_val, r_val)
        return bytes(out)


# ---------------------------------------------------------------------------
# 3. Minimal Pure-Python MessagePack Encoder / Decoder
# ---------------------------------------------------------------------------

class RawStr(str):
    """
    A MessagePack raw string that is not valid UTF-8, usually a nested PS3 struct.

    The PS3 sends nested structs (game_env, host_addr, npid, ...) as raw MessagePack blobs.
    The text value is the same lossy UTF-8 text as before (invalid bytes shown as U+FFFD),
    so logs, JSON output and comparisons do not change, but the original bytes are kept
    in .raw so the struct can still be read with decode_nested_map().
    """

    raw: bytes

    def __new__(cls, raw: bytes) -> 'RawStr':
        """Build the lossy text value and keep the original bytes."""
        obj = super().__new__(cls, raw.decode('utf-8', errors='replace'))
        obj.raw = bytes(raw)
        return obj


def _decode_raw(data: bytes) -> str:
    """Decode a MessagePack raw string: plain str if valid UTF-8, otherwise RawStr (keeps bytes)."""
    try:
        return data.decode('utf-8')
    except UnicodeDecodeError:
        return RawStr(data)


def decode_nested_map(value: Any) -> Optional[Dict[str, Any]]:
    """
    Read a nested PS3 struct that arrived as a raw MessagePack blob inside a request.

    Args:
        value: The request field: a dict (already decoded), a RawStr from the decoder, or bytes.

    Returns:
        The decoded map, or None when the value is not a MessagePack map.
    """
    if isinstance(value, dict):
        return value
    raw = getattr(value, 'raw', None)
    if raw is None and isinstance(value, (bytes, bytearray)):
        raw = bytes(value)
    if not raw:
        return None
    try:
        obj, _ = msgpack_decode_one(raw, 0)
    except (ValueError, IndexError, struct.error):
        return None
    return obj if isinstance(obj, dict) else None


def msgpack_decode_one(buf: bytes, pos: int = 0) -> Tuple[Any, int]:
    """
    Decode one MessagePack value.

    Supports the subset PES 2018 PS3 sends: nil/bool, fixint/int/uint 8-64,
    fixstr/str8/str16, bin8/bin16, fixarray/array16 and fixmap/map16.

    Args:
        buf: Buffer containing MessagePack data.
        pos: Offset of the value to decode.

    Returns:
        (value, next_pos) where next_pos is the offset right after the value.

    Raises:
        ValueError: On truncated data or an unsupported type tag.
    """
    if pos >= len(buf):
        raise ValueError("Unexpected end of MessagePack buffer")
    b = buf[pos]
    pos += 1

    # positive fixint
    if b <= 0x7F:
        return b, pos
    # fixmap
    if 0x80 <= b <= 0x8F:
        n = b & 0x0F
        m = {}
        for _ in range(n):
            k, pos = msgpack_decode_one(buf, pos)
            v, pos = msgpack_decode_one(buf, pos)
            m[k] = v
        return m, pos
    # fixarray
    if 0x90 <= b <= 0x9F:
        n = b & 0x0F
        arr = []
        for _ in range(n):
            v, pos = msgpack_decode_one(buf, pos)
            arr.append(v)
        return arr, pos
    # fixstr
    if 0xA0 <= b <= 0xBF:
        n = b & 0x1F
        if pos + n > len(buf):
            raise ValueError("Truncated fixstr")
        return _decode_raw(buf[pos:pos + n]), pos + n
    # negative fixint
    if b >= 0xE0:
        return b - 256, pos

    if b == 0xC0:
        return None, pos
    if b == 0xC2:
        return False, pos
    if b == 0xC3:
        return True, pos
    if b == 0xC4:  # bin 8
        n = buf[pos]
        pos += 1
        return buf[pos:pos + n], pos + n
    if b == 0xC5:  # bin 16
        n = struct.unpack_from('>H', buf, pos)[0]
        pos += 2
        return buf[pos:pos + n], pos + n
    if b == 0xCC:  # uint 8
        return buf[pos], pos + 1
    if b == 0xCD:  # uint 16
        return struct.unpack_from('>H', buf, pos)[0], pos + 2
    if b == 0xCE:  # uint 32
        return struct.unpack_from('>I', buf, pos)[0], pos + 4
    if b == 0xCF:  # uint 64
        return struct.unpack_from('>Q', buf, pos)[0], pos + 8
    if b == 0xD0:  # int 8
        return struct.unpack_from('>b', buf, pos)[0], pos + 1
    if b == 0xD1:  # int 16
        return struct.unpack_from('>h', buf, pos)[0], pos + 2
    if b == 0xD2:  # int 32
        return struct.unpack_from('>i', buf, pos)[0], pos + 4
    if b == 0xD3:  # int 64
        return struct.unpack_from('>q', buf, pos)[0], pos + 8
    if b == 0xD9:  # str 8
        n = buf[pos]
        pos += 1
        if pos + n > len(buf):
            raise ValueError("Truncated str8")
        return _decode_raw(buf[pos:pos + n]), pos + n
    if b == 0xDA:  # str 16
        n = struct.unpack_from('>H', buf, pos)[0]
        pos += 2
        if pos + n > len(buf):
            raise ValueError("Truncated str16")
        return _decode_raw(buf[pos:pos + n]), pos + n
    if b == 0xDC:  # array 16
        n = struct.unpack_from('>H', buf, pos)[0]
        pos += 2
        arr = []
        for _ in range(n):
            v, pos = msgpack_decode_one(buf, pos)
            arr.append(v)
        return arr, pos
    if b == 0xDE:  # map 16
        n = struct.unpack_from('>H', buf, pos)[0]
        pos += 2
        m = {}
        for _ in range(n):
            k, pos = msgpack_decode_one(buf, pos)
            v, pos = msgpack_decode_one(buf, pos)
            m[k] = v
        return m, pos

    raise ValueError(f"Unsupported MessagePack tag 0x{b:02x}")


def msgpack_encode(obj: Any) -> bytes:
    """
    Encode basic Python types to MessagePack in the old (v4 "raw") dialect the PS3 expects.

    str and bytes are both written as raw (0xA0..0xBF / 0xDA / 0xDB); str8 (0xD9) and
    bin (0xC4..0xC6) are never emitted because the PES 2018 EBOOT parser predates them.

    Args:
        obj: dict, list/tuple, str, bytes/bytearray, int, bool or None (nested freely).

    Returns:
        The encoded bytes.

    Raises:
        TypeError: For any other type.
    """
    if obj is None:
        return b'\xC0'
    if obj is False:
        return b'\xC2'
    if obj is True:
        return b'\xC3'
    if isinstance(obj, int):
        if 0 <= obj <= 0x7F:
            return bytes([obj])
        if -32 <= obj < 0:
            return bytes([obj & 0xFF])
        if 0 <= obj <= 0xFF:
            return b'\xCC' + bytes([obj])
        if 0 <= obj <= 0xFFFF:
            return b'\xCD' + struct.pack('>H', obj)
        if 0 <= obj <= 0xFFFFFFFF:
            return b'\xCE' + struct.pack('>I', obj)
        return b'\xD3' + struct.pack('>q', obj)
    if isinstance(obj, str):
        raw = obj.raw if isinstance(obj, RawStr) else obj.encode('utf-8')
        n = len(raw)
        if n <= 31:
            return bytes([0xA0 | n]) + raw
        if n <= 0xFFFF:
            return b'\xDA' + struct.pack('>H', n) + raw
        return b'\xDB' + struct.pack('>I', n) + raw
    if isinstance(obj, (bytes, bytearray)):
        # Konami PS3 EBOOT.ELF uses MessagePack v4 RAW (fixraw 0xA0..0xBF, raw16 0xDA, raw32 0xDB),
        # NOT MessagePack v5 BIN (0xC4/0xC5) or STR8 (0xD9).
        raw = bytes(obj)
        n = len(raw)
        if n <= 31:
            return bytes([0xA0 | n]) + raw
        if n <= 0xFFFF:
            return b'\xDA' + struct.pack('>H', n) + raw
        return b'\xDB' + struct.pack('>I', n) + raw
    if isinstance(obj, (list, tuple)):
        n = len(obj)
        head = bytes([0x90 | n]) if n <= 15 else (b'\xDC' + struct.pack('>H', n))
        return head + b''.join(msgpack_encode(x) for x in obj)
    if isinstance(obj, dict):
        n = len(obj)
        head = bytes([0x80 | n]) if n <= 15 else (b'\xDE' + struct.pack('>H', n))
        return head + b''.join(msgpack_encode(k) + msgpack_encode(v) for k, v in obj.items())
    raise TypeError(f"Unsupported type for MessagePack: {type(obj)}")


def _encode_ncl_nested_value(val: Any) -> Any:
    """
    Konami NCL C++ RPC deserializers in PES 2018 EBOOT.ELF (e.g. CMD_GET_SVRLIST @ 0x0159dd98,
    CMD_GET_URLLIST @ 0x015a2038, CMD_GET_LOBBYLIST @ 0x01546eac, CMD_REQWATCHL_ROOMLIST @ 0x015bc8d8)
    unpack every nested struct (both direct dict fields and dict elements inside lists)
    via msgpack_unpack(via.raw.ptr, via.raw.size). Therefore, every nested dict below the
    top-level RPC map must be serialized as a MessagePack bytes blob.
    """
    if isinstance(val, dict):
        packed_map = {k: _encode_ncl_nested_value(v) for k, v in val.items()}
        return msgpack_encode(packed_map)
    if isinstance(val, (list, tuple)):
        return [_encode_ncl_nested_value(item) for item in val]
    return val


def msgpack_encode_ncl_rpc(rpc_obj: Dict[str, Any]) -> bytes:
    """Encode a top-level Konami NCL RPC dict with all nested dicts serialized as raw MessagePack blobs."""
    transformed = {k: _encode_ncl_nested_value(v) for k, v in rpc_obj.items()}
    return msgpack_encode(transformed)


# ---------------------------------------------------------------------------
# 4. Konami NCL Frame Codec (Outer Header + MD5 + Blowfish + Inner Payload)
# ---------------------------------------------------------------------------

def verify_ncl_md5(wire_frame: bytes, unxored_frame: bytes) -> Tuple[bool, Optional[str]]:
    """
    Test known Konami NCL MD5 calculation modes against unxored_frame[8:24].
    Returns (is_valid, matched_mode_name).
    """
    expected = unxored_frame[8:24]
    candidates = {
        'header8_plus_cipher': unxored_frame[:8] + unxored_frame[24:],
        'zeroed_md5_full': unxored_frame[:8] + (b'\x00' * 16) + unxored_frame[24:],
        'cipher_only': unxored_frame[24:],
        'wire_header8_plus_cipher': wire_frame[:8] + wire_frame[24:],
    }
    for mode, buf in candidates.items():
        if hashlib.md5(buf).digest() == expected:
            return True, mode
    return False, None


def compute_ncl_md5(header8: bytes, ciphertext: bytes, mode: str = 'header8_plus_cipher') -> bytes:
    """
    Compute the 16-byte MD5 stored at outer-header offset 8..24.

    Args:
        header8: The first 8 unXORed header bytes (flags, payload_len, seq).
        ciphertext: The Blowfish-encrypted payload.
        mode: One of the modes tried by verify_ncl_md5; PES 2018 uses 'header8_plus_cipher'.

    Returns:
        The MD5 digest.
    """
    if mode == 'zeroed_md5_full':
        return hashlib.md5(header8 + (b'\x00' * 16) + ciphertext).digest()
    if mode == 'cipher_only':
        return hashlib.md5(ciphertext).digest()
    return hashlib.md5(header8 + ciphertext).digest()


def pack_ncl_inner_payload(mp_bytes: bytes, compress: bool = False) -> bytes:
    """
    Build the 9-byte Konami NCL inner header ('>IIB') + MessagePack payload:
      - uint32 BE: body_len (bytes that follow the header: the zlib stream when compressed)
      - uint32 BE: uncompressed_len (MessagePack length; equals body_len when not compressed)
      - uint8    : is_compressed (0 = raw MessagePack, 1 = zlib stream)

    Field order verified twice: the PS3 frame writer in EBOOT.ELF (va=0x012637f0..0x01263848)
    writes the compressed buffer's size first, then the original length, then the flag; and all
    206 compressed frames real PS3s sent on 2026-12-06 have body_len first (e.g. CMD_SEND_IPANDPORT_NTL
    227 / 360). The order used to be swapped, so the PS3 read past the end of every compressed
    reply, dropped it and waited for a timeout (CMD_GET_SERVER_ENV:ERR_CLIENT_TIMEOUT).
    """
    uncomp_len = len(mp_bytes)
    if compress:
        body = zlib.compress(mp_bytes)
        flag = 1
    else:
        body = mp_bytes
        flag = 0
    return struct.pack('>IIB', len(body), uncomp_len, flag) + body


def unpack_ncl_inner_payload(plaintext: bytes) -> Optional[Dict[str, Any]]:
    """
    Parse the canonical 9-byte Konami NCL inner header ('>IIB': body_len, uncompressed_len,
    is_compressed; see pack_ncl_inner_payload) at offset 0.
    Returns {'inner_offset': 9, 'uncompressed_len': ..., 'body_len': ..., 'compressed': ..., 'msgpack': obj}
    when valid, else None.
    """
    if len(plaintext) < NCL_INNER_HEADER_SIZE + 1:
        return None
    body_len, uncomp_len, comp_flag = struct.unpack_from('>IIB', plaintext, 0)
    if comp_flag not in (0, 1):
        return None
    if body_len <= 0 or NCL_INNER_HEADER_SIZE + body_len > len(plaintext):
        return None
    body = plaintext[NCL_INNER_HEADER_SIZE:NCL_INNER_HEADER_SIZE + body_len]
    try:
        raw_mp = zlib.decompress(body) if comp_flag == 1 else body
        if len(raw_mp) != uncomp_len:
            return None
        obj, _ = msgpack_decode_one(raw_mp, 0)
        if isinstance(obj, dict):
            return {
                'inner_offset': NCL_INNER_HEADER_SIZE,
                'uncompressed_len': uncomp_len,
                'body_len': body_len,
                'compressed': bool(comp_flag),
                'msgpack': obj,
            }
    except Exception:
        return None
    return None


def try_extract_inner_msgpack(plaintext: bytes) -> Optional[Tuple[int, Any]]:
    """
    Parse canonical 9-byte Konami NCL inner header first, then fall back to scanning
    candidate offsets (9, 0, 4, 8, 12, 16, 20, 24) or zlib streams for a MessagePack dict.
    Returns (offset, decoded_obj) if found, else None.
    """
    canonical = unpack_ncl_inner_payload(plaintext)
    if canonical is not None:
        return canonical['inner_offset'], canonical['msgpack']

    for offset in (9, 0, 4, 8, 12, 16, 20, 24):
        if offset >= len(plaintext):
            continue
        sub = plaintext[offset:]
        # Check zlib compressed stream (0x78 0x9C / 0x78 0x01 / 0x78 0xDA)
        if len(sub) >= 2 and sub[0] == 0x78 and sub[1] in (0x01, 0x9C, 0xDA):
            try:
                decomp = zlib.decompress(sub)
                obj, _ = msgpack_decode_one(decomp, 0)
                if isinstance(obj, dict):
                    return offset, obj
            except Exception:
                pass
        # Check direct MessagePack map (fixmap 0x81..0x8F or map16 0xDE)
        if sub[0] == 0xDE or (0x81 <= sub[0] <= 0x8F):
            try:
                obj, _ = msgpack_decode_one(sub, 0)
                if isinstance(obj, dict) and any(isinstance(k, str) and k.isprintable() for k in obj.keys()):
                    return offset, obj
            except Exception:
                pass
    return None


class NCLCodec:
    """
    Encode/decode complete Konami NCL wire frames (XOR + 24-byte header + MD5 + Blowfish + inner payload).
    """

    def __init__(self, blowfish_key: Optional[bytes] = None, endian: str = 'big', md5_mode: str = 'header8_plus_cipher'):
        """
        Args:
            blowfish_key: Static Blowfish key; None leaves payloads unencrypted (inspection only).
            endian: Blowfish block word order, 'big' for PES 2018 PS3.
            md5_mode: MD5 slice used when encoding frames (see compute_ncl_md5).
        """
        self.blowfish_key = blowfish_key
        self.endian = endian
        self.md5_mode = md5_mode
        self.cipher = BlowfishCipher(blowfish_key, endian=endian) if blowfish_key else None

    @staticmethod
    def is_ncl_wire_frame(data: bytes) -> bool:
        """
        Return True if data is exactly one complete NCL frame.

        Args:
            data: Raw bytes as received from TCP.
        """
        if len(data) < NCL_HEADER_SIZE:
            return False
        unx = ncl_xor(data[:8])
        flags, payload_len, _seq = struct.unpack('>HHI', unx)
        return flags in NCL_VALID_FLAGS and (NCL_HEADER_SIZE + payload_len == len(data))

    def decode_frame(self, wire_data: bytes) -> Dict[str, Any]:
        """
        Decode one wire frame into a diagnostic dict.

        Args:
            wire_data: One complete NCL frame as received from TCP (still XORed).

        Returns:
            Dict with header fields (flags_hex, payload_len, seq, header_md5_hex, md5_valid,
            md5_mode), ciphertext_hex, blocks_8b, and - when a key is set - decrypted_hex,
            inner_offset and msgpack (the decoded RPC map, or None if it did not parse).

        Raises:
            ValueError: If the frame is shorter than the 24-byte header.
        """
        if len(wire_data) < NCL_HEADER_SIZE:
            raise ValueError(f"Frame too short ({len(wire_data)}B < 24B)")

        unxored = ncl_xor(wire_data)
        flags, payload_len, seq = struct.unpack('>HHI', unxored[:8])
        header_md5 = unxored[8:24]
        ciphertext = unxored[24:24 + payload_len]
        md5_ok, detected_md5_mode = verify_ncl_md5(wire_data, unxored)

        blocks_8b = [ciphertext[i:i + 8].hex() for i in range(0, len(ciphertext), 8)]
        result: Dict[str, Any] = {
            'flags_hex': f"0x{flags:04x}",
            'payload_len': payload_len,
            'seq': seq,
            'header_md5_hex': header_md5.hex(),
            'md5_valid': md5_ok,
            'md5_mode': detected_md5_mode,
            'ciphertext_hex': ciphertext.hex(),
            'blocks_8b': blocks_8b,
            'decrypted_hex': None,
            'inner_offset': None,
            'msgpack': None,
        }

        if self.cipher and len(ciphertext) > 0 and len(ciphertext) % 8 == 0:
            pt = self.cipher.decrypt_ecb(ciphertext)
            result['decrypted_hex'] = pt.hex()
            found = try_extract_inner_msgpack(pt)
            if found:
                result['inner_offset'], result['msgpack'] = found

        return result

    def encode_frame(self, inner_payload: bytes, seq: int = 1, flags: int = 0x0060) -> bytes:
        """
        Wrap an inner payload into a complete wire frame.

        Args:
            inner_payload: 9-byte inner header + MessagePack body (see pack_ncl_inner_payload).
            seq: Sequence number for the outer header (replies echo the request seq).
            flags: Outer-header flags.

        Returns:
            Wire bytes ready to send (encrypted, MD5-signed and XORed).
        """
        if self.cipher:
            ciphertext = self.cipher.encrypt_ecb(inner_payload)
        else:
            pad = (8 - (len(inner_payload) % 8)) % 8
            ciphertext = inner_payload + (b'\x00' * pad)

        header8 = struct.pack('>HHI', flags, len(ciphertext), seq)
        md5_bytes = compute_ncl_md5(header8, ciphertext, mode=self.md5_mode)
        unxored = header8 + md5_bytes + ciphertext
        return ncl_xor(unxored)

    def encode_rpc_frame(
        self,
        rpc_obj: Dict[str, Any],
        seq: int = 1,
        flags: int = 0x0060,
        compress: Optional[bool] = None,
    ) -> bytes:
        """
        Serialize an RPC dict into a complete wire frame.

        Nested dicts become raw MessagePack blobs (see msgpack_encode_ncl_rpc). Bodies over
        800 bytes are zlib-compressed (matching the community server for 2-player
        CMD_REQWATCHL_ROOMPLAYERLIST_NTL -> ~608B and in-room CMD_GET_SERVER_ENV -> ~296B),
        except the GATE bootstrap replies, which the PS3 expects uncompressed.

        Args:
            rpc_obj: Top-level RPC map (must contain 'msgid').
            seq: Outer-header sequence number.
            flags: Outer-header flags.
            compress: Force compression on/off; None applies the rule above.

        Returns:
            Wire bytes ready to send.
        """
        mp_bytes = msgpack_encode_ncl_rpc(rpc_obj)
        if compress is None:
            msgid = rpc_obj.get('msgid', '')
            use_compress = (
                len(mp_bytes) > 800
                and msgid not in ('CMD_GET_SVRLIST', 'CMD_GET_URLLIST', 'CMD_GET_TRIAL_URLLIST')
            )
        else:
            use_compress = bool(compress)
        inner_payload = pack_ncl_inner_payload(mp_bytes, compress=use_compress)
        return self.encode_frame(inner_payload, seq=seq, flags=flags)
