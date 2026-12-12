@props([
    'sidebar' => false,
])

@php
    $brandName = 'PES REBORN SERVER INDONESIA';
@endphp

@if($sidebar)
    <flux:sidebar.brand :name="$brandName" {{ $attributes }}>
        <x-slot name="logo" class="flex aspect-square size-8 items-center justify-center overflow-hidden rounded-lg shadow-xs">
            <img src="{{ asset('images/' . rawurlencode('logo web.PNG')) }}" alt="{{ $brandName }}" class="size-8 object-cover" />
        </x-slot>
    </flux:sidebar.brand>
@else
    <flux:brand :name="$brandName" {{ $attributes }}>
        <x-slot name="logo" class="flex aspect-square size-8 items-center justify-center overflow-hidden rounded-lg shadow-xs">
            <img src="{{ asset('images/' . rawurlencode('logo web.PNG')) }}" alt="{{ $brandName }}" class="size-8 object-cover" />
        </x-slot>
    </flux:brand>
@endif
