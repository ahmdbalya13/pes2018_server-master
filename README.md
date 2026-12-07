# PES 2018 (PS3) Local LAN Server (Back-End) — G442 Playstation

Mesin utama (*core back-end server*) berbasis Python untuk **Pro Evolution Soccer 2018 (PS3 US `BLUS31612`, Patch `1.05.02`)** agar beberapa konsol PS3 di jaringan LAN yang sama dapat login, masuk lobi **Friendly Match (`OC_FREE`)** maupun **Quick Match**, membuat/bergabung ke room, dan bertanding 1v1 secara lokal tanpa bergantung pada server resmi Konami.

Folder `back-end/` ini berjalan berdampingan dengan website panel monitoring operator di `../front-end/` (Laravel + Livewire di Port `8080`).

---

## 1. Struktur Folder Proyek

Repositori utama kini dipisahkan secara bersih antara mesin protokol PS3 (`back-end/`) dan dashboard web operator (`front-end/`):

```text
pes2018_server-master/
├── back-end/                           # Core Server Python (Folder ini)
│   ├── config/
│   │   ├── __init__.py                 # Ekspor konfigurasi utama
│   │   ├── config.py                   # Setting IP LAN, port, domain Konami, TLS, SQLite, kunci NCL
│   │   └── hosts.py                    # Helper manajemen hosts lokal (jika diperlukan)
│   ├── core/
│   │   ├── server.py                   # Entrypoint utama (HTTP 80, Admin/API 5739, DNS 53, STUN, Gate 12000)
│   │   ├── gate_server.py              # Server TCP 12000 (NCL framing, stream reassembly, push dispatcher)
│   │   ├── ncl_rpc_handlers.py         # Handler seluruh RPC GATE / ACCOUNT / MENU / Lobby / Room / Match
│   │   └── error_tracker.py            # Logger terpusat 1 file (logs/error_tracker.log) + parser API log
│   ├── game/
│   │   ├── lobby_manager.py            # State lobby Friendly Match / Quick Match
│   │   ├── match_manager.py            # State pertandingan & koordinasi match
│   │   └── profile_store.py            # Penyimpanan profil pemain lokal SQLite (mode WAL, tanpa kredensial PSN)
│   ├── network/
│   │   ├── ncl_codec.py                # Codec Konami NCL (XOR, MD5, Blowfish-ECB, zlib, COMPOUND chunking, MsgPack)
│   │   ├── dns_server.py               # DNS server UDP 53 untuk redirect domain Konami ke IP server LAN
│   │   ├── stun_server.py              # STUN server UDP 3478 & 5740
│   │   └── packet_decoder.py           # Klasifikasi frame TCP masuk (NCL / TLS / HTTP / Unknown)
│   ├── certs/
│   │   ├── server.crt                  # Sertifikat TLS server (kompatibel TLS 1.0–1.2 PS3)
│   │   └── server.key                  # Private key TLS server
│   ├── tests/
│   │   └── verify_pes2018.py           # Suite unit & integration test (14 skenario end-to-end)
│   ├── tools/
│   │   ├── ncl_inspector.py            # Utilitas decode/inspect frame NCL dari hex atau JSONL
│   │   └── pcap_traffic_viewer.py      # Viewer traffic PCAP (HTTP + NCL terdekripsi)
│   ├── logs/                           # Folder log runtime (error_tracker.log, pes_server.log, *.jsonl)
│   ├── data/                           # Dibuat otomatis saat runtime untuk SQLite (pes2018_rental.db)
│   ├── capture_komunitas.sh            # Skrip bantu capture paket jaringan riset di Linux
│   ├── pes_analyzer.py                 # Analyzer tahap awal untuk traffic/handshake
│   ├── KONTEKS_RISET_PORT_12000.md     # Catatan riset mendalam protokol TCP port 12000
│   ├── PANDUAN_PS3_DNS.md              # Panduan setting DNS pada konsol PS3
│   ├── CHANGELOG.md                    # Riwayat perubahan
│   └── README.md                       # Dokumentasi back-end ini
│
└── front-end/                          # Website Dashboard Monitoring Operator (Laravel + Livewire, Port 8080)
```

---

## 2. Konfigurasi & Pembagian Port (`config/config.py`)

