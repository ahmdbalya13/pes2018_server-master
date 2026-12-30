"""
Pure-Python Batch PES 2017 PC (_win32.model) -> PES 2018 PS3 (_ps3.model) Face Converter & CPK Builder.

Converts extracted PES 2017 PC face folders (common/character0/model/character/face/real/<ID>/)
into PES 2018 PS3 Big-Endian format:
  1. Decompresses any WESYS-wrapped inputs (.model, .dds, .mtl).
  2. Converts Little-Endian PC `MODEL` v0x13 files (platform 0x09) to Big-Endian PS3 `MODEL` (platform 0x20):
     - Swaps all 11 section headers, offset tables, mesh descriptors, bounding boxes, and float32 vertex streams (4-byte).
     - Preserves 4x uint8 bone-index streams (attr type 0x8) and ASCII name tables (Sec[2], Sec[5], Sec[6]).
     - Swaps uint16 triangle index buffers (2-byte).
     - Renames *_win32.model -> *_ps3.model (matching face.xml wildcard `./face_high_*.model`).
  3. Compresses .model, .dds, .mtl with PES 2018 PS3 WESYS Big-Endian (\\x02\\x10\\x81WESYS).
  4. Packs a clean CriWare CPK v7 archive ready for PS3 DpFileList.bin.

Usage:
  # 5-star test CPK (Yamal, Bellingham, Cubarsi, Haaland, Saka):
  python tools/convert_faces_pc_to_ps3.py --ids 162114,132933,165696,133543,127544 --out ../cpk/TEST_5_FACES_PS3.cpk

  # All faces in cpk/faces_cat1_cat2:
  python tools/convert_faces_pc_to_ps3.py --all --out ../cpk/FACES_2026_PS3.cpk
"""
import argparse
import array
import base64
from concurrent.futures import ProcessPoolExecutor, as_completed
import hashlib
import json
import math
import os
import re
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_live_update import build_utf


