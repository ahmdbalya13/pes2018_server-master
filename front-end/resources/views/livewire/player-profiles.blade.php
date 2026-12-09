<div class="flex h-full w-full flex-1 flex-col gap-5">
    <!-- Top Header -->
    <x-server-page-header title="Profil Pemain Rental">
        <x-slot name="actions">
            <flux:button
                variant="primary"
                size="sm"
                icon="plus"
                wire:click="openCreateModal"
                data-test="add-profile-btn"
                class="cursor-pointer"
            >
                Tambah Profil
            </flux:button>
        </x-slot>
    </x-server-page-header>

    <!-- Search & Filter Controls + Profiles Table -->
    <section class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs dark:border-zinc-800 dark:bg-zinc-900">
        <div class="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div class="w-full sm:max-w-sm">
                <flux:input
                    wire:model.live.debounce.200ms="search"
                    icon="magnifying-glass"
                    placeholder="Cari nama pemain, ID, atau klub..."
                />
            </div>

            <div class="flex flex-wrap items-center gap-1.5 text-xs">
                <button
                    type="button"
                    wire:click="$set('formationFilter', 'all')"
                    @class([
                        'cursor-pointer rounded-lg border px-2.5 py-1 font-semibold transition',
                        'border-blue-600 bg-blue-600 text-white dark:border-blue-500 dark:bg-blue-500' => $formationFilter === 'all',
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
                            'border-blue-600 bg-blue-600 text-white dark:border-blue-500 dark:bg-blue-500' => $formationFilter === $fmt,
                            'border-zinc-200 bg-zinc-50 text-zinc-700 hover:bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-300' => $formationFilter !== $fmt,
                        ])
                    >
                        {{ $fmt }}
                    </button>
                @endforeach
            </div>
        </div>

        @if (count($filteredProfiles) > 0)
            <div class="mt-4 overflow-x-auto">
                <table class="w-full text-start text-sm">
                    <thead>
                        <tr class="border-b border-zinc-200 text-xs font-semibold tracking-wider text-zinc-500 uppercase dark:border-zinc-800 dark:text-zinc-400">
                            <th class="pb-3 text-start">Nama Tampilan</th>
                            <th class="pb-3 text-start">ID Akun</th>
                            <th class="pb-3 text-start">Tim Favorit</th>
                            <th class="pb-3 text-start">Formasi</th>
                            <th class="pb-3 text-start">Diperbarui</th>
                            <th class="pb-3 text-end">Aksi</th>
                        </tr>
                    </thead>
                    <tbody class="divide-y divide-zinc-100 dark:divide-zinc-800/80">
                        @foreach ($filteredProfiles as $profile)
                            <tr class="text-xs sm:text-sm">
                                <td class="py-3 pe-3 font-bold text-zinc-900 dark:text-white">
                                    {{ $profile['display_name'] }}
                                </td>
                                <td class="py-3 pe-3">
                                    <span class="rounded bg-zinc-100 px-2 py-0.5 font-mono text-xs text-zinc-700 dark:bg-zinc-800 dark:text-zinc-300">
                                        {{ $profile['account_name'] }}
                                    </span>
                                </td>
                                <td class="py-3 pe-3 text-zinc-700 dark:text-zinc-300">
                                    {{ $profile['preferred_team'] }}
                                </td>
                                <td class="py-3 pe-3">
                                    <span class="inline-flex items-center rounded-full border border-blue-200 bg-blue-50 px-2.5 py-0.5 font-mono text-xs font-bold text-blue-700 dark:border-blue-800/60 dark:bg-blue-950/50 dark:text-blue-300">
                                        {{ $profile['formation'] }}
                                    </span>
                                </td>
                                <td class="py-3 pe-3 text-xs text-zinc-500 dark:text-zinc-400">
                                    {{ $profile['updated_at'] }}
                                </td>
                                <td class="py-3 text-end">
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
            <div class="mt-4 flex flex-col items-center justify-center rounded-xl border border-dashed border-zinc-300 bg-zinc-50/50 px-6 py-9 text-center dark:border-zinc-700/80 dark:bg-zinc-950/40">
                <flux:icon.users class="size-8 text-zinc-400 dark:text-zinc-500" />
                <div class="mt-2 text-sm font-bold text-zinc-900 dark:text-white">
                    Profil Pemain Tidak Ditemukan
                </div>
            </div>
        @endif
    </section>

    <!-- Create / Edit Profile Modal -->
    <flux:modal
        name="profile-form-modal"
        class="max-w-lg md:min-w-lg"
        wire:model="showFormModal"
    >
        <form wire:submit="saveProfile" class="space-y-4">
            <flux:heading size="lg">
                {{ $isEditing ? 'Ubah Profil Pemain' : 'Tambah Profil Pemain' }}
            </flux:heading>

            <flux:input
                wire:model="formAccountName"
                label="ID Akun Lokal"
                placeholder="Contoh: bilik_05"
                :readonly="$isEditing"
                required
            />

            <flux:input
                wire:model="formDisplayName"
                label="Nama Tampilan"
                placeholder="Contoh: G442 Bilik 05"
                required
            />

            <flux:input
                wire:model="formPreferredTeam"
                label="Klub Favorit"
                placeholder="Contoh: FC Barcelona"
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
                                'border-blue-600 bg-blue-50 text-blue-700 dark:border-blue-500 dark:bg-blue-950/60 dark:text-blue-300' => $formFormation === $fmt,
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
                    Simpan
                </flux:button>
            </div>
        </form>
    </flux:modal>
</div>
