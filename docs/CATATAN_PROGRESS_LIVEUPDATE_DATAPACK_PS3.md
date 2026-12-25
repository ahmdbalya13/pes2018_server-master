# Catatan Progress & Bukti Temuan — PES 2018 PS3 Private Server, Live Update & Custom Data Pack

**Tanggal:** 25–26 Desember 2026  
**Workspace:** `pes2018_server-master` (branch `Testing`)  
**Target Platform:** PlayStation 3 (`BLUS31612` Disc / `NPUB31864` Digital PSN, Patch `1.05.02`, Region US `VT088-U1`)  
**Status Unit Test Backend:** **31 / 31 PASS (`OK`)** (`back-end/tests/verify_pes2018.py`)

---

## 1. Ringkasan Status Komponen

| Komponen | Status | Keterangan Singkat |
|---|---|---|
| **Live Update eFootball 2025/2026 (`LIVE00000000`)** | ✅ **Jalan & Terverifikasi di PS3 (`v20261229`)** | `v20261229` sudah di-pull & dijalankan di server Ubuntu (`sudo python3 core/server.py`) dan berhasil diterapkan di PS3. 213 klub (mengecualikan 81 Timnas & `199`/`200` fake), 6.178 delta pemain (5.160 slot-0 baru incl. 5 clone `Player4.bin` + 1.018 lama) dengan stat 1:1 eFootball. Lolos cek integritas `FUN_01685c40` ketat slot-0. |
| **Pure-Python Face Converter PC → PS3** | ✅ **Diperbaiki & Siap Tes** | 4 ketidakcocokan format PS3 terhadap `dt36_ps3.cpk` resmi sudah diperbaiki. Paket tes 6 wajah (`TEST_5_FACES_PS3.cpk`, 20.95 MB) siap diuji di PS3. |
| **Data Pack Mount (`DpFileList.bin` & `PARAM.SFO`)** | 🔄 **Akar Masalah Dikoreksi → Siap Uji PS3** | Meski game yang dijalankan adalah PSN Digital `NPUB31864`, `/EBOOT.ELF` (`0x01e67db8..0x01e67e14`, tabel `0x022bd924`) me-remap ID ke **`BLUS31612`**, sehingga folder Data Pack yang dicari adalah **`/dev_hdd0/game/BLUS31612_DATAPACK/`** (bukan `NPUB31864_DATAPACK`). Terkonfirmasi oleh `BLUS31612LIVE00000000` (`PARAM_LIVEUPDATE.SFO`) dan `BLUS31612EDIT00000000` di PS3. |
| **Apply Live Update ke Edit Data** | ✅ **Sukses & Terverifikasi di PS3 (`v20261229`)** | Perbaikan bug namespace `Player4.bin` slot-4 (Oscar `pid=41232`, São Paulo FC `1255`) dan pengecualian klub fake `199`/`200` di `/EBOOT.ELF` (`0x00fe72a8..0x00fe7354` + `0x00fc4ef0`) berhasil menghilangkan error `0x00e600c0` pada uji PS3. |
| **Team Play 11v11 (`GameRelay` UDP 3479)** | ⏸️ **Dijeda Sementara** | Bug premature start & blind-forward link-control sudah diperbaiki. Sisa blocker: `XWSF143` di fase `DATASYNC` (`rtt_max=16777215`). Menunggu riset lanjutan `EBOOT.ELF`. |

---

## 2. Temuan & Bukti #1 — Live Update eFootball 2025/2026 (`LIVE00000000`)

### A. Sumber Data & Pemetaan
- **Tool:** `back-end/tools/build_efootball_live_update.py`
- **Output:** `back-end/data/livedata/LIVE00000000` (`423,936 B`, MD5 `8c25a956df2eef7b4a75a99817bbbc5a`, versi `20261229`) + `manifest.json`.
  - *(Build sebelumnya: `v20261228` `425,984 B`, MD5 `57bfeae135aece3907dc5da7d9bdf367`, 215 klub, 6.223 delta pemain; `v20261227` `454,656 B`, MD5 `5ee493448d207179283b00c451627485`, 240 klub, 6.830 delta pemain.)*
