<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        if (! Schema::hasColumn('billing_orders', 'payment_proof_path')) {
            Schema::table('billing_orders', function (Blueprint $table) {
                $table->string('payment_proof_path')->nullable()->after('player_note');
            });
        }
    }

    public function down(): void
    {
        if (Schema::hasColumn('billing_orders', 'payment_proof_path')) {
            Schema::table('billing_orders', function (Blueprint $table) {
                $table->dropColumn('payment_proof_path');
            });
        }
    }
};
