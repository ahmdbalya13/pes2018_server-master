<div class="mx-auto max-w-2xl space-y-5">
    <!-- Search Card -->
    <section class="rounded-2xl border border-zinc-200 bg-white p-6 shadow-xs dark:border-zinc-800 dark:bg-zinc-900">
        <h1 class="text-xl font-extrabold tracking-tight text-zinc-900 dark:text-white">
            Cek Sisa Waktu Billing Akun PSN
        </h1>
        <p class="mt-1 text-xs text-zinc-600 dark:text-zinc-300">
            Masukkan ID PSN lengkap sesuai yang tertera di konsol PS3 Anda.
        </p>

        <form wire:submit="searchPsn" class="mt-5 space-y-4">
            <flux:input
                wire:model="psnQuery"
                icon="magnifying-glass"
                label="Nama Akun ID PSN"
                placeholder="Ketik ID PSN lengkap..."
                data-test="public-psn-search-input"
                required
            />

            <div class="flex items-center gap-2.5">
                <flux:button
                    type="submit"
                    variant="primary"
                    icon="magnifying-glass"
                    data-test="public-psn-search-btn"
                    class="cursor-pointer"
                >
                    Cari Akun PSN
                </flux:button>

                @if ($hasSearched)
                    <flux:button
                        type="button"
                        variant="ghost"
                        wire:click="resetSearch"
                        class="cursor-pointer"
                    >
                        Bersihkan
                    </flux:button>
                @endif
            </div>
        </form>
    </section>

    <!-- Single-Account Result (Strictly PSN Name & Remaining Time Only) -->
    @if ($hasSearched)
        @if ($result !== null)
            <section
                data-test="public-psn-result-card"
                class="rounded-2xl border border-blue-200 bg-white p-5 shadow-xs dark:border-blue-900/60 dark:bg-zinc-900"
            >
                <div class="grid gap-3.5 sm:grid-cols-2">
                    <div class="rounded-xl border border-zinc-200 bg-zinc-50 p-4 dark:border-zinc-800 dark:bg-zinc-950">
                        <div class="text-xs font-medium text-zinc-600 dark:text-zinc-300">
                            Nama Akun PSN
                        </div>
                        <div class="mt-1 font-mono text-lg font-extrabold text-zinc-900 dark:text-white">
                            {{ $result['psn_id'] }}
                        </div>
                    </div>

                    <div class="rounded-xl border border-zinc-200 bg-zinc-50 p-4 dark:border-zinc-800 dark:bg-zinc-950">
                        <div class="text-xs font-medium text-zinc-600 dark:text-zinc-300">
                            Sisa Waktu
                        </div>
                        <div class="mt-1 text-lg font-extrabold text-blue-600 dark:text-blue-400">
                            {{ $result['remaining_label'] }}
                        </div>
                    </div>
                </div>
            </section>
        @else
            <section
                data-test="public-psn-not-found"
                class="rounded-2xl border border-zinc-200 bg-white p-5 text-center shadow-2xs dark:border-zinc-800 dark:bg-zinc-900"
            >
                <div class="text-sm font-bold text-zinc-900 dark:text-white">
                    Akun PSN Tidak Ditemukan
                </div>
                <p class="mt-1 text-xs text-zinc-600 dark:text-zinc-300">
                    Pastikan ejaan ID PSN lengkap, atau masuk dulu ke menu Online PES 2018 di PS3 untuk mengaktifkan trial awal.
                </p>
            </section>
        @endif
    @endif

    <!-- Self-Service Billing Order + Harga Otomatis + QRIS -->
    <section class="rounded-2xl border border-zinc-200 bg-white p-6 shadow-xs dark:border-zinc-800 dark:bg-zinc-900">
        <h2 class="text-lg font-extrabold tracking-tight text-zinc-900 dark:text-white">
            Tambah / Perpanjang Billing Sendiri
        </h2>
        <p class="mt-1 text-xs text-zinc-600 dark:text-zinc-300">
            Pilih paket durasi untuk melihat nominal pembayaran, lalu scan QRIS dan tunggu approval admin.
        </p>

        <form wire:submit="submitOrder" class="mt-5 space-y-4">
            <flux:input
                wire:model="orderPsnId"
                label="ID PSN yang Akan Diaktifkan"
                placeholder="Ketik ID PSN Anda..."
                data-test="self-order-psn-input"
                required
            />

            <div>
                <div class="mb-2 text-xs font-semibold text-zinc-700 dark:text-zinc-300">Pilih Paket Langganan</div>
                <div class="grid gap-2.5 sm:grid-cols-3">
                    @foreach ($plans as $code => $plan)
                        <button
                            type="button"
                            wire:click="$set('selectedPlan', '{{ $code }}')"
                            data-test="self-order-plan-{{ $code }}"
                            @class([
                                'cursor-pointer rounded-xl border p-3.5 text-start transition',
                                'border-blue-600 bg-blue-50/80 ring-1 ring-blue-600 dark:border-blue-500 dark:bg-blue-950/50 dark:ring-blue-500' => $selectedPlan === $code,
                                'border-zinc-200 bg-zinc-50/60 hover:bg-zinc-100 dark:border-zinc-800 dark:bg-zinc-950/50 dark:hover:bg-zinc-800/70' => $selectedPlan !== $code,
                            ])
                        >
                            <div class="text-xs font-bold text-zinc-900 dark:text-white">{{ $plan['label'] }}</div>
                            <div class="mt-1 text-base font-extrabold text-blue-600 dark:text-blue-400">
                                Rp {{ number_format($plan['price'], 0, ',', '.') }}
                            </div>
                        </button>
                    @endforeach
                </div>
            </div>

            <div class="flex items-center justify-between rounded-xl border border-blue-200 bg-blue-50/70 px-4 py-3 dark:border-blue-900/60 dark:bg-blue-950/35">
                <span class="text-xs font-semibold text-zinc-700 dark:text-zinc-200">Total Pembayaran</span>
                <span class="text-lg font-extrabold text-blue-700 dark:text-blue-300" data-test="self-order-total-price">
                    Rp {{ number_format($selectedPrice, 0, ',', '.') }}
                </span>
            </div>

            <flux:input
                wire:model="playerNote"
                label="Catatan / Nama Pengirim / No. WA (Opsional)"
                placeholder="Contoh: Transfer a.n. Linggar / WA 0812-xxxx"
            />

            <flux:button
                type="submit"
                variant="primary"
                icon="qr-code"
                data-test="self-order-submit-btn"
                class="w-full cursor-pointer sm:w-auto"
            >
                Buat Tagihan & Tampilkan QRIS
            </flux:button>
        </form>
    </section>

    <!-- Active Order Status + QRIS Display -->
    @if ($activeOrder !== null)
        <section
            data-test="self-order-invoice-card"
            class="rounded-2xl border border-blue-300 bg-blue-50/50 p-6 shadow-xs dark:border-blue-800/80 dark:bg-blue-950/30"
        >
            <div class="flex flex-wrap items-center justify-between gap-2">
                <div>
                    <div class="font-mono text-xs font-bold text-blue-700 dark:text-blue-300">
                        {{ $activeOrder->order_code }}
                    </div>
                    <h3 class="text-base font-extrabold text-zinc-900 dark:text-white">
                        Tagihan {{ $activeOrder->plan_label }} — {{ $activeOrder->psn_id }}
                    </h3>
                </div>

                @if ($activeOrder->status === 'approved')
                    <span class="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-3 py-1 text-xs font-bold text-emerald-800 dark:text-emerald-300">
                        <flux:icon.check-circle class="size-3.5" />
                        Disetujui & Aktif
                    </span>
                @elseif ($activeOrder->status === 'rejected')
                    <span class="inline-flex items-center gap-1 rounded-full bg-red-500/15 px-3 py-1 text-xs font-bold text-red-700 dark:text-red-300">
                        <flux:icon.x-circle class="size-3.5" />
                        Ditolak
                    </span>
                @else
                    <span class="inline-flex items-center gap-1 rounded-full bg-amber-500/15 px-3 py-1 text-xs font-bold text-amber-800 dark:text-amber-300">
                        <flux:icon.clock class="size-3.5" />
                        Menunggu Approval Admin
                    </span>
                @endif
            </div>

            <div class="mt-4 grid gap-4 md:grid-cols-12">
                <div class="flex flex-col items-center justify-center rounded-xl border border-zinc-200 bg-white p-4 text-center md:col-span-5 dark:border-zinc-800 dark:bg-zinc-950">
                    @if ($hasQrisImage)
                        <img
                            src="{{ route('billing.qris') }}?v={{ $activeOrder->updated_at?->timestamp }}"
                            alt="QRIS Pembayaran Server PES 2018"
                            class="max-h-56 w-auto rounded-lg border border-zinc-200 object-contain dark:border-zinc-800"
                        />
                        <span class="mt-2 text-[11px] font-medium text-zinc-500 dark:text-zinc-400">
                            Scan QRIS di atas dengan e-wallet / m-banking
                        </span>
                    @else
                        <flux:icon.qr-code class="size-14 text-zinc-400 dark:text-zinc-500" />
                        <div class="mt-2 text-xs font-bold text-zinc-800 dark:text-zinc-200">
                            Gambar QRIS Menyusul
                        </div>
                        <p class="mt-1 text-[11px] text-zinc-500 dark:text-zinc-400">
                            Admin belum mengunggah gambar QRIS. Silakan hubungi admin untuk pembayaran.
                        </p>
                    @endif
                </div>

                <div class="flex flex-col justify-between gap-3 rounded-xl border border-zinc-200 bg-white p-4 md:col-span-7 dark:border-zinc-800 dark:bg-zinc-950">
                    <div class="space-y-2 text-xs">
                        <div class="flex items-center justify-between border-b border-zinc-100 pb-2 dark:border-zinc-800">
                            <span class="text-zinc-500 dark:text-zinc-400">ID PSN</span>
                            <span class="font-mono font-bold text-zinc-900 dark:text-white">{{ $activeOrder->psn_id }}</span>
                        </div>
                        <div class="flex items-center justify-between border-b border-zinc-100 pb-2 dark:border-zinc-800">
                            <span class="text-zinc-500 dark:text-zinc-400">Paket</span>
                            <span class="font-semibold text-zinc-900 dark:text-white">{{ $activeOrder->plan_label }}</span>
                        </div>
                        <div class="flex items-center justify-between border-b border-zinc-100 pb-2 dark:border-zinc-800">
                            <span class="text-zinc-500 dark:text-zinc-400">Nominal Bayar</span>
                            <span class="text-sm font-extrabold text-blue-600 dark:text-blue-400">{{ $activeOrder->formattedAmount() }}</span>
                        </div>
                        @if ($activeOrder->player_note)
                            <div class="flex items-center justify-between">
                                <span class="text-zinc-500 dark:text-zinc-400">Catatan Anda</span>
                                <span class="text-zinc-700 dark:text-zinc-300">{{ $activeOrder->player_note }}</span>
                            </div>
                        @endif
                    </div>

                    <p class="rounded-lg bg-zinc-50 p-2.5 text-[11px] text-zinc-600 dark:bg-zinc-900 dark:text-zinc-300">
                        {{ $paymentNote }}
                    </p>
                </div>
            </div>
        </section>
    @endif
</div>