- **Sumber eFootball:** `decrypted file/database efootball/2cc69818...unpacked.bin` (`17,202,000 B` = `43,005 × 400 B` Little-Endian) + 8 CSV (`players.csv`, `player_assignments.csv`, dll.).
- **Temuan Penting:**
  1. Pada `player_assignments.csv` hasil dump eFootball, kolom `entry_id` dan `player_id` **tertukar** (`entry_id` adalah `player_id` asli, cocok `22,127 / 22,127` atau 100% dengan `players.csv`).
  2. Terdapat **213 klub** yang cocok langsung dengan `Team.bin` PES 2018 PS3 (sebelumnya 240 karena 25 Timnas `1010..1184` ikut terhitung, lalu 215 sebelum mengecualikan 2 klub *fake/editable* `199 PES UNITED` & `200 WE UNITED`).
  3. Pemetaan bitfield `Player.bin` PES 2018 PS3 (`192 B` Big-Endian) diverifikasi terhadap pemain asli (Ronaldo, Messi, Bale): sebelumnya `Speed` dan `Kicking Power` tertukar, sudah diperbaiki menjadi **`speed = bit 192`** dan **`kicking_power = bit 248`** dengan `--boost 0` (stat 1:1 eFootball).
  4. `PlayerAppearance.bin` pada `dt36_ps3.cpk` berukuran `797,400 B` = **`13,290 × 60 byte`** (bukan 72 byte). Pada `v20261227`–`v20261229` dibiarkan stub kosong 1 byte sambil memperbaiki loop template ke 60 byte.
  5. **Format `order_idx` di `PlayerAssignment.bin` (`EBOOT.ELF 0x01e886d0..0x01e886dc`):** instruksi `rlwinm r4, r4, 0xe, 0x1a, 0x1f` mengekstrak **`order_idx = (flags >> 18) & 0x3F`** (bits `23..18`, cocok dengan `dt10_ps3.dat` di mana byte ke-2 selalu kelipatan 4: `0x00, 0x04, 0x08, ..., 0x5c`). Sebelumnya script menulis `((order_idx & 0xFF) << 16)` (kurang geser 2 bit) sehingga 4 pemain berturut-turut bertumpuk ke indeks `0..7` dan mengotori bit flag `17..16` pada **3.931 entri**. Sudah diperbaiki menjadi **`((order_idx & 0x3F) << 18)`**.
  6. **Deteksi 81 Timnas dari `Team.bin` (`stride 1400 B / 0x578`, 476 tim):** sesuai `FUN_0104817c` di `EBOOT.ELF`, **Timnas ditandai oleh `byte +0x17 bit 7 == 1`** (total **81 Timnas**: `tid < 100` ditambah **26 Timnas ber-ID `>= 100`**: `1010..1184` dan `1550` Serbia). Sudah diperbaiki dengan helper `load_national_team_ids()` + proteksi & cek integritas `FUN_01685c40` otomatis di akhir build.
  7. **Namespace slot `Player*.bin` (`EBOOT.ELF 0x00fe72a8..0x00fe7354` + `0x00fc4ef0`) — Root Cause `0x00e600c0` pada User Baru:** setiap file `Player*.bin` memberi namespace runtime `player_id = (slot << 28) | (raw_pid & 0x0fffffff)`. `Player.bin` & `LIVE00000000/Player.bin` ada di **slot 0 (`0x0000xxxx`)**, sedangkan `Player4.bin` (AFC CL, 936 pemain) ada di **slot 4 (`0x4000xxxx`)** dan **tidak di-dedup** terhadap `LIVE00000000` (`0x00fe72bc: cmpwi r29, 0; bne 0x00fe7330`). Sebelumnya script menggabungkan `Player4.bin` ke `p18_existing_pids`, sehingga **Oscar (`pid = 41232`)** yang hanya ada di `Player4.bin` (`0x4000a110`) dan tidak ada di `ef_base_recs` **tidak ditulis ke `LIVE00000000/Player.bin`**, tetapi tetap dimasukkan sebagai **`0x0000a110`** di skuad **São Paulo FC (`tid = 1255`)**! Sudah diperbaiki di `v20261229`: `slot 0` dipisah ketat dari `Player1..6.bin`; **5 pemain** khusus `Player4.bin` (`[41232, 46373, 115558, 115659, 115662]`) di-clone ke `slot 0` sambil mempertahankan wajah/komentari/skills asli PES 2018; dan klub *fake/editable* (`w14 & 0x0100`, seperti `199 PES UNITED` & `200 WE UNITED`) dikecualikan lewat `load_fake_team_ids()`.

### B. Penyebab `"current live update cannot be applied in this edit data"` (Hasil Reverse Engineering `EBOOT.ELF`)

> **Koreksi atas catatan sebelumnya:** Hipotesis lama bahwa error ini disebabkan oleh `TeamWeekly.bin` 1 byte kosong **terbantahkan** oleh disassembly `/EBOOT.ELF` di Ghidra.

