"""
Build Delta Data Pack 13.03 (dt80_1303E_ps3.cpk) — WEPES Kelompok 1:
  - Official HD 256x256 competition logos from WEPES/00. Competitions JL/Logos/
    (35 competitions, strictly preserving emb_0021_l.png & emb_0024_l.png BRI logos from 13.02).
  - Real 2025/2026 club logos (128x128 & 256x256 RGBA PNG) and 512x512 DXT1 mipmapped Fox Engine
    kits (120-byte 0013ea01 _realUni.bin) for all matched PES 2018 clubs across:
      * 03. Premier League 23 JL (19 clubs)
      * 04. SkyBet Championship JL (21 kit+logo clubs + 3 logo-only clubs)
      * 05. Ligue 1 23 JL (4 clubs)
      * 07. Serie A 23 JL (10 kit+logo clubs + 1 logo-only club)
      * 08. Serie B 23 JL (1 club: Brescia)
      * 09. Eredivisie JL (1 club: AFC Ajax)
      * 13. LaLiga EA SPORTS JL (19 clubs)
      * 14. Laliga Hypermotions JL (17 clubs -> 19 tid slots)
      * 18. Others European JL (1 club: Malmo FF)
      * 28. AFC Champions League JL (4 mapped Saudi Pro League clubs: Al Nassr, Al Hilal, Al Ittihad, Al Ahli)
  - Real 2024/2026 National Team 512x512 DXT1 kits for 57 PES 2018 National Teams (including
    Timnas Indonesia tid=1013) from 29. National Teams - Corrected JL, preserving national flags.
  - Updates Team.bin (licensing all clubs & National Teams with complete _realUni.bin sets,
    including all 18 BRI Super League clubs from 13.02) and Competition.bin (all 48 competitions).
  - Syncs CL_*_realUni.bin for clubs that have CL_*_realUni.bin in dt80_1300E_ps3.cpk.
  - Embeds version_dp.bin = "13.03" and updates back-end/data/datapack/manifest.json.
"""
import argparse
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from typing import Dict, List, Optional, Set, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bri_ted_loader import BRI_TARGET_TIDS
from build_bri_datapack_v1302 import build_real_uni_bin
from build_live_update import read_cpk_files
from build_logos_kits_datapack import build_licensed_competition_bin, build_licensed_team_bin
from build_optimized_dp12 import write_cpk_entry
from convert_faces_pc_to_ps3 import unzlib_any_wesys, wesys_compress_ps3_asset


# 35 Official Competition Emblems (CID 21 & 24 intentionally omitted to preserve BRI 13.02 logos)
COMP_LOGO_MAP: Dict[int, str] = {
    1: "05. FIFA Club World Cup.png",
    2: "01. UEFA Champions League.png",
    3: "02. UEFA Europa League.PNG",
    4: "03. UEFA Super Cup.png",
    5: "04. CONMEBOL Libertadores.png",
    9: "09. Premier League.png",
    11: "26. LaLiga.png",
    15: "10. The FA Cup.png",
    17: "27. Copa del Rey.png",
    18: "14. Coupde de France.png",
    19: "19. KNVB beker.png",
    20: "21. Taca de Portugal.png",
    27: "49. FIFA World Cup.png",
    33: "50. UEFA Euro 2020.png",
    34: "52. Copa America.png",
    35: "53. AFC Asian Cup.png",
    36: "51. Africa Cup of Nations.png",
    39: "32. Bundesliga.png",
    40: "41. MLS.png",
    42: "33. DFB Pokal.png",
    43: "42. MLS Cup.png",
    49: "35. Copa de Argentina.png",
    56: "38. Copa Chile.png",
    66: "12. sky BET Champioship.png",
    67: "17. Laliga Hypermotion.png",
    70: "13. Playoff Championship.png",
    71: "28. Ascenso.png",
    72: "16b. Serie BKT Playoffs.png",
    73: "11. Community Shield.png",
    74: "28. Supercopa de Espana.png",
    75: "15. Trophee des Champions.png",
    77: "20. Johan Cruijff Schaal.png",
    78: "22. Supertaca de Portugal.png",
    79: "36. Supercopa de Argentina.png",
    82: "34. German Supercup.png",
}

