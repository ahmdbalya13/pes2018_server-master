# PES 2018 (PS3) Local Rental Server — G442 Playstation

Server privat lokal dan perangkat riset protokol untuk **Pro Evolution Soccer 2018 (PlayStation 3)** di jaringan LAN rental **G442 Playstation**.
Diadaptasi dari source code sebelumnya (PES 2021 PC / WordPress) agar sesuai dengan **Proposal Pengembangan Server Online PES 2018 (PS3)**.

> [!IMPORTANT]
> **Status Proyek (Sesuai Proposal Bagian 6):**
> Protokol biner/TLS asli PES 2018 PS3 tetap harus diamati langsung melalui **Tahap 1 (Riset)** menggunakan PS3 uji coba di jaringan rental. Repositori ini menyediakan seluruh perangkat Tahap 1 (DNS Pencatat + Traffic Probe) dan kerangka server lokal Tahap 2 (Friendly Match, Profil/Lineup SQLite, STUN, TLS 1.0–1.2).

---

## Perubahan Utama dari PES 2021 (PC) ke PES 2018 (PS3)

1. **Target Game & Platform**: Diubah dari `PES 2021 (PC/Steam)` menjadi `PES 2018 (PS3)` di `config/config.py` dan `core/server.py`.
2. **Domain & DNS Pencatat (`network/dns_server.py`)**:
   - Diperbarui dari domain PES 2021 PC (`pes21-pc.konamionline.com`, `pes21-x64-*`) ke domain PES 2018 PS3 & Konami (`pes18-ps3.konamionline.com`, `*.cs.konami.net`, `*.service.konami.net`, `*.konamionline.com`).
   - Memperbaiki bug `dnspython` forwarding dan bug port suffix pada nama domain.
   - Menggunakan IP LAN PC secara otomatis (`get_local_lan_ip()`), bukan `127.0.0.1`, agar PS3 di jaringan rental dapat terhubung.
   - Mode Riset Tahap 1 mencatat seluruh query DNS PS3 ke `logs/dns_discovery.jsonl`.
3. **Traffic & Protocol Analyzer (`pes_analyzer.py`, `network/packet_decoder.py`)**:
   - Menangkap koneksi TCP/UDP pada port kandidat (`80, 443, 5739, 5740, 5743, 50137` TCP dan `3478, 3658, 5730, 5731` UDP).
   - Mendeteksi versi TLS (TLS 1.0/1.1/1.2), SNI hostname, HTTP, STUN, dan header biner Konami/PS3.
   - Menghasilkan laporan Tahap 1 di `connection_analysis.txt`.
4. **Kompatibilitas TLS PS3 (`auth/auth_server.py`, `generate_certificates.py`)**:
   - Diubah dari `TLSv1_3` (yang tidak didukung PS3) menjadi **TLS 1.0 – 1.2**.
5. **Database Profil Lokal (`game/profile_store.py`)**:
   - Menghapus ketergantungan WordPress/MySQL (`wp_login.py`).
   - Diganti dengan **SQLite** (`data/pes2018_rental.db`) yang hanya menyimpan nama akun rental, formasi, dan lineup (**tidak menyimpan kata sandi/kartu/kredensial PSN**).
6. **Mode Pertandingan Bertahap (`game/match_manager.py`, `game/lobby_manager.py`)**:
   - Tidak lagi memaksa 22 pemain (11v11). Target utama adalah **Friendly Match (1v1 PvP antar-PS3)**, disusul Quick Match, lalu Co-op/11v11 secara bertahap.

---

## Cara Menjalankan

### Tahap 1: Riset (Mencatat Domain, Port, dan Protokol PS3)
Jalankan pada PC Server di jaringan LAN yang sama dengan PS3 uji coba (gunakan Command Prompt/PowerShell sebagai Administrator karena port `53`, `80`, `443` membutuhkan hak admin):

1. Jalankan DNS Pencatat:
   ```bash
   python network/dns_server.py
   ```
2. Jalankan Traffic Probe di terminal lain:
   ```bash
   python pes_analyzer.py --probe
   ```
3. Atur DNS pada PS3 uji coba sesuai [PANDUAN_PS3_DNS.md](PANDUAN_PS3_DNS.md), lalu buka game **PES 2018** -> masuk ke menu **Online**.
4. Tekan `Ctrl+C` pada Traffic Probe untuk menghasilkan laporan `connection_analysis.txt`.

### Tahap 2: Menjalankan Server Prototipe
1. Jalankan DNS Server:
   ```bash
   python network/dns_server.py
   ```
2. Jalankan STUN Server (NAT traversal LAN):
   ```bash
   python network/stun_server.py
   ```
3. Jalankan Server Utama (HTTP API, Lobby, Profil SQLite):
   ```bash
   python core/server.py
   ```
4. (Opsional) Jalankan Auth TLS Server:
   ```bash
   python auth/auth_server.py
   ```

---

## Panduan Karyawan Rental
Lihat [PANDUAN_PS3_DNS.md](PANDUAN_PS3_DNS.md) untuk langkah pengaturan DNS di PS3 dan cara mengembalikannya ke normal.
