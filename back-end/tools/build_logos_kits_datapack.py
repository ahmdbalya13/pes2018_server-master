"""
Build Server-Side Data Pack CPK for Real Club Names (Team.bin), Logos (dt15), Kits (dt34), and Balls.

Combines:
  1. Licensed Team.bin built from dt10_ps3.dat (renaming unlicensed clubs using Konami's internal
     real names + clean overrides, updating 3-letter scoreboard codes, and setting bit 0x40
     license flag for every team that has *_realUni.bin in dt34_ps3.cpk).
  2. Real Club & Competition Logos from USRDIR_dt15_ps3.cpk (flag/ + emblemLc/), automatically
     aliasing emblem_XXXX_f[_l].png -> emblem_XXXX_r[_l].png so licensed teams always load them.
  3. Match Balls from USRDIR_dt15_ps3.cpk (common/render/model/ball/).
  4. Real Kits/Uniforms from USRDIR_dt34_ps3.cpk (uniform/team/ + uniform/texture/), optionally
     capping >1024px DDS kit textures to official PS3 1024x1024 for PS3 RAM safety.
  5. Embeds common/etc/version/version_dp.bin and updates back-end/data/datapack/manifest.json.
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
import os
import struct
import sys
import time
from typing import Dict, List, Set, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_live_update import read_cpk_files
from convert_faces_pc_to_ps3 import (
    build_official_ps3_cpk,
    downsample_dds_mipmaps,
    unzlib_any_wesys,
    wesys_compress_ps3_asset,
)

# Clean display name & 3-letter scoreboard overrides for major unlicensed clubs
CLUB_NAME_OVERRIDES: Dict[int, Tuple[str, str]] = {
    100: ("MANCHESTER UNITED", "MUN"),
    102: ("CHELSEA FC", "CHE"),
    104: ("LEEDS UNITED", "LEE"),
    105: ("WEST HAM UNITED", "WHU"),
    106: ("NEWCASTLE UNITED", "NEW"),
    107: ("ASTON VILLA", "AVL"),
    109: ("REAL MADRID", "RMA"),
    111: ("DEPORTIVO LA CORUÑA", "DEP"),
    120: ("JUVENTUS FC", "JUV"),
    123: ("PARMA CALCIO", "PAR"),
    173: ("MANCHESTER CITY", "MCI"),
    177: ("EVERTON FC", "EVE"),
    179: ("TOTTENHAM HOTSPUR", "TOT"),
    187: ("BRESCIA CALCIO", "BRE"),
    194: ("REAL BETIS", "BET"),
    195: ("CELTA VIGO", "CEL"),
    196: ("REAL SOCIEDAD", "RSO"),
    201: ("BIRMINGHAM CITY", "BIR"),
    202: ("BOLTON WANDERERS", "BOL"),
    204: ("LEICESTER CITY", "LEI"),
    205: ("MIDDLESBROUGH", "MID"),
    207: ("SOUTHAMPTON FC", "SOU"),
    208: ("WOLVERHAMPTON", "WOL"),
    235: ("EMPOLI FC", "EMP"),
    238: ("PALERMO FC", "PAL"),
    258: ("ATHLETIC CLUB", "ATH"),
    259: ("RCD ESPANYOL", "ESP"),
    260: ("MÁLAGA CF", "MAL"),
    263: ("CA OSASUNA", "OSA"),
    265: ("SEVILLA FC", "SEV"),
    266: ("REAL VALLADOLID", "VLL"),
    267: ("VILLARREAL CF", "VIL"),
    268: ("REAL ZARAGOZA", "ZAR"),
    317: ("ASCOLI CALCIO", "ASC"),
    319: ("FC BARI", "BAR"),
    328: ("PESCARA CALCIO", "PES"),
    331: ("TERNANA CALCIO", "TER"),
    357: ("UD ALMERÍA", "ALM"),
    359: ("CÓRDOBA CF", "COR"),
    362: ("GETAFE CF", "GET"),
    363: ("SPORTING GIJÓN", "SPG"),
    364: ("UD LAS PALMAS", "LPA"),
    366: ("LEVANTE UD", "LEV"),
    368: ("CD NUMANCIA", "NUM"),
    370: ("RAYO VALLECANO", "RAY"),
    377: ("BRIGHTON & HOVE ALBION", "BHA"),
    378: ("BURNLEY FC", "BUR"),
    379: ("CARDIFF CITY", "CAR"),
    382: ("CRYSTAL PALACE", "CRY"),
    383: ("DERBY COUNTY", "DER"),
    386: ("IPSWICH TOWN", "IPS"),
    387: ("MILLWALL FC", "MIL"),
    388: ("NORWICH CITY", "NOR"),
    389: ("NOTTINGHAM FOREST", "NFO"),
    391: ("READING FC", "REA"),
    394: ("SHEFFIELD WEDNESDAY", "SHW"),
    395: ("STOKE CITY", "STK"),
    396: ("SUNDERLAND AFC", "SUN"),
    398: ("WATFORD FC", "WAT"),
    399: ("WEST BROMWICH ALBION", "WBA"),
    1327: ("QUEENS PARK RANGERS", "QPR"),
    1589: ("HULL CITY", "HUL"),
    1909: ("SWANSEA CITY", "SWA"),
    2610: ("HUDDERSFIELD TOWN", "HUD"),
    4071: ("AFC BOURNEMOUTH", "BOU"),
    4180: ("BRENTFORD FC", "BRE"),
    4192: ("PRESTON NORTH END", "PNE"),
    4194: ("SHEFFIELD UNITED", "SHU"),
    4220: ("BRISTOL CITY", "BRC"),
    4272: ("CD LEGANÉS", "LEG"),
    4288: ("GIRONA FC", "GIR"),
    4145: ("DEPORTIVO ALAVÉS", "ALA"),
    4146: ("SD EIBAR", "EIB"),
    4147: ("CD TENERIFE", "TEN"),
    4260: ("REAL OVIEDO", "OVI"),
    4308: ("CÁDIZ CF", "CAD"),
    4314: ("SD HUESCA", "HUE"),
    # Previously unnamed real clubs (empty internal name at off 654 in dt10_ps3.dat)
    2615: ("CD LUGO", "LUG"),
    4075: ("CARPI FC", "CRP"),
    4085: ("GD CHAVES", "CHA"),
    4090: ("FC BARCELONA B", "FCB"),
    4141: ("US AVELLINO", "AVE"),
    4229: ("VENEZIA FC", "VEN"),
    4230: ("VIRTUS ENTELLA", "ENT"),
    4234: ("FROSINONE CALCIO", "FRO"),
    4240: ("AC PERUGIA", "PER"),
    4244: ("US SALERNITANA", "SAL"),
    4252: ("CULTURAL LEONESA", "CUL"),
    4302: ("ALBACETE BALOMPIÉ", "ALB"),
    4320: ("SEVILLA ATLÉTICO", "SAT"),
    4323: ("BOAVISTA FC", "BOA"),
    4929: ("FOGGIA CALCIO", "FOG"),
    5016: ("BURTON ALBION", "BRT"),
    # Remapped 2025/2026 active clubs (replacing dissolved/renamed 2017 slots)
    188: ("COMO 1907", "CMO"),
    368: ("ELCHE CF", "ELC"),
    4298: ("RCD MALLORCA", "MLL"),
    5060: ("RB BRAGANTINO", "RBB"),
    # Custom mapped slots: 4 Saudi Pro League giants + Timnas Indonesia (2729 restored to CA Patronato)
    1921: ("AL NASSR FC", "NAS"),
    4910: ("AL HILAL SFC", "HIL"),
    1923: ("AL ITTIHAD CLUB", "ITT"),
    2540: ("AL AHLI SAUDI FC", "AHL"),
    2729: ("CA PATRONATO", "PAT"),
    1013: ("INDONESIA", "IDN"),
    # BRI Super League Indonesia (18 clubs on native Asian PAS League CID 41 slots)
    2689: ("PERSIB BANDUNG", "PSB"),
    2690: ("PERSIJA JAKARTA", "JKT"),
    2398: ("BALI UNITED FC", "BLU"),
    2399: ("PERSEBAYA SURABAYA", "SRB"),
    2400: ("AREMA FC", "AFC"),
    2401: ("BORNEO FC SAMARINDA", "BRN"),
    2402: ("DEWA UNITED BANTEN FC", "DWU"),
    2403: ("PSM MAKASSAR", "PSM"),
    2404: ("MADURA UNITED", "MDR"),
    2405: ("PERSIK KEDIRI", "KDR"),
    2406: ("PERSITA TANGERANG", "TAN"),
    2407: ("PSS SLEMAN", "PSS"),
    2408: ("PSIM YOGYAKARTA", "PSY"),
    2409: ("PERSIJAP JEPARA", "PSJ"),
    2691: ("BHAYANGKARA LAMPUNG FC", "BPL"),
    2692: ("GARUDAYAKSA FC", "GFC"),
    2693: ("ISENMULANG KALTENG FC", "IFC"),
    2697: ("JAVA UNITED FC", "JFC"),
}

# 9-bit Country.bin ID overrides at Team.bin +20 ((u16 >> 7) & 0x1FF):
# 10 = INDONESIA, 31 = SAUDI ARABIA
TEAM_COUNTRY_OVERRIDES: Dict[int, int] = {
    2689: 10, 2690: 10, 2398: 10, 2399: 10, 2400: 10, 2401: 10,
    2402: 10, 2403: 10, 2404: 10, 2405: 10, 2406: 10, 2407: 10,
    2408: 10, 2409: 10, 2691: 10, 2692: 10, 2693: 10, 2697: 10,
    1013: 10,
    1921: 31, 4910: 31, 1923: 31, 2540: 31,
}

# Asian sort/category ID overrides at Team.bin +18 (u16 BE) for the 18 BRI Super League clubs
# (0x9c61..0x9c72 = 40033..40050, immediately following Team4.bin AFC Champions League 0x9c41..0x9c60)
TEAM_SORT_ID_OVERRIDES: Dict[int, int] = {
    tid: 0x9C61 + idx
    for idx, tid in enumerate([
        2689, 2690, 2398, 2399, 2400, 2401,
        2402, 2403, 2404, 2405, 2406, 2407,
        2408, 2409, 2691, 2692, 2693, 2697,
    ])
}

SKIP_INTERNAL_PREFIXES = ("FAKE", "MASTERLEAGUE", "PES_UNITED", "WE_UNITED", "CLASSIC", "WORLD", "EUROPE")


def build_licensed_team_bin(dt10_path: str, real_uni_tids: Set[int]) -> Tuple[bytes, int, int]:
    """
    Patch Team.bin from dt10_ps3.dat:
      - Rename unlicensed real clubs (off 234) and 3-letter code (off 1248).
      - Set license flag (byte 23 |= 0x40) for every team with *_realUni.bin in dt34_ps3.cpk.
    """
    dt10_files = read_cpk_files(dt10_path)
    raw = bytearray(unzlib_any_wesys(dt10_files["common/etc/pesdb/Team.bin"]))
    n = len(raw) // 1400
    renamed = 0
    licensed = 0

    for i in range(n):
        base = i * 1400
        tid = struct.unpack(">I", raw[base + 8 : base + 12])[0]
        is_nt = (raw[base + 23] & 0x80) != 0
        is_lic = (raw[base + 23] & 0x40) != 0

        if tid in CLUB_NAME_OVERRIDES or (not is_lic and not is_nt and tid >= 100):
            new_name = ""
            new_abbr = ""
            if tid in CLUB_NAME_OVERRIDES:
                new_name, new_abbr = CLUB_NAME_OVERRIDES[tid]
            else:
                int_nm = " ".join(
                    p.decode("utf-8", "ignore")
                    for p in raw[base + 654 : base + 748].split(b"\x00")
                    if p
                ).strip()
                int_clean = int_nm.replace("_", " ").strip()
                if int_clean and not any(int_clean.upper().startswith(px) for px in SKIP_INTERNAL_PREFIXES):
                    # Skip national teams (already have real names) and generic fake placeholders
                    cur_nm = raw[base + 234 : base + 304].split(b"\x00")[0].decode("utf-8", "ignore").strip()
                    if cur_nm.upper() != int_clean.upper():
                        new_name = int_clean
                        new_abbr = raw[base + 748 : base + 754].split(b"\x00")[0].decode("utf-8", "ignore").strip()[:3]

            if new_name:
                enc = new_name.encode("utf-8")[:69]
                raw[base + 234 : base + 304] = enc + b"\x00" * (70 - len(enc))
                renamed += 1
            if new_abbr:
                aenc = new_abbr.encode("ascii", "ignore")[:3]
                raw[base + 1248 : base + 1252] = aenc + b"\x00" * (4 - len(aenc))

        if tid in TEAM_COUNTRY_OVERRIDES:
            u20 = struct.unpack_from(">H", raw, base + 20)[0]
            u20 = ((TEAM_COUNTRY_OVERRIDES[tid] & 0x1FF) << 7) | (u20 & 0x7F)
            struct.pack_into(">H", raw, base + 20, u20)

        if tid in TEAM_SORT_ID_OVERRIDES:
            struct.pack_into(">H", raw, base + 18, TEAM_SORT_ID_OVERRIDES[tid])

        if tid in real_uni_tids and (raw[base + 22] & 0x01) != 0:
            # Clear fake/editable bit 0x0100 so EBOOT.ELF 0x016785b8 allows LIVE00000000 updates
            raw[base + 22] &= ~0x01

        if not is_lic and tid in real_uni_tids:
            raw[base + 23] |= 0x40
            licensed += 1

    return wesys_compress_ps3_asset(bytes(raw)), renamed, licensed


LICENSED_COMP_IDS: Set[int] = {
    1, 2, 3, 4, 5, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20,
    21, 22, 23, 24, 27, 33, 34, 35, 36, 39, 40, 41, 42, 43, 44, 49, 56,
    66, 67, 68, 69, 70, 71, 72, 73, 74, 75, 76, 77, 78, 79, 82, 84,
}


def build_licensed_competition_bin(dt10_path: str) -> Tuple[bytes, int]:
    """Patch Competition.bin from dt10_ps3.dat to set license bit (b3 |= 0x80) on major competitions."""
    dt10_files = read_cpk_files(dt10_path)
    raw = bytearray(unzlib_any_wesys(dt10_files["common/etc/pesdb/Competition.bin"]))
    n = len(raw) // 32
    licensed = 0
    for i in range(n):
        base = i * 32
        comp_id = struct.unpack_from(">H", raw, base + 1)[0] >> 2
        if comp_id in LICENSED_COMP_IDS and (raw[base + 3] & 0x80) == 0:
            raw[base + 3] |= 0x80
            licensed += 1
    return wesys_compress_ps3_asset(bytes(raw)), licensed


def build_bri_competition_regulation_bin(dt10_path: str) -> bytes:
    """Patch CompetitionRegulation.bin so CID 41 (PAS League) & CID 44 (PAS Cup) use 18 teams (0x49)."""
    dt10_files = read_cpk_files(dt10_path)
    raw = bytearray(unzlib_any_wesys(dt10_files["common/etc/pesdb/CompetitionRegulation.bin"]))
    patched = 0
    for off in range(0, len(raw), 148):
        tag = raw[off + 16 : off + 48].split(b"\x00", 1)[0].decode("latin1")
        if tag in ("FAKE_PES_LEAGUE_ASIA", "FAKE_PES_CUP_ASIA_KNOCKOUT"):
            assert raw[off + 8] == 0x51, f"Unexpected team count byte {hex(raw[off + 8])} for {tag}"
            raw[off + 8] = 0x49  # (18 << 2) | 1 = 0x49 (identical to Eredivisie & FAKE_PES_CUP_EUROPE)
            patched += 1
    assert patched == 2, f"Expected 2 patched regulation records, got {patched}"
    return wesys_compress_ps3_asset(bytes(raw))


def build_bri_competition_entry_bin(dt10_path: str) -> bytes:
    """Patch CompetitionEntry.bin: trim CID 41 & CID 44 to 18 BRI clubs (drop 200 & 2698) and set CID 84 to Persib vs Persija."""
    dt10_files = read_cpk_files(dt10_path)
    raw = unzlib_any_wesys(dt10_files["common/etc/pesdb/CompetitionEntry.bin"])
    rows = [list(struct.unpack_from(">6H", raw, off)) for off in range(0, len(raw), 12)]

    # Drop 200 (WE UNITED) and 2698 (MOUQABARAM) from CID 41 (PAS League) and CID 44 (PAS Cup)
    kept = [r for r in rows if not ((r[5] >> 9) in (41, 44) and r[1] in (200, 2698))]

    # Renumber slots cleanly 1..18 within CID 41 and CID 44 (preserving relative order & ascending entry_id)
    for target_cid in (41, 44):
        c_rows = [r for r in kept if (r[5] >> 9) == target_cid]
        assert len(c_rows) == 18, f"Expected 18 entries for CID {target_cid}, got {len(c_rows)}"
        for new_slot, r in enumerate(sorted(c_rows, key=lambda x: x[4]), 1):
            r[4] = new_slot

    # Set CID 84 (Asian Super Cup) to Persib (2689) vs Persija (2690)
    c84_rows = sorted([r for r in kept if (r[5] >> 9) == 84], key=lambda x: x[4])
    assert len(c84_rows) == 2, f"Expected 2 entries for CID 84, got {len(c84_rows)}"
    c84_rows[0][1] = 2689
    c84_rows[1][1] = 2690

    out = bytearray(len(kept) * 12)
    for idx, r in enumerate(kept):
        struct.pack_into(">6H", out, idx * 12, *r)
    return wesys_compress_ps3_asset(bytes(out))


def _worker_opt_dds(args: Tuple[str, bytes, int, str]) -> Tuple[str, bytes, bool]:
    path, raw, max_dim, dds_tool = args
    plain = unzlib_any_wesys(raw)
    if len(plain) >= 128 and plain[:4] == b"DDS ":
        h, w = struct.unpack_from("<2I", plain, 12)
        if max(w, h) > max_dim:
            opt = downsample_dds_mipmaps(plain, max_dim=max_dim, dds_tool=dds_tool)
            if len(opt) < len(plain):
                return (path, wesys_compress_ps3_asset(opt), True)
    return (path, raw, False)


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Server-Side Data Pack CPK for Logos, Team Names, Kits & Balls")
    parser.add_argument("--dt10", default=r"pes2018_server-master\decrypted file\dt10_ps3.dat")
    parser.add_argument("--dt15", default=r"pes2018_server-master\cpk\OPTION FILE PES 2018 - BLUS31612 - v1.00 - TA\USRDIR_dt15_ps3.cpk")
    parser.add_argument("--dt34", default=r"pes2018_server-master\cpk\OPTION FILE PES 2018 - BLUS31612 - v1.00 - TA\USRDIR_dt34_ps3.cpk")
    parser.add_argument("--out-dir", default=r"pes2018_server-master\back-end\data\datapack")
    parser.add_argument("--manifest", default=r"pes2018_server-master\back-end\data\datapack\manifest.json")
    parser.add_argument("--dlc-num", type=int, default=1011)
    parser.add_argument("--dp-version", default="11.00")
    parser.add_argument("--max-kit-dds", type=int, default=1024, help="Max kit DDS dimension (1024=official PS3 HD, 0=keep original)")
    parser.add_argument("--dds-tool", default="")
    parser.add_argument("--workers", type=int, default=min(os.cpu_count() or 4, 8))
    args = parser.parse_args()

    t0 = time.time()
    print("[1/4] Reading dt15_ps3.cpk (logos & balls) and dt34_ps3.cpk (kits)...", flush=True)
    f15 = read_cpk_files(args.dt15)
    f34 = read_cpk_files(args.dt34)

    # Identify all team IDs that have *_realUni.bin in dt34_ps3.cpk
    real_uni_tids: Set[int] = set()
    for path in f34:
        if "/uniform/team/" in path and path.endswith("_realUni.bin"):
            parts = path.split("/")
            if len(parts) >= 2 and parts[-2].isdigit():
                real_uni_tids.add(int(parts[-2]))
    print(f"      Found {len(real_uni_tids)} teams with *_realUni.bin in dt34_ps3.cpk", flush=True)

    print("[2/4] Building licensed Team.bin from dt10_ps3.dat...", flush=True)
    team_bin_comp, renamed, licensed = build_licensed_team_bin(args.dt10, real_uni_tids)
    print(f"      Team.bin ready: {renamed} clubs renamed, {licensed} teams licensed (bit 0x40)", flush=True)

    entries: Dict[str, bytes] = {}
    entries["common/etc/pesdb/Team.bin"] = team_bin_comp

    # Add logos (flag/ + emblemLc/) and balls from dt15
    logo_count = 0
    alias_count = 0
    ball_count = 0
    for path, raw in f15.items():
        if path.startswith("common/render/symbol/flag/") or path.startswith("common/render/symbol/emblemLc/"):
            entries[path] = raw
            logo_count += 1
        elif path.startswith("common/render/model/ball/"):
            entries[path] = raw
            ball_count += 1

    # Bidirectional alias emblem_XXXX_f[_l].png <-> emblem_XXXX_r[_l].png so all clubs load real crests
    for path in list(entries.keys()):
        if path.startswith("common/render/symbol/flag/emblem_"):
            if path.endswith("_f.png"):
                r_path = path[:-6] + "_r.png"
                if r_path not in entries:
                    entries[r_path] = entries[path]
                    alias_count += 1
            elif path.endswith("_f_l.png"):
                r_path = path[:-8] + "_r_l.png"
                if r_path not in entries:
                    entries[r_path] = entries[path]
                    alias_count += 1
            elif path.endswith("_r.png"):
                f_path = path[:-6] + "_f.png"
                if f_path not in entries:
                    entries[f_path] = entries[path]
                    alias_count += 1
            elif path.endswith("_r_l.png"):
                f_path = path[:-8] + "_f_l.png"
                if f_path not in entries:
                    entries[f_path] = entries[path]
                    alias_count += 1
    print(f"      Added {logo_count} logos (+{alias_count} _r aliases) and {ball_count} ball files from dt15", flush=True)

    # Add uniforms from dt34 (optionally capping >1024px DDS kit textures to 1024x1024)
    kit_bins = 0
    dds_work: List[Tuple[str, bytes, int, str]] = []
    for path, raw in f34.items():
        if not path.startswith("common/character0/model/character/uniform/"):
            continue
        if path.lower().endswith(".dds") and args.max_kit_dds > 0:
            dds_work.append((path, raw, args.max_kit_dds, args.dds_tool))
        else:
            entries[path] = raw
            kit_bins += 1

    print(f"[3/4] Processing {len(dds_work)} kit DDS textures (max_dim={args.max_kit_dds}, workers={args.workers})...", flush=True)
    resized_cnt = 0
    if dds_work:
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            for idx, (path, data, was_resized) in enumerate(pool.map(_worker_opt_dds, dds_work, chunksize=16), 1):
                entries[path] = data
                if was_resized:
                    resized_cnt += 1
                if idx % 1000 == 0 or idx == len(dds_work):
                    print(f"      Kit DDS progress: {idx}/{len(dds_work)} (resized={resized_cnt}) | {time.time()-t0:.1f}s", flush=True)

    # Embed version_dp.bin
    ver_dp = (args.dp_version.encode("ascii") + b"\x00" * 16)[:16]
    entries["common/etc/version/version_dp.bin"] = ver_dp

    fname = f"dt80_{args.dlc_num}E_ps3.cpk"
    out_path = os.path.join(os.path.abspath(args.out_dir), fname)
    print(f"[4/4] Packing {len(entries)} entries -> {out_path}...", flush=True)
    cpk_bytes = build_official_ps3_cpk(list(entries.items()), align=2048)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "wb") as f:
        f.write(cpk_bytes)

    md5_hex = hashlib.md5(cpk_bytes).hexdigest()
    sha256_hex = hashlib.sha256(cpk_bytes).hexdigest()
    print(f"      Built {fname}: {len(cpk_bytes):,} B ({len(cpk_bytes)/1024/1024:.2f} MB) | MD5={md5_hex}", flush=True)

    # Update manifest.json (preserve existing parts, replace/append this dlc_num)
    manifest_path = os.path.abspath(args.manifest)
    if os.path.exists(manifest_path):
        with open(manifest_path, "r", encoding="utf-8") as mf:
            manifest = json.load(mf)
    else:
        manifest = {"enabled": True, "version": args.dp_version, "files": []}

    new_entry = {
        "filename": fname,
        "size": len(cpk_bytes),
        "md5": md5_hex,
        "sha256": sha256_hex,
        "dlc_version": str(args.dlc_num),
        "required_program_version": 0,
    }
    files_list = [x for x in manifest.get("files", []) if x.get("filename") != fname]
    files_list.append(new_entry)
    manifest["enabled"] = True
    manifest["version"] = args.dp_version
    manifest["files"] = files_list
    with open(manifest_path, "w", encoding="utf-8") as mf:
        json.dump(manifest, mf, indent=2)

    print(f"DONE in {time.time()-t0:.1f}s! Updated {manifest_path} -> version={args.dp_version} ({len(files_list)} parts total)", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
