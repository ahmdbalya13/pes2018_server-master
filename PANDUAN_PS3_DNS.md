# Panduan Singkat Pengaturan DNS PS3 — G442 Playstation

Panduan ini ditujukan untuk karyawan rental saat melakukan uji coba atau mengoperasikan **Server Lokal PES 2018 (PS3)**.

---

## 1. Persiapan di PC Server
1. Pastikan PC Server dan PS3 terhubung ke **router/switch LAN yang sama**.
2. Catat IP LAN PC Server (contoh: `192.168.1.10`). IP ini juga tampil di terminal saat `core/server.py` dijalankan.
3. Pastikan firewall mengizinkan port **UDP 53** (DNS), **UDP 3478** (STUN), **TCP 80** (HTTP NTL), **TCP 12000** (Gate NCL), dan **TCP 5739** (status admin).
4. Di router, pasang **DHCP reservation** untuk setiap PS3 agar IP-nya tetap (identitas pemain di server diambil dari IP).

---

## 2. Mengatur DNS di PS3 ke Server Lokal
1. Di menu utama PS3 (XMB), buka **Settings** -> **Network Settings**.
2. Pilih **Internet Connection Settings** -> tekan **OK**.
3. Pilih **Custom**.
4. Pilih metode koneksi: **Wired Connection** (Kabel LAN, disarankan) atau **Wireless**.
5. **IP Address Setting**: pilih **Automatic** (atau Manual sesuai jaringan rental).
6. **DHCP Host Name**: pilih **Do Not Set**.
7. **DNS Setting**: pilih **Manual**.
   - **Primary DNS**: masukkan IP LAN PC Server (contoh: `192.168.1.10`).
   - **Secondary DNS**: masukkan `0.0.0.0` (atau IP LAN PC Server yang sama agar semua query tetap melewati DNS pencatat).
8. **MTU**: **Automatic**.
9. **Proxy Server**: **Do Not Use**.
10. **UPnP**: **Enable**.
11. Tekan **X** untuk menyimpan, lalu jalankan **Test Connection** (atau langsung buka **PES 2018** -> menu **Online**).

---

## 3. Mengembalikan PS3 ke Pengaturan Normal (Jika Server Bermasalah)
Sesuai rencana cadangan pada Proposal Bagian 9 & 12:
1. Buka **Settings** -> **Network Settings** -> **Internet Connection Settings**.
2. Pilih **Easy** (atau **Custom** -> **DNS Setting: Automatic**).
3. Pelanggan tetap dapat bermain **mode lokal (2 stik di 1 PS3)** seperti biasa.

---

## Catatan Keamanan & Privasi
- Gunakan **game PES 2018 asli** (disc/salinan sah) dengan versi/edisi yang sama di semua PS3 uji coba.
- Server rental **tidak pernah meminta atau menyimpan** kata sandi PSN, email PSN, maupun data kartu pelanggan.
