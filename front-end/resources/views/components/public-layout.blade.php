@props([
    'title' => 'Server PES 2018 (PS3)',
])

<!DOCTYPE html>
<html lang="{{ str_replace('_', '-', app()->getLocale()) }}" class="dark">
    <head>
        @include('partials.head', ['title' => $title])
    </head>
    <body
        class="flex min-h-screen flex-col justify-between bg-zinc-50 bg-cover bg-center bg-fixed text-zinc-900 antialiased dark:bg-zinc-950 dark:text-zinc-100"
        style="background-image: linear-gradient(rgba(9, 9, 11, 0.78), rgba(9, 9, 11, 0.84)), url('{{ asset('images/' . rawurlencode('background web.PNG')) }}');"
    >
        <!-- Public Top Navigation -->
        <header class="border-b border-zinc-200/80 bg-white/90 backdrop-blur-xs dark:border-zinc-800/80 dark:bg-zinc-900/90">
            <div class="mx-auto flex w-full max-w-5xl flex-col gap-3 px-4 py-3.5 sm:flex-row sm:items-center sm:justify-between sm:px-6">
                <div class="flex items-center justify-between gap-3">
                    <a href="{{ route('home') }}" wire:navigate class="flex items-center gap-2.5">
                        <img
                            src="{{ asset('images/' . rawurlencode('logo web.PNG')) }}"
                            alt="PES REBORN SERVER INDONESIA"
                            class="size-9 rounded-xl object-cover shadow-xs"
                        />
                        <div class="text-base font-bold tracking-tight text-zinc-900 dark:text-white">
                            PES REBORN SERVER INDONESIA
                        </div>
                    </a>

                    <div class="flex items-center gap-1.5 sm:hidden">
                        <button
                            type="button"
                            x-data
                            x-on:click="$flux.dark = ! $flux.dark"
                            title="Ganti Tema"
                            aria-label="Ganti Tema"
                            class="inline-flex size-8 cursor-pointer items-center justify-center rounded-lg text-zinc-600 hover:bg-zinc-100 dark:text-zinc-300 dark:hover:bg-zinc-800"
                        >
                            <flux:icon.sun class="hidden size-4 dark:block" />
                            <flux:icon.moon class="block size-4 dark:hidden" />
                        </button>
                    </div>
                </div>

                <!-- Public Menu Links + Login Button -->
                <div class="flex flex-wrap items-center justify-between gap-2 sm:justify-end">
                    <nav class="flex flex-wrap items-center gap-1 rounded-xl border border-zinc-200 bg-zinc-100/80 p-1 text-xs font-semibold dark:border-zinc-800 dark:bg-zinc-950/80" aria-label="Navigasi Publik">
                        <a
                            href="{{ route('home') }}"
                            wire:navigate
                            @class([
                                'rounded-lg px-3 py-1.5 transition',
                                'bg-blue-600 text-white shadow-2xs dark:bg-blue-500' => request()->routeIs('home'),
                                'text-zinc-600 hover:text-zinc-900 dark:text-zinc-300 dark:hover:text-white' => ! request()->routeIs('home'),
                            ])
                        >
                            Status Server
                        </a>

                        <a
                            href="{{ route('public.news') }}"
                            wire:navigate
                            @class([
                                'rounded-lg px-3 py-1.5 transition',
                                'bg-blue-600 text-white shadow-2xs dark:bg-blue-500' => request()->routeIs('public.news'),
                                'text-zinc-600 hover:text-zinc-900 dark:text-zinc-300 dark:hover:text-white' => ! request()->routeIs('public.news'),
                            ])
                        >
                            Berita
                        </a>

                        <a
                            href="{{ route('public.guide') }}"
                            wire:navigate
                            @class([
                                'rounded-lg px-3 py-1.5 transition',
                                'bg-blue-600 text-white shadow-2xs dark:bg-blue-500' => request()->routeIs('public.guide'),
                                'text-zinc-600 hover:text-zinc-900 dark:text-zinc-300 dark:hover:text-white' => ! request()->routeIs('public.guide'),
                            ])
                        >
                            Panduan DNS
                        </a>

                        <a
                            href="{{ route('public.billing') }}"
                            wire:navigate
                            @class([
                                'rounded-lg px-3 py-1.5 transition',
                                'bg-blue-600 text-white shadow-2xs dark:bg-blue-500' => request()->routeIs('public.billing'),
                                'text-zinc-600 hover:text-zinc-900 dark:text-zinc-300 dark:hover:text-white' => ! request()->routeIs('public.billing'),
                            ])
                        >
                            Cek Billing PSN
                        </a>
                    </nav>

                    <div class="flex items-center gap-2">
                        <button
                            type="button"
                            x-data
                            x-on:click="$flux.dark = ! $flux.dark"
                            title="Ganti Tema"
                            aria-label="Ganti Tema"
                            class="hidden size-8 cursor-pointer items-center justify-center rounded-lg text-zinc-600 transition hover:bg-zinc-100 sm:inline-flex dark:text-zinc-300 dark:hover:bg-zinc-800"
                        >
                            <flux:icon.sun class="hidden size-4 dark:block" />
                            <flux:icon.moon class="block size-4 dark:hidden" />
                        </button>

                        @if (Route::has('login'))
                            @auth
                                <flux:button size="sm" variant="primary" :href="route('dashboard')" icon="server-stack" wire:navigate>
                                    Dashboard
                                </flux:button>
                            @endauth
                        @endif
                    </div>
                </div>
            </div>
        </header>

        @php
            $tickerItems = \App\Models\ServerNews::where('is_active', true)->latest()->get();
        @endphp
        @if ($tickerItems->isNotEmpty())
            <div class="border-b border-blue-200/80 bg-blue-50/90 dark:border-blue-900/70 dark:bg-blue-950/60" role="region" aria-label="Berita Server">
                <div class="mx-auto flex w-full max-w-5xl items-center gap-3 px-4 py-2 sm:px-6">
                    <a href="{{ route('public.news') }}" wire:navigate class="inline-flex shrink-0 items-center gap-1.5 rounded-md bg-blue-600 px-2.5 py-0.5 text-[11px] font-extrabold tracking-wider text-white uppercase transition hover:bg-blue-500 dark:bg-blue-500">
                        <flux:icon.megaphone class="size-3.5" />
                        Berita
                    </a>

                    <div class="g442-marquee relative flex-1 overflow-hidden">
                        <div class="g442-marquee-track text-xs font-medium text-blue-950 dark:text-blue-100">
                            @for ($copy = 0; $copy < 2; $copy++)
                                <div class="flex shrink-0 items-center gap-8 pe-8" @if ($copy === 1) aria-hidden="true" @endif>
                                    @foreach ($tickerItems as $newsItem)
                                        <span class="inline-flex items-center gap-2 whitespace-nowrap">
                                            <span class="rounded bg-blue-200/80 px-1.5 py-0.5 text-[10px] font-bold text-blue-900 uppercase dark:bg-blue-900 dark:text-blue-200">
                                                {{ $newsItem->tag }}
                                            </span>
                                            <span>{{ $newsItem->content }}</span>
                                        </span>
                                    @endforeach
                                </div>
                            @endfor
                        </div>
                    </div>
                </div>
            </div>
        @endif

        <!-- Main Content -->
        <main class="mx-auto w-full max-w-5xl flex-1 px-4 py-6 sm:px-6">
            {{ $slot }}
        </main>

        <!-- Footer -->
        <footer class="border-t border-zinc-200/70 bg-white/60 py-4 text-center text-xs text-zinc-500 dark:border-zinc-800/70 dark:bg-zinc-900/40 dark:text-zinc-500">
            PES REBORN SERVER INDONESIA • PES 2018 PS3 (BLUS31612 Patch 1.05.02)
        </footer>

        @fluxScripts
    </body>
</html>
