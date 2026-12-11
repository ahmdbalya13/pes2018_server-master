# PES 2018 (PS3) Server & Web Dashboard — G442 Playstation

Sistem server lengkap beserta portal publik pemain dan dashboard web pengelola untuk **Pro Evolution Soccer 2018 (PS3 US `BLUS31612`, Patch `1.05.02`)**. Memungkinkan konsol PS3 terhubung melalui pengaturan DNS untuk masuk ke menu **Online** (**Friendly Match `1v1`**, **Quick Match**, **Online Division**, & **Online Competition**), dilengkapi sistem **Free Trial 12 Jam & Billing Langganan ID PSN**, kontrol daya **Nyala/Mati/Restart Server** dari browser, serta pembagian hak akses **Super Admin & Admin**.

Proyek ini terbagi menjadi dua bagian utama yang saling terintegrasi:
1. **`back-end/` (Python Core Server):** Menangani seluruh protokol jaringan PS3 (DNS Redirector, HTTP NTL/WebAPI, TLS 1.0–1.2 PS3, STUN P2P, enkripsi Konami NCL Gate TCP `12000`, SQLite WAL untuk profil & billing PSN, serta Internal Admin API `5739`).
2. **`front-end/` (Laravel 13 + Livewire 4 + Flux UI Web Portal & Dashboard):** Berjalan di **Port `8080`** dengan dua area terpisah:
   * **Portal Publik Pemain (Tanpa Login):** Memantau kondisi & keramaian server secara *real-time*, membaca panduan 11 langkah setting DNS PS3, serta mengecek sisa waktu billing akun PSN pribadi lewat menu pencarian khusus.
   * **Dashboard Pengelola (`Super Admin` & `Admin`):** Mengontrol daya mesin server, memantau room & konsol PS3 aktif, mengelola masa aktif billing PSN, menerjemahkan log gangguan ke bahasa sehari-hari, serta mengelola akun staf.

---

## 1. Struktur Direktori Proyek

