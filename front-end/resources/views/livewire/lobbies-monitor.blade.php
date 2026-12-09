<div wire:poll.{{ $pollSeconds }}s="pollRefresh" class="flex h-full w-full flex-1 flex-col gap-6">
    <!-- Header + Simulation Switcher -->
    <x-server-page-header
        title="Konsol PS3 & Room Lobi"
        description="Pantau konsol PS3 yang sedang terkoneksi di jaringan LAN, kamar Friendly Match (1v1), dan antrean Quick Match."
    >
        <x-slot name="actions">
            @if ($isLiveMode)
                <span class="inline-flex items-center gap-1.5 rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 py-1.5 text-xs font-semibold text-emerald-700 dark:border-emerald-800/60 dark:bg-emerald-950/40 dark:text-emerald-300">
                    <span class="size-2 animate-pulse rounded-full bg-emerald-500"></span>
                    Live Auto-Refresh ({{ $pollSeconds }}d)
                </span>
            @else
                <div
                    class="inline-flex items-center rounded-lg border border-zinc-200 bg-zinc-100 p-1 text-xs dark:border-zinc-700 dark:bg-zinc-900"
                    role="group"
                    aria-label="Simulasi kondisi lobi"
                >
                    <span class="px-2 font-medium text-zinc-500 dark:text-zinc-400">Simulasi UI:</span>
                    <button
                        type="button"
                        wire:click="setScenario('active')"
                        data-test="lobbies-scenario-active"
                        @class([
                            'cursor-pointer rounded-md px-2.5 py-1 font-semibold transition',
                            'bg-emerald-600 text-white shadow-xs dark:bg-emerald-500 dark:text-zinc-950' => $previewScenario === 'active',
                            'text-zinc-600 hover:text-zinc-900 dark:text-zinc-400 dark:hover:text-white' => $previewScenario !== 'active',
                        ])
                    >
                        Ramai Pemain
                    </button>
                    <button
                        type="button"
                        wire:click="setScenario('empty')"
                        data-test="lobbies-scenario-empty"
                        @class([
                            'cursor-pointer rounded-md px-2.5 py-1 font-semibold transition',
                            'bg-zinc-700 text-white shadow-xs dark:bg-zinc-200 dark:text-zinc-900' => $previewScenario === 'empty',
                            'text-zinc-600 hover:text-zinc-900 dark:text-zinc-400 dark:hover:text-white' => $previewScenario !== 'empty',
                        ])
                    >
                        Kosong
                    </button>
                </div>
            @endif

            <flux:button
                variant="filled"
                size="sm"
                icon="arrow-path"
                wire:click="refreshLobbies"
                class="cursor-pointer"
            >
                Segarkan
            </flux:button>
        </x-slot>
    </x-server-page-header>

    <!-- Summary Strip -->
    <div class="grid gap-4 sm:grid-cols-3">
        <div class="rounded-2xl border border-zinc-200 bg-white p-4 shadow-2xs dark:border-zinc-800 dark:bg-zinc-900">
            <div class="text-xs font-semibold text-zinc-500 dark:text-zinc-400">Konsol PS3 Terhubung</div>
            <div class="mt-1 flex items-baseline gap-2">
                <span class="text-2xl font-extrabold text-zinc-900 dark:text-white">{{ count($consoles) }}</span>
                <span class="text-xs text-zinc-500 dark:text-zinc-400">unit aktif di Gate 12000</span>
            </div>
        </div>

        <div class="rounded-2xl border border-zinc-200 bg-white p-4 shadow-2xs dark:border-zinc-800 dark:bg-zinc-900">
            <div class="text-xs font-semibold text-zinc-500 dark:text-zinc-400">Room Friendly Match (1v1)</div>
            <div class="mt-1 flex items-baseline gap-2">
                <span class="text-2xl font-extrabold text-zinc-900 dark:text-white">{{ count($rooms) }}</span>
                <span class="text-xs text-zinc-500 dark:text-zinc-400">
                    ({{ collect($rooms)->where('status', 'playing')->count() }} bertanding, {{ collect($rooms)->where('status', 'waiting')->count() }} menunggu)
                </span>
            </div>
        </div>

        <div class="rounded-2xl border border-zinc-200 bg-white p-4 shadow-2xs dark:border-zinc-800 dark:bg-zinc-900">
            <div class="text-xs font-semibold text-zinc-500 dark:text-zinc-400">Antrean Quick Match</div>
            <div class="mt-1 flex items-baseline gap-2">
                <span class="text-2xl font-extrabold text-zinc-900 dark:text-white">{{ count($quickMatchQueue) }}</span>
                <span class="text-xs text-zinc-500 dark:text-zinc-400">pemain mencari lawan otomatis</span>
            </div>
        </div>
    </div>

    <!-- P2P Scope Transparency Note for Operator -->
    <div class="flex items-start gap-2.5 rounded-xl border border-zinc-200 bg-zinc-50/80 px-4 py-3 text-xs leading-relaxed text-zinc-600 dark:border-zinc-800 dark:bg-zinc-900/70 dark:text-zinc-400">
        <flux:icon.information-circle class="mt-0.5 size-4 shrink-0 text-sky-600 dark:text-sky-400" />
        <div>
            <strong>Info Cara Kerja LAN PS3:</strong> Halaman ini mendeteksi konsol PS3 yang masuk ke menu <strong>Online</strong>. Konsol yang hanya bermain <em>Offline 2 Stik</em> tidak terhubung ke server, dan skor gol selama pertandingan berlangsung langsung antar-PS3 (jalur P2P).
        </div>
    </div>

    <!-- SECTION 1: Friendly Match 1v1 Room Cards -->
    <section class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs sm:p-6 dark:border-zinc-800 dark:bg-zinc-900">
        <div class="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div>
                <h2 class="text-base font-bold text-zinc-900 dark:text-white">
                    Kamar Pertandingan Friendly Match (1v1)
                </h2>
                <p class="text-xs text-zinc-500 dark:text-zinc-400">
                    Pemain PS3 lain bisa bergabung ke room yang masih berstatus <strong>Menunggu Lawan</strong>.
                </p>
            </div>

            <!-- Room Filter Tabs -->
            <div class="inline-flex w-fit items-center rounded-lg border border-zinc-200 bg-zinc-100 p-1 text-xs dark:border-zinc-700 dark:bg-zinc-800">
                @foreach (['all' => 'Semua', 'playing' => 'Bertanding', 'waiting' => 'Menunggu'] as $key => $label)
                    <button
                        type="button"
                        wire:click="setRoomFilter('{{ $key }}')"
                        @class([
                            'cursor-pointer rounded-md px-3 py-1 font-semibold transition',
                            'bg-white text-zinc-900 shadow-2xs dark:bg-zinc-950 dark:text-white' => $roomFilter === $key,
                            'text-zinc-600 hover:text-zinc-900 dark:text-zinc-400 dark:hover:text-white' => $roomFilter !== $key,
                        ])
                    >
                        {{ $label }}
                    </button>
                @endforeach
            </div>
        </div>

        <div class="mt-5 grid gap-4 lg:grid-cols-2">
            @forelse ($filteredRooms as $room)
                <div class="flex flex-col justify-between rounded-xl border border-zinc-200 bg-zinc-50/70 p-4 dark:border-zinc-800 dark:bg-zinc-950/60">
                    <!-- Room Top Bar -->
                    <div class="flex flex-wrap items-center justify-between gap-2">
                        <div class="flex flex-wrap items-center gap-2">
                            <span class="rounded-md bg-zinc-200 px-2 py-0.5 font-mono text-xs font-bold text-zinc-800 dark:bg-zinc-800 dark:text-zinc-200">
                                Room #{{ $room['room_id'] }}
                            </span>
                            <span class="text-sm font-bold text-zinc-900 dark:text-white">
                                {{ $room['room_name'] }}
                            </span>
                            @if ($room['is_locked'])
                                <span class="inline-flex items-center gap-1 rounded-md border border-amber-200 bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-800 dark:border-amber-800/60 dark:bg-amber-950/50 dark:text-amber-300">
                                    <flux:icon.lock-closed class="size-3" />
                                    Pakai Sandi
                                </span>
                            @endif
                        </div>

                        @if ($room['status'] === 'playing')
                            <span class="inline-flex items-center gap-1.5 rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-xs font-bold text-emerald-700 dark:text-emerald-300">
                                <span class="size-1.5 rounded-full bg-emerald-500"></span>
                                {{ $room['status_label'] }}
                            </span>
                        @else
                            <span class="inline-flex items-center gap-1.5 rounded-full bg-amber-500/15 px-2.5 py-0.5 text-xs font-bold text-amber-700 dark:text-amber-300">
                                <span class="size-1.5 rounded-full bg-amber-500"></span>
                                {{ $room['status_label'] }}
                            </span>
                        @endif
                    </div>

                    <!-- Home vs Away Matchup Box -->
                    <div class="mt-4 grid items-stretch gap-3 sm:grid-cols-11">
                        <!-- Home Side -->
                        <div class="rounded-xl border border-zinc-200 bg-white p-3 sm:col-span-5 dark:border-zinc-800 dark:bg-zinc-900">
                            <div class="flex items-center justify-between text-[11px] font-semibold text-emerald-600 uppercase dark:text-emerald-400">
                                <span>Tuan Rumah (Host)</span>
                            </div>
                            <div class="mt-1 text-sm font-bold text-zinc-900 dark:text-white">
                                {{ $room['home']['name'] }}
                            </div>
                            <div class="mt-0.5 text-xs text-zinc-600 dark:text-zinc-400">
                                {{ $room['home']['team'] }}
                            </div>
                            <div class="mt-1.5 font-mono text-[11px] text-zinc-500 dark:text-zinc-400">
                                IP: {{ $room['home']['ip'] }}
                            </div>
                        </div>

                        <!-- VS Divider -->
                        <div class="flex items-center justify-center sm:col-span-1">
                            <span class="rounded-full bg-zinc-200/80 px-2 py-1 text-[11px] font-extrabold tracking-wider text-zinc-600 dark:bg-zinc-800 dark:text-zinc-300">
                                VS
                            </span>
                        </div>

                        <!-- Away Side -->
                        @if ($room['away'])
                            <div class="rounded-xl border border-zinc-200 bg-white p-3 sm:col-span-5 dark:border-zinc-800 dark:bg-zinc-900">
                                <div class="text-[11px] font-semibold text-sky-600 uppercase dark:text-sky-400">
                                    Penantang (Tamu)
                                </div>
                                <div class="mt-1 text-sm font-bold text-zinc-900 dark:text-white">
                                    {{ $room['away']['name'] }}
                                </div>
                                <div class="mt-0.5 text-xs text-zinc-600 dark:text-zinc-400">
                                    {{ $room['away']['team'] }}
                                </div>
                                <div class="mt-1.5 font-mono text-[11px] text-zinc-500 dark:text-zinc-400">
                                    IP: {{ $room['away']['ip'] }}
                                </div>
                            </div>
                        @else
                            <div class="flex flex-col items-center justify-center rounded-xl border border-dashed border-zinc-300 bg-white/50 p-3 text-center sm:col-span-5 dark:border-zinc-700/80 dark:bg-zinc-900/40">
                                <span class="text-xs font-semibold text-zinc-500 dark:text-zinc-400">
                                    Kursi Lawan Kosong
                                </span>
                                <span class="mt-0.5 text-[11px] text-zinc-400 dark:text-zinc-500">
                                    Siap dimasuki PS3 lain
                                </span>
                            </div>
                        @endif
                    </div>

                    <!-- Room Footer Metadata -->
                    <div class="mt-3 flex items-center justify-between border-t border-zinc-200/70 pt-2.5 text-xs text-zinc-500 dark:border-zinc-800 dark:text-zinc-400">
                        <span>Lobi: <strong>{{ $room['lobby_name'] }}</strong></span>
                        <span>{{ $room['duration'] }}</span>
                    </div>
                </div>
            @empty
                <div class="flex flex-col items-center justify-center rounded-xl border border-dashed border-zinc-300 bg-zinc-50/50 px-6 py-10 text-center lg:col-span-2 dark:border-zinc-700/80 dark:bg-zinc-950/40">
                    <flux:icon.tv class="size-9 text-zinc-400 dark:text-zinc-500" />
                    <div class="mt-2.5 text-sm font-bold text-zinc-900 dark:text-white">
                        Tidak Ada Room Pertandingan yang Ditampilkan
                    </div>
                    <p class="mt-1 max-w-md text-xs leading-relaxed text-zinc-500 dark:text-zinc-400">
                        Saat pelanggan masuk ke menu <strong>Online → Friendly Match Match Lobby</strong> dan membuat room di PS3, kamar pertandingan akan langsung tampil di sini.
                    </p>
                </div>
            @endforelse
        </div>
    </section>

    <!-- SECTION 2: Connected PS3 Consoles Table + Quick Match Queue -->
    <div class="grid gap-5 xl:grid-cols-12">
        <!-- Connected PS3 Table (8 cols) -->
        <section class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs sm:p-6 xl:col-span-8 dark:border-zinc-800 dark:bg-zinc-900">
            <div>
                <h2 class="text-base font-bold text-zinc-900 dark:text-white">
                    Daftar Konsol PS3 yang Sedang Online
                </h2>
                <p class="text-xs text-zinc-500 dark:text-zinc-400">
                    Semua konsol PS3 di jaringan LAN yang saat ini tersambung ke server Gate <code>12000</code>.
                </p>
            </div>

            @if (count($consoles) > 0)
                <div class="mt-4 overflow-x-auto">
                    <table class="w-full text-start text-sm">
                        <thead>
                            <tr class="border-b border-zinc-200 text-xs font-semibold tracking-wider text-zinc-500 uppercase dark:border-zinc-800 dark:text-zinc-400">
                                <th class="pb-3 text-start">Konsol / Pemain</th>
                                <th class="pb-3 text-start">Alamat IP PS3</th>
                                <th class="pb-3 text-start">Jalur P2P</th>
                                <th class="pb-3 text-start">Aktivitas Sekarang</th>
                                <th class="pb-3 text-end">Terhubung</th>
                            </tr>
                        </thead>
                        <tbody class="divide-y divide-zinc-100 dark:divide-zinc-800/80">
                            @foreach ($consoles as $ps3)
                                <tr class="text-xs sm:text-sm">
                                    <td class="py-3.5 pe-3 font-bold text-zinc-900 dark:text-white">
                                        {{ $ps3['name'] }}
                                        <span class="ms-1 font-mono text-[11px] font-normal text-zinc-400">(#{{ $ps3['pid'] }})</span>
                                    </td>
                                    <td class="py-3.5 pe-3 font-mono text-xs font-semibold text-zinc-700 dark:text-zinc-300">
                                        {{ $ps3['ip'] }}
                                    </td>
                                    <td class="py-3.5 pe-3 text-xs text-zinc-600 dark:text-zinc-400">
                                        {{ $ps3['nat_label'] }}
                                    </td>
                                    <td class="py-3.5 pe-3">
                                        @if ($ps3['state'] === 'playing')
                                            <span class="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-xs font-semibold text-emerald-700 dark:text-emerald-300">
                                                {{ $ps3['state_label'] }}
                                            </span>
                                        @elseif ($ps3['state'] === 'waiting_room')
                                            <span class="inline-flex items-center gap-1 rounded-full bg-amber-500/15 px-2.5 py-0.5 text-xs font-semibold text-amber-700 dark:text-amber-300">
                                                {{ $ps3['state_label'] }}
                                            </span>
                                        @else
                                            <span class="inline-flex items-center gap-1 rounded-full bg-sky-500/15 px-2.5 py-0.5 text-xs font-semibold text-sky-700 dark:text-sky-300">
                                                {{ $ps3['state_label'] }}
                                            </span>
                                        @endif
                                    </td>
                                    <td class="py-3.5 text-end text-xs text-zinc-500 dark:text-zinc-400">
                                        {{ $ps3['connected_since'] }}
                                    </td>
                                </tr>
                            @endforeach
                        </tbody>
                    </table>
                </div>
            @else
                <div class="mt-4 flex flex-col items-center justify-center rounded-xl border border-dashed border-zinc-300 bg-zinc-50/50 px-6 py-8 text-center dark:border-zinc-700/80 dark:bg-zinc-950/40">
                    <div class="text-sm font-semibold text-zinc-800 dark:text-zinc-200">
                        Belum Ada Konsol PS3 yang Login
                    </div>
                    <p class="mt-1 max-w-sm text-xs text-zinc-500 dark:text-zinc-400">
                        Pastikan DNS di pengaturan jaringan PS3 sudah diarahkan ke <code>{{ config('services.pes_server.lan_ip', '192.168.1.10') }}</code>.
                    </p>
                </div>
            @endif
        </section>

        <!-- Quick Match Queue Card (4 cols) -->
        <section class="flex flex-col justify-between rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs sm:p-6 xl:col-span-4 dark:border-zinc-800 dark:bg-zinc-900">
            <div>
                <div class="flex items-center justify-between gap-2">
                    <h2 class="text-base font-bold text-zinc-900 dark:text-white">
                        Antrean Quick Match
                    </h2>
                    <span class="rounded-full bg-sky-500/15 px-2.5 py-0.5 text-xs font-bold text-sky-700 dark:text-sky-300">
                        Otomatis
                    </span>
                </div>
                <p class="mt-1 text-xs text-zinc-500 dark:text-zinc-400">
                    Konsol yang memilih pencarian lawan cepat tanpa membuat room manual.
                </p>

                <div class="mt-4 space-y-2.5">
                    @forelse ($quickMatchQueue as $qm)
                        <div class="flex items-center justify-between rounded-xl border border-sky-200/80 bg-sky-50/60 p-3.5 dark:border-sky-900/50 dark:bg-sky-950/20">
                            <div>
                                <div class="text-sm font-bold text-zinc-900 dark:text-white">{{ $qm['name'] }}</div>
                                <div class="font-mono text-xs text-zinc-500 dark:text-zinc-400">{{ $qm['ip'] }}</div>
                            </div>
                            <div class="text-end">
                                <div class="text-xs font-semibold text-sky-700 dark:text-sky-300">Mencari lawan...</div>
                                <div class="text-[11px] text-zinc-500 dark:text-zinc-400">{{ $qm['waiting_for'] }}</div>
                            </div>
                        </div>
                    @empty
                        <div class="rounded-xl border border-dashed border-zinc-300 bg-zinc-50/50 px-4 py-6 text-center text-xs text-zinc-500 dark:border-zinc-700/80 dark:bg-zinc-950/40 dark:text-zinc-400">
                            Tidak ada pemain yang sedang mengantre di Quick Match.
                        </div>
                    @endforelse
                </div>
            </div>

            <div class="mt-5 rounded-xl border border-zinc-200/80 bg-zinc-50 p-3 text-xs leading-relaxed text-zinc-600 dark:border-zinc-800 dark:bg-zinc-950 dark:text-zinc-400">
                <strong>Tips Operator:</strong> Jika dua PS3 ingin langsung bertemu tanpa acak, arahkan keduanya masuk ke menu <strong>Friendly Match Lobby</strong>.
            </div>
        </section>
    </div>
</div>
