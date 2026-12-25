"""
PES 2018 (PS3 BLUS31612) Server-Side Live Update CPK Builder & Transfer Patcher.

Reads a decrypted dt10_ps3.dat (CriWare CPK), decompresses WESYS Big-Endian
PlayerAssignment.bin, applies player transfers, re-compresses WESYS BE, and
packs a clean CriWare CPK v7 Live Update archive + manifest.json ready to be
served by the PES 2018 private server.

Usage:
    python tools/build_live_update.py --dt10 "../decrypted file/dt10_ps3.dat" --version 20261218
"""
import argparse
import hashlib
import json
import os
import struct
import sys
import zlib
from typing import Any, Dict, List, Optional, Tuple


# ---------------------------------------------------------------------------
# CriWare @UTF Reader & Writer (CPK v7)
# ---------------------------------------------------------------------------

def _xor_utf(buf: bytes) -> bytes:
    out = bytearray(len(buf))
    m = 0x655F
    t = 0x4115
    for i, b in enumerate(buf):
        out[i] = b ^ (m & 0xFF)
        m = (m * t) & 0xFFFF
    return bytes(out)


def _read_utf_val(body: bytes, pos: int, ctype: int, get_str, data_offset: int):
    if ctype == 0:
        return struct.unpack('>B', body[pos:pos + 1])[0], pos + 1
    if ctype == 1:
        return struct.unpack('>b', body[pos:pos + 1])[0], pos + 1
    if ctype == 2:
        return struct.unpack('>H', body[pos:pos + 2])[0], pos + 2
    if ctype == 3:
        return struct.unpack('>h', body[pos:pos + 2])[0], pos + 2
    if ctype == 4:
        return struct.unpack('>I', body[pos:pos + 4])[0], pos + 4
    if ctype == 5:
        return struct.unpack('>i', body[pos:pos + 4])[0], pos + 4
    if ctype == 6:
        return struct.unpack('>Q', body[pos:pos + 8])[0], pos + 8
    if ctype == 7:
        return struct.unpack('>q', body[pos:pos + 8])[0], pos + 8
    if ctype == 8:
        return struct.unpack('>f', body[pos:pos + 4])[0], pos + 4
    if ctype == 10:
        soff = struct.unpack('>I', body[pos:pos + 4])[0]
        return get_str(soff), pos + 4
    if ctype == 11:
        doff, dlen = struct.unpack('>II', body[pos:pos + 8])
        return body[data_offset + doff:data_offset + doff + dlen], pos + 8
    raise ValueError(f'Unsupported @UTF column type: {ctype}')


def parse_utf(raw: bytes) -> Tuple[str, List[Dict[str, Any]]]:
    buf = raw if raw[:4] == b'@UTF' else _xor_utf(raw)
    if buf[:4] != b'@UTF':
        raise ValueError(f'Invalid @UTF header: {buf[:8]!r}')
    table_size = struct.unpack('>I', buf[4:8])[0]
    body = buf[8:8 + table_size]
    rows_off, str_off, data_off, tname_off, num_cols, row_len, num_rows = struct.unpack('>IIIIHHI', body[:24])

    def get_str(off: int) -> str:
        end = body.find(b'\x00', str_off + off)
        return body[str_off + off:end].decode('utf-8', 'replace')

    pos = 24
    cols = []
    for _ in range(num_cols):
        flags = body[pos]
        pos += 1
        name_off = struct.unpack('>I', body[pos:pos + 4])[0]
        pos += 4
        storage = flags & 0xF0
        ctype = flags & 0x0F
        cname = get_str(name_off)
        cval = None
        if storage == 0x30:
            cval, pos = _read_utf_val(body, pos, ctype, get_str, data_off)
        cols.append((cname, storage, ctype, cval))

    rows = []
    for r in range(num_rows):
        rpos = rows_off + r * row_len
        row = {}
        for cname, storage, ctype, cval in cols:
            if storage == 0x50:
                val, rpos = _read_utf_val(body, rpos, ctype, get_str, data_off)
                row[cname] = val
            elif storage == 0x30:
                row[cname] = cval
            else:
                row[cname] = None
        rows.append(row)
    return get_str(tname_off), rows


