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


---

## Sesi 3 — Langkah 1: Sumber kunci RC4 dalam KeyExchange (`VT 0x0240dd40`), alur responder, dan pemulihan `SessionKey`

### Fakta (terverifikasi dari `/EBOOT.ELF` dan uji dekripsi read-only pada PCAP komunitas)

#### 1. Sumber kunci RC4 dalam `*(this+0x8)` pada `VT 0x0240dd40`

- Constructor `0x017feea0` (sebelumnya belum menjadi fungsi di Ghidra) memasang vtable `0x0240dd40` pada `*this` dan memanggil `FUN_017f079c(this+4, &cfg)` di `0x017feebc`.
- Kedua pemanggil `0x017feea0` — `FUN_017ea660` (call site `0x017ea6b4`) dan `FUN_017ec724` (call site `0x017ec778`) — sama-sama menginisialisasi `cfg` di stack melalui **`FUN_017f04f8`** (`0x017ea67c` dan `0x017ec740`), lalu menimpa `cfg.key_len` (`cfg+0x0`) dari `peer_ctx+0x24` (`SessionKeyEncryptionKeyLength`, default `0x100`).
- `FUN_017f04f8` (`0x017f0514..0x017f0530`) menyalin **16 byte konstan hardcoded** dari `.rodata` **`0x02335514..0x02335523`**:
  `a9 77 d3 92 db 0e 55 b9 9d 16 41 c2 d4 f8 27 39`
  (terletak tepat sebelum konstanta IV luar `0xea` di `0x02335544`). Kunci ini **tidak** berasal dari `KeyExchangeEncryptionKey` maupun blob statis 256B di `0x022843e6`.

#### 2. Alur lengkap responder KeyExchange (`FUN_017f21d8` / `FUN_017f1100` / `FUN_017f1904` / `FUN_017f093c`)

- Pada `FUN_017f21d8` (state `0`, saat menerima probe 7B → body 4B), fungsi memanggil **`FUN_017f1904`** lalu berpindah ke state `2`; pada `FUN_017f1100` (state `2`), fungsi memanggil **`FUN_017f093c`** lalu berpindah ke state `3` (selesai).
- **`FUN_017f1904`**:
  - Mendekripsi probe 4B klien memakai RC4 dengan kunci `*(this+0x8)` menjadi `uint32 client_seed` (`0x27c(r1)`).
  - Menghasilkan `server_rand` via xorshift32(13, 7, 5) dari timestamp `0x01423044` (`0x0119d8d0`).
  - Menghitung `r31 = (client_seed + server_rand) & 0xffffffff` (`0x017f1da8`).
  - Mengiterasi sebanyak `SessionKeyEncryptionKeyLength` (256) kali: tiap iterasi menggeser `r31` dengan xorshift32 (`^= <<13`, `^= >>7`, `^= <<5`) dan menyimpan `r31 % 255` (rentang `0x00..0xfe`) ke vektor `SessionKey` di `*(this+0x1c)`.
