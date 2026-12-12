# Changelog Front-End (Operator Web Dashboard)

Seluruh perubahan penting pada antarmuka web monitoring **PES PS3 INDONESIA — PES 2018 Server** (`front-end/`) dicatat pada dokumen ini.

---

## [1.5.0] - 2026-12-10

### Changed
- **Revisi Desain, Tata Letak, & Keterbacaan Dashboard G442:**
  - **P1 — Satu Sumber Data IP DNS & Hapus Duplikasi Sidebar:** Menyatukan sumber IP Primary DNS PS3 melalui `PesServerDataService::getPrimaryDnsIp()` di seluruh halaman (`/dashboard`, `/`, `/guide`, `/panduan`) dan menghapus kotak duplikat Primary DNS dari `layouts/app/sidebar.blade.php`.
  - **P2 — Tata Letak Mengikuti Kepentingan (Kondisi → Aktivitas → Detail Teknis):** Menyusun kartu status server secara vertikal (*status → judul → info game → tombol*), meringkas 4 kartu statistik menjadi satu baris horizontal pendek, menaikkan **Daftar Room** dan **Catatan & Peringatan Terbaru** ke atas status port, serta mengganti 5 kartu port besar menjadi baris **Status Port** ringkas (`5/5 aktif`) yang hanya memunculkan detail saat ada port bermasalah.
  - **P2 — Peran Warna Semantik & Kontras ≥ 4,5:1:** Memisahkan peran warna (**Biru** tautan/tombol utama/menu aktif, **Hijau** status server & port normal, **Kuning** peringatan, **Merah** error & aksi berbahaya, **Abu-abu** informasi netral & ikon dekoratif), mengubah tombol **Matikan Server** menjadi *outline* merah (merah penuh hanya di dialog konfirmasi), menyertakan teks/ikon pada setiap status, dan mencerahkan teks abu-abu kecil (`text-zinc-600 dark:text-zinc-300`).
  - **P3 — Perapian Teks & Label:** Mengganti `Live Auto-Refresh (3d)` menjadi **`Auto-refresh 3 dtk`**, `Aktif Baru menyala` menjadi **`Baru saja menyala`**, `Room Lobi Aktif` (panel bawah) menjadi **`Daftar Room`**, dan 5 badge `"Normal"` menjadi titik hijau dengan ringkasan **`5/5 aktif`**.
- **Mode Data `live` sebagai Default Bawaan:** Mengubah seluruh nilai default `PES_DASHBOARD_DATA_MODE` dari `mock` menjadi `live` pada `.env.example`, `config/services.php`, `PesServerDataService.php`, dan `setup_power_ubuntu.sh` agar instalasi baru di server/VPS langsung terhubung ke mesin server Python tanpa perlu edit `.env` manual.

---

## [1.4.0] - 2026-12-09

### Changed
- **Penyederhanaan Tampilan & Tema Biru (Portal Publik & Dashboard Pengelola):**
  - Mengubah seluruh palet aksen utama dari hijau menjadi **Biru (`blue-600` / `blue-500`)** baik di `app.css` (aksen Flux UI) maupun seluruh komponen Portal Publik dan Dashboard Pengelola.
  - Menghapus paragraf deskripsi panjang yang berulang di header halaman dan kartu komponen agar antarmuka lebih padat dan fokus.
  - Menambahkan & menonjolkan metrik prioritas **Sedang Mengantri (`queued_players`)** berdampingan dengan **Status Server**, **Pemain Terhubung**, dan **Pertandingan Berjalan** di beranda publik maupun dashboard admin.

---

## [1.3.0] - 2026-12-09

### Added
- **Sistem Peran `Super Admin` & `Admin` + Kelola Akun (`/accounts`):**
  - Pembagian hak akses: **Admin** dapat menyalakan server apabila mati mendadak (tanpa akses mematikan/restart) serta membuka/menambah masa aktif billing akun PSN yang habis (tanpa akses memblokir pemain atau membuka blokir Super Admin).
  - Halaman **Kelola Akun Pengelola** (`/accounts`) khusus **Super Admin** untuk membuat akun Admin baru, mereset password, mengubah peran, atau menghapus akun, ditambah pintasan langsung **Ganti Password** untuk seluruh akun.
- **Portal Publik Pemain Tanpa Login (`/`, `/panduan`, `/cek-billing`):**
  - Beranda publik real-time untuk mengecek apakah server menyala/bermasalah, tingkat keramaian pemain, serta panduan 11 langkah menyambungkan DNS PS3 tanpa login.
  - Menu khusus **Cek Billing PSN** (`/cek-billing`) berbasis pencarian tunggal (*exact match*) yang hanya menampilkan **Nama Akun PSN** dan **Sisa Waktu** tanpa menampilkan daftar akun lain maupun informasi sensitif.

---

## [1.2.0] - 2026-12-09

### Added
- **Kontrol Daya Server (Nyalakan, Matikan, & Restart dari Browser):**
  - Tombol hijau **Nyalakan Server PES 2018** pada banner merah ketika server mati, serta tombol **Restart Server** dan **Matikan Server** pada banner hijau di `/dashboard` (`ServerOverview`).
  - Modal konfirmasi keamanan sebelum mematikan/merestart server lengkap dengan peringatan otomatis apabila masih ada konsol PS3 yang terhubung atau pertandingan sedang berjalan.
  - Endpoint shutdown lokal `POST /api/admin/power` (dibatasi `127.0.0.1` + `secret_key`) dan pencatatan `logs/server.pid` di `back-end/core/server.py`.
  - Driver lintas platform di `PesServerDataService::controlServerPower()` (mendukung `systemctl` tanpa password di Ubuntu via `back-end/setup_power_ubuntu.sh` serta proses latar belakang PowerShell `Start-Process` di Windows).

