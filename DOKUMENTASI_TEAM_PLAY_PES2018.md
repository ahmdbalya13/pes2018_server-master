# Dokumentasi Teknis: Perbaikan & Implementasi Team Play (11v11 / 11vCOM) PES 2018 PS3

Dokumen ini merangkum analisis akar masalah, temuan protokol (dari `teamplay_komunitas.pcap` dan `EBOOT.ELF`), implementasi pada server, serta panduan verifikasi dan pengembangan lanjutan khusus untuk mode **Team Play (`MULTI`)** di PES 2018 PS3 (`BLUS31612`, Patch `1.05.02`).

---

## 1. Latar Belakang Masalah

Sebelumnya, saat pemain mencoba masuk atau membuat room di mode **Team Play (11v11 / 11vCOM)**, konsol PS3 mengalami:
- Stuck di layar loading selama ±3–5 menit, lalu gagal dengan pesan: **"You were unable to join the session"**.
- Di log Gate TCP (`12000`), PS3 berulang kali mengirim:
  ```json
  {"msgid": "CMD_SET_GAMERELAY_ERROR", "error_code": "ER_SERVER_GONE"}
  ```
- Sementara mode 1v1 (**Friendly Match**, **Quick Match**, **Division**, **Competition**) berjalan normal karena menggunakan jalur P2P langsung tanpa GameRelay UDP `3479`.

---

## 2. Hasil Riset Protokol (`teamplay_komunitas.pcap` & `EBOOT.ELF`)

Dari dekripsi trafik Gate TCP (`15010`) dan analisis 11.723 paket UDP `3479` pada `teamplay_komunitas.pcap` serta verifikasi binary `EBOOT.ELF`, ditemukan dua lapisan penting yang wajib dipenuhi server:

### A. Lapisan Gate TCP (`12000`)

1. **Tracking Mode Online (`CMD_JOIN_ONLINE_MODE` / `CMD_LEAVE_ONLINE_MODE`)**
   - Saat pemain masuk menu Team Play, PS3 mengirim `CMD_JOIN_ONLINE_MODE` dengan `online_mode: "MULTI"`.
   - Server harus menyimpan state `online_mode` per pemain agar respon GameRelay hanya aktif pada sesi Team Play dan tidak merusak mode `FREE` / `OC_QUICK`.

2. **Format Balasan `CMD_GET_GAMERELAY`**
   - Terverifikasi langsung dari `teamplay_komunitas.pcap` (frame `#44` dan `#89`):
     ```json
     {
       "msgid": "CMD_GET_GAMERELAY",
       "rqid": 59,
       "client": "NETCLIENT",
       "result": "NOERR",
       "game_sycom": "P2P",
       "gamerelay": {
         "gamerelay_index": 0,
         "grid": 1,
         "ip_addr": "<IP_SERVER_SESUAI_SPLIT_HORIZON>",
         "port": 3479,
         "sg_identifier": ""
       }
     }
     ```
   - Catatan penting:
     - `game_sycom` harus **`"P2P"`** (bukan `"CS"` atau `"SC"`).
     - `sg_identifier` harus string kosong `""`.
     - `ip_addr` menggunakan `resolve_ip_for_client(client_ip)` (split-horizon: LAN IP `192.168.1.10` untuk klien lokal, IP publik untuk klien internet).

3. **Format Balasan `CMD_GET_SERVER_ENV`**
   - Saat berada di sesi Team Play / room, `proto_opt` wajib menyertakan `Domain.KeyExchangeEncryptionKey` sebagai **array 16 integer** (byte dari `PESSERVERKEY2018`), **bukan string**:
     ```json
     "KeyExchangeEncryptionKey": [80, 69, 83, 83, 69, 82, 86, 69, 82, 75, 69, 89, 50, 48, 49, 56]
     ```
   - Terverifikasi di `EBOOT.ELF` (`0x00c8d428 -> 0x1d9f3d8`): PS3 memakai parser array angka untuk key ini.

---

### B. Lapisan UDP `3479` (GameRelay Multiplexed dengan STUN)

