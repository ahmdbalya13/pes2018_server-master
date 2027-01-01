# Analisis & Rekonstruksi Online Competition (`COMPLG`) — Fase 1–4

Dokumen ini merangkum audit kode Online Competition (`7a6663a` + `127ce41`) terhadap `/EBOOT.ELF` (Patch 1.05.02) melalui **Ghidra MCP** serta implementasi lengkap **Fase 1–4**:
- **Fase 1:** Perbaikan skema kritis sesuai parser `/EBOOT.ELF`.
- **Fase 2:** Persistensi SQLite (`OnlineCompetitionManager`, 4 tabel awal + BLOB MessagePack v4).
- **Fase 3:** Event laga (`CMD_ADD_SCORE`, `CMD_ADD_FOUL`, `CMD_GET_GAME_SCORE`), `GOALRANKING`/`ASSISTRANKING`, update statistik skuad dalam BLOB biner, dan `CMD_WATCH_GAMEADDPOINT` (`rating_compe`).
- **Fase 4:** State machine Playoff Knockout (`complg_playoff_players`, `complg_playoff_matches`), bracket `game_result_1..4`, `PLAYOFF_MATCH_NTL`, serta push event watch (`END_PRE`, `END_MATCH`, `END`).

---

## 1. Perbandingan Server Lama vs `/EBOOT.ELF` (Fase 1–4)

| Aspek / RPC | Fakta `/EBOOT.ELF` (Ghidra) | Server Lama (`7a6663a` + `127ce41`) | Implementasi Baru (Fase 1–4) |
| --- | --- | --- | --- |
| `CMD_GET_COMPLG_MYRESULTS` & `CMD_REQWATCHL_COMPLG_MATCHLIST` | `0x0152aa58` (`0x0152b360..0x0152b4cc`) & `0x015bab4c` (`0x015bb454..0x015bb5ac`): tiap `home`/`away` membaca `team_id` (`INT32`), `team_name` (`STR`), dan **`score` sebagai nested map** `{score_1st..score_pk}` | `'score': goals` (INT flat), tanpa `team_id`/`team_name` | `_format_complg_match_record()` mengirim `team_id`, `team_name`, dan nested dict `score` (5 `INT32`). |
| `CMD_GET_COMPLG_INFO` | `0x01526ed0`: `gametime` = **ARRAY[STR]** (`SHORT`/`MIDDLE`/`LONG` `0x022efe74..0x022efe8c`); `condition` = **STR** (`CONDITION_BEST..WORST`, `NOSET` `0x022efe14..0x022efe6c`) | `'gametime': 10`, `'condition': 0` | `'gametime': ['MIDDLE']`, `'condition': 'CONDITION_NORMAL'` dari SQLite. |
| `CMD_GET_COMPLG_LIST` | `0x01528b74` membaca `condition` (`STR`) | Tanpa `condition`; tanpa filter tab/`compe_kind` | Menyertakan `condition` + filter `NOW_PLAY`/`ENTRY_OK`/`PLAN`/`PAST` & `compe_kind`. |
| `CMD_GET_COMPLG_MYENTRY_COMPEID` | Membedakan `is_myclub` (`0x022f3068`) | Mengabaikan `is_myclub`; hanya RAM | `PRIMARY KEY(pid, is_myclub)` di `complg_entries`. |
| `CMD_GET_COMPLG_PRE_RESULTS`, `GOALRANKING`, `ASSISTRANKING` | `0x015311bc`, `0x01525e7c`, `0x01523c10` membaca `start_rank` (`INT32`), `score` (goal) / `assist` (assist) | Tanpa `start_rank`; goal/assist selalu `[]` | Menyertakan `start_rank` + data nyata dari `complg_player_stats` & `complg_standings`. |
| `CMD_ADD_SCORE`, `CMD_ADD_FOUL`, `CMD_GET_GAME_SCORE` | `0x0227d240` (`0x022f11b0..0x022f1270`), `0x0227d130` (`0x022f0fa0..0x022f1090`), `0x0227e150` | Tidak ada handler | Mencatat gol/assist/kartu/cedera ke `complg_match_events`, `complg_player_stats`, dan mengupdate entri `gameplayer_id` di dalam `members_blob` MessagePack v4 tanpa merusak blob pemain lain. |
| `CMD_WATCH_GAMEADDPOINT` (`COMPE`) | `0x0160d79c..0x0160e550`: `rating_compe` | Hanya terhubung ke `OC_RANK` | Cabang `COMPE` menghitung delta ELO (`K=32`, floor `100`), mengisi `rating_compe = new - old`, dan menyimpan `last_addpoint_payload` untuk `CMD_REQ_GAMEADDPOINT`. |
| `CMD_GET_COMPLG_PLAYOFF_RESULTS` vs `CMD_GET_COMPLG_TOURNAMENT` | `PLAYOFF_RESULTS` (`0x0152ee40`): `compe_name`, `banner_file_name`, `entry_count`, `player_list`, `game_result_1..4`, `my_result`, `my_pre_rank`, `my_team_id`. `TOURNAMENT` (`0x01534148`): `match_count` (`STR`), `player_list`, `game_result_1..4`. | Digabung 1 blok; kosong; `my_pre_rank` hardcoded `1` | Dipisah jadi 2 handler dengan bracket nyata `game_result_1..4`, `player_list`, `match_count`, `my_result`, dan `my_pre_rank` dari SQLite. |
| `CMD_GET_COMPLG_PLAYOFF_MATCH_NTL` | `0x0152c4f4` (`0x0152c644`): `match_count` (`STR`), `match_table[*]` dengan `home`/`away` P2P | `'match_count': 0`, `match_table: []` | `match_count` string (`BEST16`/`BEST8`/`BEST4`/`FINAL`/`NONE`) + `home`/`away` lengkap (`host_addr`, `reflexive_addr`, `relayed_addr`, `ntl_nat_type`, `xsession_info`). |
| `CMD_GET_COMPLG_PLAYOFF_PLAY_OK` | Error `ERR_COMPE_NOT_PLAYOFF_ENTRY` (`0x0227dcc8`) bila tidak lolos | Selalu `NOERR` | Mengembalikan `ERR_COMPE_NOT_PLAYOFF_ENTRY` untuk peserta tereliminasi / tidak lolos saat `is_pre_end='YES'`. |
| `CMD_GET_COMPLG_COMMENDATION_DATA` | `0x01524e0c` | Belum ada handler | Mengembalikan juara tersimpan (`champion_pid`) atau peringkat #1. |
| `CMD_WATCH_COMPLG_END_PRE`, `END_MATCH`, `END`, `MATCH_START` | `0x01608684`, `0x01608f9c`, `0x01609fbc` (`time_limit` INT32 `0x022f56d0`) | Statis / tanpa push / tanpa `time_limit` | `advance_complg_to_playoff()` mem-push `END_PRE` & `END` (diskualifikasi); laga playoff mem-push `END_MATCH` (`win_pid`, `is_pk`, `is_draw`, `is_degradeNum`) & `END` (`end_kind='END_PLAYOFF'`); `MATCH_START` menyertakan `time_limit: 60`. |

