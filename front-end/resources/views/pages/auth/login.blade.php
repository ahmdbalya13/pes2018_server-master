<x-layouts::auth :title="__('Masuk Panel Operator')">
    <div class="flex flex-col gap-6">
        <x-auth-header
            :title="__('Panel Operator Server PES 2018')"
            :description="__('Masukkan email dan kata sandi operator rental untuk memantau serta mengelola server LAN PS3.')"
        />

        <!-- Session Status -->
        <x-auth-session-status class="text-center" :status="session('status')" />

        <form method="POST" action="{{ route('login.store') }}" class="flex flex-col gap-6">
            @csrf

            <!-- Email Address -->
            <flux:input
                name="email"
                :label="__('Email Operator')"
                :value="old('email')"
                type="email"
                required
                autofocus
                autocomplete="email"
                placeholder="operator@g442.local"
            />

            <!-- Password -->
            <div class="relative">
                <flux:input
                    name="password"
                    :label="__('Kata Sandi')"
                    type="password"
                    required
                    autocomplete="current-password"
                    :placeholder="__('Kata sandi')"
                    viewable
                />

                @if (Route::has('password.request'))
                    <flux:link class="absolute top-0 end-0 text-sm" :href="route('password.request')" wire:navigate>
                        {{ __('Lupa kata sandi?') }}
                    </flux:link>
                @endif
            </div>

            <!-- Remember Me -->
            <flux:checkbox name="remember" :label="__('Ingat perangkat operator ini')" :checked="old('remember')" />

            <div class="flex items-center justify-end">
                <flux:button variant="primary" type="submit" class="w-full" data-test="login-button">
                    {{ __('Masuk ke Dashboard') }}
                </flux:button>
            </div>
        </form>
    </div>
</x-layouts::auth>
