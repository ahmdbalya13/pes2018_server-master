# Panduan Integrasi & Kontrak API Back-End (Laravel ↔ Server Python PES 2018)

Dokumen ini disiapkan sebagai panduan serah-terima antara **Front-End (Blade + Tailwind v4 + Flux UI)** di folder `front-end/` dan **Back-End (Laravel Service + Python Core Server)** di folder `back-end/`.

---

## 1. Aturan Emas Anti-Bentrok Port

| Layanan | Bahasa / Lokasi | Port | Keterangan Penting |
| :--- | :--- | :--- | :--- |
| **Web NTL PS3 (`GateInfo.php`)** | Python (`back-end/core/server.py`) | **TCP `80` & `443`** | **WAJIB dikuasai Python.** Jangan menyalakan Apache/Nginx Laravel di Port `80`! |
| **DNS, STUN, & Gate NCL PS3** | Python (`back-end/`) | **UDP `53`, `3478`, `5740` & TCP `12000`** | Jalur utama konsol PS3 di LAN. |
| **Internal HTTP API Python** | Python (`back-end/core/server.py`) | **TCP `5739`** | Sumber data JSON untuk Laravel (`http://127.0.0.1:5739`). |
| **Dashboard Operator (Laravel)** | PHP Laravel (`front-end/`) | **TCP `8080`** | Jalankan dengan `php artisan serve --host=0.0.0.0 --port=8080` (atau virtual host Nginx di port `8080`). |

---

## 2. Cara Mengaktifkan Mode Data Nyata (`mock` → `live`)

Secara bawaan saat pengembangan tampilan Front-End, `.env` memakai mode simulasi (`mock`) agar semua variasi UI (*Server Hidup*, *Server Mati*, *Lobi Ramai*, *Lobi Kosong*) bisa diuji tanpa harus menyalakan server PS3.

Untuk menyambungkan dashboard langsung ke server Python nyata, cukup ubah variabel berikut di file `front-end/.env`:

```env
PES_DASHBOARD_DATA_MODE=live
PES_SERVER_API_URL=http://127.0.0.1:5739
PES_SERVER_LAN_IP=192.168.1.10
PES_POLL_INTERVAL_SECONDS=3
```

Saat `PES_DASHBOARD_DATA_MODE=live`:
1. Tombol **Simulasi UI** di kanan atas halaman otomatis disembunyikan dan diganti indikator **Live Auto-Refresh (3d)** (`wire:poll.3s="pollRefresh"`).
2. Seluruh komponen Livewire mengambil data nyata dari `App\Services\PesServerDataService`.
3. Jika server Python sedang **mati / belum dinyalakan**, dashboard **tidak akan crash (Error 500)**, melainkan otomatis menampilkan tampilan merah **Server Mati / Tidak Terjangkau** beserta pembacaan *fallback* langsung dari file `../back-end/logs/error_tracker.log`.

---

## 3. Peta File untuk Rekan Back-End Laravel

Seluruh pemanggilan HTTP dan transformasi data dipusatkan di **satu file saja** agar tidak perlu mengubah file `.blade.php` milik Front-End:

* **Service Jembatan Utama:** `app/Services/PesServerDataService.php`
* **Konfigurasi Lingkungan:** `config/services.php` (key `'pes_server'`)
* **Komponen Livewire Tipis:**
  * `app/Livewire/ServerOverview.php` → Halaman `/dashboard`
  * `app/Livewire/LobbiesMonitor.php` → Halaman `/lobbies`
  * `app/Livewire/PlayerProfiles.php` → Halaman `/players`
  * `app/Livewire/ErrorDiagnostics.php` → Halaman `/logs`

Jika rekan Back-End ingin menambahkan fitur lanjutan (misalnya autentikasi token internal, *caching*, atau tombol `systemctl restart pes2018`), cukup kembangkan di dalam `PesServerDataService.php`.

---

## 4. Daftar Endpoint JSON Server Python (`Port 5739`)

Seluruh endpoint berikut sudah tersedia di `back-end/core/server.py`:

### A. `GET /api/admin/overview`
Menyuplai seluruh kebutuhan halaman utama `/dashboard`:
```json
{
  "status": "online",
  "game": "Pro Evolution Soccer 2018",
  "version": "2018",
  "platform": "PS3",
  "rental_name": "G442 Playstation",
  "lan_ip": "192.168.1.10",
  "gate_tcp_port": 12000,
  "http_port": 80,
  "api_port": 5739,
  "stun_port": 3478,
  "dns_port": 53,
  "uptime_seconds": 3600,
  "services": {
    "dns": true,
    "http_ntl": true,
    "gate_ncl": true,
    "stun": true,
    "internal_api": true
  },
  "modes_enabled": {
    "friendly_match": true,
    "quick_match": true,
    "saved_lineup": true,
    "coop_11v_com": false,
    "custom_11v11": false
  },
  "stats": {
    "connected_ps3": 2,
    "active_rooms": 1,
    "waiting_rooms": 0,
    "active_matches": 1,
    "saved_profiles": 4
  },
  "active_rooms": [],
  "recent_logs": []
}
```

