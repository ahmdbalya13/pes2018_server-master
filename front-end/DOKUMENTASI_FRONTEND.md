# Dokumentasi Teknis & Panduan Gaya Front-End — Dashboard Server PES 2018

Dokumen ini menjadi panduan utama pengerjaan, pemeliharaan, dan pengembangan bagian **Front-End** pada folder `front-end/` (**Laravel 13 + Livewire 4 + Flux UI + Tailwind CSS v4**).

---

## 1. Lingkungan Kerja & Perintah Build

### A. Kebutuhan Perangkat Lunak
* **PHP:** `>= 8.3` (ekstensi `pdo_sqlite`, `mbstring`, `curl` aktif)
* **Composer:** `>= 2.x`
* **Node.js & NPM:** `>= 20.x`

### B. Perintah Penting Saat Mengedit Tampilan
Jalankan seluruh perintah dari dalam direktori `front-end/`:

| Tujuan | Perintah | Penjelasan |
| :--- | :--- | :--- |
| **Menjalankan Server Web + Live Reload CSS** | `composer run dev` | Menyalakan Laravel di **Port `8080`** sekaligus Vite dev server agar perubahan warna/layout Tailwind langsung terlihat di browser. |
| **Menjalankan Server Web Saja** | `php artisan serve --host=0.0.0.0 --port=8080` | Dipakai setelah `npm run build` selesai; dapat diakses dari HP/PC lain di Wi-Fi LAN (`http://IP-LAN:8080`). |
| **Kompilasi Aset Produksi (Wajib Setelah Edit CSS/Blade Baru)** | `npm run build` | Mengompilasi class Tailwind CSS v4 baru dari file `.blade.php` ke folder `public/build/`. |
| **Menjalankan Uji Otomatis UI & Rute** | `php vendor/bin/pest` | Memastikan tidak ada syntax Blade yang rusak, ikon yang hilang, atau rute yang gagal dibuka (30 test). |

* **Akun Uji Login:** Super Admin `admin@g442.local` & Admin `operator@g442.local`, kata sandi `password` (dibuat melalui `php artisan db:seed`). Primary DNS default: `103.127.133.14`.

---

## 2. Peta Halaman & Alur Pengguna (Sitemap)

| Rute URL | Nama Route | Akses | File Tampilan Utama (`resources/views/...`) | Fungsi untuk Pengguna |
| :--- | :--- | :--- | :--- | :--- |
| `/` | `home` | Publik (Tanpa Login) | `welcome.blade.php` → `livewire/public-server-status.blade.php` | Portal publik untuk pemain: status server (menyala/gangguan/mati), tingkat keramaian, & IP DNS PS3. |
| `/panduan` | `public.guide` | Publik (Tanpa Login) | `pages/public/guide.blade.php` | Panduan 11 langkah menyambungkan DNS PS3 untuk pemain umum tanpa login. |
| `/cek-billing` | `public.billing` | Publik (Tanpa Login) | `pages/public/billing.blade.php` → `livewire/public-billing-check.blade.php` | Pencarian 1 ID PSN (*exact match*) yang hanya menampilkan **Nama Akun PSN** dan **Sisa Waktu**. |
| `/login` | `login` | Tamu | `pages/auth/login.blade.php` | Halaman masuk pengelola menggunakan Email & Kata Sandi (pendaftaran publik ditutup). |
| `/dashboard` | `dashboard` | Super Admin & Admin | `dashboard.blade.php` → `livewire/server-overview.blade.php` | **Halaman Utama:** Kontrol daya (Admin hanya bisa *Nyalakan* saat mati; Super Admin bisa *Nyalakan/Matikan/Restart*), statistik, & kesehatan 5 port inti. |
| `/lobbies` | `lobbies` | Super Admin & Admin | `pages/server/lobbies.blade.php` → `livewire/lobbies-monitor.blade.php` | Pantauan kamar *Friendly Match 1v1* (Host vs Tamu), filter room, tabel IP konsol PS3, & antrean *Quick Match*. |
| `/subscriptions` | `subscriptions` | Super Admin & Admin | `pages/server/subscriptions.blade.php` → `livewire/psn-subscriptions.blade.php` | Kelola masa aktif billing ID PSN (Admin hanya bisa membuka/menambah billing akun normal/habis; blokir & pengaturan global khusus Super Admin). |
| `/players` | `players` | Super Admin & Admin | `pages/server/players.blade.php` → `livewire/player-profiles.blade.php` | Pencarian profil lokal SQLite, filter formasi (`4-3-3`, `4-4-2`, dll.), serta modal Tambah/Ubah Profil. |
| `/logs` | `logs` | Super Admin & Admin | `pages/server/logs.blade.php` → `livewire/error-diagnostics.blade.php` | Terjemahan error teknis (`UQOW108`, `PORT_BIND_ERROR`) ke panduan langkah perbaikan + kamus kode error PS3. |
| `/guide` | `guide` | Super Admin & Admin | `pages/server/guide.blade.php` | Visualisasi 11 langkah menyetel DNS manual di menu PS3 & daftar port firewall internal. |
| `/accounts` | `accounts` | **Khusus Super Admin** | `pages/server/accounts.blade.php` → `livewire/admin-accounts.blade.php` | Membuat akun Admin baru, mengganti password staf, mengubah peran, atau menghapus akun. |
| `/settings/*` | `profile.edit`, `security.edit`, `appearance.edit` | Super Admin & Admin | `pages/settings/*.blade.php` (+ `lang/id.json`) | Pengaturan nama/email, **Ganti Password** akun sendiri, dan pilihan tema Terang/Gelap/Otomatis. |

