"""
Build Delta Data Pack 13.02 (dt80_1302E_ps3.cpk) for BRI Super League Indonesia:
  - Replaces 18 of 20 Brazilian League (CID 21) clubs with the 18 BRI Super League clubs
    (keeping 1248 C.R. Flamengo & 137 Palmeiras in the remaining 2 slots).
  - Restores 2729 (CA Patronato) in Liga Argentina with its original emblem.
  - Injects real HD transparent PNG logos:
      * emb_0021_l.png (Logo BRI Super League.png) & emb_0024_l.png (Logo BRI Liga1.png)
      * All 18 BRI club crests (emblem_XXXX_{r,f}{,_l}.png, 128x128 & 256x256 RGBA PNG)
  - Converts all 18 BRI clubs' 2048x2048 Home, Away, Third (where present), & GK kit PNGs
    into official PS3 512x512 DXT1 mipmapped DDS textures paired with 120-byte 0013ea01
    Fox Engine _realUni.bin descriptors, flat cloth _mask.dds, and contrasting font textures.
  - Embeds version_dp.bin = "13.02" and updates back-end/data/datapack/manifest.json.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Dict, List, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bri_ted_loader import load_all_bri_clubs
from build_live_update import read_cpk_files
from build_logos_kits_datapack import build_licensed_competition_bin, build_licensed_team_bin
from build_optimized_dp12 import write_cpk_entry
from convert_faces_pc_to_ps3 import unzlib_any_wesys, wesys_compress_ps3_asset


PS_RESIZE_AND_SAMPLE_SCRIPT = r"""
param([string]$LogoTsv, [string]$KitColorTsv, [string]$KitColorOut)
Add-Type -AssemblyName System.Drawing