```text
pes2018_server-master/
├── back-end/                                     # Mesin Utama Server PES 2018 (Python)
│   ├── certs/
│   │   ├── server.crt                            # Sertifikat TLS server (kompatibel TLS 1.0–1.2 PS3)
│   │   └── server.key                            # Private key TLS server
│   ├── config/
│   │   ├── __init__.py                           # Ekspor konfigurasi utama
│   │   ├── config.py                             # Setting IP, port, domain Konami, TLS, SQLite, secret_key, kunci NCL
│   │   └── hosts.py                              # Helper manajemen hosts lokal
│   ├── core/
│   │   ├── server.py                             # Entrypoint utama (HTTP 80, API 5739, DNS 53, STUN, Gate 12000, PID)
│   │   ├── gate_server.py                        # Server TCP 12000 (NCL framing, reassembly, push dispatcher, kick_ip)
│   │   ├── ncl_rpc_handlers.py                   # Handler RPC GATE / ACCOUNT / MENU / Lobby / Quick Match / Division / Compe
│   │   └── error_tracker.py                      # Logger terpusat 1 file (logs/error_tracker.log) & parser log API
│   ├── game/
│   │   ├── lobby_manager.py                      # State lobby Friendly Match / Quick Match
│   │   ├── match_manager.py                      # State pertandingan & koordinasi match
│   │   ├── profile_store.py                      # Penyimpanan profil pemain SQLite (mode WAL)
│   │   └── subscription_store.py                 # Sistem Free Trial 12 Jam, paket langganan ID PSN, & blacklist SQLite
│   ├── network/
│   │   ├── ncl_codec.py                          # Codec Konami NCL (XOR, MD5, Blowfish-ECB, zlib, COMPOUND, MsgPack)
│   │   ├── dns_server.py                         # DNS server UDP & TCP 53 untuk redirect domain Konami ke IP server
│   │   ├── stun_server.py                        # STUN server UDP 3478, 3479 & 5740
│   │   └── packet_decoder.py                     # Klasifikasi frame TCP masuk (NCL / TLS / HTTP / Unknown)
│   ├── tests/
│   │   └── verify_pes2018.py                     # Suite unit & integration test Python (18 skenario end-to-end)
│   ├── tools/
│   │   ├── ncl_inspector.py                      # Utilitas decode/inspect frame NCL dari hex atau JSONL
│   │   └── pcap_traffic_viewer.py                # Viewer traffic PCAP (HTTP + NCL terdekripsi)
│   ├── logs/                                     # Folder log runtime (error_tracker.log, server.pid, *.jsonl)
│   ├── data/                                     # Database SQLite runtime (pes2018_rental.db)
│   ├── setup_power_ubuntu.sh                     # Installer 1x jalan systemd & sudoers terbatas untuk tombol daya web
│   ├── capture_komunitas.sh                      # Skrip bantu capture paket jaringan umum di Linux
│   ├── capture_competition_komunitas.sh          # Skrip capture paket mode Online Competition
│   ├── capture_division_komunitas.sh             # Skrip capture paket mode Online Division
│   ├── capture_teamplay_komunitas.sh             # Skrip capture paket mode Team Play Lobby
│   ├── pes_analyzer.py                           # Analyzer tahap awal untuk traffic/handshake
│   ├── KONTEKS_RISET_PORT_12000.md               # Catatan riset mendalam protokol TCP port 12000
│   ├── PANDUAN_PS3_DNS.md                        # Panduan tertulis pengaturan DNS pada konsol PS3
│   └── CHANGELOG.md                              # Riwayat perubahan server Python
│
├── front-end/                                    # Portal Publik & Dashboard Pengelola (Laravel 13 + Livewire 4 + Flux UI)
│   ├── app/
│   │   ├── Http/Middleware/
│   │   │   └── EnsureSuperAdmin.php              # Middleware pengunci halaman khusus Super Admin (/accounts)
│   │   ├── Livewire/
│   │   │   ├── PublicServerStatus.php            # Halaman publik Status & Keramaian Server (/)
│   │   │   ├── PublicBillingCheck.php            # Halaman publik pencarian pribadi Cek Billing PSN (/cek-billing)
│   │   │   ├── ServerOverview.php                # Halaman admin Beranda, Status, & Kontrol Daya Server (/dashboard)
│   │   │   ├── LobbiesMonitor.php                # Halaman admin Konsol PS3 & Room Lobi (/lobbies)
│   │   │   ├── PsnSubscriptions.php              # Halaman admin Langganan & Billing ID PSN (/subscriptions)
│   │   │   ├── PlayerProfiles.php                # Halaman admin Profil Pemain (/players)
│   │   │   ├── ErrorDiagnostics.php              # Halaman admin Pantauan Error & Diagnostik (/logs)
│   │   │   └── AdminAccounts.php                 # Halaman khusus Super Admin Kelola Akun Pengelola (/accounts)
│   │   ├── Models/
│   │   │   └── User.php                          # Model akun pengelola dengan peran 'super_admin' & 'admin'
│   │   └── Services/
│   │       └── PesServerDataService.php          # Jembatan data satu pintu ('mock' vs 'live', kontrol daya, fallback SQLite/log)
│   ├── config/
│   │   ├── app.php                               # Konfigurasi aplikasi & zona waktu Asia/Jakarta
│   │   ├── fortify.php                           # Autentikasi Email & Password (registrasi publik ditutup)
│   │   └── services.php                          # Konfigurasi API Python & driver kontrol daya (pes_server)
│   ├── database/
│   │   ├── migrations/                           # Migrasi tabel users (termasuk kolom 'role'), passkeys, cache, jobs
│   │   └── seeders/DatabaseSeeder.php            # Seeder akun Super Admin awal (operator@g442.local)
│   ├── lang/
│   │   └── id.json                               # Lokalisasi Bahasa Indonesia untuk pengaturan profil & ganti password
│   ├── resources/
│   │   ├── css/app.css                           # Tema Tailwind CSS v4 & Flux UI
│   │   └── views/
│   │       ├── components/public-layout.blade.php# Kerangka navigasi 3 menu Portal Publik Pemain (tanpa login)
│   │       ├── layouts/app/sidebar.blade.php     # Sidebar dashboard pengelola, pintasan Ganti Password, & saklar tema
│   │       ├── livewire/*.blade.php              # Tampilan komponen interaktif Livewire
│   │       ├── pages/public/*.blade.php          # Halaman publik Panduan Sambung PS3 & Cek Billing PSN
│   │       ├── pages/server/*.blade.php          # Halaman operasional dashboard pengelola
│   │       ├── dashboard.blade.php               # Entrypoint halaman Status Server pengelola
│   │       └── welcome.blade.php                 # Entrypoint beranda publik Status Server
│   ├── routes/
│   │   ├── web.php                               # Rute publik (/, /panduan, /cek-billing) & rute pengelola terproteksi
│   │   └── settings.php                          # Rute profil, ganti password (/settings/security), & tema tampilan
│   ├── tests/
│   │   └── Feature/DashboardTest.php             # Suite pengujian otomatis Pest (rute, RBAC, daya, billing, portal publik)
│   ├── .env.example                              # Template environment Laravel & koneksi server PES 2018
│   ├── DOKUMENTASI_FRONTEND.md                   # Panduan teknis, peta halaman, & UI style guide Front-End
│   ├── KONTRAK_API_BACKEND.md                    # Kontrak integrasi JSON antara Laravel dan Server Python
│   └── CHANGELOG.md                              # Riwayat rilis fitur Front-End
│
└── README.md                                     # Dokumentasi utama proyek ini
```

