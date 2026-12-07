<?php

namespace App\Livewire;

use App\Services\PesServerDataService;
use Flux\Flux;
use Livewire\Component;

class ErrorDiagnostics extends Component
{
    public string $previewScenario = 'incidents';

    public string $categoryFilter = 'all';

    public string $search = '';

    public bool $isLiveMode = false;

    public int $pollSeconds = 3;

    /** @var array<int, array<string, mixed>> */
    public array $incidents = [];

    /** @var array<int, array<string, string>> */
    public array $errorDictionary = [];

    public function mount(PesServerDataService $dataService): void
    {
        $this->errorDictionary = $dataService->getErrorDictionary();
        $this->syncFromService($dataService);
    }

    public function setScenario(string $scenario, PesServerDataService $dataService): void
    {
        $this->previewScenario = in_array($scenario, ['incidents', 'clean'], true) ? $scenario : 'incidents';
        $this->syncFromService($dataService);
    }

    public function setCategoryFilter(string $category): void
    {
        $this->categoryFilter = in_array($category, ['all', 'ps3_error', 'network_port', 'disconnect'], true)
            ? $category
            : 'all';
    }

    public function pollRefresh(PesServerDataService $dataService): void
    {
        $this->syncFromService($dataService);
    }

    public function refreshLogs(PesServerDataService $dataService): void
    {
        $this->syncFromService($dataService);

        Flux::toast(
            variant: 'success',
            text: 'Catatan diagnostik error_tracker.log berhasil diperbarui.'
        );
    }

    /**
     * @return array<int, array<string, mixed>>
     */
    public function getFilteredIncidentsProperty(): array
    {
        $q = mb_strtolower(trim($this->search));

        return array_values(array_filter($this->incidents, function (array $item) use ($q): bool {
            if ($this->categoryFilter !== 'all' && $item['group'] !== $this->categoryFilter) {
                return false;
            }

            if ($q === '') {
                return true;
            }

            return str_contains(mb_strtolower($item['title']), $q)
                || str_contains(mb_strtolower($item['code']), $q)
                || str_contains(mb_strtolower($item['client_ip']), $q)
                || str_contains(mb_strtolower($item['plain_cause']), $q);
        }));
    }

    protected function syncFromService(PesServerDataService $dataService): void
    {
        $this->isLiveMode = $dataService->isLiveMode();
        $this->pollSeconds = $dataService->pollIntervalSeconds();
        $this->incidents = $dataService->getDiagnostics($this->previewScenario);
    }

    public function render()
    {
        return view('livewire.error-diagnostics', [
            'filteredIncidents' => $this->filteredIncidents,
        ]);
    }
}
