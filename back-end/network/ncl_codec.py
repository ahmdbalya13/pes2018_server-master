"""
Konami NCL (Network Client Layer) Frame Codec for PES 2018 (PS3) Gate Server (TCP 12000).

Pipeline documented & verified from live PS3 packets:
  Wire TCP Frame <-> Repeating XOR (5B 9F 2E 64) <-> 24B Header (flags, len, seq, 16B MD5)
                 <-> Blowfish-ECB (8B blocks) <-> Inner Header + MessagePack (msgid / rqid)
"""

import hashlib
import struct
import zlib
from typing import Any, Dict, List, Optional, Tuple, Union

NCL_XOR_MASK = b'\x5b\x9f\x2e\x64'
NCL_HEADER_SIZE = 24
NCL_INNER_HEADER_SIZE = 9  # struct '>IIB': (body_len, uncompressed_len, is_zlib_compressed)
NCL_MAX_FRAME_PAYLOAD_LEN = 1040  # PS3 EBOOT.ELF rejects >1040B at va=0x01262CD0 & 0x0125C06C (-202)
NCL_MAX_SINGLE_INNER_LEN = 1024   # Keeps 9B inner header + body padded to 8B <= 1040B
NCL_MAX_COMPOUND_CHUNK = 980      # Keeps 13B COMPOUND START header + chunk padded to 8B <= 1040B
NCL_COMPOUND_START_FLAGS = (0x0020, 0x0070, 0x1070)
NCL_COMPOUND_MID_FLAGS = (0x0021, 0x0071, 0x1071)
NCL_COMPOUND_END_FLAGS = (0x0022, 0x0072, 0x1072)
NCL_VALID_FLAGS = (
    0x0000, 0x0010, 0x0040, 0x0060, 0x1060,
    *NCL_COMPOUND_START_FLAGS,
    *NCL_COMPOUND_MID_FLAGS,
    *NCL_COMPOUND_END_FLAGS,
)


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
    """Generate exact initial P-array (18) and S-boxes (4x256) from fractional hex digits of pi."""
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
    """

    def __init__(self, key: bytes, endian: str = 'big'):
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
        s0, s1, s2, s3 = self.S
        h = (s0[(x >> 24) & 0xFF] + s1[(x >> 16) & 0xFF]) & 0xFFFFFFFF
        h ^= s2[(x >> 8) & 0xFF]
        return (h + s3[x & 0xFF]) & 0xFFFFFFFF

    def _encrypt_lr(self, l_val: int, r_val: int) -> Tuple[int, int]:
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

def _try_decode_nested_map_blob(buf: bytes, pos: int) -> Optional[Tuple[Dict[str, Any], int]]:
    """Decode a Konami MessagePack v4 RAW/BIN blob whose payload is a nested MessagePack map."""
    if pos >= len(buf):
        return None
    b = buf[pos]
    if 0xA0 <= b <= 0xBF:
        raw_len = b & 0x1F
        hdr = 1
    elif b in (0xC4, 0xD9) and pos + 2 <= len(buf):
        raw_len = buf[pos + 1]
        hdr = 2
    elif b in (0xC5, 0xDA) and pos + 3 <= len(buf):
        raw_len = struct.unpack_from('>H', buf, pos + 1)[0]
        hdr = 3
    else:
        return None

    start = pos + hdr
    end = start + raw_len
    if raw_len <= 0 or end > len(buf):
        return None

    first = buf[start]
    if not ((0x80 <= first <= 0x8F) or first == 0xDE):
        return None

    try:
        nested, consumed = msgpack_decode_one(buf[start:end], 0)
    except Exception:
        return None
    if isinstance(nested, dict) and consumed == raw_len:
        return nested, end
    return None


def _decode_mp_raw_or_str(raw: bytes) -> Union[str, bytes]:
    """Decode MessagePack v4 RAW as UTF-8 str when valid, else preserve exact binary bytes.

    Konami PS3 EBOOT.ELF encodes nested struct blobs (e.g. CMD_SET_COMPLG_TEAM `member`
    entries starting with 0x8c fixmap / 0xde map16) as MessagePack v4 RAW (0xA0..0xBF,
    0xDA, 0xDB). Decoding them with errors='replace' turns non-UTF8 bytes into U+FFFD
    (ef bf bd), corrupting the struct when echoed back to PS3.
    """
    try:
        return raw.decode('utf-8', errors='strict')
    except UnicodeDecodeError:
        return bytes(raw)


def msgpack_decode_one(buf: bytes, pos: int = 0) -> Tuple[Any, int]:
    """Decode one MessagePack value from buf starting at pos. Returns (value, next_pos)."""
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
            if k in ('game_env', 'gameenv'):
                nested_res = _try_decode_nested_map_blob(buf, pos)
                if nested_res is not None:
                    v, pos = nested_res
                else:
                    v, pos = msgpack_decode_one(buf, pos)
            else:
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
    # fixstr / fixraw
    if 0xA0 <= b <= 0xBF:
        n = b & 0x1F
        if pos + n > len(buf):
            raise ValueError("Truncated fixstr")
        return _decode_mp_raw_or_str(buf[pos:pos + n]), pos + n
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
        return _decode_mp_raw_or_str(buf[pos:pos + n]), pos + n
    if b == 0xDA:  # str 16 / raw 16
        n = struct.unpack_from('>H', buf, pos)[0]
        pos += 2
        if pos + n > len(buf):
            raise ValueError("Truncated str16")
        return _decode_mp_raw_or_str(buf[pos:pos + n]), pos + n
    if b == 0xDB:  # str 32 / raw 32
        n = struct.unpack_from('>I', buf, pos)[0]
        pos += 4
        if pos + n > len(buf):
            raise ValueError("Truncated str32")
        return _decode_mp_raw_or_str(buf[pos:pos + n]), pos + n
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
            if k in ('game_env', 'gameenv'):
                nested_res = _try_decode_nested_map_blob(buf, pos)
                if nested_res is not None:
                    v, pos = nested_res
                else:
                    v, pos = msgpack_decode_one(buf, pos)
            else:
                v, pos = msgpack_decode_one(buf, pos)
            m[k] = v
        return m, pos

    raise ValueError(f"Unsupported MessagePack tag 0x{b:02x}")


def msgpack_encode(obj: Any) -> bytes:
    """Encode basic Python types (dict, list, str, int, bool, None, bytes) to MessagePack."""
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
        raw = obj.encode('utf-8')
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
    if mode == 'zeroed_md5_full':
        return hashlib.md5(header8 + (b'\x00' * 16) + ciphertext).digest()
    if mode == 'cipher_only':
        return hashlib.md5(ciphertext).digest()
    return hashlib.md5(header8 + ciphertext).digest()


def prepare_ncl_body(mp_bytes: bytes, compress: bool = False) -> Tuple[bytes, int, int]:
    """
    Prepare (body, uncompressed_len, comp_flag) matching PES 2018 EBOOT.ELF (va=0x012598A8..0x012598E0):
    only use zlib when compressed output is strictly smaller than raw MessagePack.
    """
    uncomp_len = len(mp_bytes)
    if compress:
        comp_body = zlib.compress(mp_bytes)
        if len(comp_body) < uncomp_len:
            return comp_body, uncomp_len, 1
    return mp_bytes, uncomp_len, 0


def pack_ncl_inner_payload(mp_bytes: bytes, compress: bool = False) -> bytes:
    """
    Build the exact 9-byte Konami NCL inner header ('>IIB') + MessagePack payload
    verified from PES 2018 PS3 EBOOT.ELF (sender va=0x01263510..0x01263568, receiver va=0x0126408C..0x01264440):
      - uint32 BE: body_len (compressed chunk size on wire, equals uncompressed_len when is_compressed == 0)
      - uint32 BE: uncompressed_len (exact decompressed MessagePack size allocated by receiver)
      - uint8    : is_compressed (0 = raw MessagePack, 1 = zlib stream)
    """
    body, uncomp_len, flag = prepare_ncl_body(mp_bytes, compress=compress)
    return struct.pack('>IIB', len(body), uncomp_len, flag) + body


def _decode_ncl_body(body: bytes, uncomp_len: int, comp_flag: int) -> Optional[Dict[str, Any]]:
    raw_mp = zlib.decompress(body) if comp_flag == 1 else body
    if len(raw_mp) != uncomp_len:
        return None
    obj, _ = msgpack_decode_one(raw_mp, 0)
    return obj if isinstance(obj, dict) else None


def unpack_ncl_inner_payload(plaintext: bytes) -> Optional[Dict[str, Any]]:
    """
    Parse the canonical 9-byte Konami NCL inner header ('>IIB') at offset 0:
    (body_len, uncompressed_len, is_compressed).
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
        obj = _decode_ncl_body(body, uncomp_len, comp_flag)
        if obj is not None:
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