Port UDP `3479` dipakai bersamaan oleh **STUN Binding** (`0x0001 -> 0x0101`) dan protokol **GameRelay** milik Konami `Domain` (`KeyExchange` + `Ping` + `AccessLineTester`).

1. **Enkoding Wire (Backwards Cumulative XOR)**
   - Seluruh paket UDP `3479` non-STUN dibungkus layer XOR mundur:
     - `raw[0]`: byte header/flag (`0xC0..0xFF` untuk kontrol/handshake, `0x80..0xBF` untuk data sesi)
     - `raw[i] = plain[i] ^ raw[i+1]` untuk `i = n-2` mundur ke `1`
     - `raw[n-1]`: 1-byte random seed `k`
   - Proses decode: `plain[i] = raw[i] ^ raw[i+1]`.

2. **Alur Handshake & Link-Up Asli (Menuju Masuk Room)**
   | Waktu Relatif | Arah | Ukuran | Fungsi |
   | :--- | :--- | :--- | :--- |
   | `t = 0.00s` | `PS3 -> Server` | `7B` | Probe / permintaan KeyExchange |
   | `t = 0.28s` | `Server -> PS3` | `259B` | Respon KeyExchange (terenkripsi dengan `PESSERVERKEY2018`) |
   | `t = 0.30s` | `PS3 -> Server` | `24B` | Konfirmasi KeyExchange + mulai Link-Up |
   | `t = 0.32s..0.58s` | `PS3 -> Server` | `20B` / `27B` | Ping / uji koneksi awal |
   | `t = 0.43s..0.82s` | `Server -> PS3` | `7B`, `8B`, `23B` | Link-Up ACK & PONG |
   | `t = 0.61s..0.85s` | `PS3 -> Server` | `35B` | Masuk fase aktif / quality check |
   | `t = 0.89s..2.18s` | `Server -> PS3` | `39B`, `13B`, `45B`, `29B` | Balasan sesi & keepalive (paced ~50 ms) |
   | `t = 0.91s..2.18s` | `PS3 -> Server` | `26B` | Paket kualitas jalur (`AccessLineTester`) |
   | **`t = 2.19s`** | **`PS3 -> Gate TCP`** | **`CMD_SET_GAMEENV`** | **PS3 berhasil masuk ke dalam Room Team Play** |

3. **Ringkasan Eksperimen yang Terbukti Gagal (Jangan Diulangi)**
   - Tidak membalas UDP `3479` → PS3 retry `7B` 10x (tiap 1 detik) lalu `ER_SERVER_GONE`.
   - Membalas `259B` berawalan `02 00 01` + SHA256 → diabaikan total oleh PS3 (bukan format wire valid).
   - Membalas `3B` (`ACK_CONST ^ probe[6]`) → diabaikan total oleh PS3 (tidak ada paket `3B` di `teamplay_komunitas.pcap`).
   - Membalas `7B` echo saja → menghentikan retry 1 detik, tetapi tetap timeout `ER_SERVER_GONE` di detik ke-38.
   - Membalas paket `S->C` dengan `raw[0]` hardcoded atau pacing 1:1 terlalu cepat (23 ms) → ditolak atau kehabisan sequence sebelum detik ke-2,2 (`CMD_SET_GAMEENV`).

---

## 3. File yang Diubah & Arsitektur Implementasi

