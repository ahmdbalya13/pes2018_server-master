@php
    $lanIp = app(\App\Services\PesServerDataService::class)->getPrimaryDnsIp();
    $dashboardPort = config('services.pes_server.dashboard_port', 8080);

    $ps3Steps = [
        ['step' => 1, 'title' => 'Network Settings', 'detail' => 'Settings → Network Settings.'],
        ['step' => 2, 'title' => 'Internet Connection Settings', 'detail' => 'Pilih Internet Connection Settings → OK.'],
        ['step' => 3, 'title' => 'Metode: Custom', 'detail' => 'Pilih Custom.'],
        ['step' => 4, 'title' => 'Kabel LAN / Wi-Fi', 'detail' => 'Pilih Wired Connection (disarankan) atau Wireless.'],
        ['step' => 5, 'title' => 'IP Address: Automatic', 'detail' => 'Pilih Automatic.'],
        ['step' => 6, 'title' => 'DHCP Host Name: Do Not Set', 'detail' => 'Pilih Do Not Set.'],
        ['step' => 7, 'title' => 'DNS Setting: Manual (WAJIB)', 'detail' => "Primary DNS: {$lanIp} • Secondary DNS: {$lanIp}"],
        ['step' => 8, 'title' => 'MTU: Automatic', 'detail' => 'Pilih Automatic.'],
        ['step' => 9, 'title' => 'Proxy Server: Do Not Use', 'detail' => 'Pilih Do Not Use.'],
        ['step' => 10, 'title' => 'UPnP: Enable', 'detail' => 'Pilih Enable.'],
        ['step' => 11, 'title' => 'Simpan & Buka PES 2018', 'detail' => 'Tekan X untuk menyimpan, lalu buka menu Online PES 2018.'],
    ];

    $portReferences = [
        ['service' => 'DNS Redirector', 'proto' => 'UDP & TCP 53'],
        ['service' => 'Web NTL Login PS3', 'proto' => 'TCP 80'],
        ['service' => 'HTTPS Probe PS3', 'proto' => 'TCP 443'],
        ['service' => 'Gate Utama NCL', 'proto' => 'TCP 12000'],
        ['service' => 'STUN & GameRelay P2P', 'proto' => 'UDP 3478, 3479 & 5740'],
        ['service' => 'Traffic Stik P2P PS3', 'proto' => 'UDP 3658, 5730, 5731'],
        ['service' => 'Internal API Python', 'proto' => 'TCP 5739'],
        ['service' => 'Web Dashboard', 'proto' => "TCP {$dashboardPort}"],
    ];
@endphp

