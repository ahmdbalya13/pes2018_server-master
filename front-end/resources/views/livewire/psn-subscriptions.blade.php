<div wire:poll.{{ $pollSeconds }}s="pollRefresh" class="flex h-full w-full flex-1 flex-col gap-6">
    <!-- Top Header -->
    <x-server-page-header
        title="Langganan & Billing ID PSN"
        description="Sistem uji coba gratis 12 jam pertama, auto-kick saat kuota waktu habis, serta aktivasi member berlangganan."
        :badge="$billingEnabled ? 'Sistem Billing Aktif' : 'Billing Nonaktif (Bebas Main)'"
    >
        <x-slot name="actions">
            @if (auth()->user()?->isSuperAdmin())
                <flux:button
                    variant="subtle"
                    size="sm"
                    icon="adjustments-horizontal"
                    wire:click="toggleSettingsPanel"
                    data-test="toggle-billing-settings-btn"
                    class="cursor-pointer"
                >
                    Aturan Trial & Kontak
                </flux:button>
            @endif

            <flux:button
                variant="filled"
                size="sm"
                icon="arrow-path"
                wire:click="refreshList"
                class="cursor-pointer"
            >
                Segarkan
            </flux:button>

            <flux:button
                variant="primary"
                size="sm"
                icon="user-plus"
                wire:click="openCreateModal"
                data-test="register-psn-btn"
                class="cursor-pointer"
            >
                Daftarkan ID PSN
            </flux:button>
        </x-slot>
    </x-server-page-header>

    <!-- Collapsible Billing Settings Panel -->
    @if ($showSettingsPanel)
        <section class="rounded-2xl border border-emerald-200 bg-emerald-50/50 p-5 shadow-2xs sm:p-6 dark:border-emerald-900/60 dark:bg-emerald-950/20">
            <form wire:submit="saveSettings" class="space-y-4">
                <div class="flex flex-col gap-1 sm:flex-row sm:items-center sm:justify-between">
                    <div>
                        <h2 class="text-base font-bold text-zinc-900 dark:text-white">
                            Pengaturan Trial Gratis & Pesan Layar PS3
                        </h2>
                        <p class="text-xs text-zinc-600 dark:text-zinc-400">
                            Atur durasi uji coba pemain baru dan pesan pengumuman yang tampil di TV PS3 ketika masa aktif habis.
                        </p>
                    </div>
                </div>

                <div class="grid gap-4 md:grid-cols-3">
                    <label class="flex cursor-pointer items-start gap-3 rounded-xl border border-zinc-200 bg-white p-3.5 dark:border-zinc-800 dark:bg-zinc-900">
                        <input
                            type="checkbox"
                            wire:model="billingEnabled"
                            class="mt-1 size-4 rounded border-zinc-300 text-emerald-600 focus:ring-emerald-500"
                        />
                        <div class="text-xs">
                            <div class="font-bold text-zinc-900 dark:text-white">Aktifkan Pembatasan Billing</div>
                            <p class="mt-0.5 text-zinc-500 dark:text-zinc-400">
                                Jika dimatikan, semua PS3 bebas masuk tanpa di-kick saat waktu habis.
                            </p>
                        </div>
                    </label>

                    <label class="flex cursor-pointer items-start gap-3 rounded-xl border border-zinc-200 bg-white p-3.5 dark:border-zinc-800 dark:bg-zinc-900">
                        <input
                            type="checkbox"
                            wire:model="autoTrialEnabled"
                            class="mt-1 size-4 rounded border-zinc-300 text-emerald-600 focus:ring-emerald-500"
                        />
                        <div class="text-xs">
                            <div class="font-bold text-zinc-900 dark:text-white">Otomatis Beri Trial Pemain Baru</div>
                            <p class="mt-0.5 text-zinc-500 dark:text-zinc-400">
                                Jika dimatikan, ID PSN baru langsung terkunci sampai didaftarkan admin (*Strict Whitelist*).
                            </p>
                        </div>
                    </label>

                    <div class="rounded-xl border border-zinc-200 bg-white p-3.5 dark:border-zinc-800 dark:bg-zinc-900">
                        <flux:input
                            wire:model="trialHours"
                            type="number"
                            min="1"
                            max="720"
                            label="Durasi Trial Awal (Jam)"
                        />
                    </div>
                </div>

                <div class="rounded-xl border border-zinc-200 bg-white p-3.5 dark:border-zinc-800 dark:bg-zinc-900">
                    <flux:input
                        wire:model="adminContact"
                        label="Pesan Kontak Admin (Ditampilkan di Pengumuman TV PS3 Saat Expired)"
                        placeholder="Contoh: Hubungi WA Admin 0812-XXXX-XXXX dengan menyertakan ID PSN Anda."
                    />
                </div>

                <div class="flex justify-end gap-2">
                    <flux:button type="button" variant="ghost" size="sm" wire:click="toggleSettingsPanel" class="cursor-pointer">
                        Tutup
                    </flux:button>
                    <flux:button type="submit" variant="primary" size="sm" data-test="save-billing-settings-btn" class="cursor-pointer">
                        Simpan Pengaturan Billing
                    </flux:button>
                </div>
            </form>
        </section>
    @endif

    <!-- 4 Summary KPI Cards -->
    <div class="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <div class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs dark:border-zinc-800 dark:bg-zinc-900">
            <div class="flex items-center justify-between">
                <span class="text-xs font-semibold text-zinc-500 dark:text-zinc-400">Member Berlangganan</span>
                <span class="rounded-lg bg-emerald-50 px-2 py-1 text-xs font-bold text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-400">Aktif</span>
            </div>
            <div class="mt-2 text-3xl font-extrabold text-zinc-900 dark:text-white">{{ $summary['active'] }}</div>
            <p class="mt-1 text-xs text-zinc-500 dark:text-zinc-400">ID PSN dengan paket aktif / VIP</p>
        </div>

        <div class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs dark:border-zinc-800 dark:bg-zinc-900">
            <div class="flex items-center justify-between">
                <span class="text-xs font-semibold text-zinc-500 dark:text-zinc-400">Trial {{ $trialHours }} Jam Berjalan</span>
                <span class="rounded-lg bg-sky-50 px-2 py-1 text-xs font-bold text-sky-700 dark:bg-sky-950/60 dark:text-sky-400">Trial</span>
            </div>
            <div class="mt-2 text-3xl font-extrabold text-zinc-900 dark:text-white">{{ $summary['trial'] }}</div>
            <p class="mt-1 text-xs text-zinc-500 dark:text-zinc-400">Pemain baru yang sedang mencoba server</p>
        </div>

        <div class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs dark:border-zinc-800 dark:bg-zinc-900">
            <div class="flex items-center justify-between">
                <span class="text-xs font-semibold text-zinc-500 dark:text-zinc-400">Habis Masa Aktif</span>
                <span class="rounded-lg bg-amber-50 px-2 py-1 text-xs font-bold text-amber-700 dark:bg-amber-950/60 dark:text-amber-400">Expired</span>
            </div>
            <div class="mt-2 text-3xl font-extrabold text-zinc-900 dark:text-white">{{ $summary['expired'] }}</div>
            <p class="mt-1 text-xs text-zinc-500 dark:text-zinc-400">Otomatis tertolak sampai diperpanjang</p>
        </div>

        <div class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs dark:border-zinc-800 dark:bg-zinc-900">
            <div class="flex items-center justify-between">
                <span class="text-xs font-semibold text-zinc-500 dark:text-zinc-400">Blacklist / Diblokir</span>
                <span class="rounded-lg bg-rose-50 px-2 py-1 text-xs font-bold text-rose-700 dark:bg-rose-950/60 dark:text-rose-400">Blokir</span>
            </div>
            <div class="mt-2 text-3xl font-extrabold text-zinc-900 dark:text-white">{{ $summary['blocked'] }}</div>
            <p class="mt-1 text-xs text-zinc-500 dark:text-zinc-400">Diblokir manual atau menunggu izin</p>
        </div>
    </div>

    <!-- Main PSN Subscriptions Table -->
    <section class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs sm:p-6 dark:border-zinc-800 dark:bg-zinc-900">
        <!-- Search & Filter Tabs -->
        <div class="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
            <div class="w-full lg:max-w-sm">
                <flux:input
                    wire:model.live.debounce.200ms="search"
                    icon="magnifying-glass"
                    placeholder="Cari ID PSN, IP terakhir, atau catatan WA..."
                />
            </div>

            <div class="flex flex-wrap items-center gap-1.5 text-xs">
                @foreach ([
                    'all' => 'Semua ('.$summary['total'].')',
                    'trial' => 'Trial',
                    'active' => 'Berlangganan',
                    'expired' => 'Habis / Expired',
                    'blocked' => 'Diblokir',
                ] as $key => $label)
                    <button
                        type="button"
                        wire:click="setStatusFilter('{{ $key }}')"
                        @class([
                            'cursor-pointer rounded-lg border px-3 py-1.5 font-semibold transition',
                            'border-emerald-600 bg-emerald-600 text-white dark:border-emerald-500 dark:bg-emerald-500 dark:text-zinc-950' => $statusFilter === $key,
                            'border-zinc-200 bg-zinc-50 text-zinc-700 hover:bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-300' => $statusFilter !== $key,
                        ])
                    >
                        {{ $label }}
                    </button>
                @endforeach
            </div>
        </div>

        <!-- Table -->
        @if (count($filteredSubscriptions) > 0)
            <div class="mt-5 overflow-x-auto">
                <table class="w-full text-start text-sm">
                    <thead>
                        <tr class="border-b border-zinc-200 text-xs font-semibold tracking-wider text-zinc-500 uppercase dark:border-zinc-800 dark:text-zinc-400">
                            <th class="pb-3 text-start">ID PSN Pemain</th>
                            <th class="pb-3 text-start">Status & Paket</th>
                            <th class="pb-3 text-start">Sisa Waktu</th>
                            <th class="pb-3 text-start">IP & Catatan Admin</th>
                            <th class="pb-3 text-end">Aksi Cepat Admin</th>
                        </tr>
                    </thead>
                    <tbody class="divide-y divide-zinc-100 dark:divide-zinc-800/80">
                        @foreach ($filteredSubscriptions as $sub)
                            <tr class="text-xs sm:text-sm">
                                <!-- PSN ID + Online Dot -->
                                <td class="py-4 pe-3">
                                    <div class="flex items-center gap-2">
                                        <span class="font-mono text-sm font-bold text-zinc-900 dark:text-white">
                                            {{ $sub['psn_id'] }}
                                        </span>
                                        @if ($sub['is_online_now'])
                                            <span class="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2 py-0.5 text-[11px] font-bold text-emerald-700 dark:text-emerald-300">
                                                <span class="size-1.5 animate-pulse rounded-full bg-emerald-500"></span>
                                                Online
                                            </span>
                                        @endif
                                    </div>
                                    <div class="mt-0.5 text-[11px] text-zinc-500 dark:text-zinc-400">
                                        Pertama masuk: {{ $sub['first_seen_at'] }}
                                    </div>
                                </td>

                                <!-- Status Badge -->
                                <td class="py-4 pe-3">
                                    @if ($sub['effective_status'] === 'active')
                                        <span class="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-xs font-bold text-emerald-700 dark:text-emerald-300">
                                            <flux:icon.check-circle class="size-3.5" />
                                            {{ $sub['plan_label'] }}
                                        </span>
                                    @elseif ($sub['effective_status'] === 'trial')
                                        <span class="inline-flex items-center gap-1 rounded-full bg-sky-500/15 px-2.5 py-0.5 text-xs font-bold text-sky-700 dark:text-sky-300">
                                            <flux:icon.clock class="size-3.5" />
                                            {{ $sub['plan_label'] }}
                                        </span>
                                    @elseif ($sub['effective_status'] === 'expired')
                                        <span class="inline-flex items-center gap-1 rounded-full bg-amber-500/15 px-2.5 py-0.5 text-xs font-bold text-amber-700 dark:text-amber-300">
                                            <flux:icon.exclamation-triangle class="size-3.5" />
                                            Habis ({{ $sub['plan_label'] }})
                                        </span>
                                    @else
                                        <span class="inline-flex items-center gap-1 rounded-full bg-rose-500/15 px-2.5 py-0.5 text-xs font-bold text-rose-700 dark:text-rose-300">
                                            <flux:icon.no-symbol class="size-3.5" />
                                            Diblokir / Blacklist
                                        </span>
                                    @endif
                                </td>

                                <!-- Remaining Time -->
                                <td class="py-4 pe-3">
                                    <div @class([
                                        'font-semibold',
                                        'text-emerald-700 dark:text-emerald-400' => $sub['effective_status'] === 'active',
                                        'text-sky-700 dark:text-sky-400' => $sub['effective_status'] === 'trial',
                                        'text-amber-700 dark:text-amber-400' => $sub['effective_status'] === 'expired',
                                        'text-rose-700 dark:text-rose-400' => $sub['effective_status'] === 'blocked',
                                    ])>
                                        {{ $sub['remaining_label'] }}
                                    </div>
                                    <div class="mt-0.5 text-[11px] text-zinc-500 dark:text-zinc-400">
                                        Batas: {{ $sub['expires_at_formatted'] }}
                                    </div>
                                </td>

                                <!-- Last IP & Notes -->
                                <td class="py-4 pe-3">
                                    <div class="font-mono text-xs text-zinc-700 dark:text-zinc-300">
                                        IP: {{ $sub['last_ip'] }}
                                    </div>
                                    @if ($sub['notes'] !== '')
                                        <div class="mt-0.5 max-w-xs truncate text-xs text-zinc-500 dark:text-zinc-400" title="{{ $sub['notes'] }}">
                                            {{ $sub['notes'] }}
                                        </div>
                                    @endif
                                </td>

                                <!-- Quick Actions -->
                                <td class="py-4 text-end">
                                    @if ($sub['effective_status'] === 'blocked' && ! auth()->user()?->isSuperAdmin())
                                        <span class="inline-flex items-center gap-1 rounded-lg border border-zinc-200 bg-zinc-50 px-2.5 py-1 text-xs font-medium text-zinc-500 dark:border-zinc-700 dark:bg-zinc-800/70 dark:text-zinc-400">
                                            <flux:icon.lock-closed class="size-3.5" />
                                            Dikunci Super Admin
                                        </span>
                                    @else
                                        <div class="inline-flex flex-wrap items-center justify-end gap-1.5">
                                            <flux:button
                                                variant="primary"
                                                size="sm"
                                                wire:click="quickExtend30Days('{{ $sub['psn_id'] }}')"
                                                data-test="extend-30d-{{ $sub['psn_id'] }}"
                                                class="cursor-pointer"
                                            >
                                                +30 Hari
                                            </flux:button>

                                            <flux:button
                                                variant="subtle"
                                                size="sm"
                                                icon="pencil-square"
                                                wire:click="openManageModal('{{ $sub['psn_id'] }}')"
                                                class="cursor-pointer"
                                            >
                                                Paket
                                            </flux:button>

                                            @if ($sub['effective_status'] !== 'blocked' && auth()->user()?->isSuperAdmin())
                                                <flux:button
                                                    variant="danger"
                                                    size="sm"
                                                    wire:click="blockAndKick('{{ $sub['psn_id'] }}')"
                                                    data-test="block-psn-{{ $sub['psn_id'] }}"
                                                    class="cursor-pointer"
                                                >
                                                    Blokir & Kick
                                                </flux:button>
                                            @endif
                                        </div>
                                    @endif
                                </td>
                            </tr>
                        @endforeach
                    </tbody>
                </table>
            </div>
        @else
            <div class="mt-5 flex flex-col items-center justify-center rounded-xl border border-dashed border-zinc-300 bg-zinc-50/50 px-6 py-10 text-center dark:border-zinc-700/80 dark:bg-zinc-950/40">
                <flux:icon.ticket class="size-9 text-zinc-400 dark:text-zinc-500" />
                <div class="mt-2.5 text-sm font-bold text-zinc-900 dark:text-white">
                    Belum Ada Data ID PSN pada Filter Ini
                </div>
                <p class="mt-1 max-w-md text-xs leading-relaxed text-zinc-500 dark:text-zinc-400">
                    Setiap pemain baru yang masuk ke menu Online PES 2018 akan otomatis tercatat di sini dengan kuota <strong>Trial {{ $trialHours }} Jam</strong>, atau klik <strong>Daftarkan ID PSN</strong> di kanan atas untuk mengaktifkan lebih dulu.
                </p>
            </div>
        @endif
    </section>

    <!-- Grant / Manage Subscription Modal -->
    <flux:modal
        name="grant-subscription-modal"
        class="max-w-lg md:min-w-lg"
        wire:model="showGrantModal"
    >
        <form wire:submit="submitGrantModal" class="space-y-5">
            <div>
                <flux:heading size="lg">
                    {{ $isEditingExisting ? 'Kelola Paket Langganan ID PSN' : 'Daftarkan / Aktifkan ID PSN Baru' }}
                </flux:heading>
                <flux:text class="mt-1">
                    Pilih paket masa aktif untuk membuka blokir atau memperpanjang akses pemain ke server.
                </flux:text>
            </div>

            <flux:input
                wire:model="formPsnId"
                label="ID PSN Pemain (Sesuai yang Tertera di PS3)"
                placeholder="Contoh: linggar_gaming"
                :readonly="$isEditingExisting"
                required
            />

            <div>
                <label class="mb-2 block text-sm font-medium text-zinc-800 dark:text-zinc-200">
                    Pilih Paket Masa Aktif
                </label>
                @php
                    $presetChoices = [
                        '7d' => 'Paket 7 Hari',
                        '30d' => 'Paket 30 Hari',
                        '90d' => 'Paket 90 Hari',
                        'trial12h' => "Reset Trial {$trialHours} Jam",
                    ];
                    if (auth()->user()?->isSuperAdmin()) {
                        $presetChoices['vip'] = 'VIP Tanpa Batas';
                    }
                @endphp
                <div class="grid grid-cols-2 gap-2 sm:grid-cols-3">
                    @foreach ($presetChoices as $presetKey => $presetLabel)
                        <button
                            type="button"
                            wire:click="$set('formPlanPreset', '{{ $presetKey }}')"
                            @class([
                                'cursor-pointer rounded-xl border px-3 py-2.5 text-xs font-bold transition',
                                'border-emerald-600 bg-emerald-50 text-emerald-700 dark:border-emerald-500 dark:bg-emerald-950/60 dark:text-emerald-300' => $formPlanPreset === $presetKey,
                                'border-zinc-200 bg-white text-zinc-700 hover:bg-zinc-50 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-300' => $formPlanPreset !== $presetKey,
                            ])
                        >
                            {{ $presetLabel }}
                        </button>
                    @endforeach
                </div>
            </div>

            <flux:input
                wire:model="formNotes"
                label="Catatan Admin (Opsional — Nomor WA / Nama Member)"
                placeholder="Contoh: WA 0812-xxxx-xxxx • Lunas Transfer"
            />

            <div class="flex justify-end gap-2 pt-2">
                <flux:button type="button" variant="ghost" wire:click="closeGrantModal" class="cursor-pointer">
                    Batal
                </flux:button>
                <flux:button type="submit" variant="primary" data-test="submit-grant-psn-btn" class="cursor-pointer">
                    Aktifkan Sekarang
                </flux:button>
            </div>
        </form>
    </flux:modal>
</div>
