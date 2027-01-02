"""
eFootball (dt870 unpacked Player.bin + CSVs) -> PES 2018 PS3 (BLUS31612) Live Update Builder.

Reads:
  1. Decrypted PES 2018 PS3 dt10_ps3.dat (base Player.bin, Team.bin, PlayerAssignment.bin)
  2. Unpacked eFootball Player.bin (400B/record, Little-Endian bit-packed stats)
  3. eFootball CSV exports (players.csv, player_assignments.csv, teams.csv)

Produces:
  - back-end/data/livedata/LIVE00000000 (CriWare CPK v7 with WESYS BE Player.bin + PlayerAssignment.bin)
  - back-end/data/livedata/manifest.json

Usage:
  # Safe 5-club test (Barcelona, Real Madrid, Man City, Arsenal, Liverpool):
  python tools/build_efootball_live_update.py --clubs 108,109,173,101,103 --version 20261223

  # All 243 matching clubs:
  python tools/build_efootball_live_update.py --all-clubs --version 20261224
"""
import argparse
import csv
import hashlib
import json
import os
import struct
import sys
from typing import Any, Dict, List, Optional, Set, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_live_update import (
    build_cpk,
    load_player_names,
    load_team_names,
    parse_utf,
    read_cpk_files,
    wesys_compress,
    wesys_decompress,
)

# ---------------------------------------------------------------------------
# Bit-level readers/writers
# ---------------------------------------------------------------------------

