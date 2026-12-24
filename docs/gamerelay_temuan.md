# Temuan sementara: handshake GameRelay UDP 3479

Dokumen ini merangkum temuan capture dan inspeksi EBOOT yang tersedia. Bagian **Fakta/observasi** mencatat hasil yang dilaporkan dari capture atau binary; bagian **Dugaan/implikasi** adalah interpretasi dan belum membuktikan spesifikasi protokol secara lengkap.

## Fakta / observasi

### Capture server lokal

- Server lokal mengirim handshake GameRelay berukuran **259 byte**.
- Dalam capture lokal, payload handshake 259B dan paket replay yang diamati berulang dengan isi identik untuk PS3 yang berbeda: **598/599 paket** yang dibandingkan identik.
- Penanda sesi yang terlihat pada trafik lokal adalah `1f c5 40` (`1fc540`).
- Dengan demikian, implementasi lokal yang menggunakan satu respons handshake dan urutan replay referensi tidak menunjukkan variasi per-klien pada paket-paket tersebut.

### Capture komunitas

- Capture komunitas menunjukkan handshake 259B yang berbeda pada sesi yang berbeda.
- Penanda sesi yang terlihat pada sesi komunitas tidak tunggal: setidaknya `1f c5 40` (`1fc540`) dan `5c 59 5d` (`5c595d`).
- Artinya, variasi handshake dan penanda sesi antar-sesi tampak pada capture komunitas, berbeda dari pola respons statis lokal di atas.

### Konfigurasi klien dan materi kriptografi di EBOOT

- Fungsi `FUN_00c8cd0c` membaca konfigurasi terkait KeyExchange, termasuk `KeyExchangeEncryptionAlgorithm`, `KeyExchangeEncryptionKey`, dan `SessionKey...`.
- Server mengirim nilai kunci konfigurasi; pengiriman kunci saja tidak membuktikan bahwa server menghasilkan KeyExchange 259B yang benar atau bahwa klien menerima nilai tersebut sebagai satu-satunya input kriptografi.
- EBOOT memuat tabel AES `Te0` di sekitar `0x2335580`; tabel dekripsi yang berpasangan tidak terlihat pada lokasi tersebut.
- EBOOT juga memuat Blowfish P-array di sekitar `0x261f18c`, serta implementasi/konstanta yang berkaitan dengan MD5 dan SHA-256.
- Percobaan dekripsi 259B menggunakan AES, Blowfish, Camellia, dan kunci turunan sederhana yang dicoba sejauh ini gagal menghasilkan plaintext yang dapat dikenali.

## Dugaan / implikasi (belum terkonfirmasi)

- **Dugaan:** handshake 259B bergantung pada state atau material per-sesi/per-klien, karena capture komunitas memperlihatkan handshake dan penanda sesi yang berbeda.
- **Dugaan:** respons 259B statis lokal dapat diterima pada tahap awal tetapi mungkin tidak membuat state sesi yang konsisten untuk semua klien. Kemiripan replay setelah handshake tidak membuktikan bahwa state link/peer sudah dinegosiasikan dengan benar.
- **Dugaan:** nama konfigurasi `KeyExchangeEncryptionAlgorithm`, `KeyExchangeEncryptionKey`, dan `SessionKey...` menunjukkan beberapa tahap atau material kunci. Nama field dan keberadaan algoritma kripto di binary belum cukup untuk menentukan urutan lapisannya.
- **Dugaan:** kegagalan percobaan AES/Blowfish/Camellia dengan kunci turunan sederhana mungkin berarti derivasi, framing, IV/nonce, padding, urutan transformasi, atau input kunci belum tepat; itu **bukan** bukti bahwa algoritma-algoritma tersebut tidak dipakai.
- **Dugaan:** perbedaan penanda `1fc540` dan `5c595d` mungkin merepresentasikan nilai link/session yang dinegosiasikan, tetapi offset dan semantiknya harus dibuktikan dengan alur data EBOOT dan beberapa capture sesi.

## Batas bukti dan pekerjaan lanjutan

- Byte 259B berbeda antar-sesi hanya membuktikan perbedaan ciphertext/response wire yang diamati; tanpa dekripsi dan parser, struktur plaintext belum diketahui.
- Kesamaan 598/599 paket lokal yang dibandingkan membuktikan kesamaan byte pada sampel itu, bukan bahwa seluruh sesi lokal atau semua kelas replay selalu identik.
- Untuk mengonfirmasi algoritma dan urutan lapisan, telusuri xref dari string konfigurasi dan pembacaan array nilai ke fungsi yang memakai `KeyExchangeEncryptionKey`/`SessionKey`, lalu ikuti buffer 7B probe menuju pembentuk respons 259B dan parser respons di sisi klien.
- Validasi hipotesis dengan capture beberapa sesi yang timestamp dan endpoint-nya diketahui, termasuk arah paket kedua PS3, lalu bandingkan perubahan per-field setelah transformasi yang ditemukan di EBOOT.

## Pemeriksaan rantai AES Te0 di EBOOT (lanjutan, statis)

### Fakta dari disassembly/decompiler Ghidra

