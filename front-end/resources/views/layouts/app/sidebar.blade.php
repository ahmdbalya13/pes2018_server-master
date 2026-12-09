<!DOCTYPE html>
<html lang="{{ str_replace('_', '-', app()->getLocale()) }}" class="dark">
    <head>
        @include('partials.head')
    </head>
    <body class="min-h-screen bg-white dark:bg-zinc-800">
        <flux:sidebar sticky collapsible="mobile" class="border-e border-zinc-200 bg-zinc-50 dark:border-zinc-700 dark:bg-zinc-900">
            <flux:sidebar.header>
                <x-app-logo :sidebar="true" href="{{ route('dashboard') }}" wire:navigate />
                <div class="flex items-center gap-1">
                    <button
                        type="button"
                        x-data
                        x-on:click="$flux.dark = ! $flux.dark"
                        title="Ganti Tema Terang / Gelap"
                        aria-label="Ganti Tema Terang / Gelap"
                        class="inline-flex size-8 cursor-pointer items-center justify-center rounded-lg text-zinc-500 transition hover:bg-zinc-200/70 hover:text-zinc-900 dark:text-zinc-400 dark:hover:bg-zinc-800 dark:hover:text-white"
                    >
                        <flux:icon.sun class="hidden size-4 dark:block" />
                        <flux:icon.moon class="block size-4 dark:hidden" />
                    </button>
                    <flux:sidebar.collapse class="lg:hidden" />
                </div>
            </flux:sidebar.header>

            <flux:sidebar.nav>
                <flux:sidebar.group :heading="__('Monitoring & Operasional')" class="grid">
                    <flux:sidebar.item icon="server-stack" :href="route('dashboard')" :current="request()->routeIs('dashboard')" wire:navigate>
                        {{ __('Status Server') }}
                    </flux:sidebar.item>

                    <flux:sidebar.item icon="tv" :href="route('lobbies')" :current="request()->routeIs('lobbies')" wire:navigate>
                        {{ __('Konsol PS3 & Room') }}
                    </flux:sidebar.item>

                    <flux:sidebar.item icon="ticket" :href="route('subscriptions')" :current="request()->routeIs('subscriptions')" wire:navigate>
                        {{ __('Langganan & Billing') }}
                    </flux:sidebar.item>

                    <flux:sidebar.item icon="users" :href="route('players')" :current="request()->routeIs('players')" wire:navigate>
                        {{ __('Profil Pemain Rental') }}
                    </flux:sidebar.item>

                    <flux:sidebar.item icon="exclamation-triangle" :href="route('logs')" :current="request()->routeIs('logs')" wire:navigate>
                        {{ __('Pantauan Error & Log') }}
                    </flux:sidebar.item>
                </flux:sidebar.group>

                <flux:sidebar.group :heading="__('Akun & Bantuan')" class="grid">
                    @if (auth()->user()?->isSuperAdmin())
                        <flux:sidebar.item icon="shield-check" :href="route('accounts')" :current="request()->routeIs('accounts')" wire:navigate>
                            {{ __('Kelola Akun Admin') }}
                        </flux:sidebar.item>
                    @endif

                    <flux:sidebar.item icon="key" :href="route('security.edit')" :current="request()->routeIs('security.edit')" wire:navigate>
                        {{ __('Ganti Password') }}
                    </flux:sidebar.item>

                    <flux:sidebar.item icon="book-open" :href="route('guide')" :current="request()->routeIs('guide')" wire:navigate>
                        {{ __('Panduan DNS PS3') }}
                    </flux:sidebar.item>

                    <flux:sidebar.item icon="cog-6-tooth" :href="route('appearance.edit')" :current="request()->routeIs('appearance.edit') || request()->routeIs('profile.edit')" wire:navigate>
                        {{ __('Pengaturan Panel') }}
                    </flux:sidebar.item>
                </flux:sidebar.group>
            </flux:sidebar.nav>

            <flux:spacer />

            <div class="mx-2 mb-2 rounded-xl border border-emerald-200/80 bg-emerald-50/70 p-3 text-xs dark:border-emerald-900/60 dark:bg-emerald-950/30">
                <div class="flex items-center justify-between gap-2 font-semibold text-emerald-900 dark:text-emerald-300">
                    <span>DNS Utama PS3</span>
                    <span class="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2 py-0.5 text-[11px] font-medium text-emerald-700 dark:text-emerald-300">
                        LAN Lokal
                    </span>
                </div>
                <div class="mt-1 font-mono text-sm font-bold tracking-wide text-zinc-900 dark:text-white">
                    {{ config('services.pes_server.lan_ip', '192.168.1.10') }}
                </div>
                <p class="mt-1 text-[11px] leading-relaxed text-zinc-600 dark:text-zinc-400">
                    Masukkan IP di atas pada <strong>Primary DNS</strong> jaringan PS3.
                </p>
            </div>

            <x-desktop-user-menu class="hidden lg:block" :name="auth()->user()->name" />
        </flux:sidebar>

        <!-- Mobile Header & User Menu -->
        <flux:header class="border-b border-zinc-200 bg-zinc-50/80 backdrop-blur-xs lg:hidden dark:border-zinc-700 dark:bg-zinc-900/80">
            <flux:sidebar.toggle class="lg:hidden" icon="bars-2" inset="left" />

            <span class="text-sm font-semibold text-zinc-900 dark:text-white">
                {{ config('services.pes_server.rental_name', 'G442 Playstation') }}
            </span>

            <flux:spacer />

            <button
                type="button"
                x-data
                x-on:click="$flux.dark = ! $flux.dark"
                title="Ganti Tema Terang / Gelap"
                aria-label="Ganti Tema Terang / Gelap"
                class="me-1 inline-flex size-8 cursor-pointer items-center justify-center rounded-lg text-zinc-600 transition hover:bg-zinc-200/70 dark:text-zinc-300 dark:hover:bg-zinc-800"
            >
                <flux:icon.sun class="hidden size-4 dark:block" />
                <flux:icon.moon class="block size-4 dark:hidden" />
            </button>

            <flux:dropdown position="top" align="end">
                <flux:profile
                    :initials="auth()->user()->initials()"
                    icon-trailing="chevron-down"
                />

                <flux:menu>
                    <flux:menu.radio.group>
                        <div class="p-0 text-sm font-normal">
                            <div class="flex items-center gap-2 px-1 py-1.5 text-start text-sm">
                                <flux:avatar
                                    :name="auth()->user()->name"
                                    :initials="auth()->user()->initials()"
                                />

                                <div class="grid flex-1 text-start text-sm leading-tight">
                                    <div class="flex items-center gap-1.5">
                                        <flux:heading class="truncate">{{ auth()->user()->name }}</flux:heading>
                                        <span class="rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10px] font-bold text-emerald-700 dark:text-emerald-300">
                                            {{ auth()->user()->roleLabel() }}
                                        </span>
                                    </div>
                                    <flux:text class="truncate">{{ auth()->user()->email }}</flux:text>
                                </div>
                            </div>
                        </div>
                    </flux:menu.radio.group>

                    <flux:menu.separator />

                    <flux:menu.radio.group>
                        <flux:menu.item :href="route('security.edit')" icon="key" wire:navigate>
                            {{ __('Ganti Password') }}
                        </flux:menu.item>
                        <flux:menu.item :href="route('appearance.edit')" icon="cog" wire:navigate>
                            {{ __('Tema Tampilan') }}
                        </flux:menu.item>
                        <flux:menu.item :href="route('profile.edit')" icon="users" wire:navigate>
                            {{ __('Pengaturan Akun') }}
                        </flux:menu.item>
                    </flux:menu.radio.group>

                    <flux:menu.separator />

                    <form method="POST" action="{{ route('logout') }}" class="w-full">
                        @csrf
                        <flux:menu.item
                            as="button"
                            type="submit"
                            icon="arrow-right-start-on-rectangle"
                            class="w-full cursor-pointer"
                            data-test="logout-button"
                        >
                            {{ __('Keluar') }}
                        </flux:menu.item>
                    </form>
                </flux:menu>
            </flux:dropdown>
        </flux:header>

        {{ $slot }}

        @persist('toast')
            <flux:toast.group>
                <flux:toast />
            </flux:toast.group>
        @endpersist

        @fluxScripts
    </body>
</html>
