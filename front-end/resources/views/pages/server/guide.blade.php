@php
    $lanIp = config('services.pes_server.lan_ip', '192.168.1.10');
    $dashboardPort = config('services.pes_server.dashboard_port', 8080);

    $ps3Steps = [
        ['step' => 1, 'title' => 'Buka Network Settings', 'detail' => 'Di menu utama PS3 (XMB), geser ke paling kiri pilih Settings → Network Settings.'],
        ['step' => 2, 'title' => 'Internet Connection Settings', 'detail' => 'Pilih menu Internet Connection Settings lalu tekan tombol OK / X.'],
        ['step' => 3, 'title' => 'Pilih Metode Custom', 'detail' => 'Saat ditanya metode pengaturan, pilih Custom (jangan pilih Easy).'],
        ['step' => 4, 'title' => 'Gunakan Kabel LAN (Disarankan)', 'detail' => 'Pilih Wired Connection agar tanding 1v1 bebas patah-patah (atau Wireless jika memakai Wi-Fi).'],
        ['step' => 5, 'title' => 'IP Address Setting: Automatic', 'detail' => 'Pilih Automatic (kecuali jaringan rental Anda memang memakai IP statis per bilik).'],
        ['step' => 6, 'title' => 'DHCP Host Name: Do Not Set', 'detail' => 'Pilih Do Not Set lalu lanjut ke kanan.'],
        ['step' => 7, 'title' => 'DNS Setting: Manual (PENTING!)', 'detail' => "Pilih Manual. Isi Primary DNS dengan {$lanIp} dan Secondary DNS dengan 192.168.1.10"],
        ['step' => 8, 'title' => 'MTU: Automatic', 'detail' => 'Pilih Automatic.'],
        ['step' => 9, 'title' => 'Proxy Server: Do Not Use', 'detail' => 'Pilih Do Not Use.'],
        ['step' => 10, 'title' => 'UPnP: Enable', 'detail' => 'Pilih Enable untuk memperlancar komunikasi P2P antar-PS3.'],
        ['step' => 11, 'title' => 'Simpan & Buka PES 2018', 'detail' => 'Tekan tombol X untuk menyimpan, lewati/jalankan Test Connection, lalu buka PES 2018 → menu Online!'],
    ];

    $portReferences = [
        ['service' => 'DNS Redirector', 'proto' => 'UDP 53', 'role' => 'Mengarahkan domain Konami PS3 ke IP server LAN lokal.'],
        ['service' => 'Web NTL / Login Awal', 'proto' => 'TCP 80', 'role' => 'Wajib khusus untuk PS3 (GateInfo.php & WebAPI). Jangan dipakai aplikasi lain.'],
        ['service' => 'HTTPS Probe / TLS PS3', 'proto' => 'TCP 443', 'role' => 'Kompatibilitas TLS 1.0–1.2 konsol PS3.'],
        ['service' => 'Gate Utama & Lobi NCL', 'proto' => 'TCP 12000', 'role' => 'Jalur utama akun, daftar lobi Friendly Match, room, dan koordinasi tanding.'],
        ['service' => 'STUN Server P2P', 'proto' => 'UDP 3478 & 5740', 'role' => 'Membantu dua konsol PS3 saling menemukan alamat IP LAN masing-masing.'],
        ['service' => 'Jalur Stik P2P PS3', 'proto' => 'UDP 3658, 5730, 5731', 'role' => 'Port komunikasi langsung antar konsol PS3 selama pertandingan berlangsung.'],
        ['service' => 'Internal API Server', 'proto' => 'TCP 5739', 'role' => 'Jembatan pembacaan status dari mesin Python ke dashboard ini.'],
        ['service' => 'Dashboard Operator Web', 'proto' => "TCP {$dashboardPort}", 'role' => 'Port website panel monitoring ini agar aman tidak menabrak Port 80.'],
    ];
@endphp