---

## 3. Pembagian Wilayah File & Katalog Komponen

### A. Pemisahan Tegas Front-End vs Back-End (Anti-Conflict Git)
* **Wilayah Front-End (Anda):**
  * `resources/views/**/*.blade.php` — Seluruh struktur HTML, komponen visual Flux, Tailwind CSS, dan interaksi ringan Alpine.js (seperti tombol *Salin IP* dan buka/tutup detail log).
  * `resources/css/app.css` — Konfigurasi tema dasar Tailwind CSS v4.
  * `lang/id.json` — Teks terjemahan antarmuka Bahasa Indonesia.
* **Wilayah Back-End Laravel (Rekan Tim):**
  * `app/Services/PesServerDataService.php` — Satu-satunya pintu pengambilan data HTTP ke Python (`127.0.0.1:5739`) & pembacaan log disk.
  * `app/Livewire/*.php` — Pengelola state komponen yang menyuplai variabel array ke file `.blade.php`.

### B. Komponen Reusable yang Tersedia
1. **Header Halaman Standar (`<x-server-page-header>`)**
   * Lokasi: `resources/views/components/server-page-header.blade.php`
   * Contoh pemakaian di setiap halaman baru agar judul konsisten:
     ```blade
     <x-server-page-header
         title="Judul Halaman"
         description="Penjelasan singkat fungsi halaman untuk operator."
         badge="Opsional"
     >
         <x-slot name="actions">
             <flux:button variant="filled" size="sm" icon="arrow-path">Segarkan</flux:button>
         </x-slot>
     </x-server-page-header>
     ```
2. **Identitas Logo Brand (`<x-app-logo>` & `<x-app-logo-icon>`)**
   * Lokasi: `resources/views/components/app-logo.blade.php` & `app-logo-icon.blade.php`. Otomatis membaca nama rental dari `config('services.pes_server.rental_name')`.
3. **Komponen Bawaan Flux UI (`<flux:...>`):**
   * Tombol: `<flux:button variant="primary|filled|ghost|subtle" size="sm" icon="...">`
   * Input Form: `<flux:input wire:model="..." label="..." icon="magnifying-glass" />`
   * Modal Dialog: `<flux:modal name="..." wire:model="showFormModal"> ... </flux:modal>`
   * Ikon Heroicons: `<flux:icon.check-circle class="size-4" />` (daftar ikon tersedia di `vendor/livewire/flux/stubs/resources/views/flux/icon/`).
   * Notifikasi Toast (dipanggil dari class Livewire): `Flux::toast(variant: 'success', text: 'Pesan berhasil...');`

---

## 4. Standar Gaya Visual (UI Style Guide)

Agar orang awam dapat membaca status server hanya dalam sekali lirik, gunakan arti warna secara konsisten:

### A. Arti Warna Status (Semantic Colors)
Setiap warna diberi satu peran khusus dan setiap indikator status wajib disertai teks atau ikon (tidak mengandalkan warna saja):

