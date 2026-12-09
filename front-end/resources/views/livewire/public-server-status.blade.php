<div wire:poll.{{ $pollSeconds }}s="pollRefresh" class="space-y-5">
    <!-- Hero Status Banner (Compact & High-Contrast Blue) -->
    @if ($healthState === 'online')
        <section class="rounded-2xl border border-blue-200 bg-gradient-to-br from-blue-50/90 via-white to-white p-5 shadow-xs sm:p-6 dark:border-blue-900/60 dark:from-blue-950/40 dark:via-zinc-900 dark:to-zinc-900">
            <div class="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
                <div class="space-y-1.5">
                    <div class="flex flex-wrap items-center gap-2">
                        <span class="inline-flex items-center gap-2 rounded-full border border-blue-300 bg-blue-100/80 px-3 py-1 text-xs font-bold tracking-wide text-blue-800 uppercase dark:border-blue-800 dark:bg-blue-950/80 dark:text-blue-300">
                            <span class="relative flex size-2.5">
                                <span class="absolute inline-flex h-full w-full animate-ping rounded-full bg-blue-400 opacity-75"></span>
                                <span class="relative inline-flex size-2.5 rounded-full bg-blue-500"></span>
                            </span>
                            Server Menyala Normal
                        </span>

                        <span class="rounded-full border border-zinc-200 bg-white px-2.5 py-1 text-xs font-semibold text-zinc-700 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-200">
                            {{ $crowdLabel }} • Aktif {{ $server['uptime_label'] ?? '-' }}
                        </span>
                    </div>

                    <h1 class="text-xl font-extrabold tracking-tight text-zinc-900 sm:text-2xl dark:text-white">
                        Server PES 2018 (PS3) Siap Dimainkan
                    </h1>
                </div>

                <div class="flex flex-wrap gap-2">
                    <flux:button size="sm" variant="primary" :href="route('public.guide')" icon="book-open" wire:navigate>
                        Panduan DNS
                    </flux:button>
                    <flux:button size="sm" variant="subtle" :href="route('public.billing')" icon="magnifying-glass" wire:navigate>
                        Cek Billing PSN
                    </flux:button>
                </div>
            </div>
        </section>
    @elseif ($healthState === 'degraded')
        <section class="rounded-2xl border border-amber-200 bg-gradient-to-br from-amber-50/90 via-white to-white p-5 shadow-xs sm:p-6 dark:border-amber-900/60 dark:from-amber-950/40 dark:via-zinc-900 dark:to-zinc-900">
            <div class="space-y-1.5">
                <span class="inline-flex items-center gap-2 rounded-full border border-amber-300 bg-amber-100 px-3 py-1 text-xs font-bold tracking-wide text-amber-800 uppercase dark:border-amber-800 dark:bg-amber-950/90 dark:text-amber-300">
                    <span class="size-2.5 rounded-full bg-amber-500"></span>
                    Terdeteksi Gangguan Layanan
                </span>
                <h1 class="text-xl font-extrabold tracking-tight text-zinc-900 sm:text-2xl dark:text-white">
                    Sebagian Komponen Jaringan Sedang Dipulihkan
                </h1>
            </div>
        </section>
    @else
        <section class="rounded-2xl border border-rose-200 bg-gradient-to-br from-rose-50/95 via-white to-white p-5 shadow-xs sm:p-6 dark:border-rose-900/70 dark:from-rose-950/40 dark:via-zinc-900 dark:to-zinc-900">
            <div class="space-y-1.5">
                <span class="inline-flex items-center gap-2 rounded-full border border-rose-300 bg-rose-100 px-3 py-1 text-xs font-bold tracking-wide text-rose-800 uppercase dark:border-rose-800 dark:bg-rose-950/90 dark:text-rose-300">
                    <span class="size-2.5 rounded-full bg-rose-600 dark:bg-rose-500"></span>
                    Server Sedang Mati
                </span>
                <h1 class="text-xl font-extrabold tracking-tight text-zinc-900 sm:text-2xl dark:text-white">
                    Mesin Server Belum Aktif / Sedang Dirawat
                </h1>
            </div>
        </section>
    @endif

    <!-- 4 Key Priority Live Counters -->
    <div class="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <div class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs dark:border-zinc-800 dark:bg-zinc-900">
            <div class="text-xs font-semibold text-zinc-500 dark:text-zinc-400">Pemain Online Saat Ini</div>
            <div class="mt-2 flex items-baseline gap-1.5">
                <span class="text-3xl font-extrabold text-blue-600 dark:text-blue-400">{{ $stats['connected_ps3'] ?? 0 }}</span>
                <span class="text-xs font-medium text-zinc-500 dark:text-zinc-400">pemain</span>
            </div>
        </div>

        <div class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs dark:border-zinc-800 dark:bg-zinc-900">
            <div class="text-xs font-semibold text-zinc-500 dark:text-zinc-400">Sedang Mengantri</div>
            <div class="mt-2 flex items-baseline gap-1.5">
                <span class="text-3xl font-extrabold text-sky-600 dark:text-sky-400">{{ $stats['queued_players'] ?? 0 }}</span>
                <span class="text-xs font-medium text-zinc-500 dark:text-zinc-400">mencari lawan</span>
            </div>
        </div>

        <div class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs dark:border-zinc-800 dark:bg-zinc-900">
            <div class="text-xs font-semibold text-zinc-500 dark:text-zinc-400">Pertandingan Berjalan</div>
            <div class="mt-2 flex items-baseline gap-1.5">
                <span class="text-3xl font-extrabold text-indigo-600 dark:text-indigo-400">{{ $stats['active_matches'] ?? 0 }}</span>
                <span class="text-xs font-medium text-zinc-500 dark:text-zinc-400">laga aktif</span>
            </div>
        </div>

        <div class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs dark:border-zinc-800 dark:bg-zinc-900">
            <div class="text-xs font-semibold text-zinc-500 dark:text-zinc-400">Room Terbuka</div>
            <div class="mt-2 flex items-baseline gap-1.5">
                <span class="text-3xl font-extrabold text-zinc-900 dark:text-white">{{ $stats['waiting_rooms'] ?? 0 }}</span>
                <span class="text-xs font-medium text-zinc-500 dark:text-zinc-400">kamar 1v1</span>
            </div>
        </div>
    </div>

    <!-- Bottom Compact Row: DNS Copy + Service Health -->
    <div class="grid gap-5 lg:grid-cols-12">
        <!-- DNS Quick Card -->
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
            class="flex flex-col justify-between rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs lg:col-span-5 dark:border-zinc-800 dark:bg-zinc-900"
        >
            <div class="space-y-3">
                <div class="flex items-center justify-between">
                    <h2 class="text-sm font-bold text-zinc-900 dark:text-white">DNS Konsol PS3</h2>
                    <a href="{{ route('public.guide') }}" wire:navigate class="text-xs font-semibold text-blue-600 hover:underline dark:text-blue-400">
                        Cara Pasang →
                    </a>
                </div>

                <div class="rounded-xl border border-blue-200 bg-blue-50/60 p-3.5 dark:border-blue-900/60 dark:bg-blue-950/30">
                    <div class="text-[11px] font-medium text-zinc-500 dark:text-zinc-400">Primary DNS</div>
                    <div class="mt-0.5 flex items-center justify-between gap-2">
                        <span class="font-mono text-2xl font-extrabold text-blue-600 dark:text-blue-400">
                            {{ $server['lan_ip'] ?? config('services.pes_server.lan_ip', '192.168.1.10') }}
                        </span>
                        <button
                            type="button"
                            x-on:click="copyIp('{{ $server['lan_ip'] ?? config('services.pes_server.lan_ip', '192.168.1.10') }}')"
                            class="cursor-pointer rounded-lg border border-zinc-300 bg-white px-2.5 py-1 text-xs font-semibold text-zinc-700 hover:bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-200"
                        >
                            <span x-show="!copied">Salin</span>
                            <span x-show="copied" x-cloak class="text-blue-600 dark:text-blue-400">Tersalin</span>
                        </button>
                    </div>
                </div>

                <div class="flex items-center justify-between rounded-xl border border-zinc-200 bg-zinc-50 px-3.5 py-2.5 text-xs dark:border-zinc-800 dark:bg-zinc-950">
                    <span class="text-zinc-500 dark:text-zinc-400">Secondary DNS</span>
                    <span class="font-mono font-bold text-zinc-900 dark:text-white">{{ $server['secondary_dns'] ?? '8.8.8.8' }}</span>
                </div>
            </div>
        </section>

        <!-- Compact Service Health -->
        <section class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs lg:col-span-7 dark:border-zinc-800 dark:bg-zinc-900">
            <div class="flex items-center justify-between">
                <h2 class="text-sm font-bold text-zinc-900 dark:text-white">Layanan Jaringan</h2>
                <span class="text-xs text-zinc-500 dark:text-zinc-400">Dicek {{ $server['last_checked'] ?? '-' }}</span>
            </div>

            <div class="mt-3.5 grid gap-2.5 sm:grid-cols-2">
                @foreach ($services as $svc)
                    @if ($svc['key'] !== 'internal_api')
                        <div class="flex items-center justify-between rounded-xl border border-zinc-200/90 bg-zinc-50/70 px-3.5 py-3 dark:border-zinc-800 dark:bg-zinc-950/60">
                            <span class="text-xs font-bold text-zinc-800 dark:text-zinc-200">
                                {{ $svc['name'] }}
                            </span>
                            @if ($svc['online'])
                                <span class="inline-flex items-center gap-1 rounded-full bg-blue-500/15 px-2.5 py-0.5 text-[11px] font-bold text-blue-700 dark:text-blue-300">
                                    <span class="size-1.5 rounded-full bg-blue-500"></span>
                                    Normal
                                </span>
                            @else
                                <span class="inline-flex items-center gap-1 rounded-full bg-rose-500/15 px-2.5 py-0.5 text-[11px] font-bold text-rose-700 dark:text-rose-300">
                                    <span class="size-1.5 rounded-full bg-rose-500"></span>
                                    Mati
                                </span>
                            @endif
                        </div>
                    @endif
                @endforeach
            </div>
        </section>
    </div>
</div>
