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
                            href="{{ route('public.stats') }}"
                            wire:navigate
                            @class([
                                'rounded-lg px-3 py-1.5 transition',
                                'bg-blue-600 text-white shadow-2xs dark:bg-blue-500' => request()->routeIs('public.stats'),
                                'text-zinc-600 hover:text-zinc-900 dark:text-zinc-300 dark:hover:text-white' => ! request()->routeIs('public.stats'),
                            ])
                        >
                            Statistik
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

        <!-- Komunitas WhatsApp CTA -->
        <section class="mx-auto w-full max-w-5xl px-4 pb-8 sm:px-6">
            <div class="flex justify-center">
                <a
                    href="https://chat.whatsapp.com/B7HgSgnB3SD45m67ovo1wG?s=sh&p=a&iam=2"
                    target="_blank"
                    rel="noopener noreferrer"
                    class="inline-flex w-full max-w-md items-center justify-center gap-3.5 bg-white px-8 py-4 text-zinc-950 shadow-lg ring-1 ring-black/10 transition duration-150 hover:scale-[1.01] hover:bg-zinc-100 active:scale-[0.99]"
                >
                    <svg class="size-6 shrink-0 fill-current" viewBox="0 0 24 24" aria-hidden="true">
                        <path d="M12.031 2C6.508 2 2.016 6.492 2.016 12.015c0 1.766.462 3.49 1.339 5.012L2 22l5.106-1.339a9.97 9.97 0 0 0 4.925 1.298h.004c5.522 0 10.015-4.492 10.015-10.015C22.05 6.422 17.554 2 12.031 2zm5.828 14.212c-.246.693-1.434 1.326-1.992 1.409-.509.076-1.153.108-1.86-.117-.429-.136-.979-.318-1.685-.623-2.966-1.281-4.902-4.273-5.05-4.47-.148-.197-1.207-1.605-1.207-3.063 0-1.458.763-2.174 1.034-2.47.271-.296.591-.37.788-.37.197 0 .394.002.567.01.182.009.426-.069.666.508.246.592.838 2.047.912 2.195.074.148.123.32.025.518-.099.197-.148.32-.296.493-.148.173-.311.386-.444.518-.148.148-.302.309-.13.605.172.296.766 1.264 1.645 2.047 1.13 1.007 2.082 1.32 2.378 1.468.296.148.469.123.641-.074.173-.197.739-.862.936-1.158.197-.296.394-.247.665-.148.271.099 1.724.813 2.02.961.296.148.493.222.567.345.074.123.074.715-.172 1.408z"/>
                    </svg>
                    <span class="text-base font-black tracking-wider uppercase italic sm:text-lg">
                        JOIN GRUP WHATSAPP
                    </span>
                </a>
            </div>
        </section>

        <!-- Footer -->
        <footer class="border-t border-zinc-200/70 bg-white/60 py-4 text-center text-xs text-zinc-500 dark:border-zinc-800/70 dark:bg-zinc-900/40 dark:text-zinc-500">
            PES REBORN SERVER INDONESIA • PES 2018 PS3 (BLUS31612 Patch 1.05.02)
        </footer>

        @fluxScripts
    </body>
</html>
