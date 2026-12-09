<div class="flex h-full w-full flex-1 flex-col gap-6">
    <!-- Top Header -->
    <x-server-page-header
        title="Profil Pemain Rental"
        description="Kelola profil akun rental, tim favorit, dan formasi tersimpan pelanggan pada database lokal SQLite."
    >
        <x-slot name="actions">
            <flux:button
                variant="primary"
                size="sm"
                icon="plus"
                wire:click="openCreateModal"
                data-test="add-profile-btn"
                class="cursor-pointer"
            >
                Tambah Profil Pemain
            </flux:button>
        </x-slot>
    </x-server-page-header>

    <!-- Local Privacy Notice Banner -->
    <div class="flex items-start gap-3 rounded-2xl border border-emerald-200/80 bg-emerald-50/70 p-4 text-xs leading-relaxed text-emerald-950 dark:border-emerald-900/60 dark:bg-emerald-950/30 dark:text-emerald-200">
        <flux:icon.shield-check class="mt-0.5 size-5 shrink-0 text-emerald-600 dark:text-emerald-400" />
        <div>
            <strong class="font-bold">Aman & Bebas Kredensial PSN:</strong>
            Server rental hanya menyimpan <strong>ID Akun Lokal, Nama Tampilan, Tim Favorit, dan Formasi</strong> di file <code>pes2018_rental.db</code>. Jangan pernah memasukkan email atau kata sandi akun PlayStation Network pribadi pelanggan.
        </div>
    </div>

    <!-- Search & Filter Controls + Profiles Table -->
    <section class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs sm:p-6 dark:border-zinc-800 dark:bg-zinc-900">
        <div class="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <!-- Search Input -->
            <div class="w-full sm:max-w-sm">
                <flux:input
                    wire:model.live.debounce.200ms="search"
                    icon="magnifying-glass"
                    placeholder="Cari nama pemain, ID bilik, atau klub..."
                />
            </div>

            <!-- Formation Filter -->
            <div class="flex flex-wrap items-center gap-2 text-xs">
                <span class="font-medium text-zinc-500 dark:text-zinc-400">Filter Formasi:</span>
                <button
                    type="button"
                    wire:click="$set('formationFilter', 'all')"
                    @class([
                        'cursor-pointer rounded-lg border px-2.5 py-1 font-semibold transition',
                        'border-emerald-600 bg-emerald-600 text-white dark:border-emerald-500 dark:bg-emerald-500 dark:text-zinc-950' => $formationFilter === 'all',
                        'border-zinc-200 bg-zinc-50 text-zinc-700 hover:bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-300' => $formationFilter !== 'all',
                    ])
                >
                    Semua ({{ count($profiles) }})
                </button>
                @foreach (['4-3-3', '4-4-2', '4-2-3-1', '4-1-2-1-2'] as $fmt)
                    <button
                        type="button"
                        wire:click="$set('formationFilter', '{{ $fmt }}')"
                        @class([
                            'cursor-pointer rounded-lg border px-2.5 py-1 font-mono font-semibold transition',
                            'border-emerald-600 bg-emerald-600 text-white dark:border-emerald-500 dark:bg-emerald-500 dark:text-zinc-950' => $formationFilter === $fmt,
                            'border-zinc-200 bg-zinc-50 text-zinc-700 hover:bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-300' => $formationFilter !== $fmt,
                        ])
                    >
                        {{ $fmt }}
                    </button>
                @endforeach
            </div>
        </div>

        <!-- Table -->
        @if (count($filteredProfiles) > 0)
            <div class="mt-5 overflow-x-auto">
                <table class="w-full text-start text-sm">
                    <thead>
                        <tr class="border-b border-zinc-200 text-xs font-semibold tracking-wider text-zinc-500 uppercase dark:border-zinc-800 dark:text-zinc-400">
                            <th class="pb-3 text-start">Nama Tampilan</th>
                            <th class="pb-3 text-start">ID Akun Lokal</th>
                            <th class="pb-3 text-start">Tim Favorit</th>
                            <th class="pb-3 text-start">Formasi</th>
                            <th class="pb-3 text-start">Terakhir Diperbarui</th>
                            <th class="pb-3 text-end">Aksi</th>
                        </tr>
                    </thead>
                    <tbody class="divide-y divide-zinc-100 dark:divide-zinc-800/80">
                        @foreach ($filteredProfiles as $profile)
                            <tr class="text-xs sm:text-sm">
                                <td class="py-3.5 pe-3 font-bold text-zinc-900 dark:text-white">
                                    {{ $profile['display_name'] }}
                                </td>
                                <td class="py-3.5 pe-3">
                                    <span class="rounded-md bg-zinc-100 px-2 py-0.5 font-mono text-xs text-zinc-700 dark:bg-zinc-800 dark:text-zinc-300">
                                        {{ $profile['account_name'] }}
                                    </span>
                                </td>
                                <td class="py-3.5 pe-3 text-zinc-700 dark:text-zinc-300">
                                    {{ $profile['preferred_team'] }}
                                </td>
                                <td class="py-3.5 pe-3">
                                    <span class="inline-flex items-center rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 font-mono text-xs font-bold text-emerald-700 dark:border-emerald-800/60 dark:bg-emerald-950/50 dark:text-emerald-300">
                                        {{ $profile['formation'] }}
                                    </span>
                                </td>
                                <td class="py-3.5 pe-3 text-xs text-zinc-500 dark:text-zinc-400">
                                    {{ $profile['updated_at'] }}
                                </td>
                                <td class="py-3.5 text-end">
                                    <flux:button
                                        variant="ghost"
                                        size="sm"
                                        icon="pencil-square"
                                        wire:click="openEditModal('{{ $profile['account_name'] }}')"
                                        class="cursor-pointer"
                                    >
                                        Ubah
                                    </flux:button>
                                </td>
                            </tr>
                        @endforeach
                    </tbody>
                </table>
            </div>
        @else
            <div class="mt-5 flex flex-col items-center justify-center rounded-xl border border-dashed border-zinc-300 bg-zinc-50/50 px-6 py-10 text-center dark:border-zinc-700/80 dark:bg-zinc-950/40">
                <flux:icon.users class="size-9 text-zinc-400 dark:text-zinc-500" />
                <div class="mt-2 text-sm font-bold text-zinc-900 dark:text-white">
                    Profil Pemain Tidak Ditemukan
                </div>
                <p class="mt-1 max-w-sm text-xs text-zinc-500 dark:text-zinc-400">
                    Tidak ada profil yang cocok dengan kata kunci atau filter formasi yang dipilih.
                </p>
            </div>
        @endif
    </section>

    <!-- Create / Edit Profile Modal -->
    <flux:modal
        name="profile-form-modal"
        class="max-w-lg md:min-w-lg"
        wire:model="showFormModal"
    >
        <form wire:submit="saveProfile" class="space-y-5">
            <div>
                <flux:heading size="lg">
                    {{ $isEditing ? 'Ubah Profil Pemain Rental' : 'Tambah Profil Pemain Baru' }}
                </flux:heading>
                <flux:text class="mt-1">
                    Pengaturan ini menyimpan nama tampilan dan formasi bawaan untuk bilik PS3 atau member rental.
                </flux:text>
            </div>

            <flux:input
                wire:model="formAccountName"
                label="ID Akun Lokal (Tanpa Spasi)"
                placeholder="Contoh: bilik_05 atau member_budi"
                :readonly="$isEditing"
                required
            />

            <flux:input
                wire:model="formDisplayName"
                label="Nama Tampilan di Layar Game"
                placeholder="Contoh: G442 Bilik 05"
                required
            />

            <flux:input
                wire:model="formPreferredTeam"
                label="Tim / Klub Favorit"
                placeholder="Contoh: FC Barcelona, Real Madrid, Liverpool"
            />

            <div>
                <label class="mb-2 block text-sm font-medium text-zinc-800 dark:text-zinc-200">
                    Formasi Default
                </label>
                <div class="grid grid-cols-3 gap-2">
                    @foreach ($availableFormations as $fmt)
                        <button
                            type="button"
                            wire:click="$set('formFormation', '{{ $fmt }}')"
                            @class([
                                'cursor-pointer rounded-xl border px-3 py-2 font-mono text-xs font-bold transition',
                                'border-emerald-600 bg-emerald-50 text-emerald-700 dark:border-emerald-500 dark:bg-emerald-950/60 dark:text-emerald-300' => $formFormation === $fmt,
                                'border-zinc-200 bg-white text-zinc-700 hover:bg-zinc-50 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-300' => $formFormation !== $fmt,
                            ])
                        >
                            {{ $fmt }}
                        </button>
                    @endforeach
                </div>
            </div>

            <div class="flex justify-end gap-2 pt-2">
                <flux:button type="button" variant="ghost" wire:click="closeFormModal" class="cursor-pointer">
                    Batal
                </flux:button>
                <flux:button type="submit" variant="primary" data-test="save-profile-btn" class="cursor-pointer">
                    Simpan Profil
                </flux:button>
            </div>
        </form>
    </flux:modal>
</div>
