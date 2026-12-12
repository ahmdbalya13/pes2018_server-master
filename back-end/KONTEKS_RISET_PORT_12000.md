# Rangkuman Konteks Teknis R&D — Penyelesaian Enkripsi Blowfish Port 12000 (PES 2018 PS3)

Dokumen ini merangkum seluruh temuan terverifikasi dari riset dan pengembangan server lokal **PES 2018 (PlayStation 3)** di **PES PS3 INDONESIA**, khusus sebagai konteks teknis lengkap untuk menyelesaikan hambatan enkripsi pada **Gate TCP Port `12000`**.

---

## 1. Identitas Klien & Lingkungan Uji
- **Game & Platform:** Pro Evolution Soccer 2018 — PlayStation 3 (Disc/Salinan Resmi)
- **Kode Produk / Region:** `VT088-U1` (`locale: "US"`)
- **Versi Game & API:** `version: "1.05.02"`, `apiLevel: "3"`
- **HTTP User-Agent:** `PS3Application libhttp/4.9.3-000 (CellOS)`
- **Server Lokal:** Ubuntu Server `192.168.1.10` (LAN `192.168.1.0/24`), DNS Primary & Secondary PS3 diarahkan ke `192.168.1.10`.

---

## 2. Urutan Protokol Jaringan yang Sudah Tembus (Tahap 1–3)

| Urutan | Domain | Port & Protokol | Detail Request Klien | Status di Repo |
| :--- | :--- | :--- | :--- | :--- |
| **1** | `*.playstation.net` | `53/udp` (DNS) | Koneksi dasar PSN/CellOS | **Tembus** — di-*forward* ke DNS publik (`network/dns_server.py`) |
| **2** | `pes18-ps3us-stun.cs.konami.net` | `3478/udp` (STUN) | Paket 32B (`attr 0xf000`) & 64B beruntun (`attr 0x9090`, `0x9091` step `0002..0008`) | **Tembus 100%** — dijawab `0x0101` (`XOR-MAPPED-ADDRESS` + `MAPPED-ADDRESS`) oleh `network/stun_server.py` |
| **3** | `ntl.service.konami.net` | `80/tcp` (HTTP) | `POST /ntl/api/GateInfo.php` (`req=7b22...` hex JSON) & fallback `GET /VT088-U1/info/info_us.txt` | **Tembus 100%** — dijawab `200 OK` JSON oleh `core/server.py` |
| **4** | `pes18-ps3us-gate.cs.konami.net` | `12000/tcp` (Konami NCL) | Paket biner **152 byte** tepat ~280 ms setelah `GateInfo.php` | **Header, XOR & MD5 Tembus 100%**; payload 128B terkunci **Blowfish-ECB** (`core/gate_server.py`, `network/ncl_codec.py`) |

### Payload `POST /ntl/api/GateInfo.php` (Decoded dari Hex `req=`)
```json
{
  "titleCode": "PES2018",
  "locale": "US",
  "version": "1.05.02",
  "extra": "",
  "apiLevel": "3"
}
```

---

## 3. Spesifikasi Lengkap Paket Terenkripsi pada `TCP 12000` (Konami NCL)

 Saat koneksi TCP ke `pes18-ps3us-gate.cs.konami.net:12000` terbuka, PS3 langsung mengirim **152 byte** tanpa TLS.

### A. Sampel Paket Mentah (Wire Hex — 2 Koneksi Berbeda Selang 20 Detik)
- **Paket #0 (`12:07:41`):**
  ```text
  5bff2ee45b9f2e65862a258c2e572323f5b24fdfac427303214b2ac45d8523c3adef0d0e3eb0f485118e8f13a3b9d1d5aad9728708edf459dca1fd34cab1c21b5903ef05799fb23d6c13a6fdc66f3f80b3e9c8a7d18b5cabb5b1b9f90194a3ea6da22245786a95c3f9e13fc970f38c18c95e37d7da174b92cff73d50677a97f1ed2a41d42d748e6ca18bf3b867cb871ad7e11763ee1e4042
  ```
- **Paket #1 (`12:08:01`):**
  ```text
  5bff2ee45b9f2e65368c781245bd06f642317c43bdfe19ee214b2ac45d8523c3adef0d0e3eb0f485118e8f13a3b9d1d5aad9728708edf459799541ce3b2761e45903ef05799fb23d6c13a6fdc66f3f80b3e9c8a7d18b5cabb5b1b9f90194a3ea6da22245786a95c3f9e13fc970f38c18c95e37d7da174b92cff73d50677a97f1ed2a41d42d748e6ca18bf3b867cb871ad7e11763ee1e4042
  ```