#### 1. Fakta Terverifikasi dari `/EBOOT.ELF` (Ghidra)
- **`TeamWeekly.bin` kosong dilewati bersih oleh engine:**
  - Tabel 14 file LiveData berada di `0x0262025c..0x02620290` (`TeamWeekly.bin` indeks `11` di `0x02620288`, `TeamWeeklyDiffList.bin` indeks `12` di `0x0262028c`), dimuat `LiveDataSetFlow` (`0x01846ea4..0x01847238`) ke buffer `PesDb+0x40`.
  - Parser `TeamWeekly.bin` (`0x00fee4a0..0x00fee4c4`) dan `TeamWeeklyDiffList.bin` (`0x00fee558..0x00fee574`) langsung melompat keluar bila 0 record (`cmpwi r7, 0; beq 0x00fee558` dan `cmpwi r3, 0; beq 0x00fee9bc`).
  - **Konfirmasi stub `1 B` (`0x00`) aman (`0x01ba8538` + `0x021a4198..0x021a4290`):** ke-12 file stub `1 B` (`0x00`) termasuk `TeamWeekly.bin` dan `Tactics.bin` menghasilkan record count `0` (`file_size // record_size`) dan loop copy/parse-nya langsung dilewati bersih (`cmpwi r31, 0; beq`). Hipotesis stub 1 byte resmi tereliminasi.
  - `Edit/DataManagement/EditLiveUpdatePermit` (`0x008b1f58..0x008b2024`, dialog `0x00e600c8`) bukan validator `TeamWeekly.bin`; fungsinya hanya layar izin yang menyetel flag `0x0279d004 = 1`.
- **Alur asli *Apply Live Update ke `EDIT00000000`* (`ProcessEditLiveUpdateLogin`, `0x00ed8828..0x00ed8d70`):**
  1. State `0` (`0x00ed8964..0x00ed8984`): memuat LiveData via `ProcessEditLiveUpdate_LiveDataSetFlow` (`0x018455ec`).
  2. State `3` (`0x00ed8a64..0x00ed8a84`): memanggil `0x0167794c(EditMgr, flags)` dengan `flags = (*(0x0279d004) | 4) & ~2` (Club ON, Live Update ON, **National Team dipaksa OFF**), yang menjalankan `EditManagerDPThread` (`0x0167b408` → **`FUN_0167895c`**). Thread ini menyalin `EDIT00000000`, menerapkan perubahan `Player`/`Team`/`Squad`/`Tactics` dari `PesDb` (filter tim `0x016785b8`, dedup lintas-tim `0x01678614`, copy squad `0x016782d8` / `0x01659f30`, fixup `0x016943f0` → `FUN_01692b28`), lalu menimpa `EDIT00000000` di RAM.
  3. State `6` (`0x00ed8b0c..0x00ed8b58`): memanggil validator integritas **`FUN_01685c40()`** terhadap **hasil penggabungan 3 sumber di PS3**: `EDIT00000000` (`/dev_hdd0/home/<user>/savedata/`) + base `dt10` / Data Pack / CPK patch (`/dev_hdd0/game/<TITLE_ID>_DATAPACK/USRDIR/`) + `LIVE00000000`. Jika mengembalikan `0` → memunculkan dialog error **`0x00e600c0`** (`"The current live update cannot be applied to the edit data."`) dan membatalkan save. Jika `!= 0` → menulis versi Live Update ke `edit_data + 0x35b24`, menyimpan `editSaveData` (`0x0167f270`), lalu memunculkan dialog sukses `0x00e600c7` (`0x00ed8d14`).
- **5 syarat mutlak di `FUN_01685c40` (salah satu gagal → `return 0` → `0x00e600c0`):**
  1. **Teams (`0x1e0` B/rec):** semua Team ID di `EDIT00000000` harus ada di `PesDb` & unik.
  2. **Coaches (`0x58` B/rec):** semua Coach ID harus ada di `PesDb` (kecuali created coach) & unik.
  3. **Players (`0xbc` B/rec):** semua Player ID di `EDIT00000000` harus ada di `PesDb` (kecuali created player bit 10 / `pid >= 0x1000a0`) & tidak boleh duplikat.
  4. **Team → Coach FK:** coach tiap tim harus valid & tidak ganda antar tim.
  5. **Squads / `PlayerAssignment` (`0xa4` B/rec):** setiap skuad non-kosong wajib punya **`>= 16` (`0x10`) pemain**, semua `player_id` harus valid di tabel pemain `EDIT00000000`, serta tidak boleh muncul di `> 1` klub atau `> 1` timnas (klasifikasi via `FUN_0104817c`).
- **Hard cap `EditData` = `21.000` pemain (`0x0167b408` loop `21000`; `0x00ee2464..0x00ee2474`):**
  - Saat `count >= 20.999`, fungsi insert pemain `0x00ee2300` diam-diam mengembalikan `0`, sementara `FUN_0167895c` (`0x01678b60`) **tidak memeriksa return value-nya**. Jika pemain baru gagal masuk tabel tetapi tetap tertulis di skuad klub → gagal di `FUN_01685c40` Loop 5 → error `0x00e600c0`.

