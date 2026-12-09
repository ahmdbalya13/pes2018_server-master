<?php

namespace App\Livewire;

use App\Services\PesServerDataService;
use Flux\Flux;
use Livewire\Component;

class LobbiesMonitor extends Component
{
    public string $previewScenario = 'active';

    public string $roomFilter = 'all';

    public bool $isLiveMode = false;

    public int $pollSeconds = 3;

    /** @var array<int, array<string, mixed>> */
    public array $consoles = [];

    /** @var array<int, array<string, mixed>> */
    public array $rooms = [];

    /** @var array<int, array<string, mixed>> */
    public array $quickMatchQueue = [];

    public function mount(PesServerDataService $dataService): void
    {
        $this->syncFromService($dataService);
    }

    public function setScenario(string $scenario, PesServerDataService $dataService): void
    {
        $this->previewScenario = in_array($scenario, ['active', 'empty'], true) ? $scenario : 'active';
        $this->syncFromService($dataService);
    }

    public function setRoomFilter(string $filter): void
    {
        $this->roomFilter = in_array($filter, ['all', 'playing', 'waiting'], true) ? $filter : 'all';
    }

    public function pollRefresh(PesServerDataService $dataService): void
    {
        $this->syncFromService($dataService);
    }

    public function refreshLobbies(PesServerDataService $dataService): void
    {
        $this->syncFromService($dataService);

        Flux::toast(
            variant: 'success',
            text: 'Daftar konsol PS3 dan Room Lobi berhasil diperbarui.'
        );
    }

    /**
     * @return array<int, array<string, mixed>>
     */
    public function getFilteredRoomsProperty(): array
    {
        if ($this->roomFilter === 'all') {
            return $this->rooms;
        }

        return array_values(array_filter(
            $this->rooms,
            fn (array $room): bool => $room['status'] === $this->roomFilter
        ));
    }

    protected function syncFromService(PesServerDataService $dataService): void
    {
        $this->isLiveMode = $dataService->isLiveMode();
        $this->pollSeconds = $dataService->pollIntervalSeconds();

        $snapshot = $dataService->getConsolesAndRooms($this->previewScenario);
        $this->consoles = $snapshot['consoles'];
        $this->rooms = $snapshot['rooms'];
        $this->quickMatchQueue = $snapshot['quickMatchQueue'];
    }

    public function render()
    {
        return view('livewire.lobbies-monitor', [
            'filteredRooms' => $this->filteredRooms,
        ]);
    }
}