---

## 2. Skema SQLite [`back-end/game/competition_manager.py`](file:///d:/KerjoanLer/pes2018_server-master/back-end/game/competition_manager.py)

Total **8 tabel** (SQLite WAL + `threading.RLock()`):
1. `complg_competitions` — definisi kompetisi, jadwal, `gametime_json`, `condition`, bola, juara, serta kolom migrasi aman `is_pre_end` & `playoff_round`.
2. `complg_entries` — `PRIMARY KEY(pid, is_myclub)`, `members_blob` (BLOB MessagePack v4).
3. `complg_standings` — klasemen Qualifying Round (`(compe_id, pid)`).
4. `complg_matches` — riwayat laga Qualifying (`UNIQUE(compe_id, match_id)`).
5. `complg_player_stats` — akumulasi `goals`, `assists`, `yellow_cards`, `red_cards`, `injuries` per `(compe_id, pid)`.
6. `complg_match_events` — log event gol & pelanggaran (`GOAL` / `FOUL`).
7. `complg_playoff_players` — peserta lolos Playoff (`slot`, `pre_rank`, `last_result`, `is_eliminated`).
8. `complg_playoff_matches` — bracket knockout per `(compe_id, round_no, match_idx)` (`round_no`: `1=BEST16`, `2=BEST8`, `3=BEST4`, `4=FINAL`).