- **Namespace slot `Player*.bin` (`0x00fe72a8..0x00fe7354` + `0x00fc4ef0`):**
  - Runtime `player_id` diberi prefix slot di 4 bit teratas: `(slot << 28) | (raw_pid & 0x0fffffff)`.
  - `Player4.bin` (`slot = 4`, AFC CL) memiliki ID `0x4000xxxx` dan **tidak di-dedup** terhadap `LIVE00000000/Player.bin` (`slot = 0`, `0x00fe72bc: cmpwi r29, 0; bne 0x00fe7330`).
  - Akibatnya, satu *phantom player* (`0x0000a110` / Oscar `41232` di São Paulo FC `1255`) sudah cukup membuat `FUN_01685c40` Loop 5 (`count < 3`) langsung gagal dan memunculkan `0x00e600c0`, **bahkan pada User PS3 baru (kosong) tanpa `dt80`**.

#### 2. Bug Nyata di `LIVE00000000` yang Sudah Diperbaiki (`v20261228` → `v20261229`)
1. **`order_idx` salah bit-shift (`<< 16` vs `<< 18`, `EBOOT.ELF 0x01e886d4`):** 3.931 entri terdampak di `v20261227`. Diperbaiki di `v20261228+` → 0 tabrakan & bits `17..16` bersih `0`.
2. **25 Timnas ber-ID `>= 100` (`1010..1184`) ikut ditimpa sebagai klub:** diubah menjadi 26 pemain (melanggar batas 23 pemain Timnas di `0x016785a0`) dan pemainnya tercabut dari klub asal. Diperbaiki di `v20261228+` → seluruh 81 Timnas (`byte +0x17 bit 7 == 1`) utuh 100% sesuai `dt10_ps3.dat` (`<= 23` pemain).
3. **Bug namespace `Player4.bin` slot-4 (Oscar `pid = 41232`, São Paulo FC `1255`) — diperbaiki di `v20261229`:** `p18_existing_pids` kini hanya berisi `slot 0` (`Player.bin`, `12,354` pemain). 5 pemain khusus `Player4.bin` (`[41232, 46373, 115558, 115659, 115662]`) di-clone ke `slot 0` pada `LIVE00000000/Player.bin`, dan validator build kini ketat **slot-0 ONLY**.
4. **Klub *fake/editable* `199 PES UNITED` & `200 WE UNITED` (`w14 & 0x0100`) — diperbaiki di `v20261229`:** dikecualikan dari `--all-clubs` via `load_fake_team_ids()` agar tidak bentrok dengan filter `0x016785b8`.
- **Isi `LIVE00000000` `v20261229` saat ini:**
  - `Player.bin` (delta, slot 0): `6,178` record (`1,186,176 B / 1,843,200 B max`) — `5,160` pemain slot-0 baru (termasuk 5 clone `Player4.bin`) + `1,018` pemain lama ter-update
  - `PlayerAssignment.bin`: `12,743` entri (`203,888 B / 307,200 B max`)
  - Total pemain `PesDb` gabungan: **`17,514` slot-0 + `936` slot-4 = `18,450 / 20,999`** (sisa ruang **`2,549` slot** di `EDIT00000000`)
  - `common/etc/version/version_wu.bin`: `16 B` (`"20261229"`)
  - 12 file lain (`TeamWeekly.bin`, `TeamWeeklyDiffList.bin`, `Tactics.bin`, `TacticsFormation.bin`, dll.): stub `1 B` (`0x00`)

#### 3. Hasil Isolasi & Verifikasi Sukses di PS3
- **Fakta isolasi (25 Des 2026):**
  - `dt80` **tidak ada** di PS3 (`back-end/cpk/DpFileList.bin` adalah milik teman).
  - Tes `v20261228` di **User PS3 baru (kosong)** yang belum pernah menyentuh Live Update **tetap gagal** dengan `"The current live update cannot be applied to the edit data."` (`0x00e600c0`) → membuktikan bug berasal dari `LIVE00000000`, dan langsung mengarah ke penemuan bug *phantom player* Oscar (`41232`).
- **Fakta verifikasi sukses (26 Des 2026):**
  - Build `v20261229` (`LIVE00000000` `423,936 B`, MD5 `8c25a956df2eef7b4a75a99817bbbc5a`, SHA256 `e30784305f1fa563709f9358c72c11e374c4183270c98527c847a4b7562b8a40`) di-push ke GitHub, di-pull ke server Ubuntu, dan server dijalankan ulang (`sudo python3 core/server.py`).
  - **Apply Live Update di PS3 SUKSES 100%** — error `0x00e600c0` tidak lagi muncul.
