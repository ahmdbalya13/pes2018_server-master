@props([
    'title',
    'description' => null,
    'badge' => null,
])

<div class="flex flex-col gap-3 border-b border-zinc-200 pb-5 sm:flex-row sm:items-center sm:justify-between dark:border-zinc-700/80">
    <div class="space-y-1">
        <div class="flex flex-wrap items-center gap-2.5">
            <h1 class="text-xl font-bold tracking-tight text-zinc-900 sm:text-2xl dark:text-white">
                {{ $title }}
            </h1>
            @if ($badge)
                <span class="inline-flex items-center rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 text-xs font-medium text-emerald-700 dark:border-emerald-800/70 dark:bg-emerald-950/50 dark:text-emerald-300">
                    {{ $badge }}
                </span>
            @endif
        </div>
        @if ($description)
            <p class="text-sm text-zinc-600 dark:text-zinc-400">
                {{ $description }}
            </p>
        @endif
    </div>

    @if (isset($actions))
        <div class="flex flex-wrap items-center gap-2">
            {{ $actions }}
        </div>
    @endif
</div>
