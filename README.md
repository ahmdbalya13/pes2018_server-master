# PES 2018 (PS3) Server & Web Dashboard — PES REBORN SERVER INDONESIA

Sistem server lengkap beserta portal publik pemain dan dashboard web pengelola untuk **Pro Evolution Soccer 2018 (PS3 US `BLUS31612`, Patch `1.05.02`)**. Memungkinkan konsol PS3 terhubung melalui pengaturan DNS untuk masuk ke menu **Online** (**Team Play `11v11` / `11vCOM`**, **Friendly Match `1v1`**, **Quick Match**, **Online Division `OC_RANK`**, & **Online Competition `COMPE`**), dilengkapi sistem **Free Trial 12 Jam, Self-Service Billing QRIS + Approval Admin**, **Portal Berita & Teks Berjalan**, kontrol daya **Nyala/Mati/Restart Server** dari browser, serta pembagian hak akses **Super Admin & Admin**.

Proyek ini terbagi menjadi dua bagian utama yang saling terintegrasi:
1. **`back-end/` (Python Core Server):** Menangani seluruh protokol jaringan PS3 (DNS Redirector UDP/TCP `53`, HTTP NTL/WebAPI `80`, TLS 1.0–1.2 PS3 `443`, STUN P2P & GameRelay UDP `3479`, enkripsi Konami NCL Gate TCP `12000`, SQLite WAL untuk profil & billing PSN, serta Internal Admin API `5739`).
2. **`front-end/` (Laravel + Livewire + Flux UI Web Portal & Dashboard):** Berjalan di **Port `8080`** (atau di balik reverse proxy Nginx/Cloudflare HTTPS) dengan dua area terpisah:
   * **Portal Publik Pemain (Tanpa Login):** Memantau kondisi & keramaian server secara *real-time*, membaca teks berjalan & **Portal Berita**, mengikuti panduan setting DNS PS3 + tautan unduh file PES 2018 PS3, mengecek & mengajukan perpanjangan **Billing PSN via QRIS**, serta tombol bergabung **Grup WhatsApp Komunitas**.
   * **Dashboard Pengelola (`/login` — `Super Admin` & `Admin`):** Mengontrol daya mesin server, memantau room & konsol PS3 aktif, mengelola & menyetujui order billing PSN + upload gambar QRIS + atur harga paket, mengelola berita (judul, teks berjalan, deskripsi, & gambar), menerjemahkan log gangguan, serta mengelola akun staf.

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
│   │   ├── server.py                             # Entrypoint utama (HTTP 80, API 5739, DNS 53, STUN+GameRelay, Gate 12000)
│   │   ├── gate_server.py                        # Server TCP 12000 (NCL framing, reassembly, push dispatcher, kick_ip)
│   │   ├── ncl_rpc_handlers.py                   # Handler RPC GATE / ACCOUNT / MENU / Team Play / Friendly / Quick / Division / Compe
│   │   └── error_tracker.py                      # Logger terpusat 1 file (logs/error_tracker.log) & parser log API
│   ├── game/
│   │   ├── lobby_manager.py                      # State lobby Friendly Match / Quick Match
│   │   ├── match_manager.py                      # State pertandingan & koordinasi match
│   │   ├── profile_store.py                      # Penyimpanan profil pemain SQLite (mode WAL)
│   │   └── subscription_store.py                 # Sistem Free Trial 12 Jam, paket langganan ID PSN, & blacklist SQLite
│   ├── network/
│   │   ├── ncl_codec.py                          # Codec Konami NCL (XOR, MD5, Blowfish-ECB, zlib, COMPOUND, MsgPack)
│   │   ├── dns_server.py                         # DNS server UDP & TCP 53 (split-horizon LAN/Public)
│   │   ├── stun_server.py                        # STUN server UDP 3478, 3479 (multiplexed dengan GameRelay), & 5740
│   │   ├── gamerelay_server.py                   # Handler UDP 3479 GameRelay Team Play (wire XOR codec, 7B->259B, timed S->C)
│   │   ├── gamerelay_session1_data.py            # 191 paket S->C ber-timestamp (0–10 detik) terverifikasi untuk handshake Team Play
│   │   └── packet_decoder.py                     # Klasifikasi frame TCP masuk (NCL / TLS / HTTP / Unknown)
│   ├── tests/
│   │   └── verify_pes2018.py                     # Suite unit & integration test Python (28 skenario end-to-end)
│   ├── tools/
│   │   ├── ncl_inspector.py                      # Utilitas decode/inspect frame NCL dari hex atau JSONL
│   │   └── pcap_traffic_viewer.py                # Viewer traffic PCAP (HTTP + NCL terdekripsi)
│   ├── logs/                                     # Folder log runtime (error_tracker.log, server.pid, *.jsonl)
│   ├── data/                                     # Database SQLite runtime (pes2018_rental.db)
│   ├── setup_power_ubuntu.sh                     # Installer 1x jalan systemd & sudoers terbatas untuk tombol daya web
│   ├── KONTEKS_RISET_PORT_12000.md               # Catatan riset mendalam protokol TCP port 12000
│   ├── PANDUAN_PS3_DNS.md                        # Panduan tertulis pengaturan DNS pada konsol PS3
│   └── CHANGELOG.md                              # Riwayat perubahan server Python
│
├── front-end/                                    # Portal Publik & Dashboard Pengelola (Laravel + Livewire + Flux UI)
│   ├── app/
│   │   ├── Http/Middleware/
│   │   │   └── EnsureSuperAdmin.php              # Middleware pengunci halaman khusus Super Admin (/accounts)
│   │   ├── Livewire/
│   │   │   ├── PublicServerStatus.php            # Halaman publik Status & Keramaian Server (/)
│   │   │   ├── PublicNewsPortal.php              # Portal Berita publik & detail berita (/berita)
│   │   │   ├── PublicBillingCheck.php            # Cek Billing PSN & pengajuan perpanjangan QRIS (/cek-billing)
│   │   │   ├── ServerOverview.php                # Halaman admin Beranda, Status, & Kontrol Daya Server (/dashboard)
│   │   │   ├── LobbiesMonitor.php                # Halaman admin Konsol PS3 & Room Lobi (/lobbies)
│   │   │   ├── PsnSubscriptions.php              # Halaman admin Langganan PSN, Order QRIS, Harga Paket, & Approval (/subscriptions)
│   │   │   ├── NewsManager.php                   # Halaman admin CRUD Berita, Teks Berjalan, & Upload Gambar (/news)
│   │   │   ├── PlayerProfiles.php                # Halaman admin Profil Pemain (/players)
│   │   │   ├── ErrorDiagnostics.php              # Halaman admin Pantauan Error & Diagnostik (/logs)
│   │   │   └── AdminAccounts.php                 # Halaman khusus Super Admin Kelola Akun Pengelola (/accounts)
│   │   ├── Models/
│   │   │   ├── User.php                          # Model akun pengelola ('super_admin' & 'admin')
│   │   │   ├── ServerNews.php                    # Model berita & teks berjalan dashboard publik
│   │   │   ├── BillingConfig.php                 # Model konfigurasi harga paket (7/30/90 hari) & gambar QRIS
│   │   │   └── BillingOrder.php                  # Model pengajuan order billing mandiri pemain (pending/approved/rejected)
│   │   ├── Providers/
│   │   │   └── AppServiceProvider.php            # Auto URL::forceScheme('https') di balik Cloudflare / reverse proxy
│   │   └── Services/
│   │       └── PesServerDataService.php          # Jembatan data satu pintu ('mock' vs 'live', kontrol daya, fallback SQLite/log)
│   ├── bootstrap/
│   │   └── app.php                               # Konfigurasi routing & trustProxies(at: '*') untuk Livewire HTTPS
│   ├── config/
│   │   ├── app.php                               # Konfigurasi aplikasi & zona waktu Asia/Jakarta
│   │   ├── database.php                          # Konfigurasi SQLite dengan mode WAL & busy_timeout 5000ms
│   │   ├── fortify.php                           # Autentikasi Email & Password (/login, registrasi publik ditutup)
│   │   └── services.php                          # Konfigurasi API Python & driver kontrol daya (pes_server)
│   ├── database/
│   │   ├── migrations/                           # Migrasi users (+role), passkeys, server_news, billing_configs, billing_orders
│   │   └── seeders/DatabaseSeeder.php            # Seeder akun awal (admin@g442.local & operator@g442.local)
│   ├── public/
│   │   ├── images/                               # Logo & background web (background web.PNG, logo)
│   │   └── build/                                # Aset CSS/JS hasil kompilasi Vite (npm run build)
│   ├── resources/views/
│   │   ├── components/public-layout.blade.php    # Layout publik (navbar, berita berjalan, tombol JOIN GRUP WHATSAPP, footer)
│   │   ├── layouts/app/sidebar.blade.php         # Sidebar dashboard pengelola, pintasan Ganti Password, & saklar tema
│   │   ├── livewire/*.blade.php                  # Tampilan komponen interaktif Livewire
│   │   ├── pages/public/*.blade.php              # Halaman publik Berita, Panduan DNS + Download PES, & Cek Billing
│   │   └── pages/server/*.blade.php              # Halaman operasional dashboard pengelola
│   ├── routes/
│   │   ├── web.php                               # Rute publik (/, /berita, /panduan, /cek-billing) & rute admin terproteksi
│   │   └── settings.php                          # Rute profil, ganti password (/settings/security), & tema tampilan
│   ├── tests/
│   │   └── Feature/DashboardTest.php             # Suite pengujian otomatis Pest
│   ├── .env.example                              # Template environment Laravel & koneksi server PES 2018
│   ├── DOKUMENTASI_FRONTEND.md                   # Panduan teknis, peta halaman, & UI style guide Front-End
│   ├── KONTRAK_API_BACKEND.md                    # Kontrak integrasi JSON antara Laravel dan Server Python
│   └── CHANGELOG.md                              # Riwayat rilis fitur Front-End
│
├── DOKUMENTASI_TEAM_PLAY_PES2018.md              # Dokumentasi teknis mendalam riset & implementasi Team Play (11v11 / 11vCOM)
└── README.md                                     # Dokumentasi utama proyek ini
```

---

## 2. Arsitektur & Peta Pembagian Port (Anti-Bentrok)

> **Aturan Penting:** Port `80` dan `443` **wajib dikuasai oleh `back-end` (Python)** karena konsol PS3 memanggil `/ntl/api/GateInfo.php` di port `80` saat login. Website `front-end` dijalankan di **Port `8080`** (atau di-proxy lewat Nginx/Cloudflare Tunnel ke domain publik tanpa mengambil alih port `80` milik PS3).

| Layanan | Protokol / Port | Komponen | Fungsi |
| :--- | :--- | :--- | :--- |
| **DNS Redirector** | UDP & TCP `53` | `back-end` (Python) | Mengarahkan domain Konami dari PS3 ke IP server (split-horizon LAN / Publik VPS) |
| **HTTP NTL / WebAPI** | TCP `80` | `back-end` (Python) | Melayani `GateInfo.php`, `/VT088-U1/webapi/`, `/VT088-U1/flow/`, avatar, & telemetri |
| **HTTPS Probe / TLS** | TCP `443` | `back-end` (Python) | Kompatibilitas TLS 1.0–1.2 PS3 (`certs/server.crt`, `certs/server.key`) |
| **Internal & Admin API** | TCP `5739` | `back-end` (Python) | Menyuplai data JSON *real-time* (status, konsol, billing PSN, kontrol daya, log) ke Laravel |
| **Konami NCL Gate/Menu** | TCP `12000` | `back-end` (Python) | Gerbang utama `GATE`, `ACCOUNT`, `MENU`, Team Play, Friendly Match, Quick Match, Division, & Competition |
| **STUN & GameRelay** | UDP `3478`, `3479`, `5740` | `back-end` (Python) | Resolusi NAT & GameRelay UDP `3479` (handshake `7B -> 259B` untuk Team Play) |
| **PES P2P Game Traffic** | UDP `3658`, `5730`, `5731` | Konsol PS3 (P2P) | Komunikasi langsung antar-PS3 selama pertandingan berlangsung |
| **Portal Publik & Dashboard** | TCP `8080` | `front-end` (Laravel) | Website informasi pemain (publik) & panel kontrol pengelola (`/login`) |

---

## 3. Detail Back-End (`back-end/` — Python Core Server)

### A. Fitur Utama & Protokol PS3
* **Target Game:** Pro Evolution Soccer 2018 (`BLUS31612`, Patch `1.05.02`).
* **Kriptografi & Wire NCL Akurat:** Repeating XOR mask `5b 9f 2e 64`, 448-bit Big-Endian Blowfish-ECB, MD5 `header8_plus_cipher`, header 9-byte `>IIB` bebas `CODE:UQOW108`, `COMPOUND` chunking `1040B`, dan MessagePack v4 RAW-only.
* **Mode Online yang Didukung:**
  * **Team Play Lobby (`MULTI` — 11v11 / 11vCOM, hingga 22 pemain):**
    * Tracking `CMD_JOIN_ONLINE_MODE` / `CMD_LEAVE_ONLINE_MODE`, `CMD_GET_GAMERELAY` (`game_sycom: 'P2P'`, `sg_identifier: ''`, nested `gamerelay` ke UDP `3479`), dan `CMD_GET_SERVER_ENV` dengan `KeyExchangeEncryptionKey` berbentuk array 16 integer (`PESSERVERKEY2018`).
    * Multiplexing `GameRelayHandler` di UDP `3479` bersama STUN dengan codec wire backwards cumulative XOR, respon KeyExchange `7B → 259B`, dan pacing 191 paket `S->C` ber-timestamp (`0..10s`).
    * Detail lengkap riset & pengembangan lanjutan tersedia di [DOKUMENTASI_TEAM_PLAY_PES2018.md](DOKUMENTASI_TEAM_PLAY_PES2018.md).
  * **Friendly Match Lobby (`OC_FREE`):**
    * Pembuatan room, simpan pengaturan *General Match Settings* (`CMD_SET_GAMEENV` raw nested MsgPack blob), kunci sandi, undangan teman (joiner tidak auto-start sampai menekan *To Match*), serta reset status room otomatis saat `CMD_SEND_GAME_RESULT` / `CMD_LEAVE_GAME` / `CMD_CHANGE_GAMEPHASE(WAIT)` agar rematch tidak tersangkut status *"sedang ada pertandingan berlangsung"*.
  * **Quick Match (`OC_QUICK`):** Antrean *matchmaking* otomatis terisolasi dari Friendly Match.
  * **Online Division (`OC_RANK`) & Online Competition (`COMPE`):** Profil divisi, push `CMD_WATCH_MATCHING (SEARCHING)` saat menunggu lawan di `OC_RANK`, daftar turnamen, registrasi tim, dan pemisahan antrean per mode.
* **Sistem Free Trial 12 Jam & Billing ID PSN (`game/subscription_store.py`):**
  * Pemain baru otomatis mendapat kuota **Free Trial 12 Jam** saat pertama masuk menu Online.
  * Pemisahan status online per akun PSN (mencegah badge online bocor antar-akun yang berbagi IP/Wi-Fi yang sama).
  * Saat masa aktif habis atau akun diblokir, server otomatis menampilkan pengumuman di layar TV PS3 (`CMD_GET_URGENT_ANNOUNCEMENT`), menolak pembuatan/masuk room (`ERR_AUTH`), dan memutus koneksi aktif di Gate TCP `12000`.
* **Database SQLite WAL (`data/pes2018_rental.db`) & Single-File Error Tracker (`logs/error_tracker.log`):** Bebas *database lock* saat diakses bersamaan oleh server Python dan dashboard Laravel.

### B. Endpoint HTTP API Internal (`Port 5739`)
* `GET /api/admin/overview` — Ringkasan penuh status server, uptime, kesehatan layanan, statistik pemain/room, & log terbaru.
* `GET /api/admin/consoles` — Daftar konsol PS3 aktif di Gate `12000`, kamar Friendly/Team Play, dan antrean matchmaking.
* `GET /api/admin/subscriptions` & `POST /api/admin/subscriptions` — Data serta aksi kelola Trial 12 Jam, perpanjangan paket langganan (`grant`), pemblokiran & *auto-kick* (`block` / `kick`), serta pengaturan global billing (`update_settings`).
* `POST /api/admin/power` — Endpoint *graceful shutdown* khusus `127.0.0.1` + `secret_key` internal untuk tombol kontrol daya dashboard.
* `GET /api/admin/logs?limit=30` — Hasil parsing insiden terbaru dari `logs/error_tracker.log`.
* `GET /api/profile` & `POST /api/profile` — CRUD profil formasi & klub favorit pemain di SQLite.

---

## 4. Detail Front-End (`front-end/` — Portal Publik & Dashboard Pengelola)

### A. Portal Publik Pemain (Tanpa Login)
Tombol login admin sengaja **disembunyikan** dari navigasi publik (akses langsung admin melalui `/login`). Pemain PS3 dapat langsung mengakses 4 menu publik:
1. **Status Server (`/`):** Kondisi server *real-time*, indikator keramaian, salin cepat IP Primary & Secondary DNS (identik), teks berjalan berita di bagian atas, ringkasan Portal Berita terbaru, serta tombol **JOIN GRUP WHATSAPP** komunitas di bagian paling bawah.
2. **Berita (`/berita`):** Portal berita bergaya media berita lengkap dengan tag kategori (`INFO`, `EVENT`, `PENTING`, `MAINTENANCE`), gambar unggahan admin, dan deskripsi lengkap.
3. **Panduan DNS (`/panduan`):** Panduan langkah demi langkah setting DNS manual di konsol PS3 dilengkapi tombol **Download File PES 2018 PS3** (Google Drive).
4. **Cek Billing PSN (`/cek-billing`):** Pencarian pribadi (*exact match* ID PSN) untuk melihat sisa waktu aktif **sekaligus form pengajuan perpanjangan paket mandiri** (7/30/90 hari) yang langsung menampilkan nominal harga dan gambar **QRIS** untuk menunggu verifikasi/approval admin.

### B. Sistem Akun Pengelola & Pembagian Hak Akses (`Super Admin` vs `Admin`)
Pendaftaran akun publik (`/register`) ditutup permanen. Akses login pengelola melalui `/login`:

| Wewenang / Fitur Dashboard | Super Admin | Admin |
| :--- | :---: | :---: |
| **Menyalakan Server (`Start`)** saat server mati | Bisa | **Bisa** |
| **Mematikan (`Stop`) & `Restart` Server** saat server menyala | Bisa | **Tidak Bisa** |
| **Kelola & Approve Order Billing QRIS / Tambah Paket Durasi PSN** | Bisa | **Bisa** |
| **Memblokir / Kick Akun PSN, Paket `VIP Tanpa Batas`, & Pengaturan Harga/QRIS** | Bisa | **Tidak Bisa** |
| **CRUD Berita, Teks Berjalan, & Upload Gambar (`/news`)** | Bisa | **Bisa** |
| **Kelola Akun Pengelola (`/accounts`)** *(buat, reset password, ubah peran, hapus)* | Bisa | **Tidak Bisa** |
| **Ganti Password Akun Sendiri (`/settings/security`)** | Bisa | **Bisa** |
| **Pantau Lobi (`/lobbies`), Profil (`/players`), Log Error (`/logs`), & Panduan (`/guide`)** | Bisa | **Bisa** |

### C. Ketahanan HTTPS / Cloudflare & SQLite
* **`bootstrap/app.php`:** Dilengkapi `$middleware->trustProxies(at: '*')`.
* **`AppServiceProvider.php`:** Otomatis memanggil `URL::forceScheme('https')` saat berjalan di balik Cloudflare (`CF-Visitor`), reverse proxy (`X-Forwarded-Proto: https`), `APP_URL=https://...`, atau `APP_ENV=production` — mencegah error *Mixed Content* pada aksi CRUD Livewire (`/livewire-.../update`).
* **`config/database.php`:** SQLite menggunakan `journal_mode=WAL` dan `busy_timeout=5000` agar polling dashboard tidak bentrok dengan CRUD.

---

## 5. Cara Menjalankan, Deploy, & Pindah VPS / Hosting

### A. Menjalankan Core Server (`back-end/`)
```bash
cd back-end

# 1. Jalankan suite pengujian Python (28 unit & integration test)
python3 -m unittest tests/verify_pes2018.py -v

# 2. (Khusus Ubuntu / VPS — Cukup 1x) Pasang systemd, buka port UFW, & set IP Publik VPS
sudo bash setup_power_ubuntu.sh <IP_PUBLIK_VPS>
sudo ufw allow 3479/udp

# 3. Atau jalankan manual di terminal:
# Mode VPS (publik):
sudo python3 core/server.py --public-ip <IP_PUBLIK_VPS>

# Mode PC Server LAN lokal (contoh 192.168.1.10 tanpa menyentuh VPS):
sudo env PES_LOCAL_IP=192.168.1.10 PES_PUBLIC_IP= python3 core/server.py
```

### B. Menjalankan Portal & Web Dashboard (`front-end/`)
Pastikan sudah terpasang **PHP 8.3+** (`php-sqlite3`, `mbstring`, `curl`), **Composer**, dan **Node.js 20+**:
```bash
cd front-end

# 1. Instalasi awal (cukup sekali)
composer install
cp .env.example .env
# Edit .env: sesuaikan APP_URL (https://domain-anda), PES_SERVER_LAN_IP, PES_SERVER_API_URL
touch database/database.sqlite
php artisan key:generate
php artisan migrate --seed
npm install && npm run build

# 2. Jalankan website di Port 8080 (lokal) atau melalui Nginx + PHP-FPM (VPS)
php artisan serve --host=0.0.0.0 --port=8080
```

* **Akses Portal Publik:** `http://localhost:8080` atau `https://<domain-anda>`
* **Akses Login Admin:** `https://<domain-anda>/login`
* **Akun Awal (Seeder / Reset via `php artisan pes:reset-admin`):**
  * **Super Admin:** `admin@g442.local` / kata sandi awal `password`
  * **Admin:** `operator@g442.local` / kata sandi awal `password`
* **Menjalankan Suite Pengujian Front-End:**
  ```bash
  php vendor/bin/pest
  ```

### C. Checklist Wajib Setiap Kali Pindah VPS / Hosting Baru
File database SQLite (`front-end/database/database.sqlite` dan `back-end/data/pes2018_rental.db`) sengaja di-ignore Git. Setiap kali deploy ke VPS/hosting baru, jalankan urutan ini agar login dan seluruh CRUD langsung berjalan lancar:

```bash
cd ~/pes2018_server-master/front-end

# 1. Pastikan ekstensi SQLite PHP terpasang
sudo apt install -y php-sqlite3

# 2. Siapkan database SQLite, APP_KEY, migrasi, & akun admin awal
touch database/database.sqlite
php artisan key:generate --force
php artisan migrate --seed --force

# 3. Pastikan izin baca+tulis milik web server (www-data) & bersihkan cache
sudo chown -R www-data:www-data database storage bootstrap/cache
sudo chmod -R 775 database storage bootstrap/cache
sudo -u www-data php artisan optimize:clear
```

*(Jika ingin membawa data dari VPS lama, salin file `front-end/database/database.sqlite` dan `back-end/data/pes2018_rental.db` ke VPS baru lalu jalankan langkah #3 di atas.)*

### D. Langkah Update Cepat Setelah `git pull` di Server Linux
```bash
cd ~/pes2018_server-master
sudo chown -R $USER:$USER ~/pes2018_server-master
git fetch origin
git pull origin Testing   # atau branch main sesuai deployment Anda

# Restart backend Python agar perubahan kode aktif
sudo pkill -f "core/server.py"
# lalu nyalakan kembali core/server.py atau: sudo systemctl restart pes2018

# Update front-end Laravel
cd front-end
sudo chown -R www-data:www-data database storage bootstrap/cache
sudo chmod -R 775 database storage bootstrap/cache
sudo -u www-data php artisan migrate --force
sudo -u www-data php artisan optimize:clear
```
