<div class="space-y-4">
    <section class="rounded-2xl border border-zinc-200/90 bg-white/95 p-5 shadow-xs sm:p-6 dark:border-zinc-800 dark:bg-zinc-900/95">
        <div class="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div class="flex items-center gap-2.5">
                <span class="inline-flex size-8 items-center justify-center rounded-xl bg-blue-600 text-white dark:bg-blue-500">
                    <flux:icon.newspaper class="size-4" />
                </span>
                <div>
                    <h2 class="text-base font-extrabold tracking-tight text-zinc-900 dark:text-white">
                        Portal Berita PES Reborn
                    </h2>
                    <p class="text-xs text-zinc-600 dark:text-zinc-300">
                        Kabar terbaru seputar server, turnamen, pemeliharaan, dan komunitas PES 2018 PS3.
                    </p>
                </div>
            </div>

            @if ($limit !== null)
                <a href="{{ route('public.news') }}" wire:navigate class="inline-flex items-center gap-1 text-xs font-bold text-blue-600 hover:underline dark:text-blue-400">
                    <span>Lihat Semua Berita</span>
                    <flux:icon.arrow-right class="size-3.5" />
                </a>
            @endif
        </div>

        @if ($limit === null)
            <div class="mt-4 flex flex-col gap-3 border-t border-zinc-100 pt-4 sm:flex-row sm:items-center sm:justify-between dark:border-zinc-800">
                <div class="flex flex-wrap items-center gap-1.5">
                    @foreach (['ALL' => 'Semua', 'INFO' => 'Info', 'EVENT' => 'Event', 'PENTING' => 'Penting', 'MAINTENANCE' => 'Maintenance'] as $tagKey => $tagLabel)
                        <button
                            type="button"
                            wire:click="setTag('{{ $tagKey }}')"
                            @class([
                                'cursor-pointer rounded-full px-3 py-1 text-xs font-bold transition',
                                'bg-blue-600 text-white dark:bg-blue-500' => $activeTag === $tagKey,
                                'bg-zinc-100 text-zinc-700 hover:bg-zinc-200 dark:bg-zinc-800 dark:text-zinc-300 dark:hover:bg-zinc-700' => $activeTag !== $tagKey,
                            ])
                        >
                            {{ $tagLabel }}
                        </button>
                    @endforeach
                </div>

                <div class="w-full sm:w-64">
                    <flux:input
                        wire:model.live.debounce.300ms="search"
                        placeholder="Cari judul atau isi berita..."
                        icon="magnifying-glass"
                        size="sm"
                    />
                </div>
            </div>
        @endif

        @if ($articles->isNotEmpty())
            @php
                $headline = $articles->first();
                $restArticles = $articles->slice(1);
            @endphp

            <!-- Berita Utama (Headline ala Portal Berita) -->
            <article
                wire:click="openArticle({{ $headline->id }})"
                class="group mt-5 grid cursor-pointer overflow-hidden rounded-2xl border border-zinc-200 bg-zinc-50/70 transition hover:border-blue-400 hover:shadow-md md:grid-cols-12 dark:border-zinc-800 dark:bg-zinc-950/70 dark:hover:border-blue-600"
            >
                <div class="relative aspect-video w-full overflow-hidden bg-zinc-900 md:col-span-5 md:aspect-auto md:min-h-[220px]">
                    @if ($headline->image_path)
                        <img
                            src="{{ route('news.image', ['news' => $headline->id]) }}"
                            alt="{{ $headline->displayTitle() }}"
                            class="h-full w-full object-cover transition duration-300 group-hover:scale-105"
                        />
                    @else
                        <div class="flex h-full w-full flex-col items-center justify-center bg-gradient-to-br from-blue-900 via-slate-900 to-zinc-950 p-6 text-center">
                            <flux:icon.newspaper class="size-10 text-blue-400/80" />
                            <span class="mt-2 text-[11px] font-bold tracking-widest text-blue-300 uppercase">PES REBORN NEWS</span>
                        </div>
                    @endif
                    <span @class([
                        'absolute top-3 left-3 rounded-md px-2.5 py-1 text-[10px] font-extrabold tracking-wider uppercase shadow-sm',
                        'bg-blue-600 text-white' => $headline->tag === 'INFO',
                        'bg-emerald-600 text-white' => $headline->tag === 'EVENT',
                        'bg-amber-500 text-zinc-950' => $headline->tag === 'PENTING',
                        'bg-red-600 text-white' => $headline->tag === 'MAINTENANCE',
                    ])>
                        {{ $headline->tag }}
                    </span>
                </div>

                <div class="flex flex-col justify-between p-5 md:col-span-7">
                    <div class="space-y-2.5">
                        <div class="flex flex-wrap items-center gap-2 text-[11px] font-medium text-zinc-500 dark:text-zinc-400">
                            <span class="font-bold text-blue-600 dark:text-blue-400">BERITA UTAMA</span>
                            <span>•</span>
                            <span>{{ $headline->created_at?->timezone(config('app.timezone', 'Asia/Jakarta'))->format('d M Y, H:i') }} WIB</span>
                            @if ($headline->author)
                                <span>•</span>
                                <span>{{ $headline->author->name }}</span>
                            @endif
                        </div>

                        <h3 class="text-lg font-extrabold leading-snug text-zinc-900 transition group-hover:text-blue-600 sm:text-xl dark:text-white dark:group-hover:text-blue-400">
                            {{ $headline->displayTitle() }}
                        </h3>

                        <p class="line-clamp-3 text-xs leading-relaxed text-zinc-600 sm:text-sm dark:text-zinc-300">
                            {{ $headline->description ?: $headline->content }}
                        </p>
                    </div>

                    <div class="mt-4 flex items-center gap-1.5 text-xs font-bold text-blue-600 dark:text-blue-400">
                        <span>Baca Selengkapnya</span>
                        <flux:icon.arrow-right class="size-3.5 transition group-hover:translate-x-1" />
                    </div>
                </div>
            </article>

            <!-- Daftar Berita Lainnya -->
            @if ($restArticles->isNotEmpty())
                <div class="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                    @foreach ($restArticles as $article)
                        <article
                            wire:click="openArticle({{ $article->id }})"
                            class="group flex cursor-pointer flex-col overflow-hidden rounded-2xl border border-zinc-200 bg-white transition hover:border-blue-400 hover:shadow-sm dark:border-zinc-800 dark:bg-zinc-950/60 dark:hover:border-blue-600"
                        >
                            <div class="relative aspect-video w-full overflow-hidden bg-zinc-900">
                                @if ($article->image_path)
                                    <img
                                        src="{{ route('news.image', ['news' => $article->id]) }}"
                                        alt="{{ $article->displayTitle() }}"
                                        class="h-full w-full object-cover transition duration-300 group-hover:scale-105"
                                    />
                                @else
                                    <div class="flex h-full w-full items-center justify-center bg-gradient-to-br from-slate-800 to-zinc-950">
                                        <flux:icon.newspaper class="size-8 text-blue-400/70" />
                                    </div>
                                @endif
                                <span @class([
                                    'absolute top-2.5 left-2.5 rounded px-2 py-0.5 text-[10px] font-extrabold uppercase',
                                    'bg-blue-600 text-white' => $article->tag === 'INFO',
                                    'bg-emerald-600 text-white' => $article->tag === 'EVENT',
                                    'bg-amber-500 text-zinc-950' => $article->tag === 'PENTING',
                                    'bg-red-600 text-white' => $article->tag === 'MAINTENANCE',
                                ])>
                                    {{ $article->tag }}
                                </span>
                            </div>

                            <div class="flex flex-1 flex-col justify-between p-4">
                                <div class="space-y-1.5">
                                    <div class="text-[11px] text-zinc-500 dark:text-zinc-400">
                                        {{ $article->created_at?->timezone(config('app.timezone', 'Asia/Jakarta'))->format('d M Y, H:i') }} WIB
                                    </div>
                                    <h4 class="line-clamp-2 text-sm font-bold leading-snug text-zinc-900 transition group-hover:text-blue-600 dark:text-white dark:group-hover:text-blue-400">
                                        {{ $article->displayTitle() }}
                                    </h4>
                                    <p class="line-clamp-2 text-xs text-zinc-600 dark:text-zinc-300">
                                        {{ $article->description ?: $article->content }}
                                    </p>
                                </div>

                                <div class="mt-3 text-[11px] font-bold text-blue-600 dark:text-blue-400">
                                    Baca selengkapnya →
                                </div>
                            </div>
                        </article>
                    @endforeach
                </div>
            @endif
        @else
            <div class="mt-5 rounded-xl border border-dashed border-zinc-300 bg-zinc-50/50 px-6 py-10 text-center text-xs text-zinc-500 dark:border-zinc-700/80 dark:bg-zinc-950/40 dark:text-zinc-400">
                Belum ada berita yang diterbitkan saat ini.
            </div>
        @endif
    </section>

    <!-- Modal Pembaca Artikel Lengkap -->
    @if ($selectedArticle)
        <div
            class="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-xs"
            wire:click.self="closeArticle"
            role="dialog"
            aria-modal="true"
        >
            <div class="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-2xl border border-zinc-200 bg-white shadow-2xl dark:border-zinc-800 dark:bg-zinc-900">
                @if ($selectedArticle->image_path)
                    <div class="relative aspect-video w-full overflow-hidden bg-zinc-950">
                        <img
                            src="{{ route('news.image', ['news' => $selectedArticle->id]) }}"
                            alt="{{ $selectedArticle->displayTitle() }}"
                            class="h-full w-full object-cover"
                        />
                    </div>
                @endif

                <div class="space-y-4 p-5 sm:p-6">
                    <div class="flex flex-wrap items-center justify-between gap-2">
                        <div class="flex flex-wrap items-center gap-2">
                            <span @class([
                                'rounded px-2.5 py-0.5 text-[11px] font-extrabold uppercase',
                                'bg-blue-100 text-blue-800 dark:bg-blue-950 dark:text-blue-300' => $selectedArticle->tag === 'INFO',
                                'bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300' => $selectedArticle->tag === 'EVENT',
                                'bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300' => $selectedArticle->tag === 'PENTING',
                                'bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-300' => $selectedArticle->tag === 'MAINTENANCE',
                            ])>
                                {{ $selectedArticle->tag }}
                            </span>
                            <span class="text-xs text-zinc-500 dark:text-zinc-400">
                                {{ $selectedArticle->created_at?->timezone(config('app.timezone', 'Asia/Jakarta'))->format('d M Y, H:i') }} WIB
                                @if ($selectedArticle->author)
                                    • {{ $selectedArticle->author->name }}
                                @endif
                            </span>
                        </div>

                        <button
                            type="button"
                            wire:click="closeArticle"
                            class="cursor-pointer rounded-lg p-1.5 text-zinc-500 hover:bg-zinc-100 hover:text-zinc-900 dark:text-zinc-400 dark:hover:bg-zinc-800 dark:hover:text-white"
                            aria-label="Tutup berita"
                        >
                            <flux:icon.x-mark class="size-5" />
                        </button>
                    </div>

                    <h2 class="text-xl font-extrabold leading-snug text-zinc-900 sm:text-2xl dark:text-white">
                        {{ $selectedArticle->displayTitle() }}
                    </h2>

                    <div class="rounded-xl border border-blue-200/70 bg-blue-50/70 px-4 py-3 text-xs font-semibold text-blue-950 dark:border-blue-900/70 dark:bg-blue-950/40 dark:text-blue-100">
                        {{ $selectedArticle->content }}
                    </div>

                    @if ($selectedArticle->description)
                        <div class="prose prose-sm max-w-none text-sm leading-relaxed text-zinc-700 dark:prose-invert dark:text-zinc-200">
                            {!! nl2br(e($selectedArticle->description)) !!}
                        </div>
                    @endif

                    <div class="flex justify-end border-t border-zinc-100 pt-4 dark:border-zinc-800">
                        <flux:button size="sm" variant="primary" wire:click="closeArticle" class="cursor-pointer">
                            Tutup
                        </flux:button>
                    </div>
                </div>
            </div>
        </div>
    @endif
</div>
