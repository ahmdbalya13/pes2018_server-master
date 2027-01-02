"""
Parser for Unmasked PES 2020/2021 .ted Team Export files -> PES 2018 PS3 BRI Super League Indonesia.

Maps the 18 BRI Super League clubs onto 18 of the 20 Asian PAS League (CID 41) team_ids
(dropping 200 WE UNITED & 2698 MOUQABARAM from CID 41/44 and adjusting CompetitionRegulation.bin
to 18 teams so BRI Super League stands as a pure 18-club Indonesian league in Asia/Oceania,
while restoring all 20 Brazilian League clubs in CID 21).
"""
import csv
import os
import re
import struct
from typing import Dict, List, Tuple

POS_NAMES = ["GK", "CB", "LB", "RB", "DMF", "CMF", "LMF", "RMF", "AMF", "LWF", "RWF", "SS", "CF"]

# (p18_pas_tid, ted_filename, club_name, abbr)
# Placed onto the 18 Asian PAS League (CID 41) slots; 2689 (Persib) & 2690 (Persija)
# also headline CID 84 (Asian Super Cup).
BRI_SLOT_MAP: List[Tuple[int, str, str, str]] = [
    (2689, "step2_ind_persib_jackliee_unmasked.ted", "PERSIB BANDUNG", "PSB"),
    (2690, "step2_ind_persija_jackliee_unmasked.ted", "PERSIJA JAKARTA", "JKT"),
    (2398, "step2_ind_bali_jackliee_unmasked.ted", "BALI UNITED FC", "BLU"),
    (2399, "step2_ind_persebaya_jackliee_unmasked.ted", "PERSEBAYA SURABAYA", "SRB"),
    (2400, "step2_ind_arema_jackliee_unmasked.ted", "AREMA FC", "AFC"),
    (2401, "step2_ind_borneo_jackliee_unmasked.ted", "BORNEO FC SAMARINDA", "BRN"),
    (2402, "step2_ind_dewa_jackliee_unmasked.ted", "DEWA UNITED BANTEN FC", "DWU"),
    (2403, "step2_ind_psm_jackliee_unmasked.ted", "PSM MAKASSAR", "PSM"),
    (2404, "step2_ind_madura_jackliee_unmasked.ted", "MADURA UNITED", "MDR"),
    (2405, "step2_ind_persik_jackliee_unmasked.ted", "PERSIK KEDIRI", "KDR"),
    (2406, "step2_ind_persita_jackliee_unmasked.ted", "PERSITA TANGERANG", "TAN"),
    (2407, "step2_ind_pss_jackliee_unmasked.ted", "PSS SLEMAN", "PSS"),
    (2408, "step2_ind_psim_jackliee_unmasked.ted", "PSIM YOGYAKARTA", "PSY"),
    (2409, "step2_ind_persijap_jackliee_unmasked.ted", "PERSIJAP JEPARA", "PSJ"),
    (2691, "step2_ind_bhayangkara_jackliee_unmasked.ted", "BHAYANGKARA LAMPUNG FC", "BPL"),
    (2692, "step2_ind_garudayaksa_jackliee_unmasked.ted", "GARUDAYAKSA FC", "GFC"),
    (2693, "step2_ind_isenmulang_jackliee_unmasked.ted", "ISENMULANG KALTENG FC", "IFC"),
    (2697, "step2_ind_java_jackliee_unmasked.ted", "JAVA UNITED FC", "JFC"),
]

BRI_TARGET_TIDS = {tid for tid, _, _, _ in BRI_SLOT_MAP}