### B. Lapisan Luar yang Sudah Terpecahkan 100%
1. **Wire XOR Mask (4-Byte Repeating):** `5B 9F 2E 64`
   Seluruh 152 byte di-XOR dengan `5B 9F 2E 64` berulang (`unxored[i] = wire[i] ^ mask[i % 4]`).
2. **Outer Header (24 Byte, Big-Endian):**
   - `unxored[0:2]` (`uint16`): `0x0060` (Flags protokol NCL)
   - `unxored[2:4]` (`uint16`): `0x0080` = `128` byte panjang *ciphertext* (`24 + 128 = 152` byte)
   - `unxored[4:8]` (`uint32`): `0x00000001` (`seq = 1`)
   - `unxored[8:24]` (`16 byte`): **MD5 Checksum** dengan rumus pasti yang sudah tervalidasi `VALID` pada 5/5 paket:
     $$\text{MD5}\big(\text{unxored}[0:8] \;\Vert\; \text{unxored}[24:152]\big)$$

### C. Ciphertext Blowfish-ECB (128 Byte = 16 Blok × 8 Byte, Setelah Di-unXOR)
Dari perbandingan 5 koneksi selama 22 menit (`logs/gate_12000_packets.jsonl`), diperoleh peta blok 8-byte berikut:

```text
Block [00] (000..007): 7ad404a0061a0da7   [KONSTAN]
Block [01] (008..015): f670236a652fdae1   [KONSTAN]
Block [02] (016..023): 4a11a177f826ffb1   [KONSTAN]
Block [03] (024..031): f1465ce35372da3d   [KONSTAN]
Block [04] (032..039): 873ed350912eec7f   [DINAMIS - berubah tiap koneksi: timestamp/nonce]
                       220a6faa60b84f80   (Paket #1)
                       5fba0ce64f59d520   (Paket #2)
                       2a506b9a672c70f3   (Paket #3)
                       e26faf7bc9feee22   (Paket #4)
Block [05] (040..047): 029cc16122009c59   [KONSTAN]
Block [06] (048..055): 378c88999df011e4   [KONSTAN]
Block [07] (056..063): e876e6c38a1472cf   [KONSTAN]
Block [08] (064..071): ee2e979d5a0b8d8e   [KONSTAN]
Block [09] (072..079): 363d0c2123f5bba7   [KONSTAN]
Block [10] (080..087): a27e11ad2b6ca27c   [KONSTAN]
Block [11] (088..095): 92c119b3818865f6   [KONSTAN]
Block [12] (096..103): 946813343ce5b995   [KONSTAN]
Block [13] (104..111): b6b56fb076eba008   [KONSTAN]
Block [14] (112..119): fa14dddc3c54a97e   [KONSTAN]
Block [15] (120..127): 8c7e3907b5816e26   [KONSTAN]
```

**Bukti Kriptografis:**
- Perubahan pada `Block [04]` sama sekali tidak mengubah `Block [05]` maupun blok setelahnya -> membuktikan mutlak **mode operasi ECB (8-byte block cipher)**, bukan CBC/CFB/CTR.
- Berdasarkan arsitektur Konami Fox Engine / PES NCL, *plaintext* di balik Blowfish-ECB ini terdiri atas **Inner Header** diikuti serialisasi **MessagePack** yang memuat field `msgid` (mis. `"CMD_GET_SVRLIST"` / `"CMD_GET_URLLIST"` / `"CMD_GET_SERVER_ENV"`) dan `rqid` (integer).

---

## 4. Apa yang Dibutuhkan untuk Menyelesaikan Port `12000`

1. **Static Blowfish Key PES 2018 (`blowfish_key_hex`) & Endianness Blok (`big` `>II` vs `little` `<II`):**
   - Kunci statis awal yang dipakai klien PES 2018 saat mengenkripsi ke-16 blok di atas.
   - Kriteria kecocokan kunci (*known-plaintext oracle*): saat `7ad404a0061a0da7...` didekripsi dengan kunci yang benar, byte hasil dekripsi akan memunculkan struktur **MessagePack** valid (atau stream `zlib` `78 9c`) yang mengandung string ASCII seperti `msgid`, `rqid`, atau `CMD_`.
