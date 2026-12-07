# PES 2018 (PS3) Local LAN Server — G442 Playstation

Emulator server LAN lokal untuk **Pro Evolution Soccer 2018 (PS3 US `BLUS31612`, Patch `1.05.02`)** agar beberapa konsol PS3 di jaringan LAN yang sama dapat login, bermain **Friendly Match (`OC_FREE`)** (membuat/bergabung ke room) maupun **Quick Match (`OC_QUICK`)**, dan bertanding 1v1 secara lokal tanpa bergantung pada server resmi Konami.

---

## 1. Struktur Folder Proyek

Struktur folder ini sudah dirapikan untuk **server aktif, pengujian, dan riset/pengembangan**:

```text
pes2018_server-master/
├── config/
│   ├── __init__.py                 # Ekspor konfigurasi utama
│   ├── config.py                   # Setting IP LAN, port, domain Konami, TLS, SQLite, kunci NCL
│   └── hosts.py                    # Helper manajemen hosts lokal (jika diperlukan)
├── core/
│   ├── server.py                   # Entrypoint utama server (HTTP 80, API 5739, DNS 53, STUN, Gate 12000)
│   ├── gate_server.py              # Server TCP 12000 (NCL framing, stream reassembly, push dispatcher)
│   ├── ncl_rpc_handlers.py         # Handler seluruh RPC GATE / ACCOUNT / MENU / Lobby / Room / Match
│   └── error_tracker.py            # Logger terpusat 1 file (logs/error_tracker.log) untuk error & trail PS3
├── game/
│   ├── lobby_manager.py            # State lobby & room Friendly Match / Quick Match
│   ├── match_manager.py            # State pertandingan & koordinasi match
│   └── profile_store.py            # Penyimpanan profil pemain lokal berbasis SQLite (tanpa kredensial PSN)
├── network/
│   ├── ncl_codec.py                # Codec Konami NCL (XOR, MD5, Blowfish-ECB, zlib, COMPOUND chunking, MsgPack)
│   ├── dns_server.py               # DNS server UDP 53 untuk redirect domain Konami ke IP server LAN
│   ├── stun_server.py              # STUN server UDP 3478 & 5740
│   └── packet_decoder.py           # Klasifikasi frame TCP masuk (NCL / TLS / HTTP / Unknown)
├── certs/
│   ├── server.crt                  # Sertifikat TLS server (kompatibel TLS 1.0–1.2 PS3)
│   └── server.key                  # Private key TLS server
├── tests/
│   └── verify_pes2018.py           # Suite unit & integration test (14 skenario end-to-end)
├── tools/
│   ├── ncl_inspector.py            # Utilitas decode/inspect frame NCL dari hex atau JSONL
│   └── pcap_traffic_viewer.py      # Viewer traffic PCAP (HTTP + NCL terdekripsi)
├── logs/                           # Folder log runtime (error_tracker.log, pes_server.log, gate_12000_packets.jsonl)
├── pes_analyzer.py                 # Analyzer tahap awal untuk traffic/handshake (digunakan juga oleh unit test)
├── EBOOT.BIN                       # Binary terenkripsi asli PES 2018 PS3 (referensi riset)
├── EBOOT.ELF                       # Binary ELF terdekripsi untuk reverse engineering & verifikasi protokol
├── trafikomunitas.pcap             # Capture PCAP referensi dari server komunitas (flow join & match lengkap)
├── komunitas.pcap                  # Capture PCAP referensi tambahan
├── KONTEKS_RISET_PORT_12000.md     # Catatan riset mendalam protokol TCP port 12000
├── PANDUAN_PS3_DNS.md              # Panduan setting DNS pada konsol PS3
├── CHANGELOG.md                    # Riwayat perubahan
└── README.md                       # Dokumentasi proyek ini
```

---

## 2. Konfigurasi & Setting Server (`config/config.py`)

