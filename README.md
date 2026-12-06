# PES 2018 (PS3) Local Rental Server — G442 Playstation

Server privat lokal dan perangkat riset protokol untuk **Pro Evolution Soccer 2018 (PlayStation 3)** di jaringan LAN rental **G442 Playstation**.

> [!IMPORTANT]
> Alur jaringan PS3 yang sudah terverifikasi: **DNS 53/udp → STUN 3478/udp → HTTP 80/tcp (`/ntl/api/GateInfo.php`) → Konami NCL 12000/tcp**.
> Detail riset (kunci Blowfish, format frame, skema RPC) ada di [KONTEKS_RISET_PORT_12000.md](KONTEKS_RISET_PORT_12000.md).

---

## Struktur Folder

| Path | Isi |
| :--- | :--- |
| `config/config.py` | Semua konfigurasi: IP server, port, domain, kunci NCL, path SQLite |
| `config/logging_setup.py` | Logging terpusat + katalog kode error |
| `core/server.py` | **Entry point**: menjalankan HTTP 5739 & 80, Gate 12000, STUN, DNS, dan forwarding Linux |
| `core/gate_server.py` | Listener TCP 12000 (frame NCL, balasan RPC, push antar-PS3) |
| `core/ncl_rpc_handlers.py` | Dispatcher 60+ perintah RPC (login, lobby, room Friendly Match, Quick Match, P2P) |
| `network/` | `dns_server.py`, `stun_server.py`, `ncl_codec.py` (XOR/MD5/Blowfish/MessagePack), `packet_decoder.py` |
| `game/` | Profil SQLite, lobby, dan data pertandingan |
| `pes_analyzer.py` | Probe riset Tahap 1 + laporan `connection_analysis.txt` |
| `tools/` | `pcap_traffic_viewer.py`, `ncl_inspector.py`, `generate_certificates.py` |
| `tests/verify_pes2018.py` | Tes regresi (memakai paket PS3 asli) |

---

## Cara Menjalankan

### Server (Tahap 2)
Di Ubuntu Server (contoh IP `192.168.1.10`, atur `DNS_CONFIG['target_ip']` di `config/config.py`):

```bash
sudo python3 core/server.py
```

Perintah ini menjalankan semua layanan sekaligus. Opsi:

| Opsi | Fungsi |
| :--- | :--- |
| `--no-dns` / `--no-stun` / `--no-gate` / `--no-port-80` | Matikan salah satu layanan |
| `--no-gateway` | Jangan aktifkan IPv4 forwarding/NAT Linux |
| `--iface <nama>` | Interface untuk NAT (default: dari default route) |
| `--gate-tls` | Eksperimen TLS 1.0–1.2 di port 12000 (PS3 asli **tidak** memakai TLS) |

Atur DNS di PS3 sesuai [PANDUAN_PS3_DNS.md](PANDUAN_PS3_DNS.md).

> Identitas pemain diambil dari **IP PS3** (`pid = 10000 + oktet terakhir`). Pasang **DHCP reservation** di router agar IP tiap konsol tetap.

### Riset (Tahap 1)
```bash
sudo python3 network/dns_server.py      # DNS pencatat (logs/dns_discovery.jsonl)
sudo python3 pes_analyzer.py --probe     # Ctrl+C -> connection_analysis.txt
python3 tools/pcap_traffic_viewer.py capture.pcap
```

### Tes
```bash
python -m unittest tests.verify_pes2018 -v
```

---

## Log & Kode Error

Semua log server masuk ke folder `logs/`:

| File | Isi |
| :--- | :--- |
| `pes_server.log` | Semua log (INFO ke atas), rotasi 5 MB × 5 |
| `error.log` | Hanya WARNING/ERROR/CRITICAL, untuk mencari masalah dengan cepat |
| `gate_12000_packets.jsonl` | Setiap frame NCL, balasan, dan push (hex + hasil dekripsi) |
| `ntl_http_requests.jsonl` | Setiap request HTTP dari PS3 |
| `stun_requests.jsonl`, `dns_discovery.jsonl`, `traffic_research.jsonl` | Data riset |

Format baris: `waktu LEVEL [KODE] logger file:baris fungsi() - pesan`. Contoh:

```text
2026-12-06 15:23:04,753 WARNING [NCL-001] PES2018_NCL core/ncl_rpc_handlers.py:1819 handle_rpc() - UNHANDLED NCL RPC CMD_TOTALLY_NEW (rqid=3) from 192.168.1.106, fields=['msgid', 'rqid']
```

Jika ada exception, lokasi asal error ditambahkan (`<- raised at file:baris`) beserta traceback lengkap. Daftar kode lengkap ada di `ERROR_CODES` dalam `config/logging_setup.py`:

| Kode | Arti |
| :--- | :--- |
| `SYS-001` | Exception tidak tertangani (thread mana pun) |
| `SRV-001` | Port gagal di-bind (dipakai program lain / butuh root) |
| `HTTP-001..003` | Body JSON rusak, path tidak dikenal (404), WEB_API tanpa dispatcher |
| `GATE-001..006` | Error koneksi, TLS, push gagal, MD5 salah, frame gagal didekripsi, data non-NCL |
| `NCL-001` | **Perintah RPC belum ditangani** (dijawab NOERR generik; kandidat handler baru) |
| `NCL-002` | **PS3 melaporkan kode error-nya sendiri** (mis. `CMD_LEAVE_ROOM` `error_code=VZLN128`): PS3 menolak balasan/push yang baru dikirim server |
| `NCL-003` | Struct bersarang di permintaan PS3 (mis. `game_env`) tidak lengkap; field yang hilang memakai nilai lama |
| `DNS-001..003` | Paket DNS rusak, upstream gagal, balasan gagal dikirim |
| `STUN-001..002` | Paket bukan Binding Request, error saat memproses |
| `PROBE-001..002` | Probe gagal membuka port / membaca data |

---

## Keamanan
- Server **tidak pernah** meminta atau menyimpan password PSN, email PSN, atau data kartu. SQLite hanya berisi nama akun rental, formasi, dan lineup.
- Folder `certs/`, `logs/`, dan `data/` tidak di-commit (lihat `.gitignore`). Untuk `--gate-tls`, buat sertifikat lokal dengan `python3 tools/generate_certificates.py` (otomatis dibuat bila belum ada).
