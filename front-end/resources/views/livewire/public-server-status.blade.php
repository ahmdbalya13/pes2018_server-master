<div wire:poll.{{ $pollSeconds }}s="pollRefresh" class="space-y-6">
    <!-- Hero Server Condition Banner -->
    @if ($healthState === 'online')
        <section class="rounded-2xl border border-emerald-200 bg-gradient-to-br from-emerald-50/90 via-white to-white p-6 shadow-xs sm:p-8 dark:border-emerald-900/60 dark:from-emerald-950/40 dark:via-zinc-900 dark:to-zinc-900">
            <div class="flex flex-col gap-5 lg:flex-row lg:items-center lg:justify-between">
                <div class="space-y-2.5">
                    <div class="flex flex-wrap items-center gap-2">
                        <span class="inline-flex items-center gap-2 rounded-full border border-emerald-300 bg-emerald-100/80 px-3 py-1 text-xs font-bold tracking-wide text-emerald-800 uppercase dark:border-emerald-800 dark:bg-emerald-950/80 dark:text-emerald-300">
                            <span class="relative flex size-2.5">
                                <span class="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-75"></span>
                                <span class="relative inline-flex size-2.5 rounded-full bg-emerald-500"></span>
                            </span>
                            Server Menyala Normal
                        </span>

                        <span class="rounded-full border border-zinc-200 bg-white px-3 py-1 text-xs font-semibold text-zinc-700 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-200">
                            Keramaian: {{ $crowdLabel }}
                        </span>
                    </div>

                    <h1 class="text-2xl font-extrabold tracking-tight text-zinc-900 sm:text-3xl dark:text-white">
                        Server PES 2018 (PS3) Siap Dimainkan Tanpa Gangguan
                    </h1>
                    <p class="max-w-2xl text-sm leading-relaxed text-zinc-600 dark:text-zinc-300">
                        Seluruh layanan login dan lobi pertandingan sedang berjalan stabil. Silakan atur DNS di konsol PS3 Anda untuk langsung masuk ke menu <strong>Online</strong>.
                    </p>
                </div>

                <div class="flex flex-wrap gap-2.5">
                    <flux:button variant="primary" :href="route('public.guide')" icon="book-open" wire:navigate>
                        Panduan Sambung PS3
                    </flux:button>
                    <flux:button variant="subtle" :href="route('public.billing')" icon="magnifying-glass" wire:navigate>
                        Cek Billing PSN
                    </flux:button>
                </div>
            </div>
        </section>
    @elseif ($healthState === 'degraded')
        <section class="rounded-2xl border border-amber-200 bg-gradient-to-br from-amber-50/90 via-white to-white p-6 shadow-xs sm:p-8 dark:border-amber-900/60 dark:from-amber-950/40 dark:via-zinc-900 dark:to-zinc-900">
            <div class="space-y-2.5">
                <span class="inline-flex items-center gap-2 rounded-full border border-amber-300 bg-amber-100 px-3 py-1 text-xs font-bold tracking-wide text-amber-800 uppercase dark:border-amber-800 dark:bg-amber-950/90 dark:text-amber-300">
                    <span class="size-2.5 rounded-full bg-amber-500"></span>
                    Server Menyala • Terdeteksi Gangguan Ringan
                </span>
                <h1 class="text-2xl font-extrabold tracking-tight text-zinc-900 sm:text-3xl dark:text-white">
                    Server Aktif Namun Beberapa Koneksi Sedang Dipulihkan
                </h1>
                <p class="max-w-2xl text-sm leading-relaxed text-zinc-600 dark:text-zinc-300">
                    Jika Anda gagal masuk room pertandingan di PS3, silakan keluar sejenak ke menu utama lalu coba masuk kembali beberapa saat lagi.
                </p>
            </div>
        </section>
    @else
        <section class="rounded-2xl border border-rose-200 bg-gradient-to-br from-rose-50/95 via-white to-white p-6 shadow-xs sm:p-8 dark:border-rose-900/70 dark:from-rose-950/40 dark:via-zinc-900 dark:to-zinc-900">
            <div class="space-y-2.5">
                <span class="inline-flex items-center gap-2 rounded-full border border-rose-300 bg-rose-100 px-3 py-1 text-xs font-bold tracking-wide text-rose-800 uppercase dark:border-rose-800 dark:bg-rose-950/90 dark:text-rose-300">
                    <span class="size-2.5 rounded-full bg-rose-600 dark:bg-rose-500"></span>
                    Server Sedang Mati / Pemeliharaan
                </span>
                <h1 class="text-2xl font-extrabold tracking-tight text-zinc-900 sm:text-3xl dark:text-white">
                    Server PES 2018 Belum Dapat Diakses Saat Ini
                </h1>
                <p class="max-w-2xl text-sm leading-relaxed text-zinc-600 dark:text-zinc-300">
                    Mesin server sedang mati (kemungkinan pemadaman listrik atau perawatan berkala). Halaman ini akan otomatis berubah hijau begitu server kembali menyala.
                </p>
            </div>
        </section>
    @endif

    <!-- Live Crowd & Activity Stats (Privacy-Safe, No Player IPs or Account Lists) -->
    <div class="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <div class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs dark:border-zinc-800 dark:bg-zinc-900">
            <div class="text-xs font-semibold text-zinc-500 dark:text-zinc-400">Kondisi Keramaian</div>
            <div class="mt-2 text-2xl font-extrabold text-zinc-900 dark:text-white">
                {{ $crowdLabel }}
            </div>
            <p class="mt-1 text-xs text-zinc-500 dark:text-zinc-400">
                Dicek pukul {{ $server['last_checked'] ?? '-' }}
            </p>
        </div>

        <div class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs dark:border-zinc-800 dark:bg-zinc-900">
            <div class="text-xs font-semibold text-zinc-500 dark:text-zinc-400">Pemain Online Saat Ini</div>
            <div class="mt-2 flex items-baseline gap-1.5">
                <span class="text-3xl font-extrabold text-emerald-600 dark:text-emerald-400">{{ $stats['connected_ps3'] ?? 0 }}</span>
                <span class="text-xs font-medium text-zinc-500 dark:text-zinc-400">konsol PS3</span>
            </div>
            <p class="mt-1 text-xs text-zinc-500 dark:text-zinc-400">Berada di lobi & pertandingan</p>
        </div>

        <div class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs dark:border-zinc-800 dark:bg-zinc-900">
            <div class="text-xs font-semibold text-zinc-500 dark:text-zinc-400">Room Menunggu Lawan</div>
            <div class="mt-2 flex items-baseline gap-1.5">
                <span class="text-3xl font-extrabold text-sky-600 dark:text-sky-400">{{ $stats['waiting_rooms'] ?? 0 }}</span>
                <span class="text-xs font-medium text-zinc-500 dark:text-zinc-400">kamar terbuka</span>
            </div>
            <p class="mt-1 text-xs text-zinc-500 dark:text-zinc-400">Siap dimasuki penantang 1v1</p>
        </div>

        <div class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs dark:border-zinc-800 dark:bg-zinc-900">
            <div class="text-xs font-semibold text-zinc-500 dark:text-zinc-400">Pertandingan Berlangsung</div>
            <div class="mt-2 flex items-baseline gap-1.5">
                <span class="text-3xl font-extrabold text-amber-600 dark:text-amber-400">{{ $stats['active_matches'] ?? 0 }}</span>
                <span class="text-xs font-medium text-zinc-500 dark:text-zinc-400">laga aktif</span>
            </div>
            <p class="mt-1 text-xs text-zinc-500 dark:text-zinc-400">Friendly Match & Quick Match</p>
        </div>
    </div>

    <!-- Bottom Grid: DNS Quick Copy + Service Health Indicators -->
    <div class="grid gap-6 lg:grid-cols-12">
        <!-- DNS Quick Setup Card -->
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
            class="flex flex-col justify-between rounded-2xl border border-zinc-200 bg-white p-6 shadow-2xs lg:col-span-5 dark:border-zinc-800 dark:bg-zinc-900"
        >
            <div class="space-y-4">
                <div>
                    <h2 class="text-base font-bold text-zinc-900 dark:text-white">
                        Alamat DNS untuk Konsol PS3
                    </h2>
                    <p class="mt-0.5 text-xs text-zinc-500 dark:text-zinc-400">
                        Masukkan pada menu <strong>Network Settings → Custom → DNS Setting: Manual</strong>.
                    </p>
                </div>

                <div class="rounded-xl border border-emerald-200 bg-emerald-50/50 p-4 dark:border-emerald-900/60 dark:bg-emerald-950/30">
                    <div class="text-xs font-medium text-zinc-500 dark:text-zinc-400">Primary DNS</div>
                    <div class="mt-1 flex items-center justify-between gap-2">
                        <span class="font-mono text-2xl font-extrabold text-emerald-600 dark:text-emerald-400">
                            {{ $server['lan_ip'] ?? config('services.pes_server.lan_ip', '192.168.1.10') }}
                        </span>
                        <button
                            type="button"
                            x-on:click="copyIp('{{ $server['lan_ip'] ?? config('services.pes_server.lan_ip', '192.168.1.10') }}')"
                            class="cursor-pointer rounded-lg border border-zinc-300 bg-white px-2.5 py-1.5 text-xs font-semibold text-zinc-700 hover:bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-200"
                        >
                            <span x-show="!copied">Salin IP</span>
                            <span x-show="copied" x-cloak class="text-emerald-600 dark:text-emerald-400">Tersalin!</span>
                        </button>
                    </div>
                </div>

                <div class="rounded-xl border border-zinc-200 bg-zinc-50 p-3.5 dark:border-zinc-800 dark:bg-zinc-950">
                    <div class="text-xs text-zinc-500 dark:text-zinc-400">Secondary DNS</div>
                    <div class="mt-0.5 font-mono text-base font-bold text-zinc-900 dark:text-white">
                        {{ $server['secondary_dns'] ?? '0.0.0.0' }}
                    </div>
                </div>
            </div>

            <div class="mt-5 border-t border-zinc-100 pt-4 text-xs dark:border-zinc-800">
                <a href="{{ route('public.guide') }}" wire:navigate class="font-semibold text-emerald-600 hover:underline dark:text-emerald-400">
                    Lihat 11 langkah lengkap menyambungkan PS3 →
                </a>
            </div>
        </section>

        <!-- Service Health Overview -->
        <section class="rounded-2xl border border-zinc-200 bg-white p-6 shadow-2xs lg:col-span-7 dark:border-zinc-800 dark:bg-zinc-900">
            <div class="flex items-center justify-between gap-2">
                <div>
                    <h2 class="text-base font-bold text-zinc-900 dark:text-white">
                        Status Layanan Jaringan Game
                    </h2>
                    <p class="mt-0.5 text-xs text-zinc-500 dark:text-zinc-400">
                        Indikator kesehatan komponen koneksi online PS3 secara langsung.
                    </p>
                </div>
                <span class="text-xs font-medium text-zinc-500 dark:text-zinc-400">
                    Uptime: {{ $server['uptime_label'] ?? '-' }}
                </span>
            </div>

            <div class="mt-4 grid gap-3 sm:grid-cols-2">
                @foreach ($services as $svc)
                    @if ($svc['key'] !== 'internal_api')
                        <div class="flex items-center justify-between rounded-xl border border-zinc-200/90 bg-zinc-50/70 px-4 py-3 dark:border-zinc-800 dark:bg-zinc-950/60">
                            <span class="text-xs font-bold text-zinc-800 dark:text-zinc-200">
                                {{ $svc['name'] }}
                            </span>
                            @if ($svc['online'])
                                <span class="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-[11px] font-bold text-emerald-700 dark:text-emerald-300">
                                    <span class="size-1.5 rounded-full bg-emerald-500"></span>
                                    Normal
                                </span>
                            @else
                                <span class="inline-flex items-center gap-1 rounded-full bg-rose-500/15 px-2.5 py-0.5 text-[11px] font-bold text-rose-700 dark:text-rose-300">
                                    <span class="size-1.5 rounded-full bg-rose-500"></span>
                                    Gangguan / Mati
                                </span>
                            @endif
                        </div>
                    @endif
                @endforeach
            </div>

            <div class="mt-4 rounded-xl border border-zinc-200/80 bg-zinc-50/80 p-3.5 text-xs leading-relaxed text-zinc-600 dark:border-zinc-800 dark:bg-zinc-950/50 dark:text-zinc-400">
                Ingin mengecek sisa kuota waktu <strong>Free Trial / Langganan ID PSN</strong> Anda? Buka menu <a href="{{ route('public.billing') }}" wire:navigate class="font-bold text-emerald-600 hover:underline dark:text-emerald-400">Cek Billing PSN</a> di bagian atas halaman.
            </div>
        </section>
    </div>
</div>
