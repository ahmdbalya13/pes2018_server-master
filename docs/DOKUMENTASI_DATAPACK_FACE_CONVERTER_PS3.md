# Dokumentasi Progress: Server-Side Data Pack & 3D Face Converter PES 2018 PS3

**Tanggal:** 30 Desember 2026  
**Target Platform:** PES 2018 PS3 (`BLUS31612` / PSN Digital `NPUB31864`, Patch `1.05.02` / XMB `01.08`, Region US `VT088-U1`)  
**Workspace:** `pes2018_server-master` (Branch `Testing`)  
**Dokumen Terkait:** [CATATAN_PROGRESS_LIVEUPDATE_DATAPACK_PS3.md](CATATAN_PROGRESS_LIVEUPDATE_DATAPACK_PS3.md)

---

## 1. Tujuan Proyek
Membangun ekosistem **PES 2018 PS3 Private Server** yang mandiri secara end-to-end tanpa bergantung pada patch komersial terkunci (*CPK Locker*):
1. **Live Update (`LIVE00000000`)** berbasis data eFootball 2025/2026 (transfer, skuad, rating & stat 1:1).
2. **Server-Side Data Pack (`.cpk`)** yang diunduh langsung dari private server via menu `Extras → Data Pack Update` untuk distribusi aset grafis (wajah 3D, nama klub, logo, jersey) secara inkremental.
3. **Pure-Python 3D Face Converter** (`PES 2017 PC → PES 2018 PS3`) yang tervalidasi di hardware PS3 asli.

---

## 2. Apa yang Telah Dikerjakan

### A. Live Update eFootball 2025/2026 (`LIVE00000000` v20261229)
- Membangun pipeline Live Update (`back-end/tools/build_live_update.py`) berisi **213 klub** dan **6.178 delta pemain** dengan rating & stat 1:1 eFootball.
- Memperbaiki struktur skuad (`order_idx << 18`), melindungi **81 tim nasional**, mengkloning 5 pemain slot-4 (`Player4.bin`, termasuk Oscar `41232`) ke slot-0, serta mengecualikan klub dummy `199`/`200`.
- **Terverifikasi 100% di PS3 asli:** berjalan lancar di Exhibition Match maupun `Extras → Apply Live Update` ke `EDIT00000000`.

### B. Sistem Pengiriman Data Pack Server-Side (`file_type=CPK`)
- **`back-end/core/ncl_rpc_handlers.py`:**
  - Menambahkan `_load_datapack_manifest()` yang membaca `back-end/data/datapack/manifest.json`.
  - `CMD_GET_SVRVERSION` mengembalikan `dlc_version` sesuai versi Data Pack terbaru di manifest.
  - `CMD_GET_DLC_FILELIST` (`file_type="CPK"`) mengirimkan daftar part `.cpk` lengkap dengan `size`, `url`, `md5`/`sha256`, dan `dlc_version`.
- **`back-end/core/server.py`:**
  - Menambahkan endpoint streaming `GET /VT088-U1/datapack/<filename>` lengkap dengan dukungan HTTP `Range` (`206 Partial Content`) agar PS3 bisa mengunduh file ratusan MB secara stabil.
- **`.gitignore`:**
  - Menambahkan `back-end/data/datapack/*.cpk` agar file biner besar tidak ikut ter-push ke GitHub (menghindari batas 100 MB `GH001`), sementara `manifest.json` dan source code tetap ringan di repo.