class NCLCompoundAssembler:
    """Reassembles PES 2018 EBOOT.ELF COMPOUND NCL frames (START 0x0070 -> MID 0x0071 -> END 0x0072)."""

    def __init__(self):
        self._active: Optional[Dict[str, Any]] = None

    def reset(self) -> None:
        self._active = None

    def feed(self, decoded_frame: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        comp = decoded_frame.get('compound')
        if not isinstance(comp, dict):
            return decoded_frame.get('msgpack')
        role = comp.get('role')
        chunk = comp.get('chunk', b'')
        if role == 'start':
            self._active = {
                'total_body_len': comp['total_body_len'],
                'uncompressed_len': comp['uncompressed_len'],
                'compressed': 1 if comp['compressed'] else 0,
                'buf': bytearray(chunk),
            }
            return None
        if self._active is None:
            return None
        if role == 'mid':
            self._active['buf'].extend(chunk)
            return None
        if role == 'end':
            state = self._active
            self._active = None
            state['buf'].extend(chunk)
            if len(state['buf']) < state['total_body_len']:
                return None
            body = bytes(state['buf'][:state['total_body_len']])
            try:
                return _decode_ncl_body(body, state['uncompressed_len'], state['compressed'])
            except Exception:
                return None
        return None


class NCLCodec:
    def __init__(self, blowfish_key: Optional[bytes] = None, endian: str = 'big', md5_mode: str = 'header8_plus_cipher'):
        self.blowfish_key = blowfish_key
        self.endian = endian
        self.md5_mode = md5_mode
        self.cipher = BlowfishCipher(blowfish_key, endian=endian) if blowfish_key else None

    @staticmethod
    def is_ncl_wire_frame(data: bytes) -> bool:
        if len(data) < NCL_HEADER_SIZE:
            return False
        unx = ncl_xor(data[:8])
        flags, payload_len, _seq = struct.unpack('>HHI', unx)
        return flags in NCL_VALID_FLAGS and (NCL_HEADER_SIZE + payload_len == len(data))

    def decode_frame(self, wire_data: bytes) -> Dict[str, Any]:
        if len(wire_data) < NCL_HEADER_SIZE:
            raise ValueError(f"Frame too short ({len(wire_data)}B < 24B)")

        unxored = ncl_xor(wire_data)
        flags, payload_len, seq = struct.unpack('>HHI', unxored[:8])
        header_md5 = unxored[8:24]
        ciphertext = unxored[24:24 + payload_len]
        md5_ok, detected_md5_mode = verify_ncl_md5(wire_data, unxored)

        blocks_8b = [ciphertext[i:i + 8].hex() for i in range(0, len(ciphertext), 8)]
        result: Dict[str, Any] = {
            'flags': flags,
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
            'compound': None,
        }

        if self.cipher and len(ciphertext) > 0 and len(ciphertext) % 8 == 0:
            pt = self.cipher.decrypt_ecb(ciphertext)
            result['decrypted_hex'] = pt.hex()
            if flags in NCL_COMPOUND_START_FLAGS and len(pt) >= 13:
                total_body_len, chunk_len, uncomp_len, comp_flag = struct.unpack_from('>IIIB', pt, 0)
                if 13 + chunk_len <= len(pt):
                    result['compound'] = {
                        'role': 'start',
                        'chunk': pt[13:13 + chunk_len],
                        'total_body_len': total_body_len,
                        'uncompressed_len': uncomp_len,
                        'compressed': bool(comp_flag),
                    }
            elif flags in NCL_COMPOUND_MID_FLAGS and len(pt) >= 4:
                (chunk_len,) = struct.unpack_from('>I', pt, 0)
                if 4 + chunk_len <= len(pt):
                    result['compound'] = {'role': 'mid', 'chunk': pt[4:4 + chunk_len]}
            elif flags in NCL_COMPOUND_END_FLAGS and len(pt) >= 4:
                (chunk_len,) = struct.unpack_from('>I', pt, 0)
                if 4 + chunk_len <= len(pt):
                    result['compound'] = {'role': 'end', 'chunk': pt[4:4 + chunk_len]}
            else:
                found = try_extract_inner_msgpack(pt)
                if found:
                    result['inner_offset'], result['msgpack'] = found

        return result

    def encode_frame(self, inner_payload: bytes, seq: int = 1, flags: int = 0x0060) -> bytes:
        if self.cipher:
            ciphertext = self.cipher.encrypt_ecb(inner_payload)
        else:
            pad = (8 - (len(inner_payload) % 8)) % 8
            ciphertext = inner_payload + (b'\x00' * pad)

        header8 = struct.pack('>HHI', flags, len(ciphertext), seq)
        md5_bytes = compute_ncl_md5(header8, ciphertext, mode=self.md5_mode)
        unxored = header8 + md5_bytes + ciphertext
        return ncl_xor(unxored)

    def encode_rpc_frames(
        self,
        rpc_obj: Dict[str, Any],
        seq: int = 1,
        flags: int = 0x0060,
        compress: Optional[bool] = None,
    ) -> List[bytes]:
        """
        Encode an RPC dictionary into one or more NCL frames, matching EBOOT.ELF (va=0x012597D0):
        - Auto-compresses frames > 800B (except bootstrap GATE queries).
        - If payload still exceeds EBOOT.ELF's 1040B single-frame limit (-202), splits into
          COMPOUND START (0x0070) / MID (0x0071) / END (0x0072) chunks, each <= 1040B.
        """
        mp_bytes = msgpack_encode_ncl_rpc(rpc_obj)
        if compress is None:
            msgid = rpc_obj.get('msgid', '')
            use_compress = (
                len(mp_bytes) > 800
                and msgid != 'CMD_GET_SVRLIST'
            )
        else:
            use_compress = bool(compress)

        body, uncomp_len, comp_flag = prepare_ncl_body(mp_bytes, compress=use_compress)
        if NCL_INNER_HEADER_SIZE + len(body) <= NCL_MAX_SINGLE_INNER_LEN:
            inner_payload = struct.pack('>IIB', len(body), uncomp_len, comp_flag) + body
            return [self.encode_frame(inner_payload, seq=seq, flags=flags)]

        f_start, f_mid, f_end = {
            0x0010: (0x0020, 0x0021, 0x0022),
            0x1060: (0x1070, 0x1071, 0x1072),
        }.get(flags, (0x0070, 0x0071, 0x0072))

        chunks = [body[i:i + NCL_MAX_COMPOUND_CHUNK] for i in range(0, len(body), NCL_MAX_COMPOUND_CHUNK)]
        frames: List[bytes] = []
        for idx, ch in enumerate(chunks):
            if idx == 0:
                hdr = struct.pack('>IIIB', len(body), len(ch), uncomp_len, comp_flag)
                frames.append(self.encode_frame(hdr + ch, seq=seq, flags=f_start))
            elif idx + 1 < len(chunks):
                hdr = struct.pack('>I', len(ch))
                frames.append(self.encode_frame(hdr + ch, seq=seq, flags=f_mid))
            else:
                hdr = struct.pack('>I', len(ch))
                frames.append(self.encode_frame(hdr + ch, seq=seq, flags=f_end))
        return frames

    def encode_rpc_frame(
        self,
        rpc_obj: Dict[str, Any],
        seq: int = 1,
        flags: int = 0x0060,
        compress: Optional[bool] = None,
    ) -> bytes:
        """
        Encode a Python dict into a Konami NCL TCP wire payload (one frame or concatenated COMPOUND chunks).
        """
        return b''.join(self.encode_rpc_frames(rpc_obj, seq=seq, flags=flags, compress=compress))

    def decode_stream_frames(self, stream_bytes: bytes) -> List[Dict[str, Any]]:
        """Decode one or more concatenated NCL wire frames from a byte stream."""
        frames: List[Dict[str, Any]] = []
        off = 0
        while off + NCL_HEADER_SIZE <= len(stream_bytes):
            unx = ncl_xor(stream_bytes[off:off + 8])
            _flags, payload_len, _seq = struct.unpack('>HHI', unx)
            end = off + NCL_HEADER_SIZE + payload_len
            if end > len(stream_bytes):
                break
            frames.append(self.decode_frame(stream_bytes[off:end]))
            off = end
        return frames
