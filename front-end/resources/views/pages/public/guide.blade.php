@php
    $lanIp = config('services.pes_server.lan_ip', '192.168.1.10');

    $ps3Steps = [
        ['step' => 1, 'title' => 'Buka Network Settings', 'detail' => 'Di menu utama PS3 (XMB), geser ke paling kiri pilih Settings → Network Settings.'],
        ['step' => 2, 'title' => 'Internet Connection Settings', 'detail' => 'Pilih menu Internet Connection Settings lalu tekan tombol OK / X.'],
        ['step' => 3, 'title' => 'Pilih Metode Custom', 'detail' => 'Saat ditanya metode pengaturan, pilih Custom (jangan pilih Easy).'],
        ['step' => 4, 'title' => 'Pilih Koneksi Kabel / Wi-Fi', 'detail' => 'Disarankan memakai kabel LAN (Wired Connection) agar pertandingan 1v1 stabil tanpa lag, atau Wireless jika memakai Wi-Fi.'],
        ['step' => 5, 'title' => 'IP Address Setting: Automatic', 'detail' => 'Pilih Automatic.'],
        ['step' => 6, 'title' => 'DHCP Host Name: Do Not Set', 'detail' => 'Pilih Do Not Set lalu geser ke kanan.'],
        ['step' => 7, 'title' => 'DNS Setting: Manual (WAJIB!)', 'detail' => "Pilih Manual. Isi Primary DNS dengan {$lanIp} dan Secondary DNS dengan 0.0.0.0"],
        ['step' => 8, 'title' => 'MTU: Automatic', 'detail' => 'Pilih Automatic.'],
        ['step' => 9, 'title' => 'Proxy Server: Do Not Use', 'detail' => 'Pilih Do Not Use.'],
        ['step' => 10, 'title' => 'UPnP: Enable', 'detail' => 'Pilih Enable untuk memperlancar koneksi tanding antar-konsol PS3.'],
        ['step' => 11, 'title' => 'Simpan & Masuk ke PES 2018', 'detail' => 'Tekan tombol X untuk menyimpan pengaturan, lalu buka PES 2018 dan masuk ke menu Online!'],
    ];
@endphp

<x-public-layout title="Panduan Menyambungkan PS3 — Server PES 2018">
    <div class="space-y-6">
        <!-- Cheat-sheet Header -->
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
            class="rounded-2xl border border-emerald-200 bg-gradient-to-br from-emerald-50/90 via-white to-white p-6 shadow-xs dark:border-emerald-900/60 dark:from-emerald-950/40 dark:via-zinc-900 dark:to-zinc-900"
        >
            <div class="flex flex-col gap-5 lg:flex-row lg:items-center lg:justify-between">
                <div class="space-y-1.5">
                    <span class="text-xs font-bold tracking-wider text-emerald-700 uppercase dark:text-emerald-400">
                        Panduan Pemain PS3
                    </span>
                    <h1 class="text-2xl font-extrabold text-zinc-900 dark:text-white">
                        Cara Menyambungkan PS3 ke Server PES 2018
                    </h1>
                    <p class="text-xs text-zinc-600 sm:text-sm dark:text-zinc-300">
                        Cukup ubah pengaturan <strong>DNS Manual</strong> di konsol PS3 Anda menggunakan angka di samping.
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

        <!-- 11 Steps + Normal Mode Reset -->
        <div class="grid gap-6 lg:grid-cols-12">
            <section class="rounded-2xl border border-zinc-200 bg-white p-6 shadow-2xs lg:col-span-8 dark:border-zinc-800 dark:bg-zinc-900">
                <h2 class="text-base font-bold text-zinc-900 dark:text-white">
                    11 Langkah Pengaturan di Menu PS3
                </h2>
                <ol class="mt-4 space-y-3">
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

            <div class="space-y-6 lg:col-span-4">
                <section class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs dark:border-zinc-800 dark:bg-zinc-900">
                    <h2 class="text-sm font-bold text-zinc-900 dark:text-white">
                        Syarat Edisi Game PS3
                    </h2>
                    <p class="mt-1.5 text-xs leading-relaxed text-zinc-600 dark:text-zinc-400">
                        Server ini ditujukan untuk <strong>PES 2018 PS3 Region USA (BLUS31612)</strong> dengan pembaruan <strong>Patch 1.05 / Data Pack 4.00 (1.05.02)</strong>.
                    </p>
                </section>

                <section class="rounded-2xl border border-amber-200 bg-amber-50/70 p-5 shadow-2xs dark:border-amber-900/60 dark:bg-amber-950/25">
                    <h2 class="text-sm font-bold text-amber-900 dark:text-amber-300">
                        Mengembalikan PS3 ke Internet Normal
                    </h2>
                    <p class="mt-1.5 text-xs leading-relaxed text-amber-950/85 dark:text-amber-200/85">
                        Jika selesai bermain dan ingin memakai browser/YouTube PS3 seperti biasa, cukup buka kembali <strong>Internet Connection Settings → Easy</strong> (DNS kembali ke <em>Automatic</em>).
                    </p>
                </section>
            </div>
        </div>
    </div>
</x-public-layout>
