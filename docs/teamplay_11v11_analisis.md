# Analisis & Rekonstruksi Team Play 11v11 / 11vCOM (`MOMLobby` + `GameRelay`) — PES 2018 PS3

Dokumen ini merangkum hasil audit `/EBOOT.ELF` (Patch 1.05.02) via Ghidra MCP serta implementasi **Fase 1–4** pada server lokal (`back-end/`).

---

## 1. Arsitektur Team Play 11v11 / 11vCOM

- **Control Plane (TCP 12000, NCL RPC MessagePack):** `MOMLobby` mengelola lobby/block, daftar room, membership, side/leader (`HOME`/`AWAY`), text chat, rating posisi/role, room best player, kick, dan migrasi owner.
- **Data Plane (UDP 3479, GameRelay):** Menggunakan enkripsi outer `RC4+CBC` + inner `RC4` 259B KeyExchange, transport header dengan Ping/Pong, `ProtocolChannel` reliable/unreliable chunking, topologi dinamis `Ch 0x05`, self-echo 60Hz `Ch 0x09`, unicast `Ch 0x0e`, dan broadcast `Ch 0x07/0x08/0x0a/0x0c/0x0f`.
- **Persistensi SQLite WAL:** Modul baru [teamplay_manager.py](file:///d:/KerjoanLer/pes2018_server-master/back-end/game/teamplay_manager.py) menyimpan rating posisi, rating role, dan riwayat match Team Play pada file DB bersama (`pes2018_rental.db`).

---

## 2. Pemetaan RPC Server vs `/EBOOT.ELF`

| RPC / Fitur | Referensi `/EBOOT.ELF` | Status Server |
|---|---|---|
| `CMD_GET_POSITION_RATING` | `0x01594ef8` | `pos_rating_list[{position, rating, game_count}]`, `total_position_rating`, `total_position_match_num` (SQLite) |
| `CMD_SET_POSITION_RATING` | `0x015f27ec`, `.rodata 0x022fdcac` | Simpan/upsert `(pid, position)` & naikkan `game_count` |
| `CMD_GET_ROLE_RATING` | `0x01598754` | `role_rating[{role, rating, game_count}]`, `total_role_rating`, `total_role_match_num` (SQLite) |
| `CMD_SET_ROLE_RATING` | `0x015f3f10`, `.rodata 0x022fdd7c` | Simpan/upsert `(pid, role)` & naikkan `game_count` |
| `CMD_GET_ROOM_BESTPLAYER` | `0x015995e8` (`0x022f9db4`, `0x022f9ddc`) | Dua **array** `position_best_player` & `role_best_player`: `[{pid, rating, game_count}]` |
| `CMD_GET_PLAYERINFO` | `.rodata 0x022f9954..0x022f99fc` | Menyertakan 6 field posisi/role rating **hanya** untuk sesi/pemain Team Play (frame login Friendly tetap `< 512B`) |
| `CMD_SEND_TEXTCHAT` / `CMD_WATCH_TEXTCHAT` | `0x022fc7f8` / `0x01616ca0`, `0x022ff820` | `channel`, `from_pid`, `name`, `statement`, serta dukungan `list_flg` / `list_pid` |
| `CMD_REQWATCHL_ROOMLIST` | `0x022fb2ec` (`0x022fb3e0`, `0x022fb494`) | Isolasi Friendly vs Team Play + `lobby_id`/`block_id`, `gamer[i]['side']`, `vs_com`, `game_phase`, `owner_pname` |
| `CMD_REQWATCHL_ROOMPLAYERLIST_NTL` | `0x022fb554` (`0x022fb620`) | Field `side` per player |
| `CMD_JOIN_ROOM_NTL` | `0x015a878c`, `0x015a8ee4` (`0x022fa870`) | Validasi `ERR_JOINKICKEDROOM`, `ERR_PASSWDINCORRECT`, `ERR_ROOMISFULL`, `ERR_RATING_NOTMET`, serta mengembalikan `room_stat` |
| `CMD_SET_GAMEMEMBERENV` | `0x015db294` (`0x022fd004`) | Mem-parse `envlist[{pid, side, sideLeader}]` ke `entry_map` & `side_leaders`, memutar `match_id` saat `WAITING -> SETENV` |
| `CMD_SEND_KICK_REQUEST` | `0x0227f958..0x0227f9dc`, `0x022ff72c` | Validasi `ERR_ROOMNOTFOUND`, `ERR_SELECTROOMOWNER`, `ERR_SELECTOWN`, `ERR_DIFFROOMUSER`, `ERR_EXISTINGAMEUSER`; push `CMD_WATCH_ROOMSTATE(event='Kicked')`, `DEL` playerlist, `CMD_WATCH_ENTRY_GAME`, catat `kicked_pids` |
| `CMD_LEAVE_ROOM` & `evict_player_session` | `0x022ff70c..0x022ff734` | Migrasi owner mengirim `DEL` (owner lama), `CMD_WATCH_ENTRY_GAME`, `UPDATE` playerlist (`is_owner='YES'`), dan `CMD_WATCH_ROOMSTATE(event='OwnerChanged')` |
| `CMD_GET_SERVER_ENV` | `0x0159a7c0` (`0x022f9ee4`, `0x022f9f0c`) | Menambahkan `teamlobby_game_rating_border_normal=500` & `teamlobby_game_rating_border_hard=700` |
| `CMD_CHECK_STRING` | `0x0227d510`, `0x022f1720` | Mengembalikan `NOERR` untuk `MOMLobbyBLPrcCheckNGWord` |

---

## 3. Skema Tabel SQLite WAL (`TeamPlayManager`)

1. `tp_position_ratings (pid, position, rating, game_count, updated_at)` — `PRIMARY KEY (pid, position)`.
2. `tp_role_ratings (pid, role, rating, game_count, updated_at)` — `PRIMARY KEY (pid, role)`.
3. `tp_match_history (id, room_id, match_id, pid, player_name, vs_com, side, home_score, away_score, gameend_reason, played_at)` — index `(match_id, pid)` untuk pencegahan duplikasi hasil.
4. `tp_gamerelay_quality (pid, gamerelay_index, quality, last_update)` — `PRIMARY KEY (pid, gamerelay_index)`, menyimpan hasil pengukuran kualitas GameRelay (`CMD_SET_GAMERELAY_QUALITY`) untuk `CMD_GET_GAMERELAY_QUALITYCHECKLIST` dan flag `is_quality_bad`.
5. `tp_gamerelay_match_quality (id, pid, match_quality, measured_at)` — log audit kualitas pertandingan (`CMD_SET_GAMERELAY_MATCH_QUALITY`).

---

## 4. Hardening `GameRelay` UDP 3479 (Fase 4)

- Menambahkan flag `ch05_closed` pada `_ClientSession` ([gamerelay_server.py](file:///d:/KerjoanLer/pes2018_server-master/back-end/network/gamerelay_server.py)):
  - Diset `False` saat `OPEN ch=0x05` dan `True` saat `CLOSE ch=0x05`.
  - Saat handshake `7B`/`18B` baru tiba, sesi lama dari IP yang sama **dan** port berbeda **hanya** dibersihkan bila `ch05_closed == True`. Ini aman untuk 2+ PS3 di belakang shared NAT karena sesi aktif (`ch05_closed == False`) tidak pernah disentuh.
- Skalabilitas **22 pemain** diverifikasi lewat simulasi unit test penuh: 22 `node_id` unik dalam `2..31`, payload topologi `Ch 0x05` tepat 23 byte, broadcast self-echo `Ch 0x09` 1-byte (`0xFB`) diterima semua 22 node, dan unicast `Ch 0x0e` hanya diterima tujuan.
- Dukungan **Guest lokal (`extra_flag > 0`)** pada `Ch 0x09`: saat `guest_lookup(ip)` bernilai `True` (tersambung ke `PES2018NCLDispatcher.has_guest_for_ip` via `CMD_SET_GUEST` / `CMD_LOST_GUEST`) dan klien mengirim paket `>= 2B` yang sudah berheader `(node_id << 3) | extra_slot`, server mempertahankan 3 bit `extra_slot` tanpa *double-prepend*; jalur 1-pemain (`extra_flag == 0`) tetap identik.

---

## 5. Fakta vs Dugaan

- **Fakta:** Seluruh alamat VA, struktur `position_best_player`/`role_best_player` (array), key `CMD_SEND_TEXTCHAT`/`CMD_WATCH_TEXTCHAT` (`channel`, `from_pid`, `name`, `statement`), `envlist` (`pid`, `side`, `sideLeader`), `room_stat`, serta string error `CMD_SEND_KICK_REQUEST` berasal langsung dari `/EBOOT.ELF`.
- **Dugaan (perlu dikonfirmasi saat tes live PS3 berikutnya):**
  1. Skala pasti nilai default `teamlobby_game_rating_border_normal` (`500`) dan `teamlobby_game_rating_border_hard` (`700`) perlu dicocokkan dengan payload live `CMD_SET_POSITION_RATING` setelah match 11v11 selesai.
  2. Nama field target pada request `CMD_SEND_KICK_REQUEST` (saat ini server menerima `target_pid` / `kick_pid` / `pid` secara defensif).

---

## 6. Hasil Verifikasi

- `python -m tests.verify_pes2018` (cwd: `back-end`) — seluruh **45/45** test lulus (`OK`), termasuk `test_35_teamplay_fase1_schema_isolation_and_fase2_persistence`, `test_36_teamplay_fase3_kick_host_migration_and_fase4_gamerelay_22p`, dan `test_39_teamplay_guest_ch09_extra_flag_and_gamerelay_quality_check`.

## Pembaruan Pengamanan `CMD_GET_GAMERELAY_QUALITYCHECKLIST` (2027-01-02)
- Default live-PS3 aman (`enable_gamerelay_quality_probe=False` pada `PES2018NCLDispatcher`) mengembalikan `quality_check_data_list=[]` agar PS3 tidak mengirim probe UDP kualitas yang format balasannya belum diverifikasi ke port `3479` (terutama bila jam RTC PS3 berbeda dari server).
- Persistensi `CMD_SET_GAMERELAY_QUALITY`, `CMD_SET_GAMERELAY_MATCH_QUALITY`, dan flag `is_quality_bad` tetap aktif penuh; iklan probe `advertise_ip:3479` dapat diaktifkan secara opt-in via `enable_gamerelay_quality_probe=True`.
