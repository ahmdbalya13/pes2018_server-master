<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    /**
     * Run the migrations.
     */
    public function up(): void
    {
        Schema::table('users', function (Blueprint $table) {
            $table->string('role', 32)->default('admin')->index()->after('email');
        });

        // Pastikan akun utama awal yang sudah ada otomatis berstatus Super Admin
        DB::table('users')
            ->where('email', 'operator@g442.local')
            ->update(['role' => 'super_admin']);

        $hasSuperAdmin = DB::table('users')->where('role', 'super_admin')->exists();
        if (! $hasSuperAdmin) {
            $firstUserId = DB::table('users')->orderBy('id')->value('id');
            if ($firstUserId !== null) {
                DB::table('users')->where('id', $firstUserId)->update(['role' => 'super_admin']);
            }
        }
    }

    /**
     * Reverse the migrations.
     */
    public function down(): void
    {
        Schema::table('users', function (Blueprint $table) {
            $table->dropIndex(['role']);
            $table->dropColumn('role');
        });
    }
};
