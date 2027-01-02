# Analisis & Rekonstruksi Friendly Match (1v1 Lobby & Match Room) — PES 2018 PS3

Dokumen ini merangkum verifikasi skema dari `/EBOOT.ELF` (Patch 1.05.02) melalui Ghidra MCP serta implementasi 4 fitur tersisa pada **Section 1 (Friendly Match 1v1)**.

## 1. Skema Terverifikasi di `/EBOOT.ELF` (Fakta)

| Perintah RPC | Alamat / Referensi | Request Keys | Response Keys / Tipe |
| :--- | :--- | :--- | :--- |
| `CMD_REQWATCHL_BLOCK_MATCH_LIST` | req `0x015b8c08`, resp `0x015b9054..0x015ba3f0` | `msgid`, `rqid`, `svrtype`, `client`, `pid` | `list_type` (`ADD`/`UPDATE`/`DEL`), `list_num`, `list_key_name` (`'room_id'` @ `0x015b90b8`), `list_data[{room_id, room_number, room_name, match_id, game_phase, home, away}]`; tiap sisi berisi `{name, pid, xuid, xuid_one, psn_user_id, npid, team_id, score{score_1st, score_2nd, score_ex1st, score_ex2nd, score_pk}}` |
| `CMD_WATCHEND_LOBBY_MATCH_LIST` | `0x02280710` | `msgid`, `rqid`, `client` | `result: 'NOERR'` (menghentikan pemantauan match list block) |
| `CMD_SET_GUEST` | req `0x015e19f8..0x015e21f8`, resp `0x015e2354` | `has_guestplayer` (`YES`/`NO`), `guest_info{name, is_platform_guest, guest_xuid, guest_xuid_one, guest_psn_user_id{account_id, online_id, is_valid_cache}}` | `result: 'NOERR'` |
| `CMD_LOST_GUEST` | `0x022862d4` | `msgid`, `rqid`, `client` | `result: 'NOERR'` (menghapus status guest dan memicu `ROOMPLAYERLIST_NTL UPDATE`) |
| `CMD_GET_RANDOMSELECTION_LOTTERY_LIST` | req `0x01597594`, resp `0x01597ab4..0x01598150` | `pid`, `compe_id`, `round_id` | `gameplayer_list` (array uint32 — `cmpwi r3, 0x2` @ `0x01597f50`), `gameplayer_list_num` (uint32), `trade_num` (uint32, default `4`) |
| `CMD_GET_GAME_SCORE` | req `0x0153acac`, resp `0x0153b0f4..0x0153b6e0` | `pid` | `team` (int), `score{score_1st, score_2nd, score_ex1st, score_ex2nd, score_pk}` |

### Sinkronisasi Guest pada Roster Room & Matchmaking
- `CMD_REQWATCHL_ROOMPLAYERLIST_NTL` (`0x015bee5c..0x015bf018`) membaca `has_guest` dan opsional `guest_info`.
- `CMD_WATCH_MATCHING` (`0x0160ffc4`, `0x01610b00..0x01610c74`) membaca `has_guestplayer` dan opsional `guest_info`.
- **Kompatibilitas Frame:** `guest_info` hanya disematkan di `CMD_REQWATCHL_ROOMPLAYERLIST_NTL` ketika `has_guest == 'YES'`, menjaga ukuran frame 2-pemain tanpa guest tetap `< 700` byte.

## 2. Persistensi SQLite ([friendly_manager.py](file:///d:/KerjoanLer/pes2018_server-master/back-end/game/friendly_manager.py))

1. **`friendly_match_history`**:
   - Mencatat setiap pertandingan Friendly 1v1 (`CMD_SEND_GAME_RESULT`), termasuk `match_id`, `room_id`, `room_name`, `home/away pid/name/team_id`, skor per babak (`score_1st/2nd/ex1st/ex2nd/pk`), `gameend_reason`, dan flag guest.
   - Deduplikasi otomatis berdasarkan `(match_id, room_id)` agar laporan dari kedua konsol PS3 hanya menghasilkan 1 baris di DB.
   - Dilayani ulang melalui `CMD_GET_GAME_SCORE` dan `CMD_GET_GAMERESULTS(game_res_type='FRIENDLY')`.
2. **`random_selection_lotteries`**:
   - Menghasilkan daftar 23 ID pemain unik secara deterministik per `(compe_id, round_id, pid)` dan menyimpannya di SQLite (`trade_num = 4`).

## 3. Siklus Hidup Push `CMD_REQWATCHL_BLOCK_MATCH_LIST`

- `CMD_SET_GAMEMEMBER` / `CMD_SET_GAMEMEMBERENV` (transisi ke `SETENV`) -> push `ADD` (terisolasi per mode/lobby/block via `_room_visible_to_player`).
- `CMD_CHANGE_GAMEPHASE` / `CMD_SET_GAMETEAM` saat aktif -> push `UPDATE`.
- `CMD_SEND_GAME_RESULT` / `CMD_LEAVE_GAME` / `CMD_LEAVE_ROOM` / `CMD_SET_GAMERELAY_ERROR` / `evict_player_session` -> push `DEL`.
- `CMD_WATCHEND_LOBBY_MATCH_LIST` / `CMD_LEAVE_BLOCK` / `CMD_LEAVE_LOBBY` / `CMD_DISCONNECT` -> menghentikan langganan push.

## 4. Batasan Kompatibilitas

- Room Friendly 1v1 dan Team Play 11v11 tetap terisolasi penuh pada `CMD_REQWATCHL_BLOCK_MATCH_LIST`.
- Ukuran frame login `CMD_GET_PLAYERINFO` tetap `< 512B` dan `CMD_REQWATCHL_ROOMPLAYERLIST_NTL` 2-pemain tanpa guest tetap `< 700B`.
