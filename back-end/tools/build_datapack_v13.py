"""
Build Data Pack 13.01 (dt80_1300E_ps3.cpk + dt80_1301E_ps3.cpk):
  - Keeps existing 2.76 GB 3D faces (dt80_1201E..1207E_ps3.cpk, dlc_version 1201..1207) untouched in manifest.json.
  - Builds dt80_1300E_ps3.cpk (dlc_version "1300"):
      * Updated Team.bin (all 17 previously unnamed real clubs + 5 remapped 2025/2026 clubs + 4 Saudi + Persib + Indonesia,
        and National Team name preservation).
      * Patched Competition.bin (license bit b3 |= 0x80 on major leagues/cups).
      * Pre-optimized 512px kits, balls, and club/competition logos reused from dt80_1208E_ps3.cpk.
      * Crisp anti-aliased RGBA PNG crests (rendered via .NET System.Drawing) for 13 unlicensed leagues (emblemLc/)
        and 9 custom-mapped clubs (flag/, both _r and _f + _l variants), plus Indonesia flag_KWT*.png from dt80_1210E.
      * Bidirectional _f <-> _r emblem aliasing for all clubs.
  - Builds dt80_1301E_ps3.cpk (dlc_version "1301"):
      * Refreshed player0.cpk miniprofiles synced with LIVE00000000 v20270102.
      * common/etc/version/version_dp.bin = "13.01".
  - Updates back-end/data/datapack/manifest.json to version "13.01" (removing superseded 1208E..1210E).
"""
import argparse
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from typing import Dict, List, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_live_update import read_cpk_files
from build_logos_kits_datapack import build_licensed_competition_bin, build_licensed_team_bin
from build_optimized_dp12 import build_miniface_player0_cpk, write_cpk_entry
from convert_faces_pc_to_ps3 import build_official_ps3_cpk


# (output_rel_path, size_px, shape, primary_hex, secondary_hex, accent_hex, top_text, main_text, sub_text)
LEAGUE_CRESTS: List[Tuple[str, int, str, str, str, str, str, str, str]] = [
    ("common/render/symbol/emblemLc/emb_0009_l.png", 256, "shield", "#38003C", "#FFFFFF", "#00FF85", "PREMIER", "PL", "LEAGUE"),
    ("common/render/symbol/emblemLc/emb_0066_l.png", 256, "shield", "#0B1F4B", "#FFFFFF", "#D4AF37", "EFL", "CHAMP", "IONSHIP"),
    ("common/render/symbol/emblemLc/emb_0010_l.png", 256, "diamond", "#0052A5", "#00B5E2", "#D4AF37", "SERIE A", "A", "ENILIVE"),
    ("common/render/symbol/emblemLc/emb_0069_l.png", 256, "shield", "#006B3F", "#FFFFFF", "#D4AF37", "SERIE B", "B", "BKT"),
    ("common/render/symbol/emblemLc/emb_0011_l.png", 256, "rounded", "#FF4B44", "#FFFFFF", "#1B1B1B", "LALIGA", "LL", "EA SPORTS"),
    ("common/render/symbol/emblemLc/emb_0067_l.png", 256, "rounded", "#161B33", "#FF4B44", "#FFFFFF", "LALIGA", "LL2", "HYPERMOTION"),
    ("common/render/symbol/emblemLc/emb_0014_l.png", 256, "shield", "#002B5C", "#00A651", "#F2C94C", "LIGA", "PT", "PORTUGAL"),
    ("common/render/symbol/emblemLc/emb_0022_l.png", 256, "shield", "#43A1D5", "#FFFFFF", "#F2C94C", "LIGA PRO", "ARG", "ARGENTINA"),
    ("common/render/symbol/emblemLc/emb_0023_l.png", 256, "shield", "#D52B1E", "#0039A6", "#FFFFFF", "LIGA", "CHI", "CHILE"),
    ("common/render/symbol/emblemLc/emb_0001_l.png", 256, "circle", "#111111", "#D4AF37", "#FFFFFF", "FIFA", "CWC", "WORLD CUP"),
    ("common/render/symbol/emblemLc/emb_0005_l.png", 256, "shield", "#1A1A1A", "#D4AF37", "#C0C0C0", "CONMEBOL", "CL", "LIBERTADORES"),
    ("common/render/symbol/emblemLc/emb_0039_l.png", 256, "rounded", "#D20515", "#FFFFFF", "#111111", "EUROPE", "BL", "LEAGUE"),
    ("common/render/symbol/emblemLc/emb_0041_l.png", 256, "shield", "#006C35", "#FFFFFF", "#D4AF37", "ROSHN", "SPL", "SAUDI LEAGUE"),
]