def build_utf(table_name: str, columns: List[Tuple[str, int]], rows: List[Dict[str, Any]]) -> bytes:
    """
    Build an unencrypted CriWare @UTF table.
    columns: list of (name, ctype) where ctype is:
      2=u16, 4=u32, 6=u64, 10=string
    All columns use per-row storage (0x50).
    """
    str_pool = bytearray(b'<NULL>\x00')
    str_cache: Dict[str, int] = {'<NULL>': 0}

    def add_str(s: str) -> int:
        if s in str_cache:
            return str_cache[s]
        off = len(str_pool)
        str_pool.extend(s.encode('utf-8') + b'\x00')
        str_cache[s] = off
        return off

    tname_off = add_str(table_name)
    col_desc = bytearray()
    row_len = 0
    for cname, ctype in columns:
        col_desc.append(0x50 | (ctype & 0x0F))
        col_desc.extend(struct.pack('>I', add_str(cname)))
        if ctype in (0, 1):
            row_len += 1
        elif ctype in (2, 3):
            row_len += 2
        elif ctype in (4, 5, 8, 10):
            row_len += 4
        elif ctype in (6, 7):
            row_len += 8
        else:
            raise ValueError(f'Unsupported ctype {ctype}')

    rows_buf = bytearray()
    for row in rows:
        for cname, ctype in columns:
            val = row[cname]
            if ctype == 2:
                rows_buf.extend(struct.pack('>H', int(val)))
            elif ctype == 4:
                rows_buf.extend(struct.pack('>I', int(val)))
            elif ctype == 6:
                rows_buf.extend(struct.pack('>Q', int(val)))
            elif ctype == 10:
                rows_buf.extend(struct.pack('>I', add_str(str(val))))
            else:
                raise ValueError(f'Unsupported ctype {ctype}')

    rows_off = 24 + len(col_desc)
    str_off = rows_off + len(rows_buf)
    data_off = str_off + len(str_pool)

    header = struct.pack(
        '>IIIIHHI',
        rows_off,
        str_off,
        data_off,
        tname_off,
        len(columns),
        row_len,
        len(rows),
    )
    body = header + bytes(col_desc) + bytes(rows_buf) + bytes(str_pool)
    # Pad to 8-byte alignment
    if len(body) % 8:
        body += b'\x00' * (8 - (len(body) % 8))
    return b'@UTF' + struct.pack('>I', len(body)) + body


def read_cpk_files(cpk_path: str) -> Dict[str, bytes]:
    with open(cpk_path, 'rb') as f:
        hdr = f.read(16)
        if hdr[:4] != b'CPK ':
            raise ValueError(f'{cpk_path} is not a decrypted CPK (magic={hdr[:4]!r})')
        hdr_size = struct.unpack('<I', hdr[8:12])[0]
        _, hrows = parse_utf(f.read(hdr_size))
        h = hrows[0]
        toc_off = h['TocOffset']
        content_off = h['ContentOffset']
        base = min(toc_off, content_off) if content_off is not None else toc_off
        f.seek(toc_off)
        thdr = f.read(16)
        if thdr[:4] != b'TOC ':
            raise ValueError(f'Bad TOC magic: {thdr[:4]!r}')
        tsize = struct.unpack('<I', thdr[8:12])[0]
        _, entries = parse_utf(f.read(tsize))
        files: Dict[str, bytes] = {}
        for e in entries:
            full = f"{e.get('DirName', '')}/{e.get('FileName', '')}".lstrip('/')
            f.seek(base + e['FileOffset'])
            files[full] = f.read(e['FileSize'])
        return files


