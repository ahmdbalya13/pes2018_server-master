@props([
    'sidebar' => false,
])

@if($sidebar)
    <flux:sidebar.brand :name="config('services.pes_server.rental_name', config('app.name', 'PES PS3 INDONESIA'))" {{ $attributes }}>
        <x-slot name="logo" class="flex aspect-square size-8 items-center justify-center overflow-hidden rounded-lg shadow-xs">
            <img src="{{ asset('images/' . rawurlencode('logo web.PNG')) }}" alt="PES PS3 INDONESIA" class="size-8 object-cover" />
        </x-slot>
    </flux:sidebar.brand>
@else
    <flux:brand :name="config('services.pes_server.rental_name', config('app.name', 'PES PS3 INDONESIA'))" {{ $attributes }}>
        <x-slot name="logo" class="flex aspect-square size-8 items-center justify-center overflow-hidden rounded-lg shadow-xs">
            <img src="{{ asset('images/' . rawurlencode('logo web.PNG')) }}" alt="PES PS3 INDONESIA" class="size-8 object-cover" />
        </x-slot>
    </flux:brand>
@endif
