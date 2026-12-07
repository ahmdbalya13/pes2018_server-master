<!DOCTYPE html>
<html lang="{{ str_replace('_', '-', app()->getLocale()) }}" class="dark">
    <head>
        @include('partials.head', ['title' => 'Portal Server LAN PES 2018'])
    </head>
    <body class="flex min-h-screen flex-col justify-between bg-zinc-50 text-zinc-900 antialiased dark:bg-zinc-950 dark:text-zinc-100">
        <!-- Top Navigation -->
        <header class="mx-auto flex w-full max-w-5xl items-center justify-between px-6 py-5">
            <div class="flex items-center gap-3">
                <div class="flex size-10 items-center justify-center rounded-xl bg-emerald-600 text-white shadow-sm dark:bg-emerald-500 dark:text-zinc-950">
                    <x-app-logo-icon class="size-6" />
                </div>
                <div>
                    <div class="text-base font-bold tracking-tight text-zinc-900 dark:text-white">
                        {{ config('services.pes_server.rental_name', 'G442 Playstation') }}
                    </div>
                    <div class="text-xs text-zinc-500 dark:text-zinc-400">
                        Panel Operasional Server Lokal PES 2018 (PS3)
                    </div>
                </div>
            </div>

            @if (Route::has('login'))
                <nav class="flex items-center gap-3">
                    @auth
                        <flux:button variant="primary" :href="route('dashboard')" icon="server-stack" wire:navigate>
                            Buka Dashboard
                        </flux:button>
                    @else
                        <flux:button variant="primary" :href="route('login')" icon="arrow-right-end-on-rectangle" wire:navigate>
                            Masuk Operator
                        </flux:button>
                    @endauth
                </nav>
            @endif
        </header>

        <!-- Main Portal Card -->
        <main class="mx-auto flex w-full max-w-5xl flex-1 items-center px-6 py-8">
            <div class="grid w-full gap-6 lg:grid-cols-5">
                <!-- Left Column: Intro & CTA -->
                <div class="flex flex-col justify-between rounded-2xl border border-zinc-200 bg-white p-6 shadow-xs sm:p-8 lg:col-span-3 dark:border-zinc-800 dark:bg-zinc-900">
                    <div class="space-y-4">
                        <span class="inline-flex items-center gap-2 rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1 text-xs font-semibold text-emerald-700 dark:border-emerald-900/70 dark:bg-emerald-950/60 dark:text-emerald-300">
                            <span class="size-2 rounded-full bg-emerald-500"></span>
                            Jaringan LAN Lokal • Tanpa Akun PSN
                        </span>

                        <h1 class="text-2xl font-bold tracking-tight text-zinc-900 sm:text-3xl dark:text-white">
                            Pusat Kontrol & Monitoring Server PES 2018 (PS3)
                        </h1>

                        <p class="text-sm leading-relaxed text-zinc-600 dark:text-zinc-400">
                            Website ini membantu operator dan karyawan rental memantau status layanan server, memeriksa konsol PS3 yang sedang bertanding di lobi <strong>Friendly Match (1v1)</strong>, mengelola profil formasi pemain, serta mendeteksi gangguan jaringan secara instan tanpa membuka terminal.
                        </p>
                    </div>

                    <div class="mt-8 flex flex-wrap items-center gap-3 border-t border-zinc-100 pt-6 dark:border-zinc-800">
                        @auth
                            <flux:button variant="primary" :href="route('dashboard')" icon="server-stack" wire:navigate>
                                Masuk ke Status Server
                            </flux:button>
                            <flux:button variant="ghost" :href="route('guide')" icon="book-open" wire:navigate>
                                Lihat Panduan DNS PS3
                            </flux:button>
                        @else
                            <flux:button variant="primary" :href="route('login')" icon="shield-check" wire:navigate>
                                Login Panel Operator
                            </flux:button>
                        @endauth
                    </div>
                </div>

                <!-- Right Column: Quick PS3 DNS Info Card -->
                <div class="flex flex-col justify-between rounded-2xl border border-zinc-200 bg-zinc-100/80 p-6 sm:p-8 lg:col-span-2 dark:border-zinc-800 dark:bg-zinc-900/60">
                    <div class="space-y-5">
                        <div>
                            <h2 class="text-sm font-semibold tracking-wider text-zinc-500 uppercase dark:text-zinc-400">
                                Info Cepat Pengaturan PS3
                            </h2>
                            <p class="mt-1 text-xs text-zinc-600 dark:text-zinc-400">
                                Atur menu <strong>Network Settings → Custom → DNS Setting: Manual</strong> pada konsol PS3:
                            </p>
                        </div>

                        <div class="space-y-3">
                            <div class="rounded-xl border border-zinc-200 bg-white p-3.5 dark:border-zinc-700/80 dark:bg-zinc-950">
                                <div class="text-xs text-zinc-500 dark:text-zinc-400">Primary DNS (IP Server LAN)</div>
                                <div class="mt-0.5 font-mono text-lg font-bold text-emerald-600 dark:text-emerald-400">
                                    {{ config('services.pes_server.lan_ip', '192.168.1.10') }}
                                </div>
                            </div>

                            <div class="rounded-xl border border-zinc-200 bg-white p-3.5 dark:border-zinc-700/80 dark:bg-zinc-950">
                                <div class="text-xs text-zinc-500 dark:text-zinc-400">Secondary DNS</div>
                                <div class="mt-0.5 font-mono text-base font-semibold text-zinc-800 dark:text-zinc-200">
                                    0.0.0.0
                                </div>
                            </div>
                        </div>
                    </div>

                    <div class="mt-6 rounded-xl border border-amber-200/80 bg-amber-50/80 p-3 text-xs leading-relaxed text-amber-900 dark:border-amber-900/50 dark:bg-amber-950/30 dark:text-amber-200">
                        <strong>Catatan Port:</strong> Panel web berjalan di port <code>{{ config('services.pes_server.dashboard_port', 8080) }}</code> agar tidak bentrok dengan port <code>80</code> layanan login PS3.
                    </div>
                </div>
            </div>
        </main>

        <!-- Footer -->
        <footer class="mx-auto w-full max-w-5xl px-6 py-5 text-center text-xs text-zinc-500 sm:text-start dark:text-zinc-500">
            {{ config('services.pes_server.rental_name', 'G442 Playstation') }} • Target Game: PES 2018 PS3 (BLUS31612 Patch 1.05.02)
        </footer>

        @fluxScripts
    </body>
</html>
