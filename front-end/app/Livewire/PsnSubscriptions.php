<?php

namespace App\Livewire;

use App\Services\PesServerDataService;
use Flux\Flux;
use Livewire\Component;

class PsnSubscriptions extends Component
{
    public string $search = '';

    public string $statusFilter = 'all';

    public bool $isLiveMode = false;

    public int $pollSeconds = 3;

    public bool $isServerOnline = true;

    public bool $showSettingsPanel = false;

    public bool $billingEnabled = true;

    public bool $autoTrialEnabled = true;

    public int $trialHours = 12;

    public string $adminContact = '';

    public bool $showGrantModal = false;

    public bool $isEditingExisting = false;

    public string $formPsnId = '';

    public string $formPlanPreset = '30d';

    public string $formNotes = '';

    /** @var array<string, int> */
    public array $summary = [
        'total' => 0,
        'active' => 0,
        'trial' => 0,
        'expired' => 0,
        'blocked' => 0,
    ];

    /** @var array<int, array<string, mixed>> */
    public array $subscriptions = [];

    public function mount(PesServerDataService $dataService): void
    {
        $this->syncFromService($dataService, syncSettingsForm: true);
    }

    public function pollRefresh(PesServerDataService $dataService): void
    {
        $this->syncFromService($dataService, syncSettingsForm: false);
    }

    public function refreshList(PesServerDataService $dataService): void
    {
        $this->syncFromService($dataService, syncSettingsForm: true);

        Flux::toast(variant: 'success', text: 'Daftar langganan & trial ID PSN berhasil diperbarui.');
    }

    public function setStatusFilter(string $filter): void
    {
        $this->statusFilter = in_array($filter, ['all', 'active', 'trial', 'expired', 'blocked'], true)
            ? $filter
            : 'all';
    }

    public function isSuperAdminUser(): bool
    {
        return (bool) auth()->user()?->isSuperAdmin();
    }

    protected function isPsnCurrentlyBlocked(string $psnId): bool
    {
        $existing = collect($this->subscriptions)->first(
            fn (array $item): bool => strtolower((string) ($item['psn_id'] ?? '')) === strtolower(trim($psnId))
        );

        return is_array($existing) && ($existing['effective_status'] ?? '') === 'blocked';
    }

    public function toggleSettingsPanel(): void
    {
        if (! $this->isSuperAdminUser()) {
            Flux::toast(variant: 'danger', text: 'Akses dibatasi: Hanya Super Admin yang dapat mengubah pengaturan global billing.');

            return;
        }

        $this->showSettingsPanel = ! $this->showSettingsPanel;
    }

    public function saveSettings(PesServerDataService $dataService): void
    {
        if (! $this->isSuperAdminUser()) {
            Flux::toast(variant: 'danger', text: 'Akses dibatasi: Hanya Super Admin yang dapat mengubah pengaturan global billing.');

            return;
        }

        $validated = $this->validate([
            'billingEnabled' => ['boolean'],
            'autoTrialEnabled' => ['boolean'],
            'trialHours' => ['required', 'integer', 'min:1', 'max:720'],
            'adminContact' => ['required', 'string', 'min:5', 'max:220'],
        ]);

        $res = $dataService->manageSubscription([
            'action' => 'update_settings',
            'billing_enabled' => $validated['billingEnabled'],
            'auto_trial_enabled' => $validated['autoTrialEnabled'],
            'trial_hours' => $validated['trialHours'],
            'admin_contact' => $validated['adminContact'],
        ]);

        if (! $res['ok']) {
            Flux::toast(variant: 'danger', text: $res['message']);

            return;
        }

        if ($this->isLiveMode) {
            $this->syncFromService($dataService, syncSettingsForm: true);
        }

        Flux::toast(variant: 'success', text: $res['message']);
    }

    public function openCreateModal(): void
    {
        $this->resetValidation();
        $this->isEditingExisting = false;
        $this->formPsnId = '';
        $this->formPlanPreset = '30d';
        $this->formNotes = '';
        $this->showGrantModal = true;
    }

    public function openManageModal(string $psnId): void
    {
        if ($this->isPsnCurrentlyBlocked($psnId) && ! $this->isSuperAdminUser()) {
            Flux::toast(
                variant: 'danger',
                text: 'Akses dibatasi: Akun PSN yang diblokir hanya dapat dibuka kembali oleh Super Admin.'
            );

            return;
        }

        $this->resetValidation();
        $found = collect($this->subscriptions)->firstWhere('psn_id', $psnId);
        $this->isEditingExisting = true;
        $this->formPsnId = $psnId;
        $this->formPlanPreset = '30d';
        $this->formNotes = (string) ($found['notes'] ?? '');
        $this->showGrantModal = true;
    }

