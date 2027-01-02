# Analisis & Rekonstruksi Quick Match (`OC_QUICK`) — PES 2018 PS3

Dokumen ini merangkum temuan verifikasi `/EBOOT.ELF` (Patch `1.05.02`) melalui Ghidra MCP serta hasil implementasi Bagian 3 (Quick Match) pada server lokal.

## 1. Fakta Terverifikasi di `/EBOOT.ELF`

| Perintah RPC | Alamat / Referensi | Catatan Skema |
|---|---|---|
| `CMD_GET_QUICKMATCHOPTION` | req `0x0159673c`, resp `0x01596b88`, class `CreateObjectCmdGetQuickMatchOption` @ `0x0226a3a8` | Req: `pid`. Resp (semua `STR`): `is_pass_level`, `rating_level`, `team_class`, `ping_level`, `is_team_power_lv`, `is_league`. |
| `CMD_SET_QUICKMATCHOPTION` | str `0x02280310`, cmd-table `0x02282970` (idx `1788`), class `CreateObjectCmdSetQuickMatchOption` @ `0x0226a368` | 6 field `STR` yang sama dipersist per pemain. |
| `CMD_START_MATCHING` | req `0x015f6458`, resp `0x015f745c`, `CmdStartMatching` @ `0x0226c060` | Req: `pid`, `matching_type`, `has_guestplayer`, `guest_info`, `pass_level`, `is_pass_level`, `is_coach_mode`, `xsession_info`, `rating_level`, `ping_level`, `class_type`, `use_team_class_type`, `is_team_power_lv`, `retry_num`, `is_good_reputation`. Resp: `msgid`, `rqid`, `result`. |
| `CMD_WATCH_MATCHING_CONDITION` | req `0x016113d8`, resp `0x01611a30`, `CmdWatchMatchingCondition` @ `0x0226c1a0` | Resp: `rating_min` (int), `rating_max` (int), `manner_min` (str), `manner_max` (str). |
| `CMD_SEND_MATCHING_RESULT` | `0x015ca7a4` | Req: `member` (`pid`, `host_addr`, `reflexive_addr`, `relayed_addr`, `ntl_nat_type`), `vs_member`. |
| `CMD_GET_BEGINNERRATING` | str `0x0227da18`, cmd-table `0x02280f9c` (idx `135`) | **0 referensi `.text`** pada `0x00010000..0x02000000` dan tidak ada string CommandObject `BeginnerRating` di `.rodata`. |

Enum `.rodata` yang terverifikasi:
- `PING_LEVEL_NONE`, `PING_LEVEL_1..5`
- `TEAM_POWER_NONE`, `TEAM_POWER_LV1..5`, `TEAM_POWER_ANY`
- `OC_QUICK`, `QUICK_1VS1_RANK`, `QUICK_2VS2_RANK`

## 2. Fakta vs Dugaan

- **Fakta:** `CMD_GET_QUICKMATCHOPTION`, `CMD_SET_QUICKMATCHOPTION`, `CMD_START_MATCHING`, dan `CMD_WATCH_MATCHING_CONDITION` memiliki string dan/atau CommandObject aktif di `/EBOOT.ELF`.
- **Fakta:** `CMD_GET_BEGINNERRATING` hanya muncul sebagai entri tabel string command (`0x02280f9c`, idx `135`) tanpa referensi kode di `.text` `0x00010000..0x02000000` dan tanpa kelas `CommandObject`.
- **Dugaan:** `CMD_GET_BEGINNERRATING` adalah sisa tabel perintah lintas platform/versi terdahulu yang tidak dikompilasi ke klien PS3 `1.05.02`. Handler forward-compatible tetap disediakan agar server aman bila ada klien/skrip yang memanggilnya.

## 3. Perubahan Implementasi Server

1. **Manager SQLite WAL baru — [`quickmatch_manager.py`](file:///d:/KerjoanLer/pes2018_server-master/back-end/game/quickmatch_manager.py)**
   - Tabel `qm_options`: menyimpan 6 opsi `STR` per `pid` agar bertahan lintas restart.
   - Tabel `quickmatch_history`: riwayat hasil `OC_QUICK` (terpisah dari `division_match_history`) dengan deduplikasi `UNIQUE(match_id)` agar laporan `CMD_SEND_GAME_RESULT` dari kedua PS3 menghasilkan tepat 1 baris.
2. **Engine filter matchmaking nyata & kondisi dinamis — [`ncl_rpc_handlers.py`](file:///d:/KerjoanLer/pes2018_server-master/back-end/core/ncl_rpc_handlers.py)**
   - `_is_qm_filter_active` memperlakukan `'NO'`, `'NONE'`, `'ANY'`, `''` sebagai bebas filter (menjaga kompatibilitas penuh dengan uji regresi lama).
   - `_compute_matching_condition_unlocked` menghitung `rating_min`/`rating_max` (mulai `±100`/`±150`, melebar `+100` per `retry_num`, terbuka `0..9999` saat `retry_num >= 3`) dan `manner_min` (`'A'` jika `is_good_reputation='YES'`, else `'C'`).
   - `_one_way_qm_compatible_unlocked` & `_candidates_compatible_unlocked` memeriksa secara timbal-balik: `is_pass_level`/`pass_level`, `rating_level`, `use_team_class_type`/`class_type`, `is_team_power_lv`/`team_power_lv`, `is_good_reputation`, `is_league`/`league`, dan `ping_level` (menggunakan data terukur `TeamPlayManager` bila tersedia; pemain tanpa pengukuran tidak ditolak).
   - `CMD_SEND_GAME_RESULT` untuk `OC_QUICK` / `QUICK_1VS1_RANK` / `QUICK_2VS2_RANK` mencatat hasil ke `quickmatch_history` tanpa mencemari `division_match_history`.
   - `CMD_GET_GAMERESULTS(game_res_type='QUICKMATCH' | 'OC_QUICK' | 'QUICK')` mengembalikan riwayat dalam format `rlist` `/EBOOT.ELF` `0x0153f96c` (`match_category='QUICKMATCH'`).
   - `CMD_GET_BEGINNERRATING` ditambahkan sebagai handler forward-compatible (`rating`, `is_beginner`).
3. **Wiring & Test**
   - Diintegrasikan di [`server.py`](file:///d:/KerjoanLer/pes2018_server-master/back-end/core/server.py) dan [`gate_server.py`](file:///d:/KerjoanLer/pes2018_server-master/back-end/core/gate_server.py).
   - Ditambahkan `test_40_quickmatch_filters_condition_history_and_beginner_rating` di [`verify_pes2018.py`](file:///d:/KerjoanLer/pes2018_server-master/back-end/tests/verify_pes2018.py).

## Pembaruan Perbaikan Enum Default PS3 Asli (2027-01-02)
- `_is_qm_filter_active()` kini mengenali seluruh enum tanpa batas `/EBOOT.ELF`: `RATING_LEVEL_NONE`, `PASS_LEVEL_NONE`, `PASS_LEVEL_ANY`, `PING_LEVEL_NONE`, `TEAM_POWER_NONE`, `TEAM_POWER_ANY`, `OFF`, `NO_LIMIT`, `NOTIMPLEMENT`.
- `_compute_matching_condition_unlocked()` memetakan `RATING_LEVEL_1` (`±100`), `RATING_LEVEL_2` / default (`±150`), `RATING_LEVEL_3` (`±250`), dan `RATING_LEVEL_4` (`±400`).
