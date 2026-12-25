# Catatan Progress & Bukti Temuan — PES 2018 PS3 Private Server, Live Update & Custom Data Pack

**Tanggal:** 25 Desember 2026  
**Workspace:** `pes2018_server-master` (branch `Testing`)  
**Target Platform:** PlayStation 3 (`BLUS31612` Disc / `NPUB31864` Digital PSN, Patch `1.05.02`, Region US `VT088-U1`)  
**Status Unit Test Backend:** **31 / 31 PASS (`OK`)** (`back-end/tests/verify_pes2018.py`)

---

## 1. Ringkasan Status Komponen

| Komponen | Status | Keterangan Singkat |
|---|---|---|
| **Live Update eFootball 2025/2026 (`LIVE00000000`)** | ✅ **Jalan di PS3** | `v20261227`, 240 klub, 6.830 pemain (5.744 baru + 1.086 lama) dengan stat 1:1 eFootball. Terverifikasi penuh di Exhibition Match + pergantian pemain. |
| **Pure-Python Face Converter PC → PS3** | ✅ **Diperbaiki & Siap Tes** | 4 ketidakcocokan format PS3 terhadap `dt36_ps3.cpk` resmi sudah diperbaiki. Paket tes 6 wajah (`TEST_5_FACES_PS3.cpk`, 20.95 MB) siap diuji di PS3. |
| **Data Pack Mount (`DpFileList.bin` & `PARAM.SFO`)** | 🔄 **Sedang Verifikasi PS3** | Akar masalah teridentifikasi: game di PS3 adalah versi PSN `NPUB31864` dan `PARAM.SFO` Data Pack sebelumnya masih `CATEGORY=HG`. Sudah dibuatkan `PARAM.SFO` `CATEGORY=GD` terpisah. |
| **Apply Live Update ke Edit Data** | ⏸️ **Ditunda Sementara** | Muncul `"current live update cannot be applied in this edit data"` karena `TeamWeekly.bin` di `LIVE00000000` masih 1 byte kosong. Tidak menghalangi Exhibition Match (Live Update ON). |
| **Team Play 11v11 (`GameRelay` UDP 3479)** | ⏸️ **Dijeda Sementara** | Bug premature start & blind-forward link-control sudah diperbaiki. Sisa blocker: `XWSF143` di fase `DATASYNC` (`rtt_max=16777215`). Menunggu riset lanjutan `EBOOT.ELF`. |

---

## 2. Temuan & Bukti #1 — Live Update eFootball 2025/2026 (`LIVE00000000`)

### A. Sumber Data & Pemetaan
- **Tool:** `back-end/tools/build_efootball_live_update.py`
- **Output:** `back-end/data/livedata/LIVE00000000` (`454,656 B`, MD5 `5ee493448d207179283b00c451627485`, versi `20261227`) + `manifest.json`.
- **Sumber eFootball:** `decrypted file/database efootball/2cc69818...unpacked.bin` (`17,202,000 B` = `43,005 × 400 B` Little-Endian) + 8 CSV (`players.csv`, `player_assignments.csv`, dll.).
- **Temuan Penting:**
  1. Pada `player_assignments.csv` hasil dump eFootball, kolom `entry_id` dan `player_id` **tertukar** (`entry_id` adalah `player_id` asli, cocok `22,127 / 22,127` atau 100% dengan `players.csv`).
  2. Terdapat **240 klub** yang cocok langsung dengan `Team.bin` PES 2018 PS3 (`tid >= 100`).
  3. Pemetaan bitfield `Player.bin` PES 2018 PS3 (`192 B` Big-Endian) diverifikasi terhadap pemain asli (Ronaldo, Messi, Bale): sebelumnya `Speed` dan `Kicking Power` tertukar, sudah diperbaiki menjadi **`speed = bit 192`** dan **`kicking_power = bit 248`** dengan `--boost 0` (stat 1:1 eFootball).
  4. `PlayerAppearance.bin` pada `dt36_ps3.cpk` berukuran `797,400 B` = **`13,290 × 60 byte`** (bukan 72 byte). Karena sebelumnya sempat memakai stride 72 byte di `v20261226`, pada `v20261227` dikembalikan kosong 1 byte sambil memperbaiki loop template ke 60 byte.

### B. Penyebab `"current live update cannot be applied in this edit data"`
- Isi `LIVE00000000` saat ini:
  - `Player.bin`: `1,311,360 B` (terisi penuh)
  - `PlayerAssignment.bin`: `205,072 B` (terisi penuh)
  - `common/etc/version/version_wu.bin`: `16 B` (`"20261227"`)
  - `TeamWeekly.bin`, `TeamWeeklyDiffList.bin`, `Tactics.bin`, `TacticsFormation.bin`: masing-masing masih `1 B` (`0x00`)
- Untuk **Exhibition Match (Live Update ON)**, game memuat langsung `Player.bin` & `PlayerAssignment.bin` dari `LIVE00000000` sehingga berjalan normal hingga full-time.
- Untuk **Extras → Apply Live Update ke `EDIT00000000`**, `EBOOT.ELF` (`Edit/DataManagement/EditLiveUpdatePermit`) melakukan validasi tambahan terhadap paket Live Update / `TeamWeekly.bin`.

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
  - `TITLE_ID`: 9 karakter ID game utama (`BLUS31612` atau `NPUB31864`)
  - `VERSION`: `"00.00"`
  - `CATEGORY`: **`"GD"`** (Game Data)