def read_bits_le(rec: bytes, bit_offset: int, width: int) -> int:
    val = 0
    for i in range(width):
        b = bit_offset + i
        val |= ((rec[b // 8] >> (b % 8)) & 1) << i
    return val


def read_bits_be(rec: bytes, bit_offset: int, width: int) -> int:
    val = 0
    for i in range(width):
        b = bit_offset + i
        val = (val << 1) | ((rec[b // 8] >> (7 - (b % 8))) & 1)
    return val


def write_bits_be(buf: bytearray, bit_offset: int, width: int, value: int) -> None:
    mask = (1 << width) - 1
    value &= mask
    for i in range(width):
        b = bit_offset + i
        bit = (value >> (width - 1 - i)) & 1
        byte_idx = b // 8
        bit_pos = 7 - (b % 8)
        if bit:
            buf[byte_idx] |= (1 << bit_pos)
        else:
            buf[byte_idx] &= ~(1 << bit_pos)


# ---------------------------------------------------------------------------
# eFootball 400-byte Player.bin stat map (verified on v5 dt870_console_win.cpk)
# Each field is 6 bits (LSB-first), displayed value = raw + 40
# ---------------------------------------------------------------------------
EF_STAT_BITS: Dict[str, int] = {
    "kicking_power":       390,
    "def_engagement":      396,
    "ball_control":        402,
    "heading":             408,
    "jump":                416,
    "gk_awareness":        422,
    "gk_catching":         428,
    "curl":                434,
    "speed":               440,
    "tackling":            454,
    "gk_parrying":         460,
    "gk_reach":            466,
    "stamina":             472,
    "acceleration":        480,
    "dribbling":           486,
    "offensive_awareness": 492,
    "balance":             498,
    "aggression":          504,
    "physical_contact":    512,
    "low_pass":            518,
    "finishing":           524,
    "lofted_pass":         530,
    "place_kicking":       536,
    "defensive_awareness": 544,
    "tight_possession":    550,
}

# ---------------------------------------------------------------------------
# PES 2018 PS3 192-byte Player.bin stat map (verified on dt10_ps3.dat)
# Each ability is 6 bits (MSB-first BE), stored as (val - 40) in [0..59]
# ---------------------------------------------------------------------------
P18_STAT_BITS: Dict[str, int] = {
    "low_pass":          142,
    "goalkeeping":       148,
    "defensive_prowess": 154,
    "ball_control":      160,
    "header":            166,
    "jump":              172,
    "catching":          178,
    "clearing":          184,
    "speed":             192,
    "ball_winning":      198,
    "attacking_prowess": 204,
    "reflexes":          210,
    "coverage":          216,
    "swerve":            224,
    "stamina":           230,
    "explosive_power":   236,
    "dribbling":         242,
    "kicking_power":     248,
    "finishing":         256,
    "body_control":      262,
    "physical_contact":  268,
    "lofted_pass":       274,
}

POS_MAP = {
    "GK": 0, "CB": 1, "LB": 2, "RB": 3,
    "DMF": 4, "CMF": 5, "LMF": 6, "RMF": 7,
    "AMF": 8, "LWF": 9, "RWF": 10, "SS": 11, "CF": 12,
}


def decode_ef_stats(rec: bytes, boost: int = 5) -> Dict[str, int]:
    """Decode all 25 6-bit stats from an eFootball 400B base record and calibrate to PES 2018."""
    raw_stats = {k: read_bits_le(rec, b, 6) + 40 for k, b in EF_STAT_BITS.items()}
    # Apply +boost to non-40 stats (eFootball base Lvl 1 cards sit ~5 pts below PES 2018 match ratings)
    cal = {}
    for k, v in raw_stats.items():
        if v <= 40:
            cal[k] = 40
        else:
            cal[k] = max(40, min(99, v + boost))
    return cal


def map_ef_to_p18_stats(ef: Dict[str, int], is_gk: bool) -> Dict[str, int]:
    """Map eFootball stats to PES 2018 PS3 22 ability fields."""
    if is_gk:
        gk_base = max(ef["gk_awareness"], ef["gk_catching"], ef["gk_parrying"], ef["gk_reach"])
        gk_cov = max(40, min(99, int((ef["gk_awareness"] + ef["gk_reach"]) / 2)))
    else:
        gk_base = 40
        gk_cov = 40
    return {
        "low_pass":          ef["low_pass"],
        "goalkeeping":       ef["gk_awareness"] if is_gk else 40,
        "defensive_prowess": ef["defensive_awareness"],
        "ball_control":      ef["ball_control"],
        "header":            ef["heading"],
        "jump":              ef["jump"],
        "catching":          ef["gk_catching"] if is_gk else 40,
        "clearing":          ef["gk_parrying"] if is_gk else 40,
        "kicking_power":     ef["kicking_power"],
        "ball_winning":      max(ef["tackling"], ef["def_engagement"]),
        "attacking_prowess": ef["offensive_awareness"],
        "reflexes":          ef["gk_reach"] if is_gk else 40,
        "coverage":          gk_cov if is_gk else 40,
        "swerve":            ef["curl"],
        "stamina":           ef["stamina"],
        "explosive_power":   ef["acceleration"],
        "dribbling":         ef["dribbling"],
        "speed":             ef["speed"],
        "finishing":         ef["finishing"],
        "body_control":      ef["balance"],
        "physical_contact":  ef["physical_contact"],
        "lofted_pass":       ef["lofted_pass"],
    }


def build_p18_player_record(
    template_rec: bytes,
    pid: int,
    name: str,
    shirt_name: str,
    pos_code: int,
    height_cm: int,
    weight_kg: int,
    p18_stats: Dict[str, int],
) -> bytes:
    """Create a 192-byte PES 2018 PS3 Player.bin record from a position-matched template."""
    buf = bytearray(template_rec)
    # 1. Player ID at +0x08..+0x0b (u32 BE)
    struct.pack_into(">I", buf, 8, pid)
    # 2. Height - 100 (bit 115, 7b BE) & Weight - 30 (bit 128, 7b BE)
    h_val = max(48, min(115, height_cm - 100))
    w_val = max(15, min(95, weight_kg - 30))
    write_bits_be(buf, 115, 7, h_val)
    write_bits_be(buf, 128, 7, w_val)
    # 3. Registered position (bit 297, 4b BE)
    write_bits_be(buf, 297, 4, pos_code)
    # 4. All 22 abilities (6b BE, value - 40)
    for k, bit_off in P18_STAT_BITS.items():
        v = max(40, min(99, p18_stats[k])) - 40
        write_bits_be(buf, bit_off, 6, v)
    # 5. Clear Japanese name (+0x34..+0x61 = 46 bytes)
    buf[0x34:0x62] = b"\x00" * 46
    # 6. Shirt name (+0x62..+0x8f = 46 bytes, ASCII uppercase, max 16 chars)
    sn_clean = "".join(c if 32 <= ord(c) < 127 else "" for c in (shirt_name or name).upper())[:16].strip()
    sn_bytes = sn_clean.encode("ascii", "ignore")[:45]
    buf[0x62:0x90] = sn_bytes + b"\x00" * (46 - len(sn_bytes))
    # 7. Full name (+0x90..+0xbf = 48 bytes, UTF-8, max 45 bytes)
    fn_bytes = name.encode("utf-8", "ignore")[:45]
    buf[0x90:0xC0] = fn_bytes + b"\x00" * (48 - len(fn_bytes))
    return bytes(buf)


def load_national_team_ids(team_bin_plain: bytes) -> Set[int]:
    """Return all National Team IDs from PES 2018 PS3 Team.bin (stride 1400 B / 0x578).

    Matches FUN_0104817c in EBOOT.ELF: bit 7 of byte +0x17 is 1 for all 81 National Teams
    (tid < 100 plus 26 high-ID teams in 1010..1184 and 1550).
    """
    stride = 1400
    if len(team_bin_plain) % stride != 0:
        raise ValueError(f"Unexpected Team.bin size {len(team_bin_plain)} (not a multiple of {stride})")
    nt_ids: Set[int] = set()
    for off in range(0, len(team_bin_plain), stride):
        rec = team_bin_plain[off : off + stride]
        tid = struct.unpack_from(">I", rec, 8)[0]
        if (rec[0x17] >> 7) & 1:
            nt_ids.add(tid)
    return nt_ids


def load_fake_team_ids(team_bin_plain: bytes) -> Set[int]:
    """Return fake/editable club IDs from PES 2018 PS3 Team.bin (stride 1400 B / 0x578).

    Bit 8 (0x0100) of u32 BE at +0x14 marks fake/editable teams (e.g. 199 PES UNITED, 200 WE UNITED)
    that EBOOT.ELF 0x016785b8 skips during Live Update apply.
    """
    stride = 1400
    if len(team_bin_plain) % stride != 0:
        raise ValueError(f"Unexpected Team.bin size {len(team_bin_plain)} (not a multiple of {stride})")
    fake_ids: Set[int] = set()
    for off in range(0, len(team_bin_plain), stride):
        rec = team_bin_plain[off : off + stride]
        tid = struct.unpack_from(">I", rec, 8)[0]
        w14 = struct.unpack_from(">I", rec, 0x14)[0]
        if (w14 & 0x0100) != 0:
            fake_ids.add(tid)
    return fake_ids


def main() -> int:
    parser = argparse.ArgumentParser(description="Convert eFootball database -> PES 2018 PS3 LIVE00000000")
    parser.add_argument(
        "--dt10",
        default=os.path.join(os.path.dirname(__file__), "..", "..", "decrypted file", "dt10_ps3.dat"),
    )
    parser.add_argument(
        "--ef-dir",
        default=os.path.join(os.path.dirname(__file__), "..", "..", "decrypted file", "database efootball"),
    )
    parser.add_argument(
        "--out-dir",
        default=os.path.join(os.path.dirname(__file__), "..", "data", "livedata"),
    )
    parser.add_argument("--clubs", default="108,109,173,101,103", help="Comma-separated club team_ids to update")
    parser.add_argument("--all-clubs", action="store_true", help="Update ALL matching club teams")
    parser.add_argument("--include-national", action="store_true", help="Also update ALL matching National Teams (capped at 23 players/team)")
    parser.add_argument(
        "--team-map",
        default="",
        help="Optional comma-separated p18_tid=ef_tid overrides (e.g. 1921=18961,4910=17873,1013=5750)",
    )
    parser.add_argument(
        "--bri-ted-dir",
        default="",
        help="Optional directory of unmasked BRI Super League .ted files replacing 18 Brazilian League slots",
    )
    parser.add_argument("--update-existing", action="store_true", help="Also update 22 stats of existing PES 2018 players in target clubs")
    parser.add_argument(
        "--dt36",
        default=os.path.join(os.path.dirname(__file__), "..", "..", "decrypted file", "dt36_ps3.cpk"),
        help="Optional dt36_ps3.cpk to extract official 60B PlayerAppearance.bin real_face template",
    )
    parser.add_argument(
        "--real-face-ids",
        default="",
        help="Comma-separated new player IDs that have 3D faces installed on PS3 (enables real_face in PlayerAppearance.bin)",
    )
    parser.add_argument("--version", default="20261225", help="Numeric Live Update version")
    parser.add_argument("--boost", type=int, default=0, help="Stat calibration boost from eFootball Lvl 1 (default 0 = 1:1)")
    parser.add_argument("--filename", default="LIVE00000000")
    args = parser.parse_args()

    dt10_path = os.path.abspath(args.dt10)
    ef_dir = os.path.abspath(args.ef_dir)
    out_dir = os.path.abspath(args.out_dir)
    os.makedirs(out_dir, exist_ok=True)

    # 1. Load PES 2018 PS3 base database
    print(f"[1/5] Reading PES 2018 PS3 base CPK: {dt10_path}")
    cpk_files = read_cpk_files(dt10_path)
    p18_player_plain = wesys_decompress(cpk_files["common/etc/pesdb/Player.bin"])
    p18_team_plain = wesys_decompress(cpk_files["common/etc/pesdb/Team.bin"])
    p18_pa_plain = wesys_decompress(cpk_files["common/etc/pesdb/PlayerAssignment.bin"])

    # Separate slot-0 (Player.bin) from other slots (Player1..6.bin).
    # EBOOT.ELF 0x00fe72a8..0x00fe7354 + 0x00fc4ef0 namespaces runtime player_id as (slot << 28) | pid:
    # LIVE00000000/Player.bin & PlayerAssignment.bin operate in slot 0 (0x0000xxxx), so Player4.bin
    # (AFC CL, 0x4000xxxx) must NOT be treated as already existing in slot 0!
    p18_slot0_recs: Dict[int, bytes] = {}
    p18_other_slot_recs: Dict[int, bytes] = {}
    p18_templates: Dict[int, bytes] = {}
    for k in sorted(cpk_files):
        if k.startswith("common/etc/pesdb/Player") and k.endswith(".bin") and "Assign" not in k and "Delete" not in k and "Install" not in k:
            is_slot0 = k == "common/etc/pesdb/Player.bin"
            raw = wesys_decompress(cpk_files[k])
            for off in range(0, len(raw) - 191, 192):
                rec = raw[off : off + 192]
                pid = struct.unpack(">I", rec[8:12])[0]
                if pid == 0:
                    continue
                if is_slot0:
                    p18_slot0_recs[pid] = rec
                else:
                    p18_other_slot_recs[pid] = rec
                pos = read_bits_be(rec, 297, 4)
                if pos not in p18_templates and 0 <= pos <= 12:
                    p18_templates[pos] = rec

    p18_existing_recs: Dict[int, bytes] = p18_slot0_recs
    p18_existing_pids: Set[int] = set(p18_slot0_recs.keys())
    p18_other_slot_count: int = len(p18_other_slot_recs)
    p18_teams = load_team_names(p18_team_plain)
    p18_national_tids: Set[int] = load_national_team_ids(p18_team_plain)
    p18_fake_tids: Set[int] = load_fake_team_ids(p18_team_plain)
    print(
        f"      PES 2018 base: {len(p18_existing_pids)} slot-0 players (+{p18_other_slot_count} other-slot), "
        f"{len(p18_teams)} teams ({len(p18_national_tids)} national, {len(p18_fake_tids)} fake), "
        f"{len(p18_templates)} pos templates."
    )

    # 2. Load eFootball CSVs + unpacked 400B Player.bin
    print(f"[2/5] Reading eFootball database from: {ef_dir}")
    ef_players_csv: Dict[int, Dict[str, str]] = {}
    with open(os.path.join(ef_dir, "players.csv"), encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            ef_players_csv[int(r["player_id"])] = r

    ef_teams_csv: Dict[int, str] = {}
    with open(os.path.join(ef_dir, "teams.csv"), encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            ef_teams_csv[int(r["team_id"])] = r["name_en"]

    ef_squads: Dict[int, List[Dict[str, str]]] = {}
    with open(os.path.join(ef_dir, "player_assignments.csv"), encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            tid = int(r["team_id"])
            ef_squads.setdefault(tid, []).append(r)

    # Locate unpacked .bin
    ef_bin_path = None
    for fn in os.listdir(ef_dir):
        if fn.endswith(".bin") and os.path.getsize(os.path.join(ef_dir, fn)) % 400 == 0:
            ef_bin_path = os.path.join(ef_dir, fn)
            break
    if not ef_bin_path:
        raise FileNotFoundError(f"No unpacked 400B Player.bin found in {ef_dir}")

    ef_bin_data = open(ef_bin_path, "rb").read()
    ef_base_recs: Dict[int, bytes] = {}
    for off in range(0, len(ef_bin_data), 400):
        rec = ef_bin_data[off : off + 400]
        u64 = struct.unpack("<Q", rec[8:16])[0]
        if 0 < u64 < 0x4000000:
            ef_base_recs[u64] = rec
    print(f"      eFootball: {len(ef_base_recs)} base player binary recs, {len(ef_players_csv)} CSV players.")

    # Optional explicit p18_tid -> ef_tid remapping (e.g. Saudi clubs, Persib, Timnas Indonesia)
    team_map: Dict[int, int] = {}
    if args.team_map.strip():
        for pair in args.team_map.split(","):
            pair = pair.strip()
            if not pair:
                continue
            p18_s, ef_s = pair.split("=", 1)
            team_map[int(p18_s.strip())] = int(ef_s.strip())

    def get_ef_tid(p18_tid: int) -> int:
        return team_map.get(p18_tid, p18_tid)

    # Optional BRI Super League .ted clubs (replacing 18 Brazilian League slots)
    bri_clubs: List[Dict[str, Any]] = []
    bri_tids: Set[int] = set()
    if args.bri_ted_dir.strip():
        from bri_ted_loader import load_all_bri_clubs
        bri_dir = os.path.abspath(args.bri_ted_dir)
        csv_out = os.path.join(os.path.dirname(bri_dir), "bri_super_league_561_players.csv")
        bri_clubs = load_all_bri_clubs(bri_dir, export_csv_path=csv_out)
        bri_tids = {int(c["p18_tid"]) for c in bri_clubs}
        print(f"      BRI Super League TED: {len(bri_clubs)} clubs loaded -> exported CSV {csv_out}")

    # 3. Determine target clubs & optional National Teams
    common_clubs = sorted(
        t for t in (set(ef_teams_csv) & set(p18_teams))
        if t not in p18_national_tids and t not in p18_fake_tids and t not in bri_tids and t in ef_squads
    )
    if args.all_clubs:
        target_clubs = common_clubs
    else:
        target_clubs = [int(x.strip()) for x in args.clubs.split(",") if x.strip()]
    for p18_t, ef_t in sorted(team_map.items()):
        if p18_t not in p18_national_tids and p18_t not in target_clubs:
            if p18_t not in p18_teams:
                raise ValueError(f"--team-map target p18_tid={p18_t} not found in PES 2018 Team.bin")
            if ef_t not in ef_squads:
                raise ValueError(f"--team-map source ef_tid={ef_t} not found in eFootball player_assignments.csv")
            target_clubs.append(p18_t)
    target_set = set(target_clubs)
    nt_overlap = sorted(target_set & p18_national_tids)
    if nt_overlap:
        raise ValueError(f"Target clubs contain National Team IDs (use --include-national instead): {nt_overlap}")

    target_nts: List[int] = []
    if args.include_national:
        target_nts = sorted(
            t for t in p18_national_tids
            if get_ef_tid(t) in ef_squads
            and len([a for a in ef_squads[get_ef_tid(t)] if int(a["entry_id"]) in ef_players_csv]) >= 16
        )
    else:
        for p18_t, ef_t in sorted(team_map.items()):
            if p18_t in p18_national_tids and ef_t in ef_squads:
                target_nts.append(p18_t)
    target_nt_set = set(target_nts)
    all_target_teams = target_clubs + target_nts
    all_target_set = target_set | target_nt_set
    print(f"[3/5] Converting {len(target_clubs)} clubs + {len(target_nts)} national teams (mapped={len(team_map)}, boost=+{args.boost}):")

    def norm_pid(raw_pid: int) -> int:
        # Strip Konami AFC CL slot bit (0x01000000) so players keep their real base PES ID, 3D face & commentary!
        return (raw_pid & 0xFFFFFF) if (raw_pid >= 0x1000000 and raw_pid < 0x4000000) else raw_pid

    # 4. Build updated PlayerAssignment.bin + delta Player.bin (new players only)
    # Keep club and national-team player sets strictly separate (a player can belong to 1 club + 1 national team)
    new_club_pids: Set[int] = set()
    for tid in target_clubs:
        for a in ef_squads.get(get_ef_tid(tid), []):
            new_club_pids.add(norm_pid(int(a["entry_id"])))

    new_nt_pids: Set[int] = set()
    for tid in target_nts:
        sq_nt = sorted(ef_squads.get(get_ef_tid(tid), []), key=lambda r: int(r.get("order_index", 99)))[:23]
        for a in sq_nt:
            new_nt_pids.add(norm_pid(int(a["entry_id"])))

    kept_pa: List[Tuple[int, int, int, int]] = []
    orig_pa_tids: Set[int] = set()
    max_eid = 0
    for off in range(0, len(p18_pa_plain), 16):
        eid, pid, tid, flags = struct.unpack(">IIII", p18_pa_plain[off : off + 16])
        orig_pa_tids.add(tid)
        if eid > max_eid:
            max_eid = eid
        if tid in p18_national_tids:
            # Drop old squad of updated national teams, or remove players reassigned to another updated NT
            if tid in target_nt_set or pid in new_nt_pids:
                continue
            kept_pa.append((eid, pid, tid, flags))
            continue
        # Drop old squad of target clubs (including BRI-replaced Brazilian clubs)
        if tid in target_set or tid in bri_tids:
            continue
        # Also remove from old club if this player transferred into one of our target clubs
        if pid in new_club_pids:
            continue
        kept_pa.append((eid, pid, tid, flags))

    new_player_recs: Dict[int, bytes] = {}
    summary_clubs = []
    sample_new_players = []
    assigned_nt_pids: Set[int] = set()
    assigned_club_pids: Set[int] = set()

    for tid in all_target_teams:
        is_nt = tid in p18_national_tids
        ef_tid = get_ef_tid(tid)
        squad = ef_squads.get(ef_tid, [])
        # PES 2018 hard limits: 23 players max per National Team (0x016785a0), 32 players max per club
        max_cap = 23 if is_nt else 32
        squad_sorted = sorted(squad, key=lambda r: int(r.get("order_index", 99)))
        valid_squad = []
        seen_in_team: Set[int] = set()
        for a in squad_sorted:
            orig_pid = int(a["entry_id"])
            pid = norm_pid(orig_pid)
            if orig_pid not in ef_players_csv or pid in seen_in_team:
                continue
            if is_nt and pid in assigned_nt_pids:
                continue
            if not is_nt and pid in assigned_club_pids:
                continue
            seen_in_team.add(pid)
            if is_nt:
                assigned_nt_pids.add(pid)
            else:
                assigned_club_pids.add(pid)
            valid_squad.append((orig_pid, pid, a))
            if len(valid_squad) >= max_cap:
                break
        squad_sorted = valid_squad
        used_shirts: Set[int] = set()
        reused_cnt = 0
        added_cnt = 0
        for order_idx, (orig_pid, pid, a) in enumerate(squad_sorted):
            shirt = int(a.get("shirt_number", 0) or 0)
            if shirt < 1 or shirt > 99 or shirt in used_shirts:
                shirt = 1
                while shirt in used_shirts and shirt < 99:
                    shirt += 1
            used_shirts.add(shirt)
            max_eid += 1
            # EBOOT.ELF 0x01e886d4: rlwinm r4, r4, 0xe, 0x1a, 0x1f -> order_idx = (flags >> 18) & 0x3F
            # Bits 31..24 = shirt_number, bits 23..18 = order_idx (0..31), bits 17..16 = role flags (0)
            flags = ((shirt & 0xFF) << 24) | ((order_idx & 0x3F) << 18)
            kept_pa.append((max_eid, pid, tid, flags))

            ef_rec_raw = ef_base_recs.get(orig_pid) or ef_base_recs.get(pid)
            pcsv = ef_players_csv[orig_pid]
            if pid in p18_existing_pids:
                reused_cnt += 1
                if args.update_existing and ef_rec_raw is not None and pid not in new_player_recs:
                    pos_str = pcsv.get("position", "CMF")
                    pos_code = POS_MAP.get(pos_str, read_bits_be(p18_existing_recs[pid], 297, 4))
                    h_cm = int(pcsv.get("height_cm", 180) or 180)
                    w_kg = int(pcsv.get("weight_kg", 75) or 75)
                    ef_stats = decode_ef_stats(ef_rec_raw, boost=args.boost)
                    p18_stats = map_ef_to_p18_stats(ef_stats, is_gk=(pos_code == 0))
                    # Preserve original PES 2018 record (face, commentary, nationality, skills, names)
                    # and overwrite only height, weight, registered position, and 22 abilities
                    ebuf = bytearray(p18_existing_recs[pid])
                    write_bits_be(ebuf, 115, 7, max(48, min(115, h_cm - 100)))
                    write_bits_be(ebuf, 128, 7, max(15, min(95, w_kg - 30)))
                    write_bits_be(ebuf, 297, 4, pos_code)
                    for sk, bit_off in P18_STAT_BITS.items():
                        write_bits_be(ebuf, bit_off, 6, max(40, min(99, p18_stats[sk])) - 40)
                    new_player_recs[pid] = bytes(ebuf)
            else:
                added_cnt += 1
                if pid not in new_player_recs:
                    if pid in p18_other_slot_recs:
                        # Clone existing PES 2018 record from Player1..6.bin (e.g. AFC CL slot 4)
                        # into slot 0, preserving real face/commentary/nationality/skills/names!
                        cbuf = bytearray(p18_other_slot_recs[pid])
                        struct.pack_into(">I", cbuf, 8, pid)
                        if ef_rec_raw is not None:
                            pos_str = pcsv.get("position", "CMF")
                            pos_code = POS_MAP.get(pos_str, read_bits_be(cbuf, 297, 4))
                            h_cm = int(pcsv.get("height_cm", 180) or 180)
                            w_kg = int(pcsv.get("weight_kg", 75) or 75)
                            ef_stats = decode_ef_stats(ef_rec_raw, boost=args.boost)
                            p18_stats = map_ef_to_p18_stats(ef_stats, is_gk=(pos_code == 0))
                            write_bits_be(cbuf, 115, 7, max(48, min(115, h_cm - 100)))
                            write_bits_be(cbuf, 128, 7, max(15, min(95, w_kg - 30)))
                            write_bits_be(cbuf, 297, 4, pos_code)
                            for sk, bit_off in P18_STAT_BITS.items():
                                write_bits_be(cbuf, bit_off, 6, max(40, min(99, p18_stats[sk])) - 40)
                        new_player_recs[pid] = bytes(cbuf)
                    else:
                        pos_str = pcsv.get("position", "CMF")
                        pos_code = POS_MAP.get(pos_str, 5)
                        h_cm = int(pcsv.get("height_cm", 180) or 180)
                        w_kg = int(pcsv.get("weight_kg", 75) or 75)
                        name = pcsv.get("name", f"Player {pid}")
                        shirt_nm = pcsv.get("shirt_name", name)
                        if ef_rec_raw is not None:
                            ef_stats = decode_ef_stats(ef_rec_raw, boost=args.boost)
                        else:
                            ef_stats = {k: 75 for k in EF_STAT_BITS}
                        p18_stats = map_ef_to_p18_stats(ef_stats, is_gk=(pos_code == 0))
                        tmpl = p18_templates[pos_code]
                        new_player_recs[pid] = build_p18_player_record(
                            tmpl, pid, name, shirt_nm, pos_code, h_cm, w_kg, p18_stats
                        )
                        if len(sample_new_players) < 12:
                            sample_new_players.append(
                                f"{name} ({pos_str}, #{shirt}, {ef_teams_csv.get(tid, tid)}): "
                                f"Spd={p18_stats['speed']} Drb={p18_stats['dribbling']} "
                                f"Fin={p18_stats['finishing']} LowP={p18_stats['low_pass']} "
                                f"Def={p18_stats['defensive_prowess']} GK={p18_stats['goalkeeping']}"
                            )
        summary_clubs.append({
            "team_id": tid,
            "ef_team_id": ef_tid,
            "name": ef_teams_csv.get(ef_tid, str(tid)),
            "squad_size": len(squad_sorted),
            "existing_p18": reused_cnt,
            "new_players": added_cnt,
        })
        print(f"      - [{tid}] {ef_teams_csv.get(ef_tid, tid):24s}: {len(squad_sorted):2d} players ({reused_cnt} PES18, {added_cnt} NEW)")

    # 4b. Append BRI Super League clubs from unmasked .ted files (capped at 32 players/club)
    if bri_clubs:
        def _norm_nm(s: str) -> str:
            return "".join(ch for ch in s.upper() if ch.isalnum() or ch == " ").strip()

        # Build lookup of free Indonesian NT (5750) + eFootball Persib (21329) PIDs for seamless club+NT sharing
        ef_idn_pool: Dict[str, int] = {}
        ef_idn_surname_pos: Dict[Tuple[str, int], int] = {}
        for ef_src_tid in (5750, 21329):
            for a in ef_squads.get(ef_src_tid, []):
                orig_p = int(a["entry_id"])
                npid = norm_pid(orig_p)
                if npid in assigned_club_pids or orig_p not in ef_players_csv:
                    continue
                pcsv = ef_players_csv[orig_p]
                nm_k = _norm_nm(pcsv.get("name", ""))
                pos_c = POS_MAP.get(pcsv.get("position", "CMF"), 5)
                if nm_k and nm_k not in ef_idn_pool:
                    ef_idn_pool[nm_k] = npid
                parts = nm_k.split()
                if parts:
                    sk = (parts[-1], pos_c)
                    if sk not in ef_idn_surname_pos:
                        ef_idn_surname_pos[sk] = npid

        next_bri_pid = 700001
        while next_bri_pid in p18_existing_pids or next_bri_pid in new_player_recs:
            next_bri_pid += 1

        bri_matched_ef = 0
        bri_new_custom = 0
        print(f"      Adding {len(bri_clubs)} BRI Super League clubs onto Brazilian League slots:")
        for c in bri_clubs:
            tid = int(c["p18_tid"])
            all_target_set.add(tid)
            used_shirts_b: Set[int] = set()
            squad_b = list(c["players"])[:32]
            for order_idx, p in enumerate(squad_b):
                nm_k = _norm_nm(str(p["name"]))
                pos_c = int(p["pos_code"])
                cand_pid = ef_idn_pool.get(nm_k)
                if cand_pid is None:
                    parts = nm_k.split()
                    if parts and len(parts[-1]) >= 5:
                        cand_pid = ef_idn_surname_pos.get((parts[-1], pos_c))
                if cand_pid is not None and cand_pid not in assigned_club_pids:
                    pid = cand_pid
                    bri_matched_ef += 1
                else:
                    while next_bri_pid in p18_existing_pids or next_bri_pid in new_player_recs or next_bri_pid in assigned_club_pids:
                        next_bri_pid += 1
                    pid = next_bri_pid
                    next_bri_pid += 1
                    bri_new_custom += 1

                assigned_club_pids.add(pid)
                shirt = int(p.get("shirt_number", 0) or 0)
                if shirt < 1 or shirt > 99 or shirt in used_shirts_b:
                    shirt = 1
                    while shirt in used_shirts_b and shirt < 99:
                        shirt += 1
                used_shirts_b.add(shirt)
                max_eid += 1
                flags = ((shirt & 0xFF) << 24) | ((order_idx & 0x3F) << 18)
                kept_pa.append((max_eid, pid, tid, flags))

                if pid not in new_player_recs and pid not in p18_existing_pids:
                    tmpl = p18_templates[pos_c]
                    new_player_recs[pid] = build_p18_player_record(
                        tmpl,
                        pid,
                        str(p["name"]),
                        str(p["shirt_name"]),
                        pos_c,
                        int(p["height_cm"]),
                        int(p["weight_kg"]),
                        dict(p["stats"]),
                    )
            summary_clubs.append({
                "team_id": tid,
                "ef_team_id": 0,
                "name": str(c["disp_name"]),
                "squad_size": len(squad_b),
                "existing_p18": 0,
                "new_players": len(squad_b),
            })
            print(f"      - [{tid:4d}] {str(c['disp_name']):24s}: {len(squad_b):2d} players (BRI TED)")
        print(f"      BRI PID summary: {bri_matched_ef} matched to eFootball IDN/Persib PIDs, {bri_new_custom} clean slot-0 PIDs (700001+)")

    print("\n      Sample converted NEW players (with real eFootball stats):")
    for s in sample_new_players:
        print("        *", s)

    # Post-build integrity check mirroring FUN_01685c40 in EBOOT.ELF (slot 0 ONLY!)
    slot0_valid_pids: Set[int] = p18_existing_pids | set(new_player_recs.keys())
    team_squads: Dict[int, List[Tuple[int, int]]] = {}
    club_pid_owner: Dict[int, int] = {}
    nt_pid_owner: Dict[int, int] = {}
    for _, pid, tid, flags in kept_pa:
        if tid not in p18_teams:
            raise ValueError(f"FUN_01685c40 check failed: unknown team_id {tid} in PlayerAssignment.bin")
        if pid not in slot0_valid_pids:
            raise ValueError(f"FUN_01685c40 check failed: slot-0 missing player_id {pid} in team {tid}")
        team_squads.setdefault(tid, []).append((pid, flags))
        if tid in p18_national_tids:
            if pid in nt_pid_owner:
                raise ValueError(f"FUN_01685c40 check failed: duplicate player {pid} in national teams {nt_pid_owner[pid]} and {tid}")
            nt_pid_owner[pid] = tid
        else:
            if pid in club_pid_owner:
                raise ValueError(f"FUN_01685c40 check failed: duplicate player {pid} in clubs {club_pid_owner[pid]} and {tid}")
            club_pid_owner[pid] = tid

    missing_tids = sorted(orig_pa_tids - set(team_squads.keys()))
    if missing_tids:
        raise ValueError(f"FUN_01685c40 check failed: teams dropped to 0 players in PlayerAssignment.bin: {missing_tids}")

    for tid, members in team_squads.items():
        sz = len(members)
        if sz < 16:
            raise ValueError(f"FUN_01685c40 check failed: team {tid} has {sz} players (< 16 minimum)")
        if tid in p18_national_tids and sz > 23:
            raise ValueError(f"National team limit check failed: team {tid} has {sz} players (> 23 limit at 0x016785a0)")
        if tid not in p18_national_tids and sz > 32:
            raise ValueError(f"Club squad limit check failed: team {tid} has {sz} players (> 32 max)")
        if len({p for p, _ in members}) != sz:
            raise ValueError(f"FUN_01685c40 check failed: duplicate player within team {tid}")
        if tid in all_target_set:
            order_vals = [(f >> 18) & 0x3F for _, f in members]
            role_bits = [(f >> 16) & 0x3 for _, f in members]
            if sorted(order_vals) != list(range(sz)):
                raise ValueError(f"order_idx check failed for team {tid}: got {sorted(order_vals)}")
            if any(rb != 0 for rb in role_bits):
                raise ValueError(f"role flag bits (17..16) non-zero for team {tid}: {role_bits}")

    high_id_count = sum(1 for p in new_player_recs if p >= 0x1000a0)
    new_only_count = len(slot0_valid_pids) - len(p18_existing_pids)
    total_pesdb_players = len(slot0_valid_pids) + p18_other_slot_count
    cloned_other_slot = sorted(p for p in (set(new_player_recs) - p18_existing_pids) if p in p18_other_slot_recs)
    print(f"\n      [FUN_01685c40 integrity check] PASS (slot-0 strict):")
    print(f"        Teams checked        : {len(team_squads)} ({sum(1 for t in team_squads if t in p18_national_tids)} national, {sum(1 for t in team_squads if t not in p18_national_tids)} club)")
    print(f"        Slot-0 players total : {len(slot0_valid_pids):,} (+{p18_other_slot_count:,} other-slot = {total_pesdb_players:,} / 20,999 EDIT00000000 hard cap)")
    print(f"        New slot-0 players   : {new_only_count:,} (cloned from Player1..6.bin: {len(cloned_other_slot)} {cloned_other_slot}, delta recs total: {len(new_player_recs):,})")
    print(f"        Delta pid >= 0x1000a0: {high_id_count:,}")
    if total_pesdb_players >= 21000:
        print(f"        [WARNING] Total PesDb players ({total_pesdb_players:,}) exceeds EDIT00000000 20,999-player cap!")

    # Sort new Player.bin delta by player_id ascending (required for binary search!)
    sorted_new_pids = sorted(new_player_recs.keys())
    delta_player_plain = b"".join(new_player_recs[pid] for pid in sorted_new_pids)
    if len(delta_player_plain) > 1_843_200:
        raise ValueError(f"Delta Player.bin ({len(delta_player_plain)} B) exceeds PS3 1,843,200 B buffer!")

    pa_out_buf = bytearray(len(kept_pa) * 16)
    for idx, (eid, pid, tid, flags) in enumerate(kept_pa):
        struct.pack_into(">IIII", pa_out_buf, idx * 16, eid, pid, tid, flags)
    pa_out_plain = bytes(pa_out_buf)
    if len(pa_out_plain) > 307_200:
        raise ValueError(f"PlayerAssignment.bin ({len(pa_out_plain)} B) exceeds PS3 307,200 B buffer!")

    print(f"\n[4/5] Compressing WESYS BE & packing CPK...")
    print(f"      PlayerAssignment.bin : {len(kept_pa)} entries ({len(pa_out_plain):,} B / 307,200 B max)")
    print(f"      Player.bin (delta)   : {len(sorted_new_pids)} new players ({len(delta_player_plain):,} B / 1,843,200 B max)")

    pa_wesys = wesys_compress(pa_out_plain)
    player_wesys = wesys_compress(delta_player_plain) if delta_player_plain else b"\x00"

    # Build optional PlayerAppearance.bin delta for new players that have 3D faces installed on PS3
    real_face_ids = sorted({int(x.strip()) for x in args.real_face_ids.split(",") if x.strip()})
    appearance_wesys = b"\x00"
    if real_face_ids:
        dt36_path = os.path.abspath(args.dt36)
        if not os.path.exists(dt36_path):
            raise FileNotFoundError(f"--real-face-ids requires dt36_ps3.cpk at {dt36_path}")
        # Read ONLY PlayerAppearance.bin from 1.6GB dt36_ps3.cpk without loading the full CPK
        app_raw = None
        with open(dt36_path, "rb") as df:
            dhdr = df.read(16)
            _, dhr = parse_utf(df.read(struct.unpack("<I", dhdr[8:12])[0]))
            dh = dhr[0]
            dbase = min(dh["TocOffset"], dh["ContentOffset"])
            df.seek(dh["TocOffset"])
            dth = df.read(16)
            _, dentries = parse_utf(df.read(struct.unpack("<I", dth[8:12])[0]))
            for de in dentries:
                if (de.get("FileName") or "") == "PlayerAppearance.bin":
                    df.seek(dbase + int(de["FileOffset"]))
                    app_raw = wesys_decompress(df.read(int(de["FileSize"])))
                    break
        if app_raw is None:
            raise ValueError(f"PlayerAppearance.bin not found in {dt36_path}")
        # Clone Messi (7511) official 60-byte PlayerAppearance.bin record as template
        # (dt36_ps3.cpk verified: 797,400 B / 60 B = 13,290 records)
        tmpl_60 = None
        for off in range(0, len(app_raw) - 59, 60):
            if struct.unpack(">I", app_raw[off : off + 4])[0] == 7511:
                tmpl_60 = app_raw[off : off + 60]
                break
        if tmpl_60 is None:
            tmpl_60 = app_raw[:60]
        app_out = bytearray()
        for rf_pid in real_face_ids:
            rec60 = bytearray(tmpl_60)
            struct.pack_into(">I", rec60, 0, rf_pid)
            app_out.extend(rec60)
        appearance_wesys = wesys_compress(bytes(app_out))
        print(f"      PlayerAppearance.bin : {len(real_face_ids)} entries ({len(app_out):,} B @ 60B/rec)")

    version_wu_bytes = args.version.encode("ascii") + b"\x00"
    if len(version_wu_bytes) < 16:
        version_wu_bytes = version_wu_bytes.ljust(16, b"\x00")

    empty_table = b"\x00"
    required_14 = [
        ("PlayerWeekly.bin", empty_table),
        ("Tactics.bin", empty_table),
        ("TacticsFormation.bin", empty_table),
        ("PlayerAssignment.bin", pa_wesys),
        ("Player.bin", player_wesys),
        ("PlayerAppearance.bin", appearance_wesys),
        ("PlayerAppearanceSpike.bin", empty_table),
        ("PlayerDeleteList.bin", empty_table),
        ("CoachAssignment.bin", empty_table),
        ("Coach.bin", empty_table),
        ("CoachDeleteList.bin", empty_table),
        ("TeamWeekly.bin", empty_table),
        ("TeamWeeklyDiffList.bin", empty_table),
        ("PlayerLoan.bin", empty_table),
    ]
    cpk_entries = [("common/etc/version/version_wu.bin", version_wu_bytes)] + required_14
    live_cpk_bytes = build_cpk(cpk_entries)

    out_file = os.path.join(out_dir, args.filename)
    with open(out_file, "wb") as f:
        f.write(live_cpk_bytes)

    # Round-trip verify
    vfiles = read_cpk_files(out_file)
    assert wesys_decompress(vfiles["PlayerAssignment.bin"]) == pa_out_plain
    if delta_player_plain:
        assert wesys_decompress(vfiles["Player.bin"]) == delta_player_plain

    md5_hex = hashlib.md5(live_cpk_bytes).hexdigest()
    sha256_hex = hashlib.sha256(live_cpk_bytes).hexdigest()
    manifest = {
        "enabled": True,
        "version": str(args.version),
        "filename": args.filename,
        "size": len(live_cpk_bytes),
        "md5": md5_hex,
        "sha256": sha256_hex,
        "source": "eFootball dt870_console_win (2025/2026)",
        "clubs_updated_count": len(summary_clubs),
        "delta_players_count": len(sorted_new_pids),
        "updated_existing_stats": bool(args.update_existing),
    }
    manifest_path = os.path.join(out_dir, "manifest.json")
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)

    print(f"[5/5] Done!")
    print(f"      CPK      : {out_file} ({len(live_cpk_bytes):,} bytes)")
    print(f"      MD5      : {md5_hex}")
    print(f"      Manifest : {manifest_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
