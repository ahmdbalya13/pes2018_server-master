<?php

namespace App\Models;

use Illuminate\Database\Eloquent\Model;

class BillingConfig extends Model
{
    protected $table = 'billing_configs';

    protected $fillable = [
        'price_7d',
        'price_30d',
        'price_90d',
        'qris_image_path',
        'payment_note',
    ];

    protected function casts(): array
    {
        return [
            'price_7d' => 'integer',
            'price_30d' => 'integer',
            'price_90d' => 'integer',
        ];
    }

    public static function current(): self
    {
        return static::firstOrCreate([], [
            'price_7d' => 10000,
            'price_30d' => 30000,
            'price_90d' => 80000,
            'qris_image_path' => null,
            'payment_note' => 'Scan QRIS sesuai nominal tagihan, lalu tunggu verifikasi & approval admin.',
        ]);
    }

    /**
     * @return array<string, array{code: string, label: string, days: int, price: int}>
     */
    public function plans(): array
    {
        return [
            '7d' => [
                'code' => '7d',
                'label' => 'Langganan 7 Hari',
                'days' => 7,
                'price' => (int) $this->price_7d,
            ],
            '30d' => [
                'code' => '30d',
                'label' => 'Langganan 30 Hari',
                'days' => 30,
                'price' => (int) $this->price_30d,
            ],
            '90d' => [
                'code' => '90d',
                'label' => 'Langganan 90 Hari',
                'days' => 90,
                'price' => (int) $this->price_90d,
            ],
        ];
    }
}
