# Dokumentasi Riset & Pengembangan Server PES 2018 (PS3) — Panduan Untuk Pemula

Dokumen ini merangkum seluruh pengetahuan, metode riset, dan langkah teknis yang telah dilakukan dalam membangun dan menyempurnakan proyek **Server PES 2018 (PS3 US `BLUS31612`, Patch `1.05.02`)** pada repositori ini.

Bahasa di dokumen ini sengaja dibuat sederhana agar **orang awam** yang baru ingin belajar membuat atau memahami *private server* game konsol dapat mengerti **apa yang sebenarnya terjadi di balik layar**, **mengapa hal ini mungkin dan bisa dilakukan**, serta **bagaimana cara menelitinya langkah demi langkah**.

---

## 1. Gambaran Besar: Kenapa Game PS3 Bisa Punya Server Sendiri?

Saat Anda menekan menu **Online** di PS3 (PES 2018), konsol sebenarnya hanya melakukan hal yang sama seperti browser saat membuka website:
1. **Bertanya alamat IP** ke DNS server (*"Alamat server Konami IP-nya berapa?"*).
2. **Menghubungi server** lewat HTTP/HTTPS dan TCP untuk login, cek profil, daftar room, dan cari lawan.
3. **Menghubungi server STUN** (UDP) untuk mengetahui alamat IP & port publik PS3 agar dua PS3 bisa saling terhubung (*Peer-to-Peer / P2P*).

Karena server resmi Konami untuk PES 2018 sudah tutup, kita bisa membuat **server pengganti** dengan cara:
- Mengarahkan **DNS pada PS3** ke IP server kita sendiri (`back-end/network/dns_server.py` di UDP port `53`).
- Menyediakan layanan tiruan yang **berbicara dengan bahasa yang sama persis** seperti yang diharapkan oleh game PS3 tersebut.

Itulah alasan mengapa proyek ini **mungkin dan bisa dilakukan**: kita tidak mengubah game di dalam PS3-nya, melainkan membuat server yang **menjawab setiap permintaan PS3 sesuai format asli Konami**.

---

## 2. Peta Komponen Proyek Ini

Agar mudah dipahami, bayangkan sistem server ini seperti sebuah **gedung perkantoran**:

| Komponen | Lokasi File Utama | Peran Sederhana |
| :--- | :--- | :--- |
| **Resepsionis Alamat (DNS)** | `back-end/network/dns_server.py` | Menjawab pertanyaan PS3: *"Domain Konami alamatnya di mana?"* → diarahkan ke IP server kita (UDP `53`). |
| **Gerbang Utama (Gate TCP `12000`)** | `back-end/core/gate_server.py` | Jalur komunikasi utama setelah masuk Online. Semua perintah lobby, cari lawan, dan room lewat sini. |
| **Penerjemah Bahasa Rahasia (NCL Codec)** | `back-end/network/ncl_codec.py` | Membuka dan membungkus ulang paket terenkripsi Konami (NCL Frame). |
| **Otak Layanan (RPC Handlers)** | `back-end/core/ncl_rpc_handlers.py` | Menjawab setiap permintaan PS3 (login, profil, buat room, cari lawan, divisi, kompetisi). |
| **Penunjuk Jalan P2P (STUN)** | `back-end/network/stun_server.py` | Membantu PS3 mengetahui IP & port keluarnya agar 2 konsol PS3 bisa bertanding langsung (UDP `3478` / `5740`). |
| **Pengendali Utama & Web API** | `back-end/core/server.py` | Menjalankan semua layanan di atas sekaligus menyediakan API internal (`5739`) untuk dashboard web. |
| **Dashboard Web (Laravel)** | `front-end/` | Tampilan browser di port `8080` untuk memantau pemain, billing PSN, log error, dan tombol Nyala/Mati server. |

---

## 3. Bagaimana Cara Kami Mengetahui "Bahasa Rahasia" Game Ini?

Orang awam sering mengira membuat server game harus menebak-nebak dari nol. Faktanya, ada **2 cara ilmiah** yang digunakan dalam riset ini:

### Metode A: Merekam Lalu Lintas Jaringan (Packet Capture / `.pcap`)
Saat PS3 bermain di server komunitas yang sudah berjalan, kita merekam paket data yang lewat menggunakan `tcpdump` di Linux (skripnya ada di `back-end/capture_komunitas.sh`, `capture_division_komunitas.sh`, `capture_competition_komunitas.sh`, `capture_teamplay_komunitas.sh`).
- File hasil rekaman berekstensi `.pcap`.
- Dari `.pcap`, kita bisa melihat **urutan percakapan** antara PS3 dan server: PS3 kirim apa, server balas apa, kapan waktunya, dan ukurannya berapa byte.

