<?php

namespace App\Livewire;

use App\Models\BillingConfig;
use App\Models\BillingOrder;
use App\Services\PesServerDataService;
use Illuminate\Support\Facades\Storage;
use Illuminate\Support\Str;
use Livewire\Component;

class PublicBillingCheck extends Component
{
    public string $psnQuery = '';

    public bool $hasSearched = false;

    /** @var array{psn_id: string, remaining_label: string}|null */
    public ?array $result = null;

    public string $orderPsnId = '';

    public string $selectedPlan = '30d';

    public string $playerNote = '';

    public ?int $activeOrderId = null;

    public function updatedPsnQuery(): void
    {
        if (trim($this->psnQuery) === '') {
            $this->hasSearched = false;
            $this->result = null;
        }
    }

    public function searchPsn(PesServerDataService $dataService): void
    {
        $validated = $this->validate([
            'psnQuery' => ['required', 'string', 'min:3', 'max:32', 'regex:/^[A-Za-z0-9_-]+$/'],
        ], [
            'psnQuery.required' => 'Masukkan nama akun ID PSN Anda terlebih dahulu.',
            'psnQuery.min' => 'ID PSN minimal 3 karakter.',
            'psnQuery.regex' => 'Format ID PSN hanya boleh huruf, angka, garis bawah (_), atau strip (-).',
        ]);

        $this->result = $dataService->lookupPublicPsnBilling($validated['psnQuery']);
        $this->hasSearched = true;
        $this->orderPsnId = $this->result['psn_id'] ?? trim($validated['psnQuery']);

        $latestOrder = BillingOrder::whereRaw('LOWER(psn_id) = ?', [mb_strtolower($this->orderPsnId)])
            ->latest()
            ->first();
        $this->activeOrderId = $latestOrder?->id;
    }

    public function submitOrder(): void
    {
        $config = BillingConfig::current();
        $plans = $config->plans();

        $validated = $this->validate([
            'orderPsnId' => ['required', 'string', 'min:3', 'max:32', 'regex:/^[A-Za-z0-9_-]+$/'],
            'selectedPlan' => ['required', 'string', 'in:7d,30d,90d'],
            'playerNote' => ['nullable', 'string', 'max:160'],
        ], [
            'orderPsnId.required' => 'ID PSN wajib diisi untuk mengajukan billing.',
            'orderPsnId.min' => 'ID PSN minimal 3 karakter.',
            'orderPsnId.regex' => 'ID PSN hanya boleh huruf, angka, garis bawah (_), atau strip (-).',
        ]);

        $plan = $plans[$validated['selectedPlan']];
        $orderCode = 'G442-'.strtoupper(Str::random(6));

        $order = BillingOrder::create([
            'order_code' => $orderCode,
            'psn_id' => trim($validated['orderPsnId']),
            'plan_code' => $plan['code'],
            'plan_label' => $plan['label'],
            'duration_days' => $plan['days'],
            'amount_idr' => $plan['price'],
            'status' => BillingOrder::STATUS_PENDING,
            'player_note' => trim((string) ($validated['playerNote'] ?? '')) ?: null,
        ]);

        $this->activeOrderId = $order->id;
        $this->playerNote = '';
    }

    public function resetSearch(): void
    {
        $this->resetValidation();
        $this->psnQuery = '';
        $this->hasSearched = false;
        $this->result = null;
    }

    public function render()
    {
        $config = BillingConfig::current();
        $plans = $config->plans();
        $selectedPrice = $plans[$this->selectedPlan]['price'] ?? $plans['30d']['price'];
        $hasQrisImage = $config->qris_image_path && Storage::disk('public')->exists($config->qris_image_path);
        $activeOrder = $this->activeOrderId ? BillingOrder::find($this->activeOrderId) : null;

        return view('livewire.public-billing-check', [
            'plans' => $plans,
            'selectedPrice' => $selectedPrice,
            'hasQrisImage' => $hasQrisImage,
            'paymentNote' => $config->payment_note,
            'activeOrder' => $activeOrder,
        ]);
    }
}