# (tid, shape, primary_hex, secondary_hex, accent_hex, top_text, main_text, sub_text)
CLUB_CRESTS: List[Tuple[int, str, str, str, str, str, str, str]] = [
    (1921, "circle", "#FFCC00", "#0033A0", "#FFFFFF", "AL NASSR", "ANFC", "1955"),
    (4910, "shield", "#0047AB", "#FFFFFF", "#87CEFA", "AL HILAL", "SFC", "1957"),
    (1923, "striped", "#FFD100", "#111111", "#FFFFFF", "AL ITTIHAD", "ITT", "1927"),
    (2540, "shield", "#007A3D", "#FFFFFF", "#D4AF37", "AL AHLI", "SFC", "1937"),
    (2729, "shield", "#0052A5", "#FFFFFF", "#111111", "PERSIB", "1933", "BANDUNG"),
    (188, "shield", "#0047AB", "#FFFFFF", "#00AEEF", "COMO", "1907", "CALCIO"),
    (4298, "shield", "#C8102E", "#111111", "#FFD100", "RCD", "MLL", "MALLORCA"),
    (368, "circle", "#FFFFFF", "#00843D", "#D4AF37", "ELCHE", "ECF", "1923"),
    (5060, "shield", "#FFFFFF", "#D20515", "#FFD100", "RB", "RBB", "BRAGANTINO"),
]


