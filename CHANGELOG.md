# Changelog

## [Unreleased] - 2026-12-06

### Removed
- Sisa proyek PES 2021 (PC/WordPress) yang tidak dipakai server PES 2018: `team_lobby_server.py`, `game_server.py` (dan duplikatnya `core/game_server.py`), `launcher/`, `lobby_room.py`, `match_*.py`, `models.py`, `app.py`, `admin_panel.py`, `auth/` (WordPress login & auth TLS 50137), `core/network_manager.py`, `core/network_monitor.py`, `core/server_emulator.py`, `config/hosts.py`, `setup_certs.py`, `pes_emulator.py`, `package*.json`, `node_modules.zip`, `build/`, `dist/`, dan file catatan/log lama.
- File hasil runtime yang ikut ter-commit: `__pycache__/`, `logs/`, `pes_packets_detailed.json`, `connection_analysis.txt`.
- Key TLS dari repo (`certs/`). Catatan: key lama masih ada di riwayat git, jadi buat sertifikat baru bila TLS dipakai.
- Kode mati: handler `CMD_GET_BLOCKLIST` duplikat yang tidak pernah tereksekusi, `pop_pending_pushes`, `_queue_push`, `save_analysis`, metode `MatchManager`/`SimpleLobby` yang tidak dipanggil, key config yang tidak dibaca (`NETWORK_CONFIG`, `auth_port`, `secret_key`, `positions`, dll.).