---

## 2. Arsitektur & Peta Pembagian Port (Anti-Bentrok)

> **Aturan Penting:** Port `80` dan `443` **wajib dikuasai oleh `back-end` (Python)** karena konsol PS3 memanggil `/ntl/api/GateInfo.php` di port `80` saat login. Jangan menjalankan Apache/Nginx Laravel pada port `80` — website `front-end` dijalankan secara terpisah di **Port `8080`**.

| Layanan | Protokol / Port | Komponen | Fungsi |
| :--- | :--- | :--- | :--- |
| **DNS Redirector** | UDP & TCP `53` | `back-end` (Python) | Mengarahkan domain Konami dari PS3 ke IP server (`103.127.133.14`) |
| **HTTP NTL / WebAPI** | TCP `80` | `back-end` (Python) | Melayani `GateInfo.php`, `/VT088-U1/webapi/`, `/VT088-U1/flow/`, avatar, & telemetri |
| **HTTPS Probe / TLS** | TCP `443` | `back-end` (Python) | Kompatibilitas TLS 1.0–1.2 PS3 (`certs/server.crt`, `certs/server.key`) |
| **Internal & Admin API** | TCP `5739` | `back-end` (Python) | Menyuplai data JSON *real-time* (status, konsol, billing PSN, kontrol daya, log) ke Laravel |
| **Konami NCL Gate/Menu** | TCP `12000` | `back-end` (Python) | Gerbang utama `GATE`, `ACCOUNT`, `MENU`, Friendly Match, Quick Match, Division, & Competition |
| **STUN & GameRelay** | UDP `3478`, `3479`, `5740` | `back-end` (Python) | Resolusi NAT & relay P2P (1v1 maupun Team Play) |
| **PES P2P Game Traffic** | UDP `3658`, `5730`, `5731` | Konsol PS3 (P2P) | Komunikasi langsung antar-PS3 selama pertandingan berlangsung |
| **Portal Publik & Dashboard** | TCP `8080` | `front-end` (Laravel) | Website informasi pemain (publik) & panel kontrol pengelola |

---

## 3. Detail Back-End (`back-end/` — Python Core Server)

