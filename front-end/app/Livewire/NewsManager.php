<?php

namespace App\Livewire;

use App\Models\ServerNews;
use Flux\Flux;
use Illuminate\Support\Facades\Storage;
use Livewire\Component;
use Livewire\WithFileUploads;

class NewsManager extends Component
{
    use WithFileUploads;

    public string $formTag = 'INFO';

    public string $formTitle = '';

    public string $formContent = '';

    public string $formDescription = '';

    public $imageUpload = null;

    public ?string $existingImagePath = null;

    public bool $removeExistingImage = false;

    public bool $formIsActive = true;

    public ?int $editingId = null;

    public function saveNews(): void
    {
        $validated = $this->validate([
            'formTag' => ['required', 'string', 'in:INFO,EVENT,PENTING,MAINTENANCE'],
            'formTitle' => ['nullable', 'string', 'max:160'],
            'formContent' => ['required', 'string', 'min:5', 'max:280'],
            'formDescription' => ['nullable', 'string', 'max:5000'],
            'imageUpload' => ['nullable', 'image', 'max:3072'],
            'formIsActive' => ['boolean'],
        ], [
            'formTitle.max' => 'Judul berita maksimal 160 karakter.',
            'formContent.required' => 'Ringkasan / teks berjalan berita wajib diisi.',
            'formContent.min' => 'Ringkasan berita minimal 5 karakter.',
            'formContent.max' => 'Ringkasan berita maksimal 280 karakter.',
            'formDescription.max' => 'Deskripsi lengkap maksimal 5000 karakter.',
            'imageUpload.image' => 'File harus berupa gambar (JPG, PNG, atau WebP).',
            'imageUpload.max' => 'Ukuran gambar maksimal 3 MB.',
        ]);

        $title = trim((string) ($validated['formTitle'] ?? ''));
        $description = trim((string) ($validated['formDescription'] ?? ''));

        if ($this->editingId !== null) {
            $news = ServerNews::findOrFail($this->editingId);
            $imagePath = $news->image_path;

            if ($this->removeExistingImage && $imagePath) {
                Storage::disk('public')->delete($imagePath);
                $imagePath = null;
            }

            if ($this->imageUpload) {
                if ($imagePath) {
                    Storage::disk('public')->delete($imagePath);
                }
                $imagePath = $this->imageUpload->store('news-images', 'public');
            }

            $news->update([
                'tag' => $validated['formTag'],
                'title' => $title !== '' ? $title : null,
                'content' => trim($validated['formContent']),
                'description' => $description !== '' ? $description : null,
                'image_path' => $imagePath,
                'is_active' => $validated['formIsActive'],
            ]);
            Flux::toast(variant: 'success', text: 'Berita berhasil diperbarui.');
        } else {
            $imagePath = $this->imageUpload
                ? $this->imageUpload->store('news-images', 'public')
                : null;

            ServerNews::create([
                'tag' => $validated['formTag'],
                'title' => $title !== '' ? $title : null,
                'content' => trim($validated['formContent']),
                'description' => $description !== '' ? $description : null,
                'image_path' => $imagePath,
                'is_active' => $validated['formIsActive'],
                'created_by' => auth()->id(),
            ]);
            Flux::toast(variant: 'success', text: 'Berita baru berhasil diterbitkan ke portal & teks berjalan.');
        }

        $this->resetForm();
    }

    public function editNews(int $id): void
    {
        $news = ServerNews::findOrFail($id);
        $this->editingId = $news->id;
        $this->formTag = $news->tag;
        $this->formTitle = (string) ($news->title ?? '');
        $this->formContent = $news->content;
        $this->formDescription = (string) ($news->description ?? '');
        $this->existingImagePath = $news->image_path;
        $this->removeExistingImage = false;
        $this->imageUpload = null;
        $this->formIsActive = $news->is_active;
        $this->resetValidation();
    }

    public function markRemoveExistingImage(): void
    {
        $this->removeExistingImage = true;
        $this->existingImagePath = null;
    }

    public function toggleActive(int $id): void
    {
        $news = ServerNews::findOrFail($id);
        $news->update(['is_active' => ! $news->is_active]);

        Flux::toast(
            variant: 'success',
            text: $news->is_active ? 'Berita ditampilkan di halaman user.' : 'Berita disembunyikan.'
        );
    }

    public function deleteNews(int $id): void
    {
        $news = ServerNews::find($id);
        if ($news) {
            if ($news->image_path) {
                Storage::disk('public')->delete($news->image_path);
            }
            $news->delete();
        }

        if ($this->editingId === $id) {
            $this->resetForm();
        }

        Flux::toast(variant: 'success', text: 'Berita berhasil dihapus.');
    }

    public function resetForm(): void
    {
        $this->resetValidation();
        $this->editingId = null;
        $this->formTag = 'INFO';
        $this->formTitle = '';
        $this->formContent = '';
        $this->formDescription = '';
        $this->imageUpload = null;
        $this->existingImagePath = null;
        $this->removeExistingImage = false;
        $this->formIsActive = true;
    }

    public function render()
    {
        return view('livewire.news-manager', [
            'newsItems' => ServerNews::with('author:id,name')->latest()->get(),
        ]);
    }
}