<x-layouts::app :title="__('Panduan DNS PS3')">
    <div class="flex h-full w-full flex-1 flex-col gap-5">
        <x-server-page-header
            title="Panduan DNS & Port Jaringan"
            badge="BLUS31612 • Patch 1.05.02"
        />

        <!-- Quick DNS Copy Banner -->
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
            class="rounded-2xl border border-blue-200 bg-blue-50/70 p-5 shadow-2xs dark:border-blue-800/80 dark:bg-blue-950/35"
        >
            <div class="flex flex-wrap items-center justify-between gap-3">
                <div class="text-sm font-bold text-zinc-900 dark:text-white">
                    Pengaturan Manual DNS di Konsol PS3
                </div>

                <div class="flex flex-wrap items-center gap-2.5">
                    <div class="rounded-xl border border-blue-200 bg-white px-3.5 py-2 dark:border-blue-800/70 dark:bg-zinc-950">
                        <div class="text-[11px] font-medium text-zinc-500 dark:text-zinc-400">Primary DNS</div>
                        <div class="flex items-center gap-2">
                            <span class="font-mono text-lg font-extrabold text-blue-600 dark:text-blue-400">{{ $lanIp }}</span>
                            <button
                                type="button"
                                x-on:click="copyDns('{{ $lanIp }}')"
                                class="cursor-pointer rounded border border-zinc-200 bg-zinc-50 px-2 py-0.5 text-[11px] font-semibold text-zinc-700 hover:bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-200"
                            >
                                <span x-show="!copied">Salin</span>
                                <span x-show="copied" x-cloak class="text-blue-600 dark:text-blue-400">Tersalin</span>
                            </button>
                        </div>
                    </div>

                    <div class="rounded-xl border border-zinc-200 bg-white px-3.5 py-2 dark:border-zinc-800 dark:bg-zinc-950">
                        <div class="text-[11px] font-medium text-zinc-500 dark:text-zinc-400">Secondary DNS</div>
                        <div class="font-mono text-lg font-bold text-zinc-800 dark:text-zinc-200">{{ $lanIp }}</div>
                    </div>
                </div>
            </div>
        </section>

        <!-- Main Grid: 11 Steps + Port Reference -->
        <div class="grid gap-5 xl:grid-cols-12">
            <section class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs xl:col-span-7 dark:border-zinc-800 dark:bg-zinc-900">
                <h2 class="text-sm font-bold text-zinc-900 dark:text-white">
                    11 Langkah Pengaturan DNS PS3
                </h2>

                <ol class="mt-3.5 grid gap-2.5 sm:grid-cols-2">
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
                                <div class="text-xs font-bold text-zinc-900 dark:text-white">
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

            <section class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs xl:col-span-5 dark:border-zinc-800 dark:bg-zinc-900">
                <h2 class="text-sm font-bold text-zinc-900 dark:text-white">
                    Referensi Port Firewall Server
                </h2>

                <div class="mt-3.5 divide-y divide-zinc-100 dark:divide-zinc-800">
                    @foreach ($portReferences as $pt)
                        <div class="flex items-center justify-between gap-2 py-2.5 first:pt-0 last:pb-0">
                            <span class="text-xs font-semibold text-zinc-800 dark:text-zinc-200">{{ $pt['service'] }}</span>
                            <span class="rounded bg-blue-50 px-2 py-0.5 font-mono text-[11px] font-bold text-blue-700 dark:bg-blue-950/60 dark:text-blue-300">
                                {{ $pt['proto'] }}
                            </span>
                        </div>
                    @endforeach
                </div>
            </section>
        </div>

        <!-- Download File PES 2018 PS3 (3 Part PKG) -->
        <section class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs dark:border-zinc-800 dark:bg-zinc-900">
            <h2 class="text-sm font-bold text-zinc-900 dark:text-white">
                Download File PES 2018 PS3 (3 Part PKG)
            </h2>
            <div class="mt-3.5 grid gap-3 sm:grid-cols-3">
                @foreach ([
                    ['label' => 'Download Part 1', 'file' => 'P3S18_Online_Part_01.pkg'],
                    ['label' => 'Download Part 2', 'file' => 'P3S18_Online_Part_02.pkg'],
                    ['label' => 'Download Part 3', 'file' => 'P3S18_Online_Part_03.pkg'],
                ] as $part)
                    <a
                        href="{{ asset('resource/'.$part['file']) }}"
                        download="{{ $part['file'] }}"
                        class="flex items-center justify-between gap-3 rounded-xl border border-blue-200 bg-blue-50/70 px-4 py-3 text-xs transition hover:border-blue-400 hover:bg-blue-100/70 dark:border-blue-900/70 dark:bg-blue-950/35 dark:hover:border-blue-700"
                    >
                        <div>
                            <div class="font-bold text-zinc-900 dark:text-white">{{ $part['label'] }}</div>
                            <div class="mt-0.5 font-mono text-[11px] text-zinc-600 dark:text-zinc-300">{{ $part['file'] }}</div>
                        </div>
                        <flux:icon.arrow-down-tray class="size-4 shrink-0 text-blue-600 dark:text-blue-400" />
                    </a>
                @endforeach
            </div>
        </section>
    </div>
</x-layouts::app>