- **Fakta observasi lanjutan setelah Live Update sukses:**
  - Wajah pemain baru tetap *generic*, dan wajah Mbappé (`110718`) masih memakai aset lama PES 2018.
  - Di XMB *Game Data Utility*, hanya muncul `PRO EVOLUTION SOCCER 2018 Live Update` (belum ada `Data Pack`) walau folder `NPUB31864_DATAPACK` sudah terpasang di PS3.
  - Observasi ini langsung mengarah pada temuan koreksi mekanisme *mount* Data Pack (`NPUB31864` → `BLUS31612`) di Bagian 3.

---

## 3. Temuan & Bukti #2 — Mekanisme Mount Data Pack PS3 (`EBOOT.ELF`)

Semua perilaku diverifikasi langsung dengan membongkar `decrypted file/EBOOT.ELF` (`BLUS31612 v1.05.02`, PPC64 Big-Endian):

### A. Penamaan Folder & Validasi `PARAM.SFO` (`SystemDataPackManager.cpp`)
- **Alamat `0xfafd10..0xfafd48`:**
  ```asm
  00fafd10: addic r29, r3, -0x28d8  ; 0x22bd728 "%s_DATAPACK"
  00fafd14: bl    0xfb1014          ; ambil TITLE_ID game yang sedang berjalan
  00fafd28: bl    0x1ade990         ; snprintf(dirName, 0x100, "%s_DATAPACK", title_id)
  00fafd30: li    r3, 3             ; CELL_GAMEDATA_ATTR_NORMAL
  00fafd48: bl    0x21e6ea8         ; cellGameDataCheck(3, dirName, &size)
  ```
- **Alamat `0xfafe00..0xfafe54` (`cellGameCreateGameData`):**
  - `TITLE`: `"PRO EVOLUTION SOCCER 2018 Data Pack"`
  - `TITLE_ID`: 9 karakter ID game utama (setelah remap di bawah: **`BLUS31612`**)
  - `VERSION`: `"00.00"`
  - `CATEGORY`: **`"GD"`** (Game Data)
- **Fakta Remap `TITLE_ID` di `/EBOOT.ELF` (`0x01e67db8..0x01e67e14` & tabel `0x022bd924`):**
  - Terdapat tabel remap **9 entri × 16 byte** di `0x022bd924`. Entri pada **`0x022bd984`** berisi:
    - `[0]` = `"NPUB31864"` (`0x022bd8f8`) — ID PSN Digital yang di-boot
    - `[1]` = `"BLUS31612"` (`0x022bd888`) — ID target hasil remap
    - `[2]` = `"BLUS31598"` (`0x022bd898`)
  - Saat inisialisasi (`0x01e67db8..0x01e67e14`), game menyalin ID boot asli (`NPUB31864`) ke `r28+0x0e` (dikembalikan oleh `0x00fb1038`), lalu mencocokkan tabel `0x022bd924` dan **menimpa `r28+0x04` (dikembalikan oleh `0x00fb1014`) menjadi `"BLUS31612"`** (`0x01e67e0c`).
  - Karena `SystemDataPackManager` (`0x00fafd10..0x00fafd48`, `"%s_DATAPACK"`) memanggil **`0x00fb1014`**, maka **bahkan saat boot PSN Digital `NPUB31864`**, `cellGameDataCheck(3, dirName, &size)` mencari **`/dev_hdd0/game/BLUS31612_DATAPACK/`**, bukan `NPUB31864_DATAPACK`.

### B. Bukti Penyebab Data Pack Sebelumnya Tidak Pernah Ter-Mount di PS3 (Koreksi)

> **Koreksi atas kesimpulan sebelumnya:** Kesimpulan lama bahwa PSN Digital `NPUB31864` membutuhkan `/dev_hdd0/game/NPUB31864_DATAPACK/` **keliru dan terbantahkan** oleh `/EBOOT.ELF` `0x01e67db8..0x01e67e14` serta bukti langsung dari HDD PS3.

- **Fakta struktur HDD PS3:**
  - `/dev_hdd0/game/` hanya berisi `NPUB31864`, `BLUS31612LIVE00000000`, dan `NPUB31864_DATAPACK` (diabaikan game).
  - `/dev_hdd0/home/<user>/savedata/` berisi `BLUS31612EDIT00000000` (`DATA` = `5,203,168 B` / `0x4f64e0`, terenkripsi PFD).
