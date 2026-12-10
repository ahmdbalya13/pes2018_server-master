<div class="flex h-full w-full flex-1 flex-col gap-5">
    <x-server-page-header
        title="Kelola Akun Admin"
        badge="Super Admin"
    >
        <x-slot name="actions">
            <flux:button
                variant="subtle"
                size="sm"
                icon="key"
                :href="route('security.edit')"
                wire:navigate
            >
                Ganti Password Saya
            </flux:button>

            <flux:button
                variant="primary"
                size="sm"
                icon="user-plus"
                wire:click="openCreateModal"
                data-test="open-create-account-btn"
                class="cursor-pointer"
            >
                Buat Akun Baru
            </flux:button>
        </x-slot>
    </x-server-page-header>

    <!-- Compact Role Summary -->
    <div class="grid gap-4 sm:grid-cols-2">
        <div class="flex items-center justify-between rounded-2xl border border-blue-200 bg-blue-50/50 px-5 py-4 shadow-2xs dark:border-blue-900/60 dark:bg-blue-950/20">
            <span class="inline-flex items-center gap-1.5 rounded-full bg-blue-600 px-2.5 py-0.5 text-xs font-bold text-white dark:bg-blue-500">
                <flux:icon.shield-check class="size-3.5" />
                Super Admin
            </span>
            <span class="text-2xl font-extrabold text-zinc-900 dark:text-white">{{ $superAdminCount }} akun</span>
        </div>

        <div class="flex items-center justify-between rounded-2xl border border-zinc-200 bg-white px-5 py-3.5 shadow-2xs dark:border-zinc-800 dark:bg-zinc-900">
            <span class="inline-flex items-center gap-1.5 rounded-full bg-zinc-200/80 px-2.5 py-0.5 text-xs font-bold text-zinc-800 dark:bg-zinc-800 dark:text-zinc-200">
                <flux:icon.user class="size-3.5 text-zinc-500 dark:text-zinc-400" />
                Admin
            </span>
            <span class="text-2xl font-extrabold text-zinc-900 dark:text-white">{{ $adminCount }} akun</span>
        </div>
    </div>

    <!-- Accounts Table -->
    <section class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs dark:border-zinc-800 dark:bg-zinc-900">
        <div class="w-full sm:max-w-sm">
            <flux:input
                wire:model.live.debounce.200ms="search"
                icon="magnifying-glass"
                placeholder="Cari nama atau email..."
            />
        </div>

        <div class="mt-4 overflow-x-auto">
            <table class="w-full text-start text-sm">
                <thead>
                    <tr class="border-b border-zinc-200 text-xs font-semibold tracking-wider text-zinc-600 uppercase dark:border-zinc-800 dark:text-zinc-300">
                        <th class="pb-3 text-start">Nama</th>
                        <th class="pb-3 text-start">Email</th>
                        <th class="pb-3 text-start">Peran</th>
                        <th class="pb-3 text-end">Aksi</th>
                    </tr>
                </thead>
                <tbody class="divide-y divide-zinc-100 dark:divide-zinc-800/80">
                    @foreach ($accounts as $account)
                        <tr>
                            <td class="py-3.5 pe-3">
                                <div class="flex items-center gap-2">
                                    <span class="font-semibold text-zinc-900 dark:text-white">
                                        {{ $account->name }}
                                    </span>
                                    @if ($account->id === auth()->id())
                                        <span class="rounded bg-zinc-100 px-2 py-0.5 text-[11px] font-semibold text-zinc-600 dark:bg-zinc-800 dark:text-zinc-300">
                                            Anda
                                        </span>
                                    @endif
                                </div>
                            </td>

                            <td class="py-3.5 pe-3 font-mono text-xs text-zinc-700 dark:text-zinc-300">
                                {{ $account->email }}
                            </td>

                            <td class="py-3.5 pe-3">
                                @if ($account->isSuperAdmin())
                                    <span class="inline-flex items-center gap-1 rounded-full bg-blue-500/15 px-2.5 py-0.5 text-xs font-bold text-blue-700 dark:text-blue-300">
                                        <flux:icon.shield-check class="size-3.5" />
                                        Super Admin
                                    </span>
                                @else
                                    <span class="inline-flex items-center gap-1 rounded-full bg-zinc-200/80 px-2.5 py-0.5 text-xs font-bold text-zinc-800 dark:bg-zinc-800 dark:text-zinc-200">
                                        <flux:icon.user class="size-3.5 text-zinc-500 dark:text-zinc-400" />
                                        Admin
                                    </span>
                                @endif
                            </td>

                            <td class="py-3.5 text-end">
                                <div class="inline-flex flex-wrap items-center justify-end gap-1.5">
                                    <flux:button
                                        variant="subtle"
                                        size="sm"
                                        icon="key"
                                        wire:click="openResetModal({{ $account->id }})"
                                        data-test="reset-pwd-{{ $account->id }}"
                                        class="cursor-pointer"
                                    >
                                        Ganti Password
                                    </flux:button>

                                    @if ($account->id !== auth()->id())
                                        <flux:button
                                            variant="subtle"
                                            size="sm"
                                            wire:click="toggleAccountRole({{ $account->id }})"
                                            data-test="toggle-role-{{ $account->id }}"
                                            class="cursor-pointer"
                                        >
                                            {{ $account->isSuperAdmin() ? 'Jadikan Admin' : 'Jadikan Super Admin' }}
                                        </flux:button>

                                        <button
                                            type="button"
                                            wire:click="confirmDeleteAccount({{ $account->id }})"
                                            data-test="delete-account-{{ $account->id }}"
                                            class="inline-flex cursor-pointer items-center gap-1 rounded-lg border border-red-300 bg-white px-2.5 py-1.5 text-xs font-semibold text-red-700 transition hover:bg-red-50 dark:border-red-500/70 dark:bg-transparent dark:text-red-300 dark:hover:bg-red-950/40"
                                        >
                                            <flux:icon.trash class="size-3.5" />
                                            Hapus
                                        </button>
                                    @endif
                                </div>
                            </td>
                        </tr>
                    @endforeach
                </tbody>
            </table>
        </div>
    </section>

    <!-- Create Account Modal -->
    <flux:modal name="create-admin-modal" class="max-w-lg md:min-w-lg" wire:model="showCreateModal">
        <form wire:submit="createAccount" class="space-y-4">
            <flux:heading size="lg">Buat Akun Baru</flux:heading>

            <flux:input
                wire:model="formName"
                label="Nama"
                placeholder="Contoh: Admin Jaga Malam"
                required
            />

            <flux:input
                wire:model="formEmail"
                type="email"
                label="Email Login"
                placeholder="Contoh: admin2@g442.local"
                required
            />

            <div>
                <label class="mb-2 block text-sm font-medium text-zinc-800 dark:text-zinc-200">
                    Peran Akun
                </label>
                <div class="grid grid-cols-2 gap-2.5">
                    <button
                        type="button"
                        wire:click="$set('formRole', 'admin')"
                        @class([
                            'cursor-pointer rounded-xl border p-3 text-start text-xs transition',
                            'border-blue-600 bg-blue-50 text-blue-900 dark:border-blue-500 dark:bg-blue-950/50 dark:text-blue-200' => $formRole === 'admin',
                            'border-zinc-200 bg-white text-zinc-700 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-300' => $formRole !== 'admin',
                        ])
                    >
                        <div class="font-bold">Admin</div>
                        <div class="mt-0.5 text-[11px] opacity-80">Nyalakan server mati & tambah billing PSN.</div>
                    </button>

                    <button
                        type="button"
                        wire:click="$set('formRole', 'super_admin')"
                        @class([
                            'cursor-pointer rounded-xl border p-3 text-start text-xs transition',
                            'border-blue-600 bg-blue-50 text-blue-900 dark:border-blue-500 dark:bg-blue-950/50 dark:text-blue-200' => $formRole === 'super_admin',
                            'border-zinc-200 bg-white text-zinc-700 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-300' => $formRole !== 'super_admin',
                        ])
                    >
                        <div class="font-bold">Super Admin</div>
                        <div class="mt-0.5 text-[11px] opacity-80">Kendali penuh server, blokir PSN, & akun.</div>
                    </button>
                </div>
            </div>

            <div class="grid gap-3 sm:grid-cols-2">
                <flux:input
                    wire:model="formPassword"
                    type="password"
                    label="Password"
                    placeholder="Minimal 8 karakter"
                    viewable
                    required
                />

                <flux:input
                    wire:model="formPasswordConfirmation"
                    type="password"
                    label="Ulangi Password"
                    placeholder="Ketik ulang"
                    viewable
                    required
                />
            </div>

            <div class="flex justify-end gap-2 pt-2">
                <flux:button type="button" variant="ghost" wire:click="closeCreateModal" class="cursor-pointer">
                    Batal
                </flux:button>
                <flux:button type="submit" variant="primary" data-test="submit-create-account-btn" class="cursor-pointer">
                    Simpan Akun
                </flux:button>
            </div>
        </form>
    </flux:modal>

    <!-- Reset Password Modal -->
    <flux:modal name="reset-admin-password-modal" class="max-w-md md:min-w-md" wire:model="showResetModal">
        <form wire:submit="updateAccountPassword" class="space-y-4">
            <flux:heading size="lg">Ganti Password — {{ $resetUserName }}</flux:heading>

            <flux:input
                wire:model="resetPassword"
                type="password"
                label="Password Baru"
                placeholder="Minimal 8 karakter"
                viewable
                required
            />

            <flux:input
                wire:model="resetPasswordConfirmation"
                type="password"
                label="Ulangi Password Baru"
                placeholder="Ketik ulang"
                viewable
                required
            />

            <div class="flex justify-end gap-2 pt-2">
                <flux:button type="button" variant="ghost" wire:click="closeResetModal" class="cursor-pointer">
                    Batal
                </flux:button>
                <flux:button type="submit" variant="primary" data-test="submit-reset-pwd-btn" class="cursor-pointer">
                    Perbarui
                </flux:button>
            </div>
        </form>
    </flux:modal>

    <!-- Delete Confirmation Modal -->
    <flux:modal name="delete-admin-modal" class="max-w-md md:min-w-md" wire:model="showDeleteModal">
        <div class="space-y-4">
            <div>
                <flux:heading size="lg">Hapus Akun?</flux:heading>
                <flux:text class="mt-1">
                    Hapus akses login untuk <strong>{{ $deleteUserName }}</strong>?
                </flux:text>
            </div>

            <div class="flex justify-end gap-2 pt-2">
                <flux:button type="button" variant="ghost" wire:click="closeDeleteModal" class="cursor-pointer">
                    Batal
                </flux:button>
                <flux:button type="button" variant="danger" wire:click="deleteAccount" data-test="confirm-delete-account-btn" class="cursor-pointer">
                    Hapus
                </flux:button>
            </div>
        </div>
    </flux:modal>
</div>
