# Analisis & Rekonstruksi Online Divisions (`OC_RANK`) — PES 2018 PS3

Dokumen ini membandingkan implementasi server lama dengan kode klien `/EBOOT.ELF` (Patch 1.05.02) hasil inspeksi **Ghidra MCP** serta jejak paket komunitas (`teamplay_komunitas_backend.pcap`), lalu merangkum arsitektur baru yang sudah diimplementasikan dan diverifikasi (`37/37 OK`).

---

## 1. Perbandingan Server Lama vs `/EBOOT.ELF`

| Aspek / RPC | Alamat `/EBOOT.ELF` (Fakta) | Perilaku Server Lama | Implementasi Baru |
| --- | --- | --- | --- |
| `CMD_GET_DIVISION_INFO` | `req=0x01535a98`, `resp=0x01535fac`, `onrecv=0x00b6624c..0x00b66490` | Memulai dari `D10`, mengembalikan `other_match_num=0` dan field palsu `is_season_end` di response | Memulai dari `D12`, `other_match_num=10`, menghapus `is_season_end` dari response (`is_season_end` adalah field **request** di `0x01535eb8`). Persisten di SQLite. |
| `OnlineDivisionMatchPreMain` | `0x00e6c814..0x00e6c82c` | Langsung terpicu masuk `'end_season'` (`OnlineDivisionMatchPreSeasonEnd`) saat masuk mode | `other_match_num > 0` mencegah trigger `is_season_end = 1` (`+0x84`) prematur; transisi akhir musim terjadi hanya saat 10 laga selesai. |
| `CMD_FINISH_SEASON` | `req=0x0151cb48`, `resp=0x0151cf94` | Belum memproses promosi/degradasi musim persisten | Mengembalikan header + `result` saja (sesuai `/EBOOT.ELF`), memproses promosi/promosi ganda/bertahan/degradasi dan mereset musim baru (`other_match_num=10`). |
| `CMD_GET_DIVISION_POINT_INFO` | `req=0x015370a0`, `resp=0x015374e8` | Tidak didukung / kosong | Mengembalikan `server_num` dan `division_list[*]` (`division_type`, `point`, `rank`) untuk `D12..D1`. |
| `CMD_GET_GAME_TEAM_LIST` | `req=0x0153bcac`, `resp=0x0153c284` | Kosong / statis | Mengembalikan `team_list_num` dan `team_list[*]` (`team_id`, `team_class`, `division_point`) dari tabel tim representatif. |
| `CMD_GET_GAMERESULTS` | `req=0x0153f380`, `resp=0x0153f96c` | Kosong | Mengembalikan `rlist_num` dan riwayat `rlist[*]` dari SQLite. |
| `CMD_SEND_GAME_RESULT` | `req=0x015c5428` | Tidak mencatat progres divisi / ELO secara idempoten | Cabang `OC_RANK` mencatat hasil secara idempoten (`UNIQUE(pid, match_id)`), update poin divisi, ELO, rekor gol, streak menang. |
| `CMD_REQ_GAMEADDPOINT` / `CMD_WATCH_GAMEADDPOINT` | `req=0x015b52d4` / `resp=0x0160d79c..0x0160e550` | Tidak terhubung ke hasil laga | `CMD_REQ_GAMEADDPOINT` memicu push `CMD_WATCH_GAMEADDPOINT` sesuai struktur respons `/EBOOT.ELF`. |
| Ranking HTTP WebAPI JSON (`CMD_GET_DIVISION_RANKING*`, `CMD_GET_RANKING*`) | `0x0161978c`, `0x0161b360`, `0x01624cfc`, `0x016269ac` (JSON helper `0x00d3f74`/`0x00d3f98`) | Belum terimplementasi / tidak terdaftar di `URL_LIST` | Menambah `RANK`, `RANK_BYID`, `DIVISION_RANK`, `DIVISION_RANK_BYID` ke `build_url_list` + 6 handler JSON (`npid.opt`, `dummy`, `reserved` diserialisasi sebagai `list[int]`, bukan `bytes`). |
| `CMD_SEND_MATCH_ANALYZE` / `CMD_GET_MATCH_ANALYZE` | `req=0x015c8590` / `resp=0x01549068` | Tidak tersimpan | Menyimpan & mengambil 41 field integer taktik (`MATCH_ANALYZE_INT_FIELDS`) + `intercept_area` + `game_res` (43 field total). |
| `CMD_SET_MATCHREJECTPID` / `CMD_GET_MATCHREJECTLIST` | `req=0x015e339c` / `resp=0x0154bc5c` | Tidak memengaruhi matchmaking | Disimpan di SQLite (`match_reject_list`) dan dicek saat pairing `OC_RANK` di `CMD_START_MATCHING`. |
| Kompresi frame `CMD_GET_URLLIST` | `teamplay_komunitas_backend.pcap` (`12000->53973`): `url_num=65`, `flags=0x0060`, `comp_flag=1`, `uncomp_len=3316 -> body_len=698`, `wire_len=736` | `ncl_codec.py` mengecualikan `CMD_GET_URLLIST` & `CMD_GET_TRIAL_URLLIST` dari auto-compress sehingga 16 URL terpecah menjadi compound frame `1168B` (`flags=0x0070`) | Hanya mengecualikan `CMD_GET_SVRLIST` (`msgid != 'CMD_GET_SVRLIST'`), sehingga `CMD_GET_URLLIST` terkirim terkompresi dalam 1 frame `flags=0x0060` (`md5_valid=True`). |