### C. Pure-Python Face Converter PC → PS3 + Native C# DDS Downsampler
- **`back-end/tools/convert_faces_pc_to_ps3.py`:**
  - **Official PS3 CPK Builder (`build_official_ps3_cpk`):** menghasilkan arsip CriWare CPK v7 dengan tepat **18 kolom `CpkHeader`** (identik dengan `dt36_ps3.cpk` resmi Konami: `TocOffset=2048`, `Sorted=1`, `Align=2048`) dan struktur nested `common/character0/model/character/face/real/<pid>.cpk`.
  - **Dekompresor Iteratif (`unzlib_any_wesys`):** menangani berlapis `CRILAYLA` standar, `CRILAYLA` zero-magic (`\x00 * 8`), dan `WESYS` Little/Big-Endian, lalu mengompres ulang ke format aset PS3 resmi (`\x02\x10\x01WESYS`).
  - **Konverter `face.xml` (`convert_face_xml_pc_to_ps3`):** membalik endianness blok biner `FACE` (960 B) di dalam tag `<dif>` Base64 menjadi Big-Endian (`ver_be = 5`).
  - **Konverter `MODEL` v0x13 (`convert_model_pc_to_ps3` + `verify_be_model`):**
    - Header BE non-EdgeGeom (`platform = 0x20000000`, `unk14 = 0x00000000`).
    - Swap 16-bit (`swap16_range`) khusus untuk bone palette `uint16` (`dtype == 1`) di `Sec[0]`.
    - Swap eksplisit seluruh buffer vertex/index `Sec[1]` di offset absolut `s1_start + rel_off` (menangani model hasil export Blender yang menaruh buffer di luar `s1_end`).
    - Mempertahankan atribut 4×uint8 (`0x08` bone index, `0x09`/`0x0A` vertex color RGBA) tanpa swap (`elem_w = 1`).
    - Verifikasi otomatis posisi vertex (`finite`, `|v| < 10`) dan batas indeks segitiga (`max_idx < vtx_cnt`) untuk membuang file sumber yang rusak.
  - **Optimasi Memori & Tekstur PS3:**
    - Whitelist ekstensi resmi (`.model`, `.xml`, `.mtl`, `.dds`) untuk membuang file sampah modder (`.png`, `.txt`, `.url`, dll.).
    - Lossless mipmap-drop untuk DDS ber-mipmap (`mips > 1`), ditambah **Native C# DXT1/DXT5 Downsampler** untuk DDS tanpa mipmap (`mips <= 1`) dan RGBA 32-bit, memaksa seluruh tekstur turun ke **≤ `512×512`** (dan specular/eye ke **≤ `256×256`**) lengkap dengan mipmap chain.
  - **Batch & Auto-Split Paralel:** menggunakan `ProcessPoolExecutor` (8 worker), streaming flush per ~450 MB agar hemat RAM, menyisipkan `common/etc/version/version_dp.bin`, dan otomatis membuat `manifest.json`.

---

## 3. Kendala yang Terjadi & Solusinya (Kronologis)

