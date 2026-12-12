<div class="flex h-full w-full flex-1 flex-col gap-5">
    <x-server-page-header
        title="Portal Berita & Pengumuman Publik"
        description="Kelola berita lengkap (judul, deskripsi, gambar) untuk Portal Berita dan teks berjalan di dashboard user."
    />

    <!-- Form Tambah / Edit Berita -->
    <section class="rounded-2xl border border-zinc-200 bg-white p-5 shadow-2xs dark:border-zinc-800 dark:bg-zinc-900">
        <h2 class="text-sm font-bold text-zinc-900 dark:text-white">
            {{ $editingId ? 'Ubah Berita' : 'Tambah Berita Baru' }}
        </h2>

        <form wire:submit="saveNews" class="mt-4 space-y-4">
            <div class="grid gap-3 md:grid-cols-4">
                <div>
                    <label class="mb-1.5 block text-xs font-semibold text-zinc-700 dark:text-zinc-300">Kategori / Label</label>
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
                        wire:model="formTitle"
                        label="Judul Berita (Portal Berita)"
                        placeholder="Contoh: Turnamen Akhir Pekan PES Reborn Resmi Dibuka!"
                    />
                </div>
            </div>

            <div>
                <flux:input
                    wire:model="formContent"
                    label="Ringkasan / Teks Berjalan (Maks. 280 karakter)"
                    placeholder="Contoh: Turnamen Friendly Match akhir pekan dibuka — daftarkan ID PSN Anda!"
                    required
                />
            </div>

            <div>
                <label class="mb-1.5 block text-xs font-semibold text-zinc-700 dark:text-zinc-300">
                    Deskripsi Lengkap Berita (Opsional — tampil di Portal Berita user)
                </label>
                <textarea
                    wire:model="formDescription"
                    rows="4"
                    placeholder="Tulis detail lengkap berita, jadwal event, aturan main, atau pengumuman untuk pemain..."
                    class="w-full rounded-xl border border-zinc-200 bg-white px-3.5 py-2.5 text-sm text-zinc-900 placeholder:text-zinc-400 focus:border-blue-500 focus:outline-hidden dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
                ></textarea>
                @error('formDescription')
                    <p class="mt-1 text-xs text-red-600 dark:text-red-400">{{ $message }}</p>
                @enderror
            </div>

            <div class="rounded-xl border border-zinc-200 bg-zinc-50/70 p-4 dark:border-zinc-800 dark:bg-zinc-950/60">
                <label class="block text-xs font-semibold text-zinc-700 dark:text-zinc-300">
                    Gambar Berita (Opsional • JPG/PNG/WebP maks. 3 MB)
                </label>

                <div class="mt-2.5 flex flex-col gap-3 sm:flex-row sm:items-center">
                    <input
                        type="file"
                        wire:model="imageUpload"
                        accept="image/*"
                        class="block w-full text-xs text-zinc-600 file:mr-3 file:cursor-pointer file:rounded-lg file:border-0 file:bg-blue-600 file:px-3 py-1.5 file:text-xs file:font-semibold file:text-white hover:file:bg-blue-500 dark:text-zinc-300"
                    />

                    <div wire:loading wire:target="imageUpload" class="text-xs font-medium text-blue-600 dark:text-blue-400">
                        Mengunggah gambar...
                    </div>
                </div>

                @error('imageUpload')
                    <p class="mt-1.5 text-xs text-red-600 dark:text-red-400">{{ $message }}</p>
                @enderror

                @if ($imageUpload)
                    <div class="mt-3">
                        <div class="mb-1 text-[11px] font-semibold text-zinc-500 dark:text-zinc-400">Pratinjau Gambar Baru:</div>
                        <img src="{{ $imageUpload->temporaryUrl() }}" alt="Preview" class="h-32 w-56 rounded-xl border border-zinc-200 object-cover dark:border-zinc-700" />
                    </div>
                @elseif ($existingImagePath && $editingId)
                    <div class="mt-3 flex flex-wrap items-end gap-3">
                        <div>
                            <div class="mb-1 text-[11px] font-semibold text-zinc-500 dark:text-zinc-400">Gambar Saat Ini:</div>
                            <img src="{{ route('news.image', ['news' => $editingId]) }}" alt="Gambar Berita" class="h-32 w-56 rounded-xl border border-zinc-200 object-cover dark:border-zinc-700" />
                        </div>
                        <flux:button type="button" size="xs" variant="danger" wire:click="markRemoveExistingImage" class="cursor-pointer">
                            Hapus Gambar
                        </flux:button>
                    </div>
                @endif
            </div>

            <div class="flex flex-wrap items-center justify-between gap-3">
                <label class="flex cursor-pointer items-center gap-2 text-xs font-semibold text-zinc-700 dark:text-zinc-300">
                    <input
                        type="checkbox"
                        wire:model="formIsActive"
                        class="size-4 rounded border-zinc-300 text-blue-600 focus:ring-blue-500"
                    />
                    <span>Langsung tampilkan di portal berita & teks berjalan publik</span>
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
                    <div class="flex flex-col justify-between gap-4 py-4 first:pt-0 last:pb-0 sm:flex-row sm:items-start">
                        <div class="flex flex-1 gap-3.5">
                            @if ($item->image_path)
                                <img
                                    src="{{ route('news.image', ['news' => $item->id]) }}"
                                    alt="{{ $item->displayTitle() }}"
                                    class="h-20 w-28 shrink-0 rounded-xl border border-zinc-200 object-cover dark:border-zinc-700"
                                />
                            @endif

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

                                @if ($item->title)
                                    <h3 class="text-sm font-bold text-zinc-900 dark:text-white">{{ $item->title }}</h3>
                                @endif

                                <p class="text-xs font-medium text-zinc-700 dark:text-zinc-200">
                                    {{ $item->content }}
                                </p>

                                @if ($item->description)
                                    <p class="line-clamp-2 text-xs text-zinc-500 dark:text-zinc-400">
                                        {{ $item->description }}
                                    </p>
                                @endif
                            </div>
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
                Belum ada berita. Tambahkan berita di atas untuk menampilkan portal berita & teks berjalan di dashboard user.
            </div>
        @endif
    </section>
</div>