---

## 2. Akar Masalah Bug Kritis `other_match_num == 0`

Di `CMD_GET_DIVISION_INFO` (`onrecv=0x00b6624c..0x00b66490`), klien menyalin field berikut dari respons server ke struct state lokal:

- `demotion_point` (`0x234 -> +0x4c`)
- `promotion_point` (`0x238 -> +0x50`)
- `doublerank_promotion_point` (`0x23c -> +0x54`)
- `other_match_num` (`0x240 -> +0x58`)

Pada `OnlineDivisionMatchPreMain` (`0x00e6c814..0x00e6c82c`), nilai `other_match_num == 0` langsung mengaktifkan flag `is_season_end = 1` (`+0x84`) dan memaksa klien melompat ke state `'end_season'` (`OnlineDivisionMatchPreSeasonEnd` → `CMD_FINISH_SEASON`). Server lama mengirim `other_match_num = 0` sejak awal sekaligus menaruh field `is_season_end` yang sebenarnya tidak dibaca dari respons.

---

## 3. Enum Terverifikasi di `/EBOOT.ELF`

- **Divisi:** `D12..D1` (`0x02271d80..0x02271dd8`, `0x022efaac..0x022efb04`)
- **Hasil laga:** `WIN`, `DRAW`, `LOSE` (`0x022edfc4..0x022edfd4`)
- **Kategori laga:** `RANKMATCH` (`0x022edfe4`)
- **Sisi tim:** `HOME`, `AWAY` (`0x022ef244`, `0x022ef24c`)
- **Alasan akhir laga:** `NORMAL_END`, `BEFORE_ERR`, `GAMEING_ERR`, `TIMEOUT`, `DEGRADE`, `NATTYPE_ERR`, `RELAYSERVER_ERR` (`0x022eea34..0x022eea84`)
- **Boost rating:** `FIRST`, `ROOKIE`, `CONTWIN` (`0x022eea94..0x022eeb14`)
- **Urutan ranking:** `RATING`, `WIN_NUM`, `WIN_STRAIGHT`, `WIN_RATE` (`0x022ed13c..0x022ed16c`)

---

## 4. Arsitektur Implementasi Baru

### Modul Baru: [`back-end/game/division_manager.py`](file:///d:/KerjoanLer/pes2018_server-master/back-end/game/division_manager.py)
`OnlineDivisionManager` menggunakan SQLite (WAL mode) + `threading.RLock()` dengan 5 tabel:

1. `division_seasons` — status divisi, musim, poin musim, `other_match_num` (default `10`), W/D/L, streak menang, gol, ELO (`400` awal, `K=32`, floor `100`, boost 2x positif untuk `ROOKIE`/`CONTWIN`), `manner`, profil pemain.
2. `division_match_history` — riwayat laga dengan `UNIQUE(pid, match_id)` untuk pencatatan idempoten.
3. `division_point_records` — rekor poin terbaik per divisi (`D12..D1`) untuk `CMD_GET_DIVISION_POINT_INFO`.
4. `division_match_analyze` — payload JSON statistik taktik (41 field integer `MATCH_ANALYZE_INT_FIELDS` + `intercept_area` + `game_res` = 43 field).
5. `match_reject_list` — daftar blokir lawan per pemain.