### File Terkait
- [`back-end/core/server.py`](file:///d:/KerjoanLer/pes2018_server-master/back-end/core/server.py) — inisialisasi `self.competitions`.
- [`back-end/core/gate_server.py`](file:///d:/KerjoanLer/pes2018_server-master/back-end/core/gate_server.py) — meneruskan `competitions` ke `PES2018NCLDispatcher`.
- [`back-end/core/ncl_rpc_handlers.py`](file:///d:/KerjoanLer/pes2018_server-master/back-end/core/ncl_rpc_handlers.py) — seluruh handler `CMD_*COMPLG*`, `CMD_ADD_SCORE`, `CMD_ADD_FOUL`, `CMD_GET_GAME_SCORE`, `advance_complg_to_playoff()`, dan push watch triggers.
- [`back-end/tests/verify_pes2018.py`](file:///d:/KerjoanLer/pes2018_server-master/back-end/tests/verify_pes2018.py) — mencakup `test_31_matchmaking_cancel_and_online_competition_flow`, `test_32_complg_member_blob_roundtrip_and_entry_abort_guard`, `test_33_online_competition_schema_persistence_and_filters`, dan `test_34_online_competition_events_addpoint_and_playoff_knockout`.

---

## 3. Fakta vs Dugaan (Perlu Verifikasi Live PS3)

### Fakta
- Seluruh skema RPC, enum ronde (`BEST16`/`BEST8`/`BEST4`/`NONE`), error `ERR_COMPE_NOT_PLAYOFF_ENTRY`, dan struktur `rating_compe` / `game_result_1..4` merujuk pada `/EBOOT.ELF` (Ghidra `PowerPC:BE:64:A2ALT-32addr`, catatan `variant_ambiguous: true`).
- Guard pre-kickoff abort (`JCND186`/`INJURY`) dari commit `127ce41` tetap dipertahankan sehingga abort sebelum kickoff tidak mencatat hasil Qualifying/Playoff maupun memicu `GAMEADDPOINT`/`END_MATCH`.
- Update statistik pemain di `members_blob` tetap menjaga integritas biner MessagePack v4 seluruh pemain (teruji di `test_32`, `test_33`, dan `test_34`).
- Friendly 1v1, Quick Match, Team Play 11v11, Online Divisions, dan `ncl_codec.py` tidak diubah.

### Dugaan / Perlu Uji Live
- Apakah PS3 selalu memanggil `CMD_ADD_SCORE` / `CMD_ADD_FOUL` pada setiap gol/kartu di laga Qualifying non-myClub, serta nama persis string field (`goal_player_pid`, `card_pid`, dll.) di payload live PS3.
- Nilai string persis untuk ronde akhir pada `CMD_GET_COMPLG_TOURNAMENT` (`'FINAL'` digunakan di server sebagai label ronde ke-4) dan `end_kind` pada `CMD_WATCH_COMPLG_END`.
- Pengaturan trigger otomatis berbasis jadwal / perintah admin untuk memanggil `advance_complg_to_playoff(compe_id, max_qualifiers=16)` (saat ini tersedia sebagai helper method `dispatcher.advance_complg_to_playoff()`).

---

## 4. Hasil Verifikasi & Checklist Uji Live 2–4 PS3

```text
Command : python -m tests.verify_pes2018 (cwd: back-end)
Result  : Ran 40 tests in 5.785s — OK (exit code 0)
```

- [ ] Masuk Online Competition dari PS3: cek `NOW_PLAY`/`ENTRY_OK` menampilkan `G442 LAN Cup` & `G442 Championship`, `PLAN` kosong, `gametime` (`MIDDLE`) & `condition` (`CONDITION_NORMAL`).
- [ ] Join, pilih tim (`CMD_SET_COMPLG_TEAM`), restart server, masuk ulang: pastikan `is_select_team=YES` dan skuad 23 pemain tetap tersimpan.
- [ ] Mainkan laga Qualifying `COMPE` hingga selesai normal: cek *My Results*, *Match List* (nested `score`), *Goal Ranking*, *Assist Ranking*, statistik kartu/gol pemain di *Team Data*, serta `CMD_WATCH_GAMEADDPOINT`.
- [ ] Catat log live `CMD_ADD_SCORE` / `CMD_ADD_FOUL` (jika dikirim PS3) untuk mencocokkan nama key persis di payload live.
- [ ] Picu `advance_complg_to_playoff(1, max_qualifiers=...)` setelah minimal 2 peserta punya hasil Qualifying, lalu uji `END_PRE`, `PLAYOFF_MATCH_NTL`, `TOURNAMENT`, pertandingan hingga `FINAL`, `END_PLAYOFF`, dan `COMMENDATION_DATA`.
- [ ] Uji regresi singkat Friendly 1v1, Quick Match, dan Online Divisions.
