# PES 2018 (PS3) Local LAN Server & Operator Dashboard — G442 Playstation

Sistem server LAN lokal lengkap beserta panel web monitoring untuk **Pro Evolution Soccer 2018 (PS3 US `BLUS31612`, Patch `1.05.02`)**. Memungkinkan beberapa konsol PS3 di jaringan LAN rental yang sama untuk login, masuk lobi **Friendly Match (`OC_FREE`)** maupun **Quick Match**, membuat/bergabung ke room, dan bertanding 1v1 secara lokal tanpa bergantung pada server resmi Konami maupun akun PSN.

Proyek ini terbagi menjadi dua bagian utama yang saling terintegrasi:
1. **`back-end/` (Python Core Server):** Menangani seluruh protokol jaringan PS3 (DNS Redirector, HTTP NTL/WebAPI, STUN P2P, enkripsi Konami NCL Gate TCP `12000`, SQLite profil lokal, dan Internal Admin API).
2. **`front-end/` (Laravel + Livewire Web Dashboard):** Website monitoring & operasional di **Port `8080`** yang dirancang ramah orang awam (operator/karyawan rental) untuk memantau kesehatan server, melihat PS3 & room aktif, mengelola profil formasi, serta menerjemahkan log gangguan ke bahasa sehari-hari.

---

## 1. Struktur Direktori Proyek

```text
pes2018_server-master/
├── back-end/                                   # Mesin Utama Server PES 2018 (Python)
│   ├── certs/
│   │   ├── server.crt                          # Sertifikat TLS server (kompatibel TLS 1.0–1.2 PS3)
│   │   └── server.key                          # Private key TLS server
│   ├── config/
│   │   ├── __init__.py                         # Ekspor konfigurasi utama
│   │   ├── config.py                           # Setting IP LAN, port, domain Konami, TLS, SQLite, kunci NCL
│   │   └── hosts.py                            # Helper manajemen hosts lokal
│   ├── core/
│   │   ├── server.py                           # Entrypoint utama (HTTP 80, API 5739, DNS 53, STUN, Gate 12000)
│   │   ├── gate_server.py                      # Server TCP 12000 (NCL framing, reassembly, push dispatcher)
│   │   ├── ncl_rpc_handlers.py                 # Handler seluruh RPC GATE / ACCOUNT / MENU / Lobby / Room / Match
│   │   └── error_tracker.py                    # Logger terpusat 1 file (logs/error_tracker.log) & parser log API
│   ├── game/
│   │   ├── lobby_manager.py                    # State lobby Friendly Match / Quick Match
│   │   ├── match_manager.py                    # State pertandingan & koordinasi match
│   │   ├── profile_store.py                    # Penyimpanan profil pemain SQLite (mode WAL, bebas kredensial PSN)
│   │   └── subscription_store.py               # Sistem Trial 12 Jam, langganan ID PSN, & blacklist SQLite
│   ├── network/
│   │   ├── ncl_codec.py                        # Codec Konami NCL (XOR, MD5, Blowfish-ECB, zlib, COMPOUND, MsgPack)
│   │   ├── dns_server.py                       # DNS server UDP 53 untuk redirect domain Konami ke IP LAN
│   │   ├── stun_server.py                      # STUN server UDP 3478 & 5740
│   │   └── packet_decoder.py                   # Klasifikasi frame TCP masuk (NCL / TLS / HTTP / Unknown)
│   ├── tests/
│   │   └── verify_pes2018.py                   # Suite unit & integration test Python (14 skenario end-to-end)
│   ├── tools/
│   │   ├── ncl_inspector.py                    # Utilitas decode/inspect frame NCL dari hex atau JSONL
│   │   └── pcap_traffic_viewer.py              # Viewer traffic PCAP (HTTP + NCL terdekripsi)
│   ├── logs/                                   # Folder log runtime (error_tracker.log, pes_server.log, *.jsonl)
│   ├── data/                                   # Dibuat otomatis saat runtime untuk SQLite (pes2018_rental.db)
│   ├── setup_power_ubuntu.sh                   # Installer 1x jalan systemd & sudoers terbatas untuk tombol Nyala/Mati web
│   ├── capture_komunitas.sh                    # Skrip bantu capture paket jaringan riset di Linux
│   ├── pes_analyzer.py                         # Analyzer tahap awal untuk traffic/handshake
│   ├── KONTEKS_RISET_PORT_12000.md             # Catatan riset mendalam protokol TCP port 12000
│   ├── PANDUAN_PS3_DNS.md                      # Panduan tertulis pengaturan DNS pada konsol PS3
│   └── CHANGELOG.md                            # Riwayat perubahan server Python
│
├── front-end/                                  # Website Dashboard Operator (Laravel 13 + Livewire 4 + Flux UI)
│   ├── app/
│   │   ├── Livewire/
│   │   │   ├── ServerOverview.php              # Komponen halaman Beranda & Status Server (/dashboard)
│   │   │   ├── LobbiesMonitor.php              # Komponen halaman Konsol PS3 & Room Lobi (/lobbies)
│   │   │   ├── PsnSubscriptions.php            # Komponen halaman Langganan & Billing ID PSN (/subscriptions)
│   │   │   ├── PlayerProfiles.php              # Komponen halaman Profil Pemain Rental (/players)
│   │   │   └── ErrorDiagnostics.php            # Komponen halaman Pantauan Error & Diagnostik (/logs)
│   │   └── Services/
│   │       └── PesServerDataService.php        # Jembatan data satu pintu (mode 'mock' vs 'live' + fallback log disk)
│   ├── config/
│   │   ├── app.php                             # Konfigurasi nama aplikasi & zona waktu Asia/Jakarta
│   │   ├── fortify.php                         # Konfigurasi autentikasi Email & Password operator
│   │   └── services.php                        # Konfigurasi koneksi ke API Python (pes_server)
│   ├── database/
│   │   └── seeders/DatabaseSeeder.php          # Seeder akun operator default (operator@g442.local)
│   ├── lang/
│   │   └── id.json                             # Lokalisasi Bahasa Indonesia penuh untuk halaman pengaturan
│   ├── resources/
│   │   ├── css/app.css                         # Konfigurasi tema Tailwind CSS v4 & Flux UI
│   │   └── views/
│   │       ├── layouts/app/sidebar.blade.php   # Navigasi utama 5 menu, info DNS PS3, & saklar tema 1-klik
│   │       ├── livewire/*.blade.php            # Tampilan interaktif Livewire (auto-refresh wire:poll.3s)
│   │       ├── pages/server/*.blade.php        # Halaman Konsol/Room, Profil, Log, & Panduan Visual DNS PS3
│   │       ├── dashboard.blade.php             # Halaman utama Status Server
│   │       └── welcome.blade.php               # Portal depan LAN & ringkasan cepat DNS PS3
│   ├── routes/
│   │   ├── web.php                             # Definisi rute halaman utama dashboard
│   │   └── settings.php                        # Rute pengaturan akun, sandi, & tema tampilan
│   ├── tests/
│   │   └── Feature/DashboardTest.php           # Pengujian otomatis rute, UI Livewire, & ketahanan API (30 test)
│   ├── .env.example                            # Template konfigurasi environment Laravel & koneksi server PES
│   ├── composer.json                           # Dependensi PHP & skrip dev otomatis di Port 8080
│   ├── package.json                            # Dependensi Vite & Tailwind CSS v4
│   ├── DOKUMENTASI_FRONTEND.md                 # Panduan teknis, komponen, & UI style guide Front-End
│   ├── KONTRAK_API_BACKEND.md                  # Dokumentasi integrasi API antara Laravel dan Server Python
│   └── CHANGELOG.md                            # Riwayat pengerjaan & rilis fitur Front-End
│
└── README.md                                   # Dokumentasi utama proyek ini
```

