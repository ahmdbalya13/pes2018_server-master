<div wire:poll.{{ $pollSeconds }}s="pollRefresh" class="space-y-5">
    <!-- Hero Status Banner (Susun Vertikal: Status Hijau/Kuning/Merah, Tombol Utama Biru) -->
    @if ($healthState === 'online')
        <section class="rounded-2xl border border-emerald-300 bg-emerald-50/70 p-5 shadow-xs sm:p-6 dark:border-emerald-800/80 dark:bg-emerald-950/35">
            <div class="flex flex-col gap-3.5">
                <div class="flex flex-wrap items-center justify-between gap-2">
                    <span class="inline-flex items-center gap-1.5 rounded-full border border-emerald-300 bg-emerald-100 px-3 py-1 text-xs font-bold tracking-wide text-emerald-900 uppercase dark:border-emerald-700 dark:bg-emerald-900/60 dark:text-emerald-200">
                        <flux:icon.check-circle class="size-3.5 text-emerald-600 dark:text-emerald-400" />
                        Server Menyala Normal
                    </span>

                    <span class="inline-flex items-center gap-1.5 rounded-full border border-emerald-200/80 bg-white/80 px-2.5 py-0.5 text-xs font-medium text-zinc-700 dark:border-zinc-700 dark:bg-zinc-800/90 dark:text-zinc-200">
                        {{ $crowdLabel }} • {{ $server['uptime_phrase'] ?? ($server['uptime_label'] ?? '-') }}
                    </span>
                </div>

                <h1 class="text-xl font-extrabold tracking-tight text-zinc-900 sm:text-2xl dark:text-white">
                    Server PES 2018 (PS3) Siap Dimainkan
                </h1>

                <div class="flex flex-wrap gap-2 pt-0.5">
                    <flux:button size="sm" variant="primary" :href="route('public.stats')" icon="trophy" wire:navigate>
                        Statistik &amp; Klasemen
                    </flux:button>
                    <flux:button size="sm" variant="subtle" :href="route('public.guide')" icon="book-open" wire:navigate>
                        Panduan DNS
                    </flux:button>
                    <flux:button size="sm" variant="subtle" :href="route('public.billing')" icon="magnifying-glass" wire:navigate>
                        Cek Billing PSN
                    </flux:button>
                </div>
            </div>
        </section>
    @elseif ($healthState === 'degraded')
        <section class="rounded-2xl border border-amber-300 bg-amber-50/70 p-5 shadow-xs sm:p-6 dark:border-amber-800/80 dark:bg-amber-950/35">
            <div class="space-y-2">
                <span class="inline-flex items-center gap-1.5 rounded-full border border-amber-300 bg-amber-100 px-3 py-1 text-xs font-bold tracking-wide text-amber-900 uppercase dark:border-amber-800 dark:bg-amber-950/90 dark:text-amber-300">
                    <flux:icon.exclamation-triangle class="size-3.5 text-amber-600 dark:text-amber-400" />
                    Terdeteksi Gangguan Layanan
                </span>
                <h1 class="text-xl font-extrabold tracking-tight text-zinc-900 sm:text-2xl dark:text-white">
                    Sebagian Komponen Jaringan Sedang Dipulihkan
                </h1>
            </div>
        </section>
    @else
        <section class="rounded-2xl border border-red-300 bg-red-50/70 p-5 shadow-xs sm:p-6 dark:border-red-800/80 dark:bg-red-950/35">
            <div class="space-y-2">
                <span class="inline-flex items-center gap-1.5 rounded-full border border-red-300 bg-red-100 px-3 py-1 text-xs font-bold tracking-wide text-red-900 uppercase dark:border-red-800 dark:bg-red-950/90 dark:text-red-300">
                    <flux:icon.x-circle class="size-3.5 text-red-600 dark:text-red-400" />
                    Server Sedang Mati
                </span>
                <h1 class="text-xl font-extrabold tracking-tight text-zinc-900 sm:text-2xl dark:text-white">
                    Mesin Server Belum Aktif / Sedang Dirawat
                </h1>
            </div>
        </section>
    @endif

    <!-- Satu Baris Statistik Ringkas Berwarna -->
    <section aria-label="Statistik pemain server" class="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <div class="flex items-center justify-between gap-2 rounded-2xl border border-blue-200 bg-blue-50/60 px-4 py-3 shadow-2xs dark:border-blue-900/70 dark:bg-blue-950/35">
            <span class="text-xs font-semibold text-zinc-700 dark:text-zinc-200">Pemain Online Saat Ini</span>
            <span class="text-xl font-extrabold text-blue-700 dark:text-blue-300">{{ $stats['connected_ps3'] ?? 0 }}</span>
        </div>

        <div class="flex items-center justify-between gap-2 rounded-2xl border border-amber-200 bg-amber-50/60 px-4 py-3 shadow-2xs dark:border-amber-900/70 dark:bg-amber-950/35">
            <span class="text-xs font-semibold text-zinc-700 dark:text-zinc-200">Sedang Mengantri</span>
            <span class="text-xl font-extrabold text-amber-700 dark:text-amber-300">{{ $stats['queued_players'] ?? 0 }}</span>
        </div>

        <div class="flex items-center justify-between gap-2 rounded-2xl border border-emerald-200 bg-emerald-50/60 px-4 py-3 shadow-2xs dark:border-emerald-900/70 dark:bg-emerald-950/35">
            <span class="text-xs font-semibold text-zinc-700 dark:text-zinc-200">Pertandingan Berjalan</span>
            <span class="text-xl font-extrabold text-emerald-700 dark:text-emerald-300">{{ $stats['active_matches'] ?? 0 }}</span>
        </div>

        <div class="flex items-center justify-between gap-2 rounded-2xl border border-violet-200 bg-violet-50/60 px-4 py-3 shadow-2xs dark:border-violet-900/70 dark:bg-violet-950/35">
            <span class="text-xs font-semibold text-zinc-700 dark:text-zinc-200">Room Terbuka</span>
            <span class="text-xl font-extrabold text-violet-700 dark:text-violet-300">{{ $stats['waiting_rooms'] ?? 0 }}</span>
        </div>
    </section>

    <!-- DNS Konsol PS3 + Ringkasan Layanan -->
    <div class="grid gap-4 lg:grid-cols-12">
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
            class="flex flex-col justify-between rounded-2xl border border-blue-200 bg-blue-50/70 p-5 shadow-2xs lg:col-span-5 dark:border-blue-800/80 dark:bg-blue-950/35"
        >
            <div class="space-y-3">
                <div class="flex items-center justify-between">
                    <h2 class="text-sm font-bold text-zinc-900 dark:text-white">DNS Konsol PS3</h2>
                    <a href="{{ route('public.guide') }}" wire:navigate class="text-xs font-semibold text-blue-600 hover:underline dark:text-blue-400">
                        Cara Pasang →
                    </a>
                </div>

                <div class="flex items-center justify-between gap-2 rounded-xl border border-zinc-200 bg-zinc-50 px-3.5 py-3 dark:border-zinc-700/80 dark:bg-zinc-950">
                    <div>
                        <div class="text-[11px] font-medium text-zinc-600 dark:text-zinc-300">Primary DNS</div>
                        <div class="mt-0.5 font-mono text-2xl font-extrabold text-zinc-900 dark:text-white">
                            {{ $server['lan_ip'] }}
                        </div>
                    </div>

                    <button
                        type="button"
                        x-on:click="copyIp('{{ $server['lan_ip'] }}')"
                        class="cursor-pointer rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-blue-500 dark:bg-blue-500 dark:hover:bg-blue-400"
                    >
                        <span x-show="!copied">Salin</span>
                        <span x-show="copied" x-cloak>Tersalin</span>
                    </button>
                </div>

                <div class="flex items-center justify-between text-xs">
                    <span class="font-medium text-zinc-600 dark:text-zinc-300">Secondary DNS</span>
                    <span class="font-mono font-bold text-zinc-900 dark:text-white">{{ $server['secondary_dns'] ?? $server['lan_ip'] }}</span>
                </div>
            </div>
        </section>

        @php
            $publicServices = collect($services)->where('key', '!==', 'internal_api')->values()->all();
            $pubOnlineCount = collect($publicServices)->where('online', true)->count();
            $pubTotalCount = count($publicServices);
        @endphp
        <section class="flex flex-col justify-between rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs lg:col-span-7 dark:border-zinc-800 dark:bg-zinc-900">
            <div class="flex flex-wrap items-center justify-between gap-2">
                <div class="flex items-center gap-2">
                    <h2 class="text-sm font-bold text-zinc-900 dark:text-white">Layanan Jaringan</h2>
                    @if ($pubOnlineCount === $pubTotalCount)
                        <span class="inline-flex items-center gap-1.5 rounded-full border border-emerald-300 bg-emerald-50 px-2.5 py-0.5 text-xs font-bold text-emerald-800 dark:border-emerald-800 dark:bg-emerald-950 dark:text-emerald-300">
                            <span class="size-2 rounded-full bg-emerald-500" aria-hidden="true"></span>
                            {{ $pubOnlineCount }}/{{ $pubTotalCount }} aktif
                        </span>
                    @else
                        <span class="inline-flex items-center gap-1.5 rounded-full border border-red-300 bg-red-50 px-2.5 py-0.5 text-xs font-bold text-red-800 dark:border-red-800 dark:bg-red-950 dark:text-red-300">
                            <flux:icon.exclamation-triangle class="size-3.5 text-red-600 dark:text-red-400" />
                            {{ $pubOnlineCount }}/{{ $pubTotalCount }} aktif
                        </span>
                    @endif
                </div>
                <span class="text-xs font-medium text-zinc-600 dark:text-zinc-300">Dicek {{ $server['last_checked'] ?? '-' }}</span>
            </div>

            <ul class="mt-4 grid gap-2.5 sm:grid-cols-2">
                @foreach ($publicServices as $svc)
                    @if ($svc['online'])
                        <li class="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50/70 px-3.5 py-2.5 text-xs dark:border-emerald-900/70 dark:bg-emerald-950/40">
                            <span class="size-2 shrink-0 rounded-full bg-emerald-500" aria-hidden="true"></span>
                            <span class="sr-only">Aktif:</span>
                            <span class="font-semibold text-zinc-800 dark:text-zinc-100">{{ $svc['name'] }}</span>
                        </li>
                    @else
                        <li class="flex items-center gap-2 rounded-xl border border-red-300 bg-red-50 px-3.5 py-2.5 text-xs dark:border-red-800 dark:bg-red-950/50">
                            <flux:icon.x-circle class="size-4 shrink-0 text-red-600 dark:text-red-400" />
                            <span class="font-semibold text-red-700 dark:text-red-300">{{ $svc['name'] }} (Mati)</span>
                        </li>
                    @endif
                @endforeach
            </ul>
        </section>
    </div>
</div>