# Explicit (rel_folder_under_WEPES, [target_tids], is_national_team, optional_fallback_logo_relpath)
TEAM_FOLDER_MAP: List[Tuple[str, List[int], bool, Optional[str]]] = [
    # 03. Premier League 23 JL (19 clubs)
    ("03. Premier League 23 JL/Images/Arsenal FC", [101], False, None),
    ("03. Premier League 23 JL/Images/Aston Villa FC", [107], False, None),
    ("03. Premier League 23 JL/Images/Bournemouth", [4071], False, None),
    ("03. Premier League 23 JL/Images/Brentford FC", [4180], False, None),
    ("03. Premier League 23 JL/Images/Brighton Hove Albion", [377], False, None),
    ("03. Premier League 23 JL/Images/Chelsea FC", [102], False, None),
    ("03. Premier League 23 JL/Images/Crystal Palace FC", [382], False, None),
    ("03. Premier League 23 JL/Images/Everton FC", [177], False, None),
    ("03. Premier League 23 JL/Images/Fulham FC", [178], False, None),
    ("03. Premier League 23 JL/Images/Hull City", [1589], False, None),
    ("03. Premier League 23 JL/Images/Ipswich Town", [386], False, None),
    ("03. Premier League 23 JL/Images/Leeds United FC", [104], False, None),
    ("03. Premier League 23 JL/Images/Liverpool FC", [103], False, None),
    ("03. Premier League 23 JL/Images/Manchester City FC", [173], False, None),
    ("03. Premier League 23 JL/Images/Manchester United", [100], False, None),
    ("03. Premier League 23 JL/Images/Newcastle United FC", [106], False, None),
    ("03. Premier League 23 JL/Images/Nottingham Forest", [389], False, None),
    ("03. Premier League 23 JL/Images/Sunderland", [396], False, None),
    ("03. Premier League 23 JL/Images/Tottenham Hotspur FC", [179], False, None),
    # 04. SkyBet Championship JL (21 clubs)
    ("04. SkyBet Championship JL/KITS/Birmingham City", [201], False, None),
    ("04. SkyBet Championship JL/KITS/Bolton Wanderers Fc", [202], False, None),
    ("04. SkyBet Championship JL/KITS/Bristol City", [1760, 4220], False, "04. SkyBet Championship JL/LOGO/BRISTOL EMBLEM.png"),
    ("04. SkyBet Championship JL/KITS/Burnley FC", [378], False, None),
    ("04. SkyBet Championship JL/KITS/Cardiff", [379], False, None),
    ("04. SkyBet Championship JL/KITS/Derby Country", [383], False, "04. SkyBet Championship JL/LOGO/DERBY EMBLEM.png"),
    ("04. SkyBet Championship JL/KITS/Leicester City FC", [204], False, None),
    ("04. SkyBet Championship JL/KITS/Middlesbrough", [205], False, None),
    ("04. SkyBet Championship JL/KITS/Millwall", [387], False, "04. SkyBet Championship JL/LOGO/MILLWALL EMBLEM.png"),
    ("04. SkyBet Championship JL/KITS/Norwich City FC", [388], False, None),
    ("04. SkyBet Championship JL/KITS/Preston North End", [4192], False, "04. SkyBet Championship JL/LOGO/PRESTON EMBLEM.png"),
    ("04. SkyBet Championship JL/KITS/QPR", [1327], False, "04. SkyBet Championship JL/LOGO/QPR EMBLEM.png"),
    ("04. SkyBet Championship JL/KITS/Sheffield United", [4194], False, None),
    ("04. SkyBet Championship JL/KITS/Sheffield Wednesday", [394], False, "04. SkyBet Championship JL/LOGO/SHEFF WED EMBLEM.png"),
    ("04. SkyBet Championship JL/KITS/Southampton FC", [207], False, None),
    ("04. SkyBet Championship JL/KITS/Stoke City", [395], False, None),
    ("04. SkyBet Championship JL/KITS/Swansea", [1909], False, None),
    ("04. SkyBet Championship JL/KITS/Watford FC", [398], False, None),
    ("04. SkyBet Championship JL/KITS/West Bromwich Albion", [399], False, "04. SkyBet Championship JL/LOGO/WEST BROM EMBLEM.png"),
    ("04. SkyBet Championship JL/KITS/West Ham United FC", [105], False, None),
    ("04. SkyBet Championship JL/KITS/Wolverhampton Wanderers FC", [208], False, None),
    # 05. Ligue 1 23 JL (4 clubs)
    ("05. Ligue 1 23 JL/Images/AS Monaco FC", [112], False, None),
    ("05. Ligue 1 23 JL/Images/Olympique Lyonnais", [181], False, None),
    ("05. Ligue 1 23 JL/Images/Olympique Marseille", [113], False, None),
    ("05. Ligue 1 23 JL/Images/Paris Saint-Germain FC", [114], False, None),
    # 07. Serie A 23 JL (10 clubs)
    ("07. Serie A 23 JL/Images/AC Milan", [121], False, None),
    ("07. Serie A 23 JL/Images/ACF Fiorentina", [124], False, None),
    ("07. Serie A 23 JL/Images/AS Roma", [125], False, None),
    ("07. Serie A 23 JL/Images/Atalanta BC", [234], False, None),
    ("07. Serie A 23 JL/Images/Como 1907", [188], False, None),
    ("07. Serie A 23 JL/Images/FC Internazionale", [119], False, None),
    ("07. Serie A 23 JL/Images/Juventus", [120], False, None),
    ("07. Serie A 23 JL/Images/SS Lazio", [122], False, None),
    ("07. Serie A 23 JL/Images/SSC Napoli", [327], False, None),
    ("07. Serie A 23 JL/Images/Venezia", [4229], False, None),
    # 08. Serie B 23 JL (1 club)
    ("08. Serie B 23 JL/Images/Brescia Calcio", [187], False, None),
    # 09. Eredivisie JL (1 club)
    ("09. Eredivisie JL/Images/AFC Ajax", [116], False, None),
    # 13. LaLiga EA SPORTS JL (19 clubs)
    ("13. LaLiga EA SPORTS JL/Images/Athletic Club", [258], False, None),
    ("13. LaLiga EA SPORTS JL/Images/Atlético de Madrid", [172], False, None),
    ("13. LaLiga EA SPORTS JL/Images/CA Osasuna", [263], False, None),
    ("13. LaLiga EA SPORTS JL/Images/Deportivo Alavés", [4145], False, None),
    ("13. LaLiga EA SPORTS JL/Images/Deportivo La Coruna", [111], False, None),
    ("13. LaLiga EA SPORTS JL/Images/Elche CF", [368], False, None),
    ("13. LaLiga EA SPORTS JL/Images/FC Barcelona", [108], False, None),
    ("13. LaLiga EA SPORTS JL/Images/Getafe CF", [362], False, None),
    ("13. LaLiga EA SPORTS JL/Images/Levante UD", [366], False, None),
    ("13. LaLiga EA SPORTS JL/Images/Malaga", [260], False, None),
    ("13. LaLiga EA SPORTS JL/Images/RC Celta de Vigo", [195], False, None),
    ("13. LaLiga EA SPORTS JL/Images/RCD Espanyol", [259], False, None),
    ("13. LaLiga EA SPORTS JL/Images/Rayo Vallecano", [370], False, None),
    ("13. LaLiga EA SPORTS JL/Images/Real Betis", [194], False, None),
    ("13. LaLiga EA SPORTS JL/Images/Real Madrid CF", [109], False, None),
    ("13. LaLiga EA SPORTS JL/Images/Real Sociedad", [196], False, None),
    ("13. LaLiga EA SPORTS JL/Images/Sevilla FC", [265], False, None),
    ("13. LaLiga EA SPORTS JL/Images/Valencia CF", [110], False, None),
    ("13. LaLiga EA SPORTS JL/Images/Villarreal CF", [267], False, None),
    # 14. Laliga Hypermotions JL (17 clubs -> 19 tid slots)
    ("14. Laliga Hypermotions JL/Images/Albacete", [4302], False, None),
    ("14. Laliga Hypermotions JL/Images/Almeria", [357], False, None),
    ("14. Laliga Hypermotions JL/Images/Cadiz CF", [4308], False, None),
    ("14. Laliga Hypermotions JL/Images/Cd Tenerife", [4147], False, None),
    ("14. Laliga Hypermotions JL/Images/Cordoba", [359], False, None),
    ("14. Laliga Hypermotions JL/Images/Cultural Leonesa", [4252], False, None),
    ("14. Laliga Hypermotions JL/Images/Eibar", [4146], False, None),
    ("14. Laliga Hypermotions JL/Images/Girona", [2187, 4288], False, None),
    ("14. Laliga Hypermotions JL/Images/Granada CF", [1765], False, None),
    ("14. Laliga Hypermotions JL/Images/Huesca", [2188, 4314], False, None),
    ("14. Laliga Hypermotions JL/Images/Las Palmas", [364], False, None),
    ("14. Laliga Hypermotions JL/Images/Leganes", [4272], False, None),
    ("14. Laliga Hypermotions JL/Images/RCD Mallorca", [4298], False, None),
    ("14. Laliga Hypermotions JL/Images/Real Oviedo", [4260], False, None),
    ("14. Laliga Hypermotions JL/Images/Real Valladolid", [266], False, None),
    ("14. Laliga Hypermotions JL/Images/Real Zaragoza", [268], False, None),
    ("14. Laliga Hypermotions JL/Images/Sporting Gijon", [363], False, None),
    # 18. Others European JL (1 club in PES 2018 Team.bin)
    ("18. Others European JL/Images/Malmo", [1702], False, None),
    # 28. AFC Champions League JL (4 mapped Saudi Pro League clubs)
    ("28. AFC Champions League JL/Al-nassr", [1921], False, None),
    ("28. AFC Champions League JL/Al hilal", [4910], False, None),
    ("28. AFC Champions League JL/Al ittihad", [1923], False, None),
    ("28. AFC Champions League JL/Al ahli", [2540], False, None),
    # 29. National Teams - Corrected JL (57 National Teams — KITS ONLY, flags preserved!)
    ("29. National Teams - Corrected JL/Images/Afrika/Algeria", [1040], True, None),
    ("29. National Teams - Corrected JL/Images/Afrika/Burkina Faso", [1044], True, None),
    ("29. National Teams - Corrected JL/Images/Afrika/Camerun", [36], True, None),
    ("29. National Teams - Corrected JL/Images/Afrika/Egypt", [34], True, None),
    ("29. National Teams - Corrected JL/Images/Afrika/Ghana", [1058], True, None),
    ("29. National Teams - Corrected JL/Images/Afrika/Guinea", [1059], True, None),
    ("29. National Teams - Corrected JL/Images/Afrika/Mali", [1067], True, None),
    ("29. National Teams - Corrected JL/Images/Afrika/Marocco", [32], True, None),
    ("29. National Teams - Corrected JL/Images/Afrika/Nigeria", [35], True, None),
    ("29. National Teams - Corrected JL/Images/Afrika/Pantai Gading", [1051], True, None),
    ("29. National Teams - Corrected JL/Images/Afrika/Senegal", [38], True, None),
    ("29. National Teams - Corrected JL/Images/Afrika/South Afrika", [37], True, None),
    ("29. National Teams - Corrected JL/Images/Afrika/Tunisia", [33], True, None),
    ("29. National Teams - Corrected JL/Images/Afrika/Zambia", [1083], True, None),
    ("29. National Teams - Corrected JL/Images/Asia/Australia", [57], True, None),
    ("29. National Teams - Corrected JL/Images/Asia/China", [54], True, None),
    ("29. National Teams - Corrected JL/Images/Asia/Indonesia", [1013], True, None),
    ("29. National Teams - Corrected JL/Images/Asia/Iran", [55], True, None),
    ("29. National Teams - Corrected JL/Images/Asia/Iraq", [1010], True, None),
    ("29. National Teams - Corrected JL/Images/Asia/Japan", [52], True, None),
    ("29. National Teams - Corrected JL/Images/Asia/Jordan", [1011], True, None),
    ("29. National Teams - Corrected JL/Images/Asia/Libanon", [1015], True, None),
    ("29. National Teams - Corrected JL/Images/Asia/North Korea", [1012], True, None),
    ("29. National Teams - Corrected JL/Images/Asia/Oman", [1022], True, None),
    ("29. National Teams - Corrected JL/Images/Asia/Qatar", [1026], True, None),
    ("29. National Teams - Corrected JL/Images/Asia/Saudi arabia", [56], True, None),
    ("29. National Teams - Corrected JL/Images/Asia/South Korea", [53], True, None),
    ("29. National Teams - Corrected JL/Images/Asia/Uae", [1032], True, None),
    ("29. National Teams - Corrected JL/Images/Asia/Uzbekistan", [1184], True, None),
    ("29. National Teams - Corrected JL/Images/Europe/AUSTRIA 2022 KITS BY PENCHO GALLETA", [21], True, None),
    ("29. National Teams - Corrected JL/Images/Europe/Belgia", [9], True, None),
    ("29. National Teams - Corrected JL/Images/Europe/Croasia", [24], True, None),
    ("29. National Teams - Corrected JL/Images/Europe/Denmark", [15], True, None),
    ("29. National Teams - Corrected JL/Images/Europe/England", [5], True, None),
    ("29. National Teams - Corrected JL/Images/Europe/France", [8], True, None),
    ("29. National Teams - Corrected JL/Images/Europe/German", [14], True, None),
    ("29. National Teams - Corrected JL/Images/Europe/Italy", [12], True, None),
    ("29. National Teams - Corrected JL/Images/Europe/Netherland", [10], True, None),
    ("29. National Teams - Corrected JL/Images/Europe/Norwegia", [16], True, None),
    ("29. National Teams - Corrected JL/Images/Europe/Poland", [19], True, None),
    ("29. National Teams - Corrected JL/Images/Europe/Portugal", [6], True, None),
    ("29. National Teams - Corrected JL/Images/Europe/Spain", [7], True, None),
    ("29. National Teams - Corrected JL/Images/North & Central Amerika/Costarica", [42], True, None),
    ("29. National Teams - Corrected JL/Images/North & Central Amerika/Honduras", [43], True, None),
    ("29. National Teams - Corrected JL/Images/North & Central Amerika/Jamaika", [41], True, None),
    ("29. National Teams - Corrected JL/Images/North & Central Amerika/Mexico", [40], True, None),
    ("29. National Teams - Corrected JL/Images/North & Central Amerika/Usa", [39], True, None),
    ("29. National Teams - Corrected JL/Images/South Amerika/Argentina", [50], True, None),
    ("29. National Teams - Corrected JL/Images/South Amerika/Bolivia", [1128], True, None),
    ("29. National Teams - Corrected JL/Images/South Amerika/Brazil", [45], True, None),
    ("29. National Teams - Corrected JL/Images/South Amerika/Chile", [47], True, None),
    ("29. National Teams - Corrected JL/Images/South Amerika/Colombia", [44], True, None),
    ("29. National Teams - Corrected JL/Images/South Amerika/Ekuador", [51], True, None),
    ("29. National Teams - Corrected JL/Images/South Amerika/Paraguay", [48], True, None),
    ("29. National Teams - Corrected JL/Images/South Amerika/Peru", [46], True, None),
    ("29. National Teams - Corrected JL/Images/South Amerika/Uruguay", [49], True, None),
    ("29. National Teams - Corrected JL/Images/South Amerika/Venezuela", [1129], True, None),
]