---

## 2. Arsitektur & Peta Pembagian Port (Anti-Bentrok)

> **Aturan Penting:** Port `80` dan `443` **wajib dikuasai oleh `back-end` (Python)** karena konsol PS3 memanggil `/ntl/api/GateInfo.php` di port `80` saat login. Jangan menjalankan Apache/Nginx Laravel pada port `80` — dashboard `front-end` dijalankan secara terpisah di **Port `8080`**.

| Layanan | Protokol / Port | Komponen | Fungsi |
| :--- | :--- | :--- | :--- |
| **DNS Redirector** | UDP `53` | `back-end` (Python) | Mengarahkan seluruh domain Konami dari PS3 ke IP server LAN |
| **HTTP NTL / WebAPI** | TCP `80` | `back-end` (Python) | Melayani `GateInfo.php`, `/VT088-U1/webapi/`, `/VT088-U1/flow/`, avatar, & telemetri |
| **HTTPS Probe / TLS** | TCP `443` | `back-end` (Python) | Kompatibilitas TLS 1.0–1.2 PS3 (`certs/server.crt`, `certs/server.key`) |
| **Internal & Admin API** | TCP `5739` | `back-end` (Python) | Menyuplai data JSON *real-time* (status, konsol, room, profil, log) ke `front-end` |
| **Konami NCL Gate/Menu** | TCP `12000` | `back-end` (Python) | Gerbang utama `GATE`, `ACCOUNT`, `MENU`, Friendly Match Room, & Quick Match |
| **STUN Server** | UDP `3478`, `5740` | `back-end` (Python) | Resolusi NAT / pertukaran alamat IP LAN antar konsol PS3 |
| **PES P2P Game Traffic** | UDP `3658`, `5730`, `5731` | Konsol PS3 (P2P) | Komunikasi langsung antar-PS3 selama pertandingan berlangsung |
| **Operator Web Dashboard** | TCP `8080` | `front-end` (Laravel) | Website panel kontrol & monitoring untuk operator/karyawan rental |

