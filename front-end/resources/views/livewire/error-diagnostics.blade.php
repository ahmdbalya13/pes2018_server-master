<div wire:poll.{{ $pollSeconds }}s="pollRefresh" class="flex h-full w-full flex-1 flex-col gap-5">
    <!-- Header + Simulation Switcher -->
    <x-server-page-header title="Pantauan Error & Log">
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
                    aria-label="Simulasi kondisi log error"
                >
                    <span class="px-2 font-medium text-zinc-500 dark:text-zinc-400">Simulasi UI:</span>
                    <button
                        type="button"
                        wire:click="setScenario('incidents')"
                        data-test="logs-scenario-incidents"
                        @class([
                            'cursor-pointer rounded-md px-2.5 py-1 font-semibold transition',
                            'bg-amber-600 text-white shadow-xs dark:bg-amber-500 dark:text-zinc-950' => $previewScenario === 'incidents',
                            'text-zinc-600 hover:text-zinc-900 dark:text-zinc-400 dark:hover:text-white' => $previewScenario !== 'incidents',
                        ])
                    >
                        Contoh Gangguan
                    </button>
                    <button
                        type="button"
                        wire:click="setScenario('clean')"
                        data-test="logs-scenario-clean"
                        @class([
                            'cursor-pointer rounded-md px-2.5 py-1 font-semibold transition',
                            'bg-blue-600 text-white shadow-xs dark:bg-blue-500' => $previewScenario === 'clean',
                            'text-zinc-600 hover:text-zinc-900 dark:text-zinc-400 dark:hover:text-white' => $previewScenario !== 'clean',
                        ])
                    >
                        Kondisi Bersih
                    </button>
                </div>
            @endif

            <flux:button
                variant="filled"
                size="sm"
                icon="arrow-path"
                wire:click="refreshLogs"
                class="cursor-pointer"
            >
                Segarkan
            </flux:button>
        </x-slot>
    </x-server-page-header>

    <!-- Main Layout: Left Incidents Feed (8 cols) + Right Error Dictionary (4 cols) -->
    <div class="grid gap-5 xl:grid-cols-12">
        <div class="space-y-4 xl:col-span-8">
            <div class="flex flex-col gap-3 rounded-2xl border border-zinc-200 bg-white p-4 shadow-2xs sm:flex-row sm:items-center sm:justify-between dark:border-zinc-800 dark:bg-zinc-900">
                <div class="w-full sm:max-w-xs">
                    <flux:input
                        wire:model.live.debounce.200ms="search"
                        icon="magnifying-glass"
                        placeholder="Cari kode (mis. UQOW108) atau IP..."
                    />
                </div>

                <div class="flex flex-wrap items-center gap-1.5 text-xs">
                    @foreach ([
                        'all' => 'Semua',
                        'ps3_error' => 'Error PS3',
                        'network_port' => 'Port & Server',
                        'disconnect' => 'Putus Koneksi',
                    ] as $key => $label)
                        <button
                            type="button"
                            wire:click="setCategoryFilter('{{ $key }}')"
                            @class([
                                'cursor-pointer rounded-lg border px-2.5 py-1.5 font-semibold transition',
                                'border-blue-600 bg-blue-600 text-white dark:border-blue-500 dark:bg-blue-500' => $categoryFilter === $key,
                                'border-zinc-200 bg-zinc-50 text-zinc-700 hover:bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-300' => $categoryFilter !== $key,
                            ])
                        >
                            {{ $label }}
                        </button>
                    @endforeach
                </div>
            </div>

            @forelse ($filteredIncidents as $incident)
                <article
                    x-data="{ showRaw: false }"
                    @class([
                        'rounded-2xl border bg-white p-5 shadow-2xs dark:bg-zinc-900',
                        'border-rose-200 dark:border-rose-900/60' => $incident['severity'] === 'danger',
                        'border-amber-200 dark:border-amber-900/60' => $incident['severity'] === 'warning',
                    ])
                >
                    <div class="flex flex-wrap items-center justify-between gap-2">
                        <div class="flex flex-wrap items-center gap-2">
                            @if ($incident['severity'] === 'danger')
                                <span class="inline-flex items-center gap-1 rounded-full bg-rose-500/15 px-2.5 py-0.5 text-xs font-bold text-rose-700 dark:text-rose-300">
                                    <flux:icon.x-circle class="size-3.5" />
                                    {{ $incident['severity_label'] }}
                                </span>
                            @else
                                <span class="inline-flex items-center gap-1 rounded-full bg-amber-500/15 px-2.5 py-0.5 text-xs font-bold text-amber-700 dark:text-amber-300">
                                    <flux:icon.exclamation-triangle class="size-3.5" />
                                    {{ $incident['severity_label'] }}
                                </span>
                            @endif

                            <span class="rounded bg-zinc-100 px-2 py-0.5 font-mono text-xs font-bold text-zinc-800 dark:bg-zinc-800 dark:text-zinc-200">
                                {{ $incident['code'] }}
                            </span>

                            <span class="rounded border border-zinc-200 px-2 py-0.5 font-mono text-xs text-zinc-600 dark:border-zinc-700 dark:text-zinc-300">
                                {{ $incident['client_ip'] }}
                            </span>
                        </div>

                        <span class="text-xs text-zinc-500 dark:text-zinc-400">
                            {{ $incident['time'] }}
                        </span>
                    </div>

                    <h3 class="mt-2.5 text-sm font-bold text-zinc-900 sm:text-base dark:text-white">
                        {{ $incident['title'] }}
                    </h3>
                    <p class="mt-1 text-xs text-zinc-600 dark:text-zinc-300">
                        {{ $incident['plain_cause'] }}
                    </p>

                    <div class="mt-3 rounded-xl border border-zinc-200/90 bg-zinc-50 p-3 dark:border-zinc-800 dark:bg-zinc-950/70">
                        <div class="flex items-center gap-1.5 text-xs font-bold text-blue-700 uppercase dark:text-blue-400">
                            <flux:icon.wrench-screwdriver class="size-3.5" />
                            Solusi Cepat
                        </div>
                        <ol class="mt-1 list-inside list-decimal space-y-1 text-xs text-zinc-700 dark:text-zinc-300">
                            @foreach ($incident['steps'] as $step)
                                <li>{{ $step }}</li>
                            @endforeach
                        </ol>
                    </div>

                    <div class="mt-2.5 border-t border-zinc-100 pt-2.5 dark:border-zinc-800">
                        <button
                            type="button"
                            x-on:click="showRaw = !showRaw"
                            class="inline-flex cursor-pointer items-center gap-1.5 text-xs font-semibold text-zinc-500 hover:text-zinc-800 dark:text-zinc-400 dark:hover:text-zinc-200"
                        >
                            <flux:icon.command-line class="size-3.5" />
                            <span x-text="showRaw ? 'Sembunyikan Log Teknis' : 'Lihat Log Teknis'"></span>
                        </button>

                        <pre
                            x-show="showRaw"
                            x-cloak
                            class="mt-2 overflow-x-auto rounded-xl bg-zinc-950 p-3 font-mono text-[11px] leading-relaxed text-blue-300"
                        >{{ $incident['raw_trace'] }}</pre>
                    </div>
                </article>
            @empty
                <div class="flex flex-col items-center justify-center rounded-2xl border border-emerald-200 bg-emerald-50/50 px-6 py-10 text-center dark:border-emerald-900/50 dark:bg-emerald-950/20">
                    <div class="flex size-11 items-center justify-center rounded-2xl bg-emerald-500/15 text-emerald-600 dark:text-emerald-400">
                        <flux:icon.check-circle class="size-6" />
                    </div>
                    <h3 class="mt-2.5 text-sm font-bold text-zinc-900 dark:text-white">
                        Tidak Ada Gangguan yang Tercatat
                    </h3>
                </div>
            @endforelse
        </div>

        <!-- Right Column: Quick Error Code Dictionary -->
        <aside class="space-y-4 xl:col-span-4">
            <section class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs dark:border-zinc-800 dark:bg-zinc-900">
                <div class="flex items-center gap-2">
                    <flux:icon.book-open class="size-4 text-blue-600 dark:text-blue-400" />
                    <h2 class="text-sm font-bold text-zinc-900 dark:text-white">
                        Kamus Cepat Kode Error PS3
                    </h2>
                </div>

                <div class="mt-3.5 space-y-2.5">
                    @foreach ($errorDictionary as $dict)
                        <div class="rounded-xl border border-zinc-200 bg-zinc-50/70 p-3 dark:border-zinc-800 dark:bg-zinc-950/60">
                            <div class="font-mono text-xs font-extrabold text-blue-700 dark:text-blue-400">
                                {{ $dict['code'] }}
                            </div>
                            <p class="mt-0.5 text-xs text-zinc-700 dark:text-zinc-300">
                                {{ $dict['meaning'] }}
                            </p>
                            <div class="mt-1.5 border-t border-zinc-200/70 pt-1.5 text-xs text-zinc-600 dark:border-zinc-800 dark:text-zinc-400">
                                <strong>Solusi:</strong> {{ $dict['fix'] }}
                            </div>
                        </div>
                    @endforeach
                </div>
            </section>
        </aside>
    </div>
</div>