    public function closeGrantModal(): void
    {
        $this->showGrantModal = false;
    }

    public function submitGrantModal(PesServerDataService $dataService): void
    {
        $allowedPresets = $this->isSuperAdminUser()
            ? 'in:trial12h,7d,30d,90d,vip'
            : 'in:trial12h,7d,30d,90d';

        $validated = $this->validate([
            'formPsnId' => ['required', 'string', 'min:3', 'max:32', 'regex:/^[A-Za-z0-9_-]+$/'],
            'formPlanPreset' => ['required', 'string', $allowedPresets],
            'formNotes' => ['nullable', 'string', 'max:120'],
        ], [
            'formPsnId.required' => 'ID PSN wajib diisi.',
            'formPsnId.regex' => 'ID PSN hanya boleh huruf, angka, garis bawah (_), atau strip (-).',
        ]);

        if ($this->isPsnCurrentlyBlocked($validated['formPsnId']) && ! $this->isSuperAdminUser()) {
            Flux::toast(
                variant: 'danger',
                text: 'Akses dibatasi: Akun PSN yang diblokir hanya dapat dibuka kembali oleh Super Admin.'
            );

            return;
        }

        $presetPayload = match ($validated['formPlanPreset']) {
            'trial12h' => ['duration_days' => 0, 'duration_hours' => $this->trialHours, 'unlimited' => false, 'plan_label' => "Trial {$this->trialHours} Jam"],
            '7d' => ['duration_days' => 7, 'duration_hours' => 0, 'unlimited' => false, 'plan_label' => 'Langganan 7 Hari'],
            '30d' => ['duration_days' => 30, 'duration_hours' => 0, 'unlimited' => false, 'plan_label' => 'Langganan 30 Hari'],
            '90d' => ['duration_days' => 90, 'duration_hours' => 0, 'unlimited' => false, 'plan_label' => 'Langganan 90 Hari'],
            'vip' => ['duration_days' => 0, 'duration_hours' => 0, 'unlimited' => true, 'plan_label' => 'VIP Tanpa Batas'],
        };

        $res = $dataService->manageSubscription(array_merge([
            'action' => 'grant',
            'psn_id' => $validated['formPsnId'],
            'notes' => (string) ($validated['formNotes'] ?? ''),
        ], $presetPayload));

        if (! $res['ok']) {
            Flux::toast(variant: 'danger', text: $res['message']);

            return;
        }

        if ($this->isLiveMode) {
            $this->syncFromService($dataService, syncSettingsForm: false);
        } else {
            $this->applyMockGrant(
                $validated['formPsnId'],
                $presetPayload['plan_label'],
                $validated['formPlanPreset'],
                (string) ($validated['formNotes'] ?? '')
            );
        }

        $this->showGrantModal = false;
        Flux::toast(variant: 'success', text: $res['message']);
    }

    public function quickExtend30Days(string $psnId, PesServerDataService $dataService): void
    {
        if ($this->isPsnCurrentlyBlocked($psnId) && ! $this->isSuperAdminUser()) {
            Flux::toast(
                variant: 'danger',
                text: 'Akses dibatasi: Akun PSN yang diblokir hanya dapat dibuka kembali oleh Super Admin.'
            );

            return;
        }

        $res = $dataService->manageSubscription([
            'action' => 'grant',
            'psn_id' => $psnId,
            'duration_days' => 30,
            'plan_label' => 'Langganan 30 Hari',
        ]);

        if (! $res['ok']) {
            Flux::toast(variant: 'danger', text: $res['message']);

            return;
        }

        if ($this->isLiveMode) {
            $this->syncFromService($dataService, syncSettingsForm: false);
        } else {
            $this->applyMockGrant($psnId, 'Langganan 30 Hari', '30d', null);
        }

        Flux::toast(variant: 'success', text: $res['message']);
    }