| Tahap | Kendala di PS3 / Server | Akar Masalah | Solusi yang Diterapkan |
|---|---|---|---|
| **Mount Data Pack** | Folder manual `BLUS31612_DATAPACK` via FTP/MultiMAN tidak terbaca (`Data Pack: "Unimplemented"`). | `cellGameDataCheck` PS3 menolak folder Game Data yang dibuat manual (harus diregistrasi via `cellGameCreateGameData`); selain itu `NPUB31864` secara internal me-remap `TITLE_ID` ke `BLUS31612`. | Implementasi **Server-Side Data Pack Download** (`CMD_GET_DLC_FILELIST` + endpoint HTTP `/datapack/`). PS3 otomatis membuat & mendaftarkan `BLUS31612_DATAPACK` sendiri. |
| **XMB Game Hilang** | Game `NPUB31864` error lalu hilang dari XMB. | `PARAM.SFO` di folder utama game (`CATEGORY=HG`, 1.092 B) sempat tertimpa `PARAM.SFO` Data Pack (`CATEGORY=GD`, 340 B). | Restore `PARAM.SFO` asli `1.092 B` ke `/dev_hdd0/game/NPUB31864/`. |
| **DP 2.00 (Hard Freeze)** | PS3 langsung freeze total saat membuka wajah Lamine Yamal (`162114`) di menu Edit. | `MODEL` diset ke `platform=0x30000000, unk14=2` (mode Sony EdgeGeom di `Sec[1] word[3]`), padahal buffer berada di `word[1]/word[2]` sehingga `word[3] = 0`. | Di **DP 3.00**, ubah header `MODEL` menjadi `platform=0x20000000, unk14=0` (standard Big-Endian non-EdgeGeom). |
| **DP 3.00 (Wajah Hilang)** | Haaland, Saka, Bellingham wajahnya hilang (hanya muncul mata & gigi). | File `face.xml`, `.mtl`, dan `.dds` pada beberapa facepack PC masih terkompresi `CRILAYLA` (sebagian berlapis dengan `WESYS`). | Di **DP 4.00**, tambahkan `decompress_crilayla()` iteratif di dalam `unzlib_any_wesys()`. |
| **DP 4.00 (Wajah Bolong)** | Wajah muncul tapi bolong-bolong / rusak sebagian pixel. | (1) Model export Blender menaruh vertex/index buffer `Sec[1]` di belakang `s1_end` (EOF) sehingga tidak ter-swap. (2) Atribut `0x09` (4×u8 RGBA) salah diberi ukuran 8 byte sehingga menimpa buffer UV. | Di **DP 5.00**, swap eksplisit tiap buffer di `s1_start + rel_off` dan perbaiki `ATTR_TYPE_SPEC[0x09] = (4, 1)`. |
| **DP 5.00–6.00 (Glitch Mulut)** | Mulut tampak sumbing / ada trail memanjang di sekitar bibir pada semua pemain yang diganti. | `Sec[0]` berisi matriks float32 (`dtype=7`) **dan** bone palette `uint16` (`dtype=1`). Men-swap `Sec[0]` sebagai 32-bit menukar indeks tulang bersebelahan (`bone[2k] <-> bone[2k+1]`). | Di **DP 7.00**, parse sub-tabel `Sec[0]` dan gunakan `swap16_range()` khusus untuk entry `dtype == 1`. Wajah & mulut langsung 100% normal. |
| **Error `THPS2_404` & `QIMJ636_404`** | Gagal login ulang ke server uji coba Ubuntu (`192.168.1.10`), padahal PSN sudah sign-in. | Service `nginx` berjalan di port `80` dan merebut trafik HTTP `POST /VT088-U1/webapi/` sehingga mengembalikan HTTP `404`. | Matikan & disable nginx (`sudo systemctl stop nginx && sudo systemctl disable nginx`) lalu jalankan `sudo python3 core/server.py`. |
| **DP 7.00 (Glitch Bahu/Leher)** | Wajah sudah normal, tapi muncul glitch kecil di bahu kanan dekat leher. | Atribut `0x08` (4×u8 bone indices) masih menyisakan eksperimen `swap32` dari DP 6.00. | Di **DP 8.00**, kembalikan `0x08`/`0x09`/`0x0A` ke **NO SWAP (`elem_w = 1`)**. Hasil di PS3: **100% bersih tanpa glitch!** |
| **DP 9.00 (Stuck Loading Match)** | 2.724 wajah tampil benar di Edit, tapi Exhibition Match loading lama lalu stuck tanpa logo loading (RAM/VRAM penuh). | (1) Tekstur 4K/2K/1K tanpa mipmap (`mips=0/1`) hingga **16 MB/file** lolos utuh (1 pemain makan 4–28 MB VRAM vs resmi Konami ~1 MB). (2) Ratusan `.dds` ber-header zero-magic `CRILAYLA` (`00*8`) belum ter-dekompresi. (3) File `.png` sampah modder (~885 KB) ikut ter-pack. | Di **DP 10.00**: (1) Buat C# DXT1/DXT5 downsampler paksa semua DDS ke `≤ 512×512` (`≤ 256×256` specular/eye) + full mipmaps; (2) Dekompresi zero-magic CRILAYLA + cek header `DDS `; (3) Whitelist ekstensi resmi; (4) Hapus Data Pack lama di XMB sebelum install DP 10.00. |

---

## 4. Hasil Akhir & Metrik Verifikasi