### Metode B: Membaca Program Asli Game (`EBOOT.ELF`)
Jika ada bagian yang masih terenkripsi atau tidak jelas dari rekaman `.pcap`, kita bisa memeriksa file program utama game PS3 (`EBOOT.ELF`) dengan teknik *disassembly* (membaca instruksi mesin PowerPC PS3).
- Dari `EBOOT.ELF`, kita bisa melihat nama-nama perintah (`CMD_*`), pesan error (`ER_SERVER_GONE`, `EYRH1835`), hingga fungsi jaringan (`sys_net` `sendto`/`recvfrom`).

---

## 4. Apa Saja yang Sudah Berhasil Dikerjakan & Dibuktikan Jalan

Berikut daftar fitur dan masalah yang telah dianalisis, diperbaiki, dan diimplementasikan di proyek ini:

### A. Membaca & Membungkus Protokol Gate TCP `12000` (Konami NCL)
Setiap paket yang masuk ke TCP port `12000` tidak berbentuk teks biasa, melainkan **Konami NCL Frame** yang berlapis-lapis:
1. Header 8 byte di-XOR dengan kunci 4-byte (`5B 9F 2E 64`) dan divalidasi dengan MD5.
2. Isi pesan dienkripsi dengan **Blowfish-ECB**, lalu dikompresi dengan **zlib**, dan isinya berformat **MsgPack** (mirip JSON versi biner).
3. Semua proses buka-bungkus ini sudah diimplementasikan di `back-end/network/ncl_codec.py` dan bisa diinspeksi lewat `back-end/tools/ncl_inspector.py`.

### B. Friendly Match (`1v1` Lobby)
- Alur pembuatan room (`CMD_CREATEJOIN_ROOM`), masuk room (`CMD_JOIN_ROOM_NTL`), pengaturan tim/fase pertandingan (`CMD_SET_GAMEENV`, `CMD_ENTRY_GAME`, `CMD_SET_GAMEMEMBER`, `CMD_CHANGE_GAMEPHASE`), serta pertukaran alamat P2P antar dua PS3 sudah berjalan.

### C. Quick Match (`OC_QUICK`)
- **Masalah awal:** Dua PS3 gagal bertemu atau muncul pesan *failed to connect with opponent* (`EYRH1835`), sementara di mode Friendly Match bisa terhubung.
- **Hasil riset (`quickmatch_komunitas.pcap` & log `gate_12000_packets.jsonl`):**
  - Ditemukan perbedaan perilaku pada antrean matching, `rqid` pada push `CMD_WATCH_MATCHING`, serta bagaimana PS3 menguji koneksi STUN dan `CMD_SET_GAMERELAY_CHECK_RES`.
  - Perbaikan diterapkan di `back-end/core/ncl_rpc_handlers.py` dan diverifikasi dengan unit test di `back-end/tests/verify_pes2018.py`.

### D. Online Division (`OC_RANK`) & Online Competition (`COMPE`)
- **Hasil riset (`division_komunitas.pcap` & `competition_komunitas.pcap`):**
  - Mode Division membutuhkan handler `CMD_GET_DIVISION_INFO`.
  - Mode Competition membutuhkan serangkaian handler `CMD_*_COMPLG*` dan pemisahan antrean `CMD_START_MATCHING` berdasarkan `(matching_type, compe_id)` agar pemain dari mode berbeda tidak saling bertabrakan.
  - Seluruh handler terkait telah ditambahkan ke `back-end/core/ncl_rpc_handlers.py` beserta skenario ujinya di `back-end/tests/verify_pes2018.py`.

### E. Penyiapan Server VPS, Web Dashboard, & Perbaikan Operasional
- Penyesuaian konfigurasi IP publik/privat VPS dan NAT port forwarding.
- Perbaikan bug `PermissionError` pada file log STUN (`back-end/network/stun_server.py`) dan integrasi kontrol daya service `pes2018.service` dengan web Laravel (`front-end/`).

---

## 5. Riset Terkini yang Sedang Berjalan: Team Play Lobby (`MULTI` / 11v11)

Mode **Team Play Lobby** sedikit berbeda dari mode 1v1 biasa karena melibatkan banyak pemain sekaligus dalam satu sesi (*relay*).

### Apa Masalah yang Terjadi Sekarang?
1. Saat pemain selesai mengatur match room di Team Play dan memilih tipe pemain (*Existing Player*), PS3 meminta alamat server relay lewat perintah `CMD_GET_GAMERELAY`.
2. Server kita membalas `game_sycom: "P2P"` dan mengarahkan PS3 ke **UDP port `3479`** (`gamerelay`).
3. Di log VPS (`back-end/logs/power_stdout.log` dan `error_tracker.log`), terlihat PS3 langsung mengirim paket **7 byte** non-STUN ke UDP `3479` setiap ~1 detik (contoh: `c20c048f5d7721`, `fcf4fc77a58fd9`, dst.).
4. Karena port `3479` di server kita saat ini masih memakai `STUNServer` biasa (yang hanya mengerti format STUN), paket 7 byte itu dianggap rusak dan dibuang (`Ignored non-binding/malformed STUN packet`). Setelah ~38 detik tidak mendapat jawaban, PS3 mengirim error `CMD_SET_GAMERELAY_ERROR (error_code=ER_SERVER_GONE)` dan layar hanya berputar loading.

