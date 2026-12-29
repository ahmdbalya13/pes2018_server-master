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
import base64
import os
import re
import struct
import sys
import time
import zlib
from typing import Dict, List, Set, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_live_update import build_cpk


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
    """Iteratively decompress CRILAYLA and/or LE/BE WESYS wrappers if present."""
    for _ in range(4):
        if len(raw) >= 16 and raw[:8] == b"CRILAYLA":
            raw = decompress_crilayla(raw)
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
    """Byte-swap 32-bit words in [start, end) in-place."""
    end_aligned = start + ((end - start) // 4) * 4
    for pos in range(start, end_aligned, 4):
        b0, b1, b2, b3 = buf[pos], buf[pos + 1], buf[pos + 2], buf[pos + 3]
        buf[pos], buf[pos + 1], buf[pos + 2], buf[pos + 3] = b3, b2, b1, b0


def swap16_range(buf: bytearray, start: int, end: int) -> None:
    """Byte-swap 16-bit words in [start, end) in-place."""
    end_aligned = start + ((end - start) // 2) * 2
    for pos in range(start, end_aligned, 2):
        buf[pos], buf[pos + 1] = buf[pos + 1], buf[pos]


# Vertex attribute byte sizes & swap granularity by Konami MODEL attr_type
# Verified from hair_d_win32.model (PS3 BE) and face_high_win32.model (PC LE)
ATTR_TYPE_SPEC: Dict[int, Tuple[int, int]] = {
    # type_id: (bytes_per_vertex, element_swap_width)
    0x03: (4, 4),   # 1 x float32
    0x04: (8, 4),   # 2 x float32 (UV / 2-bone weights)
    0x05: (12, 4),  # 3 x float32 (Position / Normal / Tangent)
    0x06: (16, 4),  # 4 x float32 (4-bone weights / Color)
    0x07: (4, 2),   # 2 x float16/int16
    0x08: (4, 1),   # 4 x uint8 (Bone indices -> NO SWAP)
    0x09: (8, 2),   # 4 x float16/int16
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
    for sidx in range(n_sec):
        s_start, s_end = sec_bounds(sidx)
        if sidx in string_sections:
            hsz, cnt, stride = struct.unpack("<III", raw[s_start : s_start + 12])
            # Swap header + offset table ONLY (keep ASCII strings untouched)
            table_end = s_start + hsz + cnt * stride
            swap32_range(buf, s_start, min(table_end, s_end))
        elif sidx == 1:
            # Sec[1]: Vertex/Index buffers + declarations + bboxes
            # First parse ALL buffer regions while raw is still LE, then mark non-u32 ranges
            hsz1, cnt1, stride1 = struct.unpack("<III", raw[s_start : s_start + 12])
            # Track ranges inside Sec[1] that need special handling: (start, end, swap_width)
            special_ranges: List[Tuple[int, int, int]] = []
            for bi in range(cnt1):
                eo = s_start + hsz1 + bi * stride1
                vtype, vdecl_off, idecl_off, zero, bbox_off = struct.unpack("<5I", raw[eo : eo + 20])
                vd_abs = s_start + vdecl_off
                _, _, _, vd_ptr = struct.unpack("<4I", raw[vd_abs : vd_abs + 16])
                va_abs = s_start + vd_ptr
                va_hsz, n_attr, attr_str = struct.unpack("<3I", raw[va_abs : va_abs + 12])
                for ai in range(n_attr):
                    ao = va_abs + va_hsz + ai * attr_str
                    a_off, a_usage, a_type, a_cnt, _ = struct.unpack("<5I", raw[ao : ao + 20])
                    if a_type not in ATTR_TYPE_SPEC:
                        raise ValueError(f"Unknown MODEL vertex attr type 0x{a_type:x} (usage=0x{a_usage:x})")
                    b_per_vtx, elem_w = ATTR_TYPE_SPEC[a_type]
                    if elem_w != 4:
                        a_abs = s_start + a_off
                        special_ranges.append((a_abs, a_abs + a_cnt * b_per_vtx, elem_w))
                # Index buffer (uint16 -> swap 2-byte)
                id_abs = s_start + idecl_off
                _, _, _, idx_rel, _, _, n_idx, _ = struct.unpack("<8I", raw[id_abs : id_abs + 32])
                idx_abs = s_start + idx_rel
                special_ranges.append((idx_abs, idx_abs + n_idx * 2, 2))

            # Swap entire Sec[1] as 32-bit words, then restore/fix special ranges from raw!
            swap32_range(buf, s_start, s_end)
            for r_start, r_end, elem_w in special_ranges:
                r_end = min(r_end, s_end)
                buf[r_start:r_end] = raw[r_start:r_end]
                if elem_w == 2:
                    swap16_range(buf, r_start, r_end)
                # elem_w == 1 -> leave raw bytes untouched (4x uint8 bone indices)
        else:
            # Sec[0], Sec[3], Sec[4], Sec[7], Sec[8], Sec[9], Sec[10]: all 32-bit values
            swap32_range(buf, s_start, s_end)

    return bytes(buf)


def convert_face_folder_to_inner_cpk(face_dir: str, pid: int) -> Tuple[str, bytes]:
    """
    Convert all files in one face folder and pack them into a nested mini-CPK
    matching official Konami dt36_ps3.cpk layout:
      common/character0/model/character/face/real/<pid>.cpk
    """
    rel_prefix = f"common/character0/model/character/face/real/{pid}"
    inner_entries: List[Tuple[str, bytes]] = []
    for fn in sorted(os.listdir(face_dir)):
        low = fn.lower()
        if low.endswith(".url") or low == "log.txt":
            continue
        raw = open(os.path.join(face_dir, fn), "rb").read()
        plain = unzlib_any_wesys(raw)

        if low.endswith(".model"):
            ps3_model = convert_model_pc_to_ps3(plain)
            out_name = fn.replace("_win32.model", "_ps3.model").replace("_WIN32.model", "_ps3.model")
            inner_entries.append((f"{rel_prefix}/{out_name}", wesys_compress_ps3_asset(ps3_model)))
        elif low.endswith(".xml"):
            ps3_xml = convert_face_xml_pc_to_ps3(plain)
            inner_entries.append((f"{rel_prefix}/{fn}", wesys_compress_ps3_asset(ps3_xml)))
        elif low.endswith((".dds", ".mtl")):
            inner_entries.append((f"{rel_prefix}/{fn}", wesys_compress_ps3_asset(plain)))
        else:
            inner_entries.append((f"{rel_prefix}/{fn}", raw))
    inner_cpk = build_cpk(inner_entries, align=2048, toc_first=True, sorted_toc=True)
    return (f"common/character0/model/character/face/real/{pid}.cpk", inner_cpk)


def main() -> int:
    parser = argparse.ArgumentParser(description="Convert PES 2017 PC faces -> PES 2018 PS3 CPK")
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
    args = parser.parse_args()

    src_real = os.path.abspath(args.src_real)
    out_cpk = os.path.abspath(args.out)

    if args.all:
        pids = sorted(int(d) for d in os.listdir(src_real) if d.isdigit() and os.path.isdir(os.path.join(src_real, d)))
    else:
        pids = [int(x.strip()) for x in args.ids.split(",") if x.strip()]

    print(f"[1/2] Converting {len(pids)} faces from {src_real}...")
    t0 = time.time()
    all_entries: List[Tuple[str, bytes]] = []
    ok_faces = 0
    errors = []

    for idx, pid in enumerate(pids, 1):
        fdir = os.path.join(src_real, str(pid))
        if not os.path.isdir(fdir):
            errors.append((pid, "folder not found"))
            continue
        try:
            entry = convert_face_folder_to_inner_cpk(fdir, pid)
            all_entries.append(entry)
            ok_faces += 1
        except Exception as ex:
            errors.append((pid, str(ex)))
        if idx % 100 == 0 or idx == len(pids):
            print(f"      Progress: {idx}/{len(pids)} faces | {len(all_entries)} files | {time.time()-t0:.1f}s", flush=True)

    if errors:
        print(f"      Warnings ({len(errors)}): {errors[:10]}")

    print(f"[2/2] Packing CriWare CPK v7 (TocOffset=2048, Sorted=1) -> {out_cpk}...")
    cpk_bytes = build_cpk(all_entries, align=2048, toc_first=True, sorted_toc=True)
    os.makedirs(os.path.dirname(out_cpk), exist_ok=True)
    with open(out_cpk, "wb") as f:
        f.write(cpk_bytes)

    print(
        f"DONE in {time.time()-t0:.1f}s! {ok_faces}/{len(pids)} faces ({len(all_entries)} files) "
        f"-> {out_cpk} ({len(cpk_bytes):,} B / {len(cpk_bytes)/1024/1024:.2f} MB)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
