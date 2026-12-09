<div wire:poll.{{ $pollSeconds }}s="pollRefresh" class="flex h-full w-full flex-1 flex-col gap-5">
    <!-- Top Page Header + Preview Mode Switcher -->
    <x-server-page-header title="Status Server">
        <x-slot name="actions">
            @if ($isLiveMode)
                <span class="inline-flex items-center gap-1.5 rounded-lg border border-blue-200 bg-blue-50 px-2.5 py-1.5 text-xs font-semibold text-blue-700 dark:border-blue-800/60 dark:bg-blue-950/40 dark:text-blue-300">
                    <span class="size-2 animate-pulse rounded-full bg-blue-500"></span>
                    Live Auto-Refresh ({{ $pollSeconds }}d)
                </span>
            @else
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
                            'bg-blue-600 text-white shadow-xs dark:bg-blue-500' => $previewMode === 'online',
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
                            'bg-rose-600 text-white shadow-xs dark:bg-rose-500' => $previewMode === 'offline',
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

    <!-- ROW 1: Compact Status & Power Control + Primary DNS Card -->
    <div class="grid gap-5 xl:grid-cols-12">
        @if ($server['is_online'])
            <section class="flex flex-col justify-between rounded-2xl border border-blue-200 bg-gradient-to-br from-blue-50/90 via-white to-white p-5 shadow-xs sm:p-6 xl:col-span-8 dark:border-blue-900/60 dark:from-blue-950/40 dark:via-zinc-900 dark:to-zinc-900">
                <div class="space-y-3">
                    <div class="flex flex-wrap items-center justify-between gap-2">
                        <span class="inline-flex items-center gap-2 rounded-full border border-blue-300/80 bg-blue-100/80 px-3 py-1 text-xs font-bold tracking-wide text-blue-800 uppercase dark:border-blue-800 dark:bg-blue-950/80 dark:text-blue-300">
                            <span class="relative flex size-2.5">
                                <span class="absolute inline-flex h-full w-full animate-ping rounded-full bg-blue-400 opacity-75"></span>
                                <span class="relative inline-flex size-2.5 rounded-full bg-blue-500"></span>
                            </span>
                            Server Siap Digunakan
                        </span>

                        <span class="inline-flex items-center gap-1.5 text-xs text-zinc-500 dark:text-zinc-400">
                            <flux:icon.clock class="size-3.5" />
                            {{ $server['last_checked'] }} • Aktif {{ $server['uptime_label'] }}
                        </span>
                    </div>

                    <div class="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                        <div>
                            <h2 class="text-xl font-extrabold tracking-tight text-zinc-900 sm:text-2xl dark:text-white">
                                Layanan Server PES 2018 Berjalan Normal
                            </h2>
                            <p class="mt-0.5 text-xs text-zinc-500 dark:text-zinc-400">
                                {{ $server['game_title'] }} • {{ $server['game_edition'] }}
                            </p>
                        </div>

                        <!-- Server Power Controls (Super Admin Only when Online) -->
                        @if (auth()->user()?->isSuperAdmin())
                            <div class="flex flex-wrap items-center gap-2">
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
                            <span class="inline-flex w-fit items-center gap-1.5 rounded-lg border border-blue-200/80 bg-white/80 px-3 py-1.5 text-xs font-medium text-zinc-600 dark:border-blue-900/50 dark:bg-zinc-900/80 dark:text-zinc-300">
                                <flux:icon.shield-check class="size-3.5 text-blue-600 dark:text-blue-400" />
                                Mode Admin
                            </span>
                        @endif
                    </div>
                </div>
            </section>
        @else
            <section class="rounded-2xl border border-rose-200 bg-gradient-to-br from-rose-50/95 via-white to-white p-5 shadow-xs sm:p-6 xl:col-span-8 dark:border-rose-900/70 dark:from-rose-950/40 dark:via-zinc-900 dark:to-zinc-900">
                <div class="space-y-4">
                    <div class="flex flex-wrap items-center justify-between gap-2">
                        <span class="inline-flex items-center gap-2 rounded-full border border-rose-300 bg-rose-100 px-3 py-1 text-xs font-bold tracking-wide text-rose-800 uppercase dark:border-rose-800 dark:bg-rose-950/90 dark:text-rose-300">
                            <span class="size-2.5 rounded-full bg-rose-600 dark:bg-rose-500"></span>
                            Server Mati / Tidak Terjangkau
                        </span>

                        <span class="inline-flex items-center gap-1.5 text-xs text-zinc-500 dark:text-zinc-400">
                            <flux:icon.clock class="size-3.5" />
                            Dicek {{ $server['last_checked'] }}
                        </span>
                    </div>

                    <div class="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                        <h2 class="text-xl font-extrabold tracking-tight text-zinc-900 sm:text-2xl dark:text-white">
                            Mesin Server PES 2018 Belum Menyala
                        </h2>

                        <button
                            type="button"
                            wire:click="startServer"
                            wire:loading.attr="disabled"
                            wire:target="startServer"
                            data-test="power-start-btn"
                            class="inline-flex w-fit cursor-pointer items-center gap-2 rounded-xl bg-blue-600 px-4 py-2.5 text-sm font-bold text-white shadow-xs transition hover:bg-blue-500 disabled:opacity-60 dark:bg-blue-500 dark:hover:bg-blue-400"
                        >
                            <flux:icon.play class="size-4" />
                            <span wire:loading.remove wire:target="startServer">Nyalakan Server PES 2018</span>
                            <span wire:loading wire:target="startServer">Menyalakan...</span>
                        </button>
                    </div>

                    <div class="rounded-xl border border-rose-200/80 bg-white/90 px-4 py-3 text-xs text-zinc-700 dark:border-rose-900/50 dark:bg-zinc-950/70 dark:text-zinc-300">
                        <span class="font-bold text-rose-700 dark:text-rose-300">Langkah Penanganan Cepat Operator:</span>
                        Klik tombol <strong>Nyalakan Server PES 2018</strong> di atas, atau periksa catatan di menu <strong>Pantauan Error & Log</strong> jika server gagal membuka port.
                    </div>
                </div>
            </section>
        @endif

        <!-- Compact Primary DNS Card (4 cols) -->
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
            class="flex flex-col justify-between rounded-2xl border border-zinc-200 bg-white p-5 shadow-xs xl:col-span-4 dark:border-zinc-800 dark:bg-zinc-900"
        >
            <div class="flex items-center justify-between">
                <span class="text-xs font-bold tracking-wider text-zinc-500 uppercase dark:text-zinc-400">Primary DNS PS3</span>
                <span class="font-mono text-xs text-zinc-500 dark:text-zinc-400">Sec: {{ $server['secondary_dns'] }}</span>
            </div>

            <div class="mt-3 flex items-center justify-between gap-2 rounded-xl border border-blue-200/80 bg-blue-50/50 px-3.5 py-2.5 dark:border-blue-900/60 dark:bg-blue-950/30">
                <span class="font-mono text-2xl font-extrabold tracking-tight text-blue-600 dark:text-blue-400">
                    {{ $server['lan_ip'] }}
                </span>

                <button
                    type="button"
                    x-on:click="copyIp('{{ $server['lan_ip'] }}')"
                    class="inline-flex cursor-pointer items-center gap-1 rounded-lg border border-zinc-300 bg-white px-2.5 py-1 text-xs font-semibold text-zinc-700 transition hover:bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-200"
                >
                    <span x-show="!copied">Salin</span>
                    <span x-show="copied" x-cloak class="text-blue-600 dark:text-blue-400">Tersalin</span>
                </button>
            </div>
        </section>
    </div>

    <!-- ROW 2: 4 Core Real-Time Traffic & Queue Metrics -->
    <div class="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <!-- 1. Connected Players -->
        <a
            href="{{ route('lobbies') }}"
            wire:navigate
            class="group rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs transition hover:border-blue-300 dark:border-zinc-800 dark:bg-zinc-900 dark:hover:border-blue-800"
        >
            <div class="flex items-center justify-between">
                <span class="text-xs font-semibold text-zinc-500 dark:text-zinc-400">Pemain Terhubung</span>
                <div class="flex size-8 items-center justify-center rounded-lg bg-blue-50 text-blue-600 dark:bg-blue-950/60 dark:text-blue-400">
                    <flux:icon.tv class="size-4" />
                </div>
            </div>
            <div class="mt-2.5 flex items-baseline gap-1.5">
                <span class="text-3xl font-extrabold tracking-tight text-zinc-900 dark:text-white">
                    {{ $stats['connected_ps3'] }}
                </span>
                <span class="text-xs font-medium text-zinc-500 dark:text-zinc-400">konsol online</span>
            </div>
        </a>

        <!-- 2. Queued / Waiting Players -->
        <a
            href="{{ route('lobbies') }}"
            wire:navigate
            class="group rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs transition hover:border-sky-300 dark:border-zinc-800 dark:bg-zinc-900 dark:hover:border-sky-800"
        >
            <div class="flex items-center justify-between">
                <span class="text-xs font-semibold text-zinc-500 dark:text-zinc-400">Sedang Mengantri</span>
                <div class="flex size-8 items-center justify-center rounded-lg bg-sky-50 text-sky-600 dark:bg-sky-950/60 dark:text-sky-400">
                    <flux:icon.clock class="size-4" />
                </div>
            </div>
            <div class="mt-2.5 flex items-baseline gap-1.5">
                <span class="text-3xl font-extrabold tracking-tight text-zinc-900 dark:text-white">
                    {{ $stats['queued_players'] ?? (($stats['waiting_rooms'] ?? 0) + ($stats['quickmatch_queue'] ?? 0)) }}
                </span>
                <span class="text-xs font-medium text-zinc-500 dark:text-zinc-400">mencari lawan</span>
            </div>
        </a>

        <!-- 3. Active Matches -->
        <div class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs dark:border-zinc-800 dark:bg-zinc-900">
            <div class="flex items-center justify-between">
                <span class="text-xs font-semibold text-zinc-500 dark:text-zinc-400">Pertandingan Berjalan</span>
                <div class="flex size-8 items-center justify-center rounded-lg bg-indigo-50 text-indigo-600 dark:bg-indigo-950/60 dark:text-indigo-400">
                    <flux:icon.trophy class="size-4" />
                </div>
            </div>
            <div class="mt-2.5 flex items-baseline gap-1.5">
                <span class="text-3xl font-extrabold tracking-tight text-zinc-900 dark:text-white">
                    {{ $stats['active_matches'] }}
                </span>
                <span class="text-xs font-medium text-zinc-500 dark:text-zinc-400">laga aktif</span>
            </div>
        </div>

        <!-- 4. Active Rooms -->
        <a
            href="{{ route('lobbies') }}"
            wire:navigate
            class="group rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs transition hover:border-blue-300 dark:border-zinc-800 dark:bg-zinc-900 dark:hover:border-blue-800"
        >
            <div class="flex items-center justify-between">
                <span class="text-xs font-semibold text-zinc-500 dark:text-zinc-400">Room Lobi Aktif</span>
                <div class="flex size-8 items-center justify-center rounded-lg bg-blue-50 text-blue-600 dark:bg-blue-950/60 dark:text-blue-400">
                    <flux:icon.signal class="size-4" />
                </div>
            </div>
            <div class="mt-2.5 flex items-baseline gap-1.5">
                <span class="text-3xl font-extrabold tracking-tight text-zinc-900 dark:text-white">
                    {{ $stats['active_rooms'] }}
                </span>
                <span class="text-xs font-medium text-zinc-500 dark:text-zinc-400">room ({{ $stats['waiting_rooms'] }} terbuka)</span>
            </div>
        </a>
    </div>

    <!-- ROW 3: Compact 5 Services Port Health Strip -->
    <section class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs dark:border-zinc-800 dark:bg-zinc-900">
        <div class="flex flex-wrap items-center justify-between gap-2">
            <h3 class="text-sm font-bold text-zinc-900 dark:text-white">
                Status Port Layanan Inti
            </h3>

            @php
                $onlineCount = collect($services)->where('online', true)->count();
            @endphp
            <span class="inline-flex items-center gap-1.5 rounded-full border border-zinc-200 bg-zinc-50 px-3 py-1 text-xs font-semibold text-zinc-700 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-300">
                <span @class([
                    'size-2 rounded-full',
                    'bg-blue-500' => $onlineCount === count($services),
                    'bg-rose-500' => $onlineCount === 0,
                    'bg-amber-500' => $onlineCount > 0 && $onlineCount < count($services),
                ])></span>
                {{ $onlineCount }} / {{ count($services) }} Layanan Aktif
            </span>
        </div>

        <div class="mt-3.5 grid gap-2.5 sm:grid-cols-2 lg:grid-cols-5">
            @foreach ($services as $svc)
                <div @class([
                    'rounded-xl border px-3.5 py-3',
                    'border-zinc-200 bg-zinc-50/70 dark:border-zinc-800 dark:bg-zinc-950/60' => $svc['online'],
                    'border-rose-200 bg-rose-50/50 dark:border-rose-900/60 dark:bg-rose-950/20' => ! $svc['online'],
                ])>
                    <div class="flex items-center justify-between gap-1.5">
                        <span class="rounded bg-zinc-200/70 px-1.5 py-0.5 font-mono text-[11px] font-semibold text-zinc-700 dark:bg-zinc-800 dark:text-zinc-300">
                            {{ $svc['port'] }}
                        </span>

                        @if ($svc['online'])
                            <span class="inline-flex items-center gap-1 rounded-full bg-blue-500/15 px-2 py-0.5 text-[11px] font-bold text-blue-700 dark:text-blue-300">
                                <span class="size-1.5 rounded-full bg-blue-500"></span>
                                {{ $svc['status_label'] }}
                            </span>
                        @else
                            <span class="inline-flex items-center gap-1 rounded-full bg-rose-500/15 px-2 py-0.5 text-[11px] font-bold text-rose-700 dark:text-rose-300">
                                <span class="size-1.5 rounded-full bg-rose-500"></span>
                                {{ $svc['status_label'] }}
                            </span>
                        @endif
                    </div>

                    <div class="mt-2 text-xs font-bold text-zinc-900 dark:text-white">
                        {{ $svc['name'] }}
                    </div>
                </div>
            @endforeach
        </div>
    </section>

    <!-- ROW 4: Active Rooms + Recent Alerts -->
    <div class="grid gap-5 lg:grid-cols-2">
        <!-- Active Rooms -->
        <section class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs dark:border-zinc-800 dark:bg-zinc-900">
            <div class="flex items-center justify-between gap-2">
                <h3 class="text-sm font-bold text-zinc-900 dark:text-white">Room Lobi Aktif</h3>
                <flux:button variant="ghost" size="sm" :href="route('lobbies')" wire:navigate>
                    Detail Lobi →
                </flux:button>
            </div>

            <div class="mt-3.5 space-y-2.5">
                @forelse ($activeRooms as $room)
                    <div class="rounded-xl border border-zinc-200 bg-zinc-50/70 p-3.5 dark:border-zinc-800 dark:bg-zinc-950/60">
                        <div class="flex flex-wrap items-center justify-between gap-2">
                            <div class="flex items-center gap-2">
                                <span class="rounded bg-zinc-200 px-1.5 py-0.5 font-mono text-xs font-bold text-zinc-800 dark:bg-zinc-800 dark:text-zinc-200">
                                    #{{ $room['room_id'] }}
                                </span>
                                <span class="text-sm font-bold text-zinc-900 dark:text-white">
                                    {{ $room['room_name'] }}
                                </span>
                            </div>

                            @if ($room['status'] === 'playing')
                                <span class="inline-flex items-center gap-1 rounded-full bg-blue-500/15 px-2.5 py-0.5 text-xs font-semibold text-blue-700 dark:text-blue-300">
                                    <span class="size-1.5 rounded-full bg-blue-500"></span>
                                    {{ $room['status_label'] }}
                                </span>
                            @else
                                <span class="inline-flex items-center gap-1 rounded-full bg-amber-500/15 px-2.5 py-0.5 text-xs font-semibold text-amber-700 dark:text-amber-300">
                                    <span class="size-1.5 rounded-full bg-amber-500"></span>
                                    {{ $room['status_label'] }}
                                </span>
                            @endif
                        </div>

                        <div class="mt-2.5 grid items-center gap-2 rounded-lg border border-zinc-200/80 bg-white px-3 py-2 text-xs sm:grid-cols-7 dark:border-zinc-800 dark:bg-zinc-900">
                            <div class="truncate font-semibold text-zinc-800 sm:col-span-3 dark:text-zinc-200">
                                {{ $room['home_player'] }}
                            </div>
                            <div class="text-center font-extrabold text-zinc-400 sm:col-span-1">VS</div>
                            <div class="truncate sm:col-span-3 sm:text-end">
                                @if ($room['away_player'])
                                    <span class="font-semibold text-zinc-800 dark:text-zinc-200">{{ $room['away_player'] }}</span>
                                @else
                                    <span class="italic text-zinc-400 dark:text-zinc-500">Menunggu lawan...</span>
                                @endif
                            </div>
                        </div>
                    </div>
                @empty
                    <div class="flex flex-col items-center justify-center rounded-xl border border-dashed border-zinc-300 bg-zinc-50/50 px-4 py-7 text-center dark:border-zinc-700/80 dark:bg-zinc-950/40">
                        <flux:icon.tv class="size-7 text-zinc-400 dark:text-zinc-500" />
                        <div class="mt-2 text-xs font-semibold text-zinc-700 dark:text-zinc-300">
                            Belum Ada Room Aktif
                        </div>
                    </div>
                @endforelse
            </div>
        </section>

        <!-- Recent Alerts -->
        <section class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs dark:border-zinc-800 dark:bg-zinc-900">
            <div class="flex items-center justify-between gap-2">
                <h3 class="text-sm font-bold text-zinc-900 dark:text-white">Catatan & Peringatan Terbaru</h3>
                <flux:button variant="ghost" size="sm" :href="route('logs')" wire:navigate>
                    Semua Log →
                </flux:button>
            </div>

            <div class="mt-3.5 space-y-2.5">
                @foreach ($recentAlerts as $alert)
                    <div @class([
                        'rounded-xl border p-3',
                        'border-blue-200/80 bg-blue-50/50 dark:border-blue-900/50 dark:bg-blue-950/20' => $alert['level'] === 'success',
                        'border-zinc-200 bg-zinc-50/70 dark:border-zinc-800 dark:bg-zinc-950/60' => $alert['level'] === 'info',
                        'border-amber-200/80 bg-amber-50/60 dark:border-amber-900/50 dark:bg-amber-950/20' => $alert['level'] === 'warning',
                        'border-rose-200 bg-rose-50/70 dark:border-rose-900/60 dark:bg-rose-950/30' => $alert['level'] === 'danger',
                    ])>
                        <div class="flex items-start justify-between gap-3">
                            <div class="flex items-start gap-2">
                                @if ($alert['level'] === 'success')
                                    <flux:icon.check-circle class="mt-0.5 size-4 shrink-0 text-blue-600 dark:text-blue-400" />
                                @elseif ($alert['level'] === 'warning')
                                    <flux:icon.exclamation-triangle class="mt-0.5 size-4 shrink-0 text-amber-600 dark:text-amber-400" />
                                @elseif ($alert['level'] === 'danger')
                                    <flux:icon.x-circle class="mt-0.5 size-4 shrink-0 text-rose-600 dark:text-rose-400" />
                                @else
                                    <flux:icon.information-circle class="mt-0.5 size-4 shrink-0 text-sky-600 dark:text-sky-400" />
                                @endif

                                <div>
                                    <div class="text-xs font-bold text-zinc-900 dark:text-white">
                                        {{ $alert['title'] }}
                                    </div>
                                    <p class="mt-0.5 text-xs text-zinc-600 dark:text-zinc-400">
                                        {{ $alert['summary'] }}
                                    </p>
                                </div>
                            </div>

                            <span class="shrink-0 text-[11px] text-zinc-500 dark:text-zinc-400">
                                {{ $alert['time'] }}
                            </span>
                        </div>
                    </div>
                @endforeach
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
