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

    public bool $showPowerModal = false;

    public string $pendingPowerAction = 'stop';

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

    public function startServer(PesServerDataService $dataService): void
    {
        $result = $dataService->controlServerPower('start');

        if (! $this->isLiveMode && $result['ok']) {
            $this->previewMode = 'online';
        }

        $this->syncFromService($dataService);

        Flux::toast(
            variant: $result['ok'] ? 'success' : 'danger',
            text: $result['message']
        );
    }

    public function confirmPowerAction(string $action): void
    {
        if (! auth()->user()?->isSuperAdmin()) {
            Flux::toast(
                variant: 'danger',
                text: 'Akses dibatasi: Hanya Super Admin yang dapat mematikan atau me-restart server.'
            );

            return;
        }

        if (! in_array($action, ['stop', 'restart'], true)) {
            return;
        }

        $this->pendingPowerAction = $action;
        $this->showPowerModal = true;
    }

    public function closePowerModal(): void
    {
        $this->showPowerModal = false;
    }

    public function executeConfirmedPowerAction(PesServerDataService $dataService): void
    {
        if (! auth()->user()?->isSuperAdmin()) {
            $this->showPowerModal = false;
            Flux::toast(
                variant: 'danger',
                text: 'Akses dibatasi: Hanya Super Admin yang dapat mematikan atau me-restart server.'
            );

            return;
        }

        $action = $this->pendingPowerAction;
        $this->showPowerModal = false;

        $result = $dataService->controlServerPower($action);

        if (! $this->isLiveMode && $result['ok']) {
            $this->previewMode = $result['target_state'] === 'offline' ? 'offline' : 'online';
        }

        $this->syncFromService($dataService);

        Flux::toast(
            variant: $result['ok'] ? ($action === 'stop' ? 'warning' : 'success') : 'danger',
            text: $result['message']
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