<x-layouts::app :title="__('Panduan DNS PS3')">
    <div class="flex h-full w-full flex-1 flex-col gap-6">
        <x-server-page-header
            title="Panduan Setup PS3 & Konfigurasi Jaringan"
            description="Panduan praktis bagi karyawan rental untuk menyambungkan konsol PS3 ke server lokal PES 2018."
            badge="Edisi BLUS31612 • Patch 1.05.02"
        />

        <!-- Top Quick Cheat-Sheet Banner -->
        <section
            x-data="{
                copied: false,
                copyDns(ip) {
                    if (navigator.clipboard) {
                        navigator.clipboard.writeText(ip);
                        this.copied = true;
                        setTimeout(() => this.copied = false, 2000);
                    }
                }
            }"
            class="rounded-2xl border border-emerald-200 bg-gradient-to-br from-emerald-50/90 via-white to-white p-5 shadow-2xs sm:p-6 dark:border-emerald-900/60 dark:from-emerald-950/40 dark:via-zinc-900 dark:to-zinc-900"
        >
            <div class="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
                <div class="space-y-1">
                    <div class="text-xs font-bold tracking-wider text-emerald-700 uppercase dark:text-emerald-400">
                        Contekan Cepat Pengaturan Manual DNS PS3
                    </div>
                    <h2 class="text-lg font-bold text-zinc-900 sm:text-xl dark:text-white">
                        Pastikan PC Server & Semua PS3 Berada di Router / Switch LAN yang Sama
                    </h2>
                    <p class="text-xs text-zinc-600 sm:text-sm dark:text-zinc-300">
                        Gunakan nilai di samping saat mengisi bagian <strong>DNS Setting: Manual</strong> pada konsol PS3.
                    </p>
                </div>

                <div class="flex flex-wrap items-center gap-3">
                    <div class="rounded-xl border border-emerald-200 bg-white px-4 py-3 dark:border-emerald-800/70 dark:bg-zinc-950">
                        <div class="text-[11px] font-medium text-zinc-500 dark:text-zinc-400">Primary DNS</div>
                        <div class="mt-0.5 flex items-center gap-2.5">
                            <span class="font-mono text-xl font-extrabold text-emerald-600 dark:text-emerald-400">{{ $lanIp }}</span>
                            <button
                                type="button"
                                x-on:click="copyDns('{{ $lanIp }}')"
                                class="cursor-pointer rounded-md border border-zinc-200 bg-zinc-50 px-2 py-1 text-[11px] font-semibold text-zinc-700 hover:bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-200"
                            >
                                <span x-show="!copied">Salin</span>
                                <span x-show="copied" x-cloak class="text-emerald-600 dark:text-emerald-400">Tersalin!</span>
                            </button>
                        </div>
                    </div>

                    <div class="rounded-xl border border-zinc-200 bg-white px-4 py-3 dark:border-zinc-800 dark:bg-zinc-950">
                        <div class="text-[11px] font-medium text-zinc-500 dark:text-zinc-400">Secondary DNS</div>
                        <div class="mt-0.5 font-mono text-xl font-bold text-zinc-800 dark:text-zinc-200">0.0.0.0</div>
                    </div>
                </div>
            </div>
        </section>

        <!-- Main Grid: 11 Steps on Left + Fallback & Checklist on Right -->
        <div class="grid gap-6 xl:grid-cols-12">
            <!-- 11 Step-by-Step PS3 XMB Setup (7 cols) -->
            <section class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs sm:p-6 xl:col-span-7 dark:border-zinc-800 dark:bg-zinc-900">
                <h2 class="text-base font-bold text-zinc-900 dark:text-white">
                    11 Langkah Mengatur DNS di Konsol PS3
                </h2>
                <p class="mt-1 text-xs text-zinc-500 dark:text-zinc-400">
                    Ikuti urutan di bawah ini menggunakan stik PS3 pada setiap bilik yang ingin dihubungkan ke server LAN.
                </p>

                <ol class="mt-5 space-y-3">
                    @foreach ($ps3Steps as $item)
                        <li @class([
                            'flex items-start gap-3.5 rounded-xl border p-3.5',
                            'border-emerald-300 bg-emerald-50/60 dark:border-emerald-800/80 dark:bg-emerald-950/30' => $item['step'] === 7,
                            'border-zinc-200/90 bg-zinc-50/60 dark:border-zinc-800 dark:bg-zinc-950/50' => $item['step'] !== 7,
                        ])>
                            <span @class([
                                'flex size-7 shrink-0 items-center justify-center rounded-lg text-xs font-extrabold',
                                'bg-emerald-600 text-white dark:bg-emerald-500 dark:text-zinc-950' => $item['step'] === 7,
                                'bg-zinc-200 text-zinc-800 dark:bg-zinc-800 dark:text-zinc-200' => $item['step'] !== 7,
                            ])>
                                {{ $item['step'] }}
                            </span>
                            <div>
                                <div class="text-sm font-bold text-zinc-900 dark:text-white">
                                    {{ $item['title'] }}
                                </div>
                                <p class="mt-0.5 text-xs leading-relaxed text-zinc-600 dark:text-zinc-300">
                                    {{ $item['detail'] }}
                                </p>
                            </div>
                        </li>
                    @endforeach
                </ol>
            </section>

            <!-- Right Column: Fallback Instructions + Port Reference Table (5 cols) -->
            <div class="space-y-6 xl:col-span-5">
                <!-- Emergency Revert to Normal Mode -->
                <section class="rounded-2xl border border-amber-200 bg-amber-50/70 p-5 shadow-2xs sm:p-6 dark:border-amber-900/60 dark:bg-amber-950/25">
                    <div class="flex items-center gap-2 text-amber-800 dark:text-amber-300">
                        <flux:icon.arrow-uturn-left class="size-5" />
                        <h2 class="text-base font-bold">
                            Cara Mengembalikan PS3 ke Mode Normal
                        </h2>
                    </div>
                    <p class="mt-1.5 text-xs leading-relaxed text-amber-950/80 dark:text-amber-200/80">
                        Jika PC Server sedang dimatikan atau dirawat dan PS3 ingin dipakai internet biasa:
                    </p>
                    <ol class="mt-3 list-inside list-decimal space-y-1.5 text-xs leading-relaxed text-amber-950 dark:text-amber-100">
                        <li>Buka <strong>Settings → Network Settings → Internet Connection Settings</strong>.</li>
                        <li>Pilih <strong>Easy</strong> (atau pilih <strong>Custom → DNS Setting: Automatic</strong>).</li>
                        <li>Simpan pengaturan. Pelanggan tetap bisa bermain <strong>2 stik lokal di 1 PS3</strong> kapan saja tanpa internet.</li>
                    </ol>
                </section>

                <!-- Firewall & Port Reference Card -->
                <section class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs sm:p-6 dark:border-zinc-800 dark:bg-zinc-900">
                    <h2 class="text-base font-bold text-zinc-900 dark:text-white">
                        Referensi Port Jaringan & Firewall
                    </h2>
                    <p class="mt-1 text-xs text-zinc-500 dark:text-zinc-400">
                        Daftar port yang wajib diizinkan pada Firewall PC Server agar koneksi PS3 tidak terblokir.
                    </p>

                    <div class="mt-4 divide-y divide-zinc-100 dark:divide-zinc-800">
                        @foreach ($portReferences as $pt)
                            <div class="py-2.5 first:pt-0 last:pb-0">
                                <div class="flex items-center justify-between gap-2">
                                    <span class="text-xs font-bold text-zinc-900 dark:text-white">{{ $pt['service'] }}</span>
                                    <span class="rounded-md bg-zinc-100 px-2 py-0.5 font-mono text-[11px] font-bold text-zinc-700 dark:bg-zinc-800 dark:text-zinc-300">
                                        {{ $pt['proto'] }}
                                    </span>
                                </div>
                                <p class="mt-0.5 text-xs text-zinc-500 dark:text-zinc-400">
                                    {{ $pt['role'] }}
                                </p>
                            </div>
                        @endforeach
                    </div>
                </section>
            </div>
        </div>
    </div>
</x-layouts::app>
