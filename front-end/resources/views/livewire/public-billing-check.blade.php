<div class="mx-auto max-w-xl space-y-5">
    <!-- Search Card -->
    <section class="rounded-2xl border border-zinc-200 bg-white p-6 shadow-xs dark:border-zinc-800 dark:bg-zinc-900">
        <h1 class="text-xl font-extrabold tracking-tight text-zinc-900 dark:text-white">
            Cek Sisa Waktu Billing Akun PSN
        </h1>
        <p class="mt-1 text-xs text-zinc-500 dark:text-zinc-400">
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
                        <div class="text-xs font-medium text-zinc-500 dark:text-zinc-400">
                            Nama Akun PSN
                        </div>
                        <div class="mt-1 font-mono text-lg font-extrabold text-zinc-900 dark:text-white">
                            {{ $result['psn_id'] }}
                        </div>
                    </div>

                    <div class="rounded-xl border border-zinc-200 bg-zinc-50 p-4 dark:border-zinc-800 dark:bg-zinc-950">
                        <div class="text-xs font-medium text-zinc-500 dark:text-zinc-400">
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
                <p class="mt-1 text-xs text-zinc-500 dark:text-zinc-400">
                    Pastikan ejaan ID PSN lengkap, atau masuk dulu ke menu Online PES 2018 di PS3 untuk mengaktifkan trial awal.
                </p>
            </section>
        @endif
    @endif
</div>
