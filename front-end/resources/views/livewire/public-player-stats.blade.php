<div wire:poll.{{ $pollSeconds }}s="pollRefresh" class="space-y-5">
    <!-- Header & Pencarian Pemain Publik -->
    <section class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-xs sm:p-6 dark:border-zinc-800 dark:bg-zinc-900">
        <div class="flex flex-col gap-4 md:flex-row md:items-center md:justify-between">
            <div class="space-y-1">
                <div class="flex flex-wrap items-center gap-2">
                    <span class="inline-flex items-center gap-1.5 rounded-full border border-blue-200 bg-blue-50 px-2.5 py-0.5 text-[11px] font-bold tracking-wide text-blue-800 uppercase dark:border-blue-800 dark:bg-blue-950/60 dark:text-blue-200">
                        <flux:icon.trophy class="size-3.5" />
                        Ringkasan Publik
                    </span>
                    <span class="text-xs text-zinc-500 dark:text-zinc-400">
                        Update {{ $lastUpdated }}
                        @if ($dataSource === 'sqlite_fallback')
                            • Mode Arsip Lokal
                        @endif
                    </span>
                </div>
                <h1 class="text-xl font-extrabold tracking-tight text-zinc-900 sm:text-2xl dark:text-white">
                    Statistik &amp; Klasemen Pemain
                </h1>
                <p class="text-xs text-zinc-600 dark:text-zinc-300">
                    Rekap otomatis seluruh mode online (Friendly 1v1, Quick Match, Online Divisions, Competition, &amp; Team Play 11v11). Tanpa perlu login admin.
                </p>
            </div>

            <form wire:submit="applySearch" class="flex w-full items-center gap-2 md:w-auto">
                <flux:input
                    wire:model="searchQuery"
                    icon="magnifying-glass"
                    placeholder="Cari nama / ID PSN..."
                    class="w-full md:w-64"
                    data-test="public-stats-search-input"
                />
                <flux:button type="submit" variant="primary" size="sm" class="cursor-pointer shrink-0">
                    Cari
                </flux:button>
                @if ($searchQuery !== '')
                    <flux:button type="button" variant="ghost" size="sm" wire:click="clearSearch" class="cursor-pointer shrink-0">
                        Reset
                    </flux:button>
                @endif
            </form>
        </div>
    </section>

    <!-- Ringkasan Global -->
    @php
        $byMode = $totals['by_mode'] ?? [];
        $activeModesCount = count(array_filter([
            (int) ($byMode['online_divisions'] ?? 0),
            (int) ($byMode['quick_match'] ?? 0),
            (int) ($byMode['friendly'] ?? 0),
            (int) ($byMode['online_competition'] ?? 0),
            (int) ($byMode['teamplay'] ?? 0),
        ], fn (int $v): bool => $v > 0));
    @endphp
    <section aria-label="Ringkasan statistik server" class="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <div class="rounded-2xl border border-blue-200 bg-blue-50/70 px-4 py-3.5 dark:border-blue-900/70 dark:bg-blue-950/35">
            <div class="text-xs font-semibold text-zinc-700 dark:text-zinc-300">Total Pemain</div>
            <div class="mt-1 text-2xl font-extrabold text-blue-700 dark:text-blue-300">{{ $totals['registered_players'] ?? 0 }}</div>
        </div>
        <div class="rounded-2xl border border-emerald-200 bg-emerald-50/70 px-4 py-3.5 dark:border-emerald-900/70 dark:bg-emerald-950/35">
            <div class="text-xs font-semibold text-zinc-700 dark:text-zinc-300">Online Sekarang</div>
            <div class="mt-1 text-2xl font-extrabold text-emerald-700 dark:text-emerald-300">{{ $totals['online_now'] ?? 0 }}</div>
        </div>
        <div class="rounded-2xl border border-violet-200 bg-violet-50/70 px-4 py-3.5 dark:border-violet-900/70 dark:bg-violet-950/35">
            <div class="text-xs font-semibold text-zinc-700 dark:text-zinc-300">Total Pertandingan</div>
            <div class="mt-1 text-2xl font-extrabold text-violet-700 dark:text-violet-300">{{ $totals['total_matches'] ?? 0 }}</div>
        </div>
        <div class="rounded-2xl border border-amber-200 bg-amber-50/70 px-4 py-3.5 dark:border-amber-900/70 dark:bg-amber-950/35">
            <div class="text-xs font-semibold text-zinc-700 dark:text-zinc-300">Mode Tercatat</div>
            <div class="mt-1 text-2xl font-extrabold text-amber-700 dark:text-amber-300">{{ $activeModesCount }}/5</div>
        </div>
    </section>

    <!-- Breakdown per 5 Mode -->
    <div class="flex flex-wrap gap-2 text-xs font-semibold">
        <span class="rounded-full border border-zinc-200 bg-white px-3 py-1 text-zinc-700 dark:border-zinc-800 dark:bg-zinc-900 dark:text-zinc-200">
            Divisions: <strong>{{ $byMode['online_divisions'] ?? 0 }}</strong>
        </span>
        <span class="rounded-full border border-zinc-200 bg-white px-3 py-1 text-zinc-700 dark:border-zinc-800 dark:bg-zinc-900 dark:text-zinc-200">
            Quick Match: <strong>{{ $byMode['quick_match'] ?? 0 }}</strong>
        </span>
        <span class="rounded-full border border-zinc-200 bg-white px-3 py-1 text-zinc-700 dark:border-zinc-800 dark:bg-zinc-900 dark:text-zinc-200">
            Friendly 1v1: <strong>{{ $byMode['friendly'] ?? 0 }}</strong>
        </span>
        <span class="rounded-full border border-zinc-200 bg-white px-3 py-1 text-zinc-700 dark:border-zinc-800 dark:bg-zinc-900 dark:text-zinc-200">
            Competition: <strong>{{ $byMode['online_competition'] ?? 0 }}</strong>
        </span>
        <span class="rounded-full border border-zinc-200 bg-white px-3 py-1 text-zinc-700 dark:border-zinc-800 dark:bg-zinc-900 dark:text-zinc-200">
            Team Play 11v11: <strong>{{ $byMode['teamplay'] ?? 0 }}</strong>
        </span>
    </div>

    <!-- Kartu Ringkasan Pemain (Muncul Saat Pencarian Cocok) -->
    @if ($playerDetail !== null)
        <section class="rounded-2xl border border-blue-200 bg-white p-5 shadow-xs dark:border-blue-900/70 dark:bg-zinc-900" data-test="public-stats-player-detail">
            <div class="flex flex-wrap items-center justify-between gap-3 border-b border-zinc-200 pb-3 dark:border-zinc-800">
                <div>
                    <div class="text-[11px] font-bold tracking-wide text-blue-600 uppercase dark:text-blue-400">Profil Pemain</div>
                    <h2 class="text-lg font-extrabold text-zinc-900 dark:text-white">{{ $playerDetail['name'] }}</h2>
                </div>
                <div class="flex flex-wrap items-center gap-2 text-xs font-bold">
                    <span class="rounded-lg bg-blue-600 px-2.5 py-1 text-white">{{ $playerDetail['division'] }}</span>
                    <span class="rounded-lg border border-zinc-300 px-2.5 py-1 text-zinc-800 dark:border-zinc-700 dark:text-zinc-100">ELO {{ $playerDetail['rating'] }}</span>
                    <span class="rounded-lg border border-emerald-300 bg-emerald-50 px-2.5 py-1 text-emerald-800 dark:border-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-200">Courtesy {{ $playerDetail['manner'] }}</span>
                    <span class="rounded-lg border border-amber-300 bg-amber-50 px-2.5 py-1 text-amber-800 dark:border-amber-800 dark:bg-amber-950/60 dark:text-amber-200">{{ number_format((int) ($playerDetail['gp'] ?? 0)) }} GP</span>
                </div>
            </div>
            <div class="mt-4 grid grid-cols-2 gap-2.5 text-xs sm:grid-cols-5">
                <div class="rounded-xl border border-zinc-200 bg-zinc-50 p-3 dark:border-zinc-800 dark:bg-zinc-950">
                    <div class="font-semibold text-zinc-500 dark:text-zinc-400">Divisions</div>
                    <div class="mt-1 font-extrabold text-zinc-900 dark:text-white">
                        {{ $playerDetail['divisions']['wins'] ?? 0 }}W-{{ $playerDetail['divisions']['draws'] ?? 0 }}D-{{ $playerDetail['divisions']['losses'] ?? 0 }}L
                    </div>
                </div>
                <div class="rounded-xl border border-zinc-200 bg-zinc-50 p-3 dark:border-zinc-800 dark:bg-zinc-950">
                    <div class="font-semibold text-zinc-500 dark:text-zinc-400">Quick Match</div>
                    <div class="mt-1 font-extrabold text-zinc-900 dark:text-white">
                        {{ $playerDetail['quickmatch']['wins'] ?? 0 }}W-{{ $playerDetail['quickmatch']['draws'] ?? 0 }}D-{{ $playerDetail['quickmatch']['losses'] ?? 0 }}L
                    </div>
                </div>
                <div class="rounded-xl border border-zinc-200 bg-zinc-50 p-3 dark:border-zinc-800 dark:bg-zinc-950">
                    <div class="font-semibold text-zinc-500 dark:text-zinc-400">Friendly 1v1</div>
                    <div class="mt-1 font-extrabold text-zinc-900 dark:text-white">
                        {{ $playerDetail['friendly']['wins'] ?? 0 }}W-{{ $playerDetail['friendly']['draws'] ?? 0 }}D-{{ $playerDetail['friendly']['losses'] ?? 0 }}L
                    </div>
                </div>
                <div class="rounded-xl border border-zinc-200 bg-zinc-50 p-3 dark:border-zinc-800 dark:bg-zinc-950">
                    <div class="font-semibold text-zinc-500 dark:text-zinc-400">Competition</div>
                    <div class="mt-1 font-extrabold text-zinc-900 dark:text-white">
                        {{ $playerDetail['competition']['wins'] ?? 0 }}W • {{ $playerDetail['competition']['goals'] ?? 0 }} Gol
                    </div>
                </div>
                <div class="rounded-xl border border-zinc-200 bg-zinc-50 p-3 dark:border-zinc-800 dark:bg-zinc-950">
                    <div class="font-semibold text-zinc-500 dark:text-zinc-400">Team Play</div>
                    <div class="mt-1 font-extrabold text-zinc-900 dark:text-white">
                        Pos {{ $playerDetail['teamplay']['position_rating'] ?? 400 }} • Role {{ $playerDetail['teamplay']['role_rating'] ?? 400 }}
                    </div>
                </div>
            </div>
        </section>
    @endif

    <!-- Tab Navigasi -->
    <div class="flex flex-wrap gap-1.5 rounded-xl border border-zinc-200 bg-white p-1.5 text-xs font-semibold dark:border-zinc-800 dark:bg-zinc-900">
        @foreach ([
            'divisions' => 'Online Divisions',
            'competitions' => 'Online Competition',
            'teamplay' => 'Team Play 11v11',
            'matches' => 'Riwayat Match',
        ] as $key => $label)
            <button
                type="button"
                wire:click="setTab('{{ $key }}')"
                @class([
                    'cursor-pointer rounded-lg px-3.5 py-2 transition',
                    'bg-blue-600 text-white shadow-2xs dark:bg-blue-500' => $activeTab === $key,
                    'text-zinc-600 hover:bg-zinc-100 hover:text-zinc-900 dark:text-zinc-300 dark:hover:bg-zinc-800 dark:hover:text-white' => $activeTab !== $key,
                ])
            >
                {{ $label }}
            </button>
        @endforeach
    </div>

    <!-- Konten Tab -->
    @if ($activeTab === 'divisions')
        <section class="overflow-hidden rounded-2xl border border-zinc-200 bg-white shadow-xs dark:border-zinc-800 dark:bg-zinc-900">
            <div class="border-b border-zinc-200 px-5 py-3.5 dark:border-zinc-800">
                <h2 class="text-sm font-bold text-zinc-900 dark:text-white">Klasemen Online Divisions (ELO Rating)</h2>
            </div>
            @if ($divisionsLeaderboard === [])
                <div class="p-8 text-center text-xs text-zinc-500 dark:text-zinc-400">
                    Belum ada data pertandingan Online Divisions yang tercatat.
                </div>
            @else
                <div class="overflow-x-auto">
                    <table class="w-full text-left text-xs">
                        <thead class="border-b border-zinc-200 bg-zinc-50 text-[11px] font-bold tracking-wider text-zinc-600 uppercase dark:border-zinc-800 dark:bg-zinc-950 dark:text-zinc-400">
                            <tr>
                                <th class="px-4 py-3">#</th>
                                <th class="px-4 py-3">Pemain</th>
                                <th class="px-4 py-3">Divisi</th>
                                <th class="px-4 py-3 text-right">Rating</th>
                                <th class="px-4 py-3 text-center">W-D-L</th>
                                <th class="px-4 py-3 text-center">Gol</th>
                                <th class="px-4 py-3 text-center">Courtesy</th>
                            </tr>
                        </thead>
                        <tbody class="divide-y divide-zinc-200 dark:divide-zinc-800">
                            @foreach ($divisionsLeaderboard as $row)
                                <tr class="hover:bg-zinc-50 dark:hover:bg-zinc-800/50">
                                    <td class="px-4 py-3 font-bold text-zinc-500 dark:text-zinc-400">{{ $row['rank'] }}</td>
                                    <td class="px-4 py-3 font-bold text-zinc-900 dark:text-white">{{ $row['name'] }}</td>
                                    <td class="px-4 py-3">
                                        <span class="rounded bg-blue-100 px-2 py-0.5 font-bold text-blue-800 dark:bg-blue-950 dark:text-blue-300">{{ $row['division'] }}</span>
                                    </td>
                                    <td class="px-4 py-3 text-right font-mono font-extrabold text-zinc-900 dark:text-white">{{ $row['rating'] }}</td>
                                    <td class="px-4 py-3 text-center font-mono text-zinc-700 dark:text-zinc-200">{{ $row['wins'] }}-{{ $row['draws'] }}-{{ $row['losses'] }}</td>
                                    <td class="px-4 py-3 text-center font-mono text-zinc-700 dark:text-zinc-200">{{ $row['goals'] }}:{{ $row['lost_goals'] }}</td>
                                    <td class="px-4 py-3 text-center">
                                        <span class="rounded bg-emerald-100 px-2 py-0.5 font-bold text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300">{{ $row['manner'] }}</span>
                                    </td>
                                </tr>
                            @endforeach
                        </tbody>
                    </table>
                </div>
            @endif
        </section>
    @elseif ($activeTab === 'competitions')
        <div class="space-y-4">
            @forelse ($competitions['complg'] ?? [] as $comp)
                <section class="overflow-hidden rounded-2xl border border-zinc-200 bg-white shadow-xs dark:border-zinc-800 dark:bg-zinc-900">
                    <div class="flex flex-wrap items-center justify-between gap-2 border-b border-zinc-200 px-5 py-3.5 dark:border-zinc-800">
                        <div>
                            <h2 class="text-sm font-bold text-zinc-900 dark:text-white">{{ $comp['compe_name'] }}</h2>
                            <div class="text-[11px] text-zinc-500 dark:text-zinc-400">
                                Peserta: {{ $comp['player_count'] }} • Match: {{ $comp['match_count'] }}
                                @if (! empty($comp['champion_name']))
                                    • Juara: <strong class="text-amber-600 dark:text-amber-400">{{ $comp['champion_name'] }}</strong>
                                @endif
                            </div>
                        </div>
                        <span class="rounded-full bg-zinc-100 px-2.5 py-0.5 text-[11px] font-bold text-zinc-700 uppercase dark:bg-zinc-800 dark:text-zinc-200">
                            {{ $comp['is_pre_end'] === 'YES' ? ('Playoff ' . ($comp['playoff_round'] ?? '')) : $comp['status'] }}
                        </span>
                    </div>
                    @if (! empty($comp['standings']))
                        <div class="overflow-x-auto">
                            <table class="w-full text-left text-xs">
                                <thead class="border-b border-zinc-200 bg-zinc-50 text-[11px] font-bold text-zinc-600 uppercase dark:border-zinc-800 dark:bg-zinc-950 dark:text-zinc-400">
                                    <tr>
                                        <th class="px-4 py-2.5">#</th>
                                        <th class="px-4 py-2.5">Pemain</th>
                                        <th class="px-4 py-2.5">Tim</th>
                                        <th class="px-4 py-2.5 text-center">W-D-L</th>
                                        <th class="px-4 py-2.5 text-center">Gol</th>
                                        <th class="px-4 py-2.5 text-right">Poin</th>
                                    </tr>
                                </thead>
                                <tbody class="divide-y divide-zinc-200 dark:divide-zinc-800">
                                    @foreach ($comp['standings'] as $st)
                                        <tr>
                                            <td class="px-4 py-2.5 font-bold text-zinc-500">{{ $st['rank'] }}</td>
                                            <td class="px-4 py-2.5 font-bold text-zinc-900 dark:text-white">{{ $st['name'] }}</td>
                                            <td class="px-4 py-2.5 text-zinc-600 dark:text-zinc-300">{{ $st['team_name'] ?: '-' }}</td>
                                            <td class="px-4 py-2.5 text-center font-mono">{{ $st['wins'] }}-{{ $st['draws'] }}-{{ $st['losses'] }}</td>
                                            <td class="px-4 py-2.5 text-center font-mono">{{ $st['goals'] }}:{{ $st['lost_goals'] }}</td>
                                            <td class="px-4 py-2.5 text-right font-mono font-extrabold text-blue-600 dark:text-blue-400">{{ $st['points'] }}</td>
                                        </tr>
                                    @endforeach
                                </tbody>
                            </table>
                        </div>
                    @else
                        <div class="p-5 text-center text-xs text-zinc-500 dark:text-zinc-400">Belum ada hasil pertandingan pada turnamen ini.</div>
                    @endif
                </section>
            @empty
                <section class="rounded-2xl border border-zinc-200 bg-white p-8 text-center text-xs text-zinc-500 dark:border-zinc-800 dark:bg-zinc-900 dark:text-zinc-400">
                    Belum ada kompetisi Online Competition yang tersedia.
                </section>
            @endforelse
        </div>
    @elseif ($activeTab === 'teamplay')
        <section class="overflow-hidden rounded-2xl border border-zinc-200 bg-white shadow-xs dark:border-zinc-800 dark:bg-zinc-900">
            <div class="border-b border-zinc-200 px-5 py-3.5 dark:border-zinc-800">
                <h2 class="text-sm font-bold text-zinc-900 dark:text-white">Peringkat Team Play 11v11 / 11vCOM</h2>
            </div>
            @if ($teamplayLeaderboard === [])
                <div class="p-8 text-center text-xs text-zinc-500 dark:text-zinc-400">
                    Belum ada data rating Team Play 11v11 yang tercatat.
                </div>
            @else
                <div class="overflow-x-auto">
                    <table class="w-full text-left text-xs">
                        <thead class="border-b border-zinc-200 bg-zinc-50 text-[11px] font-bold text-zinc-600 uppercase dark:border-zinc-800 dark:bg-zinc-950 dark:text-zinc-400">
                            <tr>
                                <th class="px-4 py-3">#</th>
                                <th class="px-4 py-3">Pemain</th>
                                <th class="px-4 py-3 text-center">Posisi Terbaik</th>
                                <th class="px-4 py-3 text-right">Position Rating</th>
                                <th class="px-4 py-3 text-right">Role Rating</th>
                                <th class="px-4 py-3 text-center">Laga</th>
                            </tr>
                        </thead>
                        <tbody class="divide-y divide-zinc-200 dark:divide-zinc-800">
                            @foreach ($teamplayLeaderboard as $tp)
                                <tr>
                                    <td class="px-4 py-3 font-bold text-zinc-500">{{ $tp['rank'] }}</td>
                                    <td class="px-4 py-3 font-bold text-zinc-900 dark:text-white">{{ $tp['name'] }}</td>
                                    <td class="px-4 py-3 text-center">
                                        <span class="rounded bg-violet-100 px-2 py-0.5 font-bold text-violet-800 dark:bg-violet-950 dark:text-violet-300">{{ $tp['best_position'] }}</span>
                                    </td>
                                    <td class="px-4 py-3 text-right font-mono font-extrabold text-zinc-900 dark:text-white">{{ $tp['position_rating'] }}</td>
                                    <td class="px-4 py-3 text-right font-mono font-bold text-zinc-700 dark:text-zinc-200">{{ $tp['role_rating'] }}</td>
                                    <td class="px-4 py-3 text-center font-mono text-zinc-600 dark:text-zinc-300">{{ max((int) $tp['position_matches'], (int) $tp['role_matches']) }}</td>
                                </tr>
                            @endforeach
                        </tbody>
                    </table>
                </div>
            @endif
        </section>
    @else
        <section class="overflow-hidden rounded-2xl border border-zinc-200 bg-white shadow-xs dark:border-zinc-800 dark:bg-zinc-900">
            <div class="border-b border-zinc-200 px-5 py-3.5 dark:border-zinc-800">
                <h2 class="text-sm font-bold text-zinc-900 dark:text-white">Riwayat Pertandingan Terbaru (Semua Mode)</h2>
            </div>
            @if ($recentMatches === [])
                <div class="p-8 text-center text-xs text-zinc-500 dark:text-zinc-400">
                    Belum ada pertandingan selesai yang tercatat.
                </div>
            @else
                <div class="divide-y divide-zinc-200 dark:divide-zinc-800">
                    @foreach ($recentMatches as $m)
                        <div class="flex flex-wrap items-center justify-between gap-2 px-5 py-3 text-xs">
                            <div class="flex items-center gap-2">
                                <span class="rounded bg-zinc-100 px-2 py-0.5 text-[10px] font-bold text-zinc-700 uppercase dark:bg-zinc-800 dark:text-zinc-200">
                                    {{ $m['mode_label'] }}
                                </span>
                                <span class="font-bold text-zinc-900 dark:text-white">{{ $m['home_name'] }}</span>
                                <span class="font-mono font-extrabold text-blue-600 dark:text-blue-400">{{ $m['home_score'] }} - {{ $m['away_score'] }}</span>
                                <span class="font-bold text-zinc-900 dark:text-white">{{ $m['away_name'] }}</span>
                            </div>
                            <span class="text-[11px] text-zinc-500 dark:text-zinc-400">
                                {{ ! empty($m['played_at']) ? \Carbon\Carbon::createFromTimestamp((int) $m['played_at'])->format('d/m H:i') : '-' }}
                            </span>
                        </div>
                    @endforeach
                </div>
            @endif
        </section>
    @endif
</div>