- Listing target dilaporkan sebagai `PowerPC:BE:64:A2ALT-32addr`; Ghidra menandai decoder SLEIGH yang dipakai sebagai pilihan di antara beberapa varian. Karena itu interpretasi mnemonic/decompile perlu mempertahankan caveat varian ini.
- Fungsi di sekitar `0x018088c8` memuat byte kontrol dari `param_3 + 0x3c`, lalu hanya menerima tiga nilai byte (`0xc0`, `0xa0`, `0xe0` setelah sign-extension). Untuk cabang `0xe0`, kode mengindeks tabel mulai `0x02335580`, `0x02335980`, `0x02335d80`, `0x02336180`, dan beberapa tabel lanjutan. Pola empat tabel 1-KiB dan operasi lookup/XOR adalah bukti kuat jalur AES T-table.
- Kode `0x018088c8` membentuk empat word state dari 16 byte input (`param_1`) dan XOR dengan empat word pertama schedule/state (`param_3`). Kemudian cabang `0xe0` memakai tabel AES; cabang kontrol lain (`0xc0`/`0xa0`) berjalan melalui jalur transformasi yang berbeda dalam fungsi yang sama.
- Loop di `0x01808318` memproses panjang dalam blok **0x10 byte**: ukuran yang bukan kelipatan 16 menghasilkan error; untuk setiap blok fungsi memanggil `0x018088c0`, memajukan pointer input/output 16 byte, dan mengurangi jumlah blok.
- `0x01808420` juga memerlukan panjang kelipatan 16. Ia membaca/mengubah buffer 16 byte dengan XOR terhadap blok lain, memanggil `0x018088c0`, dan pada cabang tertentu memanggil `FUN_01ad4cf8(..., 0x10)` untuk pemindahan 16 byte. Ini tampak seperti operasi block transform/mode wrapper, tetapi nama mode belum dibuktikan.
- Alamat yang diberikan sebagai `0x01808310` dan `0x01808418` berada pada prolog/thunk pendek yang memanggil `FUN_01af2208` dan `FUN_01af2204`; loop yang memanggil AES mulai pada `0x01808318` dan `0x01808420`. Angka panggilan yang relevan dari Ghidra adalah instruksi `bl` di `0x0180835c`, `0x018084c0`, dan `0x01808614` menuju `0x018088c0`.
- Ghidra sebelumnya mengenali `0x0125aa80` sebagai stub/descriptor yang menulis konstanta ke `*param_1`, bukan sebagai body AES. Fungsi lain yang disebut (`0x0125a43c`, `0x0125a920`, `0x00cf08f4`) dalam database yang diperiksa berupa stub 8-byte ke helper umum; hal itu tidak cukup untuk mengaitkan semuanya secara semantik dengan KeyExchange.

### Batas dan dugaan

- **Fakta:** rantai AES T-table dan wrapper block 16-byte memang ada di EBOOT. Namun daftar alamat `0x0125aa80`, `0x0125a43c`, `0x0125a920`, `0x00cf08f4`, dan `0x00cef5dc` belum berhasil dibuktikan sebagai caller langsung/bermakna dari inti AES. Jangan menganggap daftar tersebut sudah menjadi satu call chain hanya karena kedekatan atau dugaan referensi.
- **Dugaan:** jalur tabel `0x018088c8` adalah AES-family block cipher. Bukti tabel dan operasi menunjukkan AES T-table, tetapi selector byte `0xc0/0xa0/0xe0`, kemungkinan arah encrypt/decrypt, serta konfigurasi round belum cukup dipetakan untuk menyebut mode AES tertentu dengan pasti.
- **Belum diketahui:** panjang key yang dipakai oleh jalur ini, ekspansi key yang tepat, sumber key/IV per handshake, dan bagian spesifik dari payload 259B yang masuk ke block routine. Xref string konfigurasi menuju `FUN_00c8cd0c` membuktikan pembacaan setting, tetapi belum membuktikan alur data setting itu sampai ke `param_3` pada routine AES ini.
- **Belum diketahui:** apakah jalur ini digunakan oleh GameRelay/UDP, save/file, TLS, atau fitur lain. Bukti saat ini belum menghubungkan pemanggil yang teridentifikasi ke socket UDP 3479 atau parser respons 259B. Untuk klaim GameRelay diperlukan caller yang tersambung ke jalur KeyExchange/`recvfrom` GameRelay; untuk klaim save/TLS diperlukan caller dan string/struktur pendukung yang spesifik.
- **Dugaan yang belum diuji:** pemrosesan blok 16-byte dan XOR sebelum lookup dapat sesuai dengan mode operasi block cipher (misalnya chaining), tetapi belum cukup untuk mengidentifikasi CBC/CTR/varian lain atau menetapkan peran IV.

## Status

Temuan ini adalah catatan riset sementara, bukan spesifikasi protokol final. Jangan gunakan dugaan di atas untuk mengubah atau meneruskan frame link-control secara aktif sebelum semantik dan dampaknya diverifikasi.

## Eksperimen mutasi handshake (hasil uji)

### Fakta / hasil yang diamati

