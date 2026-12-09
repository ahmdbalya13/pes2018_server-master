# Catatan Revisi & Perbaikan Keamanan — PES 2018 Server & Web Dashboard

Dokumen ini berisi catatan revisi dan perbaikan yang diperlukan berdasarkan hasil inspeksi kode sumber pada repositori `pes2018_server-master` (`back-end/` dan `front-end/`).

> **Catatan Metodologi:** Temuan pada dokumen ini diperoleh melalui inspeksi langsung terhadap kode sumber (`back-end/` dan `front-end/`) serta inspeksi skema database menggunakan REA MCP (`inspect_sqlite_database` pada `back-end/data/pes2018_rental.db`). Inspeksi `.pcap` via REA MCP (`inspect_pcap_capture`) belum dapat dijalankan karena `tshark`/`capinfos` tidak terpasang di `PATH`.

---

## Ringkasan Prioritas Perbaikan

| No | Prioritas | Komponen | Masalah Utama | File Terkait |
| :--- | :--- | :--- | :--- | :--- |
| 1 | **Kritis** | `back-end` (Python API) | Endpoint `/api/admin/*` dan `/api/profile` tanpa autentikasi & ter-bind ke `0.0.0.0` | `back-end/core/server.py` |
| 2 | **Tinggi** | `back-end` & `front-end` | *Hardcoded secret key* dan password *default seeder* yang lemah | `back-end/config/config.py`, `front-end/config/services.php`, `front-end/database/seeders/DatabaseSeeder.php` |
| 3 | **Sedang** | `back-end` (HTTP Server) | Tidak ada batas ukuran *request body* & validasi `Content-Length` di `_read_raw_body` | `back-end/core/server.py` |
| 4 | **Sedang** | `back-end` (DNS Server) | *Open DNS resolver* & pembuatan *thread-per-packet* tanpa batas pada UDP `53` | `back-end/network/dns_server.py` |
| 5 | **Rendah** | `back-end` (Konfigurasi/Git) | *Private key* TLS (`server.key`) & database SQLite (`pes2018_rental.db`) tersimpan di repositori; `.gitignore` root masih kosong | `back-end/certs/server.key`, `back-end/data/pes2018_rental.db`, `.gitignore` |
| 6 | **Sedang** | `back-end` (Deployment Linux) | Service `systemd` `pes2018.service` berjalan sebagai `User=root` | `back-end/setup_power_ubuntu.sh` |
| 7 | **Rendah** | `back-end` (Deployment Linux) | File sementara `/tmp/pes2018-panel.sudoers` memakai path tetap (bukan `mktemp`) | `back-end/setup_power_ubuntu.sh` |

---

## Detail Temuan & Langkah Perbaikan

### 1. [Kritis] Endpoint `/api/admin/*` dan `/api/profile` Tanpa Autentikasi di `0.0.0.0`
- **Lokasi:**
  - `back-end/core/server.py` (baris 532–589 untuk `GET`, baris 688–750 untuk `POST`, dan baris 853–860 untuk `create_server`)
- **Kondisi Saat Ini:**
  - Server HTTP Python di-bind ke `0.0.0.0:5739`, dan *request handler* yang sama juga digunakan untuk port `80` (`http80_srv`).
  - Hanya endpoint `POST /api/admin/power` (baris 752–762) yang membatasi akses dari `127.0.0.1` / `::1` dan memverifikasi `secret`.
  - Seluruh endpoint admin lainnya (`GET /api/admin/status`, `/api/admin/overview`, `/api/admin/consoles`, `/api/admin/subscriptions`, `/api/admin/logs`, `POST /api/admin/subscriptions` dengan aksi `grant`/`block`/`kick`/`delete`/`update_settings`, serta `GET/POST /api/profile`) **tidak memeriksa IP asal maupun token autentikasi**.
- **Risiko:**
  - Siapa pun di jaringan LAN/Wi-Fi yang sama (atau jaringan publik jika port `80` / `5739` terbuka) dapat memberikan langganan `unlimited`, memblokir/menendang pemain, mengubah konfigurasi billing, dan membaca log server.