### A. Jaringan & Target Konsol
* **Target Game:** Pro Evolution Soccer 2018 (`BLUS31612`, Patch `1.05.02`)
* **IP LAN Server (`DNS_CONFIG['target_ip']`):** `192.168.1.10` (ubah ke `None` untuk *auto-detect* IP LAN lokal)
* **Upstream DNS:** `8.8.8.8` (query non-Konami diteruskan ke upstream)
* **Domain Konami yang Di-redirect (`PES2018_DOMAINS`):**
  * `pes18-ps3us-gate.cs.konami.net`, `pes18-ps3us-stun.cs.konami.net`
  * `pes18-ps3eu-*`, `pes18-ps3jp-*`, `pes18-ps3.konamionline.com`
  * `ntlus.service.konami.net`, `ntleu.service.konami.net`, `ntljp.service.konami.net`, `ntl.service.konami.net`, `cs.konami.net`, dll.

### B. Peta Port Layanan (Anti-Bentrok dengan Front-End)

> **Penting:** Port `80` dan `443` **wajib dikuasai oleh server Python ini** karena konsol PS3 memanggil `/ntl/api/GateInfo.php` pada port `80`. Jangan menjalankan Apache/Nginx untuk dashboard web di port `80` — jalankan dashboard `front-end` di **Port `8080`**.

| Layanan | Protokol / Port | Pemilik | Fungsi |
| :--- | :--- | :--- | :--- |
| DNS Redirector | UDP `53` | `back-end` (Python) | Mengarahkan seluruh domain Konami ke IP server LAN |
| HTTP NTL / WebAPI | TCP `80` | `back-end` (Python) | Endpoint `GateInfo.php`, `/VT088-U1/webapi/`, `/VT088-U1/flow/`, avatar, telemetry |
| HTTPS Probe / Mock | TCP `443` | `back-end` (Python) | TLS 1.0–1.2 (`certs/server.crt`, `certs/server.key`) |
| Internal & Admin HTTP API | TCP `5739` | `back-end` (Python) | Menyediakan endpoint JSON status, konsol, room, profil, & log ke `front-end` |
| Konami NCL Gate/Menu | TCP `12000` | `back-end` (Python) | Server utama `GATE`, `ACCOUNT`, `MENU`, Lobby, Room, & Match RPC |
| STUN | UDP `3478`, `5740` | `back-end` (Python) | Resolusi NAT / alamat lokal P2P antar PS3 |
| PES P2P / Game UDP | UDP `3658`, `5730`, `5731` | Konsol PS3 (P2P) | Komunikasi langsung antar-PS3 selama pertandingan berlangsung |
| Dashboard Operator Web | TCP `8080` | `front-end` (Laravel) | Antarmuka web monitoring untuk operator/karyawan rental |

### C. Database & Mode Game
* **Database (`DATABASE_CONFIG`):** SQLite lokal (`data/pes2018_rental.db`) dengan **`PRAGMA journal_mode=WAL`** aktif agar bebas *database lock* saat diakses bersamaan oleh sesi PS3 dan dashboard web. **Tidak menyimpan kredensial PSN**.
* **Mode Aktif (`GAME_CONFIG['modes_enabled']`):** `friendly_match = True`, `quick_match = True`, `saved_lineup = True`.

### D. Kriptografi Wire NCL (`NCL_CONFIG`, Terverifikasi dari `EBOOT.ELF`)
* **Repeating XOR Mask:** `5b 9f 2e 64`
* **Blowfish-ECB Key (56-byte / 448-bit, Big-Endian):** diekstrak dari `EBOOT.ELF` `va=0x02600a14`
* **MD5 Integrity Mode:** `header8_plus_cipher` (MD5 16-byte dihitung dari `header8 + ciphertext`)

---

## 3. Endpoint HTTP API untuk Dashboard (`Port 5739`)

`core/server.py` menyediakan endpoint JSON ringan di `http://127.0.0.1:5739` yang dikonsumsi oleh `../front-end`:

| Method & Path | Fungsi Utama |
| :--- | :--- |
| `GET /api/admin/status` | Ringkasan dasar status server, IP LAN, port Gate, dan jumlah profil |
| `GET /api/admin/overview` | Ringkasan lengkap untuk beranda dashboard (uptime, status 5 layanan port, statistik konsol/room/match, room aktif, & 5 log terbaru) |
| `GET /api/admin/consoles` | Daftar real-time konsol PS3 aktif di Gate `12000`, kamar Friendly Match (`WAITING` / `SETENV`), dan antrean/pasangan Quick Match |
| `GET /api/admin/logs?limit=30` | Membaca & mem-parsing blok error terbaru dari `logs/error_tracker.log` |
| `GET /api/profile` | Daftar seluruh profil pemain rental dari SQLite (`?account_name=...` untuk detail 1 akun) |
| `POST /api/profile` | Menambah atau memperbarui profil pemain lokal (`account_name`, `display_name`, `preferred_team`, `formation`) |
| `GET /api/lobbies` | Daftar struktur lobi Friendly Match yang terdaftar |

