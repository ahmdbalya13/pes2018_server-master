@props([
    'sidebar' => false,
])

@if($sidebar)
    <flux:sidebar.brand :name="config('services.pes_server.rental_name', config('app.name', 'PES PS3 INDONESIA'))" {{ $attributes }}>
        <x-slot name="logo" class="flex aspect-square size-8 items-center justify-center rounded-lg bg-blue-600 text-white shadow-xs dark:bg-blue-500 dark:text-white">
            <x-app-logo-icon class="size-5" />
        </x-slot>
    </flux:sidebar.brand>
@else
    <flux:brand :name="config('services.pes_server.rental_name', config('app.name', 'PES PS3 INDONESIA'))" {{ $attributes }}>
        <x-slot name="logo" class="flex aspect-square size-8 items-center justify-center rounded-lg bg-blue-600 text-white shadow-xs dark:bg-blue-500 dark:text-white">
            <x-app-logo-icon class="size-5" />
        </x-slot>
    </flux:brand>
@endif
