<?php

namespace App\Models;

use Illuminate\Database\Eloquent\Model;
use Illuminate\Database\Eloquent\Relations\BelongsTo;
use Illuminate\Support\Facades\Storage;

class BillingOrder extends Model
{
    public const STATUS_PENDING = 'pending';

    public const STATUS_APPROVED = 'approved';

    public const STATUS_REJECTED = 'rejected';

    protected $table = 'billing_orders';

    protected $fillable = [
        'order_code',
        'psn_id',
        'plan_code',
        'plan_label',
        'duration_days',
        'amount_idr',
        'status',
        'player_note',
        'payment_proof_path',
        'admin_note',
        'reviewed_by',
        'reviewed_at',
    ];

    protected function casts(): array
    {
        return [
            'duration_days' => 'integer',
            'amount_idr' => 'integer',
            'reviewed_at' => 'datetime',
        ];
    }

    public function reviewer(): BelongsTo
    {
        return $this->belongsTo(User::class, 'reviewed_by');
    }

    public function formattedAmount(): string
    {
        return 'Rp '.number_format($this->amount_idr, 0, ',', '.');
    }

    public function hasPaymentProof(): bool
    {
        return (bool) ($this->payment_proof_path && Storage::disk('public')->exists($this->payment_proof_path));
    }
}