- **Fakta hasil parse `back-end/cpk/PARAM_LIVEUPDATE.SFO` (`2,720 B`, salinan dari `BLUS31612LIVE00000000/PARAM.SFO` buatan PS3 sendiri):**
  ```text
  CATEGORY            = 'GD'
  TITLE               = 'PRO EVOLUTION SOCCER 2018 Live Update' (+ TITLE_00..19)
  TITLE_ID            = 'BLUS31612'   <-- membuktikan game yang boot NPUB31864 pun memakai ID 'BLUS31612'
  VERSION             = '01.00'
  (tanpa key ATTRIBUTE maupun PARENTAL_LEVEL)
  ```
- **Fakta hasil parse `cpk/PARAM.SFO` lama (`1,092 B`):**
  ```text
  CATEGORY            = 'HG'          <-- HDD Game (bukan 'GD' Game Data)
  TITLE_ID            = 'NPUB31864'
  BOOTABLE            = 1
  APP_VER             = '01.08'
  ```
- **Dampak:**
  1. Walau game di-boot sebagai `NPUB31864`, engine me-remap ID ke `BLUS31612` (`0x01e67e0c`) dan mencari **`/dev_hdd0/game/BLUS31612_DATAPACK/`**, sehingga `NPUB31864_DATAPACK` tidak pernah dibaca.
  2. `cellGameDataCheck` juga menolak folder Data Pack bila `PARAM.SFO`-nya ber-`CATEGORY = 'HG'`, bukan `'GD'`.
- **Struktur folder PS3 yang benar (Terkoreksi):**
  - `/dev_hdd0/game/NPUB31864/PARAM.SFO` — **wajib** tetap file asli `1,092 B` (`CATEGORY = 'HG'`, `TITLE_ID = 'NPUB31864'`).
  - `/dev_hdd0/game/BLUS31612_DATAPACK/PARAM.SFO` — pakai `back-end/cpk/PARAM_SFO_BLUS31612_DATAPACK/PARAM.SFO` (`340 B`, `CATEGORY = 'GD'`, `TITLE_ID = 'BLUS31612'`, `VERSION = '00.00'`).
  - `/dev_hdd0/game/BLUS31612_DATAPACK/USRDIR/` — berisi `DpFileList.bin` (`3,088 B`, milik teman) + `TEST_5_FACES_PS3.cpk` (`20.95 MB`).
- **Catatan XMB & dugaan cadangan:**
  - *Fakta:* folder yang disalin manual lewat FTP/MultiMAN sering tidak tampil di daftar XMB *Game Data Utility* karena cache database `mms`, tetapi `cellGameDataCheck` membaca langsung ke HDD.
  - *Dugaan cadangan:* jika `BLUS31612_DATAPACK` tetap gagal ter-mount dengan `PARAM.SFO` `340 B`, buat `PARAM.SFO` baru yang meniru struktur `PARAM_LIVEUPDATE.SFO` persis (`CATEGORY = 'GD'`, `TITLE` + `TITLE_00..19`, `TITLE_ID = 'BLUS31612'`, `VERSION = '00.00'`, tanpa `ATTRIBUTE` / `PARENTAL_LEVEL`).

### C. Parser `DpFileList.bin` (`0xf98a64..0xf98d54` & `0xf9c050..0xf9c418`)
- `0xf98c44`: `cmplwi r5, 0xc08` → `DpFileList.bin` **wajib >= 3,080 byte** (8 byte header + 64 slot × 48 byte). File 64 byte dari generator PC langsung diabaikan PS3.
- `0xf98cac`: `lwz r3, 0x34(r30); cmpwi r3, 0` → setiap slot aktif wajib memiliki `slot + 0x2c != 0` (`1`).
- `0xf98ce4..0xf98ce8`: `lwz r5, 0xc(r30); cmplw r6, r5` → `slot + 0x04` (required DLC version) harus `<=` versi DLC aktif (`0` selalu lolos).
- `0xf9c3c8..0xf9c408`: memanggil `0x10d6f90` (CriFs Mount) untuk setiap slot valid.
- File `cpk/DpFileList.bin` (`3,088 B`, milik teman, count `1`, slot 0 = `TEST_5_FACES_PS3.cpk`, flag `+0x34 = 1`) sudah 100% sesuai.

---

## 4. Temuan & Bukti #3 — Loader Wajah 3D PS3 & Perbaikan Format Konverter