### Apa yang Sudah Berhasil Diungkap dari `teamplay_komunitas.pcap` & `EBOOT.ELF`?
Dari rekaman traffic server komunitas (`teamplay_komunitas.pcap`), ternyata port UDP `3479` melakukan **dua tugas sekaligus**:
1. **Fase 1 (STUN):** Menjawab permintaan STUN Binding standar (`0001... 2112A442`) dengan balasan `92B` STUN (bagian ini sudah didukung oleh `STUNServer` kita).
2. **Fase 2 (Protokol GameRelay Konami):** Setelah STUN, terjadi percakapan khusus non-STUN:
   - **Client → Server (`7B`):** `F7 13 DF F9 6E 13 79` (paket *probe* awal).
   - **Server → Client (`3B`):** `C3 7C 4C` (balasan penerimaan awal; setelah menerima 3 byte ini, PS3 langsung berhenti loading dan masuk ke tahap berikutnya).
   - **Lanjutan:** Client mengirim paket `24B`, `20B` (berulang dengan *counter* inkremental di byte `1..5`), `27B`, lalu server membalas `7B` (`CD4F8A170FE037`), `8B`, `23B`, dan seterusnya untuk sinkronisasi & *relay* data pertandingan (`35B`/`29B`).

Dari analisis biner byte pada `.pcap`, kita juga menemukan pola penyamaran (*obfuscation*) paket GameRelay `3479`:
- Paket dipecah menjadi beberapa segmen (misalnya pada paket `20B`/`23B`/`29B`/`39B`/`45B`: byte `[0]` berubah terpisah, byte `[1..5]` di-XOR dengan 1-byte key + *counter* `1, 2, 3...`, dan byte `[6..end]` di-XOR dengan 1-byte key lain).
- Di sisi program game (`EBOOT.ELF`), jalur pengiriman/penerimaan UDP sudah terlacak ke `Ntl::SocketAddress` (`0x126b464` `sendto` dan `0x126b7a0` `recvfrom`), `NtlHelper::RecvFrom` (`0x12de75c`), serta modul `NTL` (`0x1ee0000..0x1f08000`).

### Kenapa Bagian Ini Belum Selesai & Mengapa Tetap Bisa Diselesaikan?
- **Kendala saat ini:** Di `teamplay_komunitas.pcap`, kita baru memiliki **1 contoh pasangan** `7B -> 3B` (`F713DFF96E1379` → `C37C4C`), sedangkan isi byte `b[1..6]` pada probe `7B` berubah setiap sesi baru. Selain itu, fungsi persis di `EBOOT.ELF` yang menghitung penyamaran multi-segmen untuk `3479` belum ditemukan (pemindaian loop XOR standar di `EBOOT.ELF` baru menemukan codec NCL, HMAC, RC4, dan enkripsi save data).
- **Mengapa ini tetap sangat mungkin dilakukan:**
  1. **Cara paling cepat (analisis `.pcap` tambahan):** Cukup merekam **1 sesi singkat lagi (5–10 detik)** saat masuk Team Play room di server komunitas. Dengan membandingkan **2 pasangan** `7B -> 3B` dari sesi yang berbeda, hubungan matematis antara probe `7B` client dan balasan `3B` server hampir selalu bisa langsung terlihat.
  2. **Cara pelacakan biner lanjutan:** Melanjutkan penelusuran *call-graph* di `EBOOT.ELF` dari pemanggil `NtlHelper` (`0x12ecea0`) hingga menemukan pembentuk paket `7B` dan pemeriksa balasan `3B`.

---

## 6. Alur Belajar Jika Ingin Melanjutkan Riset Ini Secara Mandiri

Bagi siapa pun yang ingin mempelajari atau meneruskan proyek ini:
1. **Pahami alur protokol dulu** lewat `back-end/KONTEKS_RISET_PORT_12000.md` dan `back-end/core/ncl_rpc_handlers.py`.
2. **Belajar membaca log server** di `back-end/logs/gate_12000_packets.jsonl` dan `back-end/logs/error_tracker.log` untuk melihat perintah apa yang dikirim PS3 tepat sebelum error muncul.
3. **Gunakan skrip capture (`capture_*.sh`)** untuk merekam perbandingan perilaku server komunitas saat menemukan mode yang belum berjalan.
4. **Selalu uji perubahan dengan unit test** di `back-end/tests/verify_pes2018.py`:
   ```bash
   cd back-end
   python3 -m unittest tests/verify_pes2018.py -v
   ```
   Tujuannya memastikan perbaikan di satu mode (misalnya Team Play) tidak merusak mode lain yang sudah berjalan (Friendly Match, Quick Match, Division, Competition).