| File | Peran & Perubahan |
| :--- | :--- |
| `back-end/core/ncl_rpc_handlers.py` | Tracking `online_mode` (`CMD_JOIN_ONLINE_MODE` / `CMD_LEAVE_ONLINE_MODE`), `CMD_GET_SERVER_ENV` dengan `KeyExchangeEncryptionKey` array 16 integer, dan `CMD_GET_GAMERELAY` dengan `game_sycom='P2P'`, `sg_identifier=''`, dan nested `gamerelay`. |
| `back-end/network/gamerelay_server.py` | Handler `GameRelayHandler` di UDP `3479`: wire codec (`decode_wire_packet` / `encode_wire_packet`), respon `7B -> 259B` (`REFERENCE_HANDSHAKE_259B`), pacing sequence `S->C` ber-timestamp (`0..10s`), peer table, serta logging detail ke `logs/gamerelay_3479_packets.jsonl`. |
| `back-end/network/gamerelay_session1_data.py` | Data 191 paket `S->C` terverifikasi (ber-timestamp 0–10 detik) dari Sesi 1 `teamplay_komunitas.pcap` yang cocok dengan Session Key hasil `REFERENCE_HANDSHAKE_259B`. |
| `back-end/network/stun_server.py` | Multiplexing paket non-STUN di UDP `3479` ke callback `non_stun_handler` tanpa mengganggu STUN Binding `0x0001 -> 0x0101`. |
| `back-end/core/server.py` | Inisialisasi `GameRelayHandler` dan menghubungkannya ke `STUNServer` pada port `3479`. |
| `back-end/tests/verify_pes2018.py` | Unit test otomatis untuk `CMD_JOIN_ONLINE_MODE`, `CMD_GET_SERVER_ENV`, `CMD_GET_GAMERELAY` (LAN & public split-horizon), non-regresi Friendly 1v1, multiplexing STUN+GameRelay UDP `3479`, dan round-trip wire codec (**27/27 test PASS**). |

---

## 4. Cara Verifikasi & Menjalankan di PC Server Lokal

### A. Menjalankan Unit Test (Windows / Linux)
```bash
cd pes2018_server-master/back-end
python3 -m unittest tests.verify_pes2018 -v
```
Pastikan seluruh **27 test** berakhir dengan `OK`.

### B. Update & Restart di PC Server Linux (`192.168.1.10`)
```bash
cd ~/pes2018_server-master
sudo chown -R g442:g442 ~/pes2018_server-master
git fetch origin
git reset --hard origin/Testing
sudo pkill -f "core/server.py"
cd ~/pes2018_server-master/back-end
sudo env PES_LOCAL_IP=192.168.1.10 PES_PUBLIC_IP= python3 core/server.py
```

### C. Cek Log Diagnosa
- **Log UDP `3479` (GameRelay):**
  ```bash
  tail -n 30 ~/pes2018_server-master/back-end/logs/gamerelay_3479_packets.jsonl
  ```
- **Log Gate TCP (`12000`):**
  ```bash
  grep -E "CMD_CREATEJOIN_ROOM|CMD_GET_GAMERELAY|CMD_SET_GAMERELAY|CMD_SET_GAMEENV|CMD_LEAVE_ROOM" ~/pes2018_server-master/back-end/logs/gate_12000_packets.jsonl | tail -n 20
  ```

---

## 5. Status Saat Ini & Rencana Pengembangan Lanjutan

### Sudah Berhasil
- Pembuatan room **Team Play (11v11 / 11vCOM)** di PS3 berhasil tanpa error `Unable to join the session` maupun `ER_SERVER_GONE`.
- Seluruh mode lain (**Friendly 1v1**, **Quick Match**, **Division**, **Competition**) tetap aman dan tidak terdampak regresi.

### Catatan & Pengembangan Tahap Berikutnya
1. **Durasi Keepalive Sesi (>10 detik):**
   - Saat ini `SESSION1_S2C_TIMED` mencakup 10 detik pertama (cukup untuk melewati handshake, `AccessLineTester`, dan masuk room). Jika room dibiarkan idle lama atau masuk ke pertandingan, perlu diperluas dengan keepalive dinamis atau data `S->C` lanjutan agar tidak timeout di tengah lobby/match.
2. **Multi-Player Join & Relay Pertandingan (2+ Konsol PS3):**
   - Perlu pengujian 2 konsol PS3 (host + joiner) masuk ke room Team Play yang sama untuk memverifikasi alur `CMD_JOIN_ROOM_NTL`, sinkronisasi `CMD_REQWATCHL_ROOMPLAYERLIST_NTL`, serta forwarding paket UDP `3479` antar-peer selama pertandingan berlangsung.
3. **Deploy ke VPS Produksi (`main` / `103.127.133.14`):**
   - Lakukan merge dari branch `Testing` ke `main` **hanya setelah** pengujian multi-player (minimal 2 konsol masuk room dan bermain hingga selesai) dinyatakan stabil di PC server lokal.