### Added
- `config/logging_setup.py`: semua log ke `logs/pes_server.log`, error/warning ke `logs/error.log`, dengan kode error dan lokasi `file:baris fungsi()`; exception tak tertangani dicatat sebagai `SYS-001`.
- Perintah NCL yang belum punya handler kini dicatat sebagai `NCL-001 UNHANDLED` (balasan ke PS3 tetap sama).
- Peringatan untuk frame NCL dengan MD5 salah, frame gagal didekripsi, dan data non-NCL di port 12000.
- `.gitignore`, DocBlock (docstring) di semua modul/kelas/fungsi, 2 tes baru untuk logging.
- Handler `CMD_SEND_LOG`, `CMD_CHECK_CHEAT`, `CMD_CHECK_STRING` (muncul sebagai `NCL-001` saat uji PS3 nyata). Parser balasan di EBOOT hanya membaca `msgid`/`rqid`/`result`, jadi balasannya tetap `NOERR`; isi permintaannya (log dari PS3, checksum, teks yang dicek) kini dicatat di `pes_server.log`.
- **Perbaikan buat room Friendly Match (VZLN128).** Server hanya mengirim 2 dari 8 field `game_env` (`CMD_WATCH_DECIDE_GAMEENV` dan `gameenv` di daftar room) karena `game_env` dari PS3 (blob MessagePack bersarang) tidak terbaca, dan `side` tidak ada di `CMD_REQWATCHL_ROOMPLAYERLIST_NTL`. Akibatnya PS3 keluar dari room baru dengan `error_code=VZLN128`. Sekarang codec menyimpan byte asli blob bersarang (`RawStr` + `decode_nested_map`), `game_env` 8 field disimpan per room dan dikirim balik utuh, dan `side` dikirim (diverifikasi di parser EBOOT `va=0x015d8fd4`, `0x0160b1c8`, `0x015bbf04`, `0x015bdac4`).
- **Kunci P2P (`KeyExchangeEncryptionKey` "PESSERVERKEY2018") kini terkirim.** PS3 hanya meminta `CMD_GET_SERVER_ENV` dua kali: saat login menu dan tepat setelah `CMD_JOIN_ONLINE_MODE`, tidak pernah di dalam room. Server dulu hanya memberi kunci kalau PS3 sudah di room/Quick Match, jadi PS3 tidak pernah menerimanya, dan `VZLN128` tetap muncul setelah perbaikan `game_env`. Sekarang `CMD_JOIN_ONLINE_MODE` mencatat mode online (`[ONLINE] ... joined online mode`), `CMD_GET_SERVER_ENV` setelahnya membawa kunci (sama dengan balasan 296B server komunitas), dan `CMD_LEAVE_ONLINE_MODE`/`CMD_LOGIN` menghapusnya lagi.
- **Header balasan terkompresi diperbaiki.** Header dalam NCL ditulis `(panjang_asli, panjang_zlib, flag)`, padahal PS3 menulis dan membaca `(panjang_zlib, panjang_asli, flag)` (penulis frame EBOOT `va=0x012637f0`, dan 206 frame terkompresi dari PS3 nyata). PS3 membaca melewati ujung frame, membuang balasannya, lalu menunggu sampai timeout. Ini terlihat pada uji 2026-12-06 09:56: `CMD_GET_SERVER_ENV` berkunci P2P (296B) tidak pernah diproses dan PS3 berhenti sebelum masuk lobby. Yang terdampak adalah semua balasan > 800B: `GET_SERVER_ENV` berkunci, daftar pemain room 2 orang, dan `CMD_WATCH_MATCHING` (Quick Match). `unpack_ncl_inner_payload` kini juga membaca frame terkompresi PS3 langsung, tanpa fallback.
- Pembuat room kini menerima push `CMD_REQWATCHL_ROOMLIST` `ADD` untuk room-nya sendiri. Sebelumnya ia dikecualikan, padahal masih memantau daftar room, sedangkan pemain yang join menerima `UPDATE` untuk room yang dimasukinya (alur dari server komunitas). Uji 2026-12-06 10:06 masih berakhir `VZLN128` setelah kunci P2P dan perbaikan header.
- `npid` di daftar pemain room, `JOIN_ROOM_NTL` (`room_owner`), dan anggota Quick Match kini memakai SceNpId asli PS3 dari `CMD_SET_CURRENTPLAYER`. Sebelumnya dipakai nilai tetap `opt='a5idps3'` (milik PS3 .35), padahal PS3 .48 mengirim `a0idps3`.
- `CMD_REQWATCHL_ROOMPLAYERLIST_NTL` untuk room yang sudah dihapus kini membalas daftar kosong. Sebelumnya server memasukkan PS3 peminta sebagai satu-satunya anggota room yang sudah tidak ada (uji 2026-12-06 10:19:54, PS3 .35 terus meminta room 101 setiap 3 detik).
- **Quick Match: hasil pencarian kini dikirim ke kedua PS3.** `CMD_WATCH_MATCHING` adalah push dari server (parsernya `va=0x0160f1a8` berada di kelompok parser push `WATCH_*`), bukan permintaan dari PS3. Server dulu hanya menjawab kalau PS3 memintanya, jadi PS3 pertama akan terus "mencari". Sekarang begitu dua PS3 mengantre lewat `CMD_START_MATCHING`, keduanya menerima `CMD_WATCH_MATCHING` (`FOUND`, 2 anggota, owner = yang mengantre lebih dulu) dengan `rqid` dari `CMD_START_MATCHING` masing-masing. Pencarian, pasangan, dan hasilnya dicatat di log sebagai `[QUICKMATCH]`. Pasangan juga dihapus saat `CMD_LEAVE_ONLINE_MODE`.
- Handler `CMD_SEND_MATCHING_RESULT` (laporan PS3 setelah mencoba P2P dengan lawan Quick Match): balas `NOERR` dan catat `vs_member`, `error_code`, `game_sycom`. `error_code` yang tidak kosong juga masuk `error.log` sebagai `NCL-002`.
- Handler `CMD_REQWATCHL_BLOCK_MATCH_LIST` (daftar match yang sedang berjalan di blok, parser `va=0x015b8bd8`): sementara dibalas daftar kosong, karena server belum mencatat match yang sedang berjalan.
- Kode error baru `NCL-002` (PS3 melaporkan `error_code` sendiri, mis. `VZLN128`) dan `NCL-003` (struct bersarang tidak lengkap), supaya masalah seperti ini masuk `error.log`.
- Handler `CMD_LEAVE_ONLINE_MODE` (parser balasan EBOOT `va=0x015ae9f8` hanya membaca `msgid`/`rqid`/`result`): balas `NOERR`, keluarkan PS3 dari antrean Quick Match dan lobby, catat `[ONLINE] ... left online mode`.

### Changed
- `print()` di server diganti logger agar tercatat di file.
- Builder push (`_entry_game_push`, `_roomstate_push`, dll.) menggantikan dict yang ditulis ulang di banyak handler. Balasan & push ke PS3 terverifikasi identik byte-per-byte (167 pertukaran RPC).
- `generate_certificates.py` dipindah ke `tools/`; sertifikat dibuat otomatis saat `--gate-tls` dipakai.
- `DNS_CONFIG['research_mode']` sekarang benar-benar dibaca oleh DNS server.
- README & panduan DNS disesuaikan dengan alur yang terverifikasi (port 80 & 12000).