- **`FUN_017f093c`**:
  - Mengenkripsi vektor `SessionKey` 256B di `*(this+0x1c)` menggunakan RC4 standar dengan kunci dalam `*(this+0x8)` (`a977d392db0e55b99d1641c2d4f82739`) ke buffer output 256B (`0x017f0bc0..0x017f0d5c`), lalu membersihkan S-box di stack (`0x017f0d60..0x017f0d7c`).
  - Output 256B tersebut kemudian dibungkus framing 3B (`flags | 0x80` + checksum 16-bit BE one's-complement) dan dienkripsi lapisan luar `0x021a2e04` (RC4+CBC, key `"PESSERVERKEY2018"`, IV `0xea`) menjadi paket 259B.

#### 3. Verifikasi read-only & pemulihan `SessionKey` 256B pada PCAP komunitas (`pcap_ubuntu/`)

- **Lapisan luar (`0x021a2ba4`, `key = "PESSERVERKEY2018"`, `IV = 0xea`)** — seluruh 6 paket handshake (3 pasangan 7B + 259B) lolos dengan checksum 16-bit tepat cocok (`6/6`):
  - `komunitas_3479.pcap` Sesi 1 (`#19`/`#20`, respons identik dengan `REFERENCE_HANDSHAKE_259B`): probe `hdr=b96d22`, `seed=d0e26d5e`; respons `hdr=bb97bd`, `SessionKey[:16]=b5b7ba6371ec482586a2d34a2a612d3b` (`0xff_count=0`).
  - `komunitas_3479.pcap` Sesi 2 (`#6723`/`#6724`): probe `hdr=945bc9`, `seed=024f4a04`; respons `hdr=9d8b2c`, `SessionKey[:16]=aed2b6f1b3e77914183c9a2f27806539` (`0xff_count=0`).
  - `teamplay_komunitas.pcap` (`#428`/`#429`): probe `hdr=886ca6`, `seed=55dc92fb`; respons `hdr=bc375a`, `SessionKey[:16]=5e85fed59d172766afb72c5f814083d2` (`0xff_count=4`).
- **Validasi matematis `SessionKey` pada 18/18 paket pasca-handshake** (`#21..#26`, `#6725..#6730`, `#430..#435`): seluruh 18 paket terdekripsi sempurna memakai `RC4+CBC` (`0x021a2ba4`, `IV = 0xea`) dengan `SessionKey` 256B masing-masing:
  - Paket tanpa kompresi (`flags & 0x40 == 0`: `#22..#25`, `#6726..#6729`, `#431..#434`, 20B): checksum 16-bit one's-complement cocok 100% (`12/12`), body menampilkan nomor urut teratur `00000001..00000004` diikuti `00000000000000101000000000`.
  - Paket terkompresi zlib (`flags & 0x40 != 0`: `#21`, `#26`, `#6725`, `#6730`, `#430`, `#435`, 24B/27B): `pt[1:]` diawali header zlib `78 da`, dekompresi menghasilkan 28B `[cs_hi, cs_lo, payload...]` di mana checksum 16-bit atas `[flags & ~0x40, 0x00, 0x00, payload...]` cocok 100% (`6/6`).
- **Pemeriksaan `relay_only.pcap`** (capture lokal, `linktype=276`, 25.717 paket UDP 3479): mengonfirmasi server lokal `192.168.1.10:3479` mengirim `REFERENCE_HANDSHAKE_259B` (`hdr=bb97bd`, `SessionKey[:16]=b5b7ba6371ec482586a2d34a2a612d3b`) yang sama ke kedua PS3 (`192.168.1.63` dan `192.168.1.61`), dan paket pasca-handshake keduanya (termasuk paket 20B `RAW`, 24B/35B `ZLIB`, serta paket balasan server 29B) terdekripsi valid menggunakan `SessionKey` tersebut.

#### 4. Perbaikan database Ghidra pada sesi ini (tanpa mengubah byte program atau nama fungsi)

- **Fungsi baru dibuat (`create_function`):** `0x017feea0` (`FUN_017feea0`, constructor `VT 0x0240dd40`, `body_size=48`).
- **Override `CALL_RETURN` dihapus (`NONE`):** `0x017f04fc` (`0x017f04f8`), `0x017f07a0` (`0x017f079c`), `0x017f0940` (`0x017f093c`), `0x017f0d90` (`0x017f0d8c`), `0x017f1104` (`0x017f1100`), `0x017f1908` (`0x017f1904`), `0x017ea664` (`0x017ea660`), dan `0x017ec728` (`0x017ec724`).
- **Verifikasi `force_decompile`:** `0x017feea0`, `0x017f04f8`, `0x017f079c`, `0x017f093c`, `0x017f1904`, `0x017ea660`, dan `0x017ec724` seluruhnya terdecompile penuh (`FUN_01ad4cf8` memcpy tetap `no_return` sehingga tail di `FUN_017f093c`/`FUN_017f1904` tetap menampilkan peringatan `Subroutine does not return` — diverifikasi lewat disassembly langsung).
- Database `/EBOOT.ELF` telah disimpan (`save_program` sukses).

### Dugaan / batas kesimpulan (belum terkonfirmasi)

- **Dugaan:** kemunculan 4 byte `0xff` pada `SessionKey` `teamplay_komunitas.pcap` `#429` (dibandingkan `% 255` di kode responder klien `FUN_017f1904`) menunjukkan server resmi kemungkinan memakai PRNG byte penuh `0x00..0xff` (dan klien `FUN_017f11a4` menerima sembarang 256 byte); implementasi sisi server asli tidak ada di `EBOOT.ELF`.
- **Belum terverifikasi:** body penuh `FUN_017ee964` dan `FUN_017eef18` (apakah `SessionKeyEncryptionAlgorithm` selalu `0` / RC4+CBC atau ada cabang AES), serta makna field payload pasca-handshake terdekripsi termasuk asal penanda sesi `1fc540`/`5c595d` dan penyebab kegagalan Team Play (`XWSF143` / `"unable to join"`).

### Ledger sesi: sudah diperiksa / belum diperiksa / langkah berikutnya

- **Sudah diperiksa:** `0x017feea0` (ctor `VT 0x0240dd40`), `0x017ea660` (`0x017ea6b4`), `0x017ec724` (`0x017ec778`), `0x017f04f8`, `0x02335514..0x02335523` (16B kunci RC4 dalam), `0x017f079c`, `0x017f1100`, `0x017f0d8c`, `0x017f1904`, `0x017f093c`, serta uji dekripsi read-only terhadap `komunitas_3479.pcap`, `teamplay_komunitas.pcap`, dan `relay_only.pcap`.
- **Belum diperiksa:** `FUN_017ee964` & `FUN_017eef18` (State 4 setup & `OnRecv`), dekripsi penuh lalu lintas pasca-handshake pada PCAP komunitas vs `relay_only.pcap` untuk membedah struktur protokol relay/Link-Up/DATASYNC, `0x017c0920`/`0x017c6c30` (handler lapisan atas), serta `0x017e9b40` (State 1) dan `0x017ecf40` (State 3).
- **Langkah berikutnya (Langkah 2):** inspeksi `FUN_017ee964` & `FUN_017eef18`, lalu dekripsi dan bandingkan seluruh alur paket pasca-handshake antara `komunitas_3479.pcap`, `teamplay_komunitas.pcap`, dan `relay_only.pcap` (termasuk identifikasi field penanda sesi `1fc540`/`5c595d` dan perbedaan trafik 2-PS3 Team Play).


---

## Sesi 4 — Langkah 2: Cipher State 4, Asal Penanda `1fc540`/`5c595d`, & Dekripsi Penuh Lalu Lintas GameRelay

### Fakta (terverifikasi dari `/EBOOT.ELF` dan dekripsi read-only penuh atas 3 PCAP)

#### 1. State 4 (`VT 0x0240dc50`) eksklusif memakai RC4+CBC (bukan AES)

- `FUN_017ee964` (constructor State 4) memasang vtable `0x0240dc50`, menyalin vektor `SessionKey` 256B ke `this+0x8..0x10`, dan memanggil `FUN_017ee258` (`0x017eeb10`).
- `FUN_017ee258` memanggil `FUN_017e92cc` (`0x017ee27c`, menyimpan encryptor di `this+0x14/+0x18`) dan `FUN_017e95a8` (`0x017ee440`, menyimpan decryptor di `this+0x1c/+0x20`).
- Baik `FUN_017e92cc` (`0x017e940c..0x017e9448`) maupun `FUN_017e95a8` (`0x017e96e8..0x017e9724`) memeriksa `peer_ctx+0x20` (`SessionKeyEncryptionAlgorithm`) `== 0` dan mengembalikan `NULL` untuk nilai lain. Saat `== 0`, masing-masing membentuk `FUN_017fed44` (`VT 0x0240dd08`, `.opd.FUN_021a2e04`, encrypt) dan `FUN_017febe8` (`VT 0x0240dcd8`, `.opd.FUN_021a2ba4`, decrypt) — RC4 + feedback ciphertext 1B dengan IV `0xea` dan kunci `SessionKey` 256B. Tidak ada cabang AES (`0x018088c8`) pada KeyExchange maupun State 4.
- `.opd.FUN_017eef18` (State 4 `OnRecv`) mendekripsi via `.opd.FUN_021a2ba4`, memanggil `FUN_017efce8` → `FUN_0219a18c`, mewajibkan `FUN_017eff18 == 0` (`flags & 0x80 == 0`), lalu menyalin payload ke buffer atas (`0x017d0a18` → `0x017b8418` → `FUN_017c0920` / `FUN_017c6c30` → `FUN_017da138`).
- `FUN_0219aaf8` (serializer) menuliskan `flags` (`bit7=kx, bit6=0, bits0..5=rand`), menghitung checksum 16-bit BE one's-complement, mencoba kompresi zlib level 9 (`FUN_011fccb8`) pada `[csum16, payload...]`, lalu menyalakan `bit 0x40` hanya jika kompresi dipakai. `FUN_0219a18c` (deserializer) menguji `flags & 0x40` (`0x0219a230`): jika aktif, memanggil `FUN_017ef734` (`0x0219a274` → `0x000ef678`) dan **langsung menjatuhkan paket (return `0` di `0x0219a2c4..0x0219a2c8`) bila inflate gagal — tanpa fallback uncompressed**.

#### 2. Asal penanda sesi `1fc540` dan `5c595d` terverifikasi 100% (bukan field ID di plaintext)

- `rc4_ks(SessionKey_kom_s1)[:12]` = `50081d 1fc540 db71f65ac6dd` → byte `3..5` adalah **`1fc540`**.
- `rc4_ks(SessionKey_kom_s2)[:12]` = `11d602 5c595d f3c76d3b30ac` → byte `3..5` adalah **`5c595d`**.
- `rc4_ks(SessionKey_tp_kom)[:12]` = `1e6738 b242d8 d87ad373ad43` → byte `3..5` adalah **`b242d8`**.
- Karena `decode_wire_packet` sebelumnya menghitung `raw[i] ^ raw[i+1]`, dan cipher asli memenuhi `raw[k-1] ^ raw[k] == pt[k] ^ ks[k]`, sedangkan plaintext byte `pt[3..5]` adalah 3 byte teratas `uint32_be pkt_seq` (`00 00 00 xx`), maka `decode_wire_packet` selalu memunculkan `ks[3..5]`. Ini sekaligus menjelaskan tuntas mengapa mutasi byte 257 di `REFERENCE_HANDSHAKE_259B` mengubah `1fc540` → `10c540` dan menggagalkan Link-Up (karena `SessionKey` berubah sementara paket replay tetap memakai `SessionKey` lama).

#### 3. Struktur protokol terdekripsi pasca-handshake & hasil dekripsi 3 PCAP

- **Ringkasan dekripsi penuh:**
  - `komunitas_3479.pcap` S1 (`#21..#6722`): `3.945` `C->S ZLIB`, `20` `C->S RAW`, `1.702` `S->C RAW`, `1.029` `S->C RAW_B40`, hanya `3× 7B KX` + `3× 8B FAIL`.
  - `teamplay_komunitas.pcap`: `1.663` `C->S ZLIB`, `28` `C->S RAW`, `705` `S->C RAW`, `3× 7B KX`, `3× 8B FAIL`.
  - `relay_only.pcap`: `17.702` `C->S ZLIB`, `180` `C->S RAW`, `7.751` `S->C RAW`, `7` `S->C ZLIB`, `29× 7B KX`, `28× 8B FAIL`.
- **Format payload State 4:** `uint32_be pkt_seq` + opsional byte flag transport (`0x80` = minta ACK; `0x40 + uint32_be ack_seq + 1B` = ACK) + blok kontrol/kanal virtual (`0180`/`0190`/`0110`, `1010`/`1012` untuk manajemen kanal `0x05`/`0x0e`/`0x0f`, serta `5050`/`5052`, `e0e0`, `f0f0`).
- **Pesan kanal `0x05` (`5052`):** setelah kanal `0x05` terbuka (`02 80 05` → `02 90 05`), server mengirim payload 3B `02 XX YY` pada `5052 00000000 00000000 000002 02 XX YY` dengan nilai berbeda tiap sesi:
  - `kom_s1` (`#78`): `02 05 ce` (`0x05ce`)
  - `kom_s2` (`#6793`): `02 0f ce` (`0x0fce`)
  - `tp_kom` (`#501`): `02 0e cf` (`0x0ecf`)
  - `relay_only.pcap`: **kedua PS3 (`192.168.1.63` `#59` dan `192.168.1.61` `#5778`) menerima `02 05 ce` yang identik** karena replay statis.
- **Transisi/penutupan kanal (`1012` `02 40 0e 02 40 0f 02 40 05`):**
  - Pada ketiga sesi komunitas (`kom_s1` `#4537..#4630`, `kom_s2` `#9210..#9394`, `tp_kom` `#1769..#1826`), server memajukan `1010 ack` dari `3 → 4 → 5 → 6` sehingga klien menuntaskan `seq=3 → 4 → 5` dengan bersih.
  - Pada `relay_only.pcap` (`#4614`, `#12420`, `#18564`, `#24675`), replay statis di `gamerelay_server.py` (cabang `is_session_frame` L292–335) tetap mengirim `1010 ack=3`, sehingga klien PS3 mengulang `1012 seq=3 (02 40 0e 02 40 0f 02 40 05)` **512 kali** tanpa pernah di-ACK, dan **nol** paket pernah masuk ke cabang relay antar-peer.
- **Observasi penting pada `komunitas_3479.pcap` (`RAW_B40` & `#10606+`):**
  - Mulai `#4533` (S1) dan `#9160` (S2), server komunitas `174.138.185.113:3479` mulai mengirim arus kedua (`seq=0, 1, 2...` berpola `0180`/`1010`/`1012`) terenkripsi `SessionKey` klien, tetapi `1.029` paket (S1) / `1.054` paket (S2) di antaranya memiliki `flags & 0x40 == 0x40` tanpa kompresi zlib (`RAW_B40`). Terbukti secara empiris PS3 **mengabaikan 17/17** paket `RAW_B40` berflag `0x80`, dan **hanya meng-ACK 1/1** paket `RAW` (`#4632`, `fl=0x28`, `seq=0x2c` → `C->S #4633 ACK 0x2c`), konsisten 100% dengan penolakan ketat `FUN_0219a18c`.
  - Di S2 mulai `#10606` juga muncul `343` paket `FAIL` (3 paket `29B` per tick terenkripsi kunci berbeda).

#### 4. Perbaikan database Ghidra pada sesi ini (tanpa mengubah byte program atau nama fungsi)

- **Override `CALL_RETURN` dihapus (`NONE`):** `0x017ee968` (`FUN_017ee964`), `0x017ee25c` (`FUN_017ee258`), `0x017e92d0` (`FUN_017e92cc`), `0x017e95ac` (`FUN_017e95a8`), `0x017eecc8` (`.opd.FUN_017eecc4`), `0x017ef738` (`FUN_017ef734`), dan `0x017c6c34` (`FUN_017c6c30`).
- **Verifikasi `force_decompile`:** seluruh 7 fungsi di atas kini terdecompile penuh.
- Database `/EBOOT.ELF` telah disimpan (`save_program` sukses).

### Dugaan / batas kesimpulan (belum terkonfirmasi)

- **Dugaan:** nilai 2 byte pada pesan kanal `0x05` (`5052 ... 02 XX YY`: `05ce` / `0fce` / `0ecf`) kemungkinan adalah identifier/parameter per-sesi/per-klien atau hasil negosiasi kualitas/kanal yang diteruskan ke lapisan game (belum diverifikasi di handler `FUN_017da138` / `FUN_017be870` di `/EBOOT.ELF`).
- **Dugaan:** kegagalan 2-PS3 Team Play pada server lokal berkaitan erat dengan replay statis `gamerelay_server.py` (kunci & nilai `5052` `05ce` identik untuk kedua PS3, tidak ada state-machine `1010`/`1012` dinamis termasuk ACK `ack=4/5/6` dan ACK `0x40 <seq>`, serta belum adanya penerusan data game aktual antar-peer yang dienkripsi ulang memakai `SessionKey` tiap klien); namun **belum terverifikasi** apakah di `DATASYNC` trafik antar-PS3 melewati GameRelay UDP 3479 (kanal `0x05`/`0x0e`/`0x0f`) atau P2P langsung yang terhambat oleh status GameRelay (`CMD_SET_GAMERELAY_CHECK_RES` / `5052` / `02 40` close).
- **Belum teridentifikasi:** arti/kunci paket 8B `S->C` (`8ec12ed773057ab0` di S1, `75a58a0516639664` di S2, `514822fdd045c137` di `tp_kom`) yang selalu muncul 3× berpasangan tepat setelah `S->C KX 7B`.

### Ledger sesi: sudah diperiksa / belum diperiksa / langkah berikutnya

- **Sudah diperiksa:** `0x017ee964`, `0x017ee258`, `0x017e92cc`, `0x017e95a8`, `0x017eef18`, `0x017eecc4`, `0x017e9004`, `0x017efce8`, `0x017ef734`, `0x0219a18c`, `0x0219aaf8`, `0x017c0920`, `0x017c6c30`, `back-end/network/gamerelay_server.py` (read-only), serta dekripsi penuh dan perbandingan paket pada `komunitas_3479.pcap`, `teamplay_komunitas.pcap`, dan `relay_only.pcap`.
- **Belum diperiksa:** isi `FUN_017da138` & `FUN_017be870` (parser lapisan atas untuk `0180`/`0190`/`0110`, `1010`/`1012`, dan semantik pasti payload 3B `5052 ... 02 XX YY` serta kanal `0x05`/`0x0e`/`0x0f`); isi paket `S->C` 8B `FAIL` pasca-`KX 7B`; serta inspeksi log/alur `DATASYNC` dan `CMD_SET_GAMERELAY_CHECK_RES` pada server lokal untuk memastikan apakah ada paket game 2-PS3 yang perlu di-relay antar-peer di UDP 3479 atau cukup state-machine GameRelay dinamis per-klien.
- **Langkah berikutnya (Langkah 3):** inspeksi `FUN_017da138` & `FUN_017be870` di `/EBOOT.ELF` untuk memastikan semantik pasti kanal `0x05` (`5052 ... 02 XX YY`), `0x0e`, `0x0f`, dan `0x02 40 xx` (serta bagaimana klien melaporkan hasil/ID GameRelay ke server lobby), lalu menyusun desain server GameRelay dinamis per-klien (KeyExchange dinamis + state machine `0180`/`0190`/`1010`/`1012`/`5052`/ACK + relay antar-peer jika diperlukan) tanpa mengganggu Friendly dan Quick Match.


---

## Sesi 5 — Langkah 3: Semantik Kanal `0x05`/`0x0e`/`0x0f`, Header Relay 2-Byte, & Rancangan Server GameRelay Dinamis

### Fakta (terverifikasi dari `/EBOOT.ELF` dan dekripsi penuh `teamplay_komunitas.pcap`)

#### 1. Transport Header & Ping/Pong (`FUN_017c0920` → `FUN_017be870` → `FUN_017be5a8` → `0x017deba4`/`0x017debf8`)

- Payload State 4 dimulai dengan `uint32_be pkt_seq` (4B) + `uint8 flags2` (1B).
- Bit `0x80` (`has_ping_req`): klien memanggil `0x017ddea0(peer+0x40, pkt_seq)` untuk mengantrekan Pong.
- Bit `0x40` (`has_pong`): diikuti 5B (`uint32_be acked_seq` + `uint8 flag`), sehingga total header transport `10B` (`0x017debfc..0x017dec08`: `li r6, 5` vs `li r6, 0xa`); klien memperbarui statistik RTT lewat `0x017ddb08` + `0x017dbc38`.
- Sisa payload diteruskan ke `FUN_017c6c30` → `FUN_017da138` → `FUN_017d7cf8`.

#### 2. Multiplexer & Framing Chunk `ProtocolChannel` (`FUN_017d7cf8` → `FUN_017fc76c` → `FUN_017fbd98` → `FUN_017fb790` → `0x017fa230` → `0x017f968c` → `FUN_017d190c`)

- `FUN_017fb790` mengambil nibble atas byte 0 sebagai `channel_id` (`0x00..0x0f`). `FUN_017d7cf8` mencari `channel_id` di map `*(this+0x10c)` lalu memanggil `FUN_017d190c` (`ProtocolChannel::OnRecv`).
- Terverifikasi 100% terhadap seluruh `1.663/1.663` paket zlib (`dec[1:]` = `zlib([csum16, body...])`) dan `739` paket raw (`dec[3:]` = `body`) di `teamplay_komunitas.pcap`:
  - Chunk ACK-only (`<c>0 <c>0`, 6B): `2B header + uint32_be ack_seq`.
  - Chunk ACK+DATA (`<c>0 <c>2`, `13 + payload_len` B): `2B header + uint32_be ack_seq + uint8 extra(0x00) + uint32_be data_seq + uint16_be (payload_len - 1) + payload[payload_len]`.
  - Di dalam `payload`, tiap pesan diawali `uint8 msg_len + msg_bytes[msg_len]`, dan beberapa pesan berurutan dapat digabung (piggyback) dalam satu chunk (`data_seq` bertambah 1 per pesan; terverifikasi di `teamplay_komunitas.pcap` `#83`: `data_seq=1, len-1=5 → [02 80 0e][02 80 0f]` dan `#1295`: `data_seq=3, len-1=8 → [02 40 0e][02 40 0f][02 40 05]`).
- Serializer bitset `0x017ce748` (`0x017ce7b4..0x017ce810`) memetakan bit 0 = `0x80` (OPEN), bit 1 = `0x40` (CLOSE), bit 2 = `0x20`, bit 3 = `0x10` (ACK), menjelaskan `0180`/`0190`/`0110` (Ch `0x00`) dan `02 80 ch` / `02 90 ch` / `02 40 ch` (Ch `0x01` Negotiator).

#### 3. Peta Lengkap Kanal Virtual PES 2018 (`/EBOOT.ELF`)

- `0x00`: NTL LinkUp (`0x017e26a8`).
- `0x01`: NTL Negotiator (`0x017e26c4`).
- `0x05`: **GameRelay Control / Topology Channel** (hardcoded via `0x017aff14` → `.opd.FUN_00a4c700` yang mengembalikan `5`; rentang valid `5..15` di `FUN_017b534c`, kanal data `6..15` di `0x017aff44`).
- `0x06`: Game-layer (`0x00ca1d94`, tidak dibuka pada PCAP UDP 3479).
- `0x07`, `0x08`: Voice Chat (`0x00ca2668` memetakan `1 → 0x07`, `2 → 0x08`; `.opd.FUN_00c6f9b8` memakai potongan 15B).
- `0x09..0x0d`: Match/gameplay channels (`0x00d0de5c..0x00d0e354`).
- `0x0e`, `0x0f`: Lobby/Room Multiplay data channels (`0x00c9fc1c..0x00c9fe4c`, `FUN_00c9dba4` Recv, `FUN_00c9e220` Send: `0x0e` unicast via `0x00ca6080`, `0x0f` broadcast via `0x00ca5d70`, `0x00c9ebf4` mengecek keduanya dalam state 4 ESTABLISHED).

#### 4. Semantik Pasti Channel `0x05` (`5052 ... 02 XX YY`) — Daftar Node / Topologi GameRelay (`0x017aeca8` → `0x017adf4c` → `0x017b1030` → `0x017b0ebc`)

- `0x017aeca8` membaca kanal `0x05` (`0x017aff14`) via `0x017b5978` dan memanggil `FUN_017adf4c`; jika `FUN_017adf4c` mengembalikan `0`, klien memutus sesi (`0x017ab8d8`, state = `5`).
- `0x017b0ebc` (`0x017b0f58..0x017b1020`) memecah setiap 1 byte `b` menjadi satu deskriptor node:
  - `bit 7 (0x80)` = `role` (`0` = Server/Master Relay, `1` = Client/Peer)
  - `bit 6 (0x40)` = `is_self` (`1` = klien penerima sendiri, `0` = node lain)
  - `bits 4..0 (0x1f)` = `node_id` (`0..31`)
- `FUN_017adf4c` (`0x017adfd4..0x017ae390`) mewajibkan keberadaan 1 entri `role==0` (Server Node ID → `*(this+0x31)`) dan 1 entri `role==1 && is_self==1` (Self Node ID → `*(this+0x8d)`); bila salah satu tidak ada atau berubah pada pembaruan berikutnya, sesi diputus. Seluruh entri lain (`role==1 && is_self==0`) disinkronkan ke set peer aktif `*(this+0x94)` (tambah peer baru / hapus peer keluar). Hasil decompile `FUN_017adf4c` bahkan memuat format log `"Server = "`, `", Own = "`, `", Others = "`.
- Verifikasi 100% terhadap 3 PCAP komunitas:
  - `kom_s1`: `02 [05 ce]` → server `node_id=5`, self `node_id=14` (`0x80|0x40|0x0e`), 0 peer lain.
  - `kom_s2`: `02 [0f ce]` → server `node_id=15`, self `node_id=14` (`0x80|0x40|0x0e`), 0 peer lain.
  - `tp_kom`: `02 [0e cf]` → server `node_id=14`, self `node_id=15` (`0x80|0x40|0x0f`), 0 peer lain.
- **Akar masalah 2-PS3 Team Play terbukti:** server replay statis mengirim `02 05 ce` yang identik ke kedua PS3 (`self=14`, `server=5`, **0 remote peer**), tidak pernah mengirim pembaruan daftar node berisi peer lawan, tidak memiliki state machine `1010`/`1012`/Pong dinamis, dan tidak me-relay paket antar-peer di kanal data.

#### 5. Format Header Relay 2-Byte pada Kanal Data `6..15` (`FUN_017ad4ac`, `FUN_017ad6cc`, `FUN_017ada20`, `0x017b0390`, `0x017b03d8`, `0x017b05ec`, `0x017b0760`, `0x017b0984`)

- Header 16-bit Big-Endian `hdr = (b0 << 8) | b1`: bit 15 (`0x8000`) = `has_dst` dengan `dst_node_id = (hdr >> 9) & 0x1f` (bits 13..9); bit 14 (`0x4000`) = `has_src` dengan `src_node_id = (hdr >> 4) & 0x1f` (bits 8..4); payload dimulai di `buf[2:]`.
- **Unicast (`mode == 1`, mis. Ch `0x0e`, `FUN_017ad6cc`):** C→S membungkus `0x8000 | (dst_node_id << 9)` + `payload` (atau `0x0000` + `payload` untuk server). S→C wajib mengganti header menjadi `0x4000 | (src_node_id << 4)` + `payload`.
- **Broadcast (`mode == 2` atau `3`, mis. Ch `0x0f`, `FUN_017ad4ac`):** C→S mengirim `payload` mentah **tanpa** header 2-byte (`0x017ad5a0`). S→C **tetap wajib** menambahkan header 2-byte `0x4000 | (src_node_id << 4)` + `payload`, karena `FUN_017ada20` (`0x017adb08..0x017adba4`) selalu memanggil `0x017b05ec` untuk semua `mode != 0` dan `0x017adc24..0x017adcbc` menolak paket bila `has_dst != 0` atau `has_src == 0`.
- **Server-Direct (`mode == 0`):** C→S dan S→C mentah tanpa header 2-byte; `Recv` mengisi `src = server_node_id`.

#### 6. Isolasi Friendly & Quick Match (`back-end/core/ncl_rpc_handlers.py` L1563–1585 & `back-end/network/gamerelay_server.py` L62)

- `CMD_GET_GAMERELAY` hanya menyertakan objek `'gamerelay'` (UDP 3479) saat `_is_teamplay_session(player)` bernilai `True`. Friendly 1v1 dan Quick Match tidak menyentuh UDP 3479.
- `GameRelayHandler.__init__` sudah memiliki callback `teamplay_room_lookup(client_ip) -> Optional[int]` untuk memetakan klien ke `room_id`.

#### 7. Perbaikan database Ghidra pada sesi ini (tanpa mengubah byte program atau nama fungsi)

- **Override `CALL_RETURN` dihapus (`NONE`) pada 11 titik prolog:**
  `0x017da13c` (`FUN_017da138`), `0x017be874` (`FUN_017be870`), `0x017be5ac` (`FUN_017be5a8`), `0x017deba8` (`FUN_017deba4`), `0x017d7cfc` (`FUN_017d7cf8`), `0x017d1910` (`FUN_017d190c`), `0x017adf50` (`FUN_017adf4c`), `0x017b1034` (`FUN_017b1030`), `0x017ad4b0` (`FUN_017ad4ac`), `0x017ad6d0` (`FUN_017ad6cc`), dan `0x017ada24` (`FUN_017ada20`).
- **Verifikasi `force_decompile`:** `FUN_017adf4c`, `FUN_017b1030`, `FUN_017ad4ac`, `FUN_017ad6cc`, `FUN_017ada20`, `FUN_017d7cf8`, dan `FUN_017be5a8` seluruhnya berhasil terdecompile penuh (`FUN_01ad4cf8` memcpy tetap `no_return`, tidak diubah).
- Database `/EBOOT.ELF` telah disimpan (`save_program` sukses).

### Dugaan / batas kesimpulan

- **Belum diverifikasi langsung di trafik live 2-PS3:** mode kanal match `0x09..0x0d` (`mode == 1` unicast vs `mode == 2/3` broadcast) saat Team Play melewati DATASYNC dan masuk pertandingan, serta apakah ada timeout/retry khusus pada `OnlineLobbyMultiConnectGamerelay` / `CMD_SET_GAMERELAY_MATCH_QUALITY`.
- **Belum teridentifikasi:** arti/kunci paket 8B `S->C` (`FAIL`) yang muncul 3× tepat setelah `S->C KX 7B` di PCAP komunitas (tidak memblokir transisi State 2 → State 4 karena klien langsung mengirim paket State 4 setelah 259B).

### Rancangan Penanganan GameRelay Dinamis Per-Klien (Siap Implementasi pada Tahap Berikutnya)

1. **Per-Client Session & Per-Room Node Table:** key `(ip, port)` memiliki `SessionKey` 256B unik, `room_id` dari `teamplay_room_lookup(ip)`, `node_id` unik konstan (`server_node_id = 1`, klien `2..31`), `tx_pkt_seq`, antrean Pong, dan state reliable per-kanal (`0, 1, 5, 6..15`).
2. **Dynamic KeyExchange:** probe 7B/18B → generate `SessionKey` 256B per-klien → RC4 dalam (`a977d392db0e55b99d1641c2d4f82739`) → framing 3B (`flags = 0x80 | rand6`, `csum16_be`) → `RC4+CBC("PESSERVERKEY2018", IV=0xea)` → 259B.
3. **State 4 Framing:** decode `RC4+CBC(SessionKey, IV=0xea)` dengan dukungan penuh `RAW` (`flags & 0x40 == 0`) dan `ZLIB` (`flags & 0x40 != 0`, inflate `pt[1:]`, verifikasi `csum16` atas `[flags & ~0x40, 0, 0] + u[2:]`). Encode S→C selalu memakai `RAW` (`flags & 0x40 == 0`) atau zlib valid (mencegah bug `RAW_B40`).
4. **Transport & Control State Machine:**
   - Balas bit `0x80` dengan Pong `0x40 + u32(client_seq) + 0x00`.
   - Ch `0x00`: `01 80` → `01 90`, `01 10` → majukan `ack=2`.
   - Ch `0x01` Negotiator: dukung multi-pesan piggyback per chunk; `02 80 ch` → balas `02 90 ch` + buka kanal; `02 40 ch` → tutup kanal + majukan `ack` bersih (`3→4→5→6`).
   - Ch `0x05` Topology: segera setelah klien membuka Ch `0x05`, dan setiap kali anggota `room_id` bertambah/berkurang, siarkan daftar node khusus per penerima `[len, 0x00|srv, 0xC0|self, *(0x80|peer for other peers in room)]` tanpa pernah mengubah `srv` maupun `self` milik sesi berjalan.
5. **Data Channel Relay (`6..15`) & Retransmission Tick:**
   - Unicast (`0x0e`, `mode==1`): parse 2B header `has_dst`/`dst_node_id`, teruskan ke peer `dst_node_id` di room yang sama dengan header `0x4000 | (src_node_id << 4)` + `payload` (dienkripsi ulang dengan `SessionKey` penerima).
   - Broadcast (`0x0f`, `mode==2/3`): baca payload mentah dari pengirim, teruskan ke seluruh peer lain di room yang sama (yang telah membuka kanal tsb) dengan header `0x4000 | (src_node_id << 4)` + `payload`.
   - Loop tick 50 ms untuk retransmisi chunk reliable yang belum di-ACK, pengiriman Pong, dan cleanup peer kadaluarsa (`PEER_TTL_SECONDS`) + siaran ulang daftar node Ch `0x05`.
   - Jaminan isolasi: tidak mengubah jalur STUN maupun respons `CMD_GET_GAMERELAY` untuk Friendly 1v1 dan Quick Match.

### Ledger sesi: sudah diperiksa / belum diperiksa / langkah berikutnya

- **Sudah diperiksa:** `0x017da138`, `0x017be870`, `0x017be5a8`, `0x017deba4`, `0x017debf8`, `0x017d7cf8`, `0x017fc76c`, `0x017fb790`, `0x017fa230`, `0x017f968c`, `0x017d190c`, `0x017ce748`, `0x017e26a8`, `0x017e26c4`, `0x017b534c`, `0x017aff14`, `0x00a4c700`, `0x017aff44`, `0x017aeca8`, `0x017adf4c`, `0x017b1030`, `0x017b0ebc`, `0x017ad4ac`, `0x017ad6cc`, `0x017ad5fc`, `0x017ada20`, `0x017b0390`, `0x017b03d8`, `0x017b05ec`, `0x017b0760`, `0x017b0984`, `0x00ca2668`, `0x00c6f9b8`, `0x00c9dba4`, `0x00c9e220`, `0x00c9ebf4`, `0x00ca4988` callers (`0x06..0x0f`), `back-end/core/ncl_rpc_handlers.py` (`CMD_GET_GAMERELAY`), `back-end/network/gamerelay_server.py` (read-only), serta dekripsi penuh `1.663` paket zlib + `739` paket raw di `teamplay_komunitas.pcap`.
- **Belum diperiksa:** mode kanal match `0x09..0x0d` (unicast vs broadcast di `0x00d0de5c..0x00d0e354`) untuk fase gameplay 11v11 pasca-DATASYNC; paket 8B `S->C FAIL` pasca-`KX 7B`; serta pengujian implementasi dinamis terhadap 2 PS3 lokal.
- **Langkah berikutnya (menunggu persetujuan user untuk mengubah kode server):** implementasikan rancangan GameRelay dinamis per-klien di `back-end/network/gamerelay_server.py`, lengkapi unit test kripto/framing/state-machine/relay, lalu uji Team Play 2 PS3 (serta uji regresi Friendly & Quick Match).


---

## Sesi 6 — Pemeriksaan Payload & Semantik Kanal Match `0x09..0x0d` (Fase Gameplay 11v11)

### Fakta (terverifikasi dari `/EBOOT.ELF`)

- `OpenCh` (`0x00ca4988` → `0x017af520`) menyalin `relay_mode` dari `cfg+0x10` (`0x017af610: lwz r28, 0x10(r24)` → `0x017af6c4`) ke entri kanal (`+0x18`); helper `0x00cacef0` menginisialisasi default `mode = 0`.
- Inisialisasi kanal Match berada di `0x00d0de1c..0x00d0e354` dengan percabangan `session_type` (`0x00ca4df0`: `0` = GameRelay, `1` = P2P) di `0x00d0df6c..0x00d0df94`. Tujuan server pada kanal `mode = 0` diambil lewat `0x00ca5440` → `0x00ca75e8` (`VT +0x28` = `server_node_id`).

#### Rincian 5 kanal Match (`0x09..0x0d`) di mode GameRelay (`session_type == 0`)

- **Ch `0x09` (9) — `MatchOnlineCommandListener.cpp` (`0x01900bd4`), perintah gameplay 60Hz:**
  - `OpenCh` `0x00d0de5c` (`mode = 0` Server-Direct).
  - **Send** (`0x01904a04`/`0x01904b3c`/`0x01904ce8`/`0x019051ac` → `0x01914110` → `0x00d14748` → `0x00d0c59c` → `0x00d0bf80`): memanggil `0x00ca5118` (`self_node_id`), lalu serializer `0x00d14408` → `0x00d14264` membentuk **header 1-byte `byte0 = (self_node_id << 3) | ((extra_byte >> 5) & 0x07)`** (`0x00d14348..0x00d14374`) diikuti `payload` (`0x00d143f4`), dikirim mentah (tanpa header relay 2B) via `SendUni(server_node_id, ch=9)` (`0x00d0c3ec`).
  - **Recv** (`0x019039e4` → `0x01914170` → `0x00d1477c` → `0x00d0d2f4` → `0x00d0c5ec`): membaca mentah via `0x00d0c9f8`, wajib `out_peer == server_node_id` (`0x00d0ca48..0x00d0ca54`), lalu deserializer `0x00d141a4` → `0x00d140ac` mengekstrak `src_node_id = (byte0 >> 3) & 0x1f`, `extra = (byte0 & 0x07) << 5`, `payload = raw[1:]` (wajib `consumed == raw_len` di `0x00d14174..0x00d14198`). `Ch9_Recv` mengisi `*out_src_peer = src_node_id` (`0x00d0cffc..0x00d0d010`) yang dicocokkan ke 24 slot pemain (`0x01903a00..0x01903a68`).
  - **Implikasi server:** Tidak perlu *input aggregation* atau perubahan isi paket; server cukup mem-forward payload Ch `0x09` (`[byte0, payload]`) **mentah apa adanya tanpa header relay 2B** ke semua peer lain di room yang telah membuka Ch `0x09`.

- **Ch `0x0a` (10) — `MatchOnlineDataSync.cpp` (`0x01907bbc`), Match DataSync:**
  - `OpenCh` `0x00d0dfe4` (`0x00d0dfa4: li r4, 2` → `mode = 2` Broadcast di GameRelay; `0x00d0e2ac` `mode = 0` di P2P).
  - Send `0x0190a6a0` → `0x019141cc` → `0x00d147b0` → `0x00d0d328` (`SendBcast` `0x00d0d354`); Recv `0x0190a760`/`0x0190acb0` → `0x01914200` → `0x00d147e4` → `0x00d0d368` (`RecvCh` `0x00d0d394`).
  - **Implikasi server:** Broadcast standar (`mode = 2`): terima mentah C→S, kirim ke peer lain dengan header relay 2B `0x4000 | (src_node_id << 4)`.

- **Ch `0x0b` (11) — `MatchOnlineSession.cpp` (`0x0191505c`) / `MatchOnlineCommandController.cpp` (`0x018ffa2c`), Laporan Metadata Match:**
  - `OpenCh` `0x00d0e08c` (`mode = 0` Server-Direct; hanya dibuka di GameRelay, tidak dibuka di P2P).
  - Send `0x018ffa2c` → `0x019145f0` (memuat `MATCH_ID_DIRECTONLINE` di `0x023455c8`, serialisasi via `0x01927900` dengan prefix byte `0x00`, dikirim per potongan maks `16B` dari `*(0x021f7170)`) → `0x01915004` → `0x00d14818` → `0x00d0d3a8` (`SendUni(server)` `0x00d0d42c`).
  - **0 pemanggil `RecvCh(11)` di seluruh `/EBOOT.ELF`** (satu arah C→S).
  - **Implikasi server:** ACK chunk NTL (`b0 b0`) saja dan log/sink; jangan forward ke peer lain dan jangan kirim data balik.

- **Ch `0x0c` (12) — `MatchOnlineCommandListener.cpp`, Match Broadcast:**
  - `OpenCh` `0x00d0e138` (`0x00d0e0f8: li r4, 2` → `mode = 2` Broadcast di GameRelay; `0x00d0e354` `mode = 0` di P2P).
  - Send `0x01902830` → `0x01914234` → `0x00d1484c` → `0x00d0d46c` (`SendBcast` `0x00d0d498`); Recv `0x01790214`/`0x01900cdc` → `0x01914268` → `0x00d14880` → `0x00d0d4ac` (`RecvCh` `0x00d0d4d8`).
  - **Implikasi server:** Broadcast standar (`mode = 2`): terima mentah C→S, kirim ke peer lain dengan header relay 2B `0x4000 | (src_node_id << 4)`.

- **Ch `0x0d` (13) — Kontrol Kualitas / Rate Adaptif (`MatchOnlineSession+0x1b4`):**
  - `OpenCh` `0x00d0df14` (`mode = 0` Server-Direct).
  - Factory `0x01912464..0x01913000`: pada GameRelay (`session_type == 0`), membuat Class 1 (`0x00cf3100`, `vt 0x023c5c20`) atau Class 2 (`0x00cf7a28`, `vt 0x023c5c68`); pada P2P (`session_type == 1`), membuat Class 3–6 (`0x00cfa678`..`0x00d02a48`, format 6B `0x00d06cc0`/`0x00d06b20`).
  - **Format asimetris di GameRelay:**
    - C→S (`0x00cf6798` / `0x00d13b98`): telemetri 3–5B (`0x00d05df0` 3B = `u16_be(float*10.0)+u8`, `0x00d06750` 3B, `0x00d06488` 4B, `0x00d06150` 5B).
    - S→C (`0x00cf680c` / `0x00cf8c10` → `0x00d05a68` → `0x00d0594c`): peta nibble 1–3B (`byte0 >> 4` = 4-bit mask key `0..3`, diikuti nilai 4-bit tiap key aktif; mengembalikan `0`/gagal bila `consumed != raw_len` di `0x00d05a38..0x00d05a5c`).
  - Saat tidak ada paket S→C (`RecvCh(13)` return `0`), `0x00cf680c` tetap mengembalikan `1` (OK) (`0x00cf6820`, `0x00cf6848`) dan `0x00cf6af8` menggunakan konstanta float default `[0.0, FLT_EPSILON, 1.0]` (`0x00cf6aec`). Sebaliknya, mem-forward paket C→S mentah ke peer lain akan membuat `0x00d0594c` gagal dan `0x00cf680c` mengembalikan `0` (error).
  - **Implikasi server:** **ACK chunk NTL (`d0 d0`) saja dan log/sink — JANGAN pernah di-forward ke peer lain.**

#### Tabel Final Aturan Routing Server GameRelay (`0x05..0x0f`)

| Kanal | Mode | Peran | Aturan Routing Server |
|---|---|---|---|
| `0x05` | Control | Topology / Daftar Node | S→C per-penerima (`[len, 0x00\|srv, 0xC0\|self, 0x80\|peer...]`) |
| `0x06` | `mode = 0` | Game-layer (Server-Direct) | Sink + ACK saja (tidak dibuka di PCAP Team Play) |
| `0x07`, `0x08` | `mode = 3` | Voice Chat (Broadcast) | C→S mentah → S→C `0x4000 \| (src << 4)` ke peer lain |
| `0x09` | `mode = 0` | Match Commands 60Hz | C→S `[byte0, payload]` → **forward mentah apa adanya tanpa header 2B** ke peer lain yang membuka Ch `0x09` |
| `0x0a`, `0x0c`, `0x0f` | `mode = 2` | DataSync / Match Bcast / Lobby Bcast | C→S mentah → S→C `0x4000 \| (src << 4)` ke peer lain yang membuka kanal tsb |
| `0x0b`, `0x0d` | `mode = 0` | Metadata (`MATCH_ID_DIRECTONLINE`) / Quality Telemetry | **Sink + ACK saja; JANGAN forward** |
| `0x0e` | `mode = 1` | Lobby Unicast | C→S `0x8000 \| (dst << 9)` → S→C `0x4000 \| (src << 4)` ke `dst` |

### Dugaan / Batas Kesimpulan

- Belum teruji live di 2 PS3 apakah pada fase pertandingan penuh ada perilaku khusus bila Ch `0x0d` tidak mendapat umpan balik nibble S→C dalam durasi lama (mis. indikator kualitas koneksi di HUD), namun di kode `0x00cf680c`/`0x00cf69c4`/`0x00cf6af8` tidak ada pemutusan koneksi saat `RecvCh(13) == 0`.

### Ledger sesi: sudah diperiksa / belum diperiksa / langkah berikutnya

- **Sudah diperiksa:** `0x00d0de1c..0x00d0e354`, `0x00d0bf80..0x00d0d5e0`, `0x00d13f70..0x00d14448`, `0x00d058c0..0x00d06df0`, `0x00cf6720..0x00cf6c44`, `0x00cf8c10`, `0x019039c0..0x01904a40`, `0x01912464..0x01913000`, `0x01913d00..0x01913e38`, `0x019140f0..0x019142a0`, `0x01914e60..0x01915040`, dan pemetaan string `MatchOnline*.cpp`.
- **Belum diperiksa:** uji live 2 PS3 dan implementasi server GameRelay dinamis per-klien.
- **Langkah berikutnya:** implementasikan rancangan GameRelay dinamis per-klien beserta tabel routing final `0x05..0x0f` di `back-end/network/gamerelay_server.py` (setelah persetujuan user), lengkapi unit test, lalu uji Team Play 2 PS3 serta uji regresi Friendly & Quick Match.


---

## Sesi 7 — Parser Chunk Unreliable (`bit 0`), Implementasi GameRelay Dinamis, & Verifikasi Unit Test

### Fakta (terverifikasi dari `/EBOOT.ELF` dan `pcap_ubuntu/teamplay_komunitas.pcap`)

#### 1. Format Lengkap Chunk `ProtocolChannel` (`0x017f968c`, `0x017facc4`, `0x017f8648`, `0x017f94a0`, `0x017f910c`)

- Byte 0–1: `<ch>0` dan `(ch << 4) | ch_flags` (`ch = 0..15`), diikuti `uint32_be ack_seq` (Bytes 2–5).
- Hanya ada 2 bit flag pada `ch_flags`:
  - **`bit 1 (0x02)` — Reliable** (`0x017facc4` → `0x017f8648`): `uint8 (seg_count - 1)`, lalu tiap segmen berisi `uint32_be start_seq` + `uint16_be (seg_len - 1)` + `seg[seg_len]`, di mana tiap item dalam segmen diawali `uint8 item_len + item_bytes[item_len]`.
  - **`bit 0 (0x01)` — Unreliable** (`0x017f94a0` → `0x017f910c`): diawali `uint8 flags_u`:
    - `bit 7 (0x80)` (`type = 0`, antrean FIFO `FUN_017f2568`): `uint8 (count - 1)`, diikuti `count` item berformat `uint16_be (len - 1) + payload[len]`.
    - `bit 6 (0x40)` (`type = 1`, antrean `FUN_017f3eb8`): `uint8 (count - 1)`, diikuti `count` item berformat `uint16_be (len - 1) + payload[len]`.
- Keduanya dapat muncul terpisah (`<c>0 <c>2` / `<c>0 <c>1`), kosong (`<c>0 <c>0` ACK-only), atau bersamaan (`<c>0 <c>3`).

#### 2. Implementasi Server GameRelay Dinamis (`back-end/network/gamerelay_server.py`)

- Mengganti replay statis (`REFERENCE_SESSION_S2C_TIMED` / `gamerelay_session1_data.py`) dengan mesin GameRelay dinamis per-klien:
  - **KeyExchange 259B dinamis:** `generate_session_key()` (256B `0x00..0xFE` unik per endpoint) → `RC4(INNER_KX_KEY)` → framing 3B (`0x80 | rand6` + `csum16_be`) → `RC4+CBC(OUTER_KX_KEY, IV=0xEA)`.
  - **State 4 framing:** `decode_state4_packet` mendukung `RAW` dan `ZLIB` dengan verifikasi checksum 16-bit one's-complement serta penolakan ketat `flags & 0x80` dan zlib rusak; `encode_state4_packet` default `RAW` (mencegah bug `RAW_B40`).
  - **Transport & `ProtocolChannel`:** Ping (`0x80`) → Pong (`0x40`), parser/encoder chunk reliable (`bit 1`) maupun unreliable (`bit 0` tipe 0/1), buffer pengurutan ulang `rx_ooo`, pelacakan `tx_unacked`, serta thread tick internal 50 ms untuk retransmisi (`0.20s`), flush Pong/ACK, re-lookup `room_id` dinamis, dan cleanup peer kadaluarsa (`PEER_TTL_SECONDS = 30.0s`).
  - **Kontrol & Topologi:** Ch `0x00` (`0180` → `0190`), Ch `0x01` Negotiator multi-pesan (`0280ch` → `0290ch`, `0240ch` → ACK-only maju bersih `3→6`), Ch `0x05` topologi per-penerima (`[0x00|srv, 0xC0|self, *(0x80|peer)]`) dengan `server_node_id = 1` dan `node_id` klien konstan (`2..31`).
  - **Aturan routing kanal data `0x06..0x0f`:**
    - `0x0e` (`mode=1`): unicast 2B `0x8000|(dst<<9)` → `0x4000|(src<<4)` khusus ke `dst` dalam room yang sama.
    - `0x07, 0x08, 0x0a, 0x0c, 0x0f` (`mode=2/3`): broadcast C→S mentah → S→C `0x4000|(src<<4)` ke peer lain di room yang telah membuka kanal tsb.
    - `0x09` (`mode=0` Match 60Hz): forward **mentah apa adanya tanpa header 2B** (mempertahankan header 1B klien dan mode pengiriman `reliable`/`unrel0`/`unrel1`).
    - `0x06, 0x0b, 0x0d` (`mode=0` Server-Direct): sink + ACK saja, **tidak pernah** di-forward.
  - **Isolasi tetap utuh:** `stun_server.py`, `ncl_rpc_handlers.py`, dan `server.py` tidak diubah.

#### 3. Pembaruan Unit Test (`back-end/tests/verify_pes2018.py`) & Smoke-Test PCAP

- Memperbarui 3 tes lama (`test_gamerelay_teamplay_forward_shadow_is_room_scoped_and_sends_nothing_extra`, `test_23_udp_3479_multiplexed_stun_and_gamerelay`, `test_25_teamplay_notice_no_self_echo_room_option_and_keepalive`) dan menambahkan `test_26_gamerelay_dynamic_protocol_and_match_channels` (vektor kripto PCAP, multi-pesan piggyback, late `room_id` join, immutabilitas Ch `0x05`, seluruh kanal `0x07..0x0f`, `unrel0`/`unrel1`, sink-only `0x0b`/`0x0d`, dan retransmisi tick).
- Smoke-test read-only codec baru terhadap `pcap_ubuntu/teamplay_komunitas.pcap`: **`ok_dec=2353, fail_dec=0, chunks=9421, parse_errors=0`** (kanal `0x0, 0x1, 0x5, 0xe, 0xf`).

### Ledger sesi: sudah diperiksa / belum diperiksa / langkah berikutnya

- **Sudah diperiksa & dikerjakan:** parser `0x017f910c` / `0x017facc4` / `0x017f8648`, implementasi `back-end/network/gamerelay_server.py`, pembaruan `back-end/tests/verify_pes2018.py`, dan smoke-test codec pada `teamplay_komunitas.pcap`.
- **Belum diperiksa:** uji live 2 PS3 pada Team Play 11v11 (Lobby → DATASYNC → Match gameplay `0x09..0x0d`) serta uji regresi live Friendly 1v1 dan Quick Match.
- **Langkah berikutnya:** jalankan server dengan kode baru, uji **Team Play 2 PS3** (pastikan keduanya lolos `DATASYNC` dan periksa log Ch `0x05`/`0x09..0x0f`), lalu jalankan **uji regresi Friendly 1v1 & Quick Match**.


---

## Sesi 8 — Diagnosis Log Live 2 PS3 (`2026-12-31`), Perbaikan Race Condition Kanal/Entry, & Ghost Room

### Fakta (terverifikasi dari log server lokal `2026-12-31` & `/EBOOT.ELF` Ghidra)

- Uji 2 PS3 LAN (`192.168.1.71:1448` host, `192.168.1.68:5877` joiner) lolos KeyExchange 259B ke State 4 pada kedua konsol (`55k+` / `57k+` paket masuk, `2.612` / `2.713` `state4_pong`, `273` / `287` `state4_chunks`).
- **Akar masalah terverifikasi:**
  1. **Race pembukaan kanal `0x05` vs `0x0e`/`0x0f` (`gamerelay_server.py`):** saat joiner membuka Ch `0x05`, server langsung menyiarkan topologi ke peer lain sebelum joiner mengirim `OPEN` (`0x80`) untuk Ch `0x0e`/`0x0f`. Pesan reliable peer yang masuk saat `ch not in target.opened_channels` tetap di-ACK ke pengirim lalu dibuang diam-diam.
  2. **Reuse `node_id` saat reconnect & `room_id` basi (`gamerelay_server.py`):** reconnect langsung memakai ulang `node_id` yang sama sehingga `topo == last_topology_payload` dan peer tidak menerima refresh Ch `0x05`; `sess.room_id` sebelumnya hanya di-lookup ulang ketika bernilai `None`, bukan saat keluar/pindah room.
  3. **`CMD_WATCH_ENTRY_GAME` prematur saat join Team Play (`ncl_rpc_handlers.py`):** push `entry_count=2` ke host di dalam `CMD_JOIN_ROOM_NTL` (`08:41:41.641`) sebelum joiner selesai `CMD_GET_GAMERELAY` (`08:41:41.836`) dan `CMD_REQWATCHL_ROOMPLAYERLIST_NTL` (`08:41:42.487`) memicu host mengirim `CMD_SET_GAMEMEMBER` (`08:41:42.076`) → `XWSF143` di `DATASYNC` (`08:41:44.173`).
  4. **Ghost deleted room `101` (`ncl_rpc_handlers.py`):** setelah kedua PS3 keluar dengan `GNCX370` (`08:43:36.208` & `08:43:36.275`), room `101` dihapus tanpa broadcast `DEL` ke klien yang keluar (`exclude_ips=(client_ip,)` & `watching_roomlist=False`). Re-join `CMD_JOIN_ROOM_NTL {'room_id': 101}` tetap mengembalikan `NOERR` dengan `player['room_id'] = 101` ke room yang sudah tidak ada → tampilan `1/22`, `0/1`, dan `"Please wait..."`.
  5. **Belum ada reset `CMD_SET_GAMERELAY_ERROR`:** sebelumnya jatuh ke `NOERR` generik tanpa mereset room `SETENV` kembali ke `WAITING`.
- **Konfirmasi alamat `/EBOOT.ELF`:**
  - `0x008d08a0..0x008d0944`: pengecekan kesiapan room `MOMLobbyRoomMain` (cek `*(room + 0x54) == 1`, `Y = *(room + 0x10)`, lalu `X` dari Ch `0x05` setelah Ch `0x0e`/`0x0f` terbuka).
  - `0x017f8648`: parser item reliable dalam segmen `ProtocolChannel` (`uint8 item_len + item_bytes`).
  - `0x02272504` (bersebelahan dengan `err_dlg_noroom` di `0x0227251c`) & `0x0227d170`: string error **`ERR_ROOMNOTFOUND`**.
  - `0x0227f420`: string error **`ERR_ROOMISFULL`**.
  - `0x0227fef8`: string **`CMD_SET_GAMERELAY_ERROR`**.
- **Dugaan (belum diverifikasi penuh di trafik UDP detail):** `GNCX370` (`08:43:36`) dipicu oleh kombinasi `XWSF143` + reconnect `handshake_259b` (`2x` di `.68`, `3x` di `.71`) / hilangnya paket reliable awal pada kanal `0x0e`/`0x0f` sebelum `OPEN`.

### Perbaikan yang diterapkan

1. **`back-end/network/gamerelay_server.py`:**
   - Menambahkan buffer `pending_before_open` per `(session, ch)` (`deque(maxlen=64)`) untuk menahan paket reliable peer sebelum target mengirim `OPEN (0x80 ch)` di Ch `0x01`, lalu langsung di-flush saat `OPEN` diterima (dan dibersihkan saat `CLOSE`).
   - Merotasi alokasi `node_id` (`_next_node_id`, `avoid_node_id` saat reconnect) agar peer selalu menerima refresh Ch `0x05` ketika klien melakukan reconnect.
   - Menyaring daftar `Others` pada `_build_topology_item_unlocked` agar hanya menyertakan peer dalam room yang sudah membuka Ch `0x05`.
   - Menambahkan `_refresh_session_topology_unlocked` dan selalu menyinkronkan `sess.room_id` terhadap `teamplay_room_lookup` di `tick()`, `handle_packet()`, dan saat `OPEN 0x05` (termasuk reset Ch `0x05` ke `[0x01, 0xC0|self]` saat keluar room).
   - Menambahkan log `INFO` untuk `OPEN`/`CLOSE`, perubahan topologi Ch `0x05`, pembaruan `room_id`, buffer/flush `pending_before_open`, dan relay kanal `0x0a`/`0x0c`/`0x0e`/`0x0f` (`0x09` tetap `DEBUG`).
2. **`back-end/core/ncl_rpc_handlers.py`:**
   - `CMD_JOIN_ROOM_NTL`: menolak `room_id` yang tidak ada dengan `ERR_ROOMNOTFOUND` + reset `player['room_id'] = 0` + push `CMD_REQWATCHL_ROOMLIST (DEL)`; menolak room penuh dengan `ERR_ROOMISFULL`; khusus room `teamplay`, menunda push `CMD_WATCH_ENTRY_GAME` ke peer lama sampai joiner memanggil `CMD_REQWATCHL_ROOMPLAYERLIST_NTL` (isolasi Friendly 1v1 tetap utuh).
   - `CMD_LEAVE_ROOM`: memulihkan `watching_roomlist = bool(player.get('roomlist_watch_rqid'))` saat keluar room, membersihkan `pending_entry_notify_pids`, dan mengirim `DEL` ke seluruh watcher serta klien yang baru keluar ketika room kosong dihapus.
   - `CMD_SET_GAMERELAY_ERROR`: menambahkan handler eksplisit yang mencatat warning dan mereset room `SETENV` kembali ke `WAITING`.
3. **`back-end/tests/verify_pes2018.py`:**
   - Menambahkan `test_27_teamplay_channel_race_reconnect_and_ghost_room_fixes`.
   - Hasil eksekusi: **`python -m tests.verify_pes2018` → `Ran 32 tests in 6.727s — OK`** (nol regresi pada Friendly 1v1 dan Quick Match).

### Ledger sesi: sudah diperiksa / belum diperiksa / langkah berikutnya

- **Sudah diperiksa & dikerjakan:** analisis log live `2026-12-31`, verifikasi `/EBOOT.ELF` (`0x008d08a0`, `0x017f8648`, `ERR_ROOMNOTFOUND`, `ERR_ROOMISFULL`, `CMD_SET_GAMERELAY_ERROR`), patch `gamerelay_server.py` + `ncl_rpc_handlers.py`, dan verifikasi `32/32` unit test.
- **Belum diperiksa:** uji live ulang 2 PS3 pada server Ubuntu lokal pasca-patch (termasuk verifikasi penyebab pasti `GNCX370` jika masih muncul lewat log baru `[GameRelay:3479] OPEN/Topology/Relay`).
- **Langkah berikutnya:** pull/restart server Ubuntu lokal, uji ulang **Team Play 11v11 (2 PS3)**, dan periksa baris `[GameRelay:3479]` (`OPEN`, `Topology update`, `Buffered`, `Flushed`, `Relay`) di `pes_server.log` bila masih terjadi gagal join/sync.


---

## Sesi 9 — Lokalisasi `GNCX370` (`0x00bde588` / `0x00bdccd8`) & Instrumentasi Diagnostik Paket 5 Detik

### Fakta (log live Ubuntu `2026-12-31` pasca-patch Sesi 8)

- **Race `XWSF143` sudah hilang:** PS3 #1 (`192.168.1.71`) tidak lagi mengirim `CMD_SET_GAMEMEMBER` prematur saat PS3 #2 (`192.168.1.68`) masuk ke room `101`.
- **Reproduksi tepat `60.1s` menuju `GNCX370` (2 percobaan identik):**
  - Percobaan 1: `.68` membuka Ch `0x0e`/`0x0f` di `09:25:13.417` → menutup `0x0e`/`0x0f`/`0x05` di `09:26:13.520` (**`60.10s`**) → `CMD_LEAVE_ROOM error_code='GNCX370'` di `09:26:34.046`.
  - Percobaan 2: `.68` membuka Ch `0x0e`/`0x0f` di `09:28:52.725` → menutup `0x0e`/`0x0f`/`0x05` di `09:29:52.856` (**`60.13s`**) → `CMD_LEAVE_ROOM error_code='GNCX370'` di `09:30:13.379`.
- **Nol log relay:** selama jendela `09:25:13..09:26:15` terdapat **`0`** baris `INFO [GameRelay:3479] Relay ch=0x0e/0x0f` di `pes_server.log`, sementara tercatat:
  - `.71`: `12`× paket `47B` (interval `5.0s`, dibalas `12`× `14B` `state4_chunks` ACK-only).
  - `.68`: `12`× paket `44B`/`46B` (interval `5.0s`, dibalas `12`× `14B` `state4_chunks` ACK-only) dan `12`× `26B`.
  - `.68` tidak pernah mencapai `CMD_REQWATCHL_ROOMPLAYERLIST_NTL`.
  - Di sisi server NCL (`gate_12000_packets.jsonl`), `room_owner` tetap `(10071, 'gaming442_')` pada room `101`.

### Fakta (`/EBOOT.ELF` Ghidra)

- **Lokasi `GNCX370`:** `0x00ce5f68` adalah generator kode error `[4-huruf][baris]`. Pencarian instruksi `li r6, 0x172` (`370`) melokalisasi **`GNCX370` tepat di `0x00bde588`** (`OnlineModeMultiplay.cpp`, baris `370`).
- **Mesin state `0x00bde424` State 3 → `0x00bdccd8`:**
  - Menunggu hingga **`60,000 ms` (`0xEA60` di `0x00bdcd38`)** agar seluruh peer dari Ch `0x05` (`this+0x1f8..0x1fc`) mengirim info peer Type `0x10`.
  - Setiap `1,000 ms` (`0x3e8`), memanggil `0x00bdc708(this, 1, 0xffffffff)` → `0x00c9f2d0` → `0x00c9e220` → `0x01da8584` (kompresi zlib level 9 + fragmentasi `16B`) → `0x00ca5d70(ch=0x0f)` → `FUN_017ad4ac`.
- **Verifikasi ulang codec `gamerelay_server.py`:** `0x017b03d8`/`0x017b0760` (header relay 2B), `0x017fb790` (nibble kanal), `0x017f968c` (parser chunk), dan `0x017fb254` (reliable segment) mengonfirmasi codec server sesuai `/EBOOT.ELF`.
- **Perbandingan `pcap_ubuntu/komunitas_3479.pcap`:** server resmi mengirim `S->C` Ping `8B (f2=0x80)` tiap `0.5s` dan `Ch 0x00` `90` pada steady-state; tidak muncul paket `C->S` `44..47B` tiap `5.0s`.

### Dugaan / hal yang masih perlu dibuktikan dari trafik live

- Paket `44..47B` tiap `5.0s` (dibalas `14B` ACK-only tanpa log `INFO`) melewati jalur senyap di `handle_packet` atau `_handle_control_or_data_unlocked` (mis. `Ch 0x00`, `Ch 0x05`, `Ch 0x0e` tanpa bit `0x8000` atau `dst_node_id` tidak cocok, `SINK_ONLY_CHANNELS`, `Dup reliable`, atau remainder `parse_channel_chunks`).

### Perbaikan & Instrumentasi yang diterapkan

1. **`back-end/network/gamerelay_server.py`:**
   - Menambahkan `parse_channel_chunks_ex(buf) -> (chunks, consumed)` (dan menjaga `parse_channel_chunks` tetap mengembalikan `List[Dict]`). Juga menandai `bad = True` jika `ilen == 0` atau overrun di dalam segmen reliable.
   - Menambahkan batas log per sesi `DIAG_LOG_LIMIT_PER_SESSION = 60` (`_ClientSession.diag_logs` + `_log_diag_unlocked`).
   - Menambahkan logging `WARNING`/`INFO` pada seluruh jalur senyap sebelumnya: `Decode FAIL`, `Transport parse FAIL`, `Chunk trailing/parse STOP`, `Dup reliable`, `OOO reliable`, `LinkUp ch=0x00` tak terduga, `Negotiator unknown ch=0x01`, `C->S ch=0x05`, `Sink ch=0x06/0x0b/0x0d`, `Drop ... room=None`, `Short unicast`/`no-dst`/`Unmatched unicast` di `Ch 0x0e`, `Unmatched bcast` di `BROADCAST_2B_CHANNELS`, dan `Unknown ch`.
   - Tidak ada perubahan logika encoding/routing agar uji live 10 detik berikutnya menghasilkan bukti bersih.
2. **`back-end/core/ncl_rpc_handlers.py`:**
   - `CMD_LEAVE_ROOM` (cabang room belum kosong): memulihkan `player['room_id'] = 0` dan `player['watching_roomlist'] = bool(player.get('roomlist_watch_rqid'))` **sebelum** `_push_roomlist_watch_unlocked('UPDATE', upd_item)` (tanpa `exclude_ips`), sehingga klien yang baru keluar (mis. pasca-`GNCX370`) ikut menerima `CMD_REQWATCHL_ROOMLIST (UPDATE)` dengan `room_user_count=1` dan owner host tetap utuh.
3. **`back-end/tests/verify_pes2018.py`:**
   - Menambahkan `test_28_gamerelay_diagnostics_and_leave_room_update`.

### Ledger sesi: sudah diperiksa / belum diperiksa / langkah berikutnya

- **Sudah diperiksa & dikerjakan:** analisis log live `2026-12-31` (`09:23..09:30`), lokalisasi `GNCX370` (`0x00bde588` / `0x00bdccd8`), verifikasi ulang codec `/EBOOT.ELF` (`0x017b03d8`, `0x017b0760`, `0x017fb790`, `0x017f968c`, `0x017fb254`), perbandingan `komunitas_3479.pcap`, penambahan instrumentasi diagnostik rate-limited di `gamerelay_server.py`, serta perbaikan push `UPDATE` di `CMD_LEAVE_ROOM`.
- **Belum diperiksa:** output log `[GameRelay:3479]` dari uji live 10–15 detik di Ubuntu lokal setelah patch Sesi 9.
- **Langkah berikutnya:** pull/restart server Ubuntu lokal, lakukan **1 kali join Team Play selama 10–15 detik** (tidak perlu menunggu 60 detik penuh), lalu periksa baris `[GameRelay:3479]` di `back-end/logs/pes_server.log` untuk melihat isi tepat paket `44..47B`/`26B` dan alasan `Ch 0x0f`/`0x0e` tidak diteruskan.

---

## Sesi 10 — Akar Masalah `GNCX370` Ditemukan: Gerbang `ProtocolChannel+0x220` & KeepAlive `0x08 -> 0x04` (`2026-12-31`)

### Fakta (log live Ubuntu `2026-12-31 10:42..10:55` pasca-patch Sesi 9)

- **Tidak ada error transport/routing:** nol `Decode FAIL`, `Transport parse FAIL`, `Chunk trailing`, `Dup reliable`, `C->S ch=0x05`, `Sink`, `Drop`, `Unmatched`, maupun `Unknown ch`.
- **Paket `44..47B` tiap `5.0s` teridentifikasi:** `LinkUp ch=0x00 reliable from 192.168.1.71/68 (len=1, hex=08)`.
- **Nol paket `Ch 0x0e` / `Ch 0x0f` dari kedua PS3:** baik host (`.71`) maupun joiner (`.68`) sudah membuka `Ch 0x05/0x0e/0x0f` dan menerima `01c382`/`01c283`, namun tidak satu pun mengirim data `Ch 0x0e`/`0x0f`.
- **Reproduksi tepat `60.1s` → `CLOSE 0x0e/0x0f/0x05` → `GNCX370` (3 percobaan):**
  - Try 1 (`node=3`): `OPEN 0x0e/0x0f` `10:43:25,768` → `CLOSE` `10:44:25,895` (`+60.127s`) → `Room update None` `10:44:46,778`.
  - Try 2 (`node=4`): `OPEN 0x0e/0x0f` `10:52:08,420` → `CLOSE` `10:53:08,543` (`+60.123s`) → `Room update None` `10:53:29,072`.
  - Try 3 (`node=5`): `OPEN 0x0e/0x0f` `10:54:04,973` → `CLOSE` `10:55:05,097` (`+60.124s`) → `Room update None` `10:55:25,673`.

### Fakta (disassembly langsung `decrypted file/EBOOT.ELF`)

- **Gerbang kirim `ProtocolChannel+0x220` (`has_received_peer_ack`):**
  - Saat kanal baru dibuka, `0x017d4d90` menginisialisasi `*(sender+0x160)` (alias `*(channel+0x220)`) ke **`0`**.
  - Baik jalur `Send` (`0x017e1184` → `0x017e12bc`) maupun `Drain` periodik (`0x017e0e90` → `0x017e0eec`, dipanggil dari `0x017e4d14`) memeriksa `0x017c9988` → `0x017d1b88` (`lbz r5, 0x220(ch)`).
  - Selama `*(ch+0x220) == 0`, **tidak ada byte yang pernah diteruskan ke `0x017c7cc4` (kawat UDP)** — pesan `Type 0x10` di `Ch 0x0f` tertahan di buffer perangkat lunak hingga timeout `60,000 ms` (`0xEA60` di `0x00bdcd38` → `GNCX370` di `0x00bde588`).
- **Satu-satunya pembuka gerbang (`0x017d5ca4` / `OnAck`):**
  - Dipanggil oleh `0x017d8000` → `0x017d190c` → `0x017d67d4`.
  - Pada `0x017d5d24..0x017d5d3c` terdapat kasus khusus: bahkan ketika `received_ack_seq == 0`, **header chunk `S->C` pertama** untuk kanal tersebut (mis. `e0e000000000` untuk `Ch 0x0e`, `f0f000000000` untuk `Ch 0x0f`) langsung menyetel `*(ch+0x220) = 1`, membuka `Send` dan `Drain`.
  - Catatan timing di `0x017d7f74..0x017d7fec`: jika header `S->C` datang *sebelum* klien memproses `90 ch` dan mendaftarkan kanal ke `*(r28+0x10c)`, chunk tersebut diabaikan (error 4). Mengirimnya tepat setelah klien mengirim chunk `C->S` pertamanya pada kanal itu menjamin kanal sudah terdaftar.
- **LinkUp KeepAlive `0x08` → `0x04`:**
  - `Ch 0x00` `0x08` (bit 4) adalah KeepAlive Ping periodik `5.0s`; `0x017e7860..0x017e787c` + `0x017ce748` mengharapkan balasan reliable `0x04` (bit 5, KeepAlive Pong).
- **Korelasi `teamplay_komunitas.pcap` & `komunitas_3479.pcap`:** server resmi tidak pernah mengirim `S->C` untuk `Ch 0x0e`/`0x0f` saat pemain masih sendirian (karena klien juga tidak mengirim `C->S` data `Ch 0x0e`/`0x0f`), dan terus mengirim `Ch 0x00` `90` tiap ~60ms sehingga klien tidak pernah memicu `0x08`.

### Perbaikan yang diterapkan

1. **`back-end/network/gamerelay_server.py`:**
   - Menambahkan `CHANNEL_ACK_HEARTBEAT_SECONDS = 0.5` dan field `_ChannelState.last_s2c_chunk_at`.
   - Mengirim/menyegarkan header chunk `S->C` ACK-only pada kanal yang sudah `OPEN` (selain `Ch 0x00`/`0x01`) saat menerima chunk `C->S` pertama atau jika idle `>= 0.5s`, guna membuka gerbang `*(ProtocolChannel+0x220) = 1`.
   - Memperbarui `last_s2c_chunk_at = now` di `_flush_session_unlocked` (ACK-only maupun reliable) dan `_emit_unreliable_unlocked`, serta meresetnya ke `0.0` saat `OPEN` dan `CLOSE`.
   - Membalas `Ch 0x00` `b'\x08'` (KeepAlive Ping) dengan reliable `b'\x04'` (KeepAlive Pong).
2. **`back-end/tests/verify_pes2018.py`:**
   - Menambahkan `test_29_gamerelay_channel_ack_priming_and_keepalive_pong`.

### Ledger sesi: sudah diperiksa / belum diperiksa / langkah berikutnya

- **Sudah diperiksa & dikerjakan:** analisis log live `2026-12-31 10:42..10:55`, pelacakan penuh pipeline kirim `Ch 0x0f` di `/EBOOT.ELF` (`0x00bdccd8` → `0x00c9f094` → `0x00c9e220` → `0x00ca5d70` → `0x017ad4ac` → `0x017e1184` → `0x017c9988` → `0x017d1b88`), konfirmasi `OnAck` (`0x017d5d24..0x017d5d3c`), konfirmasi `Ch 0x00` `0x08 -> 0x04` (`0x017e7860..0x017e787c`), serta implementasi patch + unit test.
- **Belum diperiksa:** uji live 2 PS3 di server Ubuntu lokal setelah patch Sesi 10.
- **Langkah berikutnya:** push/pull/restart server Ubuntu lokal, ulangi join Team Play 2 PS3, dan cek apakah `Relay ch=0x0f` / `Relay ch=0x0e` kini muncul di `back-end/logs/pes_server.log`.

## Sesi 11 — Fix Deadlock Loading Match 180s ("Tim A vs Tim B") via Ch 0x09 Self-Echo

### Milestone uji live pasca Sesi 10 (`2026-12-31 11:43:45..11:48:06`)

- **Fakta (log Ubuntu lokal):**
  - `GNCX370` **sudah teratasi** setelah patch ACK-priming + KeepAlive Pong Sesi 10: kedua PS3 (`.71` host `node=6`, `.68` joiner `node=7`) masuk room `101`, memilih tim & posisi, membuka seluruh kanal match (`0x07, 0x09, 0x0a, 0x0b, 0x0c, 0x0d, 0x0e, 0x0f`), dan bertukar `Ch 0x0a` (`MatchOnlineDataSync`) dua arah (`11:43:45.173..11:44:11.980`).
  - **Gejala baru:** saat masuk pertandingan, kedua PS3 mentok di popup "Tim A vs Tim B" selama **180,3 detik**, lalu `11:47:12.291` (`.68`) dan `11:47:12.311` (`.71`) mengirim `CLOSE` untuk 9 kanal (`0x0e, 0x0f, 0x0d, 0x0c, 0x0b, 0x0a, 0x09, 0x07, 0x05`) hampir bersamaan (selisih 20 ms).
  - Pada `pes_server.log`, tidak muncul `Relay ch=0x0c`, sedangkan `Ch 0x09` sebelumnya hanya dicatat di level `DEBUG`.

### Temuan `/EBOOT.ELF` (akar masalah deadlock 180s)

- **Timeout 180.000 ms (`0x2bf20`):**
  - `0x018fb058..0x018fb068`: ketika `VT+0x68` pada `*(r31+0x164)` bernilai non-zero, batas waktu diset ke `r26 = 0x2bf20` (`180,000 ms`). Pada `0x018fb174..0x018fb1b4` juga terdapat batas serupa untuk fase loading match.
- **Self-slot wajib menerima echo `Ch 0x09` dari server (Fakta):**
  - `0x018feec8` (`MatchOnlineCommandController::SetupSlots`) mendaftarkan seluruh slot pemain aktif (`0..23`) ke `MatchOnlineCommandListener`: peer remote diset `state=1` (`0x01902f9c`), sedangkan **slot diri sendiri** (`slot.node_id == self_node_id`) diset `state=2` (`0x01902fc4`).
  - `0x0190357c` (`MatchOnlineCommandListener::CanAdvanceFrame`, dipanggil tiap frame oleh `0x018fec54` di `0x018feca4`) melakukan loop atas 24 slot dan mengembalikan `0` (menahan progres frame match) untuk **semua** slot dengan `state != 0` — **termasuk diri sendiri (`state == 2`)** — selama `frame_num >= slot->recv_count && slot->flag_18 == 0`.
  - `0x01903120` (`Listener_PushCmd`) hanya memiliki **satu pemanggil di seluruh binary**: `0x01903d94` di dalam `MatchOnlineCommandListener::Recv` (`0x01903970`), yang membaca dari `Ch 0x09` (`0x01914170` → `0x00d1477c` → `0x00d0d2f4` → `0x00d0c5ec`). Pada `0x01903a84..0x01903aa0`, `Recv` secara eksplisit memproses `src_node_id == self_node_id` (menambah counter byte diterima sendiri di `*(r30+0x18)` dan lanjut jatuh ke `0x01903d94`).
  - Flag loopback lokal `Ch 0x09` di `*(r30+0x80)` (dicek di `0x00d0c4d8` dalam `Ch9_SendImpl` `0x00d0bf80`) diinisialisasi ke `0` pada `0x00d0dbcc` dan tidak ada instruksi penulisan lain ke `+0x80` di rentang `0x00d0b000..0x00d0e000`.
  - Di mode GameRelay (`session_type == 0`), klien mengirim `[(self_node_id << 3) | (extra >> 5), ...body]` ke `server_node_id=1` (`0x00d0c3ec`), lalu saat menerima `Ch 0x09` (`0x00d0c9f8..0x00d0ca54`) memverifikasi `src_node_id == server_node_id`, kemudian `0x00d14128` mengekstrak `real_src_node_id = byte[0] >> 3`.
  - **Bug pada server sebelumnya:** `gamerelay_server.py` memfilter `target is not sess` pada `BROADCAST_RAW_CHANNELS` (`Ch 0x09`), sehingga kedua PS3 tidak pernah menerima echo perintah `Ch 0x09` miliknya sendiri dan `CanAdvanceFrame` (`0x0190357c`) macet hingga timeout 180s.
- **Kontras dengan kanal lain (Fakta):**
  - `Ch 0x0a` (`0x0190a770..0x0190a77c`) dan `Ch 0x0c` (`0x01900d20..0x01900d34`) secara eksplisit melewatkan `src_node_id == self_node_id`, sehingga `BROADCAST_2B_CHANNELS` (`0x07, 0x08, 0x0a, 0x0c, 0x0f`) **tetap wajib** mempertahankan `target is not sess`.
- **Dugaan (belum diubah, dipantau di uji live berikutnya):**
  - `Ch 0x0d` memiliki jalur recv/RTT probe (`0x00d13bbc` / `0x00cf6840`), tetapi untuk sesi ini masih dibiarkan di `SINK_ONLY_CHANNELS` sampai hasil uji live setelah fix `Ch 0x09` self-echo diketahui.

### Perbaikan yang diterapkan

1. **`back-end/network/gamerelay_server.py`:**
   - Menambahkan `CH09_DIAG_LOG_LIMIT_PER_SESSION = 8` dan field `_ClientSession.ch09_diag_logs = 0`.
   - Pada `BROADCAST_RAW_CHANNELS` (`Ch 0x09`), menghapus pengecualian `target is not sess` menjadi `if target.room_id == sess.room_id:` agar payload `Ch 0x09` di-echo verbatim ke seluruh anggota room termasuk pengirim (`reliable`, `unrel0`, `unrel1`).
   - Menambahkan log `INFO` terbatas hingga 8 relay pertama per sesi pengirim (berisi `len` dan prefix `hex`) agar trafik `Ch 0x09` terlihat tanpa membanjiri log pada 60Hz; relay berikutnya tetap di level `DEBUG`.
   - `UNICAST_2B_CHANNELS`, `BROADCAST_2B_CHANNELS`, `SINK_ONLY_CHANNELS`, serta jalur Friendly Match / Quick Match tidak diubah.
2. **`back-end/tests/verify_pes2018.py`:**
   - Memperbarui `test_26_gamerelay_dynamic_protocol_and_match_channels` untuk memastikan `Ch 0x07, 0x08, 0x0a, 0x0c, 0x0f` tidak di-echo ke pengirim, sedangkan `Ch 0x09` (`reliable` + `ack_seq == 1`, `unrel0`, `unrel1`) di-echo verbatim ke pengirim dan seluruh peer satu room.
   - Menambahkan `test_30_gamerelay_ch09_self_echo_and_diag_cap` untuk menguji isolasi lintas-room dan batas log `INFO` `CH09_DIAG_LOG_LIMIT_PER_SESSION`.
3. **Hasil uji otomatis:**
   - `python -m tests.verify_pes2018` → `Ran 35 tests in 3.630s — OK`.

### Ledger sesi: sudah diperiksa / belum diperiksa / langkah berikutnya

- **Sudah diperiksa & dikerjakan:** analisis log live `2026-12-31 11:43..11:48`, pembuktian mekanisme timeout `180,000 ms` (`0x018fb058..0x018fb068`), `SetupSlots` (`0x018feec8` → `0x01902fc4`), `CanAdvanceFrame` (`0x0190357c`), loopback flag `+0x80` (`0x00d0dbcc` / `0x00d0c4d8`), `Ch 0x09` recv (`0x01903970` / `0x01903a84` / `0x01903d94`), kontras `Ch 0x0a` (`0x0190a770`) & `Ch 0x0c` (`0x01900d20`), patch `gamerelay_server.py`, update `verify_pes2018.py`, dan lolos `35/35` unit test.
- **Belum diperiksa:** uji live 2 PS3 di server Ubuntu lokal setelah patch Sesi 11, serta kebutuhan balasan RTT pada `Ch 0x0d` jika masih ada hambatan di fase gameplay/loading berikutnya.
- **Langkah berikutnya:** push/pull/restart server Ubuntu lokal, ulangi match Team Play 2 PS3, dan cek apakah log `Relay ch=0x09` kini muncul dengan arah self-echo (`node=X->node=X`) dan match melewati popup "Tim A vs Tim B" menuju kickoff.

## Sesi 12 — Fix Framing `Ch 0x09` (Prepend Header 1B Server + Terima Paket 1-Byte `0xFB`/`0xDF`)

### Bukti uji live pasca Sesi 11 (`2026-12-31 15:41:50..15:42:15`)

- **Fakta (log Ubuntu lokal):**
  - Kedua PS3 (`.68` `node=2`, `.71` `node=3`) menyelesaikan seluruh barrier `Ch 0x0a` `MatchOnlineDataSync`:
    - `15:41:50.442..15:41:51.011`: `len=18..14..11` (match plan).
    - `15:42:01.599..15:42:02.315`: `len=12` (node list).
    - `15:42:02.418..15:42:02.588`: `len=10` (sync).
    - `15:42:15.663..15:42:15.905`: `len=10` (sync pasca-loading stadion).
  - Meskipun log `INFO` `Ch 0x09` sudah diaktifkan pada Sesi 11, **nol** baris `Relay ch=0x09` muncul di `pes_server.log`.

### Temuan `/EBOOT.ELF` (koreksi asumsi Sesi 6 untuk `Ch 0x09`)

- **Fakta — C→S `Ch 0x09` tanpa header 1B saat 1 pemain per PS3 (`extra_flag == 0`):**
  - `0x018ffb50..0x018ffbe4` (`MatchOnlineCommandController::Init` State 3 → `0x00d14984` → `Ch9_SetPeerMap` `0x00d0d890`) menghitung jumlah slot pemain aktif yang berbagi `node_id` (`r6`), lalu menyetel `extra_flag = r6 - 1` (`0x018ffb78` / `0x018ffbc0`).
  - Pada Team Play 11v11 standar (**1 pemain per PS3**), `r6 = 1` → `extra_flag = 0`, sehingga `Ch9_SetPeerMap` (`0x00d0d918`) menulis `*(Ch9Mgr + 0x3c) = 0`.
  - Di `Ch9_Send` (`0x00d0c59c..0x00d0c5d8`), ketika `*(Ch9Mgr + 0x3c) == 0`, instruksi `0x00d0c5c8..0x00d0c5cc` mengosongkan `extra_ptr = NULL, extra_len = 0` sebelum memanggil `Ch9_SendImpl` (`0x00d0bf80`).
  - Di `Ch9_SendImpl` (`0x00d0c090..0x00d0c3ec`), `r30 == 0` langsung melompat ke `0x00d0c320`, **melewati** serializer header 1B (`0x00d13f70` / `0x00d14408`). Akibatnya, klien mengirim byte perintah mentah **tanpa** header 1B `(self_node_id << 3)` — termasuk perintah startup 1-byte `0xFB` (`0x01904b28` `Sender_Send251`, `len=1`) dan `0xDF` (`0x01904cac` `Sender_Send223`, `len=1`).
- **Fakta — S→C `Ch 0x09` selalu wajib berheader 1B:**
  - Di `Ch9_Recv` (`0x00d0c5ec`) pada mode GameRelay (`session_type == 0`), `0x00d0cb20` menyetel `r28 = 1`, dan `0x00d0ccbc` **tanpa syarat** memanggil `0x00d141a4` → `0x00d140ac` (`0x00d14114..0x00d14160`), yang mewajibkan `len >= 2` dan mengekstrak `byte[0] = (src_node_id << 3) | (extra_byte >> 5)` + `body = raw[1:]`.
  - `*out_src_node_id = byte[0] >> 3` (`0x00d0d00c`), `*out_extra_byte = (byte[0] & 7) << 5`, dan `*out_extra_len = 1` (`0x00d0d1f0..0x00d0d200`, wajib non-zero di `0x019141a8`). Saat `extra_byte == 0`, `MatchOnlineCommandListener::Recv` (`0x01903cf0`) meneruskan perintah ke slot 0 milik `src_node_id`.
- **Dua bug di `gamerelay_server.py` sebelum Sesi 12:**
  1. Filter `if len(item) < 2: return` membuang seluruh perintah startup 1-byte (`b'\xfb'`, `b'\xdf'`) sebelum sempat dicatat atau di-forward.
  2. Server meneruskan `item` mentah tanpa menambahkan prefix 1B `bytes([(sess.node_id & 0x1F) << 3])`, sehingga `0x00d140ac` pada klien akan salah membaca byte perintah pertama sebagai `(src_node_id << 3)`.
- **Dugaan (belum diuji di live):**
  - Jika nanti ada konsol guest dengan >1 pemain lokal (`extra_flag > 0`), format C→S pada PS3 tersebut perlu dicek lagi karena `Ch9_SendImpl` akan memanggil `0x00d13f70`/`0x00d14408` dan menyertakan byte header 1B sendiri. Untuk 1 pemain per PS3 (`extra_flag == 0`), aturan prepend 1B di server sudah tepat menurut kode.

### Perbaikan yang diterapkan

1. **`back-end/network/gamerelay_server.py`:**
   - Pada `BROADCAST_RAW_CHANNELS` (`Ch 0x09`), mengganti `if len(item) < 2: return` menjadi `if not item: return` agar perintah 1-byte `0xFB`/`0xDF` diterima.
   - Menambahkan prefix header 1B server: `out_item = bytes([(sess.node_id & 0x1F) << 3]) + item`, lalu meneruskan `out_item` (bukan `item`) baik untuk pengiriman langsung maupun buffer `pending_before_open`.
   - Mempertahankan self-echo (`if target.room_id == sess.room_id:`) dan batas log `INFO` `CH09_DIAG_LOG_LIMIT_PER_SESSION = 8` (mencatat `len(out_item)` dan `out_item[:16].hex()`).
   - `UNICAST_2B_CHANNELS`, `BROADCAST_2B_CHANNELS`, `SINK_ONLY_CHANNELS`, dan jalur Friendly Match / Quick Match tidak diubah.
2. **`back-end/tests/verify_pes2018.py`:**
   - Memperbarui `test_26_gamerelay_dynamic_protocol_and_match_channels` untuk mengirim `b'CMD60HZ'` tanpa header 1B dan memverifikasi ketiga peer (termasuk pengirim `a1`) menerima `bytes([(n1 & 0x1F) << 3]) + b'CMD60HZ'` pada `reliable` (`ack_seq == 1`), `unrel0`, dan `unrel1`.
   - Memperbarui `test_30_gamerelay_ch09_self_echo_and_diag_cap` untuk mengirim perintah 1-byte `b'\xfb'` dan memverifikasi pengirim serta peer satu room menerima 2 byte `bytes([(n1 & 0x1F) << 3]) + b'\xfb'`, peer beda room tidak menerima apa pun, dan log `INFO` tetap dibatasi `CH09_DIAG_LOG_LIMIT_PER_SESSION`.
3. **Hasil uji otomatis:**
   - `python -m tests.verify_pes2018` → `Ran 35 tests in 3.622s — OK`.

### Ledger sesi: sudah diperiksa / belum diperiksa / langkah berikutnya

- **Sudah diperiksa & dikerjakan:** analisis log live `2026-12-31 15:41:50..15:42:15`, pembuktian `extra_flag = r6 - 1` (`0x018ffb50..0x018ffbe4`), `Ch9_SetPeerMap` (`0x00d0d918`), `Ch9_Send` (`0x00d0c59c..0x00d0c5d8`), `Ch9_SendImpl` (`0x00d0c090`), `Sender_Send251` (`0x01904b28`), `Sender_Send223` (`0x01904cac`), `Ch9_Recv` (`0x00d0cb20`, `0x00d0ccbc`, `0x00d140ac`, `0x019141a8`, `0x01903cf0`), patch `gamerelay_server.py`, update `verify_pes2018.py`, dan lolos `35/35` unit test.
- **Belum diperiksa:** uji live 2 PS3 pasca Sesi 12 (apakah kickoff kini tembus dan apakah `Ch 0x0b`/`Ch 0x0d` perlu penanganan lanjutan), serta kasus >1 pemain lokal per PS3 (`extra_flag > 0`).
- **Langkah berikutnya:** push/pull/restart server Ubuntu lokal, ulangi match Team Play 2 PS3, dan periksa log `ch=0x09` (seharusnya muncul 2 byte `hex=10fb`/`18fb` dengan self-echo `node=X->node=X`), `ch=0x0b`, dan `ch=0x0d`.

## Sesi 13 — Fix Auto-Start Prematur & Countdown 30s Pasca-Match di Team Play 11v11

### Milestone uji live pasca Sesi 12 (`2026-12-31`)

- **Fakta (konfirmasi live user):**
  - Team Play 11v11 pada 2 PS3 **sudah berhasil mencapai kickoff** setelah patch Sesi 11 (`Ch 0x09` self-echo) dan Sesi 12 (`Ch 0x09` header 1B + terima paket 1B `0xFB`/`0xDF`).
  - **Gejala baru:** ketika pemain non-host masuk ke room (`< 22` pemain), pertandingan langsung dimulai otomatis; setelah pertandingan pertama selesai, pertandingan kedua otomatis mulai dalam **30 detik**. Seharusnya `< 22` pemain menunggu host menekan Start, atau auto-start baru berjalan saat jumlah pemain mencapai `auto_start_num` (mis. `22`).

### Temuan `/EBOOT.ELF` (`OnlineModeTaskMOMLobbyRoomMain.cpp`)

- **Fakta — alur `entrygame` → countdown 30s / `CMD_SET_GAMEMEMBER`:**
  - `0x00bf00f0` (`RoomData::UpdateEntryPlayers`) menyetel `player_node->is_entered` (`+0x58`) = `1` untuk setiap PID di daftar `CMD_GET_ENTRY_GAME` / `CMD_WATCH_ENTRY_GAME` (`entrygame`), dan `0` untuk yang tidak tercantum.
  - `0x00befe84` menyalin `node+0x58` ke `player_info+0x48`.
  - `0x00c22264` mengembalikan `host_player_info.is_entered` (`+0x48`).
  - `0x00c22048` mengevaluasi `auto_start_num` (`+0x144` pada `room_info`): jika `auto_start_num == 0`, mengembalikan `0` (OFF); selain itu mengembalikan `1` hanya jika jumlah peer terhubung dan jumlah pemain di room keduanya `>= auto_start_num`.
  - `0x00c22308` (`UpdateCountdown`, khusus room owner via `0x00c49570`): ketika `reason == 0`, jika `0x00c22264()` (`host.is_entered == 1`) → set `reason = 1` lalu memicu event `0x0107120f` (`0x00c24ae8` → `0x00c24974` → `CMD_SEND_NOTICE` `MOMROOM_START_COUNTDOWN`, `reason=1`, `count_zero=now+31`). Jika tidak, baru mengecek `0x00c22048()` → `reason = 2` (auto-start).
  - `0x00c22558` (`CanStartGameMember`) → `0x00bf01d8` (`AreAllPlayersEntered`): pada room owner, saat status room `WAITING`/`ACCEPTING`, `player_count >= 2`, dan **semua** pemain memiliki `node->is_entered == 1`, langsung memicu event `0x01071212` (`0x00c25250` → `CMD_SET_GAMEMEMBER`).
  - Menekan "To Match" / Start Match di Team Play mengirim `CMD_ENTRY_GAME(entry='TRUE')` lewat `0x00c49988` (`MOMLobbyCmdEntryGame`, dipicu event `0x0107120a` / `0x00c23954` → `0x00c236f0`).
- **Fakta — akar masalah di server (`back-end/core/ncl_rpc_handlers.py`):**
  - `_build_room_entries` (sebelumnya baris 571) memaksa seluruh `rm['players']` masuk ke `entrygame` ketika `rm.get('room_mode') == 'teamplay'`, mengabaikan `entry_map`.
  - Akibat 1: begitu PS3 #2 masuk room, keduanya terbaca `is_entered == 1` → `0x00c22558` langsung memicu `CMD_SET_GAMEMEMBER`.
  - Akibat 2: setelah match 1 selesai (`CMD_SEND_GAME_RESULT` / `CMD_LEAVE_GAME`), walau `entry_map` di-reset ke `'FALSE'`, `_build_room_entries` tetap mengirim PID host di `entrygame` → `0x00c22308` langsung memulai countdown 30s (`reason=1`) untuk match 2.

### Perbaikan yang diterapkan

1. **`back-end/core/ncl_rpc_handlers.py`:**
   - `_build_room_entries`: menghapus `or rm.get('room_mode') == 'teamplay'` sehingga hanya `rm.get('is_quickmatch')` yang otomatis mengisi `entrygame` dari seluruh `players`. Baik Friendly 1v1 maupun Team Play kini mengikuti status eksplisit `entry_map` dari `CMD_ENTRY_GAME`.
   - `CMD_SEND_GAME_RESULT` / `CMD_LEAVE_GAME`:
     - Saat `sess.get('status') != 'WAITING'`: reset `status='WAITING'`, `game_phase='WAIT'`, seluruh `entry_map[mpid]['entry']='FALSE'`, push `CMD_WATCH_ROOMSTATE(WAITING)` + `CMD_WATCH_ENTRY_GAME(entry_count=0, entrygame=[])`, dan push `CMD_REQWATCHL_ROOMLIST` `UPDATE`.
     - Saat `sess.get('status') == 'WAITING'`: hanya membersihkan `entry='FALSE'` milik `player['pid']` sendiri (jika sebelumnya `'TRUE'`) dan push `CMD_WATCH_ENTRY_GAME`, agar `CMD_LEAVE_GAME` susulan dari pemain lain tidak menghapus `CMD_ENTRY_GAME(entry='TRUE')` baru milik host.
2. **`back-end/tests/verify_pes2018.py`:**
   - Memperbarui `test_24_teamplay_entries_and_leave_game_resets_room_to_waiting` untuk memverifikasi `entry_count == 0` saat buat room & setelah join, toggle `CMD_ENTRY_GAME` (`TRUE`/`FALSE`), reset penuh ke `0` pada `CMD_SEND_GAME_RESULT` dan `CMD_LEAVE_GAME` dari `SETENV`, serta perlindungan terhadap `CMD_LEAVE_GAME` susulan saat `WAITING`.
   - Memperbarui `test_27` untuk memastikan push `CMD_WATCH_ENTRY_GAME` tertunda bernilai `entry_count == 0` dan `entrygame == []` ketika belum ada pemain yang menekan `CMD_ENTRY_GAME(entry='TRUE')`.

### Dugaan / menunggu konfirmasi live

- **Dugaan (belum diuji di 2 PS3 nyata pasca-patch Sesi 13):** setelah perbaikan ini, masuknya pemain non-host ke room `< 22` pemain maupun kepulangan ke room setelah match 1 tidak akan memicu auto-start atau countdown 30s sampai host (dan peserta) menekan `To Match`/Start (atau jumlah pemain mencapai `auto_start_num` bila diatur di opsi room pada PS3).
- **Catatan konfigurasi opsi room:** `_build_roomlist_item` dan `CMD_SET_ROOM_OPTION` sudah meneruskan nilai `auto_start_num` apa adanya (`0` = OFF/manual host, `2..22` = auto-start pada jumlah tersebut).
- **Langkah berikutnya:** pull/restart server Ubuntu lokal, uji live 2 PS3 (buat room dengan `Auto-Start Match` = `OFF` atau `22`, join PS3 #2, pastikan tidak auto-start; mulai match lewat host sampai selesai, kembali ke room, pastikan tidak mulai countdown 30s sendiri).


## Sesi 14 — Fix Countdown Hantu/RTO Pasca-Match 1, Deadlock Host Match 2, Reset Sequence `CLOSE`/`OPEN`, & `owner_pname` Room List

### Fakta (log live Ubuntu `2026-12-31 16:38:13..16:46:42` pada commit `b7d65a9` + `/EBOOT.ELF`)

- **Auto-start saat join sudah teratasi (`b7d65a9`):** pada `16:43:00..16:46:42`, PS3 #2 (`.68`, `pid=10068`) bergabung ke room `101` milik PS3 #1 (`.71`, `pid=10071`) dengan `entry_count=0` dan menunggu 3m39s tanpa auto-start.
- **1. Countdown ~10 detik, menu terkunci, dan RTO ~30s pada PS3 #2 setelah Match 1:**
  - Singleton `MOMLobbyRoomMain` (`0x026005a4`) tetap hidup selama Match 1 dan hanya mengaktifkan kembali `this->field_0xcc = 1` saat `return_room` (`0x00e8f870..0x00e8f880`).
  - `CMD_WATCH_ROOMSTATE(WAITING)` menyetel `this->field_0x88 = 0` (`0x00c22ebc`).
  - Pada `16:38:14` (19–22 detik sebelum kedua PS3 kembali ke lobby), `CMD_SEND_GAME_RESULT` diterima dan server mendorong `CMD_WATCH_ROOMSTATE(WAITING)` **lebih dulu** daripada `CMD_WATCH_ENTRY_GAME(0)`.
  - Host memproses `WAITING` saat `is_entered` masih `1` dari Match 1 → `0x00c22308` memicu `CMD_SEND_NOTICE(MOMROOM_START_COUNTDOWN, reason=1, count_zero=1798735125 [= 16:38:45])` pada `16:38:14.659`.
  - PS3 #2 kembali ke lobby pada `16:38:33` dengan sisa ~11 detik. Pada `16:38:45.884` countdown mencapai `0` (`0x00c224a4`) → otomatis mengirim `CMD_ENTRY_GAME(entry='TRUE')` dan menyetel `flag_0xd8 = 1` (mengunci menu). Sekitar `31.4s` kemudian (`16:39:17.331`, `elapsed > 30s` di `0x00c22478`), PS3 #2 memutus channel (`CLOSE ch=0x0e/0x0f/0x05`) lalu `CMD_LEAVE_ROOM` pada `16:39:37`.
- **2. Host deadlock permanen & tidak bisa memulai Match 2 (`16:46:42.038`):**
  - Di seluruh rentang `0x00be0000..0x00c50000`, satu-satunya instruksi yang menyetel `room_data->is_countdown_active (+0xb0) = 1` adalah **`0x00c22d10`** di dalam handler penerima `CMD_WATCH_NOTICE` (`0x00c2280c`) untuk `MOMROOM_START_COUNTDOWN`.
  - Host secara eksplisit menyertakan PID-nya sendiri di `pid_list` pada `MOMROOM_START_COUNTDOWN` (`pid_list_raw=[10068, 10071]`), sedangkan notice khusus peer seperti `MOMROOM_REQUEST_COUNTDOWN` tidak menyertakan pengirim (`pid_list_raw=[10071]`).
  - `CMD_SEND_NOTICE` sebelumnya memfilter `tpid != player['pid']`, sehingga Host tidak pernah menerima pantulan `MOMROOM_START_COUNTDOWN` sendiri. Akibatnya `this->reason (+0xdc)` macet di `1` sementara `room_data+0xb0` tetap `0`, dan `0x00c223d4` memblokir pembatalan maupun countdown baru (terbukti saat Host menekan Start pada `16:46:42.038`, server mengirim `CMD_WATCH_ENTRY_GAME(1)` tetapi nol `MOMROOM_START_COUNTDOWN` keluar dari Host).
- **3. Sequence number channel GameRelay pada Match 2 tidak di-reset saat `CLOSE`/`OPEN`:**
  - Di `back-end/network/gamerelay_server.py`, `_handle_negotiator_unlocked` sebelumnya tidak menghapus atau menginisialisasi ulang `_ChannelState` (`rx_next_seq`, `tx_next_seq`, `rx_ooo`, `tx_inflight`, `tx_pending`) ketika channel match (`0x07, 0x09..0x0d`, dll.) ditutup (`0x40`) lalu dibuka lagi (`0x80`).
- **4. `owner_pname` (dan beberapa field room list) hilang di `_build_roomlist_item`:**
  - Parser `CMD_REQWATCHL_ROOMLIST` di `/EBOOT.ELF` (`0x015bc660..0x015bd98c`) membaca `game_phase` (`0x015bc998`), `is_original_player` (`0x015bd260`), `game_rating_limit` (`0x015bd98c`), serta `owner_pname` (`0x015bd2f8` → dict bersarang `0x015bd328` dengan key `'name'` di `0x021ef1f0`, `'npid'` di `0x015bd3b4`, `'xuid'` di `0x015bd660`, `'xuid_one'` di `0x015bd684`, dan `'psn_user_id'` di `0x015bd6d0`). `ncl_codec.py` (`_encode_ncl_nested_value`) sudah otomatis mengemas dict Python bersarang menjadi raw blob MessagePack.

### Dugaan / menunggu konfirmasi live

- **Dugaan:** reset `_ChannelState` pada `CLOSE`/`OPEN` merupakan perbaikan preventif yang dibutuhkan begitu Match 2 benar-benar dimulai pada 2 PS3 (sebelumnya Match 2 terhalang oleh deadlock Host sehingga gejala duplicate seq Match 2 belum sempat muncul di log live).
- **Dugaan:** penyertaan `owner_pname` pada `_build_roomlist_item` diduga memperbaiki tampilan nama Room Owner di lobby/room list PS3 #2 yang sebelumnya menampilkan nama yang salah. Perlu konfirmasi langsung di layar kedua PS3.

### Perbaikan yang diterapkan

1. **`back-end/core/ncl_rpc_handlers.py`:**
   - `_build_roomlist_item`: menambahkan `game_phase`, `is_original_player`, `game_rating_limit`, dan `owner_pname` khusus untuk room Team Play (`self._is_teamplay_room(rm)`) agar format Friendly 1v1 tetap tepat 15 key (sesuai `teamplay_komunitas_backend.pcap` dan `test_real_ps3_captured_handshake_and_online_flow`), dengan fallback `rm.get('owner_name')` bila `owner_pid` sementara tidak ada di `pid_info`.
   - `CMD_SEND_NOTICE`: mempertahankan semua PID unik dalam `pid_list` eksplisit **termasuk `player['pid']`**, tetap mengecualikan `player['pid']` hanya pada fallback tanpa `pid_list`, serta hanya mencatat warning `"target IP matches sender IP"` bila `tpid != player['pid']`.
   - `CMD_SET_GAMERELAY_ERROR` & `CMD_CHANGE_GAMEPHASE`: membalik urutan push menjadi `CMD_WATCH_ENTRY_GAME` **sebelum** `CMD_WATCH_ROOMSTATE(WAITING)`.
   - `CMD_SEND_GAME_RESULT` & `CMD_LEAVE_GAME`:
     - Team Play: pada `CMD_SEND_GAME_RESULT` hanya reset `status='WAITING'`, `game_phase='WAIT'`, `entry_map='FALSE'`, dan push `CMD_WATCH_ENTRY_GAME(0)` (+ `ROOMLIST UPDATE`) **tanpa** `CMD_WATCH_ROOMSTATE(WAITING)`; pada `CMD_LEAVE_GAME` reset bila masih bukan `WAITING` (atau bersihkan entry milik sendiri saja bila sudah `WAITING`), lalu push `CMD_WATCH_ROOMSTATE(WAITING)` ke `client_ip` **setelah** `CMD_WATCH_ENTRY_GAME`.
     - Friendly 1v1: perilaku reset tetap sama, dengan `CMD_WATCH_ENTRY_GAME` dipush sebelum `CMD_WATCH_ROOMSTATE(WAITING)`.
2. **`back-end/network/gamerelay_server.py`:**
   - `_handle_negotiator_unlocked`: pada `OPEN` (`0x80`) mereset `sess.channels[target_ch] = _ChannelState()` jika channel belum terbuka, dan pada `CLOSE` (`0x40`) menghapus `sess.channels.pop(target_ch, None)` — keduanya khusus selain `CONTROL_LINKUP_CHANNEL` (`0x00`) dan `CONTROL_NEGOTIATOR_CHANNEL` (`0x01`).
3. **`back-end/tests/verify_pes2018.py`:**
   - `test_24`: memverifikasi `owner_pname`, `game_phase`, `is_original_player`, `game_rating_limit` (sebelum & sesudah join), round-trip wire `NCLCodec` untuk `rl_after`, `room_owner['name']` pada `CMD_JOIN_ROOM_NTL`, `CMD_SEND_GAME_RESULT` Team Play tidak mengirim `CMD_WATCH_ROOMSTATE(WAITING)` prematur, `CMD_LEAVE_GAME` mengirim `CMD_WATCH_ROOMSTATE(WAITING)` ke masing-masing PS3 yang kembali (tanpa menghapus `entry='TRUE'` baru milik Host), dan reset langsung dari `SETENV` mengurutkan `CMD_WATCH_ENTRY_GAME` sebelum `CMD_WATCH_ROOMSTATE`.
   - `test_25`: memperbarui pengujian `CMD_SEND_NOTICE` agar `pid_list=[p1]` dikirim ke `p1`, `[p1, p2]` dikirim ke keduanya, dan `[p2]` hanya ke `p2`.
   - `test_26`: menambah pengujian `CLOSE` + re-`OPEN` pada `Ch 0x0a` untuk memastikan `rx_next_seq`/`tx_next_seq` kembali `0` dan paket Match 2 `seq=0` diteruskan bersih.
4. **Hasil uji otomatis:**
   - `python -m tests.verify_pes2018` → `Ran 35 tests — OK` (terverifikasi setelah seluruh perubahan Sesi 14).

### Ledger sesi: langkah berikutnya

- **Sudah diperiksa & dikerjakan:** analisis log live `2026-12-31 16:38:13..16:46:42`, pembuktian 4 akar masalah di `/EBOOT.ELF`, patch `ncl_rpc_handlers.py` dan `gamerelay_server.py`, pembaruan `verify_pes2018.py`, dan pencatatan Sesi 14.
- **Belum diperiksa:** uji live 2 PS3 pasca-patch Sesi 14 (Match 1 → kembali ke lobby → Match 2 + pengecekan nama Room Owner di PS3 #2).
- **Langkah berikutnya:** push/pull/restart server Ubuntu lokal, uji alur penuh Match 1 → kembali ke lobby (pastikan tidak ada countdown hantu / menu terkunci / RTO) → tekan Start untuk Match 2, serta periksa nama Room Owner di layar PS3 #2.
