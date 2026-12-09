<div class="mx-auto max-w-xl space-y-6">
    <!-- Search Card -->
    <section class="rounded-2xl border border-zinc-200 bg-white p-6 shadow-xs sm:p-8 dark:border-zinc-800 dark:bg-zinc-900">
        <div class="space-y-2">
            <span class="inline-flex items-center gap-1.5 rounded-full bg-emerald-500/15 px-3 py-1 text-xs font-bold text-emerald-700 dark:text-emerald-300">
                <flux:icon.magnifying-glass class="size-3.5" />
                Pencarian Billing Pribadi
            </span>
            <h1 class="text-xl font-extrabold tracking-tight text-zinc-900 sm:text-2xl dark:text-white">
                Cek Sisa Waktu Billing Akun PSN
            </h1>
            <p class="text-xs leading-relaxed text-zinc-600 sm:text-sm dark:text-zinc-400">
                Ketik nama akun <strong>ID PSN</strong> Anda secara lengkap pada kolom di bawah untuk memeriksa sisa masa aktif bermain di server.
            </p>
        </div>

        <form wire:submit="searchPsn" class="mt-6 space-y-4">
            <flux:input
                wire:model="psnQuery"
                icon="magnifying-glass"
                label="Nama Akun ID PSN"
                placeholder="Ketik ID PSN lengkap Anda..."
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
                class="rounded-2xl border border-emerald-200 bg-white p-6 shadow-xs dark:border-emerald-900/60 dark:bg-zinc-900"
            >
                <div class="grid gap-4 sm:grid-cols-2">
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
                        <div class="mt-1 text-lg font-extrabold text-emerald-600 dark:text-emerald-400">
                            {{ $result['remaining_label'] }}
                        </div>
                    </div>
                </div>
            </section>
        @else
            <section
                data-test="public-psn-not-found"
                class="rounded-2xl border border-zinc-200 bg-white p-6 text-center shadow-2xs dark:border-zinc-800 dark:bg-zinc-900"
            >
                <div class="text-sm font-bold text-zinc-900 dark:text-white">
                    Akun PSN Tidak Ditemukan
                </div>
                <p class="mt-1 text-xs leading-relaxed text-zinc-500 dark:text-zinc-400">
                    Pastikan ejaan ID PSN diketik lengkap dan persis sesuai dengan akun di PS3 Anda. Jika Anda belum pernah masuk ke menu Online PES 2018 di server ini, kuota uji coba baru akan aktif otomatis saat pertama kali login dari PS3.
                </p>
            </section>
        @endif
    @endif
</div>
