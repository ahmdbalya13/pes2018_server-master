<div wire:poll.{{ $pollSeconds }}s="pollRefresh" class="flex h-full w-full flex-1 flex-col gap-5">
    <!-- Top Page Header -->
    <x-server-page-header title="Status Server">
        <x-slot name="actions">
            @if ($isLiveMode)
                <span class="inline-flex items-center gap-2 rounded-full border border-emerald-300 bg-emerald-50 px-3 py-1.5 text-xs font-semibold text-emerald-800 shadow-2xs dark:border-emerald-700 dark:bg-emerald-950 dark:text-emerald-300">
                    <span class="relative flex size-2" aria-hidden="true">
                        <span class="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-75"></span>
                        <span class="relative inline-flex size-2 rounded-full bg-emerald-500"></span>
                    </span>
                    Auto-refresh {{ $pollSeconds }} dtk
                </span>
            @else
                <div
                    class="inline-flex items-center rounded-lg border border-zinc-200 bg-zinc-100 p-1 text-xs dark:border-zinc-700 dark:bg-zinc-900"
                    role="group"
                    aria-label="Simulasi kondisi server"
                >
                    <span class="px-2 font-medium text-zinc-600 dark:text-zinc-300">Simulasi UI:</span>
                    <button
                        type="button"
                        wire:click="setPreviewMode('online')"
                        data-test="preview-online-btn"
                        @class([
                            'cursor-pointer rounded-md px-2.5 py-1 font-semibold transition',
                            'bg-blue-600 text-white shadow-xs dark:bg-blue-500' => $previewMode === 'online',
                            'text-zinc-700 hover:text-zinc-900 dark:text-zinc-300 dark:hover:text-white' => $previewMode !== 'online',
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
                            'bg-blue-600 text-white shadow-xs dark:bg-blue-500' => $previewMode === 'offline',
                            'text-zinc-700 hover:text-zinc-900 dark:text-zinc-300 dark:hover:text-white' => $previewMode !== 'offline',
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

    <!-- ROW 1: Kondisi Server (Susun Vertikal) + Primary DNS PS3 (Satu Sumber Data) -->
    <div class="grid gap-4 xl:grid-cols-12">
        @if ($server['is_online'])
            <section class="rounded-2xl border border-emerald-300 bg-emerald-50/70 p-5 shadow-xs sm:p-6 xl:col-span-8 dark:border-emerald-800/80 dark:bg-emerald-950/35">
                <div class="flex flex-col gap-3.5">
                    <!-- 1. Status & Uptime -->
                    <div class="flex flex-wrap items-center justify-between gap-2">
                        <span class="inline-flex items-center gap-1.5 rounded-full border border-emerald-300 bg-emerald-100 px-3 py-1 text-xs font-bold tracking-wide text-emerald-900 uppercase dark:border-emerald-700 dark:bg-emerald-900/60 dark:text-emerald-200">
                            <flux:icon.check-circle class="size-3.5 text-emerald-600 dark:text-emerald-400" />
                            Server Siap Digunakan
                        </span>

                        <span class="inline-flex items-center gap-1.5 rounded-full border border-emerald-200/80 bg-white/80 px-2.5 py-0.5 text-xs font-medium text-zinc-700 dark:border-zinc-700 dark:bg-zinc-800/90 dark:text-zinc-200">
                            <flux:icon.clock class="size-3.5 text-emerald-600 dark:text-emerald-400" />
                            {{ $server['last_checked'] }} • {{ $server['uptime_phrase'] ?? $server['uptime_label'] }}
                        </span>
                    </div>

                    <!-- 2. Judul -->
                    <h2 class="text-xl font-extrabold tracking-tight text-zinc-900 sm:text-2xl dark:text-white">
                        Layanan Server PES 2018 Berjalan Normal
                    </h2>

                    <!-- 3. Info Game -->
                    <p class="text-xs font-medium text-zinc-600 dark:text-zinc-300">
                        {{ $server['game_title'] }} • {{ $server['game_edition'] }}
                    </p>

                    <!-- 4. Tombol Aksi (Vertikal di Bawah Info Game) -->
                    <div class="flex flex-wrap items-center gap-2.5 border-t border-emerald-200/70 pt-3.5 dark:border-emerald-900/60">
                        @if (auth()->user()?->isSuperAdmin())
                            <button
                                type="button"
                                wire:click="confirmPowerAction('restart')"
                                data-test="power-restart-btn"
                                class="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-indigo-300 bg-indigo-50 px-3 py-1.5 text-xs font-semibold text-indigo-800 shadow-2xs transition hover:bg-indigo-100 dark:border-indigo-700 dark:bg-indigo-950/70 dark:text-indigo-200 dark:hover:bg-indigo-900/70"
                            >
                                <flux:icon.arrow-path class="size-3.5 text-indigo-600 dark:text-indigo-400" />
                                Restart Server
                            </button>

                            <!-- Outline Merah untuk Matikan Server; merah penuh hanya di dialog konfirmasi -->
                            <button
                                type="button"
                                wire:click="confirmPowerAction('stop')"
                                data-test="power-stop-btn"
                                class="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-red-300 bg-red-50/60 px-3 py-1.5 text-xs font-semibold text-red-700 shadow-2xs transition hover:bg-red-100 dark:border-red-700 dark:bg-red-950/35 dark:text-red-300 dark:hover:bg-red-950/70"
                            >
                                <flux:icon.stop class="size-3.5" />
                                Matikan Server
                            </button>
                        @else
                            <span class="inline-flex items-center gap-1.5 rounded-lg border border-emerald-200 bg-emerald-50/70 px-3 py-1.5 text-xs font-medium text-emerald-900 dark:border-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-200">
                                <flux:icon.shield-check class="size-3.5 text-emerald-600 dark:text-emerald-400" />
                                Akses Admin (Tombol nyalakan muncul otomatis saat server mati)
                            </span>
                        @endif
                    </div>
                </div>
            </section>
        @else
            <section class="rounded-2xl border border-red-300 bg-red-50/70 p-5 shadow-xs sm:p-6 xl:col-span-8 dark:border-red-800/80 dark:bg-red-950/35">
                <div class="flex flex-col gap-3.5">
                    <!-- 1. Status -->
                    <div class="flex flex-wrap items-center justify-between gap-2">
                        <span class="inline-flex items-center gap-1.5 rounded-full border border-red-300 bg-red-100 px-3 py-1 text-xs font-bold tracking-wide text-red-900 uppercase dark:border-red-800 dark:bg-red-950/90 dark:text-red-300">
                            <flux:icon.x-circle class="size-3.5 text-red-600 dark:text-red-400" />
                            Server Mati / Tidak Terjangkau
                        </span>

                        <span class="inline-flex items-center gap-1.5 text-xs font-medium text-zinc-600 dark:text-zinc-300">
                            <flux:icon.clock class="size-3.5 text-zinc-500 dark:text-zinc-400" />
                            Dicek {{ $server['last_checked'] }}
                        </span>
                    </div>

                    <!-- 2. Judul -->
                    <h2 class="text-xl font-extrabold tracking-tight text-zinc-900 sm:text-2xl dark:text-white">
                        Mesin Server PES 2018 Belum Menyala
                    </h2>

                    <!-- 3. Info Game & Langkah Singkat -->
                    <p class="text-xs font-medium text-zinc-600 dark:text-zinc-300">
                        {{ $server['game_title'] }} • {{ $server['game_edition'] }}
                    </p>

                    <div class="rounded-xl border border-red-200/80 bg-white/90 px-3.5 py-2.5 text-xs text-zinc-700 dark:border-red-900/50 dark:bg-zinc-950/70 dark:text-zinc-200">
                        <span class="font-bold text-red-700 dark:text-red-300">Langkah Penanganan Cepat Operator:</span>
                        Klik tombol di bawah untuk menghidupkan server, atau periksa catatan di menu <strong>Pantauan Error & Log</strong>.
                    </div>

                    <!-- 4. Tombol Utama Biru -->
                    <div class="pt-1">
                        <button
                            type="button"
                            wire:click="startServer"
                            wire:loading.attr="disabled"
                            wire:target="startServer"
                            data-test="power-start-btn"
                            class="inline-flex cursor-pointer items-center gap-2 rounded-xl bg-blue-600 px-4 py-2 text-xs font-bold text-white shadow-xs transition hover:bg-blue-500 disabled:opacity-60 sm:text-sm dark:bg-blue-500 dark:hover:bg-blue-400"
                        >
                            <flux:icon.play class="size-4" />
                            <span wire:loading.remove wire:target="startServer">Nyalakan Server PES 2018</span>
                            <span wire:loading wire:target="startServer">Menyalakan...</span>
                        </button>
                    </div>
                </div>
            </section>
        @endif

        <!-- Kartu Primary DNS PS3 (Aksen Biru agar Kontras dari Kartu Status) -->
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
            class="flex flex-col justify-between rounded-2xl border border-blue-200 bg-blue-50/70 p-5 shadow-xs sm:p-6 xl:col-span-4 dark:border-blue-800/80 dark:bg-blue-950/35"
        >
            <div class="space-y-3">
                <div class="flex items-center justify-between">
                    <span class="inline-flex items-center gap-1.5 text-xs font-bold tracking-wider text-blue-800 uppercase dark:text-blue-300">
                        <flux:icon.globe-alt class="size-3.5 text-blue-600 dark:text-blue-400" />
                        Primary DNS PS3
                    </span>
                    <a
                        href="{{ route('guide') }}"
                        wire:navigate
                        class="text-xs font-semibold text-blue-600 hover:underline dark:text-blue-400"
                    >
                        Panduan DNS →
                    </a>
                </div>

                <div class="flex items-center justify-between gap-2 rounded-xl border border-blue-200 bg-white/90 px-3.5 py-3 dark:border-blue-800/80 dark:bg-blue-950/40">
                    <span class="font-mono text-2xl font-extrabold tracking-tight text-zinc-900 dark:text-white" data-test="primary-dns-ip">
                        {{ $server['lan_ip'] }}
                    </span>

                    <button
                        type="button"
                        x-on:click="copyIp('{{ $server['lan_ip'] }}')"
                        class="inline-flex cursor-pointer items-center gap-1 rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-blue-500 dark:bg-blue-500 dark:hover:bg-blue-400"
                    >
                        <span x-show="!copied">Salin</span>
                        <span x-show="copied" x-cloak>Tersalin</span>
                    </button>
                </div>
            </div>

            <div class="mt-3 flex items-center justify-between border-t border-blue-200/70 pt-3 text-xs dark:border-blue-900/60">
                <span class="font-medium text-zinc-600 dark:text-zinc-300">Secondary DNS</span>
                <span class="rounded bg-blue-100/80 px-2 py-0.5 font-mono font-bold text-blue-900 dark:bg-blue-950 dark:text-blue-200">{{ $server['secondary_dns'] }}</span>
            </div>
        </section>
    </div>

    <!-- ROW 2: Satu Baris Statistik Ringkas dengan Variasi Warna per Metrik -->
    <section aria-label="Ringkasan aktivitas pemain" class="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <a
            href="{{ route('lobbies') }}"
            wire:navigate
            class="group flex items-center justify-between gap-3 rounded-2xl border border-blue-200 bg-blue-50/60 px-4 py-3 shadow-2xs transition hover:border-blue-300 hover:bg-blue-50 dark:border-blue-900/70 dark:bg-blue-950/35 dark:hover:border-blue-800"
        >
            <div class="flex items-center gap-2.5">
                <span class="inline-flex size-8 shrink-0 items-center justify-center rounded-xl bg-blue-100 text-blue-700 dark:bg-blue-900/60 dark:text-blue-300">
                    <flux:icon.tv class="size-4" />
                </span>
                <span class="text-xs font-semibold text-zinc-700 group-hover:text-blue-700 dark:text-zinc-200 dark:group-hover:text-blue-300">
                    Pemain Terhubung
                </span>
            </div>
            <span class="text-xl font-extrabold text-blue-700 dark:text-blue-300">
                {{ $stats['connected_ps3'] }}
            </span>
        </a>

        <a
            href="{{ route('lobbies') }}"
            wire:navigate
            class="group flex items-center justify-between gap-3 rounded-2xl border border-amber-200 bg-amber-50/60 px-4 py-3 shadow-2xs transition hover:border-amber-300 hover:bg-amber-50 dark:border-amber-900/70 dark:bg-amber-950/35 dark:hover:border-amber-800"
        >
            <div class="flex items-center gap-2.5">
                <span class="inline-flex size-8 shrink-0 items-center justify-center rounded-xl bg-amber-100 text-amber-700 dark:bg-amber-900/60 dark:text-amber-300">
                    <flux:icon.clock class="size-4" />
                </span>
                <span class="text-xs font-semibold text-zinc-700 group-hover:text-amber-800 dark:text-zinc-200 dark:group-hover:text-amber-300">
                    Sedang Mengantri
                </span>
            </div>
            <span class="text-xl font-extrabold text-amber-700 dark:text-amber-300">
                {{ $stats['queued_players'] ?? (($stats['waiting_rooms'] ?? 0) + ($stats['quickmatch_queue'] ?? 0)) }}
            </span>
        </a>

        <div class="flex items-center justify-between gap-3 rounded-2xl border border-emerald-200 bg-emerald-50/60 px-4 py-3 shadow-2xs dark:border-emerald-900/70 dark:bg-emerald-950/35">
            <div class="flex items-center gap-2.5">
                <span class="inline-flex size-8 shrink-0 items-center justify-center rounded-xl bg-emerald-100 text-emerald-700 dark:bg-emerald-900/60 dark:text-emerald-300">
                    <flux:icon.trophy class="size-4" />
                </span>
                <span class="text-xs font-semibold text-zinc-700 dark:text-zinc-200">
                    Pertandingan Berjalan
                </span>
            </div>
            <span class="text-xl font-extrabold text-emerald-700 dark:text-emerald-300">
                {{ $stats['active_matches'] }}
            </span>
        </div>

        <a
            href="{{ route('lobbies') }}"
            wire:navigate
            class="group flex items-center justify-between gap-3 rounded-2xl border border-violet-200 bg-violet-50/60 px-4 py-3 shadow-2xs transition hover:border-violet-300 hover:bg-violet-50 dark:border-violet-900/70 dark:bg-violet-950/35 dark:hover:border-violet-800"
        >
            <div class="flex items-center gap-2.5">
                <span class="inline-flex size-8 shrink-0 items-center justify-center rounded-xl bg-violet-100 text-violet-700 dark:bg-violet-900/60 dark:text-violet-300">
                    <flux:icon.signal class="size-4" />
                </span>
                <span class="text-xs font-semibold text-zinc-700 group-hover:text-violet-700 dark:text-zinc-200 dark:group-hover:text-violet-300">
                    Room Terbuka
                </span>
            </div>
            <span class="text-xl font-extrabold text-violet-700 dark:text-violet-300">
                {{ $stats['waiting_rooms'] }}
            </span>
        </a>
    </section>

    <!-- ROW 3 (Naik ke Atas Status Port): Daftar Room + Catatan & Peringatan Terbaru -->
    <div class="grid gap-4 lg:grid-cols-2">
        <!-- Left: Daftar Room -->
        <section class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs dark:border-zinc-800 dark:bg-zinc-900">
            <div class="flex items-center justify-between gap-2">
                <div class="flex items-center gap-2">
                    <span class="inline-flex size-6 items-center justify-center rounded-lg bg-violet-100 text-violet-700 dark:bg-violet-950 dark:text-violet-300">
                        <flux:icon.tv class="size-3.5" />
                    </span>
                    <h3 class="text-sm font-bold text-zinc-900 dark:text-white">Daftar Room</h3>
                </div>
                <a
                    href="{{ route('lobbies') }}"
                    wire:navigate
                    class="text-xs font-semibold text-blue-600 hover:underline dark:text-blue-400"
                >
                    Detail Lobi →
                </a>
            </div>

            <div class="mt-3.5 space-y-2.5">
                @forelse ($activeRooms as $room)
                    <div class="rounded-xl border border-indigo-200/70 bg-indigo-50/30 p-3.5 dark:border-indigo-900/50 dark:bg-indigo-950/20">
                        <div class="flex flex-wrap items-center justify-between gap-2">
                            <div class="flex items-center gap-2">
                                <span class="rounded-md bg-indigo-100 px-2 py-0.5 font-mono text-xs font-bold text-indigo-800 dark:bg-indigo-900/70 dark:text-indigo-200">
                                    #{{ $room['room_id'] }}
                                </span>
                                <span class="text-sm font-bold text-zinc-900 dark:text-white">
                                    {{ $room['room_name'] }}
                                </span>
                            </div>

                            @if ($room['status'] === 'playing')
                                <span class="inline-flex items-center gap-1 rounded-full border border-emerald-300 bg-emerald-50 px-2.5 py-0.5 text-xs font-semibold text-emerald-800 dark:border-emerald-800 dark:bg-emerald-950 dark:text-emerald-300">
                                    <flux:icon.check-circle class="size-3.5 text-emerald-600 dark:text-emerald-400" />
                                    {{ $room['status_label'] }}
                                </span>
                            @else
                                <span class="inline-flex items-center gap-1 rounded-full border border-amber-300 bg-amber-50 px-2.5 py-0.5 text-xs font-semibold text-amber-800 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-300">
                                    <flux:icon.clock class="size-3.5 text-amber-600 dark:text-amber-400" />
                                    {{ $room['status_label'] }}
                                </span>
                            @endif
                        </div>

                        <div class="mt-2.5 grid items-center gap-2 rounded-lg border border-zinc-200 bg-white px-3 py-2 text-xs sm:grid-cols-7 dark:border-zinc-800 dark:bg-zinc-900">
                            <div class="truncate font-semibold text-zinc-800 sm:col-span-3 dark:text-zinc-200">
                                {{ $room['home_player'] }}
                            </div>
                            <div class="text-center sm:col-span-1">
                                <span class="rounded bg-blue-100 px-1.5 py-0.5 text-[10px] font-extrabold text-blue-700 dark:bg-blue-950 dark:text-blue-300">VS</span>
                            </div>
                            <div class="truncate sm:col-span-3 sm:text-end">
                                @if ($room['away_player'])
                                    <span class="font-semibold text-zinc-800 dark:text-zinc-200">{{ $room['away_player'] }}</span>
                                @else
                                    <span class="italic text-amber-700 dark:text-amber-300">Menunggu lawan...</span>
                                @endif
                            </div>
                        </div>
                    </div>
                @empty
                    <div class="flex flex-col items-center justify-center rounded-xl border border-dashed border-zinc-300 bg-zinc-50/50 px-4 py-6 text-center dark:border-zinc-700/80 dark:bg-zinc-950/40">
                        <flux:icon.tv class="size-6 text-zinc-500 dark:text-zinc-400" />
                        <div class="mt-1.5 text-xs font-semibold text-zinc-700 dark:text-zinc-300">
                            Belum Ada Room Aktif
                        </div>
                    </div>
                @endforelse
            </div>
        </section>

        <!-- Right: Catatan & Peringatan Terbaru -->
        <section class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs dark:border-zinc-800 dark:bg-zinc-900">
            <div class="flex items-center justify-between gap-2">
                <div class="flex items-center gap-2">
                    <span class="inline-flex size-6 items-center justify-center rounded-lg bg-amber-100 text-amber-700 dark:bg-amber-950 dark:text-amber-300">
                        <flux:icon.bell-alert class="size-3.5" />
                    </span>
                    <h3 class="text-sm font-bold text-zinc-900 dark:text-white">Catatan & Peringatan Terbaru</h3>
                </div>
                <a
                    href="{{ route('logs') }}"
                    wire:navigate
                    class="text-xs font-semibold text-blue-600 hover:underline dark:text-blue-400"
                >
                    Semua Log →
                </a>
            </div>

            <div class="mt-3.5 space-y-2.5">
                @foreach ($recentAlerts as $alert)
                    <div @class([
                        'rounded-xl border p-3',
                        'border-emerald-200/80 bg-emerald-50/50 dark:border-emerald-900/50 dark:bg-emerald-950/20' => $alert['level'] === 'success',
                        'border-zinc-200 bg-zinc-50/70 dark:border-zinc-800 dark:bg-zinc-950/60' => $alert['level'] === 'info',
                        'border-amber-200/80 bg-amber-50/60 dark:border-amber-900/50 dark:bg-amber-950/20' => $alert['level'] === 'warning',
                        'border-red-200 bg-red-50/70 dark:border-red-900/60 dark:bg-red-950/30' => $alert['level'] === 'danger',
                    ])>
                        <div class="flex items-start justify-between gap-3">
                            <div class="flex items-start gap-2">
                                @if ($alert['level'] === 'success')
                                    <flux:icon.check-circle class="mt-0.5 size-4 shrink-0 text-emerald-600 dark:text-emerald-400" />
                                @elseif ($alert['level'] === 'warning')
                                    <flux:icon.exclamation-triangle class="mt-0.5 size-4 shrink-0 text-amber-600 dark:text-amber-400" />
                                @elseif ($alert['level'] === 'danger')
                                    <flux:icon.x-circle class="mt-0.5 size-4 shrink-0 text-red-600 dark:text-red-400" />
                                @else
                                    <flux:icon.information-circle class="mt-0.5 size-4 shrink-0 text-zinc-500 dark:text-zinc-300" />
                                @endif

                                <div>
                                    <div class="text-xs font-bold text-zinc-900 dark:text-white">
                                        {{ $alert['title'] }}
                                    </div>
                                    <p class="mt-0.5 text-xs text-zinc-600 dark:text-zinc-300">
                                        {{ $alert['summary'] }}
                                    </p>
                                </div>
                            </div>

                            <span class="shrink-0 text-[11px] font-medium text-zinc-600 dark:text-zinc-300">
                                {{ $alert['time'] }}
                            </span>
                        </div>
                    </div>
                @endforeach
            </div>
        </section>
    </div>

    <!-- ROW 4 (Detail Teknis di Bawah): Status Port — Daftar Ringkas, Detail Muncul Saat Ada Masalah -->
    @php
        $totalServices = count($services);
        $onlineCount = collect($services)->where('online', true)->count();
        $failedServices = collect($services)->where('online', false)->values()->all();
    @endphp
    <section class="rounded-2xl border border-zinc-200 bg-white px-5 py-4 shadow-2xs dark:border-zinc-800 dark:bg-zinc-900">
        <div class="flex flex-wrap items-center justify-between gap-3">
            <div class="flex items-center gap-2.5">
                <h3 class="text-sm font-bold text-zinc-900 dark:text-white">
                    Status Port
                </h3>

                @if ($onlineCount === $totalServices)
                    <span class="inline-flex items-center gap-1.5 rounded-full border border-emerald-300 bg-emerald-50 px-2.5 py-0.5 text-xs font-bold text-emerald-800 dark:border-emerald-800 dark:bg-emerald-950 dark:text-emerald-300">
                        <span class="size-2 rounded-full bg-emerald-500" aria-hidden="true"></span>
                        {{ $onlineCount }}/{{ $totalServices }} aktif
                    </span>
                @elseif ($onlineCount > 0)
                    <span class="inline-flex items-center gap-1.5 rounded-full border border-amber-300 bg-amber-50 px-2.5 py-0.5 text-xs font-bold text-amber-800 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-300">
                        <flux:icon.exclamation-triangle class="size-3.5 text-amber-600 dark:text-amber-400" />
                        {{ $onlineCount }}/{{ $totalServices }} aktif
                    </span>
                @else
                    <span class="inline-flex items-center gap-1.5 rounded-full border border-red-300 bg-red-50 px-2.5 py-0.5 text-xs font-bold text-red-800 dark:border-red-800 dark:bg-red-950 dark:text-red-300">
                        <flux:icon.x-circle class="size-3.5 text-red-600 dark:text-red-400" />
                        {{ $onlineCount }}/{{ $totalServices }} aktif
                    </span>
                @endif
            </div>

            <!-- Daftar Ringkas Port dengan Pill Rapi (Tanpa 5 Badge "Normal" Berulang) -->
            <ul class="flex flex-wrap items-center gap-2 text-xs">
                @foreach ($services as $svc)
                    @if ($svc['online'])
                        <li class="inline-flex items-center gap-1.5 rounded-lg border border-emerald-200 bg-emerald-50/70 px-2.5 py-1 dark:border-emerald-900/70 dark:bg-emerald-950/40">
                            <span class="size-2 shrink-0 rounded-full bg-emerald-500" aria-hidden="true"></span>
                            <span class="sr-only">Aktif:</span>
                            <span class="font-semibold text-zinc-800 dark:text-zinc-100">{{ $svc['name'] }}</span>
                            <span class="font-mono text-[11px] text-emerald-800 dark:text-emerald-300">({{ $svc['port'] }})</span>
                        </li>
                    @else
                        <li class="inline-flex items-center gap-1.5 rounded-lg border border-red-300 bg-red-50 px-2.5 py-1 dark:border-red-800 dark:bg-red-950/50">
                            <flux:icon.x-circle class="size-3.5 shrink-0 text-red-600 dark:text-red-400" />
                            <span class="font-semibold text-red-800 dark:text-red-200">{{ $svc['name'] }}</span>
                            <span class="font-mono text-[11px] text-red-700 dark:text-red-300">({{ $svc['port'] }} • Mati)</span>
                        </li>
                    @endif
                @endforeach
            </ul>
        </div>

        <!-- Detail Teknis Port Hanya Muncul Saat Ada Masalah -->
        @if (count($failedServices) > 0)
            <div class="mt-3.5 space-y-2 border-t border-red-200/70 pt-3 dark:border-red-900/50">
                @foreach ($failedServices as $failed)
                    <div class="flex flex-col gap-1 rounded-xl border border-red-200 bg-red-50/70 px-3.5 py-2.5 text-xs sm:flex-row sm:items-center sm:justify-between dark:border-red-900/60 dark:bg-red-950/25">
                        <div class="flex items-center gap-2 font-bold text-red-800 dark:text-red-300">
                            <flux:icon.exclamation-triangle class="size-4 shrink-0" />
                            <span>{{ $failed['name'] }} — {{ $failed['port'] }} tidak aktif</span>
                        </div>
                        <span class="text-zinc-700 dark:text-zinc-300">
                            {{ $failed['description'] }}
                        </span>
                    </div>
                @endforeach
            </div>
        @endif
    </section>

    <!-- Safety Confirmation Modal for Stop / Restart (Merah Penuh Hanya di Dialog Ini) -->
    @if (auth()->user()?->isSuperAdmin())
        <flux:modal
            name="power-confirm-modal"
            class="max-w-md md:min-w-md"
            wire:model="showPowerModal"
        >
            <div class="space-y-4">
                <div class="space-y-1.5">
                    <flux:heading size="lg">
                        {{ $pendingPowerAction === 'stop' ? 'Matikan Mesin Server PES 2018?' : 'Restart Mesin Server PES 2018?' }}
                    </flux:heading>
                    <flux:text>
                        {{ $pendingPowerAction === 'stop'
                            ? 'Layanan port PS3 akan dihentikan. Anda dapat menyalakannya kembali kapan saja dari panel ini.'
                            : 'Server akan dimatikan sejenak lalu dinyalakan ulang secara otomatis.' }}
                    </flux:text>
                </div>

                @if (($stats['connected_ps3'] ?? 0) > 0 || ($stats['active_matches'] ?? 0) > 0)
                    <div class="rounded-xl border border-amber-300 bg-amber-50 p-3 text-xs leading-relaxed text-amber-950 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-200">
                        <strong>Peringatan Sesi Aktif:</strong> Ada <strong>{{ $stats['connected_ps3'] }} konsol online</strong> dan <strong>{{ $stats['active_matches'] }} laga berjalan</strong> yang akan terputus.
                    </div>
                @endif

                <div class="flex justify-end gap-2">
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
