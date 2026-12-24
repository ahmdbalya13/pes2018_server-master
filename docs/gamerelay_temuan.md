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