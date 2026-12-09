<?php

namespace App\Livewire;

use App\Services\PesServerDataService;
use Livewire\Component;

class PublicServerStatus extends Component
{
    public bool $isLiveMode = false;

    public int $pollSeconds = 5;

    /** @var array<string, mixed> */
    public array $server = [];

    /** @var array<string, int> */
    public array $stats = [];

    /** @var array<int, array<string, mixed>> */
    public array $services = [];

    public string $healthState = 'online';

    public string $crowdLabel = 'Sepi / Lengang';

    public function mount(PesServerDataService $dataService): void
    {
        $this->syncFromService($dataService);
    }

    public function pollRefresh(PesServerDataService $dataService): void
    {
        $this->syncFromService($dataService);
    }

    protected function syncFromService(PesServerDataService $dataService): void
    {
        $this->isLiveMode = $dataService->isLiveMode();
        $this->pollSeconds = max(5, $dataService->pollIntervalSeconds());

        $snapshot = $dataService->getOverview('online');
        $this->server = $snapshot['server'];
        $this->stats = $snapshot['stats'];
        $this->services = $snapshot['services'];

        $totalServices = count($this->services);
        $onlineServices = collect($this->services)->where('online', true)->count();
        $hasDangerAlert = collect($snapshot['recentAlerts'] ?? [])->contains(
            fn (array $a): bool => ($a['level'] ?? '') === 'danger'
        );

        if (! ($this->server['is_online'] ?? false) || $onlineServices === 0) {
            $this->healthState = 'offline';
        } elseif ($onlineServices < $totalServices || $hasDangerAlert) {
            $this->healthState = 'degraded';
        } else {
            $this->healthState = 'online';
        }

        $connected = (int) ($this->stats['connected_ps3'] ?? 0);
        $this->crowdLabel = match (true) {
            ! ($this->server['is_online'] ?? false) => 'Tidak Aktif',
            $connected === 0 => 'Sepi / Lengang',
            $connected <= 4 => 'Normal / Lancar',
            $connected <= 12 => 'Mulai Ramai',
            default => 'Sangat Ramai',
        };
    }

    public function render()
    {
        return view('livewire.public-server-status');
    }
}