### B. `GET /api/admin/consoles`
Menyuplai daftar konsol PS3 aktif di Gate TCP `12000`, daftar Room Friendly Match `1v1` dari `PES2018NCLDispatcher`, dan antrean Quick Match untuk halaman `/lobbies`:
```json
{
  "consoles": [
    {
      "pid": 10031,
      "name": "G442_PS3_031",
      "ip": "192.168.1.31",
      "room_id": 101,
      "state": "playing",
      "state_label": "Bertanding di Room #101",
      "nat_label": "LAN Langsung (Stabil)"
    }
  ],
  "rooms": [
    {
      "room_id": 101,
      "room_name": "G442 Room",
      "lobby_name": "G442 Friendly 01",
      "is_locked": false,
      "status": "playing",
      "status_label": "Sedang Bertanding (2/2)",
      "player_count": 2,
      "max_players": 2,
      "home": { "pid": 10031, "name": "Bilik-01", "ip": "192.168.1.31", "team": "FC Barcelona", "is_owner": true },
      "away": { "pid": 10032, "name": "Bilik-02", "ip": "192.168.1.32", "team": "Real Madrid", "is_owner": false }
    }
  ],
  "quickmatch_queue": []
}
```

### C. `GET /api/admin/logs?limit=30`
Membaca dan mem-parsing blok error terbaru dari `back-end/logs/error_tracker.log` untuk halaman `/logs`:
```json
{
  "entries": [
    {
      "timestamp": "2026-12-07T18:15:22.104",
      "category": "PS3_CLIENT_ERROR",
      "client_ip": "192.168.1.34",
      "message": "CMD_JOIN_ROOM reported error_code=UQOW108",
      "raw_trace": "[2026-12-07T18:15:22.104] [PS3_CLIENT_ERROR] ..."
    }
  ],
  "count": 1,
  "log_path": "logs/error_tracker.log"
}
```

### D. `GET /api/profile` & `POST /api/profile`
Membaca dan menyimpan profil pemain lokal di database SQLite `pes2018_rental.db` (sudah diaktifkan `PRAGMA journal_mode=WAL` agar bebas *database lock*):
* **`GET /api/profile`** → `{"profiles": [{"account_name": "bilik_01", "display_name": "G442 Bilik 01", "preferred_team": "FC Barcelona", "formation": "4-3-3", "updated_at": "..."}]}`
* **`POST /api/profile`** → Body JSON:
  ```json
  {
    "account_name": "bilik_01",
    "display_name": "G442 Bilik 01",
    "preferred_team": "FC Barcelona",
    "formation": "4-3-3"
  }
  ```

### E. `GET /api/admin/subscriptions` & `POST /api/admin/subscriptions`
Mengelola sistem *Free Trial* 12 jam ID PSN, perpanjangan paket langganan, dan pemblokiran / *auto-kick* langsung dari halaman `/subscriptions`:
* **`GET /api/admin/subscriptions`** → Mengembalikan `settings`, `stats`, dan daftar `subscriptions` beserta status *online* real-time konsol.
* **`POST /api/admin/subscriptions`** → Mendukung `action`: `grant`, `block`, `kick`, `delete`, dan `update_settings`.

### F. `POST /api/admin/power` *(Khusus Loopback `127.0.0.1`)*
Mematikan (*graceful shutdown*) proses server Python dari tombol **Matikan Server / Restart Server** pada beranda `/dashboard`. Wajib dikirim dari host lokal (`127.0.0.1` / `::1`) beserta `secret_key` internal:
```json
{
  "action": "stop",
  "secret": "g442-pes2018-ps3-local-server"
}
```
Untuk menyalakan server kembali (`start` / `restart`), `PesServerDataService::controlServerPower()` otomatis memilih driver yang sesuai:
* **Ubuntu / VPS (Produksi):** Menggunakan `sudo -n systemctl start|stop|restart pes2018` setelah menjalankan skrip satu kali `sudo bash back-end/setup_power_ubuntu.sh`.
* **Windows (Pengembangan Lokal):** Menjalankan proses latar belakang `Start-Process python core/server.py -WindowStyle Hidden` dan memantau kesiapan API di port `5739`.