### A. Fitur Utama & Protokol PS3
* **Target Game:** Pro Evolution Soccer 2018 (`BLUS31612`, Patch `1.05.02`).
* **Kriptografi & Wire NCL Akurat:** Repeating XOR mask `5b 9f 2e 64`, 448-bit Big-Endian Blowfish-ECB, MD5 `header8_plus_cipher`, urutan header 9-byte `>IIB` bebas `CODE:UQOW108`, `COMPOUND` chunking `1040B`, dan MessagePack v4 RAW-only.
* **Mode Online yang Didukung:**
  * **Team Play Lobby (hingga 22 pemain)** — room terisolasi dari Friendly Match, dengan GameRelay UDP `3479`.
  * **Friendly Match Lobby (`OC_FREE`)** — pembuatan room, kunci sandi, sinkronisasi pemain *real-time*, dan P2P match.
  * **Quick Match** — antrean *matchmaking* otomatis terisolasi dari Friendly Match.
  * **Online Division (`OC_RANK`) & Online Competition (`COMPE`)** — profil divisi, daftar turnamen, registrasi tim, dan pemisahan antrean *matchmaking* per mode.
* **Sistem Free Trial 12 Jam & Billing ID PSN (`game/subscription_store.py`):**
  * Pemain baru otomatis mendapat kuota **Free Trial 12 Jam** saat pertama masuk menu Online.
  * Saat masa aktif habis atau akun diblokir, server otomatis menampilkan pengumuman di layar TV PS3 (`CMD_GET_URGENT_ANNOUNCEMENT`), menolak pembuatan/masuk room (`ERR_AUTH`), dan memutus koneksi aktif di Gate TCP `12000`.
* **Database SQLite WAL (`data/pes2018_rental.db`) & Single-File Error Tracker (`logs/error_tracker.log`):** Bebas *database lock* saat diakses bersamaan oleh server Python dan dashboard Laravel.

### B. Endpoint HTTP API Internal (`Port 5739`)
* `GET /api/admin/overview` — Ringkasan penuh status server, uptime, kesehatan 5 port, statistik pemain/room, & log terbaru.
* `GET /api/admin/consoles` — Daftar konsol PS3 aktif di Gate `12000`, kamar Friendly Match, dan antrean Quick Match.
* `GET /api/admin/subscriptions` & `POST /api/admin/subscriptions` — Data serta aksi kelola Trial 12 Jam, perpanjangan paket langganan (`grant`), pemblokiran & *auto-kick* (`block` / `kick`), serta pengaturan global billing (`update_settings`).
* `POST /api/admin/power` — Endpoint *graceful shutdown* khusus `127.0.0.1` + `secret_key` internal untuk tombol kontrol daya dashboard.
* `GET /api/admin/logs?limit=30` — Hasil parsing insiden terbaru dari `logs/error_tracker.log`.
* `GET /api/profile` & `POST /api/profile` — CRUD profil formasi & klub favorit pemain di SQLite.

---

## 4. Detail Front-End (`front-end/` — Portal Publik & Dashboard Pengelola)

### A. Portal Publik Pemain (Tanpa Login)
Pemain PS3 tidak memerlukan akun website dan dapat langsung mengakses 3 menu publik:
1. **Status Server (`/`):** Menampilkan apakah server sedang **Menyala Normal**, **Mengalami Gangguan Ringan**, atau **Sedang Mati**, dilengkapi indikator **Kondisi Keramaian**, jumlah pemain online, jumlah room menunggu lawan, pertandingan aktif, serta salin cepat IP Primary DNS *(tanpa pernah menampilkan alamat IP pemain)*.
2. **Panduan Sambung (`/panduan`):** Panduan langkah demi langkah (11 langkah) mengatur DNS manual di konsol PS3 beserta cara mengembalikan PS3 ke internet normal.
3. **Cek Billing PSN (`/cek-billing`):** Menu pencarian khusus (*exact match* ID PSN) tanpa daftar akun terbuka. Hasil pencarian murni hanya menampilkan **Nama Akun PSN** dan **Sisa Waktu** demi menjaga privasi seluruh pemain.

### B. Sistem Akun Pengelola & Pembagian Hak Akses (`Super Admin` vs `Admin`)
Pendaftaran akun publik (`/register`) ditutup permanen. Akun pengelola terbagi menjadi dua peran:

