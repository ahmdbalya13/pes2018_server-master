<?php

namespace App\Livewire;

use App\Models\ServerNews;
use Flux\Flux;
use Livewire\Component;

class NewsManager extends Component
{
    public string $formTag = 'INFO';

    public string $formContent = '';

    public bool $formIsActive = true;

    public ?int $editingId = null;

    public function saveNews(): void
    {
        $validated = $this->validate([
            'formTag' => ['required', 'string', 'in:INFO,EVENT,PENTING,MAINTENANCE'],
            'formContent' => ['required', 'string', 'min:5', 'max:280'],
            'formIsActive' => ['boolean'],
        ], [
            'formContent.required' => 'Isi berita wajib diisi.',
            'formContent.min' => 'Isi berita minimal 5 karakter.',
            'formContent.max' => 'Isi berita maksimal 280 karakter.',
        ]);

        if ($this->editingId !== null) {
            $news = ServerNews::findOrFail($this->editingId);
            $news->update([
                'tag' => $validated['formTag'],
                'content' => trim($validated['formContent']),
                'is_active' => $validated['formIsActive'],
            ]);
            Flux::toast(variant: 'success', text: 'Berita berhasil diperbarui.');
        } else {
            ServerNews::create([
                'tag' => $validated['formTag'],
                'content' => trim($validated['formContent']),
                'is_active' => $validated['formIsActive'],
                'created_by' => auth()->id(),
            ]);
            Flux::toast(variant: 'success', text: 'Berita baru berhasil ditambahkan ke teks berjalan.');
        }

        $this->resetForm();
    }

    public function editNews(int $id): void
    {
        $news = ServerNews::findOrFail($id);
        $this->editingId = $news->id;
        $this->formTag = $news->tag;
        $this->formContent = $news->content;
        $this->formIsActive = $news->is_active;
        $this->resetValidation();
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
        ServerNews::whereKey($id)->delete();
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
        $this->formContent = '';
        $this->formIsActive = true;
    }

    public function render()
    {
        return view('livewire.news-manager', [
            'newsItems' => ServerNews::with('author:id,name')->latest()->get(),
        ]);
    }
}