- Mutasi handshake pada posisi `1` dan `200` ditolak oleh PS3.
- Mutasi `257 1 01` diterima sampai klien menghasilkan marker paket 20B `10 c5 40` (`10c540`), dibanding marker referensi `1f c5 40` (`1fc540`). Delta XOR marker tersebut adalah `0f 00 00`.
- Replay server yang marker-nya disesuaikan tetap tidak menyelesaikan Link-Up: klien terus mengirim ulang paket 20B selama kira-kira **11 detik**.
- Karena Link-Up tidak selesai walaupun replay sudah disesuaikan, mutasi byte handshake ini **tidak berhasil** sebagai solusi pada percobaan tersebut.

### Dugaan / implikasi

- **Dugaan:** marker 20B saja tidak cukup untuk membentuk seluruh state sesi. Field lain pada handshake, state/counter terkait, atau bagian lain pada replay mungkin juga harus konsisten.
- Hasil ini tidak membuktikan semua bentuk mutasi 259B pasti gagal; hanya posisi/pola yang diuji di atas yang dinyatakan gagal/ditolak.

## Sesi terbatas: pencarian penerima UDP 259B

### Fakta / observasi dari Ghidra

- Program yang dibuka adalah `/EBOOT.ELF`, teridentifikasi sebagai PowerPC big-endian 32-address; Ghidra melaporkan beberapa decoder SLEIGH yang mungkin. Hasil disassembly di bawah memakai varian yang sedang dipilih database, sehingga interpretasi instruksi tetap memiliki caveat varian.
- String `recvfrom` berada di `0x023e35a8`; `recvfromv` di `0x023e3478` dan `0x023e3870`. Pencarian xref langsung terhadap string `recvfrom` tidak menghasilkan referensi, sehingga nama string saja tidak mengidentifikasi caller aplikasi.
- String `## [ NTL WARNING ][ %d ] RecvFrom Error [ %s ][ %08x ]` di `0x022e0e0c` memiliki xref dari `0x012ed06c`, dalam fungsi/descriptor `0x012ecd54` (`.opd.FUN_012ecd54`).
- Decompile `0x012ecd54` memanggil `FUN_012de75c`; fungsi itu menjalankan pengelolaan buffer/receive dan memiliki beberapa callback tidak langsung. Ini menguatkan bahwa `0x012ecd54` berada pada jalur penerimaan NTL, tetapi belum menunjukkan bahwa jalur itu khusus GameRelay.
- Pencarian instruksi untuk immediate `0x103` menemukan compare pada `0x005167b8` (fungsi `0x0051679c`), `0x0176cd28` (`0x0176c9ac`), `0x019da31c` (`.opd.FUN_019d96ac`), `0x019e083c` (`.opd.FUN_019dfbfc`), `0x019e700c` (`.opd.FUN_019e611c`), dan `0x01e6d23c` (`0x01e6d1b4`).
- `0x0051679c` membandingkan nilai input `param_1[0]` dengan `0x102`, `0x103`, `0x104`, dan `0x105`, lalu memilih jalur pemrosesan berbeda; cuplikan ini sendiri tidak mengidentifikasi nilai tersebut sebagai ukuran UDP.
- `0x01e6d1b4` membandingkan nilai hasil pemanggilan interface/callback dengan `0x101` dan `0x103` di dalam pemrosesan register/status (`FUN_021e3bf4` dan akses objek callback). Dari bukti yang terlihat, konteks ini bukan bukti parser handshake UDP.
- Pencarian compare `0x101` juga menemukan `0x000f6f54`, `0x000f7068`, `0x019c2f6c`, serta tiga lokasi fungsi yang sama/serumpun dengan compare `0x103`. Belum ditemukan bukti yang menghubungkan kandidat itu ke socket UDP 3479.

### Dugaan dan batas kesimpulan

- **Dugaan:** jalur `0x012ecd54 → FUN_012de75c` adalah bagian dari infrastruktur NTL receive umum. Belum ada bukti yang mengaitkannya secara khusus dengan respons GameRelay 259B.
- Belum ditemukan fungsi klien yang secara terverifikasi menerima payload UDP 259B, cabang `length == 0x103`, parser payload setelah panjang itu, ataupun loop backwards-cumulative-XOR yang cocok dengan codec server. Karena itu sesi ini **tidak berhasil mengidentifikasi fungsi pemroses respons 259B**.
- Kemunculan literal `0x103`/`0x101` saja tidak cukup: beberapa kandidat yang diperiksa tampak menguji kode/status atau ukuran buffer lain. Mengaitkannya ke GameRelay tanpa xref dari receive path akan menjadi dugaan.

### Ledger sesi: alamat diperiksa / belum diperiksa