2. **Format Inner Header Sebelum MessagePack:**
   - Mengetahui jumlah byte dan arti field *inner header* (mis. 4, 8, 12, atau 16 byte di awal *plaintext* sebelum tag map MessagePack `0x81..0x8f` / `0xde`) serta apakah menggunakan kompresi `zlib`.
3. **Skema Balasan RPC & Negosiasi Session Key:**
   - Memastikan apakah setelah perintah awal (`CMD_GET_SVRLIST` / autentikasi) server tetap memakai *Static Blowfish Key* yang sama atau menyerahkan *Dynamic Session Blowfish Key* untuk koneksi berikutnya (Lobby & Friendly Match).

---

## 5. Peta File & Alat Uji yang Sudah Siap di Repositori

- `config/config.py` -> Bagian `NCL_CONFIG` (`xor_mask_hex`, `blowfish_key_hex`, `blowfish_endian`, `md5_mode`).
- `network/ncl_codec.py` -> Implementasi murni `ncl_xor`, verifikasi/pembuat MD5, `BlowfishCipher` (mendukung `endian='big'` dan `endian='little'`), serta encoder/decoder `MessagePack`.
- `tools/ncl_inspector.py` -> CLI penguji kunci terhadap `logs/gate_12000_packets.jsonl`:
  ```bash
  python3 tools/ncl_inspector.py --key-hex <HEX_KUNCI>
  python3 tools/ncl_inspector.py --key-str "<STRING_KUNCI>"
  python3 tools/ncl_inspector.py --keys-file daftar_kunci.txt
  ```
- `core/gate_server.py` -> Listener TCP port `12000` yang otomatis mendekripsi frame NCL dan mengirim balasan RPC begitu `NCL_CONFIG['blowfish_key_hex']` terisi.
- `logs/gate_12000_packets.jsonl` -> Rekaman 5 paket NCL 152-byte asli dari PS3 uji coba.


---

## 6. Penyelesaian Terverifikasi dari `EBOOT.ELF` (`Patch 1.05.02`)

Melalui analisis statis instruksi PowerPC64 (`EM_PPC64`, Big-Endian) pada `EBOOT.ELF` (`SHA-256: 6a9ad970790983834a1055f8c034776f62fa44a47ba1928fcee8449d0fbb9bbe`), seluruh pengunci pada Bagian 4 di atas telah terpecahkan 100%:

### A. Static Blowfish Key (56 Byte / 448-Bit, Big-Endian `>II`)
- **Alamat di `EBOOT.ELF`:** `va = 0x02600a14` (`file offset = 0x025f0a14`)
- **Titik pemuatan kunci:** `va = 0x00ce3a6c..0x00ce3a78` (`li r5, 56` -> `bl 0x0125b758` `setBlowfishKey` -> `BlowfishCipherWrapper::ctor` `0x012647f4` -> `Blowfish_Init` `0x0180e04c`, memakai tabel P-array standar Schneier di `va = 0x0261f18c`).
- **Nilai Kunci Hex (56 Byte):**
  ```text
  d8890af066c96b40d701aefc436ff9fec98998167a74483d3914730c5c01c03ce28e86e589c4a185f8540651d2eca36b5c1a40eec5e9daae
  ```

