<?php

namespace App\Livewire;

use App\Services\PesServerDataService;
use Flux\Flux;
use Livewire\Component;

class PlayerProfiles extends Component
{
    public string $search = '';

    public string $formationFilter = 'all';

    public bool $showFormModal = false;

    public bool $isEditing = false;

    public string $formAccountName = '';

    public string $formDisplayName = '';

    public string $formPreferredTeam = '';

    public string $formFormation = '4-4-2';

    /** @var array<int, string> */
    public array $availableFormations = [
        '4-3-3',
        '4-4-2',
        '4-2-3-1',
        '4-1-2-1-2',
        '3-5-2',
        '5-3-2',
    ];

    /** @var array<int, array<string, string>> */
    public array $profiles = [];

    public function mount(PesServerDataService $dataService): void
    {
        $this->profiles = $dataService->getProfiles();
    }

    public function openCreateModal(): void
    {
        $this->resetValidation();
        $this->isEditing = false;
        $this->formAccountName = '';
        $this->formDisplayName = '';
        $this->formPreferredTeam = '';
        $this->formFormation = '4-3-3';
        $this->showFormModal = true;
    }

    public function openEditModal(string $accountName): void
    {
        $this->resetValidation();
        $found = collect($this->profiles)->firstWhere('account_name', $accountName);
        if (! $found) {
            return;
        }

        $this->isEditing = true;
        $this->formAccountName = $found['account_name'];
        $this->formDisplayName = $found['display_name'];
        $this->formPreferredTeam = $found['preferred_team'] === 'Belum dipilih' ? '' : $found['preferred_team'];
        $this->formFormation = $found['formation'];
        $this->showFormModal = true;
    }

    public function closeFormModal(): void
    {
        $this->showFormModal = false;
    }

    public function saveProfile(PesServerDataService $dataService): void
    {
        $validated = $this->validate([
            'formAccountName' => ['required', 'string', 'min:3', 'max:24', 'alpha_dash'],
            'formDisplayName' => ['required', 'string', 'min:2', 'max:32'],
            'formPreferredTeam' => ['nullable', 'string', 'max:48'],
            'formFormation' => ['required', 'string', 'in:'.implode(',', $this->availableFormations)],
        ], [
            'formAccountName.required' => 'ID Akun Rental wajib diisi.',
            'formAccountName.alpha_dash' => 'ID Akun hanya boleh berisi huruf, angka, garis bawah (_), atau strip (-).',
            'formDisplayName.required' => 'Nama tampilan pemain wajib diisi.',
        ]);

        $result = $dataService->saveProfile([
            'account_name' => $validated['formAccountName'],
            'display_name' => $validated['formDisplayName'],
            'preferred_team' => (string) ($validated['formPreferredTeam'] ?? ''),
            'formation' => $validated['formFormation'],
        ]);

        if (! $result['ok']) {
            Flux::toast(variant: 'danger', text: $result['message']);

            return;
        }

        $record = $result['record'];
        $updated = false;

        foreach ($this->profiles as $idx => $existing) {
            if ($existing['account_name'] === $record['account_name']) {
                $this->profiles[$idx] = $record;
                $updated = true;
                break;
            }
        }

        if (! $updated) {
            array_unshift($this->profiles, $record);
        }

        $this->showFormModal = false;

        Flux::toast(
            variant: 'success',
            text: $updated
                ? "Profil '{$record['display_name']}' berhasil diperbarui."
                : "Profil baru '{$record['display_name']}' berhasil ditambahkan."
        );
    }

    /**
     * @return array<int, array<string, string>>
     */
    public function getFilteredProfilesProperty(): array
    {
        $q = mb_strtolower(trim($this->search));

        return array_values(array_filter($this->profiles, function (array $profile) use ($q): bool {
            if ($this->formationFilter !== 'all' && $profile['formation'] !== $this->formationFilter) {
                return false;
            }

            if ($q === '') {
                return true;
            }

            return str_contains(mb_strtolower($profile['account_name']), $q)
                || str_contains(mb_strtolower($profile['display_name']), $q)
                || str_contains(mb_strtolower($profile['preferred_team']), $q);
        }));
    }

    public function render()
    {
        return view('livewire.player-profiles', [
            'filteredProfiles' => $this->filteredProfiles,
        ]);
    }
}