- **Diperiksa:** `0x023e35a8` (`recvfrom` string), `0x023e3478`/`0x023e3870` (`recvfromv` strings), `0x022e0e0c` (NTL RecvFrom Error string), `0x012ecd54` (wrapper/log NTL receive), `0x012de75c` (callee receive/buffer callback), serta compare `0x103` di `0x005167b8`, `0x0176cd28`, `0x019da31c`, `0x019e083c`, `0x019e700c`, `0x01e6d23c` dan compare `0x101` di `0x000f6f54`, `0x000f7068`, `0x019c2f6c`, `0x019da32c`, `0x019e084c`, `0x019e701c`.
- **Belum diperiksa / belum ditelusuri:** pemanggil konkret `cellNetCtl`/`sys_net` atau indirect socket dispatch yang memilih endpoint UDP 3479; handler yang membedakan probe 7B dari respons 259B; parser struktur respons; implementasi loop XOR wire; dan xref/call-path dari receive NTL menuju consumer KeyExchange.
- **Batas sesi:** pencarian ini berhenti pada receive-wrapper dan sejumlah kandidat pembanding panjang; tidak melanjutkan ke jalur AES atau inspeksi luas caller lainnya. Database Ghidra tidak diubah pada sesi pencarian ini.

## Sesi terbatas: menelusuri ke atas dari wrapper RecvFrom

### Fakta / observasi

- Xref masuk database untuk alamat entry `.opd.FUN_012ecd54` (`0x012ecd54`) hanya satu, berupa **DATA** dari `0x025b9d60`. Byte pada `0x025b9d60` memulai deret pointer fungsi (`012ecd54`, `012ed424`, `012ed6c4`, `012ee458`, ...), konsisten dengan tabel descriptor/dispatch; ini bukan call-site langsung.
- Pada entry `0x012ecd54`, instruksi `0x012ecd98–0x012ecd9c` memuat pointer berantai dari object yang dicapai lewat `param_2`, menaruhnya di CTR, lalu menjalankan `bctrl`. Jadi ada dispatch tidak langsung melalui object/vtable. Target yang dipilih runtime tidak diketahui dari instruksi itu saja.
- Di jalur wrapper yang sudah didecompile, `0x012ecd54` memanggil `FUN_012e26f8` (`bl` di `0x012ecdbc`) untuk validasi/lookup state, lalu jalur receive melalui struktur callback; xref/callee statis menunjukkan `FUN_012de75c` dipanggil dari `0x012ecf58`. Wrapper juga merujuk string error RecvFrom pada `0x022e0e0c` dari `0x012ed06c`.
- `FUN_012ecd54` mengalokasikan/membersihkan buffer lokal, termasuk area `auStack_577` berukuran `0x4ff`, dan beberapa area lokal. Bukti yang diambil belum cukup untuk membuktikan bahwa salah satu buffer itu adalah payload GameRelay yang diterima atau bahwa panjang buffer tersebut adalah panjang datagram UDP.
- Pencarian konstanta `0x103` menemukan `0x005167b8` dalam `FUN_0051679c`; fungsi membaca `iVar3 = *param_1` lalu membandingkan nilai tersebut dengan `0x102`, `0x103`, `0x104`, dan `0x105` sebelum memilih jalur `FUN_00423360`/`FUN_0042393c`. Ini bukti compare terhadap field pertama struktur, **bukan** bukti bahwa `iVar3` adalah ukuran UDP atau panjang 259B.
- Pencarian `0x101` dan `0x103` juga menemukan beberapa lokasi lain (`0x000f6f54`, `0x000f7068`, `0x019c2f6c`, `0x019da31c`, `0x019da32c`, `0x019e083c`, `0x019e084c`, `0x019e700c`, `0x019e701c`, `0x01e6d23c`). Cuplikan yang diperiksa tidak memberi xref yang membuktikan bahwa lokasi-lokasi itu berada di jalur paket UDP 3479.

### Dugaan / batas kesimpulan

- **Dugaan:** `0x025b9d60` adalah bagian dari tabel `.opd`/dispatch yang mengekspos wrapper receive `0x012ecd54`; belum diketahui siapa yang memilih atau memanggil descriptor tersebut pada runtime maupun kondisi selection-nya.
- Ada jalur receive NTL dan dispatch tidak langsung di wrapper, tetapi **pemanggil logis yang mendaftarkan callback, target vtable saat receive, dan fungsi yang menerima buffer hasil callback masih belum ditemukan**.
- Belum ada bukti bahwa `0x0051679c` atau kandidat compare `0x101/0x103` memilah respons GameRelay. Nilai `0x103` dapat merupakan enum/message kind atau field struktur; menyamakannya dengan 259 byte UDP hanya berdasarkan nilai hex adalah dugaan.
- Sesi ini belum menemukan pemeriksaan byte pertama paket, parser respons 259B, atau loop XOR pada jalur yang terbukti berasal dari UDP 3479. Karena itu **fungsi pemroses 259B tetap belum teridentifikasi**.

### Ledger sesi ini

- **Diperiksa:** descriptor `0x025b9d60` → entry `0x012ecd54`; dispatch `bctrl` di `0x012ecd98–0x012ecd9c`; call ke `FUN_012e26f8` di `0x012ecdbc`; receive helper `FUN_012de75c` dari call-site `0x012ecf58`; string error `0x022e0e0c`; serta kandidat compare pertama `0x005167b8`/fungsi `0x0051679c`.
- **Belum diperiksa:** code xref/caller yang memilih descriptor `0x012ecd54`; implementasi/caller `FUN_012de75c` sampai buffer diteruskan ke consumer; target callback/vtable pada `bctrl`; semua call-site UDP 3479 untuk kandidat compare `0x101/0x103`; dan pemilah berdasarkan byte pertama/loop wire XOR.
- **Batas sesi:** berhenti di sini sesuai permintaan satu sesi; tidak mengubah byte program, tidak membentuk fungsi baru, dan tidak menelusuri AES.