### Wiring File Lain
- [`back-end/core/server.py`](file:///d:/KerjoanLer/pes2018_server-master/back-end/core/server.py#L23) & [L48](file:///d:/KerjoanLer/pes2018_server-master/back-end/core/server.py#L48) — inisialisasi `self.divisions = OnlineDivisionManager(db_path=self.profiles.db_path)`.
- [`back-end/core/gate_server.py`](file:///d:/KerjoanLer/pes2018_server-master/back-end/core/gate_server.py#L67) — meneruskan `divisions=getattr(state, 'divisions', None)` ke `PES2018NCLDispatcher`.
- [`back-end/core/ncl_rpc_handlers.py`](file:///d:/KerjoanLer/pes2018_server-master/back-end/core/ncl_rpc_handlers.py) — handler RPC/JSON untuk:
  - `CMD_SET_MATCHREJECTPID` (L1281), `CMD_GET_MATCHREJECTLIST` (L1294)
  - `CMD_GET_DIVISION_INFO` (L1426), `CMD_GET_DIVISION_POINT_INFO` (L1446), `CMD_FINISH_SEASON` (L1460), `CMD_GET_GAMERESULTS` (L1470)
  - `CMD_GET_DIVISION_RANKING*` (L1489), `CMD_GET_RANKING*` (L1508)
  - `CMD_SEND_MATCH_ANALYZE` (L1529), `CMD_GET_MATCH_ANALYZE` (L1551)
  - `CMD_WATCH_GAMEADDPOINT` (L1565), `CMD_REQ_GAMEADDPOINT` (L1583)
  - `CMD_GET_GAME_TEAM_LIST` (L3213)
  - Selain itu terhubung ke `build_url_list`, `CMD_GET_PLAYERLIST`, `CMD_SET_PLAYERPROFILE`, `CMD_GET_PLAYERINFO`, `CMD_SEND_MATCHING_RESULT`, `CMD_SEND_GAME_RESULT` (cabang `OC_RANK`), `_build_quickmatch_found_payload`, dan cek reject-pair di `CMD_START_MATCHING`.
- [`back-end/network/ncl_codec.py`](file:///d:/KerjoanLer/pes2018_server-master/back-end/network/ncl_codec.py#L660-L663) — auto-compression hanya mengecualikan `CMD_GET_SVRLIST`.
- [`back-end/tests/verify_pes2018.py`](file:///d:/KerjoanLer/pes2018_server-master/back-end/tests/verify_pes2018.py) — memperbarui pengecekan `URL_LIST` & `D12`/`other_match_num == 10`, serta menambahkan `test_31_online_divisions_full_season_ranking_addpoint_and_analyze` (termasuk `CMD_CANCEL_MATCHING` setelah uji reject-pair agar antrean bersih).

---

## 5. Fakta vs Dugaan & Residual Unknowns (REA MCP)

### Fakta (Terverifikasi di `/EBOOT.ELF` / PCAP / Unit Test)
- Seluruh enum, offset `CMD_GET_DIVISION_INFO`, perilaku `other_match_num == 0`, struktur JSON ranking, dan daftar 41 field integer `MATCH_ANALYZE_INT_FIELDS` terverifikasi dari `/EBOOT.ELF` (`PowerPC:BE:64:A2ALT-32addr`, catatan `variant_ambiguous: true` dari Ghidra).
- `CMD_GET_URLLIST` di PCAP komunitas dikirim terkompresi (`comp_flag=1`, `flags=0x0060`, `wire_len=736`).
- Seluruh suite verifikasi lokal lulus: `Ran 37 tests in 4.418s — OK`.

### Dugaan / Unknowns Belum Terverifikasi Live
- **`unk_280bb9af64d12e17e70f54a76540943e9d2de2f67f5b277e47f9768dc20aac60`** (`online-divisions-protocol`, *medium*): variasi payload live PS3 untuk `CMD_SEND_GAME_RESULT` saat disconnect/forfeit/extra-time/PK (`gameend_reason`, `abnormalend_reason`, `ex_type`, `pk_flag`, skor).
- **`unk_863039b2508843882908befd48d929f93d947a02239b780fec04eb48d5544894`** (`online-divisions-balance`, *low*): tabel resmi Konami `team_class` / `division_point` untuk 600+ tim dan ambang promosi/degradasi resmi `D12..D1` (tidak berada di dalam `EBOOT.ELF`; saat ini memakai nilai default representatif di `division_manager.py`).

---

## 6. Hasil Verifikasi & Checklist Uji Live 2 PS3

### Hasil Verifikasi Lokal
```text
Command : python -m tests.verify_pes2018 (cwd: back-end)
Result  : Ran 37 tests in 4.418s — OK (exit code 0)
```

### Perbaikan pada Tahap Final
1. `back-end/network/ncl_codec.py`: mengaktifkan kembali auto-compress untuk `CMD_GET_URLLIST` / `CMD_GET_TRIAL_URLLIST` (memperbaiki kegagalan `md5_valid` pada `test_real_ps3_captured_handshake_and_online_flow`).
2. `back-end/tests/verify_pes2018.py`: memanggil `CMD_CANCEL_MATCHING` untuk kedua pemain setelah uji blokir `CMD_SET_MATCHREJECTPID` di `test_31` agar keduanya masuk antrean ulang dari kondisi bersih.

### Checklist Uji Live 2 PS3 (Belum Dilakukan)
- [ ] Masuk Online Divisions dari PS3: pastikan muncul `D12`, `0` poin, `10` laga tersisa (tidak langsung masuk `end_season`).
- [ ] Verifikasi `CMD_GET_URLLIST` terkompresi (`flags=0x0060`) diterima klien tanpa error.
- [ ] Lakukan matchmaking `OC_RANK` 2 PS3 hingga kickoff dan selesai normal; cek update poin divisi, ELO, `CMD_GET_GAMERESULTS`, dan `CMD_WATCH_GAMEADDPOINT`.
- [ ] Buka menu Ranking Divisi & Overall Ranking (HTTP WebAPI JSON).
- [ ] Uji blokir lawan (`CMD_SET_MATCHREJECTPID`) lalu unblock.
- [ ] Uji akhir musim (`CMD_FINISH_SEASON`) setelah 10 laga, dan rekam log `CMD_SEND_GAME_RESULT` untuk kasus abnormal (DC/forfeit/extra-time/PK) guna menutup `unk_280bb9af...`.
- [ ] Uji regresi singkat Friendly Match 1v1 & Quick Match.


---

## Pembaruan Rekonstruksi Penuh (2027-01-02)

### Fakta Terverifikasi `/EBOOT.ELF` (Ghidra MCP)
- **`CMD_GET_OFTEN_USED_TEAM_LIST`** (`0x0227eb68`, factory `0x02271270` `CommandObjectCmdGetOftenUsedTeamList::CreateObject` @ `0x00b985c8`, `.rodata 0x022f86b4`, `.text 0x01581500`):
  - Resp: `used_team_id_list` (array `uint32` — loop `0x015815dc`), `used_team_id_list_num` (int), `last_used_team_id` (int).
- **`CMD_GET_HEROSTATS`** (`0x0227e1b8`, factory `0x02270ae4` `CommandObjectCmdGetHerostats::CreateObject` @ `0x00b7e0c4`, `.rodata 0x022f4418..0x022f457f`):
  - Resp (13 field): `total_match_num`, `is_current_match_win`, `is_current_match_lose`, `division_match_num`, `division_win_num`, `myclub_division_match_num`, `myclub_division_win_num`, `myclub_division_sim_match_num`, `myclub_division_sim_win_num`, `total_win_num`, `total_lose_num`, `total_goal_num`, `total_lostgoal_num`.
- **`CMD_SET_TRACKRECORD`** (`0x02280360`, cmd-table `0x022829e8` dengan `w2=0xffffffff`):
  - **Fakta:** Tidak memiliki factory entry dan tidak memiliki pool serializer `.rodata`.
  - **Dugaan:** Tidak dikompilasi aktif pada klien PS3 `1.05.02`. Handler forward-compatible tetap disediakan di SQLite (`division_track_records`).

### Implementasi & Verifikasi
- Ditambahkan pada [`division_manager.py`](file:///d:/KerjoanLer/pes2018_server-master/back-end/game/division_manager.py): tabel `division_track_records`, `get_often_used_team_list()`, `get_herostats()`, `set_track_record()`, `get_track_record()`.
- Ditambahkan pada [`ncl_rpc_handlers.py`](file:///d:/KerjoanLer/pes2018_server-master/back-end/core/ncl_rpc_handlers.py): wiring riil `CMD_GET_OFTEN_USED_TEAM_LIST`, `CMD_GET_HEROSTATS` (gabungan Divisions + Quick Match), dan `CMD_SET_TRACKRECORD`.
- Unit test baru: `test_41_online_divisions_often_used_herostats_and_trackrecord` di [`verify_pes2018.py`](file:///d:/KerjoanLer/pes2018_server-master/back-end/tests/verify_pes2018.py).
