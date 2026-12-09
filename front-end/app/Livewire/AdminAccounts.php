<?php

namespace App\Livewire;

use App\Models\User;
use Flux\Flux;
use Illuminate\Support\Facades\Hash;
use Illuminate\Validation\Rule;
use Illuminate\Validation\Rules\Password;
use Livewire\Component;

class AdminAccounts extends Component
{
    public string $search = '';

    public bool $showCreateModal = false;

    public string $formName = '';

    public string $formEmail = '';

    public string $formRole = User::ROLE_ADMIN;

    public string $formPassword = '';

    public string $formPasswordConfirmation = '';

    public bool $showResetModal = false;

    public ?int $resetUserId = null;

    public string $resetUserName = '';

    public string $resetPassword = '';

    public string $resetPasswordConfirmation = '';

    public bool $showDeleteModal = false;

    public ?int $deleteUserId = null;

    public string $deleteUserName = '';

    public function mount(): void
    {
        abort_unless(auth()->user()?->isSuperAdmin(), 403);
    }

    protected function authorizeSuperAdmin(): void
    {
        abort_unless(auth()->user()?->isSuperAdmin(), 403);
    }

    public function openCreateModal(): void
    {
        $this->authorizeSuperAdmin();
        $this->resetValidation();
        $this->formName = '';
        $this->formEmail = '';
        $this->formRole = User::ROLE_ADMIN;
        $this->formPassword = '';
        $this->formPasswordConfirmation = '';
        $this->showCreateModal = true;
    }

    public function closeCreateModal(): void
    {
        $this->showCreateModal = false;
    }

    public function createAccount(): void
    {
        $this->authorizeSuperAdmin();
        $this->formEmail = mb_strtolower(trim($this->formEmail));

        $validated = $this->validate([
            'formName' => ['required', 'string', 'min:2', 'max:80'],
            'formEmail' => ['required', 'string', 'email', 'max:120', Rule::unique(User::class, 'email')],
            'formRole' => ['required', 'string', Rule::in([User::ROLE_ADMIN, User::ROLE_SUPER_ADMIN])],
            'formPassword' => ['required', 'string', Password::min(8), 'same:formPasswordConfirmation'],
        ], [
            'formName.required' => 'Nama akun wajib diisi.',
            'formEmail.required' => 'Email login wajib diisi.',
            'formEmail.unique' => 'Email tersebut sudah terdaftar pada akun lain.',
            'formPassword.required' => 'Password awal wajib diisi.',
            'formPassword.min' => 'Password minimal 8 karakter.',
            'formPassword.same' => 'Konfirmasi password tidak cocok.',
        ]);

        $created = User::create([
            'name' => trim($validated['formName']),
            'email' => $validated['formEmail'],
            'role' => $validated['formRole'],
            'password' => Hash::make($validated['formPassword']),
        ]);
        $created->forceFill(['email_verified_at' => now()])->save();

        $this->showCreateModal = false;
        $this->reset(['formName', 'formEmail', 'formPassword', 'formPasswordConfirmation']);
        $this->formRole = User::ROLE_ADMIN;

        Flux::toast(
            variant: 'success',
            text: "Akun {$created->roleLabel()} '{$created->name}' berhasil dibuat dan siap digunakan login."
        );
    }

    public function openResetModal(int $userId): void
    {
        $this->authorizeSuperAdmin();
        $this->resetValidation();

        $target = User::findOrFail($userId);
        $this->resetUserId = $target->id;
        $this->resetUserName = $target->name;
        $this->resetPassword = '';
        $this->resetPasswordConfirmation = '';
        $this->showResetModal = true;
    }

    public function closeResetModal(): void
    {
        $this->showResetModal = false;
        $this->resetUserId = null;
        $this->resetUserName = '';
        $this->resetPassword = '';
        $this->resetPasswordConfirmation = '';
    }

    public function updateAccountPassword(): void
    {
        $this->authorizeSuperAdmin();

        if (! $this->resetUserId) {
            return;
        }

        $validated = $this->validate([
            'resetPassword' => ['required', 'string', Password::min(8), 'same:resetPasswordConfirmation'],
        ], [
            'resetPassword.required' => 'Password baru wajib diisi.',
            'resetPassword.min' => 'Password baru minimal 8 karakter.',
            'resetPassword.same' => 'Konfirmasi password baru tidak cocok.',
        ]);

        $target = User::findOrFail($this->resetUserId);
        $target->update([
            'password' => Hash::make($validated['resetPassword']),
        ]);

        $name = $target->name;
        $this->closeResetModal();

        Flux::toast(variant: 'success', text: "Password untuk akun '{$name}' berhasil diperbarui.");
    }

    public function toggleAccountRole(int $userId): void
    {
        $this->authorizeSuperAdmin();

        if ($userId === auth()->id()) {
            Flux::toast(variant: 'danger', text: 'Anda tidak dapat menurunkan peran akun Super Admin yang sedang Anda gunakan.');

            return;
        }

        $target = User::findOrFail($userId);
        $newRole = $target->isSuperAdmin() ? User::ROLE_ADMIN : User::ROLE_SUPER_ADMIN;
        $target->update(['role' => $newRole]);

        Flux::toast(
            variant: 'success',
            text: "Peran akun '{$target->name}' diubah menjadi {$target->fresh()->roleLabel()}."
        );
    }

    public function confirmDeleteAccount(int $userId): void
    {
        $this->authorizeSuperAdmin();

        if ($userId === auth()->id()) {
            Flux::toast(variant: 'danger', text: 'Anda tidak dapat menghapus akun Anda sendiri yang sedang aktif.');

            return;
        }

        $target = User::findOrFail($userId);
        $this->deleteUserId = $target->id;
        $this->deleteUserName = $target->name;
        $this->showDeleteModal = true;
    }

    public function closeDeleteModal(): void
    {
        $this->showDeleteModal = false;
        $this->deleteUserId = null;
        $this->deleteUserName = '';
    }

    public function deleteAccount(): void
    {
        $this->authorizeSuperAdmin();

        if (! $this->deleteUserId || $this->deleteUserId === auth()->id()) {
            $this->closeDeleteModal();

            return;
        }

        $target = User::findOrFail($this->deleteUserId);
        $name = $target->name;
        $target->delete();

        $this->closeDeleteModal();

        Flux::toast(variant: 'warning', text: "Akun '{$name}' telah dihapus dari sistem.");
    }

    public function render()
    {
        $query = User::query()->orderByRaw("CASE WHEN role = 'super_admin' THEN 0 ELSE 1 END")->orderBy('name');

        $q = mb_strtolower(trim($this->search));
        if ($q !== '') {
            $query->where(function ($sub) use ($q) {
                $sub->whereRaw('LOWER(name) LIKE ?', ["%{$q}%"])
                    ->orWhereRaw('LOWER(email) LIKE ?', ["%{$q}%"]);
            });
        }

        $accounts = $query->get();

        return view('livewire.admin-accounts', [
            'accounts' => $accounts,
            'superAdminCount' => User::where('role', User::ROLE_SUPER_ADMIN)->count(),
            'adminCount' => User::where('role', User::ROLE_ADMIN)->count(),
        ]);
    }
}
