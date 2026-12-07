<?php

namespace App\Livewire;

use App\Services\PesServerDataService;
use Flux\Flux;
use Livewire\Component;

class ServerOverview extends Component
{
    public string $previewMode = 'online';

    public bool $isLiveMode = false;

    public int $pollSeconds = 3;

    /** @var array<string, mixed> */
    public array $server = [];

    /** @var array<string, int> */
    public array $stats = [];

    /** @var array<int, array<string, mixed>> */
    public array $services = [];

    /** @var array<int, array<string, mixed>> */
    public array $activeRooms = [];

    /** @var array<int, array<string, mixed>> */
    public array $recentAlerts = [];

    public function mount(PesServerDataService $dataService): void
    {
        $this->syncFromService($dataService);
    }

    public function setPreviewMode(string $mode, PesServerDataService $dataService): void
    {
        $this->previewMode = in_array($mode, ['online', 'offline'], true) ? $mode : 'online';
        $this->syncFromService($dataService);
    }

    public function pollRefresh(PesServerDataService $dataService): void
    {
        $this->syncFromService($dataService);
    }

    public function refreshStatus(PesServerDataService $dataService): void
    {
        $this->syncFromService($dataService);

        Flux::toast(
            variant: $this->server['is_online'] ? 'success' : 'warning',
            text: $this->server['is_online']
                ? 'Status server diperbarui — seluruh layanan berjalan normal.'
                : 'Server PES 2018 masih belum terjangkau (Offline).'
        );
    }

    protected function syncFromService(PesServerDataService $dataService): void
    {
        $this->isLiveMode = $dataService->isLiveMode();
        $this->pollSeconds = $dataService->pollIntervalSeconds();

        $snapshot = $dataService->getOverview($this->previewMode);
        $this->server = $snapshot['server'];
        $this->stats = $snapshot['stats'];
        $this->services = $snapshot['services'];
        $this->activeRooms = $snapshot['activeRooms'];
        $this->recentAlerts = $snapshot['recentAlerts'];
    }

    public function render()
    {
        return view('livewire.server-overview');
    }
}
