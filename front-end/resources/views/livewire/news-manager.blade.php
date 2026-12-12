<div class="flex h-full w-full flex-1 flex-col gap-5">
    <x-server-page-header
        title="Berita & Pengumuman Publik"
        description="Teks berjalan yang tampil di bagian atas portal publik pemain."
    />

    <!-- Form Tambah / Edit Berita -->
    <section class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs dark:border-zinc-800 dark:bg-zinc-900">
        <h2 class="text-sm font-bold text-zinc-900 dark:text-white">
            {{ $editingId ? 'Ubah Berita' : 'Tambah Berita Baru' }}
        </h2>

        <form wire:submit="saveNews" class="mt-4 space-y-4">
            <div class="grid gap-3 md:grid-cols-4">
                <div>
                    <label class="mb-1.5 block text-xs font-semibold text-zinc-700 dark:text-zinc-300">Label</label>
                    <select
                        wire:model="formTag"
                        class="w-full rounded-xl border border-zinc-200 bg-white px-3 py-2 text-sm text-zinc-900 focus:border-blue-500 focus:outline-hidden dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
                    >
                        <option value="INFO">INFO</option>
                        <option value="EVENT">EVENT</option>
                        <option value="PENTING">PENTING</option>
                        <option value="MAINTENANCE">MAINTENANCE</option>
                    </select>
                </div>

                <div class="md:col-span-3">
                    <flux:input
                        wire:model="formContent"
                        label="Isi Berita (Maks. 280 karakter)"
                        placeholder="Contoh: Turnamen Friendly Match akhir pekan dibuka — daftarkan ID PSN Anda!"
                        required
                    />
                </div>
            </div>

            <div class="flex flex-wrap items-center justify-between gap-3">
                <label class="flex cursor-pointer items-center gap-2 text-xs font-semibold text-zinc-700 dark:text-zinc-300">
                    <input
                        type="checkbox"
                        wire:model="formIsActive"
                        class="size-4 rounded border-zinc-300 text-blue-600 focus:ring-blue-500"
                    />
                    <span>Langsung tampilkan di teks berjalan publik</span>
                </label>

                <div class="flex items-center gap-2">
                    @if ($editingId)
                        <flux:button type="button" variant="ghost" size="sm" wire:click="resetForm" class="cursor-pointer">
                            Batal
                        </flux:button>
                    @endif
                    <flux:button type="submit" variant="primary" size="sm" icon="megaphone" data-test="save-news-btn" class="cursor-pointer">
                        {{ $editingId ? 'Simpan Perubahan' : 'Terbitkan Berita' }}
                    </flux:button>
                </div>
            </div>
        </form>
    </section>

    <!-- Daftar Berita -->
    <section class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs dark:border-zinc-800 dark:bg-zinc-900">
        <div class="flex items-center justify-between">
            <h2 class="text-sm font-bold text-zinc-900 dark:text-white">
                Daftar Berita ({{ $newsItems->count() }})
            </h2>
        </div>

        @if ($newsItems->isNotEmpty())
            <div class="mt-4 divide-y divide-zinc-100 dark:divide-zinc-800">
                @foreach ($newsItems as $item)
                    <div class="flex flex-col justify-between gap-3 py-3.5 first:pt-0 last:pb-0 sm:flex-row sm:items-center">
                        <div class="space-y-1">
                            <div class="flex flex-wrap items-center gap-2">
                                <span @class([
                                    'rounded px-2 py-0.5 text-[11px] font-extrabold uppercase',
                                    'bg-blue-100 text-blue-800 dark:bg-blue-950 dark:text-blue-300' => $item->tag === 'INFO',
                                    'bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300' => $item->tag === 'EVENT',
                                    'bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300' => $item->tag === 'PENTING',
                                    'bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-300' => $item->tag === 'MAINTENANCE',
                                ])>
                                    {{ $item->tag }}
                                </span>

                                @if ($item->is_active)
                                    <span class="rounded-full bg-emerald-500/15 px-2 py-0.5 text-[11px] font-semibold text-emerald-700 dark:text-emerald-300">
                                        Aktif di Publik
                                    </span>
                                @else
                                    <span class="rounded-full bg-zinc-200/80 px-2 py-0.5 text-[11px] font-semibold text-zinc-600 dark:bg-zinc-800 dark:text-zinc-400">
                                        Disembunyikan
                                    </span>
                                @endif

                                <span class="text-[11px] text-zinc-500 dark:text-zinc-400">
                                    {{ $item->created_at?->timezone(config('app.timezone', 'Asia/Jakarta'))->format('d/m/Y H:i') }}
                                    @if ($item->author)
                                        • {{ $item->author->name }}
                                    @endif
                                </span>
                            </div>

                            <p class="text-sm font-medium text-zinc-900 dark:text-zinc-100">
                                {{ $item->content }}
                            </p>
                        </div>

                        <div class="flex shrink-0 flex-wrap items-center gap-1.5">
                            <flux:button
                                size="xs"
                                variant="subtle"
                                wire:click="toggleActive({{ $item->id }})"
                                class="cursor-pointer"
                            >
                                {{ $item->is_active ? 'Sembunyikan' : 'Tampilkan' }}
                            </flux:button>
                            <flux:button
                                size="xs"
                                variant="ghost"
                                icon="pencil-square"
                                wire:click="editNews({{ $item->id }})"
                                class="cursor-pointer"
                            >
                                Ubah
                            </flux:button>
                            <flux:button
                                size="xs"
                                variant="ghost"
                                icon="trash"
                                wire:click="deleteNews({{ $item->id }})"
                                class="cursor-pointer text-red-600 hover:text-red-700 dark:text-red-400"
                            >
                                Hapus
                            </flux:button>
                        </div>
                    </div>
                @endforeach
            </div>
        @else
            <div class="mt-4 rounded-xl border border-dashed border-zinc-300 bg-zinc-50/50 px-6 py-8 text-center text-xs text-zinc-500 dark:border-zinc-700/80 dark:bg-zinc-950/40 dark:text-zinc-400">
                Belum ada berita. Tambahkan berita di atas untuk menampilkan teks berjalan di portal user.
            </div>
        @endif
    </section>
</div>