## Sesi lanjutan: penelusuran vtable NtlHelper sampai pemroses respons 259B

### Perbedaan dengan ringkasan awal

Tidak ada kontradiksi fakta inti antara isi dokumen sebelumnya dan ringkasan sesi (259B handshake, 598/599 paket lokal identik, penanda `1fc540`/`5c595d`, mutasi posisi 1 dan 200 ditolak serta posisi 257 mengubah penanda menjadi `10c540` tanpa menyelesaikan Link-Up, `0x00c8cd0c`, AES `Te0` di `0x02335580`/`0x018088c8`, `0x012ecd54` memanggil `0x012e26f8` dan `0x012de75c`, serta xref data dari `0x025b9d60`). Perbedaan rincian:

- **Hanya di ringkasan prompt (belum tertulis di dokumen sebelumnya):** gejala Team Play (`XWSF143` di `DATASYNC`, `"unable to join"`, syarat Friendly/Quick Match tidak boleh terganggu, klien Team Play keluar room tanpa objek `gamerelay`), path file `back-end/network/gamerelay_server.py`, deskripsi replay berbasis waktu, nama fungsi `decode_wire_packet`, string kunci literal `PESSERVERKEY2018`, TOC `r2=0x025eebe0`, dan catatan override `CALL_RETURN` pada helper penyimpanan register.
- **Hanya di dokumen sebelumnya (tidak disebut di prompt):** Blowfish P-array (`0x261f18c`), keberadaan konstanta MD5/SHA-256, caveat `variant_ambiguous` SLEIGH, daftar kandidat compare `0x101`/`0x103`, serta dugaan awal bahwa `0x025b9d60` adalah awal tabel dispatch/vtable (dikoreksi di bawah).

### Fakta / observasi dari EBOOT.ELF

*(Caveat tetap berlaku: program `/EBOOT.ELF` di project `Njajalps3SCripts` dimuat sebagai `PowerPC:BE:64:A2ALT-32addr` dengan `variant_ambiguous: true` dari Ghidra.)*

#### 1. `0x025b9d60` adalah deskriptor `.opd`, bukan vtable; vtable asli `NtlHelper` ada di `0x023f0248`

- `0x025b9d60` berada di `SECTION22` (`0x0256cef8..0x025e6bdf`, `.opd`) dan menyimpan pasangan OPD 8-byte PS3 PowerPC `[0x012ecd54, 0x025eebe0]` (entry + TOC `r2=0x025eebe0`).
- Vtable asli yang merujuk `0x025b9d60` berada di `SECTION12` (`.rodata`) pada **`0x023f0248..0x023f02f0`** (43 slot, diawali `0x00000000 0x00000000` di `0x023f0240..0x023f0247`). Slot utama:
  - Slot 0 (`+0x00` @ `0x023f0248`): OPD `0x025b9c50` → `0x012e1394`
  - Slot 1 (`+0x04` @ `0x023f024c`): OPD `0x025b9c58` → `0x012e149c` (merujuk `NtlHelper.cpp`)
  - Slot 34 (`+0x88` @ `0x023f02d0`): OPD `0x025b9d60` → `0x012ecd54` (`NtlHelper::RecvFrom`, merujuk `NtlHelper.cpp` baris `0x9f5` `"RecvFrom Error"`)
  - Slot 35 (`+0x8c` @ `0x023f02d4`): OPD `0x025b9d68` → `0x012ed424` (`NtlHelper::Recv`, wrapper berbasis peer yang memanggil `vtable+0x88` di `0x012ed53c`)
  - Slot 36 (`+0x90` @ `0x023f02d8`): OPD `0x025b9d70` → `0x012ed6c4`
  - Slot 37 (`+0x94` @ `0x023f02dc`): OPD `0x025b9d78` → `0x012ee458`
  - Slot 38 (`+0x98` @ `0x023f02e0`): OPD `0x025b9d88` → `0x012eec54` (destructor `NtlHelper`)
  - Slot 39 (`+0x9c` @ `0x023f02e4`): OPD `0x025b9d90` → `0x012eeda0` (deleting destructor, memanggil `0x012eec54` di `0x012eedb4`)
  - Slot 40 (`+0xa0` @ `0x023f02e8`): OPD `0x025b9d80` → `0x012ee618`
  - Slot 41 (`+0xa4` @ `0x023f02ec`): OPD `0x025b9d98` → `0x012eedc8`
  - Slot 42 (`+0xa8` @ `0x023f02f0`): OPD `0x025b9c60` → `0x012e26ac`
