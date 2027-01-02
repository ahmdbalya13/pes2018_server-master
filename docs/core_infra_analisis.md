# Analisis & Rekonstruksi Infrastruktur Inti (Section 0) — PES 2018 PS3

Dokumen ini merangkum temuan biner dari `/EBOOT.ELF` (Patch 1.05.02) melalui Ghidra MCP serta status rekonstruksi handler pada server kustom (`back-end/game/core_account_manager.py`, `back-end/game/division_manager.py`, `back-end/core/server.py`, `back-end/core/gate_server.py`, `back-end/core/ncl_rpc_handlers.py`).

## 1. Skema Terverifikasi di `/EBOOT.ELF` (Fakta)

| Perintah RPC | Alamat / Referensi | Request Keys | Response Keys / Enum |
| :--- | :--- | :--- | :--- |
| `CMD_GET_GP_ACHIEVEMENT` | `0x01542010`, `.rodata 0x022f43a0..0x022f43f8`, `0x022f1388` | `pid` | `msgid`, `rqid`, `client`, `result`, `all_gp` (int), `all_achievement_bit_array` (16 int), `pes_point` (int) |
| `CMD_SET_GP_ACHIEVEMENT` | `0x015e13d8`, `.rodata 0x022fd2b8..0x022fd320` | `pid`, `new_achievement_bit_array` (16 int) | `msgid`, `rqid`, `client`, `result`, `all_gp` (int), `all_achievement_bit_array` (16 int) |
| `CMD_SEND_ABNORMALEND` | req `0x015c243c`, resp `0x015c2c24`, `.rodata 0x022fba04..0x022fbd60` | `pid`, `reason`, `mode`, `phase`, `side`, `home_score`, `away_score`, `home_team_id`, `away_team_id`, `is_cheat`, `abnormalend_reason`, `communication_time`, `link_type`, `rtt_max/mean/var`, `rx_packet_loss_rate_max/mean`, `rx_recently_packet_loss_rate_max/mean`, `receive_idle_time`, `transport_rtt_max/mean/var`, `cursor_data_list`, `valid_controller` | `msgid`, `rqid`, `client`, `result` (`NOERR`) |
| `CMD_CHECK_CHEAT` | req `0x0150c0a0`, resp `0x0150c808`, `.rodata 0x022f160c..0x022f16c8`, `0x02286538`, `0x02286548` | `pid`, `dlc_version`, `dlc_type`, `param_check_sum`, `entry_check_sum` | `msgid`, `rqid`, `client`, `result` (`NOERR` atau `ERR_CHEAT` @ `0x0227caa8`) |
| `CMD_GET_MANNER_WARN` | req `0x01548114`, resp `0x015485b8`; `OnRecv` `0x00b724fc..0x00b728c0` | `pid` | `msgid`, `rqid`, `client`, `result`, `warn_kind` (`'NONE'`, `'DOWN_B'` @ `0x02272230`, `'A_TO_B'` @ `0x02272238`, `'DOWN_C'` @ `0x02272240`, `'STILL_C'` @ `0x02272248`) |
| `CMD_SET_AVATAR` | req `0x015d4934`, resp `0x015d5034`, `.rodata 0x022fc85c..0x022fc8b8` | `pid`, `avatar_data_size` (int), `avatar_data` (encoded str via `0x01260214`), `avatar_md5` (str) | `msgid`, `rqid`, `client`, `result` (`NOERR`) |
| `CMD_GET_AVATAR_HTTP` | req `0x0161847c`, resp `0x01618b9c`, `.rodata 0x022ff8f0..0x022ff990`, `urltype=AVATAR` | HTTP form: `msgid`, `rqid`, `urltype`, `client`, `pid` | JSON: `msgid`, `rqid`, `result`, `avatar_data_size` (int), `avatar_data` (str, decode via `0x01260298`), `avatar_md5` (str) |

