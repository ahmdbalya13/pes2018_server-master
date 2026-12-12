<?php

namespace App\Models;

use Illuminate\Database\Eloquent\Model;
use Illuminate\Database\Eloquent\Relations\BelongsTo;
use Illuminate\Support\Str;

class ServerNews extends Model
{
    protected $table = 'server_news';

    protected $fillable = [
        'tag',
        'title',
        'content',
        'description',
        'image_path',
        'is_active',
        'created_by',
    ];

    protected function casts(): array
    {
        return [
            'is_active' => 'boolean',
        ];
    }

    public function author(): BelongsTo
    {
        return $this->belongsTo(User::class, 'created_by');
    }

    public function displayTitle(): string
    {
        return $this->title !== null && trim($this->title) !== ''
            ? $this->title
            : Str::limit($this->content, 72);
    }

    public function imageUrl(): ?string
    {
        if (! $this->image_path) {
            return null;
        }

        return route('news.image', ['news' => $this->id]);
    }
}
