<?php

namespace App\Livewire;

use App\Models\ServerNews;
use Livewire\Component;

class PublicNewsPortal extends Component
{
    public ?int $limit = null;

    public string $activeTag = 'ALL';

    public string $search = '';

    public ?int $selectedNewsId = null;

    public function setTag(string $tag): void
    {
        $this->activeTag = $tag;
    }

    public function openArticle(int $id): void
    {
        $this->selectedNewsId = $id;
    }

    public function closeArticle(): void
    {
        $this->selectedNewsId = null;
    }

    public function render()
    {
        $query = ServerNews::with('author:id,name')
            ->where('is_active', true)
            ->latest();

        if ($this->activeTag !== 'ALL') {
            $query->where('tag', $this->activeTag);
        }

        if (trim($this->search) !== '') {
            $term = '%'.trim($this->search).'%';
            $query->where(function ($q) use ($term) {
                $q->where('title', 'like', $term)
                    ->orWhere('content', 'like', $term)
                    ->orWhere('description', 'like', $term);
            });
        }

        if ($this->limit !== null) {
            $query->limit($this->limit);
        }

        $articles = $query->get();
        $selectedArticle = $this->selectedNewsId
            ? ServerNews::with('author:id,name')->where('is_active', true)->find($this->selectedNewsId)
            : null;

        return view('livewire.public-news-portal', [
            'articles' => $articles,
            'selectedArticle' => $selectedArticle,
        ]);
    }
}
