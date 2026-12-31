"""
Build Optimized PS3 RAM-Safe Data Pack 12.00:
  1. Re-optimizes all 2,724 converted PS3 faces (from DP 10.00 CPKs) to Konami PS3 VRAM budget:
       - face.dds -> 512x512 DXT1 (170 KB, exact match to Konami dt36_ps3.cpk)
       - face_normal.dds -> 256x256 DXT5 (85 KB, 4x smaller VRAM)
       - face_specular_roughness.dds -> 256x256 DXT1 (43 KB, 4-8x smaller VRAM)
       - hair_col / hair_parts_col -> 256x256 DXT5 (<=85 KB, 4x smaller VRAM)
       - hair_spe / hair_parts_spe -> 128x128 DXT1 (11 KB)
       - eye_* / face_eyelash / other -> <=128x128 (<=21 KB)
       - Prunes extreme >3.0 MB raw-model modder outliers to prevent PS3 heap fragmentation after 3+ matches
  2. Re-optimizes DP 11.00 (Team Names + Logos + Kits + Balls):
       - Drops corrupt 0x0 DDS files (a0146g1.dds, u5189p2_mask.dds)
       - Caps kit textures to official PS3 512x512 (DXT1 for opaque jerseys, preserves alpha for masks/numbers)
  3. Builds eFootball 2025/2026 Miniprofiles (common/render/symbol/player/player0.cpk):
       - Converts all matching 180x180 PNGs from cpk/MiniProfile eFootball/Player/ into exact Konami PS3
         128x128 DXT5 (16,512 B) DDS via multi-threaded C# dds_downsampler.exe
       - Merges with non-overlapping legacy minifaces from dt15_ps3.cpk/player0.cpk
  4. Writes clean multi-part official PS3 CPKs + manifest.json (version 12.00).
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from typing import Dict, List, Set, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_live_update import build_utf, parse_utf, read_cpk_files, wesys_decompress
from convert_faces_pc_to_ps3 import (
    build_official_ps3_cpk,
    unzlib_any_wesys,
    wesys_compress_ps3_asset,
)


def build_official_ps3_cpk_ex(files: List[Tuple[str, bytes, int]], align: int = 2048) -> bytes:
    """Official 18-col PS3 CPK builder supporting explicit ExtractSize (for preserving CRILAYLA entries)."""
    def pad_to(n: int, a: int) -> int:
        return ((n + a - 1) // a) * a

    def split_key(item: Tuple[str, bytes, int]) -> Tuple[str, str]:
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
            "ExtractSize": it[2],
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
    total_packed = 0
    total_extract = 0
    for idx, (rp, raw, ext_sz) in enumerate(sorted_files):
        dn, fn = split_key((rp, raw, ext_sz))
        rel_off = content_rel_start + len(content_buf)
        content_buf.extend(raw)
        total_packed += len(raw)
        total_extract += ext_sz
        pl = pad_to(len(content_buf), align)
        if pl > len(content_buf):
            content_buf.extend(b"\x00" * (pl - len(content_buf)))
        toc_rows.append({
            "DirName": dn,
            "FileName": fn,
            "FileSize": len(raw),
            "ExtractSize": ext_sz,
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
            "EnabledPackedSize": total_packed,
            "EnabledDataSize": total_extract,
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


def face_dds_policy(fn_lower: str) -> Tuple[int, bool]:
    """Return (max_dim, force_dxt1) matching Konami PS3 VRAM budget."""
    if fn_lower == "face.dds":
        return (512, True)
    if fn_lower == "face_normal.dds":
        return (256, False)
    if "specular" in fn_lower or fn_lower.endswith("_spe.dds"):
        return (256 if fn_lower.startswith("face_") else 128, True)
    if fn_lower in ("hair_col.dds", "hair_parts_col.dds"):
        return (256, False)
    if fn_lower.startswith("eye_") or "eyelash" in fn_lower:
        return (128, False)
    return (256, False)


def kit_dds_policy(fn_lower: str) -> Tuple[int, bool]:
    """Return (max_dim, force_dxt1) for uniform textures: 512px PS3 HD, DXT1 for opaque main jerseys."""
    # Main jersey/GK textures without alpha suffixes: u0109p1.dds, u0109g1.dds, u0109p2.dds
    if re.match(r"^[ua]\d{4}[pg]\d+\.dds$", fn_lower):
        return (512, True)
    # Keep mask/back/leg/name alpha intact, cap to 512px
    return (512, False)


def write_cpk_entry(out_dir: str, dlc_num: int, entries: List[Tuple[str, bytes]]) -> Dict[str, object]:
    fname = f"dt80_{dlc_num}E_ps3.cpk"
    fpath = os.path.join(out_dir, fname)
    cpk_bytes = build_official_ps3_cpk(entries, align=2048)
    with open(fpath, "wb") as f:
        f.write(cpk_bytes)
    return {
        "filename": fname,
        "size": len(cpk_bytes),
        "md5": hashlib.md5(cpk_bytes).hexdigest(),
        "sha256": hashlib.sha256(cpk_bytes).hexdigest(),
        "dlc_version": str(dlc_num),
        "required_program_version": 0,
    }


def build_miniface_player0_cpk(
    dt10_path: str, livedata_path: str, dt15_path: str, png_dir: str, dds_tool: str, work_dir: str
) -> Tuple[bytes, int, int]:
    """Build merged common/render/symbol/player/player0.cpk (eFootball 2025/2026 + legacy dt15 fallback)."""
    # 1. Collect all active PIDs in PES 2018 (slot 0 + slots 1..6) + Live Update
    f10 = read_cpk_files(dt10_path)
    active_pids: Set[int] = set()
    for pkey in [k for k in f10 if re.match(r"^common/etc/pesdb/Player[1-6]?\.bin$", k)]:
        if len(f10[pkey]) > 16:
            pb = wesys_decompress(f10[pkey])
            for o in range(0, len(pb), 192):
                active_pids.add(struct.unpack(">I", pb[o + 8 : o + 12])[0])
    flu = read_cpk_files(livedata_path)
    plu = wesys_decompress(flu["Player.bin"])
    for o in range(0, len(plu), 192):
        active_pids.add(struct.unpack(">I", plu[o + 8 : o + 12])[0])

    # 2. Match exact <pid>_.png (or AFC CL <0x1000000|pid>_.png fallback) from MiniProfile eFootball/Player
    mini_out_dir = os.path.join(work_dir, "mini_dds")
    os.makedirs(mini_out_dir, exist_ok=True)
    png_map: Dict[int, str] = {}
    for fn in os.listdir(png_dir):
        m = re.match(r"^(\d+)_\.png$", fn)
        if m:
            png_map[int(m.group(1))] = fn
    tsv_lines = []
    matched_pids: List[int] = []
    for pid in sorted(active_pids):
        fn = png_map.get(pid) or png_map.get(0x1000000 | pid)
        if fn:
            src_png = os.path.join(png_dir, fn)
            dst_dds = os.path.join(mini_out_dir, f"player_{pid}.dds")
            tsv_lines.append(f"{src_png}\t{dst_dds}")
            matched_pids.append(pid)

    tsv_path = os.path.join(work_dir, "mini_batch.tsv")
    with open(tsv_path, "w", encoding="utf-8") as tf:
        tf.write("\n".join(tsv_lines))

    print(f"      Converting {len(matched_pids)} eFootball PNGs -> 128x128 DXT5 PS3 DDS...", flush=True)
    res = subprocess.run([dds_tool, "pngbatch", tsv_path], capture_output=True, text=True, check=True)
    print("      " + res.stdout.strip(), flush=True)

    # 3. Read legacy player0.cpk from dt15_ps3.cpk (preserve CRILAYLA bytes for non-overlapping players)
    f15 = read_cpk_files(dt15_path)
    p0_raw = f15["common/render/symbol/player/player0.cpk"]
    hsz = struct.unpack("<I", p0_raw[8:12])[0]
    _, hrows = parse_utf(p0_raw[16 : 16 + hsz])
    to = hrows[0]["TocOffset"]
    _, trows = parse_utf(p0_raw[to + 16 : to + 16 + struct.unpack("<I", p0_raw[to + 8 : to + 12])[0]])

    merged: Dict[str, Tuple[bytes, int]] = {}
    legacy_kept = 0
    for tr in trows:
        path = f"{tr['DirName']}/{tr['FileName']}"
        blob = p0_raw[to + tr["FileOffset"] : to + tr["FileOffset"] + tr["FileSize"]]
        merged[path] = (blob, int(tr["ExtractSize"]))
        legacy_kept += 1

    ef_added = 0
    for pid in matched_pids:
        dds_p = os.path.join(mini_out_dir, f"player_{pid}.dds")
        if os.path.exists(dds_p):
            data = open(dds_p, "rb").read()
            if len(data) == 16512 and data[:4] == b"DDS ":
                merged[f"common/render/symbol/player/player_{pid}.dds"] = (data, 16512)
                ef_added += 1

    cpk_items = [(k, v[0], v[1]) for k, v in merged.items()]
    p0_cpk = build_official_ps3_cpk_ex(cpk_items, align=2048)
    return p0_cpk, ef_added, len(merged)


def main() -> int:
    parser = argparse.ArgumentParser(description="Build PS3 RAM-Optimized Data Pack 12.00 (Faces + Kits/Logos + Miniprofiles)")
    parser.add_argument("--dp-dir", default=r"pes2018_server-master\back-end\data\datapack")
    parser.add_argument("--dt10", default=r"pes2018_server-master\decrypted file\dt10_ps3.dat")
    parser.add_argument("--livedata", default=r"pes2018_server-master\back-end\data\livedata\LIVE00000000")
    parser.add_argument("--dt15", default=r"pes2018_server-master\cpk\OPTION FILE PES 2018 - BLUS31612 - v1.00 - TA\USRDIR_dt15_ps3.cpk")
    parser.add_argument("--png-dir", default=r"pes2018_server-master\cpk\MiniProfile eFootball\Player")
    parser.add_argument("--dds-tool", default=r"C:\Users\ZEA\.gemini\antigravity\brain\747aef69-2d21-412f-8a1e-f125278ed0fa\scratch\dds_downsampler.exe")
    parser.add_argument("--max-mdl-kb", type=int, default=3000, help="Skip extreme raw .model faces above N KB (default 3000 KB)")
    parser.add_argument("--split-mb", type=int, default=450)
    parser.add_argument("--start-dlc", type=int, default=1201)
    parser.add_argument("--dp-version", default="12.00")
    args = parser.parse_args()

    t0 = time.time()
    dp_dir = os.path.abspath(args.dp_dir)
    work_dir = tempfile.mkdtemp(prefix="pes18_dp12_")
    print(f"Temp work dir: {work_dir}", flush=True)

    try:
        manifest_files = []
        dlc_cursor = args.start_dlc

        # =====================================================================
        # STEP 1: Re-optimize all 2,724 faces from dt80_1001..1010E_ps3.cpk
        # =====================================================================
        src_face_cpks = sorted(
            os.path.join(dp_dir, fn)
            for fn in os.listdir(dp_dir)
            if re.match(r"^dt80_10(0[1-9]|10)E_ps3\.cpk$", fn)
        )
        print(f"[1/4] Optimizing faces from {len(src_face_cpks)} existing DP 10.00 CPK parts...", flush=True)
        face_chunk: List[Tuple[str, bytes]] = []
        face_chunk_sz = 0
        max_bytes = args.split_mb * 1024 * 1024
        total_faces_ok = 0
        total_faces_skipped_heavy = 0
        raw_dds_sum = 0
        raw_mdl_sum = 0
        face_cpk_sizes = []

        for part_i, cpk_path in enumerate(src_face_cpks, 1):
            p_work = os.path.join(work_dir, f"fpart_{part_i}")
            os.makedirs(p_work, exist_ok=True)
            # Parse all inner face CPKs in this part and stage DDS needing conversion
            faces_data = []  # list of (outer_path, items_dict, dds_job_map)
            tsv_lines = []
            job_idx = 0

            with open(cpk_path, "rb") as f:
                f.seek(2048)
                th = f.read(16)
                tsz = struct.unpack("<I", th[8:12])[0]
                _, rows = parse_utf(f.read(tsz))
                for r in rows:
                    if not r["FileName"].endswith(".cpk"):
                        continue
                    outer_path = f"{r['DirName']}/{r['FileName']}"
                    f.seek(2048 + r["FileOffset"])
                    icpk = f.read(r["FileSize"])
                    itoc_sz = struct.unpack("<I", icpk[2048 + 8 : 2048 + 12])[0]
                    _, irows = parse_utf(icpk[2048 + 16 : 2048 + 16 + itoc_sz])

                    items: List[Tuple[str, bytes, bool]] = []  # (path, compressed_bytes, is_dds)
                    mdl_bytes = 0
                    dds_jobs: Dict[str, str] = {}  # inner_path -> out_dds_file
                    for ir in irows:
                        ip = f"{ir['DirName']}/{ir['FileName']}"
                        comp_blob = icpk[2048 + ir["FileOffset"] : 2048 + ir["FileOffset"] + ir["FileSize"]]
                        low = ir["FileName"].lower()
                        if low.endswith(".model"):
                            plain = unzlib_any_wesys(comp_blob)
                            mdl_bytes += len(plain)
                            items.append((ip, comp_blob, False))
                        elif low.endswith(".dds"):
                            plain = unzlib_any_wesys(comp_blob)
                            if len(plain) < 128 or plain[:4] != b"DDS ":
                                continue
                            h, w = struct.unpack_from("<2I", plain, 12)
                            if w == 0 or h == 0:
                                continue
                            max_d, force_dxt1 = face_dds_policy(low)
                            fourcc = plain[84:88]
                            if max(w, h) > max_d or (force_dxt1 and fourcc != b"DXT1"):
                                in_f = os.path.join(p_work, f"in_{job_idx}.dds")
                                out_f = os.path.join(p_work, f"out_{job_idx}.dds")
                                with open(in_f, "wb") as df:
                                    df.write(plain)
                                tsv_lines.append(f"{max_d}\t{1 if force_dxt1 else 0}\t{in_f}\t{out_f}")
                                dds_jobs[ip] = out_f
                                job_idx += 1
                            else:
                                raw_dds_sum += len(plain)
                            items.append((ip, comp_blob, True))
                        else:
                            items.append((ip, comp_blob, False))

                    if mdl_bytes > args.max_mdl_kb * 1024:
                        total_faces_skipped_heavy += 1
                        continue
                    raw_mdl_sum += mdl_bytes
                    faces_data.append((outer_path, items, dds_jobs))

            if tsv_lines:
                tsv_p = os.path.join(p_work, "dds.tsv")
                with open(tsv_p, "w", encoding="utf-8") as tf:
                    tf.write("\n".join(tsv_lines))
                subprocess.run([args.dds_tool, "ddsbatch", tsv_p], capture_output=True, text=True, check=True)

            # Rebuild inner CPKs for this part and stream into outer chunks
            for outer_path, items, dds_jobs in faces_data:
                new_inner = []
                for ip, comp_blob, is_dds in items:
                    if is_dds and ip in dds_jobs and os.path.exists(dds_jobs[ip]):
                        opt_dds = open(dds_jobs[ip], "rb").read()
                        raw_dds_sum += len(opt_dds)
                        new_inner.append((ip, wesys_compress_ps3_asset(opt_dds)))
                    else:
                        new_inner.append((ip, comp_blob))
                icpk_new = build_official_ps3_cpk(new_inner, align=2048)
                face_cpk_sizes.append(len(icpk_new))
                item_sz = ((len(icpk_new) + 2047) // 2048) * 2048
                if face_chunk and face_chunk_sz + item_sz > max_bytes:
                    info = write_cpk_entry(dp_dir, dlc_cursor, face_chunk)
                    manifest_files.append(info)
                    print(f"      Wrote {info['filename']} ({len(face_chunk)} faces, {info['size']/1048576:.2f} MB) | {time.time()-t0:.1f}s", flush=True)
                    dlc_cursor += 1
                    face_chunk = []
                    face_chunk_sz = 0
                face_chunk.append((outer_path, icpk_new))
                face_chunk_sz += item_sz
                total_faces_ok += 1

            shutil.rmtree(p_work, ignore_errors=True)
            print(f"      Processed source part {part_i}/{len(src_face_cpks)} | faces_ok={total_faces_ok} skipped_heavy={total_faces_skipped_heavy} | {time.time()-t0:.1f}s", flush=True)

        if face_chunk:
            info = write_cpk_entry(dp_dir, dlc_cursor, face_chunk)
            manifest_files.append(info)
            print(f"      Wrote {info['filename']} ({len(face_chunk)} faces, {info['size']/1048576:.2f} MB) | {time.time()-t0:.1f}s", flush=True)
            dlc_cursor += 1

        face_cpk_sizes.sort()
        print(
            f"      Faces summary: {total_faces_ok} faces (skipped {total_faces_skipped_heavy} >{args.max_mdl_kb}KB MDL), "
            f"avg rawDDS={raw_dds_sum//max(1,total_faces_ok)//1024}KB, avg rawMDL={raw_mdl_sum//max(1,total_faces_ok)//1024}KB, "
            f"median CPK={face_cpk_sizes[len(face_cpk_sizes)//2]//1024}KB, max CPK={face_cpk_sizes[-1]//1024}KB",
            flush=True,
        )

        # =====================================================================
        # STEP 2: Re-optimize DP 11.00 (Team Names + Logos + 512px Kits + Balls)
        # =====================================================================
        dp11_path = os.path.join(dp_dir, "dt80_1011E_ps3.cpk")
        print(f"[2/4] Optimizing Kits/Logos/Team.bin from {os.path.basename(dp11_path)} (512px PS3 kit cap + strip corrupt DDS)...", flush=True)
        k_work = os.path.join(work_dir, "kits")
        os.makedirs(k_work, exist_ok=True)
        f11 = read_cpk_files(dp11_path)
        kit_entries: List[Tuple[str, bytes]] = []
        kit_tsv = []
        kit_jobs: Dict[str, str] = {}
        bad_dds_dropped = 0
        kidx = 0
        for path, raw in f11.items():
            if path == "common/etc/version/version_dp.bin":
                continue
            low = os.path.basename(path).lower()
            if "/uniform/texture/" in path and low.endswith(".dds"):
                plain = unzlib_any_wesys(raw)
                if len(plain) < 128 or plain[:4] != b"DDS ":
                    bad_dds_dropped += 1
                    continue
                h, w = struct.unpack_from("<2I", plain, 12)
                if w == 0 or h == 0:
                    bad_dds_dropped += 1
                    continue
                max_d, force_dxt1 = kit_dds_policy(low)
                fourcc = plain[84:88]
                if max(w, h) > max_d or (force_dxt1 and fourcc != b"DXT1"):
                    in_f = os.path.join(k_work, f"kin_{kidx}.dds")
                    out_f = os.path.join(k_work, f"kout_{kidx}.dds")
                    with open(in_f, "wb") as df:
                        df.write(plain)
                    kit_tsv.append(f"{max_d}\t{1 if force_dxt1 else 0}\t{in_f}\t{out_f}")
                    kit_jobs[path] = out_f
                    kidx += 1
            kit_entries.append((path, raw))

        if kit_tsv:
            ktsv_p = os.path.join(k_work, "kits.tsv")
            with open(ktsv_p, "w", encoding="utf-8") as tf:
                tf.write("\n".join(kit_tsv))
            res = subprocess.run([args.dds_tool, "ddsbatch", ktsv_p], capture_output=True, text=True, check=True)
            print("      " + res.stdout.strip(), flush=True)

        final_kit_entries = []
        for path, raw in kit_entries:
            if path in kit_jobs and os.path.exists(kit_jobs[path]):
                opt_dds = open(kit_jobs[path], "rb").read()
                final_kit_entries.append((path, wesys_compress_ps3_asset(opt_dds)))
            else:
                final_kit_entries.append((path, raw))

        kit_info = write_cpk_entry(dp_dir, dlc_cursor, final_kit_entries)
        manifest_files.append(kit_info)
        print(
            f"      Wrote {kit_info['filename']} ({len(final_kit_entries)} entries, {kit_info['size']/1048576:.2f} MB, "
            f"dropped {bad_dds_dropped} corrupt DDS, optimized {len(kit_jobs)} kit DDS) | {time.time()-t0:.1f}s",
            flush=True,
        )
        dlc_cursor += 1
        shutil.rmtree(k_work, ignore_errors=True)

        # =====================================================================
        # STEP 3: Build eFootball 2025/2026 Miniprofiles (player0.cpk) + version_dp.bin
        # =====================================================================
        print("[3/4] Building eFootball 2025/2026 Miniprofiles (player0.cpk)...", flush=True)
        p0_cpk, ef_cnt, total_mini = build_miniface_player0_cpk(
            args.dt10, args.livedata, args.dt15, args.png_dir, args.dds_tool, work_dir
        )
        ver_dp = (args.dp_version.encode("ascii") + b"\x00" * 16)[:16]
        mini_info = write_cpk_entry(
            dp_dir,
            dlc_cursor,
            [
                ("common/render/symbol/player/player0.cpk", p0_cpk),
                ("common/etc/version/version_dp.bin", ver_dp),
            ],
        )
        manifest_files.append(mini_info)
        print(
            f"      Wrote {mini_info['filename']} ({ef_cnt} new eFootball + legacy = {total_mini} minifaces, "
            f"{mini_info['size']/1048576:.2f} MB) | {time.time()-t0:.1f}s",
            flush=True,
        )

        # =====================================================================
        # STEP 4: Write manifest.json v12.00
        # =====================================================================
        manifest_path = os.path.join(dp_dir, "manifest.json")
        with open(manifest_path, "w", encoding="utf-8") as mf:
            json.dump({"enabled": True, "version": args.dp_version, "files": manifest_files}, mf, indent=2)

        total_mb = sum(int(x["size"]) for x in manifest_files) / 1048576
        print(
            f"[4/4] DONE in {time.time()-t0:.1f}s! Data Pack {args.dp_version}: "
            f"{len(manifest_files)} parts ({total_mb:.2f} MB total) -> {manifest_path}",
            flush=True,
        )
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
