<div wire:poll.{{ $pollSeconds }}s="pollRefresh" class="flex h-full w-full flex-1 flex-col gap-5">
    <!-- Top Header -->
    <x-server-page-header
        title="Langganan & Billing ID PSN"
        :badge="$billingEnabled ? 'Billing Aktif' : 'Billing Nonaktif'"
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
        <section class="rounded-2xl border border-blue-200 bg-blue-50/50 p-5 shadow-2xs dark:border-blue-900/60 dark:bg-blue-950/20">
            <form wire:submit="saveSettings" class="space-y-4">
                <h2 class="text-sm font-bold text-zinc-900 dark:text-white">
                    Pengaturan Trial & Pesan Layar PS3
                </h2>

                <div class="grid gap-3 md:grid-cols-3">
                    <label class="flex cursor-pointer items-center gap-2.5 rounded-xl border border-zinc-200 bg-white p-3.5 text-xs font-semibold text-zinc-900 dark:border-zinc-800 dark:bg-zinc-900 dark:text-white">
                        <input
                            type="checkbox"
                            wire:model="billingEnabled"
                            class="size-4 rounded border-zinc-300 text-blue-600 focus:ring-blue-500"
                        />
                        <span>Aktifkan Pembatasan Billing</span>
                    </label>

                    <label class="flex cursor-pointer items-center gap-2.5 rounded-xl border border-zinc-200 bg-white p-3.5 text-xs font-semibold text-zinc-900 dark:border-zinc-800 dark:bg-zinc-900 dark:text-white">
                        <input
                            type="checkbox"
                            wire:model="autoTrialEnabled"
                            class="size-4 rounded border-zinc-300 text-blue-600 focus:ring-blue-500"
                        />
                        <span>Otomatis Trial Pemain Baru</span>
                    </label>

                    <div class="rounded-xl border border-zinc-200 bg-white p-3.5 dark:border-zinc-800 dark:bg-zinc-900">
                        <flux:input
                            wire:model="trialHours"
                            type="number"
                            min="1"
                            max="720"
                            label="Durasi Trial (Jam)"
                        />
                    </div>
                </div>

                <div class="rounded-xl border border-zinc-200 bg-white p-3.5 dark:border-zinc-800 dark:bg-zinc-900">
                    <flux:input
                        wire:model="adminContact"
                        label="Pesan Kontak Admin di TV PS3 Saat Expired"
                        placeholder="Contoh: Hubungi WA Admin 0812-XXXX-XXXX"
                    />
                </div>

                <!-- Pengaturan Harga Paket & QRIS -->
                <div class="grid gap-3 md:grid-cols-3">
                    <div class="rounded-xl border border-zinc-200 bg-white p-3.5 dark:border-zinc-800 dark:bg-zinc-900">
                        <flux:input
                            wire:model="price7d"
                            type="number"
                            min="0"
                            step="1000"
                            label="Harga Paket 7 Hari (Rp)"
                            data-test="price-7d-input"
                        />
                    </div>
                    <div class="rounded-xl border border-zinc-200 bg-white p-3.5 dark:border-zinc-800 dark:bg-zinc-900">
                        <flux:input
                            wire:model="price30d"
                            type="number"
                            min="0"
                            step="1000"
                            label="Harga Paket 30 Hari (Rp)"
                            data-test="price-30d-input"
                        />
                    </div>
                    <div class="rounded-xl border border-zinc-200 bg-white p-3.5 dark:border-zinc-800 dark:bg-zinc-900">
                        <flux:input
                            wire:model="price90d"
                            type="number"
                            min="0"
                            step="1000"
                            label="Harga Paket 90 Hari (Rp)"
                            data-test="price-90d-input"
                        />
                    </div>
                </div>

                <div class="grid gap-3 md:grid-cols-2">
                    <div class="rounded-xl border border-zinc-200 bg-white p-3.5 dark:border-zinc-800 dark:bg-zinc-900">
                        <flux:input
                            wire:model="paymentNote"
                            label="Catatan Pembayaran di Halaman User"
                            placeholder="Scan QRIS sesuai nominal tagihan..."
                        />
                    </div>

                    <div class="rounded-xl border border-zinc-200 bg-white p-3.5 dark:border-zinc-800 dark:bg-zinc-900">
                        <label class="mb-1.5 block text-xs font-semibold text-zinc-700 dark:text-zinc-300">
                            Gambar QRIS Admin (Opsional, maks. 2MB)
                        </label>
                        <input
                            type="file"
                            wire:model="qrisUpload"
                            accept="image/*"
                            class="block w-full text-xs text-zinc-600 file:me-3 file:cursor-pointer file:rounded-lg file:border-0 file:bg-blue-50 file:px-3 file:py-1.5 file:text-xs file:font-semibold file:text-blue-700 hover:file:bg-blue-100 dark:text-zinc-300 dark:file:bg-blue-950 dark:file:text-blue-300"
                        />
                        @if ($hasQrisImage)
                            <div class="mt-2 flex items-center gap-3">
                                <img
                                    src="{{ route('billing.qris') }}?v={{ time() }}"
                                    alt="Preview QRIS"
                                    class="h-14 w-14 rounded-lg border border-zinc-200 object-cover dark:border-zinc-700"
                                />
                                <flux:button type="button" size="xs" variant="ghost" wire:click="removeQrisImage" class="cursor-pointer text-red-600 dark:text-red-400">
                                    Hapus QRIS
                                </flux:button>
                            </div>
                        @endif
                    </div>
                </div>

                <div class="flex justify-end gap-2">
                    <flux:button type="button" variant="ghost" size="sm" wire:click="toggleSettingsPanel" class="cursor-pointer">
                        Tutup
                    </flux:button>
                    <flux:button type="submit" variant="primary" size="sm" data-test="save-billing-settings-btn" class="cursor-pointer">
                        Simpan
                    </flux:button>
                </div>
            </form>
        </section>
    @endif

    <!-- 4 Summary KPI Cards (Baris Lebih Pendek) -->
    <div class="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <div class="flex items-center justify-between rounded-2xl border border-zinc-200 bg-white px-4 py-3 shadow-2xs dark:border-zinc-800 dark:bg-zinc-900">
            <div>
                <div class="text-xs font-semibold text-zinc-600 dark:text-zinc-300">Berlangganan</div>
                <span class="mt-1 inline-flex items-center gap-1 rounded bg-emerald-50 px-2 py-0.5 text-[11px] font-bold text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300">
                    <flux:icon.check-circle class="size-3 text-emerald-600 dark:text-emerald-400" />
                    Aktif
                </span>
            </div>
            <div class="text-2xl font-extrabold text-zinc-900 dark:text-white">{{ $summary['active'] }}</div>
        </div>

        <div class="flex items-center justify-between rounded-2xl border border-zinc-200 bg-white px-4 py-3 shadow-2xs dark:border-zinc-800 dark:bg-zinc-900">
            <div>
                <div class="text-xs font-semibold text-zinc-600 dark:text-zinc-300">Trial {{ $trialHours }} Jam</div>
                <span class="mt-1 inline-flex items-center gap-1 rounded bg-zinc-100 px-2 py-0.5 text-[11px] font-bold text-zinc-700 dark:bg-zinc-800 dark:text-zinc-300">
                    <flux:icon.clock class="size-3 text-zinc-500 dark:text-zinc-400" />
                    Trial
                </span>
            </div>
            <div class="text-2xl font-extrabold text-zinc-900 dark:text-white">{{ $summary['trial'] }}</div>
        </div>

        <div class="flex items-center justify-between rounded-2xl border border-zinc-200 bg-white px-4 py-3 shadow-2xs dark:border-zinc-800 dark:bg-zinc-900">
            <div>
                <div class="text-xs font-semibold text-zinc-600 dark:text-zinc-300">Habis Masa Aktif</div>
                <span class="mt-1 inline-flex items-center gap-1 rounded bg-amber-50 px-2 py-0.5 text-[11px] font-bold text-amber-800 dark:bg-amber-950/60 dark:text-amber-300">
                    <flux:icon.exclamation-triangle class="size-3 text-amber-600 dark:text-amber-400" />
                    Expired
                </span>
            </div>
            <div class="text-2xl font-extrabold text-zinc-900 dark:text-white">{{ $summary['expired'] }}</div>
        </div>

        <div class="flex items-center justify-between rounded-2xl border border-zinc-200 bg-white px-4 py-3 shadow-2xs dark:border-zinc-800 dark:bg-zinc-900">
            <div>
                <div class="text-xs font-semibold text-zinc-600 dark:text-zinc-300">Diblokir</div>
                <span class="mt-1 inline-flex items-center gap-1 rounded bg-red-50 px-2 py-0.5 text-[11px] font-bold text-red-800 dark:bg-red-950/60 dark:text-red-300">
                    <flux:icon.no-symbol class="size-3 text-red-600 dark:text-red-400" />
                    Blokir
                </span>
            </div>
            <div class="text-2xl font-extrabold text-zinc-900 dark:text-white">{{ $summary['blocked'] }}</div>
        </div>
    </div>

    <!-- Antrean Permintaan Billing Mandiri dari User (Menunggu Approval) -->
    @if ($pendingOrders->isNotEmpty())
        <section
            data-test="pending-orders-section"
            class="rounded-2xl border border-amber-300 bg-amber-50/70 p-5 shadow-2xs dark:border-amber-800/80 dark:bg-amber-950/30"
        >
            <div class="flex items-center justify-between gap-2">
                <div class="flex items-center gap-2">
                    <flux:icon.clock class="size-4 text-amber-600 dark:text-amber-400" />
                    <h2 class="text-sm font-bold text-zinc-900 dark:text-white">
                        Permintaan Billing Menunggu Approval ({{ $pendingOrders->count() }})
                    </h2>
                </div>
            </div>

            <div class="mt-3.5 space-y-2.5">
                @foreach ($pendingOrders as $order)
                    <div class="flex flex-col justify-between gap-3 rounded-xl border border-amber-200/90 bg-white p-3.5 sm:flex-row sm:items-center dark:border-amber-900/50 dark:bg-zinc-900">
                        <div class="flex items-start gap-3">
                            @if ($order->hasPaymentProof())
                                <a
                                    href="{{ route('billing.proof', $order) }}?v={{ $order->updated_at?->timestamp }}"
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    title="Klik untuk memperbesar bukti pembayaran"
                                    class="shrink-0"
                                >
                                    <img
                                        src="{{ route('billing.proof', $order) }}?v={{ $order->updated_at?->timestamp }}"
                                        alt="Bukti {{ $order->order_code }}"
                                        class="h-14 w-14 rounded-lg border border-emerald-300 object-cover transition hover:opacity-85 dark:border-emerald-800"
                                    />
                                </a>
                            @endif

                            <div class="space-y-1">
                                <div class="flex flex-wrap items-center gap-2">
                                    <span class="rounded bg-amber-100 px-2 py-0.5 font-mono text-[11px] font-bold text-amber-900 dark:bg-amber-950 dark:text-amber-300">
                                        {{ $order->order_code }}
                                    </span>
                                    <span class="font-mono text-sm font-extrabold text-zinc-900 dark:text-white">
                                        {{ $order->psn_id }}
                                    </span>
                                    <span class="text-xs font-semibold text-blue-700 dark:text-blue-400">
                                        {{ $order->plan_label }} • {{ $order->formattedAmount() }}
                                    </span>
                                    @if ($order->hasPaymentProof())
                                        <span class="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2 py-0.5 text-[10px] font-bold text-emerald-800 dark:text-emerald-300">
                                            Ada Bukti Bayar
                                        </span>
                                    @else
                                        <span class="inline-flex items-center gap-1 rounded-full bg-zinc-200/80 px-2 py-0.5 text-[10px] font-semibold text-zinc-700 dark:bg-zinc-800 dark:text-zinc-300">
                                            Belum Upload Bukti
                                        </span>
                                    @endif
                                </div>
                                <div class="text-xs text-zinc-600 dark:text-zinc-300">
                                    @if ($order->player_note)
                                        Catatan user: <strong>{{ $order->player_note }}</strong> •
                                    @endif
                                    Diajukan {{ $order->created_at?->timezone(config('app.timezone', 'Asia/Jakarta'))->format('d/m H:i') }}
                                </div>
                            </div>
                        </div>

                        <div class="flex shrink-0 flex-wrap items-center gap-2">
                            @if ($order->hasPaymentProof())
                                <a
                                    href="{{ route('billing.proof', $order) }}?v={{ $order->updated_at?->timestamp }}"
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    data-test="view-order-proof-{{ $order->id }}"
                                    class="inline-flex items-center gap-1 rounded-lg border border-blue-200 bg-blue-50 px-2.5 py-1.5 text-xs font-semibold text-blue-700 transition hover:bg-blue-100 dark:border-blue-900/60 dark:bg-blue-950/50 dark:text-blue-300 dark:hover:bg-blue-900/60"
                                >
                                    <flux:icon.photo class="size-3.5" />
                                    Lihat Bukti
                                </a>
                            @endif
                            <flux:button
                                size="xs"
                                variant="primary"
                                icon="check"
                                wire:click="approveOrder({{ $order->id }})"
                                data-test="approve-order-{{ $order->id }}"
                                class="cursor-pointer"
                            >
                                Setujui & Aktifkan
                            </flux:button>
                            <flux:button
                                size="xs"
                                variant="ghost"
                                icon="x-mark"
                                wire:click="rejectOrder({{ $order->id }})"
                                data-test="reject-order-{{ $order->id }}"
                                class="cursor-pointer text-red-600 dark:text-red-400"
                            >
                                Tolak
                            </flux:button>
                        </div>
                    </div>
                @endforeach
            </div>
        </section>
    @endif

    <!-- Main PSN Subscriptions Table -->
    <section class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs dark:border-zinc-800 dark:bg-zinc-900">
        <div class="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
            <div class="w-full lg:max-w-sm">
                <flux:input
                    wire:model.live.debounce.200ms="search"
                    icon="magnifying-glass"
                    placeholder="Cari ID PSN, IP, atau catatan..."
                />
            </div>

            <div class="flex flex-wrap items-center gap-1.5 text-xs">
                @foreach ([
                    'all' => 'Semua ('.$summary['total'].')',
                    'trial' => 'Trial',
                    'active' => 'Berlangganan',
                    'expired' => 'Expired',
                    'blocked' => 'Diblokir',
                ] as $key => $label)
                    <button
                        type="button"
                        wire:click="setStatusFilter('{{ $key }}')"
                        @class([
                            'cursor-pointer rounded-lg border px-3 py-1.5 font-semibold transition',
                            'border-blue-600 bg-blue-600 text-white dark:border-blue-500 dark:bg-blue-500' => $statusFilter === $key,
                            'border-zinc-200 bg-zinc-50 text-zinc-700 hover:bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-300' => $statusFilter !== $key,
                        ])
                    >
                        {{ $label }}
                    </button>
                @endforeach
            </div>
        </div>

        @if (count($filteredSubscriptions) > 0)
            <div class="mt-4 overflow-x-auto">
                <table class="w-full text-start text-sm">
                    <thead>
                        <tr class="border-b border-zinc-200 text-xs font-semibold tracking-wider text-zinc-600 uppercase dark:border-zinc-800 dark:text-zinc-300">
                            <th class="pb-3 text-start">ID PSN</th>
                            <th class="pb-3 text-start">Paket</th>
                            <th class="pb-3 text-start">Sisa Waktu</th>
                            <th class="pb-3 text-start">IP & Catatan</th>
                            <th class="pb-3 text-end">Aksi</th>
                        </tr>
                    </thead>
                    <tbody class="divide-y divide-zinc-100 dark:divide-zinc-800/80">
                        @foreach ($filteredSubscriptions as $sub)
                            <tr class="text-xs sm:text-sm">
                                <td class="py-3.5 pe-3">
                                    <div class="flex items-center gap-2">
                                        <span class="font-mono text-sm font-bold text-zinc-900 dark:text-white">
                                            {{ $sub['psn_id'] }}
                                        </span>
                                        @if ($sub['is_online_now'])
                                            <span class="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2 py-0.5 text-[11px] font-bold text-emerald-800 dark:text-emerald-300">
                                                <span class="size-1.5 animate-pulse rounded-full bg-emerald-500" aria-hidden="true"></span>
                                                Online
                                            </span>
                                        @endif
                                    </div>
                                </td>

                                <td class="py-3.5 pe-3">
                                    @if ($sub['effective_status'] === 'active')
                                        <span class="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-xs font-bold text-emerald-800 dark:text-emerald-300">
                                            <flux:icon.check-circle class="size-3.5 text-emerald-600 dark:text-emerald-400" />
                                            {{ $sub['plan_label'] }}
                                        </span>
                                    @elseif ($sub['effective_status'] === 'trial')
                                        <span class="inline-flex items-center gap-1 rounded-full bg-zinc-200/80 px-2.5 py-0.5 text-xs font-bold text-zinc-800 dark:bg-zinc-800 dark:text-zinc-200">
                                            <flux:icon.clock class="size-3.5 text-zinc-500 dark:text-zinc-400" />
                                            {{ $sub['plan_label'] }}
                                        </span>
                                    @elseif ($sub['effective_status'] === 'expired')
                                        <span class="inline-flex items-center gap-1 rounded-full bg-amber-500/15 px-2.5 py-0.5 text-xs font-bold text-amber-800 dark:text-amber-300">
                                            <flux:icon.exclamation-triangle class="size-3.5 text-amber-600 dark:text-amber-400" />
                                            Habis ({{ $sub['plan_label'] }})
                                        </span>
                                    @else
                                        <span class="inline-flex items-center gap-1 rounded-full bg-red-500/15 px-2.5 py-0.5 text-xs font-bold text-red-800 dark:text-red-300">
                                            <flux:icon.no-symbol class="size-3.5 text-red-600 dark:text-red-400" />
                                            Diblokir
                                        </span>
                                    @endif
                                </td>

                                <td class="py-3.5 pe-3">
                                    <div @class([
                                        'font-semibold',
                                        'text-emerald-800 dark:text-emerald-300' => $sub['effective_status'] === 'active',
                                        'text-zinc-700 dark:text-zinc-200' => $sub['effective_status'] === 'trial',
                                        'text-amber-800 dark:text-amber-300' => $sub['effective_status'] === 'expired',
                                        'text-red-700 dark:text-red-300' => $sub['effective_status'] === 'blocked',
                                    ])>
                                        {{ $sub['remaining_label'] }}
                                    </div>
                                </td>

                                <td class="py-3.5 pe-3">
                                    <div class="font-mono text-xs text-zinc-700 dark:text-zinc-300">
                                        {{ $sub['last_ip'] }}
                                    </div>
                                    @if ($sub['notes'] !== '')
                                        <div class="max-w-xs truncate text-xs text-zinc-600 dark:text-zinc-300" title="{{ $sub['notes'] }}">
                                            {{ $sub['notes'] }}
                                        </div>
                                    @endif
                                </td>

                                <td class="py-3.5 text-end">
                                    @if ($sub['effective_status'] === 'blocked' && ! auth()->user()?->isSuperAdmin())
                                        <span class="inline-flex items-center gap-1 rounded-lg border border-zinc-200 bg-zinc-50 px-2.5 py-1 text-xs font-medium text-zinc-600 dark:border-zinc-700 dark:bg-zinc-800/70 dark:text-zinc-300">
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
                                                <button
                                                    type="button"
                                                    wire:click="blockAndKick('{{ $sub['psn_id'] }}')"
                                                    data-test="block-psn-{{ $sub['psn_id'] }}"
                                                    class="inline-flex cursor-pointer items-center gap-1 rounded-lg border border-red-300 bg-white px-2.5 py-1.5 text-xs font-semibold text-red-700 transition hover:bg-red-50 dark:border-red-500/70 dark:bg-transparent dark:text-red-300 dark:hover:bg-red-950/40"
                                                >
                                                    <flux:icon.no-symbol class="size-3.5" />
                                                    Blokir & Kick
                                                </button>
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
            <div class="mt-4 flex flex-col items-center justify-center rounded-xl border border-dashed border-zinc-300 bg-zinc-50/50 px-6 py-9 text-center dark:border-zinc-700/80 dark:bg-zinc-950/40">
                <flux:icon.ticket class="size-8 text-zinc-400 dark:text-zinc-500" />
                <div class="mt-2 text-sm font-bold text-zinc-900 dark:text-white">
                    Belum Ada Data ID PSN
                </div>
            </div>
        @endif
    </section>

    <!-- Grant / Manage Subscription Modal -->
    <flux:modal
        name="grant-subscription-modal"
        class="max-w-lg md:min-w-lg"
        wire:model="showGrantModal"
    >
        <form wire:submit="submitGrantModal" class="space-y-4">
            <flux:heading size="lg">
                {{ $isEditingExisting ? 'Kelola Paket ID PSN' : 'Daftarkan ID PSN' }}
            </flux:heading>

            <flux:input
                wire:model="formPsnId"
                label="ID PSN Pemain"
                placeholder="Contoh: linggar_gaming"
                :readonly="$isEditingExisting"
                required
            />

            <div>
                <label class="mb-2 block text-sm font-medium text-zinc-800 dark:text-zinc-200">
                    Paket Masa Aktif
                </label>
                @php
                    $presetChoices = [
                        '7d' => 'Paket 7 Hari',
                        '30d' => 'Paket 30 Hari',
                        '90d' => 'Paket 90 Hari',
                        'trial12h' => "Trial {$trialHours} Jam",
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
                                'border-blue-600 bg-blue-50 text-blue-700 dark:border-blue-500 dark:bg-blue-950/60 dark:text-blue-300' => $formPlanPreset === $presetKey,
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
                label="Catatan (Opsional)"
                placeholder="Contoh: WA 0812-xxxx-xxxx"
            />

            <div class="flex justify-end gap-2 pt-2">
                <flux:button type="button" variant="ghost" wire:click="closeGrantModal" class="cursor-pointer">
                    Batal
                </flux:button>
                <flux:button type="submit" variant="primary" data-test="submit-grant-psn-btn" class="cursor-pointer">
                    Aktifkan
                </flux:button>
            </div>
        </form>
    </flux:modal>
</div>