    public function blockAndKick(string $psnId, PesServerDataService $dataService): void
    {
        if (! $this->isSuperAdminUser()) {
            Flux::toast(
                variant: 'danger',
                text: 'Akses dibatasi: Admin tidak dapat memblokir akun PSN. Hubungi Super Admin.'
            );

            return;
        }
        $res = $dataService->manageSubscription([
            'action' => 'block',
            'psn_id' => $psnId,
        ]);

        if (! $res['ok']) {
            Flux::toast(variant: 'danger', text: $res['message']);

            return;
        }

        if ($this->isLiveMode) {
            $this->syncFromService($dataService, syncSettingsForm: false);
        } else {
            foreach ($this->subscriptions as $idx => $item) {
                if (strtolower($item['psn_id']) === strtolower($psnId)) {
                    $this->subscriptions[$idx]['effective_status'] = 'blocked';
                    $this->subscriptions[$idx]['plan_label'] = 'Diblokir / Blacklist';
                    $this->subscriptions[$idx]['remaining_label'] = 'Diblokir Admin';
                    $this->subscriptions[$idx]['is_online_now'] = false;
                }
            }
            $this->recomputeMockSummary();
        }

        Flux::toast(variant: 'warning', text: $res['message']);
    }

    /**
     * @return array<int, array<string, mixed>>
     */
    public function getFilteredSubscriptionsProperty(): array
    {
        $q = mb_strtolower(trim($this->search));

        return array_values(array_filter($this->subscriptions, function (array $item) use ($q): bool {
            if ($this->statusFilter !== 'all' && $item['effective_status'] !== $this->statusFilter) {
                return false;
            }

            if ($q === '') {
                return true;
            }

            return str_contains(mb_strtolower($item['psn_id']), $q)
                || str_contains(mb_strtolower($item['last_ip']), $q)
                || str_contains(mb_strtolower($item['notes']), $q)
                || str_contains(mb_strtolower($item['plan_label']), $q);
        }));
    }

    protected function syncFromService(PesServerDataService $dataService, bool $syncSettingsForm = false): void
    {
        $this->isLiveMode = $dataService->isLiveMode();
        $this->pollSeconds = $dataService->pollIntervalSeconds();

        $snapshot = $dataService->getSubscriptionsData();
        $this->isServerOnline = $snapshot['isServerOnline'];
        $this->summary = $snapshot['summary'];
        $this->subscriptions = $snapshot['subscriptions'];

        if ($syncSettingsForm) {
            $cfg = $snapshot['settings'];
            $this->billingEnabled = (bool) ($cfg['billing_enabled'] ?? true);
            $this->autoTrialEnabled = (bool) ($cfg['auto_trial_enabled'] ?? true);
            $this->trialHours = (int) ($cfg['trial_hours'] ?? 12);
            $this->adminContact = (string) ($cfg['admin_contact'] ?? '');
        }
    }

    protected function applyMockGrant(string $psnId, string $planLabel, string $preset, ?string $notes): void
    {
        $effStatus = $preset === 'trial12h' ? 'trial' : 'active';
        $remLabel = match ($preset) {
            'trial12h' => "Sisa {$this->trialHours} jam 0 mnt",
            '7d' => 'Sisa 7 hari 0 jam',
            '30d' => 'Sisa 30 hari 0 jam',
            '90d' => 'Sisa 90 hari 0 jam',
            'vip' => 'Tanpa Batas (VIP)',
            default => 'Sisa 30 hari',
        };

        $updated = false;
        foreach ($this->subscriptions as $idx => $item) {
            if (strtolower($item['psn_id']) === strtolower($psnId)) {
                $this->subscriptions[$idx]['effective_status'] = $effStatus;
                $this->subscriptions[$idx]['plan_label'] = $planLabel;
                $this->subscriptions[$idx]['remaining_label'] = $remLabel;
                if ($notes !== null) {
                    $this->subscriptions[$idx]['notes'] = $notes;
                }
                $updated = true;
                break;
            }
        }

        if (! $updated) {
            array_unshift($this->subscriptions, [
                'psn_id' => $psnId,
                'effective_status' => $effStatus,
                'plan_label' => $planLabel,
                'remaining_label' => $remLabel,
                'last_ip' => '-',
                'first_seen_at' => 'Baru saja',
                'expires_at_formatted' => $preset === 'vip' ? 'Tanpa Batas (VIP)' : 'Aktif',
                'notes' => (string) ($notes ?? ''),
                'is_online_now' => false,
            ]);
        }

        $this->recomputeMockSummary();
    }

    protected function recomputeMockSummary(): void
    {
        $col = collect($this->subscriptions);
        $this->summary = [
            'total' => $col->count(),
            'active' => $col->where('effective_status', 'active')->count(),
            'trial' => $col->where('effective_status', 'trial')->count(),
            'expired' => $col->where('effective_status', 'expired')->count(),
            'blocked' => $col->where('effective_status', 'blocked')->count(),
        ];
    }

    public function render()
    {
        return view('livewire.psn-subscriptions', [
            'filteredSubscriptions' => $this->filteredSubscriptions,
        ]);
    }
}