### A. Jaringan & Target Konsol
* **Target Game:** Pro Evolution Soccer 2018 (`BLUS31612`, Patch `1.05.02`)
* **IP LAN Server (`DNS_CONFIG['target_ip']`):** `192.168.1.10` (ubah ke `None` untuk auto-detect IP LAN lokal)
* **Upstream DNS:** `8.8.8.8` (query non-Konami diteruskan ke upstream)
* **Domain Konami yang Di-redirect (`PES2018_DOMAINS`):**
  * `pes18-ps3us-gate.cs.konami.net`, `pes18-ps3us-stun.cs.konami.net`
  * `pes18-ps3eu-*`, `pes18-ps3jp-*`, `pes18-ps3.konamionline.com`
  * `ntlus.service.konami.net`, `ntleu.service.konami.net`, `ntljp.service.konami.net`, `ntl.service.konami.net`, `cs.konami.net`, dll.

### B. Port Layanan (`SERVER_CONFIG`)
| Layanan | Protokol / Port | Fungsi |
| :--- | :--- | :--- |
| DNS Redirector | UDP `53` | Mengarahkan seluruh domain Konami ke `192.168.1.10` |
| HTTP NTL / WebAPI | TCP `80` | Endpoint `GateInfo.php`, `/VT088-U1/webapi/`, `/VT088-U1/flow/`, avatar, telemetry |
| HTTPS Probe / Mock | TCP `443` | TLS 1.0–1.2 (`certs/server.crt`, `certs/server.key`) |
| Main HTTP API | TCP `5739` | API internal & status |
| Konami NCL Gate/Menu | TCP `12000` | Server utama `GATE`, `ACCOUNT`, `MENU`, Lobby, Room, & Match RPC |
| STUN | UDP `3478`, `5740` | Resolusi NAT / alamat publik-lokal P2P antar PS3 |
| PES P2P / Game UDP | UDP `3658`, `5730`, `5731` | Port P2P konsol PS3 |

### C. Database & Mode Game
* **Database (`DATABASE_CONFIG`):** SQLite lokal (`data/pes2018_rental.db`), tanpa MySQL/WordPress dan **tidak menyimpan kredensial PSN**.
* **Mode Aktif (`GAME_CONFIG['modes_enabled']`):** `friendly_match = True`, `quick_match = True`, `saved_lineup = True`.

### D. Kriptografi Wire NCL (`NCL_CONFIG`, Terverifikasi dari `EBOOT.ELF`)
* **Repeating XOR Mask:** `5b 9f 2e 64`
* **Blowfish-ECB Key (56-byte / 448-bit, Big-Endian):** diekstrak dari `EBOOT.ELF` `va=0x02600a14`
* **MD5 Integrity Mode:** `header8_plus_cipher` (MD5 16-byte dihitung dari `header8 + ciphertext`)

---

## 3. Spesifikasi Protokol NCL & Perbaikan Penting yang Telah Dilakukan

Berdasarkan analisis `EBOOT.ELF` dan perbandingan paket asli `trafikomunitas.pcap`, seluruh perbaikan berikut telah diterapkan:

1. **Perbaikan Urutan Header 9-Byte Inner NCL (`network/ncl_codec.py`)**
   * Dari disassembly `EBOOT.ELF` (`0x01263510..0x01263568` pada pengirim dan `0x0126408C..0x01264440` pada penerima), format header 9-byte `>IIB` sebelum payload MessagePack adalah:
     ```text
     [uint32 BE body_len] [uint32 BE uncompressed_len] [uint8 is_compressed]
     ```
   * Sebelumnya urutan `body_len` dan `uncompressed_len` tertukar, yang menyebabkan setiap paket terkompresi (`> 800B`, seperti balasan 2-player `CMD_REQWATCHL_ROOMPLAYERLIST_NTL`) gagal di-`inflate` di PS3 dan memicu timeout **`CODE:UQOW108`** setelah 10 detik.
