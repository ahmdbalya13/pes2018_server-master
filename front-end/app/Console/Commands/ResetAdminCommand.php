<?php

namespace App\Console\Commands;

use App\Models\User;
use Illuminate\Console\Command;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Hash;

class ResetAdminCommand extends Command
{
    /**
     * The name and signature of the console command.
     *
     * @var string
     */
    protected $signature = 'pes:reset-admin
                            {email=admin@g442.local : Email akun Super Admin}
                            {password=password : Password baru (minimal 8 karakter)}
                            {--name=Admin G442 : Nama tampilan akun}';

    /**
     * The console command description.
     *
     * @var string
     */
    protected $description = 'Membuat atau mereset akun Super Admin dashboard beserta membersihkan pembatas percobaan login';

    /**
     * Execute the console command.
     */
    public function handle(): int
    {
        $email = mb_strtolower(trim((string) $this->argument('email')));
        $plainPassword = (string) $this->argument('password');
        $name = trim((string) $this->option('name'));

        $user = User::updateOrCreate(
            ['email' => $email],
            [
                'name' => $name !== '' ? $name : 'Admin G442',
                'role' => User::ROLE_SUPER_ADMIN,
                'password' => Hash::make($plainPassword),
            ]
        );
        $user->forceFill(['email_verified_at' => now()])->save();

        // Bersihkan cache rate-limiter & sesi lama agar langsung bisa login
        Cache::flush();
        try {
            DB::table('sessions')->truncate();
        } catch (\Throwable) {
            // Abaikan jika tabel sessions belum dimigrasikan
        }

        $verified = Hash::check($plainPassword, (string) $user->fresh()?->password);

        $this->info('Akun Super Admin berhasil disiapkan!');
        $this->line("  Email    : {$user->email}");
        $this->line("  Peran    : {$user->roleLabel()}");
        $this->line("  Password : {$plainPassword}");
        $this->line('  Uji Hash : '.($verified ? 'COCOK (SIAP LOGIN)' : 'GAGAL'));

        return $verified ? self::SUCCESS : self::FAILURE;
    }
}
