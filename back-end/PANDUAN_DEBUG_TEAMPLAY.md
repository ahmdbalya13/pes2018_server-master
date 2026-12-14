# Team Play Debug Runner (Ubuntu)

Script:

```text
back-end/run_teamplay_debug.sh
```

adalah helper untuk menjalankan server lokal Ubuntu saat mencoba reproduce error Team Play:

```text
You were unable to join the session
```

Script ini tidak mengubah kode server. Dia hanya menjalankan server dan mengumpulkan log.

---

## Cara pakai

Masuk ke folder:

```bash
cd /path/to/pes2018_server-master/back-end
chmod +x run_teamplay_debug.sh
```

Jalankan:

```bash
./run_teamplay_debug.sh
```

Lalu:

1. Biarkan terminal tetap jalan.
2. Coba Team Play dari PS3.
3. Setelah error muncul, tekan `Ctrl+C`.
4. Kirim file log yang dihasilkan.

---

## Output yang dibuat

### 1. Log server

```text
logs/teamplay_try.txt
```

Berisi seluruh output server Python, termasuk HTTP/NTL, gate, RPC, dan error saat runtime.

### 2. Ringkasan debug

```text
logs/teamplay_debug_summary.txt
```

Berisi:

- daftar file log terbaru,
- tail `error_tracker.log`,
- tail `ntl_http_requests.jsonl`,
- tail `gate_12000_packets.jsonl`,
- tail `gamerelay_3479_packets.jsonl`,
- tail `stun_requests.jsonl`.

### 3. Optional pcap

Kalau script dijalankan dengan `sudo` dan `tcpdump` tersedia:

```text
logs/teamplay_local_try_<timestamp>.pcap
```

---

## Opsi

### Filter IP PS3

Kalau ingin pcap lebih fokus:

```bash
PS3_IP=192.168.1.35 sudo ./run_teamplay_debug.sh
```

### Public IP eksplisit

Kalau server butuh IP yang diiklankan manual:

```bash
PUBLIC_IP=192.168.1.10 sudo ./run_teamplay_debug.sh
```

### Tanpa pcap

Kalau tidak mau tcpdump:

```bash
NO_CAPTURE=1 ./run_teamplay_debug.sh
```

### Python selain `python3`

```bash
PY_BIN=/usr/bin/python3 ./run_teamplay_debug.sh
```

---

## Catatan penting

Script ini **tidak** memakai:

```bash
--gamerelay-diag
```

Jadi STUN 3479 tetap normal dan tidak mengganggu percobaan join normal.

Script ini juga tidak mengubah protokol, tidak menambah handler, dan tidak membalas paket UDP 3479.

---

## File yang harus dikirim setelah reproduce

Kirim:

```text
back-end/logs/teamplay_try.txt
back-end/logs/teamplay_debug_summary.txt
back-end/logs/teamplay_local_try_<timestamp>.pcap  (kalau ada)
```

Dengan itu saya bisa menentukan apakah gagal di:

- `CMD_JOIN_ROOM_NTL`,
- `CMD_GET_GAMERELAY`,
- `CMD_SET_GAMERELAY_ERROR`,
- billing / `ERR_AUTH`,
- entry/auto-start state,
- atau handshake UDP 3479.
