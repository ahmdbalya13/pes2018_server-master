# Panduan Pengaturan DNS PS3 — Server PES 2018 (PES PS3 INDONESIA)

Panduan ini digunakan oleh pemain maupun pengelola untuk menyambungkan konsol **PS3 (`PES 2018 USA BLUS31612`, Patch `1.05.02`)** ke server komunitas **PES PS3 INDONESIA**.

---

## 1. Alamat DNS Server Utama
- **Primary DNS:** `103.127.133.14`
- **Secondary DNS:** `103.127.133.14`

> **Catatan Jaringan Lokal (LAN):** Jika Anda menjalankan server secara lokal di PC/rumah tersendiri tanpa VPS, ganti nilai **Primary DNS** dengan alamat IP LAN mesin server tersebut, sedangkan **Secondary DNS** tetap `8.8.8.8`.

---

## 2. 11 Langkah Mengatur DNS di Menu PS3
1. Di menu utama PS3 (XMB), buka **Settings** -> **Network Settings**.
2. Pilih **Internet Connection Settings** -> tekan **OK**.
3. Pilih metode **Custom**.
4. Pilih koneksi: **Wired Connection** (Kabel LAN, disarankan agar ping stabil) atau **Wireless**.
5. **IP Address Setting**: pilih **Automatic**.
6. **DHCP Host Name**: pilih **Do Not Set**.
7. **DNS Setting**: pilih **Manual** *(Wajib)*:
   - **Primary DNS**: `103.127.133.14`
   - **Secondary DNS**: `103.127.133.14`
8. **MTU**: pilih **Automatic**.
9. **Proxy Server**: pilih **Do Not Use**.
10. **UPnP**: pilih **Enable**.
11. Tekan **X** untuk menyimpan, jalankan **Test Connection**, lalu buka **PES 2018** -> menu **Online**.

---

## 3. Referensi Port Server (Firewall / VPS)
Jika mengelola VPS sendiri, pastikan port berikut terbuka pada firewall (`UFW` / Cloud Security Group):
- **UDP & TCP `53`** — DNS Redirector domain Konami (domain internet umum lainnya diteruskan normal ke upstream DNS)
- **TCP `80` & `443`** — HTTP NTL (`GateInfo.php`), WebAPI, & TLS PS3
- **TCP `12000`** — Gerbang utama Konami NCL (`GATE`, `ACCOUNT`, `MENU`, Friendly Match, Team Play, Quick Match, Division, & Competition)
- **UDP `3478`, `3479`, & `5740`** — STUN P2P & GameRelay Team Play
- **TCP `8080`** — Portal Publik Pemain & Dashboard Web Pengelola (`http://103.127.133.14:8080`)
- **TCP `5739`** — Internal HTTP API (`127.0.0.1` antara Python dan Laravel)

---

## 4. Mengembalikan PS3 ke Pengaturan Standar
1. Buka **Settings** -> **Network Settings** -> **Internet Connection Settings**.
2. Pilih **Easy** (atau **Custom** -> **DNS Setting: Automatic**).

---

## Catatan Privasi & Keamanan
- Pastikan game menggunakan edisi **PES 2018 PS3 USA (`BLUS31612`)** dengan **Data Pack / Patch `1.05.02`**.
- Server **tidak pernah meminta atau menyimpan** kata sandi akun PSN maupun email pribadi pemain — pencatatan trial/langganan hanya menggunakan **Online ID PSN** publik yang tampil di lobi.
