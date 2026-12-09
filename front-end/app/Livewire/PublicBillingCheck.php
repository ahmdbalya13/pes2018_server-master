<?php

namespace App\Livewire;

use App\Services\PesServerDataService;
use Livewire\Component;

class PublicBillingCheck extends Component
{
    public string $psnQuery = '';

    public bool $hasSearched = false;

    /** @var array{psn_id: string, remaining_label: string}|null */
    public ?array $result = null;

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
        return view('livewire.public-billing-check');
    }
}