- **Constructor pemasang `0x023f0248`:** `FUN_012ee6d0` (`0x012ee6e0: lis r5, 0x23f`, `0x012ee6ec: addic r3, r5, 0x248`, `0x012ee6f4: stw r3, 0x0(r26)`). **Tidak** dimuat lewat TOC (konstanta 4-byte `02 3f 02 48` tidak muncul di binary). Destructor `0x012eec54` juga menulis `0x023f0248` di `0x012eec68..0x012eec74`.
- **Satu-satunya caller `0x012ee6d0`:** `0x00ccd250` (dalam `FUN_00ccd004`, mengalokasikan `0x90c` byte, menyimpan pointer `NtlHelper*` di `this+0x8c4` pada `0x00ccd268`).
- **Catatan `FUN_012de75c` → `FUN_012f1974` → `FUN_012f24f0`:** slot 0 di `0x0260f158`/`0x0260f160` menangani STUN/TURN (`"RecvStunMsg"` di `0x012f24f0`); paket UDP non-STUN disalin dari `0x027645e4` (panjang di `0x027655e4`) ke buffer pemanggil `RecvFrom`.

#### 2. Rantai alur buffer terverifikasi dari `NtlHelper::RecvFrom` hingga pemroses respons 259B

1. `0x012ecd54` (`NtlHelper::RecvFrom`, `vtable 0x023f0248 + 0x88`) ← dipanggil oleh `0x012ed424` (`NtlHelper::Recv`, `vtable 0x023f0248 + 0x8c`, call site `0x012ed53c`). *(Wrapper langsung `FUN_00cce748` ke `vtable+0x88` di `0x00cce7f8` hanya dipanggil oleh `0x00ce846c` dan `0x00ce86b4` untuk pemeriksaan RTT ping/pong 16-byte.)*
2. `FUN_00cce52c` memanggil `NtlHelper::vtable[+0x8c]` (`0x012ed424`) melalui `this+0x8c4` di `0x00cce5d4..0x00cce600`.
3. `.opd.FUN_00ca98fc` (`vtable 0x023c43c0 + 0x2c`, dikonstruksi oleh `FUN_00ca8c78`, dipanggil dari `0x00c993a4`) memanggil `FUN_00cce52c` di `0x00ca9940`. *(Kelas yang sama menyematkan sub-objek transport 4-slot di `+0xc8`, vtable `0x023c43a8`, yang metode `+0x0c`-nya `.opd.FUN_01daff18` juga memanggil `FUN_00cce52c` di `0x01daff54`.)*
4. `FUN_00ca7900` memanggil `vtable+0x2c` (`.opd.FUN_00ca98fc`) di `0x00ca7948..0x00ca7958` ke buffer stack `0x1000` byte (`r1+0x98`), lalu meneruskan `(src_addr, recv_buf, recv_len)` ke `FUN_017a8ca4` di `0x00ca79bc`.
5. `FUN_017a8ca4` mengambil `shared_ptr` manager via `0x017a8874` dan meneruskan `(manager, src_addr, recv_buf, recv_len)` ke `FUN_017b8418` di `0x017a8ce0`.
6. `FUN_017b8418` mengalokasikan buffer output (`0x017b7ce0`) dan memanggil `FUN_017d0a18` di `0x017b84b8` dengan `(manager+0x128, src_addr, out_buf, out_cap, recv_buf, recv_len)`. Bila `0x017d0a18` mengembalikan `0` (seperti paket kontrol KeyExchange), `0x017b8418` berhenti tanpa meneruskan ke lapisan atas `0x017c0920`/`0x017c6c30`.
7. `FUN_017d0a18` mencari/membuat link peer (`0x017cfb48`/`0x017cfd30`) lalu memanggil `FUN_017e875c` di `0x017d0b28`.
8. `FUN_017e875c` melakukan dispatch pada `shared_ptr<LinkState>` peer (`this+0x28/+0x2c`) lewat **`State::vtable[+0x14]` (`OnRecv`)** di `0x017e888c..0x017e88b4`. Empat vtable `LinkState` di `.rodata`:
   - `0x0240db50`: State 1 (`+0x10=0x017e992c`, `+0x14=0x017e9b40`)
   - `0x0240dba8`: **State 2 — penerima KeyExchange klien** (`+0x10=0x017ea9b0`, **`+0x14=0x017eb410`**)
   - `0x0240dc28`: State 3 (`+0x10=0x017eca84`, `+0x14=0x017ecf40`)
   - `0x0240dc50`: State 4 — sesi established (`+0x10=0x017eecc4`, `+0x14=0x017eef18`)

#### 3. Cara kerja pemrosesan respons 259B di `.opd.FUN_017eb410` (State 2 `OnRecv`)