def build_cpk(
    files: List[Tuple[str, bytes]],
    align: int = 2048,
    toc_first: bool = False,
    sorted_toc: bool = False,
) -> bytes:
    """
    Pack (relative_path, raw_bytes) pairs into a standard CriWare CPK v7 archive.
    - Default (toc_first=False, sorted_toc=False): Content @ 0x800, TOC after content (LIVE00000000).
    - Official PS3 DataPack mode (toc_first=True, sorted_toc=True): TOC @ 0x800, Content after TOC,
      Sorted=1, Revision=2 (matches dt36_ps3.cpk & nested <ID>.cpk exactly).
    """
    def pad_to(n: int, a: int) -> int:
        return ((n + a - 1) // a) * a

    if sorted_toc:
        def _split_key(item):
            p = item[0].replace('\\', '/').lstrip('/')
            return p.rsplit('/', 1) if '/' in p else ('', p)
        sorted_files = sorted(files, key=_split_key)
    else:
        sorted_files = sorted(files, key=lambda x: x[0].lower())

    if toc_first:
        toc_offset = align  # 0x800
        toc_cols = [
            ('DirName', 10),
            ('FileName', 10),
            ('FileSize', 4),
            ('ExtractSize', 4),
            ('FileOffset', 6),
            ('ID', 4),
            ('UserString', 10),
        ]
        dummy_rows = []
        for idx, (rel_path, raw) in enumerate(sorted_files):
            rel_path = rel_path.replace('\\', '/').lstrip('/')
            dir_name, file_name = rel_path.rsplit('/', 1) if '/' in rel_path else ('', rel_path)
            dummy_rows.append({
                'DirName': dir_name,
                'FileName': file_name,
                'FileSize': len(raw),
                'ExtractSize': len(raw),
                'FileOffset': 0,
                'ID': idx,
                'UserString': '<NULL>',
            })
        dummy_utf = build_utf('CpkTocInfo', toc_cols, dummy_rows)
        toc_padded_len = pad_to(16 + len(dummy_utf), align)
        content_offset = toc_offset + toc_padded_len
        content_rel_start = content_offset - toc_offset

        content_buf = bytearray()
        toc_rows = []
        total_data_size = 0
        for idx, (rel_path, raw) in enumerate(sorted_files):
            rel_path = rel_path.replace('\\', '/').lstrip('/')
            dir_name, file_name = rel_path.rsplit('/', 1) if '/' in rel_path else ('', rel_path)
            rel_off = content_rel_start + len(content_buf)
            content_buf.extend(raw)
            total_data_size += len(raw)
            padded_len = pad_to(len(content_buf), align)
            if padded_len > len(content_buf):
                content_buf.extend(b'\x00' * (padded_len - len(content_buf)))
            toc_rows.append({
                'DirName': dir_name,
                'FileName': file_name,
                'FileSize': len(raw),
                'ExtractSize': len(raw),
                'FileOffset': rel_off,
                'ID': idx,
                'UserString': '<NULL>',
            })

        content_size = len(content_buf)
        toc_utf = build_utf('CpkTocInfo', toc_cols, toc_rows)
        toc_chunk = b'TOC ' + struct.pack('<III', 0xFF, len(toc_utf), 0) + toc_utf
        toc_chunk += b'\x00' * (toc_padded_len - len(toc_chunk))

        hdr_utf = build_utf(
            'CpkHeader',
            [
                ('UpdateDateTime', 6),
                ('ContentOffset', 6),
                ('ContentSize', 6),
                ('TocOffset', 6),
                ('TocSize', 6),
                ('EnabledPackedSize', 6),
                ('EnabledDataSize', 6),
                ('Files', 4),
                ('Groups', 2),
                ('Attrs', 2),
                ('Version', 2),
                ('Revision', 2),
                ('Align', 2),
                ('Sorted', 2),
                ('EnableFileName', 2),
                ('CpkMode', 4),
                ('Tvers', 10),
                ('Comment', 10),
                ('Codec', 4),
                ('DpkItoc', 4),
                ('EnableTocCrc', 4),
                ('EnableFileCrc', 4),
                ('CrcMode', 4),
            ],
            [{
                'UpdateDateTime': 1,
                'ContentOffset': content_offset,
                'ContentSize': content_size,
                'TocOffset': toc_offset,
                'TocSize': 16 + len(toc_utf),
                'EnabledPackedSize': total_data_size,
                'EnabledDataSize': total_data_size,
                'Files': len(sorted_files),
                'Groups': 0,
                'Attrs': 0,
                'Version': 7,
                'Revision': 2,
                'Align': align,
                'Sorted': 1 if sorted_toc else 0,
                'EnableFileName': 1,
                'CpkMode': 1,
                'Tvers': 'CPKMC2.42.00, DLL3.12.00',
                'Comment': '',
                'Codec': 0,
                'DpkItoc': 0,
                'EnableTocCrc': 0,
                'EnableFileCrc': 0,
                'CrcMode': 0,
            }],
        )
        cpk_chunk = b'CPK ' + struct.pack('<III', 0xFF, len(hdr_utf), 0) + hdr_utf
        if len(cpk_chunk) > toc_offset:
            raise ValueError('CPK header exceeds align size')
        cpk_chunk += b'\x00' * (toc_offset - len(cpk_chunk))
        cpk_chunk = cpk_chunk[:-6] + b'(c)CRI'
        return cpk_chunk + toc_chunk + bytes(content_buf)

    content_offset = align  # 0x800
    base_offset = content_offset

    content_buf = bytearray()
    toc_rows = []
    total_data_size = 0
    for idx, (rel_path, raw) in enumerate(sorted_files):
        rel_path = rel_path.replace('\\', '/').lstrip('/')
        if '/' in rel_path:
            dir_name, file_name = rel_path.rsplit('/', 1)
        else:
            dir_name, file_name = '', rel_path
        rel_off = len(content_buf)
        content_buf.extend(raw)
        total_data_size += len(raw)
        padded_len = pad_to(len(content_buf), align)
        if padded_len > len(content_buf):
            content_buf.extend(b'\x00' * (padded_len - len(content_buf)))
        toc_rows.append({
            'DirName': dir_name,
            'FileName': file_name,
            'FileSize': len(raw),
            'ExtractSize': len(raw),
            'FileOffset': rel_off,
            'ID': idx,
            'UserString': '<NULL>',
        })

    content_size = len(content_buf)
    toc_offset = content_offset + content_size
    toc_utf = build_utf(
        'CpkTocInfo',
        [
            ('DirName', 10),
            ('FileName', 10),
            ('FileSize', 4),
            ('ExtractSize', 4),
            ('FileOffset', 6),
            ('ID', 4),
            ('UserString', 10),
        ],
        toc_rows,
    )
    toc_chunk = b'TOC ' + struct.pack('<III', 0xFF, len(toc_utf), 0) + toc_utf
    toc_padded = pad_to(len(toc_chunk), align)
    toc_chunk += b'\x00' * (toc_padded - len(toc_chunk))

    hdr_utf = build_utf(
        'CpkHeader',
        [
            ('UpdateDateTime', 6),
            ('ContentOffset', 6),
            ('ContentSize', 6),
            ('TocOffset', 6),
            ('TocSize', 6),
            ('EnabledPackedSize', 6),
            ('EnabledDataSize', 6),
            ('Files', 4),
            ('Groups', 2),
            ('Attrs', 2),
            ('Version', 2),
            ('Revision', 2),
            ('Align', 2),
            ('Sorted', 2),
            ('EnableFileName', 2),
            ('CpkMode', 4),
            ('Tvers', 10),
            ('Comment', 10),
            ('Codec', 4),
            ('DpkItoc', 4),
            ('EnableTocCrc', 4),
            ('EnableFileCrc', 4),
            ('CrcMode', 4),
        ],
        [{
            'UpdateDateTime': 1,
            'ContentOffset': content_offset,
            'ContentSize': content_size,
            'TocOffset': toc_offset,
            'TocSize': 16 + len(toc_utf),
            'EnabledPackedSize': total_data_size,
            'EnabledDataSize': total_data_size,
            'Files': len(sorted_files),
            'Groups': 0,
            'Attrs': 0,
            'Version': 7,
            'Revision': 14,
            'Align': align,
            'Sorted': 0,
            'EnableFileName': 1,
            'CpkMode': 1,
            'Tvers': 'CPKMG2.40.13, DLL3.24.00',
            'Comment': 'PES2018-REBORN-LIVEUPDATE',
            'Codec': 0,
            'DpkItoc': 0,
            'EnableTocCrc': 0,
            'EnableFileCrc': 0,
            'CrcMode': 0,
        }],
    )
    cpk_chunk = b'CPK ' + struct.pack('<III', 0xFF, len(hdr_utf), 0) + hdr_utf
    if len(cpk_chunk) > content_offset:
        raise ValueError('CPK header exceeds align size')
    cpk_chunk += b'\x00' * (content_offset - len(cpk_chunk))
    # Add CriWare signature at 0x7FA..0x7FF just like official CPKs
    cpk_chunk = cpk_chunk[:-6] + b'(c)CRI'
    return cpk_chunk + bytes(content_buf) + toc_chunk


# ---------------------------------------------------------------------------
# PES 2018 PS3 WESYS Big-Endian Codec + Transfer Patcher
# ---------------------------------------------------------------------------

def wesys_decompress(raw: bytes) -> bytes:
    if raw[3:8] != b'WESYS':
        return raw
    comp_sz, uncomp_sz = struct.unpack('>II', raw[8:16])
    dec = zlib.decompress(raw[16:16 + comp_sz])
    if len(dec) != uncomp_sz:
        raise ValueError(f'WESYS size mismatch: got {len(dec)}, expected {uncomp_sz}')
    return dec


def wesys_compress(plain: bytes) -> bytes:
    comp = zlib.compress(plain, level=9)
    return b'\x02\x10\x81WESYS' + struct.pack('>II', len(comp), len(plain)) + comp


def load_player_names(player_bin: bytes) -> Dict[int, str]:
    out = {}
    for i in range(len(player_bin) // 192):
        rec = player_bin[i * 192:(i + 1) * 192]
        pid = struct.unpack('>I', rec[8:12])[0]
        name = rec[0x90:0xC0].split(b'\x00')[0].decode('utf-8', 'replace')
        out[pid] = name
    return out


def load_team_names(team_bin: bytes) -> Dict[int, str]:
    out = {}
    name_off = 0x15972 % 1400  # 0x442
    for i in range(len(team_bin) // 1400):
        rec = team_bin[i * 1400:(i + 1) * 1400]
        tid = struct.unpack('>I', rec[8:12])[0]
        out[tid] = rec[name_off:name_off + 70].split(b'\x00')[0].decode('utf-8', 'replace')
    return out


def apply_club_transfers(
    pa_plain: bytes,
    transfers: List[Tuple[int, int, Optional[int]]],
    players: Dict[int, str],
    teams: Dict[int, str],
) -> Tuple[bytes, List[Dict[str, Any]]]:
    """
    transfers: list of (player_id, target_team_id, optional_shirt_number)
    Only updates club assignments (team_id >= 100) so national teams (< 100) stay untouched.
    """
    buf = bytearray(pa_plain)
    applied = []
    # Track already-used shirt numbers in target teams
    used_shirts: Dict[int, set] = {}
    for i in range(len(buf) // 16):
        _, _, tid, flags = struct.unpack('>IIII', buf[i * 16:(i + 1) * 16])
        used_shirts.setdefault(tid, set()).add((flags >> 24) & 0xFF)

    for target_pid, new_tid, desired_shirt in transfers:
        found = False
        for i in range(len(buf) // 16):
            eid, pid, old_tid, flags = struct.unpack('>IIII', buf[i * 16:(i + 1) * 16])
            if pid == target_pid and old_tid >= 100:
                old_shirt = (flags >> 24) & 0xFF
                shirt = desired_shirt if desired_shirt is not None else old_shirt
                # Avoid duplicate shirt numbers in destination team
                t_shirts = used_shirts.setdefault(new_tid, set())
                while shirt in t_shirts and shirt < 99:
                    shirt += 1
                t_shirts.add(shirt)
                new_flags = (flags & 0x00FFFFFF) | ((shirt & 0xFF) << 24)
                struct.pack_into('>IIII', buf, i * 16, eid, pid, new_tid, new_flags)
                applied.append({
                    'entry_id': eid,
                    'player_id': pid,
                    'player_name': players.get(pid, str(pid)),
                    'from_team_id': old_tid,
                    'from_team': teams.get(old_tid, str(old_tid)),
                    'to_team_id': new_tid,
                    'to_team': teams.get(new_tid, str(new_tid)),
                    'shirt_number': shirt,
                })
                found = True
                break
        if not found:
            raise ValueError(f'Club assignment not found for player_id={target_pid}')
    return bytes(buf), applied


# Default demo transfer pack: move 5 Real Madrid (MD WHITE) stars to FC BARCELONA (108)
# so the Live Update effect is immediately obvious in Game Plan / Squad screens.
DEMO_TRANSFERS: List[Tuple[int, int, Optional[int]]] = [
    (4522, 108, 7),    # C. RONALDO   -> FC BARCELONA #7
    (35496, 108, 11),  # G. BALE      -> FC BARCELONA #11
    (8944, 108, 9),    # K. BENZEMA   -> FC BARCELONA #9
    (34098, 108, 19),  # L. MODRIĆ    -> FC BARCELONA #19
    (7329, 108, 4),    # SERGIO RAMOS -> FC BARCELONA #4
]


def main() -> int:
    parser = argparse.ArgumentParser(description='Build PES 2018 PS3 Live Update CPK from dt10_ps3.dat')
    parser.add_argument(
        '--dt10',
        default=os.path.join(os.path.dirname(__file__), '..', '..', 'decrypted file', 'dt10_ps3.dat'),
        help='Path to decrypted dt10_ps3.dat',
    )
    parser.add_argument(
        '--out-dir',
        default=os.path.join(os.path.dirname(__file__), '..', 'data', 'livedata'),
        help='Output directory for LIVE00000000 and manifest.json',
    )
    parser.add_argument('--version', default='20261222', help='Numeric Live Update version (e.g. 20261222)')
    parser.add_argument('--filename', default='LIVE00000000', help='Output Live Update filename')
    args = parser.parse_args()

    dt10_path = os.path.abspath(args.dt10)
    out_dir = os.path.abspath(args.out_dir)
    os.makedirs(out_dir, exist_ok=True)

    print(f'[1/4] Reading decrypted CPK: {dt10_path}')
    cpk_files = read_cpk_files(dt10_path)
    player_plain = wesys_decompress(cpk_files['common/etc/pesdb/Player.bin'])
    team_plain = wesys_decompress(cpk_files['common/etc/pesdb/Team.bin'])
    pa_plain = wesys_decompress(cpk_files['common/etc/pesdb/PlayerAssignment.bin'])

    players = load_player_names(player_plain)
    teams = load_team_names(team_plain)
    print(f'      Loaded {len(players)} players, {len(teams)} teams, {len(pa_plain)//16} assignments.')

    print('[2/4] Applying club transfers to PlayerAssignment.bin...')
    pa_patched_plain, applied = apply_club_transfers(pa_plain, DEMO_TRANSFERS, players, teams)
    for t in applied:
        print(f"      - {t['player_name']} ({t['player_id']}): {t['from_team']} -> {t['to_team']} #{t['shirt_number']}")

    pa_patched_wesys = wesys_compress(pa_patched_plain)
    version_wu_bytes = args.version.encode('ascii') + b'\x00'
    if len(version_wu_bytes) < 16:
        version_wu_bytes = version_wu_bytes.ljust(16, b'\x00')

    print('[3/4] Packing Live Update CPK (14 tables + version_wu.bin, 1-byte safe empty tables)...')
    # Verified @ EBOOT va=0xfa9430 & 0xd1545c:
    # - FileLoader only invokes WESYS decompression when size >= 0x10 and magic == "WESYS".
    # - A 1-byte b'\x00' file bypasses WESYS (avoiding uncomp_size==0 malloc failure) while
    #   still having FileSize > 0 for criFsLoader, and count = 1 // stride == 0 for every table
    #   (all 14 strides are >= 4 bytes).
    empty_table = b'\x00'
    required_14 = [
        ('PlayerWeekly.bin', empty_table),
        ('Tactics.bin', empty_table),
        ('TacticsFormation.bin', empty_table),
        ('PlayerAssignment.bin', pa_patched_wesys),
        ('Player.bin', empty_table),
        ('PlayerAppearance.bin', empty_table),
        ('PlayerAppearanceSpike.bin', empty_table),
        ('PlayerDeleteList.bin', empty_table),
        ('CoachAssignment.bin', empty_table),
        ('Coach.bin', empty_table),
        ('CoachDeleteList.bin', empty_table),
        ('TeamWeekly.bin', empty_table),
        ('TeamWeeklyDiffList.bin', empty_table),
        ('PlayerLoan.bin', empty_table),
    ]
    cpk_entries = [
        ('common/etc/version/version_wu.bin', version_wu_bytes),
    ] + required_14
    live_cpk_bytes = build_cpk(cpk_entries)

    out_file = os.path.join(out_dir, args.filename)
    with open(out_file, 'wb') as f:
        f.write(live_cpk_bytes)

    # Round-trip self-check
    verify_files = read_cpk_files(out_file)
    assert 'common/etc/version/version_wu.bin' in verify_files
    assert wesys_decompress(verify_files['PlayerAssignment.bin']) == pa_patched_plain

    md5_hex = hashlib.md5(live_cpk_bytes).hexdigest()
    sha256_hex = hashlib.sha256(live_cpk_bytes).hexdigest()
    manifest = {
        'enabled': True,
        'version': str(args.version),
        'filename': args.filename,
        'size': len(live_cpk_bytes),
        'md5': md5_hex,
        'sha256': sha256_hex,
        'transfers': applied,
    }
    manifest_path = os.path.join(out_dir, 'manifest.json')
    with open(manifest_path, 'w', encoding='utf-8') as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)

    print(f'[4/4] Done!')
    print(f'      CPK      : {out_file} ({len(live_cpk_bytes):,} bytes)')
    print(f'      MD5      : {md5_hex}')
    print(f'      Manifest : {manifest_path}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