---

## 3. Detail Back-End (`back-end/` — Python Core Server)

### A. Konfigurasi Jaringan & Database (`back-end/config/config.py`)
* **Target Game:** Pro Evolution Soccer 2018 (`BLUS31612`, Patch `1.05.02`).
* **IP LAN Server (`DNS_CONFIG['target_ip']`):** Default `192.168.1.10` (dapat diubah ke `None` untuk *auto-detect* IP LAN lokal) dengan upstream DNS `8.8.8.8`.
* **Domain Konami yang Dicegat:** `pes18-ps3us-gate.cs.konami.net`, `pes18-ps3us-stun.cs.konami.net`, `pes18-ps3eu-*`, `pes18-ps3jp-*`, `pes18-ps3.konamionline.com`, `ntl*.service.konami.net`, `cs.konami.net`, dll.
* **Database Lokal (`data/pes2018_rental.db`):** Menggunakan SQLite dengan **`PRAGMA journal_mode=WAL`** sehingga aman diakses bersamaan oleh PS3 dan dashboard web tanpa *database lock*. Hanya menyimpan profil lokal (nama, klub favorit, formasi) dan **tidak pernah menyimpan kredensial PSN**.
* **Kriptografi Wire NCL (`NCL_CONFIG`):** Repeating XOR mask `5b 9f 2e 64`, 448-bit Big-Endian Blowfish-ECB key (diekstrak dari `EBOOT.ELF` `va=0x02600a14`), dan integritas MD5 `header8_plus_cipher`.

### B. Spesifikasi Protokol NCL yang Diimplementasikan
1. **Header 9-Byte Inner NCL (`>IIB`):** Urutan `[body_len] [uncompressed_len] [is_compressed]` sesuai disassembly `EBOOT.ELF` sehingga paket terkompresi `> 800B` berhasil di-`inflate` di PS3 tanpa memicu error `CODE:UQOW108`.
2. **Batas Frame `1040B` & `COMPOUND` Chunking (`0x0070` / `0x0071` / `0x0072`):** Otomatis memecah dan merakit ulang payload besar agar tidak ditolak oleh batas buffer `1040B` PS3.
3. **MessagePack v4 RAW-Only & Nested Struct Blob:** Kompatibel penuh dengan deserializer PowerPC64 PES 2018 PS3.
4. **Cross-PS3 Real-Time Push & Deteksi Fase Match:** Mengirim push instan ke socket lawan saat pemain bergabung/siap, serta melacak transisi status room `WAITING` ↔ `SETENV` / `DATASYNC` dan pasangan `quickmatch_pairs`.
5. **Single-File Error Tracker (`logs/error_tracker.log`):** Mencatat seluruh error PS3 (`UQOW*`), putus mendadak (`PS3_ABNORMAL_DISCON`), gagal buka port (`PORT_BIND_ERROR`), beserta 12 jejak paket RPC terakhir per IP.

### C. Endpoint HTTP API Internal (`Port 5739`)
* `GET /api/admin/overview` — Ringkasan penuh beranda dashboard (uptime, kesehatan 5 port, statistik, room aktif, 5 log terbaru).
* `GET /api/admin/consoles` — Daftar konsol PS3 aktif di Gate `12000`, kamar Friendly Match, dan antrean Quick Match.
* `GET /api/admin/logs?limit=30` — Daftar blok insiden terbaru hasil parsing `logs/error_tracker.log`.
* `GET /api/admin/subscriptions` & `POST /api/admin/subscriptions` — Membaca serta mengelola Trial 12 Jam, paket berlangganan (`+7/30/90 Hari`, `VIP`), blacklist, & *kick* instan konsol aktif.
* `POST /api/admin/power` — Endpoint lokal khusus `127.0.0.1` (dengan `secret_key`) untuk mematikan mesin server secara aman dari dashboard.
* `GET /api/profile` & `POST /api/profile` — Membaca dan menambah/mengubah profil pemain di SQLite.
* `GET /api/admin/status` & `GET /api/lobbies` — Endpoint status dasar & struktur lobi.

---

## 4. Detail Front-End (`front-end/` — Operator Web Dashboard)

Dibangun menggunakan **Laravel 13**, **Livewire 4**, **Flux UI**, dan **Tailwind CSS v4** dengan antarmuka Bahasa Indonesia yang mudah dipahami operator non-teknis baik melalui monitor PC kasir maupun layar HP via Wi-Fi LAN.