2. **Batas Frame `1040B` & `COMPOUND` Chunking (`0x0070` / `0x0071` / `0x0072`)**
   * `EBOOT.ELF` (`0x01262CD0` & `0x0125C06C`) menolak setiap frame NCL tunggal dengan `payload_len > 1040` (`-202`).
   * `NCLCodec.encode_rpc_frames` otomatis mengompresi payload RPC `> 800B` (kecuali bootstrap `CMD_GET_SVRLIST` / `URLLIST`) dan jika masih melebihi `1024B`, memecahnya menjadi frame `COMPOUND` (`0x0070` START dengan header 13-byte `(chunk_len, total_body_len, uncompressed_len, is_compressed)`, `0x0071` MID, `0x0072` END).
   * `NCLCompoundAssembler` di `gate_server.py` juga mendukung perakitan ulang frame `COMPOUND` masuk dari PS3.
3. **MessagePack v4 RAW-Only & Struktur Nested RPC (`network/ncl_codec.py`, `core/ncl_rpc_handlers.py`)**
   * Encoding string/bytes memakai format MessagePack v4 (`raw` `0xA0..0xBF` / `0xDA` / `0xDB`), serta nested struct (`room_owner`, `list_data`, `entrygame`, `game_env`, `npid`, `xnaddr`, dll.) diserialisasi sebagai raw MessagePack blob di dalam field induknya.
   * `npid.opt` disimpan per konsol/player (misal `b'a5idps3\x00'` vs `b'a0idps3\x00'`).
4. **Cross-PS3 Push Delivery & Socket Reliability (`core/gate_server.py`, `core/server.py`)**
   * Push notification (`CMD_REQWATCHL_ROOMPLAYERLIST_NTL`, `CMD_WATCH_ENTRY_GAME`, `CMD_WATCH_DECIDE_GAMEENV`, `CMD_WATCH_SYSTEM_NOTICE`, `CMD_WATCH_ROOMSTATE`) dikirim ke socket aktif masing-masing PS3 secara real-time.
   * `allow_reuse_address = True` diaktifkan pada HTTP server agar restart tidak gagal karena `TIME_WAIT`.
5. **Single-File Error Tracker (`core/error_tracker.py`)**
   * Seluruh anomali server, `PS3_CLIENT_ERROR` (seperti `UQOW*`), `PS3_ABNORMAL_DISCON`, `RPC_ERROR_REPLY`, dan 12 jejak RPC terakhir per IP (tanpa spam heartbeat) dicatat rapi ke `logs/error_tracker.log`.
6. **Quick Match (`OC_QUICK`) P2P & Relay Handshake (`core/ncl_rpc_handlers.py`)**
   * `CMD_GET_GAMERELAY` mengembalikan `game_sycom: "P2P"` tanpa objek `gamerelay` agar kedua PS3 langsung melakukan koneksi P2P (menghindari timeout `EYRH1835`).
   * `CMD_START_MATCHING` mem-push dua `CMD_WATCH_MATCHING` berurutan (`FOUND` lalu `FINISH`) dengan `rqid` milik `CMD_START_MATCHING` (serta fallback `watch_matching_rqid: None`).
   * `CMD_SET_GAMERELAY_CHECK_RES` menyinkronkan kedua pemain lalu mem-push `CMD_WATCH_GAMERELAY_CHECK_RES` (`error_code: "NOERR"`).
   * `CMD_GET_SERVER_ENV` pada Quick Match memakai `proto_opt` standar tanpa `KeyExchangeEncryptionKey`, sementara Friendly Match (`room_id`) tetap mempertahankan `KeyExchangeEncryptionKey`.

---

## 4. Menjalankan Unit Test & Server (Ubuntu)

### Jalankan Unit Test
```bash
python3 -m unittest tests/verify_pes2018.py -v
```

### Jalankan Server
Port `53` (DNS) dan `80`/`443` (HTTP/HTTPS) memerlukan hak akses root:
```bash
sudo python3 core/server.py
```

### Pantau Log Error & Paket Live
```bash
tail -f logs/error_tracker.log
```
Untuk melihat detail seluruh frame TCP 12000 yang sudah terdekripsi:
```bash
tail -f logs/gate_12000_packets.jsonl
```
