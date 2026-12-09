<div class="flex h-full w-full flex-1 flex-col gap-6">
    <x-server-page-header
        title="Kelola Akun Pengelola"
        description="Buat akun Admin baru, atur pembagian wewenang Super Admin vs Admin, atau ganti password staf yang lupa."
        badge="Khusus Super Admin"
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

    <!-- Role Comparison & Summary Banner -->
    <div class="grid gap-4 md:grid-cols-2">
        <div class="rounded-2xl border border-emerald-200 bg-emerald-50/50 p-5 shadow-2xs dark:border-emerald-900/60 dark:bg-emerald-950/20">
            <div class="flex items-center justify-between">
                <span class="inline-flex items-center gap-1.5 rounded-full bg-emerald-600 px-2.5 py-0.5 text-xs font-bold text-white dark:bg-emerald-500 dark:text-zinc-950">
                    <flux:icon.shield-check class="size-3.5" />
                    Super Admin
                </span>
                <span class="text-2xl font-extrabold text-zinc-900 dark:text-white">{{ $superAdminCount }} akun</span>
            </div>
            <p class="mt-2.5 text-xs leading-relaxed text-zinc-600 dark:text-zinc-300">
                Wewenang penuh: <strong>Nyalakan, Matikan, & Restart Server</strong>, mengubah aturan global billing, <strong>Blokir & Kick akun PSN</strong>, serta membuat atau menghapus akun Admin.
            </p>
        </div>

        <div class="rounded-2xl border border-sky-200 bg-sky-50/50 p-5 shadow-2xs dark:border-sky-900/60 dark:bg-sky-950/20">
            <div class="flex items-center justify-between">
                <span class="inline-flex items-center gap-1.5 rounded-full bg-sky-600 px-2.5 py-0.5 text-xs font-bold text-white dark:bg-sky-500 dark:text-zinc-950">
                    <flux:icon.user class="size-3.5" />
                    Admin
                </span>
                <span class="text-2xl font-extrabold text-zinc-900 dark:text-white">{{ $adminCount }} akun</span>
            </div>
            <p class="mt-2.5 text-xs leading-relaxed text-zinc-600 dark:text-zinc-300">
                Wewenang terjaga: Bisa <strong>Menyalakan Server</strong> jika mati listrik (tidak bisa mematikan/restart), serta bisa <strong>membuka/memperpanjang masa aktif billing PSN yang habis</strong> (tidak bisa memblokir pemain).
            </p>
        </div>
    </div>

    <!-- Accounts Table -->
    <section class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs sm:p-6 dark:border-zinc-800 dark:bg-zinc-900">
        <div class="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div class="w-full sm:max-w-sm">
                <flux:input
                    wire:model.live.debounce.200ms="search"
                    icon="magnifying-glass"
                    placeholder="Cari nama atau email akun..."
                />
            </div>

            <span class="text-xs text-zinc-500 dark:text-zinc-400">
                Pendaftaran akun publik ditutup — akun hanya dapat dibuat dari halaman ini.
            </span>
        </div>

        <div class="mt-5 overflow-x-auto">
            <table class="w-full text-start text-sm">
                <thead>
                    <tr class="border-b border-zinc-200 text-xs font-semibold tracking-wider text-zinc-500 uppercase dark:border-zinc-800 dark:text-zinc-400">
                        <th class="pb-3 text-start">Nama Pengelola</th>
                        <th class="pb-3 text-start">Email Login</th>
                        <th class="pb-3 text-start">Peran & Hak Akses</th>
                        <th class="pb-3 text-end">Aksi</th>
                    </tr>
                </thead>
                <tbody class="divide-y divide-zinc-100 dark:divide-zinc-800/80">
                    @foreach ($accounts as $account)
                        <tr>
                            <td class="py-4 pe-3">
                                <div class="flex items-center gap-2">
                                    <span class="font-semibold text-zinc-900 dark:text-white">
                                        {{ $account->name }}
                                    </span>
                                    @if ($account->id === auth()->id())
                                        <span class="rounded-md bg-zinc-100 px-2 py-0.5 text-[11px] font-semibold text-zinc-600 dark:bg-zinc-800 dark:text-zinc-300">
                                            Anda
                                        </span>
                                    @endif
                                </div>
                            </td>

                            <td class="py-4 pe-3 font-mono text-xs text-zinc-700 dark:text-zinc-300">
                                {{ $account->email }}
                            </td>

                            <td class="py-4 pe-3">
                                @if ($account->isSuperAdmin())
                                    <span class="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-xs font-bold text-emerald-700 dark:text-emerald-300">
                                        <flux:icon.shield-check class="size-3.5" />
                                        Super Admin
                                    </span>
                                @else
                                    <span class="inline-flex items-center gap-1 rounded-full bg-sky-500/15 px-2.5 py-0.5 text-xs font-bold text-sky-700 dark:text-sky-300">
                                        <flux:icon.user class="size-3.5" />
                                        Admin
                                    </span>
                                @endif
                            </td>

                            <td class="py-4 text-end">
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

                                        <flux:button
                                            variant="danger"
                                            size="sm"
                                            icon="trash"
                                            wire:click="confirmDeleteAccount({{ $account->id }})"
                                            data-test="delete-account-{{ $account->id }}"
                                            class="cursor-pointer"
                                        >
                                            Hapus
                                        </flux:button>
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
            <div>
                <flux:heading size="lg">Buat Akun Pengelola Baru</flux:heading>
                <flux:text class="mt-1">
                    Akun yang dibuat di sini dapat langsung dipakai login ke dashboard.
                </flux:text>
            </div>

            <flux:input
                wire:model="formName"
                label="Nama Lengkap / Panggilan"
                placeholder="Contoh: Admin Jaga Malam"
                required
            />

            <flux:input
                wire:model="formEmail"
                type="email"
                label="Alamat Email Login"
                placeholder="Contoh: admin2@g442.local"
                required
            />

            <div>
                <label class="mb-2 block text-sm font-medium text-zinc-800 dark:text-zinc-200">
                    Pilih Peran Akun
                </label>
                <div class="grid grid-cols-2 gap-2.5">
                    <button
                        type="button"
                        wire:click="$set('formRole', 'admin')"
                        @class([
                            'cursor-pointer rounded-xl border p-3 text-start text-xs transition',
                            'border-sky-600 bg-sky-50 text-sky-900 dark:border-sky-500 dark:bg-sky-950/50 dark:text-sky-200' => $formRole === 'admin',
                            'border-zinc-200 bg-white text-zinc-700 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-300' => $formRole !== 'admin',
                        ])
                    >
                        <div class="font-bold">Admin (Disarankan)</div>
                        <div class="mt-0.5 text-[11px] opacity-80">Bisa nyalakan server mati & tambah billing PSN tanpa akses blokir/matikan server.</div>
                    </button>

                    <button
                        type="button"
                        wire:click="$set('formRole', 'super_admin')"
                        @class([
                            'cursor-pointer rounded-xl border p-3 text-start text-xs transition',
                            'border-emerald-600 bg-emerald-50 text-emerald-900 dark:border-emerald-500 dark:bg-emerald-950/50 dark:text-emerald-200' => $formRole === 'super_admin',
                            'border-zinc-200 bg-white text-zinc-700 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-300' => $formRole !== 'super_admin',
                        ])
                    >
                        <div class="font-bold">Super Admin</div>
                        <div class="mt-0.5 text-[11px] opacity-80">Kendali penuh atas mesin server, blokir akun PSN, dan manajemen akun.</div>
                    </button>
                </div>
            </div>

            <div class="grid gap-3 sm:grid-cols-2">
                <flux:input
                    wire:model="formPassword"
                    type="password"
                    label="Password Awal"
                    placeholder="Minimal 8 karakter"
                    viewable
                    required
                />

                <flux:input
                    wire:model="formPasswordConfirmation"
                    type="password"
                    label="Ulangi Password"
                    placeholder="Ketik ulang password"
                    viewable
                    required
                />
            </div>

            <div class="flex justify-end gap-2 pt-2">
                <flux:button type="button" variant="ghost" wire:click="closeCreateModal" class="cursor-pointer">
                    Batal
                </flux:button>
                <flux:button type="submit" variant="primary" data-test="submit-create-account-btn" class="cursor-pointer">
                    Simpan Akun Baru
                </flux:button>
            </div>
        </form>
    </flux:modal>

    <!-- Reset Password Modal -->
    <flux:modal name="reset-admin-password-modal" class="max-w-md md:min-w-md" wire:model="showResetModal">
        <form wire:submit="updateAccountPassword" class="space-y-4">
            <div>
                <flux:heading size="lg">Ganti Password Akun</flux:heading>
                <flux:text class="mt-1">
                    Tetapkan password baru untuk <strong>{{ $resetUserName }}</strong>.
                </flux:text>
            </div>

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
                placeholder="Ketik ulang password baru"
                viewable
                required
            />

            <div class="flex justify-end gap-2 pt-2">
                <flux:button type="button" variant="ghost" wire:click="closeResetModal" class="cursor-pointer">
                    Batal
                </flux:button>
                <flux:button type="submit" variant="primary" data-test="submit-reset-pwd-btn" class="cursor-pointer">
                    Perbarui Password
                </flux:button>
            </div>
        </form>
    </flux:modal>

    <!-- Delete Confirmation Modal -->
    <flux:modal name="delete-admin-modal" class="max-w-md md:min-w-md" wire:model="showDeleteModal">
        <div class="space-y-4">
            <div>
                <flux:heading size="lg">Hapus Akun Pengelola?</flux:heading>
                <flux:text class="mt-1">
                    Akun <strong>{{ $deleteUserName }}</strong> tidak akan bisa lagi login ke panel dashboard server ini.
                </flux:text>
            </div>

            <div class="flex justify-end gap-2 pt-2">
                <flux:button type="button" variant="ghost" wire:click="closeDeleteModal" class="cursor-pointer">
                    Batal
                </flux:button>
                <flux:button type="button" variant="danger" wire:click="deleteAccount" data-test="confirm-delete-account-btn" class="cursor-pointer">
                    Ya, Hapus Akun
                </flux:button>
            </div>
        </div>
    </flux:modal>
</div>