### Catatan Verifikasi `warn_kind`
Fungsi `CmdGetMannerWarn::OnRecv` (`0x00b724fc..0x00b728c0`) secara eksplisit membandingkan string `warn_kind` terhadap:
- `DOWN_B` (`0x02272230`)
- `A_TO_B` (`0x02272238`)
- `DOWN_C` (`0x02272240`)
- `STILL_C` (`0x02272248`)
Nilai `'NONE'` digunakan saat tidak ada peringatan tertunda.

## 2. Temuan Command Tanpa Caller di `/EBOOT.ELF` PS3 (Fakta vs Dugaan)

- **Fakta:** Pencarian penuh di segmen `.text` (`0x00010000..0x02000000`) menunjukkan **0 caller** pada `/EBOOT.ELF` PS3 untuk:
  - `CMD_GET_AVATAR` (`0x0227d9d8`, hanya muncul di tabel error `0x02280f6c`)
  - `CMD_FOLLOW_USER` (`0x0227d9b0`, tabel `0x02280f54`, error `ERR_FOLLOW_USER_LOCKED` @ `0x0227d9c0`)
  - `CMD_GET_FOLLOW_LIST` (`0x0227e0a0`, tabel `0x02281344`)
  - `CMD_LOCK_FOLLOW_USER` (`0x0227f550`, tabel `0x02281ef0`)
- **Dugaan:** Keempat string tersebut merupakan sisa tabel error lintas-platform Konami yang tidak dipanggil oleh klien PS3 (PS3 menggunakan `CMD_GET_AVATAR_HTTP` untuk mengambil avatar).
- **Implementasi:** Server tetap menyediakan handler SQLite yang *forward-compatible* untuk keempat perintah tersebut dengan konvensi field NCL yang sama seperti `CMD_GET_MATCHREJECTLIST`.

## 3. Arsitektur Persistensi (`CoreAccountManager`)

Modul baru [core_account_manager.py](file:///d:/KerjoanLer/pes2018_server-master/back-end/game/core_account_manager.py) menggunakan SQLite WAL + `threading.RLock()` pada file DB bersama (`self.profiles.db_path`):
- `core_gp_achievements` — menyimpan `all_gp` (default `10000`), `pes_point` (`0`), dan 16-int `achievement_bits_json`. `CMD_SET_GP_ACHIEVEMENT` melakukan bitwise-OR dan memberi `+500 GP` per bit *baru* (idempoten).
- `core_manner_stats` & `core_abnormal_events` — jendela 10 pertandingan terakhir (`'N'`, `'A'`, `'C'`) menghitung grade `AAA`/`AA`/`A`/`B`/`C` secara dinamis dan menyinkronkannya ke `division_seasons.manner` via `OnlineDivisionManager.set_player_manner()` sehingga `CMD_GET_PLAYERINFO` tetap `< 512B` tanpa field tambahan.
- `core_cheat_checks` — mencatat checksum `CMD_CHECK_CHEAT` dan selalu mengembalikan `NOERR` secara default (agar patch / Live Update lokal PS3 tidak terblokir). `ERR_CHEAT` hanya dikembalikan jika `is_banned = 1` disetel eksplisit.
- `core_follows` & `core_follow_settings` — relasi follow dan flag `is_locked` (mengembalikan `ERR_FOLLOW_USER_LOCKED` saat target terkunci).
- `core_avatars` — menyimpan `avatar_data_size`, `avatar_data` (batas aman 512 KB), dan `avatar_md5` (dihitung otomatis bila kosong), dilayani oleh `CMD_SET_AVATAR`, `CMD_GET_AVATAR`, dan HTTP `CMD_GET_AVATAR_HTTP`.

## 4. Batasan Kompatibilitas

- `CMD_GET_PLAYERINFO` pada fase login **tidak** menambah key baru sehingga ukuran frame NCL tetap `< 512` byte (dijaga oleh regresi `test_real_ps3_captured_handshake_and_online_flow`).
- Mode Friendly 1v1, Quick Match, Online Divisions, Online Competition, dan Team Play 11v11 tetap berjalan tanpa perubahan skema.