- **Rekomendasi Perbaikan:**
  1. Tambahkan verifikasi token/secret (misalnya header `X-Admin-Secret` atau `Authorization: Bearer ...`) pada seluruh endpoint `/api/admin/*` dan `/api/profile`.
  2. Batasi akses endpoint admin hanya dari `127.0.0.1` / `::1` jika `front-end` Laravel berjalan di mesin yang sama, atau bind API internal `5739` ke `127.0.0.1`.
  3. Pisahkan *handler* port `80` (khusus trafik PS3 seperti `/ntl/api/*` dan `/VT088-U1/*`) agar endpoint `/api/admin/*` tidak ikut terekspos melalui port `80`.
  4. Pada `front-end/app/Services/PesServerDataService.php`, sertakan header autentikasi tersebut saat memanggil API Python di port `5739`.

---

### 2. [Tinggi] *Hardcoded Secret Key* & Password Default Seeder yang Lemah
- **Lokasi:**
  - `back-end/config/config.py` (baris 78): `'secret_key': 'g442-pes2018-ps3-local-server'`
  - `front-end/config/services.php` (baris 47): `'secret_key' => env('PES_SERVER_SECRET', 'g442-pes2018-ps3-local-server')`
  - `front-end/database/seeders/DatabaseSeeder.php` (baris 19–37): akun `admin@g442.local` (`super_admin`) dan `operator@g442.local` (`admin`) dibuat dengan `'password' => Hash::make('password')`
- **Risiko:**
  - Jika aplikasi dijalankan di lingkungan produksi/VPS dengan konfigurasi bawaan, nilai rahasia dan kredensial default tersebut mudah ditebak untuk mengambil alih dashboard Super Admin atau kontrol daya.
- **Rekomendasi Perbaikan:**
  1. Baca `secret_key` di `back-end/config/config.py` dari *environment variable* (misalnya `PES_SERVER_SECRET`) dan tolak/peringatkan jika masih memakai nilai default di mode produksi.
  2. Hapus fallback statis pada `front-end/config/services.php` atau wajibkan pengisian `PES_SERVER_SECRET` di `.env`.
  3. Ubah `DatabaseSeeder.php` agar membaca password awal dari `.env` (atau men-generate password acak dan menampilkannya sekali di CLI saat seeding), serta ganti password akun bawaan di database yang sudah berjalan.

---

### 3. [Sedang] Tidak Ada Batas Ukuran Request Body & Penanganan Error `Content-Length`
- **Lokasi:**
  - `back-end/core/server.py` (baris 375–379, fungsi `_read_raw_body`)
- **Kondisi Saat Ini:**
  - `length = int(self.headers.get('Content-Length', 0) or 0)` langsung memanggil `self.rfile.read(length)` tanpa batas maksimum dan tanpa `try/except ValueError`.
- **Risiko:**
  - Klien yang mengirim header `Content-Length` sangat besar dapat memicu alokasi memori berlebih (*Denial of Service*), dan nilai `Content-Length` non-numerik akan memicu *exception* yang tidak tertangani.
- **Rekomendasi Perbaikan:**
  1. Bungkus parsing `Content-Length` dalam `try/except ValueError` dan kembalikan HTTP `400 Bad Request` jika tidak valid.
  2. Tetapkan batas ukuran body maksimum (misalnya `MAX_BODY_BYTES = 1024 * 1024` / 1 MB) dan kembalikan HTTP `413 Payload Too Large` jika `length > MAX_BODY_BYTES`.

---

### 4. [Sedang] *Open DNS Resolver* & *Thread-per-Packet* di UDP Port `53`
- **Lokasi:**
  - `back-end/network/dns_server.py` (baris 130–194)
- **Kondisi Saat Ini:**
  - `SimpleDNSServer` di-bind ke `0.0.0.0:53` dan meneruskan seluruh query non-Konami ke `upstream_dns` (`8.8.8.8`) tanpa membatasi IP sumber.
  - Setiap paket UDP yang diterima langsung membuat `threading.Thread` baru tanpa batas jumlah (*unbounded*).
- **Risiko:**
  - Jika server dijalankan di VPS publik tanpa firewall ketat pada UDP `53`, server berisiko disalahgunakan untuk *DNS amplification* atau kehabisan *thread* (DoS) saat menerima banjir paket UDP.
- **Rekomendasi Perbaikan:**
  1. Batasi IP sumber yang diizinkan (misalnya hanya subnet LAN/PS3 tertentu atau atur firewall UDP `53`).
  2. Gunakan *bounded thread pool* (misalnya `concurrent.futures.ThreadPoolExecutor`) alih-alih membuat `threading.Thread` baru untuk setiap paket.