- **Cipher luar (`KeyExchangeEncryptionAlgorithm` = 0, bukan AES/Blowfish/Camellia):**
  - `0x017eb410` memanggil `FUN_017e9004` untuk mendapatkan decryptor KeyExchange; untuk algoritma `0`, fungsi memanggil **`FUN_017febe8`** (`0x017e916c`).
  - `FUN_017febe8` membentuk objek dengan vtable **`0x0240dcd8`** (pasangan encrypt: vtable **`0x0240dd08`**), menginisialisasi S-box RC4 256-byte standar dari `KeyExchangeEncryptionKey`, dan mengisi IV chaining 1-byte (`this+5`, `this+6`) dari **`0x02335544` = `0xea`**.
  - `0x017eb410` memanggil `cipher->vtable[+0x0c]` = **`.opd.FUN_021a2ba4`** (encrypt: `.opd.FUN_021a2e04`), yang mendekripsi tiap byte dengan:
    `out[k] = in[k] ^ rc4_ks[k] ^ prev_ct`, lalu `prev_ct = in[k]` (nilai awal `prev_ct = 0xea`).
- **Lapisan framing paket (`FUN_017efce8` → `FUN_0219a18c`, serializer `FUN_0219aaf8`):**
  - Header 3 byte + payload:
    - `pt[0]`: bit `0x80` = flag kontrol/KeyExchange (diuji oleh `FUN_017eff18`/`FUN_017efe08`; State 2 mewajibkan `!= 0`, State 4 mewajibkan `== 0`), bit `0x40` = flag kompresi zlib (memanggil `FUN_017ef734` → `0x000ef678` bila aktif), bit `0..5` = acak.
    - `pt[1..2]`: checksum 16-bit big-endian one's-complement atas frame dengan `pt[1..2] = 0` (dibentuk di `FUN_0219aaf8`).
    - `pt[3..]`: payload (untuk respons 259B: tepat **256 byte**).
  - **Verifikasi read-only pada `REFERENCE_HANDSHAKE_259B` (Python, tanpa mengubah server/binary):** dekripsi langsung byte mentah 259B memakai `0x021a2ba4` (`key = "PESSERVERKEY2018"`, `IV = 0xea`) menghasilkan `pt[0..2] = bb 97 bd` (`0x80` aktif, `0x40` nonaktif), dan checksum 16-bit one's-complement-nya tepat **`0x97bd`** (`cs_calc == cs_got == 0x97bd`).
  - **Koreksi penting:** tidak ada lapisan "XOR kumulatif mundur" terpisah pada jalur wire ini; hubungan XOR antar-byte bersebelahan pada capture mentah berasal dari feedback ciphertext 1-byte (`in[k] ^ in[k-1] ^ rc4_ks[k]`) di `0x021a2ba4`/`0x021a2e04`.
- **Parser dalam 256B KeyExchange (`FUN_017eb340` → `VT 0x0240dd40`):**
  - `0x017eb410` meneruskan payload 256B `(local_70, 0x100)` ke **`FUN_017eb340`**, yang memanggil `KeyExchangeAlgo->vtable[+0x0c]` = **`.opd.FUN_017feef4`** (`VT 0x0240dd40`) → **`FUN_017f21d8`**.
  - Di `FUN_017f21d8`, saat state internal `*(this+0x14) == 1` (klien menunggu respons server), fungsi memanggil **`FUN_017f11a4`** lalu mengubah state menjadi `3` (sukses) atau `4` (error).
  - **`FUN_017f11a4`** menginisialisasi S-box RC4 standar (`0x017f145c..0x017f152c`) menggunakan vektor byte di `*(this+0x8)` (field kunci yang sama yang dipakai `FUN_017f0d8c` untuk mengenkripsi 4 byte acak pada probe 7B klien), mendekripsi payload 256B dengan RC4 (`0x017f1660..0x017f16d4`), memeriksa panjang `== *(this+0x0)` (`SessionKeyEncryptionKeyLength`, default `0x100` diset di `0x00c8da10`), dan menyimpan hasil dekripsi 256B ke `*(this+0x1c)` sebagai **`SessionKey`**.
  - Kembali di `0x017eb410`, `FUN_017eae6c` mengambil `SessionKey` (via `VT 0x0240dd40 + 0x10` = `.opd.FUN_017fef18` → `FUN_017f227c`), membangun State 4 (Established, `VT 0x0240dc50`) lewat `FUN_017ee964`, dan memasangnya lewat `FUN_017e8a38`.
- **Observasi tambahan konfigurasi:** `0x00c8d984` (pemanggil `0x00c8cd0c` di `0x00c8d930`/`0x00c8d954`) menyalin blob statis 256B dari `0x022843e6` (`0x00c8da40..0x00c8da58`) sebagai bagian inisialisasi default.

#### 4. Perbaikan database Ghidra pada sesi ini (tanpa mengubah byte program atau nama fungsi)

Override `CALL_RETURN` telah dihapus (`NONE`) pada 15 fungsi yang sebelumnya terpotong di sepanjang rantai ini, lalu database `/EBOOT.ELF` disimpan (`save_program` sukses):

`0x012ee6d4` (`0x012ee6d0`), `0x012eec58` (`0x012eec54`), `0x00cce530` (`0x00cce52c`), `0x00ca9900` (`0x00ca98fc`), `0x00ca7904` (`0x00ca7900`), `0x017a8ca8` (`0x017a8ca4`), `0x017b841c` (`0x017b8418`), `0x017d0a1c` (`0x017d0a18`), `0x017e8760` (`0x017e875c`), `0x017e9008` (`0x017e9004`), `0x017febec` (`0x017febe8`), `0x017efcec` (`0x017efce8`), `0x017eb344` (`0x017eb340`), `0x017f21dc` (`0x017f21d8`), dan `0x017f11a8` (`0x017f11a4`).

