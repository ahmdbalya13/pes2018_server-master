<div wire:poll.{{ $pollSeconds }}s="pollRefresh" class="flex h-full w-full flex-1 flex-col gap-6">
    <!-- Top Page Header + Preview Mode Switcher -->
    <x-server-page-header
        title="Beranda & Status Server"
        description="Pantauan langsung kesiapan server lokal PES 2018 (PS3), alamat IP DNS konsol, serta aktivitas pertandingan LAN."
    >
        <x-slot name="actions">
            @if ($isLiveMode)
                <span class="inline-flex items-center gap-1.5 rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 py-1.5 text-xs font-semibold text-emerald-700 dark:border-emerald-800/60 dark:bg-emerald-950/40 dark:text-emerald-300">
                    <span class="size-2 animate-pulse rounded-full bg-emerald-500"></span>
                    Live Auto-Refresh ({{ $pollSeconds }}d)
                </span>
            @else
                <!-- Pratinjau UI Front-End: Online vs Offline -->
                <div
                    class="inline-flex items-center rounded-lg border border-zinc-200 bg-zinc-100 p-1 text-xs dark:border-zinc-700 dark:bg-zinc-900"
                    role="group"
                    aria-label="Simulasi kondisi server"
                >
                    <span class="px-2 font-medium text-zinc-500 dark:text-zinc-400">Simulasi UI:</span>
                    <button
                        type="button"
                        wire:click="setPreviewMode('online')"
                        data-test="preview-online-btn"
                        @class([
                            'cursor-pointer rounded-md px-2.5 py-1 font-semibold transition',
                            'bg-emerald-600 text-white shadow-xs dark:bg-emerald-500 dark:text-zinc-950' => $previewMode === 'online',
                            'text-zinc-600 hover:text-zinc-900 dark:text-zinc-400 dark:hover:text-white' => $previewMode !== 'online',
                        ])
                    >
                        Server Hidup
                    </button>
                    <button
                        type="button"
                        wire:click="setPreviewMode('offline')"
                        data-test="preview-offline-btn"
                        @class([
                            'cursor-pointer rounded-md px-2.5 py-1 font-semibold transition',
                            'bg-rose-600 text-white shadow-xs dark:bg-rose-500 dark:text-white' => $previewMode === 'offline',
                            'text-zinc-600 hover:text-zinc-900 dark:text-zinc-400 dark:hover:text-white' => $previewMode !== 'offline',
                        ])
                    >
                        Server Mati
                    </button>
                </div>
            @endif

            <flux:button
                variant="filled"
                size="sm"
                icon="arrow-path"
                wire:click="refreshStatus"
                data-test="refresh-status-btn"
                class="cursor-pointer"
            >
                Segarkan
            </flux:button>
        </x-slot>
    </x-server-page-header>

    <!-- ROW 1: Main Status Hero Banner + Primary DNS PS3 Quick Copy Card -->
    <div class="grid gap-5 xl:grid-cols-12">
        <!-- Main Status Banner (8 cols on XL) -->
        @if ($server['is_online'])
            <section class="relative overflow-hidden rounded-2xl border border-emerald-200 bg-gradient-to-br from-emerald-50/90 via-white to-white p-6 shadow-xs xl:col-span-8 dark:border-emerald-900/60 dark:from-emerald-950/40 dark:via-zinc-900 dark:to-zinc-900">
                <div class="flex flex-col justify-between gap-6">
                    <div class="space-y-3">
                        <div class="flex flex-wrap items-center justify-between gap-2">
                            <span class="inline-flex items-center gap-2 rounded-full border border-emerald-300/80 bg-emerald-100/80 px-3 py-1 text-xs font-bold tracking-wide text-emerald-800 uppercase dark:border-emerald-800 dark:bg-emerald-950/80 dark:text-emerald-300">
                                <span class="relative flex size-2.5">
                                    <span class="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-75"></span>
                                    <span class="relative inline-flex size-2.5 rounded-full bg-emerald-500"></span>
                                </span>
                                Server Siap Digunakan
                            </span>

                            <span class="inline-flex items-center gap-1.5 text-xs text-zinc-500 dark:text-zinc-400">
                                <flux:icon.clock class="size-3.5" />
                                Dicek pukul {{ $server['last_checked'] }} • Aktif {{ $server['uptime_label'] }}
                            </span>
                        </div>

                        <div>
                            <h2 class="text-xl font-bold tracking-tight text-zinc-900 sm:text-2xl dark:text-white">
                                Seluruh Layanan Server PES 2018 Berjalan Normal
                            </h2>
                            <p class="mt-1.5 text-sm leading-relaxed text-zinc-600 dark:text-zinc-300">
                                Konsol PS3 di jaringan LAN <strong>{{ $server['rental_name'] }}</strong> sudah dapat masuk ke menu <strong>Online → Friendly Match</strong> untuk membuat room dan bertanding 1v1 tanpa login akun PSN.
                            </p>
                        </div>

                        <!-- Server Power Controls (When Online — Super Admin Only) -->
                        @if (auth()->user()?->isSuperAdmin())
                            <div class="flex flex-wrap items-center gap-2.5 pt-1">
                                <flux:button
                                    variant="subtle"
                                    size="sm"
                                    icon="arrow-path"
                                    wire:click="confirmPowerAction('restart')"
                                    data-test="power-restart-btn"
                                    class="cursor-pointer border border-zinc-200 bg-white dark:border-zinc-700 dark:bg-zinc-800"
                                >
                                    Restart Server
                                </flux:button>

                                <flux:button
                                    variant="danger"
                                    size="sm"
                                    icon="stop"
                                    wire:click="confirmPowerAction('stop')"
                                    data-test="power-stop-btn"
                                    class="cursor-pointer"
                                >
                                    Matikan Server
                                </flux:button>
                            </div>
                        @else
                            <div class="pt-1">
                                <span class="inline-flex items-center gap-1.5 rounded-lg border border-emerald-200/80 bg-white/80 px-3 py-1.5 text-xs font-medium text-zinc-600 dark:border-emerald-900/50 dark:bg-zinc-900/80 dark:text-zinc-300">
                                    <flux:icon.shield-check class="size-3.5 text-emerald-600 dark:text-emerald-400" />
                                    Akses Admin: Tombol <strong>Nyalakan Server</strong> otomatis muncul di sini apabila server mati mendadak.
                                </span>
                            </div>
                        @endif
                    </div>

                    <!-- Game Target & Enabled Modes Pills -->
                    <div class="flex flex-col gap-3 border-t border-emerald-200/70 pt-4 sm:flex-row sm:items-center sm:justify-between dark:border-emerald-900/40">
                        <div class="text-xs text-zinc-600 dark:text-zinc-400">
                            <span class="font-semibold text-zinc-800 dark:text-zinc-200">{{ $server['game_title'] }}</span>
                            <span class="mx-1">•</span>
                            <span>{{ $server['game_edition'] }}</span>
                        </div>

                        <div class="flex flex-wrap items-center gap-1.5">
                            @foreach ($server['modes'] as $mode)
                                @if ($mode['enabled'])
                                    <span class="inline-flex items-center gap-1 rounded-md border border-emerald-200 bg-white px-2 py-0.5 text-xs font-medium text-emerald-700 dark:border-emerald-800/60 dark:bg-zinc-800 dark:text-emerald-300">
                                        <flux:icon.check-circle class="size-3.5" />
                                        {{ $mode['label'] }}
                                    </span>
                                @else
                                    <span class="inline-flex items-center gap-1 rounded-md border border-zinc-200 bg-zinc-100/80 px-2 py-0.5 text-xs text-zinc-500 dark:border-zinc-700 dark:bg-zinc-800/60 dark:text-zinc-400">
                                        {{ $mode['label'] }} (Tahap Lanjut)
                                    </span>
                                @endif
                            @endforeach
                        </div>
                    </div>
                </div>
            </section>
        @else
            <section class="relative overflow-hidden rounded-2xl border border-rose-200 bg-gradient-to-br from-rose-50/95 via-white to-white p-6 shadow-xs xl:col-span-8 dark:border-rose-900/70 dark:from-rose-950/40 dark:via-zinc-900 dark:to-zinc-900">
                <div class="flex flex-col justify-between gap-5">
                    <div class="space-y-3">
                        <div class="flex flex-wrap items-center justify-between gap-2">
                            <span class="inline-flex items-center gap-2 rounded-full border border-rose-300 bg-rose-100 px-3 py-1 text-xs font-bold tracking-wide text-rose-800 uppercase dark:border-rose-800 dark:bg-rose-950/90 dark:text-rose-300">
                                <span class="size-2.5 rounded-full bg-rose-600 dark:bg-rose-500"></span>
                                Server Mati / Tidak Terjangkau
                            </span>

                            <span class="inline-flex items-center gap-1.5 text-xs text-zinc-500 dark:text-zinc-400">
                                <flux:icon.clock class="size-3.5" />
                                Percobaan cek terakhir pukul {{ $server['last_checked'] }}
                            </span>
                        </div>

                        <div>
                            <h2 class="text-xl font-bold tracking-tight text-zinc-900 sm:text-2xl dark:text-white">
                                Mesin Server PES 2018 Belum Menyala
                            </h2>
                            <p class="mt-1.5 text-sm leading-relaxed text-zinc-600 dark:text-zinc-300">
                                Panel website ini tetap aktif, tetapi belum dapat terhubung ke program utama server PS3. Selama server mati, konsol PS3 tidak bisa masuk ke lobi Online LAN.
                            </p>
                        </div>

                        <!-- Big One-Click Start Button (When Offline) -->
                        <div class="flex flex-wrap items-center gap-3 pt-1">
                            <button
                                type="button"
                                wire:click="startServer"
                                wire:loading.attr="disabled"
                                wire:target="startServer"
                                data-test="power-start-btn"
                                class="inline-flex cursor-pointer items-center gap-2 rounded-xl bg-emerald-600 px-4 py-2.5 text-sm font-bold text-white shadow-xs transition hover:bg-emerald-500 disabled:opacity-60 dark:bg-emerald-500 dark:text-zinc-950 dark:hover:bg-emerald-400"
                            >
                                <flux:icon.play class="size-4" />
                                <span wire:loading.remove wire:target="startServer">Nyalakan Server PES 2018</span>
                                <span wire:loading wire:target="startServer">Menyalakan Server...</span>
                            </button>
                        </div>
                    </div>

                    <!-- Plain-Language Action Steps for Non-Technical Operator -->
                    <div class="rounded-xl border border-rose-200/80 bg-white/90 p-4 dark:border-rose-900/50 dark:bg-zinc-950/70">
                        <div class="flex items-center gap-2 text-xs font-bold tracking-wider text-rose-700 uppercase dark:text-rose-300">
                            <flux:icon.wrench-screwdriver class="size-4" />
                            Langkah Penanganan Cepat Operator
                        </div>
                        <ol class="mt-2 list-inside list-decimal space-y-1 text-xs leading-relaxed text-zinc-700 dark:text-zinc-300">
                            <li>Klik tombol hijau <strong>Nyalakan Server PES 2018</strong> di atas untuk menghidupkan mesin server langsung dari panel ini.</li>
                            <li>Jika di server Ubuntu/VPS pertama kali, pastikan teknisi sudah menjalankan <code>sudo bash back-end/setup_power_ubuntu.sh</code> satu kali.</li>
                            <li>Selama server sedang dirawat, pelanggan tetap bisa bermain <strong>Offline 2 Stik</strong> seperti biasa.</li>
                        </ol>
                    </div>
                </div>
            </section>
        @endif

        <!-- Primary DNS PS3 Card with One-Click Copy (4 cols on XL) -->
        <section
            x-data="{
                copied: false,
                copyIp(ip) {
                    if (navigator.clipboard) {
                        navigator.clipboard.writeText(ip);
                        this.copied = true;
                        setTimeout(() => this.copied = false, 2000);
                    }
                }
            }"
            class="flex flex-col justify-between rounded-2xl border border-zinc-200 bg-white p-6 shadow-xs xl:col-span-4 dark:border-zinc-800 dark:bg-zinc-900"
        >
            <div class="space-y-4">
                <div class="flex items-center justify-between gap-2">
                    <span class="text-xs font-bold tracking-wider text-zinc-500 uppercase dark:text-zinc-400">
                        Pengaturan DNS di PS3
                    </span>
                    <span class="inline-flex items-center gap-1 rounded-md bg-zinc-100 px-2 py-0.5 text-[11px] font-medium text-zinc-700 dark:bg-zinc-800 dark:text-zinc-300">
                        <flux:icon.wifi class="size-3" />
                        LAN Lokal
                    </span>
                </div>

                <div class="rounded-xl border border-zinc-200 bg-zinc-50 p-4 dark:border-zinc-700/80 dark:bg-zinc-950">
                    <div class="text-xs font-medium text-zinc-500 dark:text-zinc-400">
                        Primary DNS (IP Server)
                    </div>
                    <div class="mt-1 flex items-center justify-between gap-3">
                        <span class="font-mono text-2xl font-extrabold tracking-tight text-emerald-600 sm:text-3xl dark:text-emerald-400">
                            {{ $server['lan_ip'] }}
                        </span>

                        <button
                            type="button"
                            x-on:click="copyIp('{{ $server['lan_ip'] }}')"
                            class="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-zinc-300 bg-white px-2.5 py-1.5 text-xs font-semibold text-zinc-700 shadow-2xs transition hover:bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-200 dark:hover:bg-zinc-700"
                        >
                            <template x-if="!copied">
                                <span class="inline-flex items-center gap-1">
                                    <flux:icon.clipboard-document class="size-3.5" />
                                    Salin
                                </span>
                            </template>
                            <template x-if="copied">
                                <span class="inline-flex items-center gap-1 text-emerald-600 dark:text-emerald-400">
                                    <flux:icon.check class="size-3.5" />
                                    Tersalin
                                </span>
                            </template>
                        </button>
                    </div>
                </div>

                <div class="grid grid-cols-2 gap-2.5 text-xs">
                    <div class="rounded-lg border border-zinc-200/80 px-3 py-2 dark:border-zinc-800">
                        <div class="text-zinc-500 dark:text-zinc-400">Secondary DNS</div>
                        <div class="mt-0.5 font-mono font-bold text-zinc-900 dark:text-white">{{ $server['secondary_dns'] }}</div>
                    </div>
                    <div class="rounded-lg border border-zinc-200/80 px-3 py-2 dark:border-zinc-800">
                        <div class="text-zinc-500 dark:text-zinc-400">Port Panel Web</div>
                        <div class="mt-0.5 font-mono font-bold text-zinc-900 dark:text-white">:{{ $server['dashboard_port'] }}</div>
                    </div>
                </div>
            </div>

            <div class="mt-4 flex items-center justify-between border-t border-zinc-100 pt-3 text-xs dark:border-zinc-800">
                <span class="text-zinc-500 dark:text-zinc-400">Butuh cara menyetel di PS3?</span>
                <a
                    href="{{ route('guide') }}"
                    wire:navigate
                    class="font-semibold text-emerald-600 hover:underline dark:text-emerald-400"
                >
                    Lihat Panduan →
                </a>
            </div>
        </section>
    </div>

    <!-- ROW 2: 4 Quick KPI Summary Cards -->
    <div class="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <!-- KPI 1: Connected PS3 -->
        <a
            href="{{ route('lobbies') }}"
            wire:navigate
            class="group rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs transition hover:border-emerald-300 dark:border-zinc-800 dark:bg-zinc-900 dark:hover:border-emerald-800"
        >
            <div class="flex items-center justify-between">
                <span class="text-xs font-semibold text-zinc-500 dark:text-zinc-400">Konsol PS3 Online</span>
                <div class="flex size-9 items-center justify-center rounded-xl bg-emerald-50 text-emerald-600 dark:bg-emerald-950/60 dark:text-emerald-400">
                    <flux:icon.tv class="size-5" />
                </div>
            </div>
            <div class="mt-3 flex items-baseline gap-2">
                <span class="text-3xl font-extrabold tracking-tight text-zinc-900 dark:text-white">
                    {{ $stats['connected_ps3'] }}
                </span>
                <span class="text-xs font-medium text-zinc-500 dark:text-zinc-400">konsol</span>
            </div>
            <p class="mt-2 text-xs text-zinc-500 group-hover:text-emerald-600 dark:text-zinc-400 dark:group-hover:text-emerald-400">
                {{ $server['is_online'] ? 'Terhubung ke Gate TCP 12000 →' : 'Menunggu server dinyalakan' }}
            </p>
        </a>

        <!-- KPI 2: Active Rooms -->
        <a
            href="{{ route('lobbies') }}"
            wire:navigate
            class="group rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs transition hover:border-sky-300 dark:border-zinc-800 dark:bg-zinc-900 dark:hover:border-sky-800"
        >
            <div class="flex items-center justify-between">
                <span class="text-xs font-semibold text-zinc-500 dark:text-zinc-400">Room Lobi Aktif</span>
                <div class="flex size-9 items-center justify-center rounded-xl bg-sky-50 text-sky-600 dark:bg-sky-950/60 dark:text-sky-400">
                    <flux:icon.signal class="size-5" />
                </div>
            </div>
            <div class="mt-3 flex items-baseline gap-2">
                <span class="text-3xl font-extrabold tracking-tight text-zinc-900 dark:text-white">
                    {{ $stats['active_rooms'] }}
                </span>
                <span class="text-xs font-medium text-zinc-500 dark:text-zinc-400">room</span>
            </div>
            <p class="mt-2 text-xs text-zinc-500 dark:text-zinc-400">
                @if ($server['is_online'])
                    {{ $stats['waiting_rooms'] }} room sedang menunggu lawan
                @else
                    Tidak ada lobi aktif
                @endif
            </p>
        </a>

        <!-- KPI 3: Matches in Progress -->
        <div class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs dark:border-zinc-800 dark:bg-zinc-900">
            <div class="flex items-center justify-between">
                <span class="text-xs font-semibold text-zinc-500 dark:text-zinc-400">Pertandingan Berjalan</span>
                <div class="flex size-9 items-center justify-center rounded-xl bg-amber-50 text-amber-600 dark:bg-amber-950/60 dark:text-amber-400">
                    <flux:icon.trophy class="size-5" />
                </div>
            </div>
            <div class="mt-3 flex items-baseline gap-2">
                <span class="text-3xl font-extrabold tracking-tight text-zinc-900 dark:text-white">
                    {{ $stats['active_matches'] }}
                </span>
                <span class="text-xs font-medium text-zinc-500 dark:text-zinc-400">laga 1v1</span>
            </div>
            <p class="mt-2 text-xs text-zinc-500 dark:text-zinc-400">
                {{ $server['is_online'] ? 'Pertandingan P2P antar-PS3 di LAN' : 'Tidak ada pertandingan aktif' }}
            </p>
        </div>

        <!-- KPI 4: Saved Rental Profiles -->
        <a
            href="{{ route('players') }}"
            wire:navigate
            class="group rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs transition hover:border-violet-300 dark:border-zinc-800 dark:bg-zinc-900 dark:hover:border-violet-800"
        >
            <div class="flex items-center justify-between">
                <span class="text-xs font-semibold text-zinc-500 dark:text-zinc-400">Profil Pemain Rental</span>
                <div class="flex size-9 items-center justify-center rounded-xl bg-violet-50 text-violet-600 dark:bg-violet-950/60 dark:text-violet-400">
                    <flux:icon.users class="size-5" />
                </div>
            </div>
            <div class="mt-3 flex items-baseline gap-2">
                <span class="text-3xl font-extrabold tracking-tight text-zinc-900 dark:text-white">
                    {{ $stats['saved_profiles'] }}
                </span>
                <span class="text-xs font-medium text-zinc-500 dark:text-zinc-400">pemain</span>
            </div>
            <p class="mt-2 text-xs text-zinc-500 group-hover:text-violet-600 dark:text-zinc-400 dark:group-hover:text-violet-400">
                Tersimpan di database lokal →
            </p>
        </a>
    </div>

    <!-- ROW 3: 5 Core Services Health Indicator Grid -->
    <section class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs sm:p-6 dark:border-zinc-800 dark:bg-zinc-900">
        <div class="flex flex-col gap-1 sm:flex-row sm:items-center sm:justify-between">
            <div>
                <h3 class="text-base font-bold text-zinc-900 dark:text-white">
                    Kesehatan 5 Layanan Inti Server
                </h3>
                <p class="text-xs text-zinc-500 dark:text-zinc-400">
                    Semua lampu di bawah harus berwarna <strong>Hijau (Normal)</strong> agar PS3 dapat login dan bertanding tanpa kendala.
                </p>
            </div>

            <span class="mt-2 inline-flex w-fit items-center gap-1.5 rounded-full border border-zinc-200 bg-zinc-50 px-3 py-1 text-xs font-medium text-zinc-700 sm:mt-0 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-300">
                @php
                    $onlineCount = collect($services)->where('online', true)->count();
                @endphp
                <span @class([
                    'size-2 rounded-full',
                    'bg-emerald-500' => $onlineCount === count($services),
                    'bg-rose-500' => $onlineCount === 0,
                    'bg-amber-500' => $onlineCount > 0 && $onlineCount < count($services),
                ])></span>
                {{ $onlineCount }} / {{ count($services) }} Layanan Aktif
            </span>
        </div>

        <div class="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5">
            @foreach ($services as $svc)
                <div @class([
                    'flex flex-col justify-between rounded-xl border p-4 transition',
                    'border-zinc-200 bg-zinc-50/70 dark:border-zinc-800 dark:bg-zinc-950/60' => $svc['online'],
                    'border-rose-200 bg-rose-50/50 dark:border-rose-900/60 dark:bg-rose-950/20' => ! $svc['online'],
                ])>
                    <div>
                        <div class="flex items-center justify-between gap-2">
                            <span class="rounded-md bg-zinc-200/70 px-2 py-0.5 font-mono text-[11px] font-semibold text-zinc-700 dark:bg-zinc-800 dark:text-zinc-300">
                                {{ $svc['port'] }}
                            </span>

                            @if ($svc['online'])
                                <span class="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2 py-0.5 text-[11px] font-bold text-emerald-700 dark:text-emerald-300">
                                    <span class="size-1.5 rounded-full bg-emerald-500"></span>
                                    {{ $svc['status_label'] }}
                                </span>
                            @else
                                <span class="inline-flex items-center gap-1 rounded-full bg-rose-500/15 px-2 py-0.5 text-[11px] font-bold text-rose-700 dark:text-rose-300">
                                    <span class="size-1.5 rounded-full bg-rose-500"></span>
                                    {{ $svc['status_label'] }}
                                </span>
                            @endif
                        </div>

                        <div class="mt-3 text-sm font-bold text-zinc-900 dark:text-white">
                            {{ $svc['name'] }}
                        </div>
                        <p class="mt-1 text-xs leading-relaxed text-zinc-600 dark:text-zinc-400">
                            {{ $svc['description'] }}
                        </p>
                    </div>
                </div>
            @endforeach
        </div>
    </section>

    <!-- ROW 4: Active Rooms Quick Glance + Recent Alerts / Events -->
    <div class="grid gap-5 lg:grid-cols-2">
        <!-- Left: Active Rooms Quick Glance -->
        <section class="flex flex-col justify-between rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs sm:p-6 dark:border-zinc-800 dark:bg-zinc-900">
            <div>
                <div class="flex items-center justify-between gap-2">
                    <div>
                        <h3 class="text-base font-bold text-zinc-900 dark:text-white">
                            Pantauan Cepat Room Lobi
                        </h3>
                        <p class="text-xs text-zinc-500 dark:text-zinc-400">
                            Cuplikan kamar pertandingan Friendly Match (1v1) saat ini.
                        </p>
                    </div>

                    <flux:button variant="ghost" size="sm" :href="route('lobbies')" wire:navigate>
                        Detail Lobi →
                    </flux:button>
                </div>

                <div class="mt-4 space-y-3">
                    @forelse ($activeRooms as $room)
                        <div class="rounded-xl border border-zinc-200 bg-zinc-50/70 p-4 dark:border-zinc-800 dark:bg-zinc-950/60">
                            <div class="flex flex-wrap items-center justify-between gap-2">
                                <div class="flex items-center gap-2">
                                    <span class="rounded-md bg-zinc-200 px-2 py-0.5 font-mono text-xs font-bold text-zinc-800 dark:bg-zinc-800 dark:text-zinc-200">
                                        #{{ $room['room_id'] }}
                                    </span>
                                    <span class="text-sm font-bold text-zinc-900 dark:text-white">
                                        {{ $room['room_name'] }}
                                    </span>
                                </div>

                                @if ($room['status'] === 'playing')
                                    <span class="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-xs font-semibold text-emerald-700 dark:text-emerald-300">
                                        <span class="size-1.5 rounded-full bg-emerald-500"></span>
                                        {{ $room['status_label'] }}
                                    </span>
                                @else
                                    <span class="inline-flex items-center gap-1 rounded-full bg-amber-500/15 px-2.5 py-0.5 text-xs font-semibold text-amber-700 dark:text-amber-300">
                                        <span class="size-1.5 rounded-full bg-amber-500"></span>
                                        {{ $room['status_label'] }}
                                    </span>
                                @endif
                            </div>

                            <div class="mt-3 grid items-center gap-2 rounded-lg border border-zinc-200/80 bg-white px-3 py-2.5 text-xs sm:grid-cols-7 dark:border-zinc-800 dark:bg-zinc-900">
                                <div class="font-semibold text-zinc-800 sm:col-span-3 dark:text-zinc-200">
                                    {{ $room['home_player'] }}
                                </div>
                                <div class="text-center font-extrabold tracking-widest text-zinc-400 uppercase sm:col-span-1">
                                    VS
                                </div>
                                <div class="sm:col-span-3 sm:text-end">
                                    @if ($room['away_player'])
                                        <span class="font-semibold text-zinc-800 dark:text-zinc-200">{{ $room['away_player'] }}</span>
                                    @else
                                        <span class="italic text-zinc-400 dark:text-zinc-500">Menunggu pemain ke-2...</span>
                                    @endif
                                </div>
                            </div>
                        </div>
                    @empty
                        <div class="flex flex-col items-center justify-center rounded-xl border border-dashed border-zinc-300 bg-zinc-50/50 px-4 py-8 text-center dark:border-zinc-700/80 dark:bg-zinc-950/40">
                            <flux:icon.tv class="size-8 text-zinc-400 dark:text-zinc-500" />
                            <div class="mt-2 text-sm font-semibold text-zinc-800 dark:text-zinc-200">
                                Belum Ada Room Pertandingan Aktif
                            </div>
                            <p class="mt-1 max-w-sm text-xs text-zinc-500 dark:text-zinc-400">
                                {{ $server['is_online']
                                    ? 'Room akan muncul otomatis di sini saat pemain PS3 membuat kamar di menu Friendly Match.'
                                    : 'Nyalakan mesin server PES 2018 terlebih dahulu agar konsol PS3 dapat membuat room.' }}
                            </p>
                        </div>
                    @endforelse
                </div>
            </div>
        </section>

        <!-- Right: Recent Activity & Plain-Language Alerts -->
        <section class="flex flex-col justify-between rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs sm:p-6 dark:border-zinc-800 dark:bg-zinc-900">
            <div>
                <div class="flex items-center justify-between gap-2">
                    <div>
                        <h3 class="text-base font-bold text-zinc-900 dark:text-white">
                            Catatan Aktivitas & Peringatan
                        </h3>
                        <p class="text-xs text-zinc-500 dark:text-zinc-400">
                            Ringkasan kejadian terbaru dalam bahasa yang mudah dipahami operator.
                        </p>
                    </div>

                    <flux:button variant="ghost" size="sm" :href="route('logs')" wire:navigate>
                        Semua Log →
                    </flux:button>
                </div>

                <div class="mt-4 space-y-3">
                    @foreach ($recentAlerts as $alert)
                        <div @class([
                            'rounded-xl border p-3.5',
                            'border-emerald-200/80 bg-emerald-50/50 dark:border-emerald-900/50 dark:bg-emerald-950/20' => $alert['level'] === 'success',
                            'border-zinc-200 bg-zinc-50/70 dark:border-zinc-800 dark:bg-zinc-950/60' => $alert['level'] === 'info',
                            'border-amber-200/80 bg-amber-50/60 dark:border-amber-900/50 dark:bg-amber-950/20' => $alert['level'] === 'warning',
                            'border-rose-200 bg-rose-50/70 dark:border-rose-900/60 dark:bg-rose-950/30' => $alert['level'] === 'danger',
                        ])>
                            <div class="flex items-start justify-between gap-3">
                                <div class="flex items-start gap-2.5">
                                    @if ($alert['level'] === 'success')
                                        <flux:icon.check-circle class="mt-0.5 size-4 shrink-0 text-emerald-600 dark:text-emerald-400" />
                                    @elseif ($alert['level'] === 'warning')
                                        <flux:icon.exclamation-triangle class="mt-0.5 size-4 shrink-0 text-amber-600 dark:text-amber-400" />
                                    @elseif ($alert['level'] === 'danger')
                                        <flux:icon.x-circle class="mt-0.5 size-4 shrink-0 text-rose-600 dark:text-rose-400" />
                                    @else
                                        <flux:icon.information-circle class="mt-0.5 size-4 shrink-0 text-sky-600 dark:text-sky-400" />
                                    @endif

                                    <div>
                                        <div class="text-xs font-bold text-zinc-900 sm:text-sm dark:text-white">
                                            {{ $alert['title'] }}
                                        </div>
                                        <p class="mt-0.5 text-xs leading-relaxed text-zinc-600 dark:text-zinc-400">
                                            {{ $alert['summary'] }}
                                        </p>
                                    </div>
                                </div>

                                <span class="shrink-0 text-[11px] font-medium text-zinc-500 dark:text-zinc-400">
                                    {{ $alert['time'] }}
                                </span>
                            </div>
                        </div>
                    @endforeach
                </div>
            </div>
        </section>
    </div>

    <!-- Safety Confirmation Modal for Stop / Restart (Super Admin Only) -->
    @if (auth()->user()?->isSuperAdmin())
        <flux:modal
            name="power-confirm-modal"
            class="max-w-md md:min-w-md"
            wire:model="showPowerModal"
        >
            <div class="space-y-5">
                <div class="space-y-2">
                    <flux:heading size="lg">
                        {{ $pendingPowerAction === 'stop' ? 'Matikan Mesin Server PES 2018?' : 'Restart Mesin Server PES 2018?' }}
                    </flux:heading>
                    <flux:text>
                        @if ($pendingPowerAction === 'stop')
                            Seluruh layanan port PS3 (DNS, Login Web, dan Lobi Room) akan dihentikan. Panel website ini tetap aktif sehingga Anda bisa menyalakannya kembali kapan saja.
                        @else
                            Server akan dimatikan sejenak lalu dinyalakan ulang secara otomatis (proses sekitar 2–4 detik).
                        @endif
                    </flux:text>
                </div>

                @if (($stats['connected_ps3'] ?? 0) > 0 || ($stats['active_matches'] ?? 0) > 0)
                    <div class="rounded-xl border border-amber-300 bg-amber-50 p-3.5 text-xs leading-relaxed text-amber-950 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-200">
                        <strong>Peringatan Sesi Aktif:</strong> Saat ini terdeteksi <strong>{{ $stats['connected_ps3'] }} konsol PS3 online</strong> dan <strong>{{ $stats['active_matches'] }} pertandingan berjalan</strong>. Melanjutkan aksi ini akan memutus koneksi lobi mereka.
                    </div>
                @endif

                <div class="flex justify-end gap-2.5">
                    <flux:button type="button" variant="ghost" wire:click="closePowerModal" class="cursor-pointer">
                        Batal
                    </flux:button>

                    <flux:button
                        type="button"
                        :variant="$pendingPowerAction === 'stop' ? 'danger' : 'primary'"
                        wire:click="executeConfirmedPowerAction"
                        data-test="confirm-power-action-btn"
                        class="cursor-pointer"
                    >
                        {{ $pendingPowerAction === 'stop' ? 'Ya, Matikan Server' : 'Ya, Restart Sekarang' }}
                    </flux:button>
                </div>
            </div>
        </flux:modal>
    @endif
</div>
