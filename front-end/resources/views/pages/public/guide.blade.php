@php
    $lanIp = app(\App\Services\PesServerDataService::class)->getPrimaryDnsIp();

    $ps3Steps = [
        ['step' => 1, 'title' => 'Network Settings', 'detail' => 'Di menu PS3 (XMB), pilih Settings → Network Settings.'],
        ['step' => 2, 'title' => 'Internet Connection Settings', 'detail' => 'Pilih Internet Connection Settings → OK.'],
        ['step' => 3, 'title' => 'Metode: Custom', 'detail' => 'Pilih Custom.'],
        ['step' => 4, 'title' => 'Kabel LAN / Wi-Fi', 'detail' => 'Pilih Wired Connection (disarankan) atau Wireless.'],
        ['step' => 5, 'title' => 'IP Address: Automatic', 'detail' => 'Pilih Automatic.'],
        ['step' => 6, 'title' => 'DHCP Host Name: Do Not Set', 'detail' => 'Pilih Do Not Set.'],
        ['step' => 7, 'title' => 'DNS Setting: Manual (WAJIB)', 'detail' => "Isi Primary DNS: {$lanIp} dan Secondary DNS: {$lanIp}"],
        ['step' => 8, 'title' => 'MTU: Automatic', 'detail' => 'Pilih Automatic.'],
        ['step' => 9, 'title' => 'Proxy Server: Do Not Use', 'detail' => 'Pilih Do Not Use.'],
        ['step' => 10, 'title' => 'UPnP: Enable', 'detail' => 'Pilih Enable.'],
        ['step' => 11, 'title' => 'Simpan & Buka PES 2018', 'detail' => 'Tekan X untuk menyimpan, lalu masuk ke menu Online PES 2018.'],
    ];
@endphp

<x-public-layout title="Panduan DNS PS3 — Server PES 2018">
    <div class="space-y-5">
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
            class="rounded-2xl border border-blue-200 bg-blue-50/70 p-5 shadow-xs sm:p-6 dark:border-blue-800/80 dark:bg-blue-950/35"
        >
            <div class="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
                <div>
                    <h1 class="text-xl font-extrabold text-zinc-900 sm:text-2xl dark:text-white">
                        Panduan Sambung DNS PS3
                    </h1>
                    <p class="mt-0.5 text-xs text-zinc-500 dark:text-zinc-400">
                        Khusus PES 2018 PS3 USA (BLUS31612 • Patch 1.05.02)
                    </p>
                </div>

                <div class="flex flex-wrap items-center gap-2.5">
                    <div class="rounded-xl border border-blue-200 bg-white px-4 py-2.5 dark:border-blue-800/70 dark:bg-zinc-950">
                        <div class="text-[11px] font-medium text-zinc-500 dark:text-zinc-400">Primary DNS</div>
                        <div class="mt-0.5 flex items-center gap-2.5">
                            <span class="font-mono text-xl font-extrabold text-blue-600 dark:text-blue-400">{{ $lanIp }}</span>
                            <button
                                type="button"
                                x-on:click="copyDns('{{ $lanIp }}')"
                                class="cursor-pointer rounded-md border border-zinc-200 bg-zinc-50 px-2 py-0.5 text-[11px] font-semibold text-zinc-700 hover:bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-200"
                            >
                                <span x-show="!copied">Salin</span>
                                <span x-show="copied" x-cloak class="text-blue-600 dark:text-blue-400">Tersalin</span>
                            </button>
                        </div>
                    </div>

                    <div class="rounded-xl border border-zinc-200 bg-white px-4 py-2.5 dark:border-zinc-800 dark:bg-zinc-950">
                        <div class="text-[11px] font-medium text-zinc-500 dark:text-zinc-400">Secondary DNS</div>
                        <div class="mt-0.5 font-mono text-lg font-bold text-zinc-800 dark:text-zinc-200 sm:text-xl">{{ $lanIp }}</div>
                    </div>
                </div>
            </div>
        </section>

        <!-- 11 Compact Steps -->
        <section class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs sm:p-6 dark:border-zinc-800 dark:bg-zinc-900">
            <h2 class="text-base font-bold text-zinc-900 dark:text-white">
                11 Langkah Pengaturan di Menu PS3
            </h2>
            <ol class="mt-4 grid gap-2.5 sm:grid-cols-2">
                @foreach ($ps3Steps as $item)
                    <li @class([
                        'flex items-start gap-3 rounded-xl border p-3',
                        'border-blue-300 bg-blue-50/70 sm:col-span-2 dark:border-blue-800/80 dark:bg-blue-950/35' => $item['step'] === 7,
                        'border-zinc-200/90 bg-zinc-50/60 dark:border-zinc-800 dark:bg-zinc-950/50' => $item['step'] !== 7,
                    ])>
                        <span @class([
                            'flex size-6 shrink-0 items-center justify-center rounded-md text-xs font-extrabold',
                            'bg-blue-600 text-white dark:bg-blue-500' => $item['step'] === 7,
                            'bg-zinc-200 text-zinc-800 dark:bg-zinc-800 dark:text-zinc-200' => $item['step'] !== 7,
                        ])>
                            {{ $item['step'] }}
                        </span>
                        <div>
                            <div class="text-xs font-bold text-zinc-900 sm:text-sm dark:text-white">
                                {{ $item['title'] }}
                            </div>
                            <p class="text-xs text-zinc-600 dark:text-zinc-400">
                                {{ $item['detail'] }}
                            </p>
                        </div>
                    </li>
                @endforeach
            </ol>
        </section>

        <!-- Download File PES 2018 PS3 (Google Drive) -->
        <section class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs sm:p-6 dark:border-zinc-800 dark:bg-zinc-900">
            <div class="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
                <div>
                    <div class="flex items-center gap-2">
                        <h2 class="text-base font-bold text-zinc-900 dark:text-white">
                            Download File PES 2018 PS3 (BLUS31612)
                        </h2>
                        <span class="rounded-full bg-blue-50 px-2.5 py-0.5 text-[11px] font-bold text-blue-700 dark:bg-blue-950 dark:text-blue-300">
                            Google Drive
                        </span>
                    </div>
                    <p class="mt-1 text-xs text-zinc-600 dark:text-zinc-300">
                        Unduh file game PES 2018 PS3 (.pkg) melalui Google Drive resmi jika Anda belum memiliki versi yang kompatibel dengan server ini.
                    </p>
                </div>

                <a
                    href="https://drive.google.com/drive/folders/1spXjDpRevSXuJ_uwj14ZPAeoX2FXeeY4?usp=sharing"
                    target="_blank"
                    rel="noopener noreferrer"
                    data-test="download-gdrive"
                    class="inline-flex shrink-0 items-center justify-center gap-2 rounded-xl bg-blue-600 px-4 py-2.5 text-xs font-bold text-white shadow-xs transition hover:bg-blue-500 dark:bg-blue-500 dark:hover:bg-blue-400"
                >
                    <flux:icon.arrow-down-tray class="size-4 shrink-0" />
                    <span>Buka Google Drive PES 2018</span>
                </a>
            </div>
        </section>
    </div>
</x-public-layout>