PS_RENDER_SCRIPT = r"""
param([string]$TsvPath)
Add-Type -AssemblyName System.Drawing

function Parse-Hex([string]$hex) {
    return [System.Drawing.ColorTranslator]::FromHtml($hex)
}

function Render-Crest($outPath, [int]$size, [string]$shape, [string]$c1, [string]$c2, [string]$c3, [string]$topT, [string]$mainT, [string]$subT) {
    $s = $size * 2
    $bmp = New-Object System.Drawing.Bitmap($s, $s, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
    $g.TextRenderingHint = [System.Drawing.Text.TextRenderingHint]::AntiAliasGridFit
    $g.Clear([System.Drawing.Color]::Transparent)

    $col1 = Parse-Hex $c1
    $col2 = Parse-Hex $c2
    $col3 = Parse-Hex $c3
    $b1 = New-Object System.Drawing.SolidBrush($col1)
    $b2 = New-Object System.Drawing.SolidBrush($col2)
    $b3 = New-Object System.Drawing.SolidBrush($col3)
    $penBorder = New-Object System.Drawing.Pen($col3, [float]($s * 0.04))
    $penInner = New-Object System.Drawing.Pen($col2, [float]($s * 0.018))

    $pad = [float]($s * 0.08)
    $w = [float]($s - 2 * $pad)
    $h = [float]($s - 2 * $pad)

    $path = New-Object System.Drawing.Drawing2D.GraphicsPath
    if ($shape -eq "circle") {
        $path.AddEllipse($pad, $pad, $w, $h)
    } elseif ($shape -eq "diamond") {
        $pts = @(
            (New-Object System.Drawing.PointF(([float]($s * 0.5)), $pad)),
            (New-Object System.Drawing.PointF(([float]($s - $pad)), ([float]($s * 0.5)))),
            (New-Object System.Drawing.PointF(([float]($s * 0.5)), ([float]($s - $pad)))),
            (New-Object System.Drawing.PointF($pad, ([float]($s * 0.5))))
        )
        $path.AddPolygon($pts)
    } elseif ($shape -eq "rounded") {
        $r = [float]($s * 0.16)
        $path.AddArc($pad, $pad, $r, $r, 180, 90)
        $path.AddArc($s - $pad - $r, $pad, $r, $r, 270, 90)
        $path.AddArc($s - $pad - $r, $s - $pad - $r, $r, $r, 0, 90)
        $path.AddArc($pad, $s - $pad - $r, $r, $r, 90, 90)
        $path.CloseFigure()
    } else {
        # Classic football shield
        $pts = @(
            (New-Object System.Drawing.PointF(([float]($s * 0.12)), ([float]($s * 0.10)))),
            (New-Object System.Drawing.PointF(([float]($s * 0.88)), ([float]($s * 0.10)))),
            (New-Object System.Drawing.PointF(([float]($s * 0.88)), ([float]($s * 0.56)))),
            (New-Object System.Drawing.PointF(([float]($s * 0.72)), ([float]($s * 0.80)))),
            (New-Object System.Drawing.PointF(([float]($s * 0.50)), ([float]($s * 0.92)))),
            (New-Object System.Drawing.PointF(([float]($s * 0.28)), ([float]($s * 0.80)))),
            (New-Object System.Drawing.PointF(([float]($s * 0.12)), ([float]($s * 0.56))))
        )
        $path.AddPolygon($pts)
    }

    $g.FillPath($b1, $path)

    # Clip to shield for stripes / accent band
    $g.SetClip($path)
    if ($shape -eq "striped") {
        $stripeW = [float]($s / 7.0)
        for ($i = 1; $i -lt 7; $i += 2) {
            $g.FillRectangle($b2, [float]($i * $stripeW), 0.0, $stripeW, [float]$s)
        }
        $bandBrush = New-Object System.Drawing.SolidBrush([System.Drawing.Color]::FromArgb(215, $col2))
        $g.FillRectangle($bandBrush, 0.0, [float]($s * 0.34), [float]$s, [float]($s * 0.32))
        $bandBrush.Dispose()
    } else {
        $topBand = New-Object System.Drawing.SolidBrush([System.Drawing.Color]::FromArgb(45, $col2))
        $g.FillRectangle($topBand, 0.0, 0.0, [float]$s, [float]($s * 0.30))
        $topBand.Dispose()
        $botBand = New-Object System.Drawing.SolidBrush([System.Drawing.Color]::FromArgb(55, [System.Drawing.Color]::Black))
        $g.FillRectangle($botBand, 0.0, [float]($s * 0.70), [float]$s, [float]($s * 0.30))
        $botBand.Dispose()
    }
    $g.ResetClip()

    $g.DrawPath($penBorder, $path)
    $g.DrawPath($penInner, $path)

    $sf = New-Object System.Drawing.StringFormat
    $sf.Alignment = [System.Drawing.StringAlignment]::Center
    $sf.LineAlignment = [System.Drawing.StringAlignment]::Center

    # Choose contrasting text color
    $luma = (0.299 * $col1.R) + (0.587 * $col1.G) + (0.114 * $col1.B)
    $txtBrush = if ($luma -gt 170) { New-Object System.Drawing.SolidBrush([System.Drawing.Color]::FromArgb(255, 18, 22, 32)) } else { New-Object System.Drawing.SolidBrush([System.Drawing.Color]::White) }
    $shadowBrush = New-Object System.Drawing.SolidBrush([System.Drawing.Color]::FromArgb(140, 0, 0, 0))
    $mainBrush = if ($shape -eq "striped") { New-Object System.Drawing.SolidBrush($col1) } else { $txtBrush }

    $fTop = New-Object System.Drawing.Font("Arial", [float]($s * 0.085), [System.Drawing.FontStyle]::Bold, [System.Drawing.GraphicsUnit]::Pixel)
    $mainScale = if ($mainT.Length -ge 4) { 0.21 } elseif ($mainT.Length -eq 3) { 0.26 } else { 0.34 }
    $fMain = New-Object System.Drawing.Font("Arial", [float]($s * $mainScale), [System.Drawing.FontStyle]::Bold, [System.Drawing.GraphicsUnit]::Pixel)
    $fSub = New-Object System.Drawing.Font("Arial", [float]($s * 0.075), [System.Drawing.FontStyle]::Bold, [System.Drawing.GraphicsUnit]::Pixel)

    $rTop = New-Object System.Drawing.RectangleF(0, [float]($s * 0.16), [float]$s, [float]($s * 0.16))
    $rMain = New-Object System.Drawing.RectangleF(0, [float]($s * 0.34), [float]$s, [float]($s * 0.34))
    $rSub = New-Object System.Drawing.RectangleF(0, [float]($s * 0.69), [float]$s, [float]($s * 0.16))

    $g.DrawString($topT, $fTop, $shadowBrush, (New-Object System.Drawing.RectangleF(2, [float]($s * 0.16 + 2), [float]$s, [float]($s * 0.16))), $sf)
    $g.DrawString($topT, $fTop, $txtBrush, $rTop, $sf)

    $g.DrawString($mainT, $fMain, $shadowBrush, (New-Object System.Drawing.RectangleF(3, [float]($s * 0.34 + 3), [float]$s, [float]($s * 0.34))), $sf)
    $g.DrawString($mainT, $fMain, $mainBrush, $rMain, $sf)

    $g.DrawString($subT, $fSub, $shadowBrush, (New-Object System.Drawing.RectangleF(2, [float]($s * 0.69 + 2), [float]$s, [float]($s * 0.16))), $sf)
    $g.DrawString($subT, $fSub, $txtBrush, $rSub, $sf)

    # Downsample 2x -> target size with HighQualityBicubic
    $final = New-Object System.Drawing.Bitmap($size, $size, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
    $gf = [System.Drawing.Graphics]::FromImage($final)
    $gf.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
    $gf.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
    $gf.DrawImage($bmp, 0, 0, $size, $size)
    $final.Save($outPath, [System.Drawing.Imaging.ImageFormat]::Png)

    $gf.Dispose(); $final.Dispose(); $g.Dispose(); $bmp.Dispose()
    $b1.Dispose(); $b2.Dispose(); $b3.Dispose(); $penBorder.Dispose(); $penInner.Dispose()
    $fTop.Dispose(); $fMain.Dispose(); $fSub.Dispose(); $sf.Dispose()
    $txtBrush.Dispose(); $shadowBrush.Dispose()
}

foreach ($line in Get-Content $TsvPath) {
    if (-not $line.Trim()) { continue }
    $p = $line.Split("`t")
    Render-Crest $p[0] ([int]$p[1]) $p[2] $p[3] $p[4] $p[5] $p[6] $p[7] $p[8]
}
Write-Host "Rendered all crests OK"
"""


