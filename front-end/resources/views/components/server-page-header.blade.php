@props([
    'title',
    'description' => null,
    'badge' => null,
])

<div class="flex flex-col gap-3 border-b border-zinc-200 pb-4 sm:flex-row sm:items-center sm:justify-between dark:border-zinc-800">
    <div class="space-y-0.5">
        <div class="flex flex-wrap items-center gap-2.5">
            <h1 class="text-xl font-bold tracking-tight text-zinc-900 sm:text-2xl dark:text-white">
                {{ $title }}
            </h1>
            @if ($badge)
                <span class="inline-flex items-center rounded-full border border-blue-200 bg-blue-50 px-2.5 py-0.5 text-xs font-semibold text-blue-700 dark:border-blue-800/70 dark:bg-blue-950/50 dark:text-blue-300">
                    {{ $badge }}
                </span>
            @endif
        </div>
        @if ($description)
            <p class="text-xs text-zinc-500 dark:text-zinc-400">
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