def build_official_ps3_cpk(files: List[Tuple[str, bytes]], align: int = 2048) -> bytes:
    """
    Build a CriWare CPK v7 archive with the exact 18-column CpkHeader matching
    official Konami PES 2018 PS3 Data Packs (verified on real PS3 hardware).
    """
    def pad_to(n: int, a: int) -> int:
        return ((n + a - 1) // a) * a

    def split_key(item: Tuple[str, bytes]) -> Tuple[str, str]:
        p = item[0].replace("\\", "/").lstrip("/")
        return tuple(p.rsplit("/", 1)) if "/" in p else ("", p)

    sorted_files = sorted(files, key=split_key)
    toc_offset = align
    toc_cols = [
        ("DirName", 10), ("FileName", 10), ("FileSize", 4),
        ("ExtractSize", 4), ("FileOffset", 6), ("ID", 4), ("UserString", 10),
    ]
    dummy_rows = [
        {
            "DirName": split_key(it)[0],
            "FileName": split_key(it)[1],
            "FileSize": len(it[1]),
            "ExtractSize": len(it[1]),
            "FileOffset": 0,
            "ID": i,
            "UserString": "<NULL>",
        }
        for i, it in enumerate(sorted_files)
    ]
    toc_padded_len = pad_to(16 + len(build_utf("CpkTocInfo", toc_cols, dummy_rows)), align)
    content_offset = toc_offset + toc_padded_len
    content_rel_start = content_offset - toc_offset

    content_buf = bytearray()
    toc_rows = []
    total_data_size = 0
    for idx, (rp, raw) in enumerate(sorted_files):
        dn, fn = split_key((rp, raw))
        rel_off = content_rel_start + len(content_buf)
        content_buf.extend(raw)
        total_data_size += len(raw)
        pl = pad_to(len(content_buf), align)
        if pl > len(content_buf):
            content_buf.extend(b"\x00" * (pl - len(content_buf)))
        toc_rows.append({
            "DirName": dn,
            "FileName": fn,
            "FileSize": len(raw),
            "ExtractSize": len(raw),
            "FileOffset": rel_off,
            "ID": idx,
            "UserString": "<NULL>",
        })

    toc_utf = build_utf("CpkTocInfo", toc_cols, toc_rows)
    toc_chunk = b"TOC " + struct.pack("<III", 0xFF, len(toc_utf), 0) + toc_utf
    toc_chunk += b"\x00" * (toc_padded_len - len(toc_chunk))
    hdr_utf = build_utf(
        "CpkHeader",
        [
            ("UpdateDateTime", 6), ("ContentOffset", 6), ("ContentSize", 6),
            ("TocOffset", 6), ("TocSize", 6), ("EnabledPackedSize", 6),
            ("EnabledDataSize", 6), ("Files", 4), ("Groups", 2), ("Attrs", 2),
            ("Version", 2), ("Revision", 2), ("Align", 2), ("Sorted", 2),
            ("CpkMode", 4), ("Tvers", 10), ("Codec", 4), ("DpkItoc", 4),
        ],
        [{
            "UpdateDateTime": 0,
            "ContentOffset": content_offset,
            "ContentSize": len(content_buf),
            "TocOffset": toc_offset,
            "TocSize": 16 + len(toc_utf),
            "EnabledPackedSize": total_data_size,
            "EnabledDataSize": total_data_size,
            "Files": len(sorted_files),
            "Groups": 0,
            "Attrs": 0,
            "Version": 7,
            "Revision": 2,
            "Align": align,
            "Sorted": 1,
            "CpkMode": 1,
            "Tvers": "CPKMC2.42.00, DLL3.12.00",
            "Codec": 0,
            "DpkItoc": 0,
        }],
    )
    cpk_chunk = b"CPK " + struct.pack("<III", 0xFF, len(hdr_utf), 0) + hdr_utf
    cpk_chunk += b"\x00" * (toc_offset - len(cpk_chunk))
    cpk_chunk = cpk_chunk[:-6] + b"(c)CRI"
    return cpk_chunk + toc_chunk + bytes(content_buf)


def downsample_dds_mipmaps(raw: bytes, max_dim: int = 512, dds_tool: str = "") -> bytes:
    """
    Cap a DDS texture to max_dim:
      1) Losslessly drop top mipmap level(s) when mips > 1 (instant, zero quality loss).
      2) If still > max_dim (e.g. mips <= 1) or uncompressed 32-bit RGBA, invoke external
         dds_downsampler.exe (DXT1/DXT5 + full mipmap chain) when provided.
    """
    if max_dim <= 0 or len(raw) < 128 or raw[:4] != b"DDS ":
        return raw
    h, w, _pitch, _depth, mips = struct.unpack_from("<5I", raw, 12)
    pf_flags = struct.unpack_from("<I", raw, 80)[0]
    fourcc = raw[84:88]
    is_uncomp_rgba = ((pf_flags & 0x40) != 0 and struct.unpack_from("<I", raw, 88)[0] == 32)

    if max(w, h) > max_dim and mips > 1 and fourcc in (b"DXT1", b"DXT3", b"DXT5", b"ATI1", b"ATI2"):
        bs = 8 if fourcc in (b"DXT1", b"ATI1") else 16
        cw, ch, cm = w, h, mips
        skip = 0
        while max(cw, ch) > max_dim and cm > 1:
            skip += max(1, (cw + 3) // 4) * max(1, (ch + 3) // 4) * bs
            cw = max(1, cw // 2)
            ch = max(1, ch // 2)
            cm -= 1
        new_top_size = max(1, (cw + 3) // 4) * max(1, (ch + 3) // 4) * bs
        if skip > 0 and 128 + skip + new_top_size <= len(raw):
            hdr = bytearray(raw[:128])
            struct.pack_into("<I", hdr, 12, ch)
            struct.pack_into("<I", hdr, 16, cw)
            struct.pack_into("<I", hdr, 20, new_top_size)
            struct.pack_into("<I", hdr, 28, cm)
            return bytes(hdr) + raw[128 + skip :]

    if dds_tool and (max(w, h) > max_dim or is_uncomp_rgba):
        if is_uncomp_rgba or fourcc in (b"DXT1", b"DXT3", b"DXT5"):
            pid_tag = f"{os.getpid()}_{id(raw)}"
            in_p = os.path.join(tempfile.gettempdir(), f"dds_in_{pid_tag}.dds")
            out_p = os.path.join(tempfile.gettempdir(), f"dds_out_{pid_tag}.dds")
            try:
                with open(in_p, "wb") as f:
                    f.write(raw)
                res = subprocess.run([dds_tool, str(max_dim), in_p, out_p], capture_output=True)
                if res.returncode == 0 and os.path.exists(out_p):
                    out_bytes = open(out_p, "rb").read()
                    if len(out_bytes) >= 128 and out_bytes[:4] == b"DDS ":
                        return out_bytes
            finally:
                for p in (in_p, out_p):
                    try:
                        if os.path.exists(p):
                            os.remove(p)
                    except OSError:
                        pass
    return raw


def wesys_compress_ps3_asset(data: bytes) -> bytes:
    """Compress with official PES 2018 PS3 asset WESYS header (\\x02\\x10\\x01WESYS, matches dt36_ps3.cpk)."""
    comp = zlib.compress(data, 6)
    return b"\x02\x10\x01WESYS" + struct.pack(">II", len(comp), len(data)) + comp


def convert_face_xml_pc_to_ps3(raw: bytes) -> bytes:
    """
    Convert the Base64-encoded binary `FACE` block inside <dif>...</dif> of face.xml
    from Little-Endian PC to Big-Endian PS3 (verified 1:1 against dt36_ps3.cpk/7511/face.xml).
    """
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw

    def _swap_dif(m: re.Match) -> str:
        b64_str = m.group(1)
        clean = re.sub(r"\s+", "", b64_str)
        try:
            blob = bytearray(base64.b64decode(clean))
        except Exception:
            return m.group(0)
        if len(blob) >= 8 and blob[:4] == b"FACE":
            # Check version word at offset 4: LE has 05 00 00 00, BE has 00 00 00 05
            ver_le = struct.unpack("<I", blob[4:8])[0]
            ver_be = struct.unpack(">I", blob[4:8])[0]
            if 0 < ver_le < 0x1000 and ver_be >= 0x1000:
                swap32_range(blob, 4, len(blob))
                b64_new = base64.b64encode(bytes(blob)).decode("ascii")
                # Wrap at 76 chars like official Konami XML
                wrapped = "\n".join(b64_new[i : i + 76] for i in range(0, len(b64_new), 76))
                return f"<dif>\n{wrapped}\n</dif>"
        return m.group(0)

    out = re.sub(r"<dif>(.*?)</dif>", _swap_dif, text, flags=re.S)
    return out.encode("utf-8")


def decompress_crilayla(raw: bytes) -> bytes:
    """Decompress CriWare CRILAYLA LZSS compressed payload (standard CPK compression)."""
    if len(raw) < 16 or raw[:8] != b"CRILAYLA":
        return raw
    uncomp_size, header_offset = struct.unpack("<II", raw[8:16])
    # First 0x100 uncompressed bytes are stored at raw[16 + header_offset : 16 + header_offset + 0x100]
    raw_head = raw[16 + header_offset : 16 + header_offset + 0x100]
    out = bytearray(0x100 + uncomp_size)
    out[: len(raw_head)] = raw_head

    # Bit reader reading backwards from raw[16 + header_offset - 1] down to raw[16]
    src_end = 16 + header_offset
    pos = src_end - 1
    bit_pool = 0
    bits_left = 0

    def get_bits(n: int) -> int:
        nonlocal pos, bit_pool, bits_left
        res = 0
        while n > 0:
            if bits_left == 0:
                bit_pool = raw[pos]
                pos -= 1
                bits_left = 8
            take = min(n, bits_left)
            res = (res << take) | ((bit_pool >> (bits_left - take)) & ((1 << take) - 1))
            bits_left -= take
            n -= take
        return res

    vle_lens = (2, 3, 5, 8)
    out_pos = uncomp_size
    while out_pos > 0:
        if get_bits(1) == 1:
            back_off = get_bits(13) + 3
            match_len = 3
            for vl in vle_lens:
                v = get_bits(vl)
                match_len += v
                if v != (1 << vl) - 1:
                    break
            else:
                while True:
                    v = get_bits(8)
                    match_len += v
                    if v != 255:
                        break
            for _ in range(match_len):
                out_pos -= 1
                out[0x100 + out_pos] = out[0x100 + out_pos + back_off]
                if out_pos == 0:
                    break
        else:
            out_pos -= 1
            out[0x100 + out_pos] = get_bits(8)
    return bytes(out)


def unzlib_any_wesys(raw: bytes) -> bytes:
    """Iteratively decompress CRILAYLA (standard or zero-magic) and/or LE/BE WESYS wrappers."""
    for _ in range(4):
        if len(raw) >= 16 and raw[:8] == b"CRILAYLA":
            raw = decompress_crilayla(raw)
            continue
        if len(raw) >= 0x110 and raw[:8] == b"\x00\x00\x00\x00\x00\x00\x00\x00":
            uncomp_sz, hdr_off = struct.unpack("<II", raw[8:16])
            if uncomp_sz > 0 and 16 + hdr_off + 0x100 == len(raw):
                raw = decompress_crilayla(b"CRILAYLA" + raw[8:])
                continue
        if len(raw) >= 16 and raw[3:8] == b"WESYS":
            c_le, u_le = struct.unpack("<II", raw[8:16])
            c_be, u_be = struct.unpack(">II", raw[8:16])
            decompressed = None
            if 0 < c_le <= len(raw) - 16:
                try:
                    out = zlib.decompress(raw[16 : 16 + c_le])
                    if u_le == 0 or len(out) == u_le:
                        decompressed = out
                except zlib.error:
                    pass
            if decompressed is None and 0 < c_be <= len(raw) - 16:
                try:
                    out = zlib.decompress(raw[16 : 16 + c_be])
                    if u_be == 0 or len(out) == u_be:
                        decompressed = out
                except zlib.error:
                    pass
            if decompressed is not None:
                raw = decompressed
                continue
        break
    return raw


def swap32_range(buf: bytearray, start: int, end: int) -> None:
    """Byte-swap 32-bit words in [start, end) in-place using C-speed array.byteswap()."""
    end_aligned = start + ((end - start) // 4) * 4
    if end_aligned <= start:
        return
    a = array.array("I")
    a.frombytes(buf[start:end_aligned])
    a.byteswap()
    buf[start:end_aligned] = a.tobytes()


def swap16_range(buf: bytearray, start: int, end: int) -> None:
    """Byte-swap 16-bit words in [start, end) in-place using C-speed array.byteswap()."""
    end_aligned = start + ((end - start) // 2) * 2
    if end_aligned <= start:
        return
    a = array.array("H")
    a.frombytes(buf[start:end_aligned])
    a.byteswap()
    buf[start:end_aligned] = a.tobytes()


# Vertex attribute byte sizes & swap granularity by Konami MODEL attr_type
# Verified from hair_d_win32.model (PS3 BE) and face_high_win32.model (PC LE)
ATTR_TYPE_SPEC: Dict[int, Tuple[int, int]] = {
    # type_id: (bytes_per_vertex, element_swap_width)
    0x03: (4, 4),   # 1 x float32
    0x04: (8, 4),   # 2 x float32 (UV / 2-bone weights)
    0x05: (12, 4),  # 3 x float32 (Position / Normal / Tangent)
    0x06: (16, 4),  # 4 x float32 (4-bone weights / Color)
    0x07: (4, 2),   # 2 x float16/int16
    0x08: (4, 1),   # 4 x uint8 (Bone indices: PS3 RSX UB256 reads [b0,b1,b2,b3] -> NO SWAP!)
    0x09: (4, 1),   # 4 x uint8 (Vertex Color RGBA -> NO SWAP)
    0x0A: (4, 1),   # 4 x uint8 (Color RGBA -> NO SWAP)
}


def convert_model_pc_to_ps3(raw: bytes) -> bytes:
    """
    Convert a PES 2017 PC Little-Endian `MODEL` file to PES 2018 PS3 Big-Endian.
    If the file is already PS3 Big-Endian, returns it unchanged.
    """
    if len(raw) < 0x50 or raw[:8] != b"MODEL\x00\x00\x00":
        raise ValueError(f"Not a valid MODEL file (magic={raw[:8]!r})")

    # Already Big-Endian? Ensure platform is non-EdgeGeom BE (0x20000000, unk14=0)
    # unless it's already a native PS3 EdgeGeom model (0x30000000 with unk14=2).
    if struct.unpack(">I", raw[8:12])[0] == 0x10:
        return raw

    if struct.unpack("<I", raw[8:12])[0] != 0x10:
        raise ValueError(f"Unexpected MODEL hdr_off: {raw[8:12].hex()}")

    buf = bytearray(raw)
    base = 0x18
    sec_hdr_sz, n_sec, unk20 = struct.unpack("<III", raw[24:36])
    rel_offs = list(struct.unpack(f"<{n_sec}I", raw[36 : 36 + 4 * n_sec]))
    abs_offs = [base + o for o in rel_offs]
    sorted_abs = sorted(set(abs_offs + [len(raw)]))

    def sec_bounds(idx: int) -> Tuple[int, int]:
        ao = abs_offs[idx]
        nxt = next((x for x in sorted_abs if x > ao), len(raw))
        return ao, nxt

    # 1. Header (+0x08..+0x18 + section offset table)
    # CRITICAL: Standard vertex/index buffers (Sec[1] word[1]/word[2]) MUST use
    # platform=0x20000000 & unk14=0x00000000 (matching Pes2017MultiConverter).
    # Setting 0x30000000 + unk14=2 tells PS3 RSX to read Sony EdgeGeom at word[3] (=0) -> hard freeze!
    struct.pack_into(">I", buf, 0x08, 0x10)
    struct.pack_into(">I", buf, 0x0C, 0x13)  # version 0x13 BE
    buf[0x10:0x14] = b"\x20\x00\x00\x00"     # Standard BE vertex/index buffer (non-EdgeGeom)
    struct.pack_into(">I", buf, 0x14, 0)
    swap32_range(buf, 0x18, 36 + 4 * n_sec)

    # 2. String-table sections: Sec[2] (object names), Sec[5] (bones), Sec[6] (materials)
    # Layout: [hsz(u32), count(u32), stride(u32)] + count * u32 offsets + ASCII strings
    string_sections = {2, 5, 6}
    # First swap all non-Sec[1] sections (leaving ASCII strings in Sec[2,5,6] untouched)
    for sidx in range(n_sec):
        if sidx == 1:
            continue
        s_start, s_end = sec_bounds(sidx)
        if sidx in string_sections:
            hsz, cnt, stride = struct.unpack("<III", raw[s_start : s_start + 12])
            table_end = s_start + hsz + cnt * stride
            swap32_range(buf, s_start, min(table_end, s_end))
        elif sidx == 0:
            # Sec[0] contains bone matrices (type=7, float32) AND per-mesh bone palettes (type=1, uint16!).
            # Swapping uint16 bone palettes as 32-bit swaps adjacent bones (bone[2k] <-> bone[2k+1]) -> lip/neck trails!
            swap32_range(buf, s_start, s_end)
            hsz0, cnt0, str0 = struct.unpack("<III", raw[s_start : s_start + 12])
            for si in range(cnt0):
                sub_off = struct.unpack("<I", raw[s_start + hsz0 + si * str0 : s_start + hsz0 + si * str0 + 4])[0]
                p = s_start + sub_off
                if p + 16 > s_end:
                    continue
                shsz, scnt, sstr, _ = struct.unpack("<4I", raw[p : p + 16])
                for sj in range(scnt):
                    ep = p + shsz + sj * sstr
                    if ep + 12 > s_end:
                        break
                    rel_off, dtype, dcnt = struct.unpack("<3I", raw[ep : ep + 12])
                    if dtype == 1 and dcnt > 0:
                        pal_a = p + rel_off
                        pal_b = min(pal_a + dcnt * 2, s_end)
                        buf[pal_a:pal_b] = raw[pal_a:pal_b]
                        swap16_range(buf, pal_a, pal_b)
        else:
            swap32_range(buf, s_start, s_end)

    # 3. Sec[1]: Vertex/Index buffers + declarations + bboxes.
    # NOTE: Some PC/Blender-exported models place Sec[1] vertex/index buffers AFTER Sec[2..10]
    # (beyond s1_end)! So we swap Sec[1]'s own section block first, then explicitly swap
    # every mesh's vdecl/va/idecl/bbox and every vertex/index buffer at its exact file offset
    # (s1 + rel_off) regardless of whether it lies inside [s1, s1_end) or at the end of the file.
    s1_start, s1_end = sec_bounds(1)
    hsz1, cnt1, stride1 = struct.unpack("<III", raw[s1_start : s1_start + 12])
    # Collect exact buffer regions from raw (still LE)
    buf_regions: List[Tuple[int, int, int]] = []  # (abs_start, abs_end, swap_width)
    struct_regions: List[Tuple[int, int]] = []    # 32-bit descriptor structs that may lie past s1_end

    for bi in range(cnt1):
        eo = s1_start + hsz1 + bi * stride1
        vtype, vdecl_off, idecl_off, zero, bbox_off = struct.unpack("<5I", raw[eo : eo + 20])
        if bbox_off:
            struct_regions.append((s1_start + bbox_off, s1_start + bbox_off + 24))
        vd_abs = s1_start + vdecl_off
        vd_hsz, vd_cnt, vd_str, vd_ptr = struct.unpack("<4I", raw[vd_abs : vd_abs + 16])
        struct_regions.append((vd_abs, vd_abs + vd_hsz + vd_cnt * vd_str))
        for vi in range(vd_cnt):
            vptr = struct.unpack("<I", raw[vd_abs + vd_hsz + vi * vd_str : vd_abs + vd_hsz + vi * vd_str + 4])[0]
            va_abs = s1_start + vptr
            va_hsz, n_attr, attr_str = struct.unpack("<3I", raw[va_abs : va_abs + 12])
            struct_regions.append((va_abs, va_abs + va_hsz + n_attr * attr_str))
            for ai in range(n_attr):
                ao = va_abs + va_hsz + ai * attr_str
                a_off, a_usage, a_type, a_cnt, _ = struct.unpack("<5I", raw[ao : ao + 20])
                if a_type not in ATTR_TYPE_SPEC:
                    raise ValueError(f"Unknown MODEL vertex attr type 0x{a_type:x} (usage=0x{a_usage:x})")
                b_per_vtx, elem_w = ATTR_TYPE_SPEC[a_type]
                a_abs = s1_start + a_off
                buf_regions.append((a_abs, a_abs + a_cnt * b_per_vtx, elem_w))

        id_abs = s1_start + idecl_off
        id_hsz, id_cnt, id_str = struct.unpack("<3I", raw[id_abs : id_abs + 12])
        struct_regions.append((id_abs, id_abs + id_hsz + id_cnt * id_str))
        for ii in range(id_cnt):
            io = id_abs + id_hsz + ii * id_str
            idx_rel, _, _, n_idx, _ = struct.unpack("<5I", raw[io : io + 20])
            idx_abs = s1_start + idx_rel
            buf_regions.append((idx_abs, idx_abs + n_idx * 2, 2))

    # Swap Sec[1] own range as 32-bit words
    swap32_range(buf, s1_start, s1_end)
    # Swap any descriptor structs that live beyond s1_end (restore from raw first to avoid double-swap)
    for st_a, st_b in struct_regions:
        st_b = min(st_b, len(raw))
        buf[st_a:st_b] = raw[st_a:st_b]
        swap32_range(buf, st_a, st_b)
    # Now explicitly write every vertex/index buffer from raw with its exact element swap width!
    for r_start, r_end, elem_w in buf_regions:
        r_end = min(r_end, len(raw))
        buf[r_start:r_end] = raw[r_start:r_end]
        if elem_w == 4:
            swap32_range(buf, r_start, r_end)
        elif elem_w == 2:
            swap16_range(buf, r_start, r_end)
        # elem_w == 1 -> leave raw bytes untouched (4x uint8 bone indices / RGBA vertex colors)

    return bytes(buf)


def verify_be_model(raw: bytes) -> None:
    """Sanity-check converted Big-Endian MODEL vertex positions and triangle indices."""
    if struct.unpack(">I", raw[8:12])[0] != 0x10:
        raise ValueError("MODEL not Big-Endian after conversion")
    # Skip native PS3 EdgeGeom models (0x30000000 with unk14=2)
    if raw[0x10:0x14] == b"\x30\x00\x00\x00":
        return
    nsec = struct.unpack(">I", raw[28:32])[0]
    offs = struct.unpack(f">{nsec}I", raw[36 : 36 + 4 * nsec])
    s1 = 24 + offs[1]
    hsz1, cnt1, str1 = struct.unpack(">3I", raw[s1 : s1 + 12])
    for bi in range(cnt1):
        eo = s1 + hsz1 + bi * str1
        _vtype, vdo, ido, _z, _bbo = struct.unpack(">5I", raw[eo : eo + 20])
        vd = s1 + vdo
        vd_hsz, vd_cnt, vd_str, _ = struct.unpack(">4I", raw[vd : vd + 16])
        vtx_cnt = 0
        for vi in range(vd_cnt):
            vptr = struct.unpack(">I", raw[vd + vd_hsz + vi * vd_str : vd + vd_hsz + vi * vd_str + 4])[0]
            va = s1 + vptr
            vah, na, astr = struct.unpack(">3I", raw[va : va + 12])
            for ai in range(na):
                ao = va + vah + ai * astr
                a_off, a_u, a_t, a_c, _ = struct.unpack(">5I", raw[ao : ao + 20])
                if a_u == 0x02 and a_t == 0x05:
                    vtx_cnt = a_c
                    for k in range(min(a_c, 16)):
                        x, y, zf = struct.unpack(">3f", raw[s1 + a_off + k * 12 : s1 + a_off + (k + 1) * 12])
                        if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(zf) and abs(x) < 10.0 and abs(y) < 10.0 and abs(zf) < 10.0):
                            raise ValueError(f"Bad vertex pos in mesh[{bi}]: {(x, y, zf)}")
        if vtx_cnt > 0:
            ida = s1 + ido
            id_hsz, id_cnt, id_str = struct.unpack(">3I", raw[ida : ida + 12])
            for ii in range(id_cnt):
                io = ida + id_hsz + ii * id_str
                irel, _, _, nidx, _ = struct.unpack(">5I", raw[io : io + 20])
                if nidx > 0:
                    idxs = struct.unpack(f">{nidx}H", raw[s1 + irel : s1 + irel + nidx * 2])
                    if max(idxs) >= vtx_cnt:
                        raise ValueError(f"Bad triangle index max={max(idxs)} >= vtx_cnt={vtx_cnt}")


def convert_face_folder_to_inner_cpk(
    face_dir: str, pid: int, max_dds_dim: int = 512, dds_tool: str = ""
) -> Tuple[str, bytes]:
    """
    Convert all valid PES face files (.model, .xml, .mtl, .dds) in one face folder and pack
    them into a nested mini-CPK matching official Konami dt36_ps3.cpk layout:
      common/character0/model/character/face/real/<pid>.cpk
    """
    rel_prefix = f"common/character0/model/character/face/real/{pid}"
    inner_entries: List[Tuple[str, bytes]] = []
    for fn in sorted(os.listdir(face_dir)):
        low = fn.lower()
        if not low.endswith((".model", ".xml", ".mtl", ".dds")):
            continue
        full_path = os.path.join(face_dir, fn)
        if not os.path.isfile(full_path):
            continue
        raw = open(full_path, "rb").read()
        plain = unzlib_any_wesys(raw)

        if low.endswith(".model"):
            ps3_model = convert_model_pc_to_ps3(plain)
            verify_be_model(ps3_model)
            out_name = fn.replace("_win32.model", "_ps3.model").replace("_WIN32.model", "_ps3.model")
            inner_entries.append((f"{rel_prefix}/{out_name}", wesys_compress_ps3_asset(ps3_model)))
        elif low.endswith(".xml"):
            ps3_xml = convert_face_xml_pc_to_ps3(plain)
            inner_entries.append((f"{rel_prefix}/{fn}", wesys_compress_ps3_asset(ps3_xml)))
        elif low.endswith(".dds"):
            if len(plain) < 128 or plain[:4] != b"DDS ":
                # Skip corrupt / non-DDS placeholder so PS3 RSX never hangs
                continue
            # Specular/roughness/eye maps only need max 256px on PS3 (matches official dt36_ps3.cpk VRAM budget)
            tex_cap = max_dds_dim
            if max_dds_dim > 256 and ("_spe" in low or "specular" in low or low.startswith("eye_")):
                tex_cap = 256
            dds_opt = downsample_dds_mipmaps(plain, max_dim=tex_cap, dds_tool=dds_tool)
            inner_entries.append((f"{rel_prefix}/{fn}", wesys_compress_ps3_asset(dds_opt)))
        elif low.endswith(".mtl"):
            inner_entries.append((f"{rel_prefix}/{fn}", wesys_compress_ps3_asset(plain)))
    if not inner_entries:
        raise ValueError("Empty face folder")
    inner_cpk = build_official_ps3_cpk(inner_entries, align=2048)
    return (f"common/character0/model/character/face/real/{pid}.cpk", inner_cpk)


def _worker_convert_one(args: Tuple[str, int, int, str]) -> Tuple[int, Optional[Tuple[str, bytes]], Optional[str]]:
    fdir, pid, max_dds_dim, dds_tool = args
    try:
        entry = convert_face_folder_to_inner_cpk(fdir, pid, max_dds_dim=max_dds_dim, dds_tool=dds_tool)
        return (pid, entry, None)
    except Exception as ex:
        return (pid, None, str(ex))


def _write_cpk_and_hash(out_path: str, entries: List[Tuple[str, bytes]]) -> Dict[str, object]:
    cpk_bytes = build_official_ps3_cpk(entries, align=2048)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "wb") as f:
        f.write(cpk_bytes)
    return {
        "filename": os.path.basename(out_path),
        "size": len(cpk_bytes),
        "md5": hashlib.md5(cpk_bytes).hexdigest(),
        "sha256": hashlib.sha256(cpk_bytes).hexdigest(),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Convert PES 2017 PC faces -> PES 2018 PS3 CPK(s)")
    parser.add_argument(
        "--src-real",
        default=os.path.join(
            os.path.dirname(__file__), "..", "..", "cpk", "faces_cat1_cat2",
            "common", "character0", "model", "character", "face", "real",
        ),
    )
    parser.add_argument("--ids", default="162114,132933,165696,133543,127544", help="Comma-separated player IDs")
    parser.add_argument("--all", action="store_true", help="Convert ALL folders in --src-real")
    parser.add_argument("--out", default=os.path.join(os.path.dirname(__file__), "..", "..", "cpk", "TEST_5_FACES_PS3.cpk"))
    parser.add_argument("--max-dds", type=int, default=512, help="Max DDS width/height (0=disable)")
    parser.add_argument("--dds-tool", default="", help="Optional path to dds_downsampler.exe for un-mipmapped/RGBA DDS")
    parser.add_argument("--workers", type=int, default=min(os.cpu_count() or 4, 8), help="Parallel worker processes")
    parser.add_argument("--split-mb", type=int, default=0, help="Split output into multi-part Data Pack CPKs of ~N MB each (writes to --out-dir)")
    parser.add_argument("--out-dir", default=os.path.join(os.path.dirname(__file__), "..", "data", "datapack"))
    parser.add_argument("--dp-version", default="9.00", help="Data Pack version string for version_dp.bin & manifest.json")
    parser.add_argument("--start-dlc", type=int, default=901, help="Starting numeric dlc_version for split CPKs (e.g. 901 -> dt80_901E_ps3.cpk)")
    parser.add_argument("--manifest-out", default="", help="Optional path to write Data Pack manifest.json")
    args = parser.parse_args()

    src_real = os.path.abspath(args.src_real)
    if args.all:
        pids = sorted(int(d) for d in os.listdir(src_real) if d.isdigit() and os.path.isdir(os.path.join(src_real, d)))
    else:
        pids = [int(x.strip()) for x in args.ids.split(",") if x.strip()]

    print(f"[1/2] Converting {len(pids)} faces from {src_real} (workers={args.workers}, max_dds={args.max_dds})...", flush=True)
    t0 = time.time()
    errors: List[Tuple[int, str]] = []
    work_items = [(os.path.join(src_real, str(pid)), pid, args.max_dds, args.dds_tool) for pid in pids]

    if args.split_mb > 0:
        out_dir = os.path.abspath(args.out_dir)
        os.makedirs(out_dir, exist_ok=True)
        max_bytes = args.split_mb * 1024 * 1024
        cur_chunk: List[Tuple[str, bytes]] = []
        cur_size = 0
        manifest_files = []
        total_bytes = 0
        ok_faces = 0
        part_idx = 0

        def _flush_chunk(is_last: bool = False) -> None:
            nonlocal cur_chunk, cur_size, total_bytes, part_idx
            if not cur_chunk and not is_last:
                return
            if is_last:
                ver_dp = (args.dp_version.encode("ascii") + b"\x00" * 16)[:16]
                cur_chunk.append(("common/etc/version/version_dp.bin", ver_dp))
            dlc_num = args.start_dlc + part_idx
            fname = f"dt80_{dlc_num}E_ps3.cpk"
            fpath = os.path.join(out_dir, fname)
            info = _write_cpk_and_hash(fpath, cur_chunk)
            info["dlc_version"] = str(dlc_num)
            info["required_program_version"] = 0
            manifest_files.append(info)
            total_bytes += info["size"]
            part_idx += 1
            print(f"      [Part {part_idx}] {fname}: {len(cur_chunk)} entries | {info['size']/1024/1024:.2f} MB | MD5={info['md5']}", flush=True)
            cur_chunk = []
            cur_size = 0

        if args.workers <= 1 or len(work_items) <= 4:
            results_iter = (_worker_convert_one(w) for w in work_items)
            for idx, (pid, entry, err) in enumerate(results_iter, 1):
                if entry is not None:
                    item_sz = ((len(entry[1]) + 2047) // 2048) * 2048
                    if cur_chunk and cur_size + item_sz > max_bytes:
                        _flush_chunk(is_last=False)
                    cur_chunk.append(entry)
                    cur_size += item_sz
                    ok_faces += 1
                else:
                    errors.append((pid, err or "unknown error"))
                if idx % 100 == 0 or idx == len(pids):
                    print(f"      Progress: {idx}/{len(pids)} faces | ok={ok_faces} err={len(errors)} | {time.time()-t0:.1f}s", flush=True)
        else:
            with ProcessPoolExecutor(max_workers=args.workers) as pool:
                for idx, (pid, entry, err) in enumerate(pool.map(_worker_convert_one, work_items, chunksize=4), 1):
                    if entry is not None:
                        item_sz = ((len(entry[1]) + 2047) // 2048) * 2048
                        if cur_chunk and cur_size + item_sz > max_bytes:
                            _flush_chunk(is_last=False)
                        cur_chunk.append(entry)
                        cur_size += item_sz
                        ok_faces += 1
                    else:
                        errors.append((pid, err or "unknown error"))
                    if idx % 100 == 0 or idx == len(pids):
                        print(f"      Progress: {idx}/{len(pids)} faces | ok={ok_faces} err={len(errors)} | {time.time()-t0:.1f}s", flush=True)

        _flush_chunk(is_last=True)
        if errors:
            print(f"      Skipped {len(errors)} invalid faces (first 15): {errors[:15]}", flush=True)

        if args.manifest_out:
            manifest_path = os.path.abspath(args.manifest_out)
            manifest_obj = {
                "enabled": True,
                "version": args.dp_version,
                "files": manifest_files,
            }
            with open(manifest_path, "w", encoding="utf-8") as mf:
                json.dump(manifest_obj, mf, indent=2)
            print(f"      Updated manifest -> {manifest_path} (version={args.dp_version}, {len(manifest_files)} parts)", flush=True)

        print(f"DONE in {time.time()-t0:.1f}s! {ok_faces}/{len(pids)} faces -> {part_idx} CPK parts ({total_bytes/1024/1024:.2f} MB total)", flush=True)
    else:
        all_entries: List[Tuple[str, bytes]] = []
        if args.workers <= 1 or len(work_items) <= 4:
            for idx, (pid, entry, err) in enumerate((_worker_convert_one(w) for w in work_items), 1):
                if entry is not None:
                    all_entries.append(entry)
                else:
                    errors.append((pid, err or "unknown error"))
                if idx % 100 == 0 or idx == len(pids):
                    print(f"      Progress: {idx}/{len(pids)} faces | ok={len(all_entries)} err={len(errors)} | {time.time()-t0:.1f}s", flush=True)
        else:
            with ProcessPoolExecutor(max_workers=args.workers) as pool:
                for idx, (pid, entry, err) in enumerate(pool.map(_worker_convert_one, work_items, chunksize=4), 1):
                    if entry is not None:
                        all_entries.append(entry)
                    else:
                        errors.append((pid, err or "unknown error"))
                    if idx % 100 == 0 or idx == len(pids):
                        print(f"      Progress: {idx}/{len(pids)} faces | ok={len(all_entries)} err={len(errors)} | {time.time()-t0:.1f}s", flush=True)

        if errors:
            print(f"      Skipped {len(errors)} invalid faces (first 15): {errors[:15]}", flush=True)
        out_cpk = os.path.abspath(args.out)
        print(f"[2/2] Packing CriWare CPK v7 (official 18-col PS3 header) -> {out_cpk}...", flush=True)
        info = _write_cpk_and_hash(out_cpk, all_entries)
        print(
            f"DONE in {time.time()-t0:.1f}s! {len(all_entries)}/{len(pids)} faces "
            f"-> {out_cpk} ({info['size']:,} B / {info['size']/1024/1024:.2f} MB, MD5={info['md5']})"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
