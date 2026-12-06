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
- Handler `CMD_LEAVE_ONLINE_MODE` (parser balasan EBOOT `va=0x015ae9f8` hanya membaca `msgid`/`rqid`/`result`): balas `NOERR`, keluarkan PS3 dari antrean Quick Match dan lobby, catat `[ONLINE] ... left online mode`.

### Changed
- `print()` di server diganti logger agar tercatat di file.
- Builder push (`_entry_game_push`, `_roomstate_push`, dll.) menggantikan dict yang ditulis ulang di banyak handler. Balasan & push ke PS3 terverifikasi identik byte-per-byte (167 pertukaran RPC).
- `generate_certificates.py` dipindah ke `tools/`; sertifikat dibuat otomatis saat `--gate-tls` dipakai.
- `DNS_CONFIG['research_mode']` sekarang benar-benar dibaca oleh DNS server.
- README & panduan DNS disesuaikan dengan alur yang terverifikasi (port 80 & 12000).
