"""
Build Delta Data Pack 13.04 (dt80_1304E_ps3.cpk):
  - Moves all 18 BRI Super League Indonesia clubs onto the native Asian PAS League (CID 41)
    slots (2689, 2690, 2398..2409, 2691..2693, 2697) so BRI Super League appears in Asia/Oceania
    with its own league emblem (emb_0041_l.png, no hardcoded Brazil flag), pure 18-club structure
    in CompetitionRegulation.bin + CompetitionEntry.bin, Indonesia nationality (country_id=10),
    and AFC Champions League qualification.
  - Restores all 18 Brazilian League clubs (CID 21) back to their authentic Brazilian names,
    emblems, uniforms, and Brasileirão / Copa do Brasil competition logos.
  - Removes obsolete dt80_1302E_ps3.cpk from manifest.json and disk, and bumps version -> 13.04.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Dict, List, Set, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bri_ted_loader import BRI_TARGET_TIDS, load_all_bri_clubs
from build_bri_datapack_v1302 import (
    PS_RESIZE_AND_SAMPLE_SCRIPT,
    build_real_uni_bin,
    classify_kit_pngs,
)
from build_live_update import read_cpk_files
from build_logos_kits_datapack import (
    build_bri_competition_entry_bin,
    build_bri_competition_regulation_bin,
    build_licensed_competition_bin,
    build_licensed_team_bin,
)
from build_optimized_dp12 import write_cpk_entry
from convert_faces_pc_to_ps3 import unzlib_any_wesys, wesys_compress_ps3_asset

OLD_BRAZIL_TIDS: List[int] = [
    1247, 1931, 1936, 1254, 1250, 1246, 1249, 274, 136,
    1245, 1255, 1930, 1937, 2453, 2451, 2452, 2465, 4108,
]


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Delta Data Pack 13.04 (BRI Super League on Asian PAS League CID 41)")
    parser.add_argument("--dp-dir", default=r"pes2018_server-master\back-end\data\datapack")
    parser.add_argument("--dt10", default=r"pes2018_server-master\decrypted file\dt10_ps3.dat")
    parser.add_argument("--bri-dir", default=r"pes2018_server-master\cpk\27. BRI SUPER LEAGUE INDONESIA JL")
    parser.add_argument("--wepes-dir", default=r"pes2018_server-master\cpk\WEPES")
    parser.add_argument("--dds-tool", default=r"C:\Users\ZEA\.gemini\antigravity\brain\747aef69-2d21-412f-8a1e-f125278ed0fa\scratch\dds_downsampler.exe")
    parser.add_argument("--dp-version", default="13.04")
    args = parser.parse_args()

    t0 = time.time()
    dp_dir = os.path.abspath(args.dp_dir)
    bri_dir = os.path.abspath(args.bri_dir)
    wepes_dir = os.path.abspath(args.wepes_dir)
    unmasked_dir = os.path.join(bri_dir, "UNMASKED")
    dp1300_path = os.path.join(dp_dir, "dt80_1300E_ps3.cpk")
    dp1303_path = os.path.join(dp_dir, "dt80_1303E_ps3.cpk")
    manifest_path = os.path.join(dp_dir, "manifest.json")

    work_dir = tempfile.mkdtemp(prefix="pes18_bri1304_")
    try:
        print("[1/5] Loading templates & realUni index from dt80_1300E + dt80_1303E...", flush=True)
        f1300 = read_cpk_files(dp1300_path)
        f1303 = read_cpk_files(dp1303_path)
        bri_clubs = load_all_bri_clubs(unmasked_dir)

        real_uni_tids: Set[int] = set(BRI_TARGET_TIDS)
        for src_map in (f1300, f1303):
            for p in src_map:
                if "/uniform/team/" in p and p.endswith("_realUni.bin"):
                    parts = p.split("/")
                    if len(parts) >= 2 and parts[-2].isdigit():
                        real_uni_tids.add(int(parts[-2]))

        tmpl_120 = unzlib_any_wesys(f1300["common/character0/model/character/uniform/team/108/108_DEF_1st_realUni.bin"])
        flat_mask = f1300["common/character0/model/character/uniform/texture/c0100p1_mask.dds"]
        font_light = {
            "back": f1300["common/character0/model/character/uniform/texture/u0108p1_back.dds"],
            "leg": f1300["common/character0/model/character/uniform/texture/u0108p1_leg.dds"],
            "name": f1300["common/character0/model/character/uniform/texture/u0108p1_name.dds"],
        }
        font_dark = {
            "back": f1300["common/character0/model/character/uniform/texture/u0109p1_back.dds"],
            "leg": f1300["common/character0/model/character/uniform/texture/u0109p1_leg.dds"],
            "name": f1300["common/character0/model/character/uniform/texture/u0109p1_name.dds"],
        }

        img_map: Dict[str, str] = {}
        for root, _, files in os.walk(os.path.join(bri_dir, "IMAGES")):
            for fn in files:
                if fn.lower().endswith(".png"):
                    img_map[fn.lower()] = os.path.join(root, fn)

        print("[2/5] Building Team.bin, Competition.bin, CompetitionRegulation.bin, CompetitionEntry.bin...", flush=True)
        entries: Dict[str, bytes] = {}
        dt10_abs = os.path.abspath(args.dt10)
        team_bin_comp, renamed, licensed = build_licensed_team_bin(dt10_abs, real_uni_tids)
        comp_bin_comp, comp_lic = build_licensed_competition_bin(dt10_abs)
        entries["common/etc/pesdb/Team.bin"] = team_bin_comp
        entries["common/etc/pesdb/Competition.bin"] = comp_bin_comp
        entries["common/etc/pesdb/CompetitionRegulation.bin"] = build_bri_competition_regulation_bin(dt10_abs)
        entries["common/etc/pesdb/CompetitionEntry.bin"] = build_bri_competition_entry_bin(dt10_abs)
        print(
            f"      Team.bin: {renamed} renamed, {licensed} newly licensed (realUni={len(real_uni_tids)}) | "
            f"Competition.bin: {comp_lic} newly licensed",
            flush=True,
        )

        # Restore all 18 Brazilian clubs' original emblems & _realUni.bin descriptors from dt80_1300E
        restored_br_files = 0
        for tid in OLD_BRAZIL_TIDS:
            for suf in ("_r.png", "_r_l.png", "_f.png", "_f_l.png"):
                k = f"common/render/symbol/flag/emblem_{tid:04d}{suf}"
                if k in f1300:
                    entries[k] = f1300[k]
                    restored_br_files += 1
            upref = f"common/character0/model/character/uniform/team/{tid}/"
            for p, data in f1300.items():
                if p.startswith(upref) and p.endswith("_realUni.bin"):
                    entries[p] = data
                    restored_br_files += 1
        entries["common/render/symbol/emblemLc/emb_0021_l.png"] = f1300["common/render/symbol/emblemLc/emb_0021_l.png"]
        print(f"      Restored {restored_br_files} Brazilian club emblem/uniform files + emb_0021_l.png", flush=True)

        print("[3/5] Resizing BRI competition & 18 club logos + sampling kit colors...", flush=True)
        logo_dir = os.path.join(work_dir, "logos")
        kit_dds_dir = os.path.join(work_dir, "kits_dds")
        os.makedirs(logo_dir, exist_ok=True)
        os.makedirs(kit_dds_dir, exist_ok=True)

        logo_jobs: List[Tuple[str, str, int]] = []
        logo_targets: Dict[str, str] = {}

        # Asian PAS League (CID 41), PAS Cup (CID 44), PAS Super Cup (CID 84), and Copa do Brasil (CID 24)
        emb_bri_src = os.path.join(bri_dir, "CED", "Logo BRI Super League.png")
        emb_cup_src = os.path.join(bri_dir, "CED", "Logo BRI Liga1.png")
        emb_cdb_src = os.path.join(wepes_dir, "00. Competitions JL", "Logos", "37. Copa do Brasil.png")

        emb41_out = os.path.join(logo_dir, "emb_0041_l.png")
        emb44_out = os.path.join(logo_dir, "emb_0044_l.png")
        emb24_out = os.path.join(logo_dir, "emb_0024_l.png")
        logo_jobs.append((emb_bri_src, emb41_out, 256))
        logo_jobs.append((emb_cup_src, emb44_out, 256))
        logo_jobs.append((emb_cdb_src, emb24_out, 256))
        logo_targets["common/render/symbol/emblemLc/emb_0041_l.png"] = emb41_out
        logo_targets["common/render/symbol/emblemLc/emb_0044_l.png"] = emb44_out
        logo_targets["common/render/symbol/emblemLc/emb_0084_l.png"] = emb41_out
        logo_targets["common/render/symbol/emblemLc/emb_0024_l.png"] = emb24_out

        kit_color_jobs: List[Tuple[str, str]] = []
        kit_dds_jobs: List[Tuple[str, str]] = []
        kit_meta: List[Tuple[int, str, str, str, str]] = []
        slot_to_def = {"p1": "1st", "p2": "2nd", "p3": "3rd", "g1": "GK1st"}

        for c in bri_clubs:
            tid = int(c["p18_tid"])
            emb_src = img_map[str(c["emblem_png"]).lower()]
            o128 = os.path.join(logo_dir, f"e_{tid}_128.png")
            o256 = os.path.join(logo_dir, f"e_{tid}_256.png")
            logo_jobs.append((emb_src, o128, 128))
            logo_jobs.append((emb_src, o256, 256))
            logo_targets[f"common/render/symbol/flag/emblem_{tid:04d}_r.png"] = o128
            logo_targets[f"common/render/symbol/flag/emblem_{tid:04d}_f.png"] = o128
            logo_targets[f"common/render/symbol/flag/emblem_{tid:04d}_r_l.png"] = o256
            logo_targets[f"common/render/symbol/flag/emblem_{tid:04d}_f_l.png"] = o256

            kslots = classify_kit_pngs(list(c["kit_pngs"]))
            for slot in ("p1", "p2", "p3", "g1"):
                if slot not in kslots:
                    continue
                ksrc = img_map[kslots[slot].lower()]
                tex_base = f"u{tid:04d}{slot}"
                out_dds = os.path.join(kit_dds_dir, f"{tex_base}.dds")
                kit_color_jobs.append((tex_base, ksrc))
                kit_dds_jobs.append((ksrc, out_dds))
                kit_meta.append((tid, slot, slot_to_def[slot], tex_base, out_dds))

        logo_tsv = os.path.join(work_dir, "logos.tsv")
        kit_col_tsv = os.path.join(work_dir, "kit_colors.tsv")
        kit_col_out = os.path.join(work_dir, "kit_colors_out.tsv")
        ps1_path = os.path.join(work_dir, "resize_sample.ps1")
        with open(logo_tsv, "w", encoding="utf-8") as f:
            for src, dst, sz in logo_jobs:
                f.write(f"{src}\t{dst}\t{sz}\n")
        with open(kit_col_tsv, "w", encoding="utf-8") as f:
            for k, src in kit_color_jobs:
                f.write(f"{k}\t{src}\n")
        with open(ps1_path, "w", encoding="utf-8") as f:
            f.write(PS_RESIZE_AND_SAMPLE_SCRIPT)

        res_ps = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps1_path,
             "-LogoTsv", logo_tsv, "-KitColorTsv", kit_col_tsv, "-KitColorOut", kit_col_out],
            capture_output=True, text=True, check=True,
        )
        print(f"      {res_ps.stdout.strip()}", flush=True)

        for rel_p, fpath in logo_targets.items():
            entries[rel_p] = open(fpath, "rb").read()

        kit_colors: Dict[str, Tuple[Tuple[int, int, int], Tuple[int, int, int]]] = {}
        for line in open(kit_col_out, "r", encoding="utf-8"):
            if not line.strip():
                continue
            p = line.strip().split("\t")
            kit_colors[p[0]] = ((int(p[1]), int(p[2]), int(p[3])), (int(p[4]), int(p[5]), int(p[6])))

        print(f"[4/5] Converting {len(kit_dds_jobs)} BRI kit PNGs -> 512x512 DXT1 PS3 DDS...", flush=True)
        kit_tsv = os.path.join(work_dir, "kits_dds.tsv")
        with open(kit_tsv, "w", encoding="utf-8") as f:
            for src, dst in kit_dds_jobs:
                f.write(f"{src}\t{dst}\n")
        res_dds = subprocess.run([args.dds_tool, "kitpngbatch", kit_tsv], capture_output=True, text=True, check=True)
        print(f"      {res_dds.stdout.strip()}", flush=True)

        for tid, slot, def_name, tex_base, out_dds in kit_meta:
            shirt_rgb, short_rgb = kit_colors[tex_base]
            luma = 0.299 * shirt_rgb[0] + 0.587 * shirt_rgb[1] + 0.114 * shirt_rgb[2]
            fonts = font_dark if luma > 165 else font_light

            entries[f"common/character0/model/character/uniform/team/{tid}/{tid}_DEF_{def_name}_realUni.bin"] = (
                build_real_uni_bin(tmpl_120, tex_base, shirt_rgb, short_rgb)
            )
            entries[f"common/character0/model/character/uniform/texture/{tex_base}.dds"] = (
                wesys_compress_ps3_asset(open(out_dds, "rb").read())
            )
            entries[f"common/character0/model/character/uniform/texture/{tex_base}_mask.dds"] = flat_mask
            entries[f"common/character0/model/character/uniform/texture/{tex_base}_back.dds"] = fonts["back"]
            entries[f"common/character0/model/character/uniform/texture/{tex_base}_leg.dds"] = fonts["leg"]
            entries[f"common/character0/model/character/uniform/texture/{tex_base}_name.dds"] = fonts["name"]

        entries["common/etc/version/version_dp.bin"] = (args.dp_version.encode("ascii") + b"\x00" * 16)[:16]

        dlc_ver_int = int(round(float(args.dp_version) * 100))
        out_cpk_name = f"dt80_{dlc_ver_int}E_ps3.cpk"
        print(f"[5/5] Packing {out_cpk_name} ({len(entries)} entries) & updating manifest.json -> {args.dp_version}...", flush=True)
        info_out = write_cpk_entry(dp_dir, dlc_ver_int, list(entries.items()))
        print(
            f"      Wrote {info_out['filename']}: {len(entries)} entries, "
            f"{info_out['size']/1048576:.2f} MB | MD5={info_out['md5']}",
            flush=True,
        )

        # Remove superseded BRI delta CPKs from manifest & disk
        obsolete_names = {n for n in ("dt80_1302E_ps3.cpk", "dt80_1304E_ps3.cpk") if n != info_out["filename"]}
        for obs in sorted(obsolete_names):
            obs_path = os.path.join(dp_dir, obs)
            if os.path.isfile(obs_path):
                os.remove(obs_path)
                print(f"      Removed superseded {obs} from disk", flush=True)

        with open(manifest_path, "r", encoding="utf-8") as f:
            manifest = json.load(f)
        files_list = [
            x for x in manifest.get("files", [])
            if x.get("filename") not in obsolete_names and x.get("filename") != info_out["filename"]
        ]
        files_list.append(info_out)
        files_list.sort(key=lambda x: int(x.get("dlc_version", "0")))
        manifest["version"] = args.dp_version
        manifest["files"] = files_list
        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2)
            f.write("\n")

        print(f"Done in {time.time()-t0:.1f}s!", flush=True)
        return 0
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