| Indikator | Sebelum / Sumber PC | Data Pack 9.00 | Data Pack 10.00 (Final) |
|---|---|---|---|
| Jumlah wajah terkonversi | 2.734 folder PC | 2.724 valid (10 corrupt di-skip) | **2.724 valid** (10 corrupt di-skip) |
| Kualitas visual di PS3 | Tidak kompatibel (LE) | Bersih (sudah lulus DP 8.00) | **Bersih + full mipmaps** |
| Total ukuran | 12,46 GB | 5,79 GB (14 part CPK) | **4,00 GB (10 part CPK)** |
| Ukuran median / p90 / maks per wajah | ~4,6 MB / — / >28 MB | 2,15 MB / 3,25 MB / 15,7 MB | **1,51 MB / 2,05 MB / 3,79 MB** |
| Tekstur > `512×512` / corrupt DDS | Ratusan | Masih ada (`mips=0/1` & zero-magic) | **0 (100% tervalidasi)** |
| Unit Test Server (`verify_pes2018.py`) | — | 31/31 PASS | **31/31 PASS (`OK`)** |

**Daftar 10 wajah sumber rusak yang otomatis di-skip** (mencegah freeze/crash di PS3):  
`40295`, `43467`, `101374`, `105324`, `107451`, `108692`, `144486`, `162314`, `170976`, `177174`.

**Output Data Pack 10.00** (`back-end/data/datapack/`):
- `dt80_1001E_ps3.cpk` s/d `dt80_1009E_ps3.cpk` (~449 MB/part)
- `dt80_1010E_ps3.cpk` (`50,23 MB`, termasuk `common/etc/version/version_dp.bin = "10.00"`)
- `manifest.json` (`version: "10.00"`, MD5 & SHA256 lengkap)

---

## 5. Plan / Roadmap Ke Depan

### Fase 1 — Verifikasi Final Data Pack 10.00 & Notifikasi In-Game
- [ ] Deploy 10 part Data Pack 10.00 ke server Ubuntu (`192.168.1.10`), hapus Data Pack lama di XMB PS3, lalu verifikasi **Exhibition Match (22 pemain)** berjalan lancar tanpa stuck loading.
- [ ] Tambahkan pesan pengumuman otomatis di **Top Info Login** (`info_us.txt` / `CMD_GET_GLOBALINFOTITLELIST`) agar setiap pemain langsung mendapat notifikasi untuk membuka `Extras → Data Pack Update` setiap kali ada rilis Data Pack baru.

### Fase 2 — Server-Side Data Pack: Nama Klub, Logo & Jersey (`dt80_1011E_ps3.cpk`)
- [ ] **Nama Klub & Liga Resmi:** Bangun `common/etc/pesdb/Team.bin` & `Competition.bin` (format WESYS PS3) untuk mengubah nama klub generik (`MAN BLUE → MANCHESTER CITY`, `MD WHITE → REAL MADRID`, dll.).
- [ ] **Logo Klub & Liga:** Kemas emblem resmi (`common/render/symbol/flag/`) dari aset open/non-locked.
- [ ] **Jersey / Kit Tim:** Konversi & optimasi tekstur jersey (`≤ 512×512` / `1024×1024` DXT1/DXT5) + `UniformParameter.bin` dan config tim.
- [ ] Publikasikan sebagai **1 part CPK tambahan** di `manifest.json` sehingga pemain lama cukup mengunduh tambahan (~50–150 MB) tanpa mengunduh ulang 4 GB wajah.

### Fase 3 — Distribusi Skala Publik (Hybrid Hosting)
- [ ] Pindahkan hosting file `.cpk` besar ke reverse proxy/CDN (atau GitHub Releases / Cloudflare R2) agar bandwidth server utama tetap ringan saat banyak pemain mengunduh bersamaan.
- [ ] *(Opsional)* Buat installer `.pkg` Base Pack offline dari file `.cpk` yang sama bagi pemain dengan koneksi internet lambat.

### Fase 4 — Konektivitas & Mode Multiplayer Lanjutan
- [ ] *(Opsional)* Patch `EBOOT.BIN` khusus server untuk mengatasi blokir DNS port 53 pada sebagian router/ISP (IndiHome `FDDN540`).
- [ ] Lanjutkan investigasi & perbaikan **Team Play 11v11** (`GameRelay` UDP `3479`, error `XWSF143` saat fase `DATASYNC`) dengan referensi hasil reverse-engineering `EBOOT.ELF`.