### A. Peta 5 Halaman Utama Dashboard
1. **Beranda & Status Server (`/dashboard`):**
   * Banner indikator besar **Server Siap Digunakan** (Hijau) atau **Server Mati / Tidak Terjangkau** (Merah) lengkap dengan tombol **Nyalakan Server**, **Restart Server**, dan **Matikan Server** (dilengkapi modal konfirmasi pengaman sesi aktif).
   * Kartu **Primary DNS PS3** berukuran besar dengan tombol **Salin IP** sekali klik, 4 kartu statistik cepat, lampu kesehatan 5 layanan port inti, cuplikan room 1v1, dan peringatan terbaru.
2. **Konsol PS3 & Room Lobi (`/lobbies`):**
   * Kartu pertandingan *Friendly Match 1v1* (**Tuan Rumah vs Penantang**, status `Menunggu Lawan` / `Sedang Bertanding`, indikator kunci sandi), filter status room, tabel IP konsol PS3 aktif, dan panel antrean *Quick Match*.
3. **Langganan & Billing ID PSN (`/subscriptions`):**
   * Sistem **Trial Gratis 12 Jam Pertama** otomatis saat ID PSN baru login, *auto-kick* saat waktu habis + pesan kontak admin di layar TV PS3, tombol aktivasi cepat **`+30 Hari`** / paket `7–90 Hari` / `VIP`, tombol **`Blokir & Kick`**, serta saklar aturan *Strict Whitelist*.
4. **Profil Pemain Rental (`/players`):**
   * Pencarian instan nama pemain/ID bilik/klub, filter formasi (`4-3-3`, `4-4-2`, `4-2-3-1`, dll.), serta modal interaktif **Tambah & Ubah Profil**.
5. **Pantauan Error & Diagnostik (`/logs`):**
   * Menerjemahkan kode teknis (`CODE:UQOW108`, `PORT_BIND_ERROR`, `PS3_ABNORMAL_DISCON`) menjadi kotak **Cara Mengatasi untuk Operator**, dilengkapi detail log teknis lipat (*collapsible*) untuk teknisi dan **Kamus Cepat Kode Error PS3**.
6. **Panduan Setup DNS PS3 (`/guide`):**
   * Visualisasi **11 langkah pengaturan DNS manual di menu XMB PS3**, cara mengembalikan PS3 ke mode normal, dan tabel referensi port firewall.

### B. Mode Data `mock` vs `live` & Ketahanan Sistem
Diatur melalui `front-end/.env` dan dipusatkan di `app/Services/PesServerDataService.php` (lihat detail di `front-end/KONTRAK_API_BACKEND.md`):
* **`PES_DASHBOARD_DATA_MODE=mock`:** Menampilkan data simulasi lengkap beserta tombol pengalih pratinjau UI (*Server Hidup / Server Mati*, *Ramai / Kosong*) untuk pengujian tampilan tanpa perlu menyalakan server Python.
* **`PES_DASHBOARD_DATA_MODE=live`:** Mengaktifkan pembaruan otomatis **`wire:poll.3s`** langsung ke `http://127.0.0.1:5739`. Jika server Python sedang mati/crash, dashboard tetap berjalan normal tanpa *Error 500* dan otomatis membaca catatan kegagalan terakhir langsung dari file `../back-end/logs/error_tracker.log`.

---

## 5. Cara Menjalankan & Menguji Proyek

### A. Menjalankan Core Server (`back-end/`)
```bash
cd back-end

# 1. Jalankan suite pengujian (14 unit & integration test)
python3 -m unittest tests/verify_pes2018.py -v

# 2. Jalankan server utama (membutuhkan root/sudo untuk UDP 53 & TCP 80)
sudo python3 core/server.py
```
*Opsi flag CLI tambahan:* `--no-port-80`, `--no-dns`, `--no-stun`, `--no-gate`, `--no-gateway`, `--iface <nama_iface>`.

### B. Menjalankan Web Dashboard (`front-end/`)
Pastikan sudah terpasang **PHP 8.3+**, **Composer**, dan **Node.js**:
```bash
cd front-end

# 1. Instalasi awal (cukup sekali)
composer install
cp .env.example .env
php artisan key:generate
php artisan migrate --seed
npm install && npm run build

# 2. Jalankan server web dashboard di Port 8080
php artisan serve --host=0.0.0.0 --port=8080
```
*(Atau gunakan `composer run dev` saat mode pengembangan yang sudah dikonfigurasi berjalan otomatis di port `8080`).*

* **Alamat Akses Browser:** `http://localhost:8080` (atau `http://<IP-LAN-SERVER>:8080` dari HP/PC lain di LAN)
* **Akun Login Operator Default:**
  * **Email:** `operator@g442.local`
  * **Kata Sandi:** `password`
* **Menjalankan Suite Pengujian Front-End (30 Test Pest):**
  ```bash
  php vendor/bin/pest
  ```