| Wewenang / Fitur Dashboard | Super Admin | Admin |
| :--- | :---: | :---: |
| **Menyalakan Server (`Start`)** saat server mati *(mis. sehabis mati listrik tanpa UPS)* | Bisa | **Bisa** |
| **Mematikan (`Stop`) & `Restart` Server** saat server sedang menyala | Bisa | **Tidak Bisa** |
| **Membuka Akun PSN yang Habis Billing (`Expired`) & Menambah Paket Durasi Baru** | Bisa | **Bisa** |
| **Memblokir / Kick Akun PSN, Membuka Blokir Super Admin, & Paket `VIP Tanpa Batas`** | Bisa | **Tidak Bisa** |
| **Mengubah Pengaturan Global Billing** *(saklar billing, jam trial, teks kontak WA)* | Bisa | **Tidak Bisa** |
| **Kelola Akun Pengelola (`/accounts`)** *(buat akun baru, reset password staf, ubah peran, hapus)* | Bisa | **Tidak Bisa** |
| **Ganti Password Akun Sendiri (`/settings/security`)** | Bisa | **Bisa** |
| **Pantau Lobi (`/lobbies`), Profil (`/players`), Log Error (`/logs`), & Panduan (`/guide`)** | Bisa | **Bisa** |

### C. Mode Data `mock` vs `live` & Ketahanan Sistem
* **`PES_DASHBOARD_DATA_MODE=mock`:** (opsional, bukan default) Mode simulasi tampilan & pengujian otomatis tanpa harus menyalakan server Python.
* **`PES_DASHBOARD_DATA_MODE=live`:** Pembaruan *real-time* otomatis ke `http://127.0.0.1:5739`. Apabila mesin server Python sedang mati, website tetap berjalan normal tanpa *Error 500*, membaca *fallback* dari SQLite & `logs/error_tracker.log`, serta menyediakan tombol hijau **Nyalakan Server PES 2018**.

---

## 5. Cara Menjalankan, Deploy, & Menguji Proyek

### A. Menjalankan Core Server (`back-end/`)
```bash
cd back-end

# 1. Jalankan suite pengujian Python (19 unit & integration test)
python3 -m unittest tests/verify_pes2018.py -v

# 2. (Khusus Ubuntu / VPS — Cukup 1x) Pasang systemd, buka port UFW, & set IP Publik VPS untuk pemain luar
sudo bash setup_power_ubuntu.sh 103.127.133.14

# Atau jalankan manual di terminal (mendukung flag --public-ip 103.127.133.14)
sudo python3 core/server.py --public-ip 103.127.133.14
```

### B. Menjalankan Portal & Web Dashboard (`front-end/`)
Pastikan sudah terpasang **PHP 8.3+** (`pdo_sqlite`, `mbstring`, `curl`), **Composer**, dan **Node.js 20+**:
```bash
cd front-end

# 1. Instalasi awal (cukup sekali)
composer install
cp .env.example .env
php artisan key:generate
php artisan migrate --seed
npm install && npm run build

# 2. Jalankan website di Port 8080
php artisan serve --host=0.0.0.0 --port=8080
```

* **Akses Browser:** `http://localhost:8080` atau `http://<IP-SERVER>:8080`
* **Akun Awal (Seeder / Perintah Reset `php artisan pes:reset-admin`):**
  * **Super Admin:** `admin@g442.local` / kata sandi awal `password`
  * **Admin:** `operator@g442.local` / kata sandi awal `password`
  * **DNS PS3 (Primary):** `103.127.133.14` • **Secondary:** `8.8.8.8` — atur via `PES_SERVER_LAN_IP` di `front-end/.env`
* **Menjalankan Suite Pengujian Front-End (36 Test Pest):**
  ```bash
  php vendor/bin/pest
  ```

### C. Langkah Update Cepat Setelah `git pull` di PC Server
Setiap menarik pembaruan kode terbaru di PC server:
```bash
git pull

cd front-end
php artisan migrate --force
npm run build
php artisan optimize:clear
```