### A. Bukti dari `EBOOT.ELF` (`0x16c43c8..0x16c4460`, `0x16dc3a4..0x16dc3c0`, `0x16c43b4`)
```asm
016c43c8: bl    0xfc4ee8          ; ambil player_id
016c43f4: addic r5, r5, 0x108     ; 0x2230108 "%d"
016c4404: bl    0x1c8551c         ; sprintf(buf, "%d", player_id)
016c4418: lwz   r4, -0x59dc(r4)   ; "cpk_dat/common/character0/model/character/face/real/"
016c4444: addic r4, r4, -0x3eb4   ; ".cpk"
016c4460: bl    0xf9a2f4          ; cek keberadaan file di CriFs VFS
```
- **Fakta alur pemanggil (`0x016dc3a4..0x016dc3c0` & guard `0x016c43b4`):** engine memanggil `0x016352a0(PlayerAppearance)` lebih dulu (cek wajah *edited/custom*); jika mengembalikan `0`, barulah memanggil `0x016c4390(pid, 0)` (`HasRealFace`), yang menolak `(pid & 0x40000) != 0` (`0x016c43b4`) lalu mengecek file `cpk_dat/common/character0/model/character/face/real/<pid>.cpk` melalui `0x00f9a2f4`.
- **Kesimpulan Mutlak:** PES 2018 PS3 **tidak memerlukan** flag khusus di `PlayerAppearance.bin` untuk memuat wajah real — selama file `<ID>.cpk` ada di CPK yang ter-mount (dan `pid & 0x40000 == 0`).
- **Fakta hasil uji `v20261229` di PS3:** Mbappé (`110718`) masih memakai wajah lama PES 2018 dan 5 pemain baru masih *generic* karena `TEST_5_FACES_PS3.cpk` sebelumnya ditaruh di `/dev_hdd0/game/NPUB31864_DATAPACK/` yang diabaikan oleh game (seharusnya `BLUS31612_DATAPACK`).
- **Dugaan cadangan:** jika setelah dipindah ke `BLUS31612_DATAPACK` wajah Mbappé (`110718`) tampil baru namun 5 pemain baru tetap *generic*, periksa kebutuhan flag wajah real (`--real-face-ids` / `PlayerAppearance`).

### B. Perbandingan Byte-per-Byte: Official `dt36_ps3.cpk/7511.cpk` (Messi) vs Konverter Kita

| Aspek | Official `dt36_ps3.cpk / 7511.cpk` | Versi Sebelumnya (Gagal) | Versi Baru (Sudah Diperbaiki) |
|---|---|---|---|
| **Struktur Outer & Inner CPK** | `TocOffset=2048`, `ContentOffset=4096`, `Sorted=1`, `Revision=2`, `Tvers='CPKMC2.42.00, DLL3.12.00'` | `ContentOffset=2048`, `TocOffset=akhir`, `Sorted=0`, `Revision=14` | ✅ **Identik 100%** (`toc_first=True, sorted_toc=True`) |
| **Header WESYS Aset 3D** | `02 10 01 57 45 53 59 53` (`0x01`) | `02 10 81 57 45 53 59 53` (`0x81`) | ✅ **Identik 100%** (`0x01`) |
| **`face.xml` `<dif>` (`FACE` 960B)** | Big-Endian (`FACE \x00\x00\x00\x05 ...`) | Little-Endian PC (`FACE \x05\x00\x00\x00 ...`) | ✅ **Di-swap ke Big-Endian (`ver_be=5`)** |
| **`MODEL` header `+0x08..+0x17`** | `00000010 00000013 30000000 00000002` | `00000010 00000013 30000000 00000000` | ✅ **Identik 100%** (`unk14=0x00000002`) |

### C. Paket Tes Terbaru (`cpk/TEST_5_FACES_PS3.cpk`, `21,966,848 B` / `20.95 MB`)
Berisi 6 wajah nested `<ID>.cpk` yang sudah diverifikasi byte-per-byte:
- `110718.cpk` — **Kylian Mbappé** *(kontrol: ada di database bawaan PES 2018, bisa langsung dicek di Menu Edit → Players → PSG tanpa Live Update)*
- `162114.cpk` — **Lamine Yamal** *(Exhibition Match, Live Update ON)*
- `165696.cpk` — **Pau Cubarsí** *(Exhibition Match, Live Update ON)*
- `132933.cpk` — **Jude Bellingham** *(Exhibition Match, Live Update ON)*
- `133543.cpk` — **Erling Haaland** *(Exhibition Match, Live Update ON)*
- `127544.cpk` — **Bukayo Saka** *(Exhibition Match, Live Update ON)*

---

## 5. Temuan & Bukti #4 — Audit Sumber Aset & Facepack

| Sumber | Status | Temuan |
|---|---|---|
| `cpk/FACEPACK BERBAGI TUTORIAL.cpk` (27.5 GB) | ✅ **Dipakai** | Format PES 2017 PC (`MODEL` v0x13 LE). Dari 6.083 wajah, **2.739 wajah cocok** dengan database eFootball 2025/2026 (1.971 pemain baru + 769 pemain lama) dan sudah diekstrak ke `cpk/faces_cat1_cat2/` (12.46 GB). |
| `01_smkdb_fa1/` | ❌ **Ditolak** | Format PES 2021 PC (`#Win`/`#windx11`, Fox Engine generasi lebih baru), tidak kompatibel dengan PS3 tanpa konversi manual di Blender. |
| `King Patch Extracted/` & `BitBox (BLUS31612)` | ❌ **Ditolak** | Terkunci CPK Locker (tidak akan dibypass). Proyek difokuskan 100% ke aset terbuka milik sendiri. |