Detail skema JSON selengkapnya terdokumentasi di `../front-end/KONTRAK_API_BACKEND.md`.

---

## 4. Spesifikasi Protokol NCL & Perbaikan Penting

1. **Urutan Header 9-Byte Inner NCL (`network/ncl_codec.py`)**
   * Format header 9-byte `>IIB` sebelum payload MessagePack yang sesuai disassembly `EBOOT.ELF` (`0x01263510..0x01263568` & `0x0126408C..0x01264440`):
     ```text
     [uint32 BE body_len] [uint32 BE uncompressed_len] [uint8 is_compressed]
     ```
   * Memastikan paket terkompresi (`> 800B`, seperti balasan 2-player `CMD_REQWATCHL_ROOMPLAYERLIST_NTL`) berhasil di-`inflate` oleh PS3 tanpa memicu timeout **`CODE:UQOW108`**.
2. **Batas Frame `1040B` & `COMPOUND` Chunking (`0x0070` / `0x0071` / `0x0072`)**
   * `EBOOT.ELF` menolak frame NCL tunggal dengan `payload_len > 1040` (`-202`).
   * `NCLCodec.encode_rpc_frames` otomatis mengompresi payload RPC `> 800B` dan memecah payload besar menjadi rangkaian frame `COMPOUND` (`0x0070` START, `0x0071` MID, `0x0072` END), serta merakit ulang frame `COMPOUND` masuk lewat `NCLCompoundAssembler`.
3. **MessagePack v4 RAW-Only & Struktur Nested RPC (`network/ncl_codec.py`, `core/ncl_rpc_handlers.py`)**
   * Memakai format MessagePack v4 (`raw` `0xA0..0xBF` / `0xDA` / `0xDB`), serialisasi nested struct sebagai raw MessagePack blob, dan penyimpanan `npid.opt` per konsol/player.
4. **Cross-PS3 Push Delivery & Deteksi Fase Match (`core/gate_server.py`, `core/ncl_rpc_handlers.py`, `core/server.py`)**
   * Push notification (`CMD_REQWATCHL_ROOMPLAYERLIST_NTL`, `CMD_WATCH_ENTRY_GAME`, `CMD_WATCH_DECIDE_GAMEENV`, `CMD_WATCH_SYSTEM_NOTICE`, `CMD_WATCH_ROOMSTATE`) dikirim real-time ke socket aktif masing-masing PS3, serta mendeteksi transisi fase pertandingan `SETENV` / `DATASYNC` secara akurat untuk monitoring dashboard.
5. **Single-File Error Tracker (`core/error_tracker.py`)**
   * Seluruh anomali server, `PS3_CLIENT_ERROR` (seperti `UQOW*`), `PS3_ABNORMAL_DISCON`, `PORT_BIND_ERROR`, `RPC_ERROR_REPLY`, dan 12 jejak RPC terakhir per IP (tanpa spam heartbeat) dicatat langsung ke `logs/error_tracker.log`.

---

## 5. Menjalankan Unit Test & Server (Ubuntu / Linux)

Masuk terlebih dahulu ke direktori `back-end`:
```bash
cd back-end
```

### A. Jalankan Unit & Integration Test (14 Test)
```bash
python3 -m unittest tests/verify_pes2018.py -v
```

### B. Jalankan Server Utama
Port `53` (DNS) dan `80` (HTTP NTL) memerlukan hak akses `root`:
```bash
sudo python3 core/server.py
```

Opsi argumen tambahan (jika diperlukan saat pengujian lokal tanpa root):
* `--no-port-80` : Nonaktifkan binding HTTP port `80`
* `--no-dns` : Nonaktifkan binding DNS UDP port `53`
* `--no-stun` : Nonaktifkan binding STUN UDP port `3478`
* `--no-gate` : Nonaktifkan binding Gate TCP port `12000`
* `--no-gateway` : Nonaktifkan IPv4 gateway forwarding otomatis Linux
* `--iface <nama_iface>` : Tentukan interface jaringan Linux secara manual

### C. Pantau Log Error & Paket Live via Terminal
```bash
tail -f logs/error_tracker.log
```
Untuk melihat detail seluruh frame TCP `12000` yang sudah terdekripsi:
```bash
tail -f logs/gate_12000_packets.jsonl
```
