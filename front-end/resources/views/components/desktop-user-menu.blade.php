<flux:dropdown position="bottom" align="start">
    <flux:sidebar.profile
        :name="auth()->user()->name"
        :initials="auth()->user()->initials()"
        icon:trailing="chevrons-up-down"
        data-test="sidebar-menu-button"
    />

    <flux:menu>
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
        </flux:menu.radio.group>
    </flux:menu>
</flux:dropdown>