---

### 5. [Rendah] *Private Key* TLS (`server.key`) & Database SQLite Tersimpan di Repositori
- **Lokasi:**
  - `back-end/certs/server.key`, `back-end/data/pes2018_rental.db`, dan `.gitignore` di root proyek (berukuran 0 byte)
- **Kondisi Saat Ini:**
  - File *private key* TLS dan database SQLite (terverifikasi lewat `rea:inspect_sqlite_database` berisi tabel `player_profiles`, `subscription_settings`, dan `psn_subscriptions` dengan kolom `psn_id` dan `last_ip`) ikut tersimpan di dalam direktori repositori.
- **Risiko:**
  - Siapa pun yang memiliki akses ke salinan repositori memiliki salinan *private key* yang sama dan data pelanggan/IP yang tercatat di database.
- **Rekomendasi Perbaikan:**
  1. Tambahkan `back-end/certs/*.key`, `back-end/data/*.db`, `back-end/data/*.db-*`, dan `back-end/logs/*` ke `.gitignore` di root proyek.
  2. Generate sertifikat & *private key* secara unik di masing-masing mesin server saat instalasi.

---

### 6. [Sedang] Service Python Dijalankan sebagai `User=root`
- **Lokasi:**
  - `back-end/setup_power_ubuntu.sh` (baris 39)
- **Kondisi Saat Ini:**
  - Unit `systemd` `pes2018.service` menjalankan `core/server.py` dengan `User=root`.
- **Risiko:**
  - Jika terdapat celah pada layanan Python (misalnya dikombinasikan dengan endpoint admin yang belum diautentikasi), dampaknya langsung memiliki hak akses `root` penuh di server Ubuntu/VPS.
- **Rekomendasi Perbaikan:**
  1. Jalankan service menggunakan user non-root khusus (misalnya `pes2018`) dan tambahkan `AmbientCapabilities=CAP_NET_BIND_SERVICE` pada bagian `[Service]` di unit `systemd` agar tetap bisa mengikat port `53`, `80`, dan `443` tanpa berjalan sebagai `root`.

---

### 7. [Rendah] File Sementara `/tmp/pes2018-panel.sudoers` Menggunakan Path Tetap
- **Lokasi:**
  - `back-end/setup_power_ubuntu.sh` (baris 27)
- **Kondisi Saat Ini:**
  - Skrip menulis konfigurasi *sudoers* sementara ke path tetap `/tmp/pes2018-panel.sudoers`.
- **Risiko:**
  - Penggunaan path tetap di direktori bersama `/tmp` berisiko terhadap serangan *symlink* / *race condition*.
- **Rekomendasi Perbaikan:**
  1. Gunakan `SUDOERS_TMP="$(mktemp)"` dan pastikan file dihapus pada `trap` jika terjadi error sebelum `mv`.

---

## Catatan Hal yang Sudah Baik (Pertahankan)
- **Proteksi SQL Injection (`back-end/game/`):** `profile_store.py` dan `subscription_store.py` sudah menggunakan *parameterized queries* (`?`) pada seluruh query SQLite.
- **Validasi Input & RBAC (`front-end/app/Livewire/`):** `PublicBillingCheck.php` sudah memvalidasi format ID PSN menggunakan regex `^[A-Za-z0-9_-]+$`, dan `AdminAccounts.php` sudah memeriksa `isSuperAdmin()` pada `mount()` serta setiap metode mutasi.
- **Proteksi XSS di Blade (`front-end/resources/views/`):** Tidak ditemukan penggunaan `{!! ... !!}` (output HTML tanpa *escaping*) pada template Blade.
- **Proteksi Command Injection (`front-end/app/Services/PesServerDataService.php`):** Pemanggilan `exec()` pada kontrol daya (baris 121–230) sudah menggunakan `escapeshellarg()` serta *casting* `(int)` untuk PID dan tidak menerima input langsung dari pengguna.
- **Bebas Pola Berbahaya Python (`back-end/`):** Pemindaian pada seluruh file `*.py` tidak menemukan penggunaan `pickle`, `yaml.load`, `eval()`, `exec()`, `shell=True`, maupun `tempfile.mktemp`.
