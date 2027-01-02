<?php

namespace App\Livewire;

use App\Services\PesServerDataService;
use Carbon\Carbon;
use Livewire\Component;

class PublicPlayerStats extends Component
{
    public string $activeTab = 'divisions';

    public string $searchQuery = '';

    public int $pollSeconds = 10;

    public bool $isServerOnline = true;

    public string $dataSource = 'live';

    public string $lastUpdated = '-';

    /** @var array<string, mixed> */
    public array $totals = [];

    /** @var array<int, array<string, mixed>> */
    public array $divisionsLeaderboard = [];

    /** @var array<string, array<int, array<string, mixed>>> */
    public array $competitions = ['complg' => [], 'compev' => []];

    /** @var array<int, array<string, mixed>> */
    public array $teamplayLeaderboard = [];

    /** @var array<int, array<string, mixed>> */
    public array $recentMatches = [];

    /** @var array<string, mixed>|null */
    public ?array $playerDetail = null;

    public function mount(PesServerDataService $dataService): void
    {
        $this->syncFromService($dataService);
    }

    public function pollRefresh(PesServerDataService $dataService): void
    {
        $this->syncFromService($dataService);
    }

    public function setTab(string $tab): void
    {
        if (in_array($tab, ['divisions', 'competitions', 'teamplay', 'matches'], true)) {
            $this->activeTab = $tab;
        }
    }

    public function applySearch(PesServerDataService $dataService): void
    {
        $this->searchQuery = trim($this->searchQuery);
        $this->syncFromService($dataService);
    }

    public function clearSearch(PesServerDataService $dataService): void
    {
        $this->searchQuery = '';
        $this->syncFromService($dataService);
    }

    protected function syncFromService(PesServerDataService $dataService): void
    {
        $this->pollSeconds = max(10, $dataService->pollIntervalSeconds() * 2);
        $payload = $dataService->getPublicSummary($this->searchQuery, 20);

        $this->isServerOnline = (bool) ($payload['server_online'] ?? false);
        $this->dataSource = (string) ($payload['source'] ?? 'live');
        $this->totals = is_array($payload['totals'] ?? null) ? $payload['totals'] : [];
        $this->divisionsLeaderboard = is_array($payload['divisions_leaderboard'] ?? null) ? $payload['divisions_leaderboard'] : [];
        $this->competitions = is_array($payload['competitions'] ?? null)
            ? $payload['competitions']
            : ['complg' => [], 'compev' => []];
        $this->teamplayLeaderboard = is_array($payload['teamplay_leaderboard'] ?? null) ? $payload['teamplay_leaderboard'] : [];
        $this->recentMatches = is_array($payload['recent_matches'] ?? null) ? $payload['recent_matches'] : [];
        $this->playerDetail = is_array($payload['player_detail'] ?? null) ? $payload['player_detail'] : null;

        try {
            $this->lastUpdated = ! empty($payload['generated_at'])
                ? Carbon::parse((string) $payload['generated_at'])->format('H:i:s')
                : Carbon::now()->format('H:i:s');
        } catch (\Throwable) {
            $this->lastUpdated = Carbon::now()->format('H:i:s');
        }
    }

    public function render()
    {
        return view('livewire.public-player-stats');
    }
}