STANDALONE_CLUB_LOGOS: List[Tuple[str, List[int]]] = [
    ("04. SkyBet Championship JL/LOGO/BARNSLEY EMBLEM.png", [1588]),
    ("04. SkyBet Championship JL/LOGO/HUDDERSFIELD EMBLEM.png", [2610]),
    ("04. SkyBet Championship JL/LOGO/READING EMBLEM.png", [391]),
    ("07. Serie A 23 JL/Images/Hellas Verona FC/HellasLOGpesuni.png", [336]),
]

# All 18 BRI Super League club IDs (must stay licensed in Team.bin!)
BRI_1302_TIDS: Set[int] = set(BRI_TARGET_TIDS)

PS_BATCH_SCRIPT = r"""
param([string]$LogoTsv, [string]$KitColorTsv, [string]$KitColorOut, [string]$GenGkPng)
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

# Generate clean brandless dark charcoal 512x512 fallback GK kit PNG
if ($GenGkPng) {
    $gkBmp = New-Object System.Drawing.Bitmap(512, 512, [System.Drawing.Imaging.PixelFormat]::Format24bppRgb)
    $g = [System.Drawing.Graphics]::FromImage($gkBmp)
    $g.Clear([System.Drawing.Color]::FromArgb(32, 36, 42))
    $gkBmp.Save($GenGkPng, [System.Drawing.Imaging.ImageFormat]::Png)
    $g.Dispose(); $gkBmp.Dispose()
}

foreach ($line in Get-Content -LiteralPath $LogoTsv -Encoding UTF8) {
    if (-not $line.Trim()) { continue }
    $p = $line.Split("`t")
    Resize-SquarePng $p[0] $p[1] ([int]$p[2])
}

$outLines = New-Object System.Collections.Generic.List[string]
foreach ($line in Get-Content -LiteralPath $KitColorTsv -Encoding UTF8) {
    if (-not $line.Trim()) { continue }
    $p = $line.Split("`t")
    $key = $p[0]; $src = $p[1]
    $bmp = New-Object System.Drawing.Bitmap($src)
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

SKIP_DIR_RE = re.compile(r"(?i)(press|prensa|partners|manager|sponsor)")
SKIP_FILE_RE = re.compile(
    r"(?i)(press|stadium|stapesuni|stpesuni|stadion|manager|manpesuni|"
    r"man\s+jackliee|man\.png$|xavi\.png$|garitano|ambriz|calero|alberto\s+lopez|"
    r"parkhang|chenghoe|tatsumayosh)"
)
LOGO_NAME_RE = re.compile(r"(?i)(logo\b|logo[\s_.-]|emblem|logpesuni|logopesuni|logpeusni|_l\.png$)")
KIT_TOKEN_RE = re.compile(
    r"(?i)(home|away|awayy|third|thitd|3rd|3th|fourth|4th|alternate|casa|visita|"
    r"goalkeeper|(?:^|[\s_-])gk[0-9a-z]*\b|gkpesuni|gkpesu|(?:^|[_\s-])p[12](?:[-_0-9]|$)|"
    r"(?:^|[_\s-])g[123](?:[-_0-9]|$)|uzbekistan[pg][12]|tunisia[pg][12]|^austria h$)"
)


def read_png_dims(path: str) -> Tuple[int, int]:
    with open(path, "rb") as f:
        hdr = f.read(24)
    if len(hdr) >= 24 and hdr[:8] == b"\x89PNG\r\n\x1a\n":
        return struct.unpack(">2I", hdr[16:24])
    return (0, 0)


def is_ignored_png(rel_path: str) -> bool:
    parts = rel_path.replace("\\", "/").split("/")
    for d in parts[:-1]:
        if SKIP_DIR_RE.search(d):
            return True
    fn = parts[-1]
    return bool(SKIP_FILE_RE.search(fn))


def select_club_logo(folder: str, fallback_logo: Optional[str]) -> Optional[str]:
    primary: List[Tuple[int, str]] = []
    bare: List[str] = []
    for r, _, fs in os.walk(folder):
        rel_dir = os.path.relpath(r, folder).replace("\\", "/")
        if rel_dir != "." and any(seg.lower() == "kits" or SKIP_DIR_RE.search(seg) for seg in rel_dir.split("/")):
            continue
        for fn in sorted(fs):
            if not fn.lower().endswith(".png"):
                continue
            rel = os.path.relpath(os.path.join(r, fn), folder).replace("\\", "/")
            if is_ignored_png(rel):
                continue
            full = os.path.join(r, fn)
            low = fn.lower()
            if LOGO_NAME_RE.search(fn):
                # Prefer primary Logo over Logo2 / Logo3
                rank = 0 if not re.search(r"logo[23]", low) else 1
                primary.append((rank, full))
            elif not KIT_TOKEN_RE.search(os.path.splitext(fn)[0]) and "jackliee" not in low:
                bare.append(full)
    if primary:
        primary.sort(key=lambda x: (x[0], x[1]))
        return primary[0][1]
    if bare:
        return bare[0]
    if fallback_logo and os.path.isfile(fallback_logo):
        return fallback_logo
    return None


def classify_folder_kits(folder: str, selected_logo: Optional[str]) -> Dict[str, str]:
    cands: List[Tuple[int, str, str]] = []  # (priority, stem_lower, full_path)
    for r, _, fs in os.walk(folder):
        for fn in sorted(fs):
            if not fn.lower().endswith(".png"):
                continue
            full = os.path.join(r, fn)
            if selected_logo and os.path.normcase(full) == os.path.normcase(selected_logo):
                continue
            rel = os.path.relpath(full, folder).replace("\\", "/")
            if is_ignored_png(rel):
                continue
            low = fn.lower()
            if LOGO_NAME_RE.search(fn) or "flag" in low:
                continue
            w, h = read_png_dims(full)
            if w != h or w < 1024:
                continue
            stem = os.path.splitext(fn)[0].lower().strip()
            # Priority: prefer 24-25 variants, then primary (non-2/3/x4/_1_1/_2_1)
            prio = 10
            if "24-25" in stem:
                prio -= 5
            if re.search(r"(home2|away2|gk2|gk3|gkx4|casa242|p1-2|p12|_1_[123]_|_2_[123]_|h_v1)", stem):
                prio += 5
            cands.append((prio, stem, full))

    cands.sort(key=lambda x: (x[0], x[1]))
    slots: Dict[str, str] = {}
    fourth_fallback: Optional[str] = None

    for _, stem, full in cands:
        if "home" in stem or "casa" in stem or re.search(r"(?:^|[_\s-])p1(?:[-_0-9]|$)|uzbekistanp1|tunisiap1|^austria h$", stem):
            slots.setdefault("p1", full)
        elif "away" in stem or "visita" in stem or re.search(r"(?:^|[_\s-])p2(?:[-_0-9]|$)|uzbekistanp2|tunisiap2", stem):
            slots.setdefault("p2", full)
        elif any(tok in stem for tok in ("third", "thitd", "3rd", "3th", "alternate")):
            slots.setdefault("p3", full)
        elif "fourth" in stem or "4th" in stem:
            if fourth_fallback is None:
                fourth_fallback = full
        elif re.search(r"(?:^|[\s_-])gk[0-9a-z]*\b|gkpesuni|gkpesu|goalkeeper|(?:^|[_\s-])g[123](?:[-_0-9]|$)|uzbekistang1|tunisiag1", stem):
            slots.setdefault("g1", full)

    if "p3" not in slots and fourth_fallback is not None:
        slots["p3"] = fourth_fallback
    return slots


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Delta Data Pack 13.03 (WEPES Kelompok 1)")
    parser.add_argument("--dp-dir", default=r"pes2018_server-master\back-end\data\datapack")
    parser.add_argument("--dt10", default=r"pes2018_server-master\decrypted file\dt10_ps3.dat")
    parser.add_argument("--wepes-dir", default=r"pes2018_server-master\cpk\WEPES")
    parser.add_argument("--dds-tool", default=r"C:\Users\ZEA\.gemini\antigravity\brain\747aef69-2d21-412f-8a1e-f125278ed0fa\scratch\dds_downsampler.exe")
    parser.add_argument("--dp-version", default="13.03")
    args = parser.parse_args()

    t0 = time.time()
    dp_dir = os.path.abspath(args.dp_dir)
    wepes_dir = os.path.abspath(args.wepes_dir)
    dp1300_path = os.path.join(dp_dir, "dt80_1300E_ps3.cpk")
    manifest_path = os.path.join(dp_dir, "manifest.json")

    work_dir = tempfile.mkdtemp(prefix="pes18_wepes1303_")
    try:
        print("[1/5] Loading templates & existing uniform index from dt80_1300E_ps3.cpk...", flush=True)
        f1300 = read_cpk_files(dp1300_path)
        existing_1300_real_uni_tids: Set[int] = set()
        cl_tids_in_1300: Set[int] = set()
        gk_real_uni_in_1300: Set[int] = set()
        for p in f1300:
            if "/uniform/team/" in p and p.endswith("_realUni.bin"):
                parts = p.split("/")
                if len(parts) >= 2 and parts[-2].isdigit():
                    tid = int(parts[-2])
                    existing_1300_real_uni_tids.add(tid)
                    fn = parts[-1]
                    if f"{tid}_CL_" in fn:
                        cl_tids_in_1300.add(tid)
                    if fn == f"{tid}_DEF_GK1st_realUni.bin":
                        gk_real_uni_in_1300.add(tid)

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

        logo_dir = os.path.join(work_dir, "logos")
        kit_dds_dir = os.path.join(work_dir, "kits_dds")
        os.makedirs(logo_dir, exist_ok=True)
        os.makedirs(kit_dds_dir, exist_ok=True)
        gen_gk_png = os.path.join(work_dir, "gen_gk_charcoal.png")
        gen_gk_dds = os.path.join(kit_dds_dir, "gen_gk_charcoal.dds")

        logo_jobs: List[Tuple[str, str, int]] = []
        logo_targets: Dict[str, str] = {}
        kit_color_jobs: List[Tuple[str, str]] = []
        kit_dds_jobs: List[Tuple[str, str]] = []
        # (tids, slot, def_name, tex_base, out_dds, is_gen_gk)
        kit_meta: List[Tuple[List[int], str, str, str, str, bool]] = []
        new_1303_kit_tids: Set[int] = set()
        need_gen_gk = False

        print("[2/5] Scanning 35 competition logos, 101 clubs, and 57 National Teams...", flush=True)
        comp_logo_root = os.path.join(wepes_dir, "00. Competitions JL", "Logos")
        for cid, fn in sorted(COMP_LOGO_MAP.items()):
            src = os.path.join(comp_logo_root, fn)
            if not os.path.isfile(src):
                raise FileNotFoundError(f"Missing competition logo for CID {cid}: {src}")
            dst = os.path.join(logo_dir, f"emb_{cid:04d}_l.png")
            logo_jobs.append((src, dst, 256))
            logo_targets[f"common/render/symbol/emblemLc/emb_{cid:04d}_l.png"] = dst

        # Standalone club logos
        club_logo_count = 0
        for rel_logo, tids in STANDALONE_CLUB_LOGOS:
            src = os.path.join(wepes_dir, *rel_logo.split("/"))
            if not os.path.isfile(src):
                raise FileNotFoundError(f"Missing standalone logo: {src}")
            primary_tid = tids[0]
            o128 = os.path.join(logo_dir, f"e_{primary_tid}_128.png")
            o256 = os.path.join(logo_dir, f"e_{primary_tid}_256.png")
            logo_jobs.append((src, o128, 128))
            logo_jobs.append((src, o256, 256))
            for tid in tids:
                logo_targets[f"common/render/symbol/flag/emblem_{tid:04d}_r.png"] = o128
                logo_targets[f"common/render/symbol/flag/emblem_{tid:04d}_f.png"] = o128
                logo_targets[f"common/render/symbol/flag/emblem_{tid:04d}_r_l.png"] = o256
                logo_targets[f"common/render/symbol/flag/emblem_{tid:04d}_f_l.png"] = o256
            club_logo_count += 1

        slot_to_def = {"p1": "1st", "p2": "2nd", "p3": "3rd", "g1": "GK1st"}
        club_kit_teams = 0
        nt_kit_teams = 0

        for rel_folder, tids, is_nt, fallback_logo_rel in TEAM_FOLDER_MAP:
            folder = os.path.join(wepes_dir, *rel_folder.split("/"))
            if not os.path.isdir(folder):
                raise FileNotFoundError(f"Missing WEPES team folder: {folder}")
            fallback_logo = os.path.join(wepes_dir, *fallback_logo_rel.split("/")) if fallback_logo_rel else None

            selected_logo: Optional[str] = None
            if not is_nt:
                selected_logo = select_club_logo(folder, fallback_logo)
                if selected_logo:
                    primary_tid = tids[0]
                    o128 = os.path.join(logo_dir, f"e_{primary_tid}_128.png")
                    o256 = os.path.join(logo_dir, f"e_{primary_tid}_256.png")
                    logo_jobs.append((selected_logo, o128, 128))
                    logo_jobs.append((selected_logo, o256, 256))
                    for tid in tids:
                        logo_targets[f"common/render/symbol/flag/emblem_{tid:04d}_r.png"] = o128
                        logo_targets[f"common/render/symbol/flag/emblem_{tid:04d}_f.png"] = o128
                        logo_targets[f"common/render/symbol/flag/emblem_{tid:04d}_r_l.png"] = o256
                        logo_targets[f"common/render/symbol/flag/emblem_{tid:04d}_f_l.png"] = o256
                    club_logo_count += 1

            kslots = classify_folder_kits(folder, selected_logo)
            if "p1" not in kslots or "p2" not in kslots:
                raise RuntimeError(f"Missing mandatory Home/Away kit in {rel_folder}: found {sorted(kslots.keys())}")

            primary_tid = tids[0]
            for slot in ("p1", "p2", "p3", "g1"):
                if slot not in kslots:
                    continue
                ksrc = kslots[slot]
                tex_base = f"u{primary_tid:04d}{slot}"
                out_dds = os.path.join(kit_dds_dir, f"{tex_base}.dds")
                kit_color_jobs.append((tex_base, ksrc))
                kit_dds_jobs.append((ksrc, out_dds))
                kit_meta.append((tids, slot, slot_to_def[slot], tex_base, out_dds, False))

            # Mandatory GK1st fallback for teams without a GK PNG in WEPES
            if "g1" not in kslots:
                need_fb_for_team = (not is_nt) or any(tid not in gk_real_uni_in_1300 for tid in tids)
                if need_fb_for_team:
                    need_gen_gk = True
                    tex_base = f"u{primary_tid:04d}g1"
                    kit_meta.append((tids, "g1", "GK1st", tex_base, gen_gk_dds, True))

            for tid in tids:
                new_1303_kit_tids.add(tid)
            if is_nt:
                nt_kit_teams += 1
            else:
                club_kit_teams += 1

        if need_gen_gk:
            kit_dds_jobs.append((gen_gk_png, gen_gk_dds))

        print(
            f"      Queued {len(COMP_LOGO_MAP)} comp logos, {club_logo_count} club logos, "
            f"{club_kit_teams} clubs + {nt_kit_teams} NTs ({len(kit_dds_jobs)} kit DDS textures)",
            flush=True,
        )

        print("[3/5] Resizing logos & sampling kit colors via PowerShell System.Drawing...", flush=True)
        logo_tsv = os.path.join(work_dir, "logos.tsv")
        kit_col_tsv = os.path.join(work_dir, "kit_colors.tsv")
        kit_col_out = os.path.join(work_dir, "kit_colors_out.tsv")
        ps1_path = os.path.join(work_dir, "batch_ps.ps1")
        with open(logo_tsv, "w", encoding="utf-8") as f:
            for src, dst, sz in logo_jobs:
                f.write(f"{src}\t{dst}\t{sz}\n")
        with open(kit_col_tsv, "w", encoding="utf-8") as f:
            for k, src in kit_color_jobs:
                f.write(f"{k}\t{src}\n")
        with open(ps1_path, "w", encoding="utf-8") as f:
            f.write(PS_BATCH_SCRIPT)

        res_ps = subprocess.run(
            [
                "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps1_path,
                "-LogoTsv", logo_tsv, "-KitColorTsv", kit_col_tsv, "-KitColorOut", kit_col_out,
                "-GenGkPng", gen_gk_png if need_gen_gk else "",
            ],
            capture_output=True, text=True, check=True,
        )
        print(f"      {res_ps.stdout.strip()}", flush=True)

        entries: Dict[str, bytes] = {}
        for rel_p, fpath in logo_targets.items():
            entries[rel_p] = open(fpath, "rb").read()

        kit_colors: Dict[str, Tuple[Tuple[int, int, int], Tuple[int, int, int]]] = {}
        for line in open(kit_col_out, "r", encoding="utf-8"):
            if not line.strip():
                continue
            p = line.strip().split("\t")
            kit_colors[p[0]] = ((int(p[1]), int(p[2]), int(p[3])), (int(p[4]), int(p[5]), int(p[6])))

        print(f"[4/5] Converting {len(kit_dds_jobs)} kit PNGs -> 512x512 DXT1 PS3 DDS...", flush=True)
        kit_tsv = os.path.join(work_dir, "kits_dds.tsv")
        with open(kit_tsv, "w", encoding="utf-8") as f:
            for src, dst in kit_dds_jobs:
                f.write(f"{src}\t{dst}\n")
        res_dds = subprocess.run([args.dds_tool, "kitpngbatch", kit_tsv], capture_output=True, text=True, check=True)
        print(f"      {res_dds.stdout.strip()}", flush=True)

        gen_gk_wesys: Optional[bytes] = None
        if need_gen_gk:
            gen_gk_wesys = wesys_compress_ps3_asset(open(gen_gk_dds, "rb").read())

        for tids, slot, def_name, tex_base, out_dds, is_gen_gk in kit_meta:
            if is_gen_gk:
                shirt_rgb, short_rgb = (32, 36, 42), (32, 36, 42)
                fonts = font_light
                dds_wesys = gen_gk_wesys
                assert dds_wesys is not None
            else:
                shirt_rgb, short_rgb = kit_colors[tex_base]
                luma = 0.299 * shirt_rgb[0] + 0.587 * shirt_rgb[1] + 0.114 * shirt_rgb[2]
                fonts = font_dark if luma > 165 else font_light
                dds_wesys = wesys_compress_ps3_asset(open(out_dds, "rb").read())

            uni_bytes = build_real_uni_bin(tmpl_120, tex_base, shirt_rgb, short_rgb)
            for tid in tids:
                entries[f"common/character0/model/character/uniform/team/{tid}/{tid}_DEF_{def_name}_realUni.bin"] = uni_bytes
                if tid in cl_tids_in_1300:
                    entries[f"common/character0/model/character/uniform/team/{tid}/{tid}_CL_{def_name}_realUni.bin"] = uni_bytes

            entries[f"common/character0/model/character/uniform/texture/{tex_base}.dds"] = dds_wesys
            entries[f"common/character0/model/character/uniform/texture/{tex_base}_mask.dds"] = flat_mask
            entries[f"common/character0/model/character/uniform/texture/{tex_base}_back.dds"] = fonts["back"]
            entries[f"common/character0/model/character/uniform/texture/{tex_base}_leg.dds"] = fonts["leg"]
            entries[f"common/character0/model/character/uniform/texture/{tex_base}_name.dds"] = fonts["name"]

        # Build Team.bin & Competition.bin with union of all licensed realUni teams
        all_real_uni_tids = existing_1300_real_uni_tids | BRI_1302_TIDS | new_1303_kit_tids
        team_bin_comp, renamed, licensed = build_licensed_team_bin(os.path.abspath(args.dt10), all_real_uni_tids)
        comp_bin_comp, comp_lic = build_licensed_competition_bin(os.path.abspath(args.dt10))
        entries["common/etc/pesdb/Team.bin"] = team_bin_comp
        entries["common/etc/pesdb/Competition.bin"] = comp_bin_comp
        entries["common/etc/version/version_dp.bin"] = (args.dp_version.encode("ascii") + b"\x00" * 16)[:16]
        print(
            f"      Team.bin: {renamed} renamed, {licensed} newly licensed (total realUni={len(all_real_uni_tids)}) | "
            f"Competition.bin: {comp_lic} newly licensed",
            flush=True,
        )

        print(f"[5/5] Packing dt80_1303E_ps3.cpk ({len(entries)} entries) & updating manifest.json -> {args.dp_version}...", flush=True)
        info_1303 = write_cpk_entry(dp_dir, 1303, list(entries.items()))
        print(
            f"      Wrote {info_1303['filename']}: {len(entries)} entries, "
            f"{info_1303['size']/1048576:.2f} MB | MD5={info_1303['md5']}",
            flush=True,
        )

        with open(manifest_path, "r", encoding="utf-8") as f:
            manifest = json.load(f)
        files_list = [x for x in manifest.get("files", []) if x.get("filename") != info_1303["filename"]]
        files_list.append(info_1303)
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