### B. Struktur Inner Header (9 Byte `>IIB`, Bukan 8 Byte)
Di `va = 0x012637d4..0x01263848`, sebelum payload MessagePack terdapat **9-byte Inner Header**:
1. `plaintext[0:4]` (`uint32 BE`): `uncompressed_len` (`0x00000073` = `115` byte pada Paket #0/#1)
2. `plaintext[4:8]` (`uint32 BE`): `body_len` (`0x00000073` = `115` byte bila tidak dikompresi)
3. `plaintext[8]` (`uint8`): `is_compressed` (`0x00` = MessagePack mentah, `0x01` = stream `zlib`)
4. `plaintext[9 : 9 + body_len]`: Payload **MessagePack** (diikuti *zero-padding* `\x00` hingga kelipatan 8 byte).

### C. Hasil Dekripsi Paket #0 & Paket #1 dari PS3 Asli
- **Paket #0 (`rqid = 1`):**
  ```json
  {
    "msgid": "CMD_GET_SVRLIST",
    "rqid": 1,
    "svrtype": "GATE",
    "client": "NETCLIENT",
    "timeout": 0,
    "lang": "US",
    "patch_version": "1.05.02",
    "dlc_version": "0.00"
  }
  ```
- **Paket #1 (`rqid = 2`):** Identik seluruhnya kecuali `"rqid": 2` yang jatuh tepat pada byte ke-38 (`Block [04]` offset `32..39`), menjelaskan mengapa hanya `Block [04]` yang berubah antar koneksi.

### D. Skema Balasan `CMD_GET_SVRLIST` Resmi (`va = 0x0159db04..0x0159e380`)
Parser `CMD_GET_SVRLIST` pada PS3 memeriksa field dan tipe berikut secara ketat:
- `"msgid"`: `"CMD_GET_SVRLIST"` (*string*)
- `"rqid"`: `<int>`
- `"result"`: **`"NOERR"`** (*string*, **bukan** integer `0` — diverifikasi pada 16 referensi `va = 0x02272880` / `0x02283000`)
- `"server_num"`: `<int>` (jumlah elemen `svrlist`)
- `"svrlist"`: *array of map* dengan key wajib:
  - `"svrtype"`: `"GATE"` / `"MENU"` (*string* — PS3 memilih entri `"MENU"` untuk koneksi RPC menu online berikutnya)
  - `"svraddr"`: `<string IP server LAN>`
  - `"svrport"`: `<int port TCP NCL>`
  - `"player_num"`: `<int>`
  - `"max_player_num"`: `<int>`
  - `"svrgid"`: `<int>`


---

## 7. Diagnosis "Service unavailable at this time" & Skema RPC Lanjutan (Terverifikasi `EBOOT.ELF`)

### A. Penyebab dari log uji PS3 `192.168.1.106` (03:26)
| rqid | Perintah | Status lama | Penyebab (dari deserializer PS3) |
| :--- | :--- | :--- | :--- |
| 1 | `CMD_GET_SVRLIST` | ✅ Diterima | — |
| 2, 6 | `CMD_GET_URLLIST` (`va=0x015a1c24`) | ❌ Gagal | Field wajib `url_num` (int) + `ulist` (`[{type: str, url: str}]`) tidak ada |
| 3 | `CMD_GET_SVRVERSION` (`va=0x0159f95c`) | ❌ Gagal | Field `version` tidak ada; `eula_version`/`eula_myclub_version` dikirim **int**, padahal PS3 membaca **string** |
| 4 | `CMD_GET_SVRTIME` | ✅ Diterima | — |
| 7 | `CMD_GET_GLOBALINFOTITLELIST` (`va=0x01541248`) | ❌ Gagal | Wajib `announce_info_list` (array) + `annnounce_info_list_num` (**tiga huruf `n`**, typo asli Konami) |

### B. Temuan tambahan
- Tabel role server di `va=0x02600a00`: **`GATE`=0, `ACCOUNT`=1, `MENU`=2** → `svrlist` sekarang berisi ketiganya, semua ke `192.168.1.10:12000`.
- Request PS3 bisa **terkompresi zlib** (inner header byte ke-9 = `0x01`), contoh `CMD_GET_SVRVERSION` & `CMD_DISCONNECT`. `ncl_codec.py` sudah menanganinya.
- `CMD_SET_CURRENTPLAYER` dengan `key_size = 0` → PS3 tetap memakai kunci Blowfish statis (`va=0x00b92f04`), sehingga tidak perlu negosiasi kunci sesi.
- Field alamat P2P (`host_addr`/`reflexive_addr`/`relayed_addr`) = map `{address_family: int, sa_data: str Base64}` (helper Base64 di `va=0x01264fa0`).
- Lebih dari 60 perintah RPC (login, Lobby Friendly Match, Room, Quick Match, pertukaran IP P2P) diimplementasikan di `core/ncl_rpc_handlers.py`.

> Catatan: skema perintah yang responsnya datar (msgid/rqid/result + field skalar) diverifikasi per tipe. Untuk struktur bersarang yang dalam (`CMD_REQWATCHL_ROOMLIST`, `CMD_REQWATCHL_ROOMPLAYERLIST_NTL`, `CMD_WATCH_MATCHING`), nama key sudah diverifikasi tapi sebagian tipe nested masih *best-effort* dan perlu dicek dari log PS3 berikutnya.