---

## [1.1.0] - 2026-12-09

### Added
- **Manajemen Billing, Free Trial 12 Jam, & Langganan ID PSN (`/subscriptions`):**
  - Halaman operasional `PsnSubscriptions` untuk memantau masa aktif *Free Trial* 12 jam otomatis per ID PSN, memberikan paket langganan (`+12 Jam`, `7 Hari`, `30 Hari`, atau `VIP Tanpa Batas`), serta tombol **Blokir & Kick** seketika dari Gate TCP `12000`.
  - Pengaturan saklar fitur Billing, durasi jam trial gratis, dan pesan kontak WhatsApp Admin yang tampil langsung di layar pengumuman TV PS3 saat masa aktif habis.

---

## [1.0.0] - 2026-12-08

Rilis penuh pertama dashboard monitoring & operasional berbasis **Laravel 13 + Livewire 4 + Flux UI + Tailwind CSS v4** (Tahap 1 s/d Tahap 5).

### Added
- **Tahap 1 — Fondasi, Branding, & Kerangka Navigasi:**
  - Kustomisasi identitas **PES PS3 INDONESIA** dengan ikon game controller SVG (`components/app-logo-icon.blade.php` & `app-logo.blade.php`).
  - Konfigurasi standar berjalan di **Port `8080`** (`composer.json` & `.env.example`) agar tidak bentrok dengan Port `80` layanan login Konami NTL PS3.
  - Penataan ulang `layouts/app/sidebar.blade.php` menjadi 5 menu operasional berbahasa Indonesia lengkap dengan kartu pengingat **Primary DNS PS3** dan perpindahan halaman instan `wire:navigate`.
  - Halaman portal depan (`welcome.blade.php`), halaman login operator berbahasa Indonesia (`pages/auth/login.blade.php`), dan seeder akun default `operator@g442.local` (`DatabaseSeeder.php`).

- **Tahap 2 — Halaman Utama Beranda & Status Server (`/dashboard`):**
  - Komponen `ServerOverview` dengan banner status visual kontras tinggi (**Server Siap Digunakan** vs **Server Mati / Tidak Terjangkau** + panduan penanganan cepat operator).
  - Kartu **Primary DNS PS3** berukuran besar dengan fitur **Salin IP** sekali klik berbasis Alpine.js.
  - Empat kartu statistik cepat (Konsol PS3 Online, Room Lobi Aktif, Pertandingan Berjalan, Profil Pemain Rental), grid indikator lampu 5 layanan port inti (`53`, `80`, `12000`, `3478/5740`, `5739`), serta panel cuplikan room & peringatan terbaru.

- **Tahap 3 — Halaman Operasional Pendukung (`/lobbies`, `/players`, `/logs`, `/guide`):**
  - **Konsol PS3 & Room Lobi (`LobbiesMonitor`):** Kartu pertandingan 1v1 (*Tuan Rumah vs Penantang*), filter status room, indikator kunci sandi, tabel konsol PS3 aktif, panel antrean *Quick Match*, dan *empty state* bersih.
  - **Profil Pemain Rental (`PlayerProfiles`):** Tabel profil lokal SQLite bebas kredensial PSN, pencarian *real-time*, filter formasi, serta modal interaktif Tambah & Ubah Profil.
  - **Pantauan Error & Diagnostik (`ErrorDiagnostics`):** Penerjemah otomatis log teknis (`CODE:UQOW108`, `PORT_BIND_ERROR`, `PS3_ABNORMAL_DISCON`) menjadi langkah perbaikan bahasa sehari-hari, detail jejak log lipat (*collapsible*) untuk teknisi, dan Kamus Cepat Kode Error PS3.
  - **Panduan Setup DNS PS3 (`pages/server/guide.blade.php`):** Visualisasi 11 langkah pengaturan DNS manual di menu PS3, panduan kembali ke mode normal, dan tabel referensi port firewall.

- **Tahap 4 — Jembatan Integrasi Data & Live Polling:**
  - Pembuatan `App\Services\PesServerDataService` sebagai jembatan satu pintu dengan saklar mode `PES_DASHBOARD_DATA_MODE=mock` (simulasi desain UI) dan `live` (koneksi HTTP ke API Python `127.0.0.1:5739`).
  - Pemasangan `wire:poll.3s="pollRefresh"` untuk pembaruan data otomatis tanpa *reload* halaman.
  - Dokumen serah-terima integrasi untuk tim Back-End (`KONTRAK_API_BACKEND.md`).

- **Tahap 5 — Akurasi Protokol Nyata, UX Operator, & Uji Ketahanan:**
  - Penyelarasan deteksi fase pertandingan nyata protokol PS3 (`SETENV` / `DATASYNC` dan pasangan `quickmatch_pairs`) serta transparansi ruang lingkup P2P LAN.
  - Penambahan tombol pintas ganti tema **Terang / Gelap** 1-klik di header sidebar (desktop & mobile) serta kamus lokalisasi penuh Bahasa Indonesia (`lang/id.json`).
  - Mekanisme *crash resilience*: tetap berjalan tanpa *Error 500* saat server Python mati dan otomatis membaca catatan error terakhir dari file `../back-end/logs/error_tracker.log` di disk.
  - Suite pengujian otomatis lengkap menggunakan Pest (`tests/Feature/DashboardTest.php` — 30 test lulus).

### Changed
- Menonaktifkan opsi login *Passkey / WebAuthn* pada `config/fortify.php` dan `login.blade.php` agar login murni menggunakan Email & Kata Sandi yang kompatibel penuh dengan akses IP LAN lokal tanpa HTTPS.