### B. Bukti Penyebab Data Pack Sebelumnya Tidak Pernah Ter-Mount di PS3
Hasil parse `cpk/PARAM.SFO` yang sebelumnya dipasang di PS3 (`1,092 B`):
```text
CATEGORY            = 'HG'          <-- SALAH! Ini HDD Game, bukan 'GD' (Game Data)
TITLE_ID            = 'NPUB31864'   <-- Membuktikan game di PS3 adalah versi Digital PSN (NPUB31864), bukan BLUS31612
BOOTABLE            = 1
APP_VER             = '01.08'
```
**Dampak:**
1. `EBOOT.ELF` versi `NPUB31864` mencari folder **`/dev_hdd0/game/NPUB31864_DATAPACK/`**, bukan `BLUS31612_DATAPACK/`.
2. `cellGameDataCheck` menolak folder dengan `PARAM.SFO` ber-`CATEGORY = 'HG'`, sehingga `DpFileList.bin` dan `TEST_5_FACES_PS3.cpk` sama sekali tidak pernah dibaca.
3. **Perbaikan:** Dibuatkan `PARAM.SFO` valid (`340 B`, `CATEGORY = 'GD'`, `VERSION = '00.00'`) untuk kedua versi:
   - `cpk/PARAM_SFO_BLUS31612_DATAPACK/PARAM.SFO`
   - `cpk/PARAM_SFO_NPUB31864_DATAPACK/PARAM.SFO`
   - *Catatan keamanan:* Folder game utama `/dev_hdd0/game/NPUB31864/PARAM.SFO` **wajib** tetap memakai file asli `1,092 B` (`CATEGORY = 'HG'`), sedangkan `PARAM.SFO` `340 B` (`CATEGORY = 'GD'`) ditaruh di folder terpisah `/dev_hdd0/game/NPUB31864_DATAPACK/PARAM.SFO`.

### C. Parser `DpFileList.bin` (`0xf98a64..0xf98d54` & `0xf9c050..0xf9c418`)
- `0xf98c44`: `cmplwi r5, 0xc08` → `DpFileList.bin` **wajib >= 3,080 byte** (8 byte header + 64 slot × 48 byte). File 64 byte dari generator PC langsung diabaikan PS3.
- `0xf98cac`: `lwz r3, 0x34(r30); cmpwi r3, 0` → setiap slot aktif wajib memiliki `slot + 0x2c != 0` (`1`).
- `0xf98ce4..0xf98ce8`: `lwz r5, 0xc(r30); cmplw r6, r5` → `slot + 0x04` (required DLC version) harus `<=` versi DLC aktif (`0` selalu lolos).
- `0xf9c3c8..0xf9c408`: memanggil `0x10d6f90` (CriFs Mount) untuk setiap slot valid.
- File `cpk/DpFileList.bin` (`3,088 B`, count `1`, slot 0 = `TEST_5_FACES_PS3.cpk`, flag `+0x34 = 1`) sudah 100% sesuai.

---

## 4. Temuan & Bukti #3 — Loader Wajah 3D PS3 & Perbaikan Format Konverter

### A. Bukti dari `EBOOT.ELF` (`0x16c43c8..0x16c4460`)
```asm
016c43c8: bl    0xfc4ee8          ; ambil player_id
016c43f4: addic r5, r5, 0x108     ; 0x2230108 "%d"
016c4404: bl    0x1c8551c         ; sprintf(buf, "%d", player_id)
016c4418: lwz   r4, -0x59dc(r4)   ; "cpk_dat/common/character0/model/character/face/real/"
016c4444: addic r4, r4, -0x3eb4   ; ".cpk"
016c4460: bl    0xf9a2f4          ; cek keberadaan file di CriFs VFS
```
**Kesimpulan Mutlak:** PES 2018 PS3 **tidak memerlukan** flag khusus di `PlayerAppearance.bin` untuk memuat wajah real — game langsung mengecek apakah `common/character0/model/character/face/real/<ID>.cpk` ada di CPK yang ter-mount.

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

1. **Verifikasi 6 Wajah Tes di PS3 (`NPUB31864_DATAPACK`):**
   - Pastikan `/dev_hdd0/game/NPUB31864/PARAM.SFO` sudah kembali ke file asli (`1,092 B`, `CATEGORY=HG`).
   - Pastikan `/dev_hdd0/game/NPUB31864_DATAPACK/` berisi `PARAM.SFO` (`340 B`, `CATEGORY=GD`) dan `USRDIR/` berisi `DpFileList.bin` (`3,088 B`) + `TEST_5_FACES_PS3.cpk` (`20.95 MB`).
   - Tes **Mbappé** di Menu Edit (PSG) dan **Lamine Yamal** di Exhibition Match (Live Update ON).
2. **Batch-Convert 2.739 Wajah (`FACES_2026_PS3.cpk`):**
   - Setelah 6 wajah tes terbukti tampil mulus di PS3, tambahkan auto-resize `.dds` ke maksimal `512×512` (menghindari OOM di RAM PS3 256 MB) lalu konversi massal seluruh `cpk/faces_cat1_cat2/`.
3. **Custom Graphic Data Pack (Nama Klub, Logo, Jersey):**
   - Bangun `Team.bin` + CPK logo/jersey terbuka untuk menyelaraskan nama klub dengan eFootball 2025/2026.
4. **Opsional:**
   - Isi `TeamWeekly.bin` di `LIVE00000000` agar *Extras → Apply Live Update* bisa masuk ke `EDIT00000000`.
   - Custom `EBOOT.BIN` (anti-IndiHome `FDDN540`) & lanjutan riset Team Play 11v11 (`XWSF143`).