Verifikasi `force_decompile` pada `0x012ee6d0`, `0x00cce52c`, `0x017e875c`, `0x017febe8`, dan `0x017f11a4` mengonfirmasi isi fungsi penuh kini terdecompile (tidak lagi berhenti di stub 2-baris `FUN_01af2xxx(); return;`). *Caveat:* metadata `body_size` tersimpan di Ghidra untuk `FUN_012ee6d0` tetap tercatat 8 byte meski `clear_flow_and_repair` dan recreate telah dicoba sekali, sehingga pada 14 fungsi lainnya hanya penghapusan override `CALL_RETURN` yang dilakukan (tanpa `delete_function`/`clear_flow_and_repair`). Selain itu, `FUN_01ad4cf8` (memcpy) masih ditandai `no_return` di database sehingga sebagian tail decompile di `FUN_017febe8`/`FUN_017f11a4`/`FUN_00cce52c` menampilkan peringatan `Subroutine does not return`.

### Dugaan / batas kesimpulan (belum terkonfirmasi)

- **Dugaan:** belum terverifikasi dari mana asal vektor kunci RC4 dalam `*(this+0x8)` pada `VT 0x0240dd40` — apakah berasal dari `KeyExchangeEncryptionKey`, blob statis 256B di `0x022843e6`, atau nilai per-peer/per-sesi lain.
- **Dugaan:** belum terverifikasi apakah State 4 (`0x017ee964` / `VT 0x0240dc50`) memakai cipher `0x021a2ba4`/`0x021a2e04` (RC4 + feedback ciphertext 1B) yang sama dengan `SessionKey`, atau memilih jalur AES (`0x018088c8`) berdasarkan `SessionKeyEncryptionAlgorithm`.
- **Dugaan:** belum terbukti mengapa mutasi `257 1 01` mengubah penanda menjadi `10c540` tetapi tetap gagal Link-Up (kemungkinan besar memengaruhi byte dalam ciphertext/RC4 state sehingga checksum/payload atau `SessionKey` tidak konsisten).

### Ledger sesi: sudah diperiksa / belum diperiksa / langkah berikutnya

- **Sudah diperiksa:** `0x025b9d60` (OPD), `0x023f0248..0x023f02f0` (vtable `NtlHelper`), `0x012ee6d0` (ctor), `0x012eec54` (dtor), `0x00ccd250` (`FUN_00ccd004`), `0x012ecd54`, `0x012ed424`, `0x012de75c`, `0x012f1974`, `0x012f24f0`, `0x00cce52c`, `0x00cce748`, `0x00ce846c`, `0x00ce86b4`, `0x00ca98fc`, `0x00ca8c78`, `0x00c993a4`, `0x01daff18`, `0x00ca7900`, `0x017a8ca4`, `0x017b8418`, `0x017d0a18`, `0x017e875c`, `0x017eb410` (State 2 `OnRecv`), `0x017e9004`, `0x017febe8` (`VT 0x0240dcd8`), `0x021a2ba4`, `0x021a2e04`, `0x02335544` (`0xea`), `0x017efce8`, `0x017ef734`, `0x017efe08`, `0x017eff18`, `0x0219a18c`, `0x0219aaf8`, `0x017eb340`, `0x017feef4` (`VT 0x0240dd40`), `0x017fef18`, `0x017f21d8`, `0x017f11a4`, `0x017f0d8c`, `0x017f093c`, `0x00c8d984`, dan `0x022843e6`.
- **Belum diperiksa:** constructor/inisialisasi `VT 0x0240dd40` (sumber kunci RC4 `*(this+0x8)` serta relasinya ke `0x022843e6`/`KeyExchangeEncryptionKey`); body penuh `FUN_017ee964` (pemilihan cipher State 4 dan apakah `SessionKeyEncryptionAlgorithm` memilih RC4+CBC atau AES); `FUN_017e9b40` (State 1), `FUN_017ecf40` (State 3), serta `FUN_017f1904`/`FUN_017f093c` (sisi responder); jalur verifikasi checksum saat receive; dan format paket Link-Up lapisan atas di `0x017c0920`/`0x017c6c30`.
- **Langkah berikutnya:**
  1. Inspeksi constructor `VT 0x0240dd40` untuk memastikan kunci `*(this+0x8)`, lalu dekripsi payload dalam 256B dari `REFERENCE_HANDSHAKE_259B` (dan sesi 2 komunitas) guna memulihkan `SessionKey` 256B masing-masing.
  2. Inspeksi `FUN_017ee964` dan `FUN_017eef18` untuk memastikan cipher data State 4, lalu dekripsi paket pasca-handshake (24B/20B/35B) guna memastikan semantik penanda `1fc540`/`5c595d`.
  3. Hanya setelah seluruh lapisan terverifikasi, rancang penanganan KeyExchange dan sesi dinamis per-klien di server tanpa mengganggu Friendly dan Quick Match.