| Warna Tailwind | Arti pada Dashboard | Contoh Penggunaan |
| :--- | :--- | :--- |
| **Biru (`blue-500` / `blue-600`)** | **Tautan, Tombol Utama, & Menu Aktif** | Tombol *Nyalakan Server*, *Salin*, *+30 Hari*, tautan *Panduan DNS →*, menu aktif di sidebar & tab filter. |
| **Hijau (`emerald-500` / `emerald-600`)** | **Server & Port Normal** | Status *Server Siap Digunakan*, titik hijau *Status Port (`5/5 aktif`)*, status *Sedang Bertanding*, paket *Aktif*. |
| **Kuning (`amber-500` / `amber-600`)** | **Peringatan** | Room *Menunggu Lawan (1/2)*, masa aktif *Expired*, konsol keluar mendadak (`PS3_ABNORMAL_DISCON`). |
| **Merah (`red-500` / `red-600`)** | **Error & Aksi Berbahaya** | Banner *Server Mati*, port bermasalah, *outline* merah pada tombol *Matikan Server* (merah penuh hanya pada tombol konfirmasi di dalam modal). |
| **Abu-abu (`zinc-50` .. `zinc-950`)** | **Informasi Netral & Ikon Dekoratif** | Kerangka kartu, ikon statistik, info netral. Teks kecil memakai `text-zinc-600 dark:text-zinc-300` untuk kontras ≥ 4,5:1. |

### B. Aturan Wajib Light Mode & Dark Mode
Dashboard mendukung pergantian tema 1-klik lewat tombol Matahari/Bulan di sidebar (`$flux.dark = ! $flux.dark`). Setiap membuat kartu atau teks baru, **selalu pasangkan warna terang dan gelapnya**:
* **Kartu Utama:** `rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs dark:border-zinc-800 dark:bg-zinc-900`
* **Sub-Kartu / Kotak Dalam:** `rounded-xl border border-zinc-200 bg-zinc-50/70 p-4 dark:border-zinc-800 dark:bg-zinc-950/60`
* **Judul Utama:** `font-bold text-zinc-900 dark:text-white`
* **Teks Kecil / Penjelas (Kontras ≥ 4,5:1):** `text-zinc-600 dark:text-zinc-300`
* **Data Teknis (IP, Port, Formasi, Kode Error):** Selalu tambahkan class `font-mono` agar angka mudah dibaca operator.

### C. Responsivitas Layar (HP Kasir vs Monitor PC)
* Gunakan susunan bertumpuk di layar HP dan melebar di layar PC (contoh: `grid gap-4 sm:grid-cols-2 xl:grid-cols-4`).
* Tabel lebar wajib dibungkus `<div class="overflow-x-auto">` agar tidak merusak layar saat dibuka dari browser smartphone.

---

## 5. Mode Data `live` (Default) & Simulasi UI (`mock`)

Secara bawaan (`.env.example` & `config/services.php`), dashboard langsung berjalan dalam mode **`PES_DASHBOARD_DATA_MODE=live`** (terhubung ke server Python `127.0.0.1:5739` dengan indikator **Auto-refresh 3 dtk**).

Jika Anda ingin menguji variasi tampilan UI secara offline tanpa menyalakan PS3 atau server Python:

1. Ubah sementara di `front-end/.env` menjadi:
   ```env
   PES_DASHBOARD_DATA_MODE=mock
   ```
2. Gunakan tombol **Simulasi UI** di kanan atas halaman:
   * Di `/dashboard`: uji tampilan **Server Hidup** vs **Server Mati**.
   * Di `/lobbies`: uji tampilan **Ramai Pemain** vs **Kosong** (*empty state*).
   * Di `/logs`: uji tampilan **Contoh Gangguan** vs **Kondisi Bersih**.
3. Kembalikan ke `PES_DASHBOARD_DATA_MODE=live` saat selesai menguji tampilan.

---

## 6. Cara Menambah Halaman Baru di Masa Depan

Jika suatu saat ingin menambah menu ke-6 (misalnya *Statistik Turnamen Rental*):
1. Daftarkan rute di `routes/web.php` di dalam grup `middleware(['auth', 'verified'])`.
2. Tambahkan item menu baru di `resources/views/layouts/app/sidebar.blade.php` lengkap dengan atribut `wire:navigate`.
3. Buat view halaman di `resources/views/pages/server/<nama>.blade.php` dengan pembungkus `<x-layouts::app :title="__('Judul')">` dan header `<x-server-page-header>`.
4. Jalankan `npm run build` dan tambahkan nama rute baru ke array pengujian di `tests/Feature/DashboardTest.php`.