def render_all_custom_crests(work_dir: str) -> Dict[str, bytes]:
    """Render 13 league crests + 9 club crests (128x128 & 256x256 RGBA PNG) via .NET System.Drawing."""
    crest_dir = os.path.join(work_dir, "crests")
    os.makedirs(crest_dir, exist_ok=True)
    jobs: List[Tuple[str, str, int, str, str, str, str, str, str]] = []
    idx = 0

    for rel_path, size_px, shape, c1, c2, c3, t1, t2, t3 in LEAGUE_CRESTS:
        out_p = os.path.join(crest_dir, f"crest_{idx}.png")
        jobs.append((rel_path, out_p, size_px, shape, c1, c2, c3, t1, t2, t3))
        idx += 1

    club_outputs: Dict[int, Tuple[str, str]] = {}
    for tid, shape, c1, c2, c3, t1, t2, t3 in CLUB_CRESTS:
        out_128 = os.path.join(crest_dir, f"club_{tid}_128.png")
        out_256 = os.path.join(crest_dir, f"club_{tid}_256.png")
        jobs.append((f"__club128_{tid}", out_128, 128, shape, c1, c2, c3, t1, t2, t3))
        jobs.append((f"__club256_{tid}", out_256, 256, shape, c1, c2, c3, t1, t2, t3))
        club_outputs[tid] = (out_128, out_256)

    tsv_path = os.path.join(crest_dir, "jobs.tsv")
    with open(tsv_path, "w", encoding="utf-8") as tf:
        for _, out_p, sz, sh, c1, c2, c3, t1, t2, t3 in jobs:
            tf.write(f"{out_p}\t{sz}\t{sh}\t{c1}\t{c2}\t{c3}\t{t1}\t{t2}\t{t3}\n")

    ps1_path = os.path.join(crest_dir, "render_crests.ps1")
    with open(ps1_path, "w", encoding="utf-8") as pf:
        pf.write(PS_RENDER_SCRIPT)

    res = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps1_path, "-TsvPath", tsv_path],
        capture_output=True,
        text=True,
        check=True,
    )
    print(f"      {res.stdout.strip()}", flush=True)

    result: Dict[str, bytes] = {}
    for rel_path, out_p, *_ in jobs:
        if not rel_path.startswith("__club"):
            data = open(out_p, "rb").read()
            assert data[:8] == b"\x89PNG\r\n\x1a\n", f"Invalid PNG generated for {rel_path}"
            result[rel_path] = data

    for tid, (out_128, out_256) in club_outputs.items():
        b128 = open(out_128, "rb").read()
        b256 = open(out_256, "rb").read()
        assert b128[:8] == b"\x89PNG\r\n\x1a\n" and b256[:8] == b"\x89PNG\r\n\x1a\n"
        result[f"common/render/symbol/flag/emblem_{tid:04d}_r.png"] = b128
        result[f"common/render/symbol/flag/emblem_{tid:04d}_f.png"] = b128
        result[f"common/render/symbol/flag/emblem_{tid:04d}_r_l.png"] = b256
        result[f"common/render/symbol/flag/emblem_{tid:04d}_f_l.png"] = b256

    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Data Pack 13.01 (dt80_1300E + dt80_1301E)")
    parser.add_argument("--dp-dir", default=r"pes2018_server-master\back-end\data\datapack")
    parser.add_argument("--dt10", default=r"pes2018_server-master\decrypted file\dt10_ps3.dat")
    parser.add_argument("--livedata", default=r"pes2018_server-master\back-end\data\livedata\LIVE00000000")
    parser.add_argument("--dt15", default=r"pes2018_server-master\cpk\OPTION FILE PES 2018 - BLUS31612 - v1.00 - TA\USRDIR_dt15_ps3.cpk")
    parser.add_argument("--png-dir", default=r"pes2018_server-master\cpk\MiniProfile eFootball\Player")
    parser.add_argument("--dds-tool", default=r"C:\Users\ZEA\.gemini\antigravity\brain\747aef69-2d21-412f-8a1e-f125278ed0fa\scratch\dds_downsampler.exe")
    parser.add_argument("--dp-version", default="13.01")
    args = parser.parse_args()

    t0 = time.time()
    dp_dir = os.path.abspath(args.dp_dir)
    dp1208_path = os.path.join(dp_dir, "dt80_1208E_ps3.cpk")
    dp1210_path = os.path.join(dp_dir, "dt80_1210E_ps3.cpk")
    manifest_path = os.path.join(dp_dir, "manifest.json")

    work_dir = tempfile.mkdtemp(prefix="pes18_dp13_")
    try:
        print("[1/5] Loading existing pre-optimized kits/logos/balls from dt80_1208E_ps3.cpk...", flush=True)
        entries: Dict[str, bytes] = read_cpk_files(dp1208_path)
        entries.pop("common/etc/version/version_dp.bin", None)

        # Preserve Indonesia flag (flag_KWT*.png) from dt80_1210E_ps3.cpk
        if os.path.exists(dp1210_path):
            f1210 = read_cpk_files(dp1210_path)
            for k in ("common/render/symbol/flag/flag_KWT.png", "common/render/symbol/flag/flag_KWT_l.png"):
                if k in f1210:
                    entries[k] = f1210[k]
                    print(f"      Preserved {k} ({len(f1210[k]):,} B) from dt80_1210E", flush=True)

        # Identify all teams with *_realUni.bin in dt80_1208E
        real_uni_tids = set()
        for path in entries:
            if "/uniform/team/" in path and path.endswith("_realUni.bin"):
                parts = path.split("/")
                if len(parts) >= 2 and parts[-2].isdigit():
                    real_uni_tids.add(int(parts[-2]))
        print(f"      Found {len(real_uni_tids)} teams with *_realUni.bin", flush=True)

        print("[2/5] Building patched Team.bin & Competition.bin from dt10_ps3.dat...", flush=True)
        team_bin_comp, renamed, licensed = build_licensed_team_bin(args.dt10, real_uni_tids)
        comp_bin_comp, comp_lic = build_licensed_competition_bin(args.dt10)
        entries["common/etc/pesdb/Team.bin"] = team_bin_comp
        entries["common/etc/pesdb/Competition.bin"] = comp_bin_comp
        print(f"      Team.bin: {renamed} renamed, {licensed} licensed | Competition.bin: {comp_lic} competitions licensed", flush=True)

        print("[3/5] Rendering custom league (13) & club (9) RGBA PNG crests + bidirectional aliasing...", flush=True)
        custom_crests = render_all_custom_crests(work_dir)
        entries.update(custom_crests)

        # Bidirectional _f <-> _r aliasing for all flag/emblem_XXXX files
        alias_cnt = 0
        for path in list(entries.keys()):
            if path.startswith("common/render/symbol/flag/emblem_"):
                if path.endswith("_f.png"):
                    rp = path[:-6] + "_r.png"
                    if rp not in entries:
                        entries[rp] = entries[path]; alias_cnt += 1
                elif path.endswith("_f_l.png"):
                    rp = path[:-8] + "_r_l.png"
                    if rp not in entries:
                        entries[rp] = entries[path]; alias_cnt += 1
                elif path.endswith("_r.png"):
                    fp = path[:-6] + "_f.png"
                    if fp not in entries:
                        entries[fp] = entries[path]; alias_cnt += 1
                elif path.endswith("_r_l.png"):
                    fp = path[:-8] + "_f_l.png"
                    if fp not in entries:
                        entries[fp] = entries[path]; alias_cnt += 1
        print(f"      Injected {len(custom_crests)} custom crest PNGs + {alias_cnt} bidirectional aliases", flush=True)

        print("[4/5] Packing dt80_1300E_ps3.cpk and rebuilding player0.cpk -> dt80_1301E_ps3.cpk...", flush=True)
        info_1300 = write_cpk_entry(dp_dir, 1300, list(entries.items()))
        print(f"      Wrote {info_1300['filename']}: {len(entries)} entries, {info_1300['size']/1048576:.2f} MB | MD5={info_1300['md5']}", flush=True)

        p0_cpk, ef_cnt, total_mini = build_miniface_player0_cpk(
            args.dt10, args.livedata, args.dt15, args.png_dir, args.dds_tool, work_dir
        )
        ver_dp = (args.dp_version.encode("ascii") + b"\x00" * 16)[:16]
        info_1301 = write_cpk_entry(
            dp_dir,
            1301,
            [
                ("common/render/symbol/player/player0.cpk", p0_cpk),
                ("common/etc/version/version_dp.bin", ver_dp),
            ],
        )
        print(
            f"      Wrote {info_1301['filename']}: {ef_cnt} eFootball + legacy = {total_mini} minifaces, "
            f"{info_1301['size']/1048576:.2f} MB | MD5={info_1301['md5']}",
            flush=True,
        )

        print("[5/5] Updating manifest.json -> version 13.01 & cleaning superseded 1208E..1210E...", flush=True)
        with open(manifest_path, "r", encoding="utf-8") as mf:
            old_manifest = json.load(mf)
        kept_faces = [
            f for f in old_manifest.get("files", [])
            if f.get("filename") in {f"dt80_120{i}E_ps3.cpk" for i in range(1, 8)}
        ]
        new_manifest = {
            "enabled": True,
            "version": args.dp_version,
            "files": kept_faces + [info_1300, info_1301],
        }
        with open(manifest_path, "w", encoding="utf-8") as mf:
            json.dump(new_manifest, mf, indent=2)

        for old_fn in ("dt80_1208E_ps3.cpk", "dt80_1209E_ps3.cpk", "dt80_1210E_ps3.cpk"):
            old_p = os.path.join(dp_dir, old_fn)
            if os.path.exists(old_p):
                os.remove(old_p)
                print(f"      Removed superseded {old_fn}", flush=True)

        total_mb = sum(int(x["size"]) for x in new_manifest["files"]) / 1048576
        print(f"DONE in {time.time()-t0:.1f}s! Data Pack {args.dp_version}: {len(new_manifest['files'])} parts ({total_mb:.2f} MB total)", flush=True)
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