---

## 6. Temuan & Bukti #5 — Masalah Jaringan (`FDDN540`) & Team Play 11v11

- **Error `CODE:FDDN540` (IndiHome):** Terjadi karena sebagian router/ISP melakukan *Transparent DNS Proxy* / memblokir DNS kustom port 53 (terbukti berhasil saat ganti ke hotspot HP). Solusi permanen jangka panjang: custom `EBOOT.BIN` yang mengarahkan hostname langsung ke subdomain server sendiri tanpa bergantung pada DNS manual.
- **Team Play 11v11:**
  - *Sudah diperbaiki:* `CMD_JOIN_ROOM_NTL` tidak lagi mendorong `CMD_WATCH_DECIDE_GAMEENV` prematur (sehingga match tidak langsung mulai saat pemain ke-2 masuk), dan UDP `3479` tidak lagi me-forward frame link-control terenkripsi per-klien secara buta.
  - *Sisa blocker (dijeda):* `CMD_SEND_GAME_RESULT` melaporkan `error_code="XWSF143"`, `game_phase="DATASYNC"`, `rtt_max=16777215` — membutuhkan analisis lanjutan protokol `GameRelay` UDP 3479 di `EBOOT.ELF`.

---

## 7. Langkah Selanjutnya (Next Steps)

1. **Verifikasi 6 Wajah Tes di PS3 (`BLUS31612_DATAPACK`):**
   - Pastikan `/dev_hdd0/game/NPUB31864/PARAM.SFO` tetap memakai file asli (`1,092 B`, `CATEGORY=HG`, `TITLE_ID=NPUB31864`).
   - Hapus/abaikan `/dev_hdd0/game/NPUB31864_DATAPACK/`, lalu pasang **`/dev_hdd0/game/BLUS31612_DATAPACK/`** berisi `PARAM.SFO` dari `back-end/cpk/PARAM_SFO_BLUS31612_DATAPACK/PARAM.SFO` (`340 B`, `CATEGORY=GD`, `TITLE_ID=BLUS31612`) dan `USRDIR/` berisi `DpFileList.bin` (`3,088 B`, milik teman) + `TEST_5_FACES_PS3.cpk` (`20.95 MB`).
   - Tes **Mbappé (`110718`)** di Menu Edit (PSG) dan **Lamine Yamal** di Exhibition Match (Live Update ON).
   - *Fallback bila `PARAM.SFO` `340 B` masih tidak ter-mount:* buat `PARAM.SFO` baru untuk `BLUS31612_DATAPACK` yang meniru struktur `PARAM_LIVEUPDATE.SFO` persis (`CATEGORY='GD'`, `TITLE` + `TITLE_00..19`, `TITLE_ID='BLUS31612'`, `VERSION='00.00'`, tanpa `ATTRIBUTE`/`PARENTAL_LEVEL`).
   - *Bila Mbappé tampil benar namun 5 pemain baru tetap generic:* uji kebutuhan flag wajah real (`--real-face-ids` / `PlayerAppearance`).
2. **Batch-Convert 2.739 Wajah (`FACES_2026_PS3.cpk`):**
   - Setelah 6 wajah tes terbukti tampil mulus di PS3, tambahkan auto-resize `.dds` ke maksimal `512×512` (menghindari OOM di RAM PS3 256 MB) lalu konversi massal seluruh `cpk/faces_cat1_cat2/`.
3. **Custom Graphic Data Pack (Nama Klub, Logo, Jersey):**
   - Bangun `Team.bin` + CPK logo/jersey terbuka untuk menyelaraskan nama klub dengan eFootball 2025/2026.
4. **Apply Live Update `v20261229` (Fix Oscar `41232` / `Player4.bin` Slot-4) — ✅ SELESAI & TERVERIFIKASI DI PS3 (`v20261229`):**
   - `LIVE00000000` `v20261229` (`423,936 B`, MD5 `8c25a956df2eef7b4a75a99817bbbc5a`, SHA256 `e30784305f1fa563709f9358c72c11e374c4183270c98527c847a4b7562b8a40`) sudah di-pull ke server Ubuntu, dijalankan (`sudo python3 core/server.py`), dan **berhasil diterapkan di PS3 tanpa error `0x00e600c0`**.
5. **Opsional:**
   - Custom `EBOOT.BIN` (anti-IndiHome `FDDN540`) & lanjutan riset Team Play 11v11 (`XWSF143`).
