<div wire:poll.{{ $pollSeconds }}s="pollRefresh" class="flex h-full w-full flex-1 flex-col gap-5">
    <!-- Header + Simulation Switcher -->
    <x-server-page-header title="Konsol PS3 & Room Lobi">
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
                    aria-label="Simulasi kondisi lobi"
                >
                    <span class="px-2 font-medium text-zinc-500 dark:text-zinc-400">Simulasi UI:</span>
                    <button
                        type="button"
                        wire:click="setScenario('active')"
                        data-test="lobbies-scenario-active"
                        @class([
                            'cursor-pointer rounded-md px-2.5 py-1 font-semibold transition',
                            'bg-blue-600 text-white shadow-xs dark:bg-blue-500' => $previewScenario === 'active',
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

    <!-- 4 Priority Live Summary Cards -->
    @php
        $waitingRoomsCount = collect($rooms)->where('status', 'waiting')->count();
        $playingRoomsCount = collect($rooms)->where('status', 'playing')->count();
        $totalQueued = count($quickMatchQueue) + $waitingRoomsCount;
    @endphp
    <div class="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <div class="rounded-2xl border border-blue-200 bg-blue-50/60 p-4 shadow-2xs dark:border-blue-900/70 dark:bg-blue-950/35">
            <div class="text-xs font-semibold text-blue-800 dark:text-blue-300">Konsol Terhubung</div>
            <div class="mt-1.5 flex items-baseline gap-1.5">
                <span class="text-2xl font-extrabold text-zinc-900 dark:text-white">{{ count($consoles) }}</span>
                <span class="text-xs text-zinc-600 dark:text-zinc-300">konsol online</span>
            </div>
        </div>

        <div class="rounded-2xl border border-amber-200 bg-amber-50/60 p-4 shadow-2xs dark:border-amber-900/70 dark:bg-amber-950/35">
            <div class="text-xs font-semibold text-amber-800 dark:text-amber-300">Total Mengantri</div>
            <div class="mt-1.5 flex items-baseline gap-1.5">
                <span class="text-2xl font-extrabold text-zinc-900 dark:text-white">{{ $totalQueued }}</span>
                <span class="text-xs text-zinc-600 dark:text-zinc-300">({{ count($quickMatchQueue) }} QM, {{ $waitingRoomsCount }} room)</span>
            </div>
        </div>

        <div class="rounded-2xl border border-emerald-200 bg-emerald-50/60 p-4 shadow-2xs dark:border-emerald-900/70 dark:bg-emerald-950/35">
            <div class="text-xs font-semibold text-emerald-800 dark:text-emerald-300">Sedang Bertanding</div>
            <div class="mt-1.5 flex items-baseline gap-1.5">
                <span class="text-2xl font-extrabold text-zinc-900 dark:text-white">{{ $playingRoomsCount }}</span>
                <span class="text-xs text-zinc-600 dark:text-zinc-300">room aktif</span>
            </div>
        </div>

        <div class="rounded-2xl border border-violet-200 bg-violet-50/60 p-4 shadow-2xs dark:border-violet-900/70 dark:bg-violet-950/35">
            <div class="text-xs font-semibold text-violet-800 dark:text-violet-300">Total Room Lobi</div>
            <div class="mt-1.5 flex items-baseline gap-1.5">
                <span class="text-2xl font-extrabold text-zinc-900 dark:text-white">{{ count($rooms) }}</span>
                <span class="text-xs text-zinc-600 dark:text-zinc-300">kamar aktif</span>
            </div>
        </div>
    </div>

    <!-- SECTION 1: Connected PS3 Consoles Table + Quick Match Queue -->
    <div class="grid gap-5 xl:grid-cols-12">
        <!-- Connected PS3 Table (8 cols) -->
        <section class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs xl:col-span-8 dark:border-zinc-800 dark:bg-zinc-900">
            <h2 class="text-sm font-bold text-zinc-900 dark:text-white">
                Konsol PS3 Online ({{ count($consoles) }})
            </h2>

            @if (count($consoles) > 0)
                <div class="mt-3.5 overflow-x-auto">
                    <table class="w-full text-start text-sm">
                        <thead>
                            <tr class="border-b border-zinc-200 text-xs font-semibold tracking-wider text-zinc-500 uppercase dark:border-zinc-800 dark:text-zinc-400">
                                <th class="pb-2.5 text-start">Pemain / ID</th>
                                <th class="pb-2.5 text-start">IP PS3</th>
                                <th class="pb-2.5 text-start">Status</th>
                                <th class="pb-2.5 text-end">Durasi</th>
                            </tr>
                        </thead>
                        <tbody class="divide-y divide-zinc-100 dark:divide-zinc-800/80">
                            @foreach ($consoles as $ps3)
                                <tr class="text-xs sm:text-sm">
                                    <td class="py-3 pe-3 font-bold text-zinc-900 dark:text-white">
                                        {{ $ps3['name'] }}
                                        <span class="ms-1 font-mono text-[11px] font-normal text-zinc-400">#{{ $ps3['pid'] }}</span>
                                    </td>
                                    <td class="py-3 pe-3 font-mono text-xs font-semibold text-zinc-700 dark:text-zinc-300">
                                        {{ $ps3['ip'] }}
                                    </td>
                                    <td class="py-3 pe-3">
                                        @if ($ps3['state'] === 'playing')
                                            <span class="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-xs font-semibold text-emerald-800 dark:text-emerald-300">
                                                <flux:icon.check-circle class="size-3.5 text-emerald-600 dark:text-emerald-400" />
                                                {{ $ps3['state_label'] }}
                                            </span>
                                        @elseif ($ps3['state'] === 'waiting_room')
                                            <span class="inline-flex items-center gap-1 rounded-full bg-amber-500/15 px-2.5 py-0.5 text-xs font-semibold text-amber-800 dark:text-amber-300">
                                                <flux:icon.clock class="size-3.5 text-amber-600 dark:text-amber-400" />
                                                {{ $ps3['state_label'] }}
                                            </span>
                                        @else
                                            <span class="inline-flex items-center gap-1 rounded-full bg-zinc-200/80 px-2.5 py-0.5 text-xs font-semibold text-zinc-800 dark:bg-zinc-800 dark:text-zinc-200">
                                                {{ $ps3['state_label'] }}
                                            </span>
                                        @endif
                                    </td>
                                    <td class="py-3 text-end text-xs text-zinc-500 dark:text-zinc-400">
                                        {{ $ps3['connected_since'] }}
                                    </td>
                                </tr>
                            @endforeach
                        </tbody>
                    </table>
                </div>
            @else
                <div class="mt-3.5 flex flex-col items-center justify-center rounded-xl border border-dashed border-zinc-300 bg-zinc-50/50 px-6 py-8 text-center dark:border-zinc-700/80 dark:bg-zinc-950/40">
                    <div class="text-sm font-semibold text-zinc-800 dark:text-zinc-200">
                        Belum Ada Konsol PS3 yang Login
                    </div>
                </div>
            @endif
        </section>

        <!-- Quick Match Queue Card (4 cols) -->
        <section class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs xl:col-span-4 dark:border-zinc-800 dark:bg-zinc-900">
            <div class="flex items-center justify-between gap-2">
                <h2 class="text-sm font-bold text-zinc-900 dark:text-white">
                    Antrean Quick Match
                </h2>
                <span class="rounded-full bg-blue-500/15 px-2.5 py-0.5 text-xs font-bold text-blue-700 dark:text-blue-300">
                    {{ count($quickMatchQueue) }} antre
                </span>
            </div>

            <div class="mt-3.5 space-y-2.5">
                @forelse ($quickMatchQueue as $qm)
                    <div class="flex items-center justify-between rounded-xl border border-blue-200/80 bg-blue-50/60 p-3 dark:border-blue-900/50 dark:bg-blue-950/20">
                        <div>
                            <div class="text-sm font-bold text-zinc-900 dark:text-white">{{ $qm['name'] }}</div>
                            <div class="font-mono text-xs text-zinc-500 dark:text-zinc-400">{{ $qm['ip'] }}</div>
                        </div>
                        <div class="text-end">
                            <div class="text-xs font-semibold text-blue-700 dark:text-blue-300">Mengantri</div>
                            <div class="text-[11px] text-zinc-500 dark:text-zinc-400">{{ $qm['waiting_for'] }}</div>
                        </div>
                    </div>
                @empty
                    <div class="rounded-xl border border-dashed border-zinc-300 bg-zinc-50/50 px-4 py-7 text-center text-xs text-zinc-500 dark:border-zinc-700/80 dark:bg-zinc-950/40 dark:text-zinc-400">
                        Antrean Quick Match kosong.
                    </div>
                @endforelse
            </div>
        </section>
    </div>

    <!-- SECTION 2: Friendly Match & Team Play Room Cards -->
    <section class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs dark:border-zinc-800 dark:bg-zinc-900">
        <div class="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <h2 class="text-sm font-bold text-zinc-900 dark:text-white">
                Daftar Room Pertandingan (Friendly & Team Play)
            </h2>

            <div class="inline-flex w-fit items-center rounded-lg border border-zinc-200 bg-zinc-100 p-1 text-xs dark:border-zinc-700 dark:bg-zinc-800">
                @foreach (['all' => 'Semua', 'playing' => 'Bertanding', 'waiting' => 'Menunggu'] as $key => $label)
                    <button
                        type="button"
                        wire:click="setRoomFilter('{{ $key }}')"
                        @class([
                            'cursor-pointer rounded-md px-3 py-1 font-semibold transition',
                            'bg-blue-600 text-white shadow-2xs dark:bg-blue-500' => $roomFilter === $key,
                            'text-zinc-600 hover:text-zinc-900 dark:text-zinc-400 dark:hover:text-white' => $roomFilter !== $key,
                        ])
                    >
                        {{ $label }}
                    </button>
                @endforeach
            </div>
        </div>

        <div class="mt-4 grid gap-4 lg:grid-cols-2">
            @forelse ($filteredRooms as $room)
                <div class="flex flex-col justify-between rounded-xl border border-zinc-200 bg-zinc-50/70 p-4 dark:border-zinc-800 dark:bg-zinc-950/60">
                    <div class="flex flex-wrap items-center justify-between gap-2">
                        <div class="flex flex-wrap items-center gap-2">
                            <span class="rounded bg-zinc-200 px-2 py-0.5 font-mono text-xs font-bold text-zinc-800 dark:bg-zinc-800 dark:text-zinc-200">
                                #{{ $room['room_id'] }}
                            </span>
                            <span class="text-sm font-bold text-zinc-900 dark:text-white">
                                {{ $room['room_name'] }}
                            </span>
                            @if (! empty($room['lobby_name']))
                                <span class="rounded border border-blue-200 bg-blue-50 px-1.5 py-0.5 text-[11px] font-medium text-blue-700 dark:border-blue-800/60 dark:bg-blue-950/50 dark:text-blue-300">
                                    {{ $room['lobby_name'] }}
                                </span>
                            @endif
                            @if ($room['is_locked'])
                                <span class="inline-flex items-center gap-1 rounded border border-amber-200 bg-amber-50 px-1.5 py-0.5 text-[11px] font-medium text-amber-800 dark:border-amber-800/60 dark:bg-amber-950/50 dark:text-amber-300">
                                    <flux:icon.lock-closed class="size-3" />
                                    Sandi
                                </span>
                            @endif
                        </div>

                        @if ($room['status'] === 'playing')
                            <span class="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-xs font-bold text-emerald-800 dark:text-emerald-300">
                                <flux:icon.check-circle class="size-3.5 text-emerald-600 dark:text-emerald-400" />
                                {{ $room['status_label'] }}
                            </span>
                        @else
                            <span class="inline-flex items-center gap-1 rounded-full bg-amber-500/15 px-2.5 py-0.5 text-xs font-bold text-amber-800 dark:text-amber-300">
                                <flux:icon.clock class="size-3.5 text-amber-600 dark:text-amber-400" />
                                {{ $room['status_label'] }}
                            </span>
                        @endif
                    </div>

                    <div class="mt-3 grid items-stretch gap-2.5 sm:grid-cols-11">
                        <div class="rounded-xl border border-zinc-200 bg-white p-3 sm:col-span-5 dark:border-zinc-800 dark:bg-zinc-900">
                            <div class="text-[11px] font-semibold text-blue-600 uppercase dark:text-blue-400">Host</div>
                            <div class="mt-0.5 text-sm font-bold text-zinc-900 dark:text-white">{{ $room['home']['name'] }}</div>
                            <div class="font-mono text-[11px] text-zinc-500 dark:text-zinc-400">{{ $room['home']['ip'] }}</div>
                        </div>

                        <div class="flex items-center justify-center sm:col-span-1">
                            <span class="text-[11px] font-extrabold text-zinc-400">VS</span>
                        </div>

                        @if ($room['away'])
                            <div class="rounded-xl border border-zinc-200 bg-white p-3 sm:col-span-5 dark:border-zinc-800 dark:bg-zinc-900">
                                <div class="text-[11px] font-semibold text-sky-600 uppercase dark:text-sky-400">Tamu</div>
                                <div class="mt-0.5 text-sm font-bold text-zinc-900 dark:text-white">{{ $room['away']['name'] }}</div>
                                <div class="font-mono text-[11px] text-zinc-500 dark:text-zinc-400">{{ $room['away']['ip'] }}</div>
                            </div>
                        @else
                            <div class="flex items-center justify-center rounded-xl border border-dashed border-zinc-300 bg-white/50 p-3 text-center text-xs text-zinc-400 sm:col-span-5 dark:border-zinc-700/80 dark:bg-zinc-900/40">
                                Menunggu lawan...
                            </div>
                        @endif
                    </div>
                </div>
            @empty
                <div class="flex flex-col items-center justify-center rounded-xl border border-dashed border-zinc-300 bg-zinc-50/50 px-6 py-9 text-center lg:col-span-2 dark:border-zinc-700/80 dark:bg-zinc-950/40">
                    <flux:icon.tv class="size-8 text-zinc-400 dark:text-zinc-500" />
                    <div class="mt-2 text-sm font-bold text-zinc-900 dark:text-white">
                        Tidak Ada Room Pertandingan yang Ditampilkan
                    </div>
                </div>
            @endforelse
        </div>
    </section>
</div>