def _read_bits_le(rec: bytes, bit_offset: int, width: int) -> int:
    val = 0
    for i in range(width):
        b = bit_offset + i
        val |= ((rec[b // 8] >> (b % 8)) & 1) << i
    return val


def _slot7(rec: bytes, word_off: int, k: int) -> int:
    u = struct.unpack_from("<I", rec, word_off)[0]
    return max(40, min(99, (u >> (7 * k)) & 0x7F))


def parse_unmasked_ted(ted_path: str) -> Dict[str, object]:
    """Parse one unmasked PES 2020/2021 .ted file (14,820 B) into club metadata, kit names, and players."""
    b = open(ted_path, "rb").read()
    club_name = b[0xB8:0xFE].split(b"\x00")[0].decode("utf-8", "ignore").strip()
    abbr = b[0xFE:0x102].split(b"\x00")[0].decode("utf-8", "ignore").strip()
    emblem_png = b[0x1F7:0x239].split(b"\x00")[0].decode("utf-8", "ignore").strip()
    kit_pngs = [m.group(0).decode("utf-8", "ignore") for m in re.finditer(rb"[A-Za-z0-9 _.-]+\.png", b[0x0680:0x0918])]

    # Squad order PIDs (40 x u32_le @ 0x02f8) and shirt numbers (40 x u16_le @ 0x0398)
    sq_pids = struct.unpack_from("<40I", b, 0x02F8)
    sq_shirts = struct.unpack_from("<40H", b, 0x0398)

    rec_by_pid: Dict[int, Dict[str, object]] = {}
    for i in range(40):
        poff = 0x0918 + i * 0x138
        if poff + 240 > len(b):
            break
        rec = b[poff : poff + 240]
        rpid = struct.unpack_from("<I", rec, 0)[0]
        name = rec[0x36:0x73].split(b"\x00")[0].decode("utf-8", "ignore").strip()
        if rpid == 0 or not name:
            continue
        shirt_name = rec[0xB0:0xF0].split(b"\x00")[0].decode("ascii", "ignore").strip() or name
        h_cm = max(158, min(208, rec[0x0A]))
        w_kg = max(50, min(110, rec[0x0B]))
        pos_code = _read_bits_le(rec, 269, 4)
        if pos_code > 12:
            pos_code = 5
        is_gk = (pos_code == 0)

        u0e = struct.unpack_from("<H", rec, 0x0E)[0]
        att = max(40, min(99, u0e & 0x7F))
        bc = max(40, min(99, (u0e >> 7) & 0x7F))
        gk_aw = _slot7(rec, 0x1C, 2) if is_gk else 40
        gk_cat = _slot7(rec, 0x1C, 3) if is_gk else 40
        gk_clr = _slot7(rec, 0x20, 0) if is_gk else 40
        gk_ref = _slot7(rec, 0x24, 1) if is_gk else 40
        gk_cov = max(40, min(99, round((gk_aw + gk_clr + gk_ref) / 3))) if is_gk else 40

        stats = {
            "attacking_prowess": att,
            "ball_control": bc,
            "dribbling": _slot7(rec, 0x10, 0),
            "low_pass": _slot7(rec, 0x10, 2),
            "lofted_pass": _slot7(rec, 0x10, 3),
            "finishing": _slot7(rec, 0x14, 0),
            "header": _slot7(rec, 0x14, 1),
            "speed": _slot7(rec, 0x14, 2),
            "explosive_power": _slot7(rec, 0x14, 3),
            "physical_contact": _slot7(rec, 0x18, 0),
            "jump": _slot7(rec, 0x18, 1),
            "kicking_power": _slot7(rec, 0x18, 2),
            "body_control": _slot7(rec, 0x18, 3),
            "swerve": _slot7(rec, 0x1C, 0),
            "stamina": _slot7(rec, 0x1C, 1),
            "defensive_prowess": _slot7(rec, 0x24, 0),
            "ball_winning": _slot7(rec, 0x24, 2),
            "goalkeeping": gk_aw,
            "catching": gk_cat,
            "clearing": gk_clr,
            "reflexes": gk_ref,
            "coverage": gk_cov,
        }
        rec_by_pid[rpid] = {
            "raw_pid": rpid,
            "name": name,
            "shirt_name": shirt_name,
            "pos_code": pos_code,
            "pos": POS_NAMES[pos_code],
            "height_cm": h_cm,
            "weight_kg": w_kg,
            "stats": stats,
        }

    # Build ordered squad list using 0x02f8 order + 0x0398 shirt numbers
    players: List[Dict[str, object]] = []
    seen_rpids = set()
    for rpid, shirt in zip(sq_pids, sq_shirts):
        if rpid in rec_by_pid and rpid not in seen_rpids:
            p = dict(rec_by_pid[rpid])
            p["shirt_number"] = int(shirt)
            players.append(p)
            seen_rpids.add(rpid)
    for rpid, p in rec_by_pid.items():
        if rpid not in seen_rpids:
            p2 = dict(p)
            p2["shirt_number"] = 0
            players.append(p2)

    return {
        "club_name": club_name,
        "abbr": abbr,
        "emblem_png": emblem_png,
        "kit_pngs": kit_pngs,
        "players": players,
    }


def load_all_bri_clubs(unmasked_dir: str, export_csv_path: str = "") -> List[Dict[str, object]]:
    """Load all 18 BRI Super League clubs mapped onto Brazilian League tid slots and optionally export CSV."""
    clubs: List[Dict[str, object]] = []
    csv_rows: List[Dict[str, object]] = []

    for p18_tid, fn, disp_name, abbr in BRI_SLOT_MAP:
        fp = os.path.join(unmasked_dir, fn)
        if not os.path.isfile(fp):
            raise FileNotFoundError(f"Missing unmasked TED file: {fp}")
        parsed = parse_unmasked_ted(fp)
        parsed["p18_tid"] = p18_tid
        parsed["disp_name"] = disp_name
        parsed["disp_abbr"] = abbr
        clubs.append(parsed)
        for idx, p in enumerate(parsed["players"]):
            row = {
                "p18_team_id": p18_tid,
                "club": disp_name,
                "abbr": abbr,
                "order_idx": idx,
                "shirt_number": p["shirt_number"],
                "name": p["name"],
                "shirt_name": p["shirt_name"],
                "pos": p["pos"],
                "height_cm": p["height_cm"],
                "weight_kg": p["weight_kg"],
            }
            row.update(p["stats"])
            csv_rows.append(row)

    if export_csv_path and csv_rows:
        os.makedirs(os.path.dirname(os.path.abspath(export_csv_path)), exist_ok=True)
        with open(export_csv_path, "w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(csv_rows[0].keys()))
            writer.writeheader()
            writer.writerows(csv_rows)

    return clubs