function Resize-SquarePng([string]$src, [string]$dst, [int]$sz) {
    $img = [System.Drawing.Image]::FromFile($src)
    $bmp = New-Object System.Drawing.Bitmap($sz, $sz, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.Clear([System.Drawing.Color]::Transparent)
    $g.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
    $g.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::HighQuality
    $g.PixelOffsetMode = [System.Drawing.Drawing2D.PixelOffsetMode]::HighQuality
    $scale = [Math]::Min($sz / [double]$img.Width, $sz / [double]$img.Height)
    $nw = [int][Math]::Round($img.Width * $scale)
    $nh = [int][Math]::Round($img.Height * $scale)
    $ox = [int][Math]::Floor(($sz - $nw) / 2.0)
    $oy = [int][Math]::Floor(($sz - $nh) / 2.0)
    $g.DrawImage($img, $ox, $oy, $nw, $nh)
    $bmp.Save($dst, [System.Drawing.Imaging.ImageFormat]::Png)
    $g.Dispose(); $bmp.Dispose(); $img.Dispose()
}

foreach ($line in Get-Content $LogoTsv) {
    if (-not $line.Trim()) { continue }
    $p = $line.Split("`t")
    Resize-SquarePng $p[0] $p[1] ([int]$p[2])
}

$outLines = New-Object System.Collections.Generic.List[string]
foreach ($line in Get-Content $KitColorTsv) {
    if (-not $line.Trim()) { continue }
    $p = $line.Split("`t")
    $key = $p[0]; $src = $p[1]
    $bmp = New-Object System.Drawing.Bitmap($src)
    # Sample shirt center (front torso x=0.50, y=0.68) and shorts (x=0.16, y=0.78)
    $sx = [int]($bmp.Width * 0.50); $sy = [int]($bmp.Height * 0.68)
    $shx = [int]($bmp.Width * 0.16); $shy = [int]($bmp.Height * 0.78)
    $cShirt = $bmp.GetPixel($sx, $sy)
    $cShort = $bmp.GetPixel($shx, $shy)
    $bmp.Dispose()
    $outLines.Add("$key`t$($cShirt.R)`t$($cShirt.G)`t$($cShirt.B)`t$($cShort.R)`t$($cShort.G)`t$($cShort.B)")
}
[System.IO.File]::WriteAllLines($KitColorOut, $outLines)
Write-Host "Resized logos & sampled kit colors OK"
"""


def build_real_uni_bin(
    template_120: bytes,
    tex_base: str,
    shirt_rgb: Tuple[int, int, int],
    short_rgb: Tuple[int, int, int],
) -> bytes:
    """Create a 120-byte 0013ea01 Fox Engine _realUni.bin from 108_DEF_1st_realUni.bin template."""
    buf = bytearray(template_120)
    assert len(buf) == 120 and buf[:4] == b"\x00\x13\xea\x01"
    sr, sg, sb = shirt_rgb
    hr, hg, hb = short_rgb
    # Bytes 0x04..0x12 = 5 RGB triplets (shirt primary, shirt secondary, shorts, socks, undershirt)
    buf[4:7] = bytes((sr, sg, sb))
    buf[7:10] = bytes((hr, hg, hb))
    buf[10:13] = bytes((hr, hg, hb))
    buf[13:16] = bytes((sr, sg, sb))
    buf[16:19] = bytes((sr, sg, sb))

    def put_str16(off: int, s: str) -> None:
        enc = s.encode("ascii")[:15]
        buf[off : off + 16] = enc + b"\x00" * (16 - len(enc))

    put_str16(0x28, tex_base)
    put_str16(0x38, f"{tex_base}_back")
    buf[0x48:0x58] = b"\x00" * 16  # No chest number over club sponsors
    put_str16(0x58, f"{tex_base}_leg")
    put_str16(0x68, f"{tex_base}_name")
    return wesys_compress_ps3_asset(bytes(buf))


def classify_kit_pngs(kit_pngs: List[str]) -> Dict[str, str]:
    """Map kit PNG filenames from .ted into PS3 slots: p1 (Home), p2 (Away), p3 (Third), g1 (GK)."""
    slots: Dict[str, str] = {}
    for fn in kit_pngs:
        low = fn.lower()
        if "home" in low:
            slots.setdefault("p1", fn)
        elif "away" in low:
            slots.setdefault("p2", fn)
        elif "third" in low or "3rd" in low:
            slots.setdefault("p3", fn)
        elif (" gk " in f" {low} " or " gk." in low or "_gk" in low) and "gk2" not in low:
            slots.setdefault("g1", fn)
    return slots


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Delta Data Pack 13.02 (BRI Super League Indonesia)")
    parser.add_argument("--dp-dir", default=r"pes2018_server-master\back-end\data\datapack")
    parser.add_argument("--dt10", default=r"pes2018_server-master\decrypted file\dt10_ps3.dat")
    parser.add_argument("--dt15", default=r"pes2018_server-master\cpk\OPTION FILE PES 2018 - BLUS31612 - v1.00 - TA\USRDIR_dt15_ps3.cpk")
    parser.add_argument("--bri-dir", default=r"pes2018_server-master\cpk\27. BRI SUPER LEAGUE INDONESIA JL")
    parser.add_argument("--dds-tool", default=r"C:\Users\ZEA\.gemini\antigravity\brain\747aef69-2d21-412f-8a1e-f125278ed0fa\scratch\dds_downsampler.exe")
    parser.add_argument("--dp-version", default="13.02")
    args = parser.parse_args()

    t0 = time.time()
    dp_dir = os.path.abspath(args.dp_dir)
    bri_dir = os.path.abspath(args.bri_dir)
    unmasked_dir = os.path.join(bri_dir, "UNMASKED")
    dp1300_path = os.path.join(dp_dir, "dt80_1300E_ps3.cpk")
    manifest_path = os.path.join(dp_dir, "manifest.json")

    work_dir = tempfile.mkdtemp(prefix="pes18_bri1302_")
    try:
        print("[1/5] Loading templates from dt80_1300E_ps3.cpk & BRI club metadata from UNMASKED...", flush=True)
        f1300 = read_cpk_files(dp1300_path)
        f15 = read_cpk_files(os.path.abspath(args.dt15))
        bri_clubs = load_all_bri_clubs(unmasked_dir)

        real_uni_tids = {
            int(p.split("/")[-2])
            for p in f1300
            if "/uniform/team/" in p and p.endswith("_realUni.bin") and p.split("/")[-2].isdigit()
        }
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

        # Index all PNGs inside IMAGES/
        img_map: Dict[str, str] = {}
        for root, _, files in os.walk(os.path.join(bri_dir, "IMAGES")):
            for fn in files:
                if fn.lower().endswith(".png"):
                    img_map[fn.lower()] = os.path.join(root, fn)

        print("[2/5] Building updated Team.bin & Competition.bin...", flush=True)
        entries: Dict[str, bytes] = {}
        team_bin_comp, renamed, licensed = build_licensed_team_bin(os.path.abspath(args.dt10), real_uni_tids)
        comp_bin_comp, comp_lic = build_licensed_competition_bin(os.path.abspath(args.dt10))
        entries["common/etc/pesdb/Team.bin"] = team_bin_comp
        entries["common/etc/pesdb/Competition.bin"] = comp_bin_comp
        print(f"      Team.bin: {renamed} renamed, {licensed} licensed | Competition.bin: {comp_lic} licensed", flush=True)

        # Restore CA Patronato (2729) original emblem from USRDIR_dt15_ps3.cpk
        for suf in ("_r.png", "_r_l.png", "_f.png", "_f_l.png"):
            k = f"common/render/symbol/flag/emblem_2729{suf}"
            if k in f15:
                entries[k] = f15[k]
            elif suf.startswith("_f") and f"common/render/symbol/flag/emblem_2729_r{suf[2:]}" in f15:
                entries[k] = f15[f"common/render/symbol/flag/emblem_2729_r{suf[2:]}"]

        print("[3/5] Resizing BRI Super League & 18 club PNG logos + sampling kit colors...", flush=True)
        logo_dir = os.path.join(work_dir, "logos")
        kit_dds_dir = os.path.join(work_dir, "kits_dds")
        os.makedirs(logo_dir, exist_ok=True)
        os.makedirs(kit_dds_dir, exist_ok=True)

        logo_jobs: List[Tuple[str, str, int]] = []
        logo_targets: Dict[str, str] = {}

        # League & Cup emblems (CID 21 = BRI Super League, CID 24 = BRI Liga 1 / Piala Indonesia)
        emb21_src = os.path.join(bri_dir, "CED", "Logo BRI Super League.png")
        emb24_src = os.path.join(bri_dir, "CED", "Logo BRI Liga1.png")
        emb21_out = os.path.join(logo_dir, "emb_0021_l.png")
        emb24_out = os.path.join(logo_dir, "emb_0024_l.png")
        logo_jobs.append((emb21_src, emb21_out, 256))
        logo_jobs.append((emb24_src, emb24_out, 256))
        logo_targets["common/render/symbol/emblemLc/emb_0021_l.png"] = emb21_out
        logo_targets["common/render/symbol/emblemLc/emb_0024_l.png"] = emb24_out

        kit_color_jobs: List[Tuple[str, str]] = []
        kit_dds_jobs: List[Tuple[str, str]] = []
        kit_meta: List[Tuple[int, str, str, str, str]] = []  # (tid, slot, def_name, tex_base, out_dds)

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

        ver_dp = (args.dp_version.encode("ascii") + b"\x00" * 16)[:16]
        entries["common/etc/version/version_dp.bin"] = ver_dp

        print(f"[5/5] Packing dt80_1302E_ps3.cpk ({len(entries)} entries) & updating manifest.json -> {args.dp_version}...", flush=True)
        info_1302 = write_cpk_entry(dp_dir, 1302, list(entries.items()))
        print(
            f"      Wrote {info_1302['filename']}: {len(entries)} entries, "
            f"{info_1302['size']/1048576:.2f} MB | MD5={info_1302['md5']}",
            flush=True,
        )

        with open(manifest_path, "r", encoding="utf-8") as mf:
            manifest = json.load(mf)
        files = [f for f in manifest.get("files", []) if f.get("filename") != info_1302["filename"]]
        files.append(info_1302)
        manifest["version"] = args.dp_version
        manifest["files"] = files
        with open(manifest_path, "w", encoding="utf-8") as mf:
            json.dump(manifest, mf, indent=2)

        print(f"DONE in {time.time()-t0:.1f}s! Data Pack {args.dp_version} ready ({len(files)} parts).", flush=True)
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
