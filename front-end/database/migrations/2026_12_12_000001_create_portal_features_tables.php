<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        Schema::create('server_news', function (Blueprint $table) {
            $table->id();
            $table->string('tag', 24)->default('INFO');
            $table->string('content', 280);
            $table->boolean('is_active')->default(true);
            $table->foreignId('created_by')->nullable()->constrained('users')->nullOnDelete();
            $table->timestamps();
        });

        Schema::create('billing_configs', function (Blueprint $table) {
            $table->id();
            $table->unsignedInteger('price_7d')->default(10000);
            $table->unsignedInteger('price_30d')->default(30000);
            $table->unsignedInteger('price_90d')->default(80000);
            $table->string('qris_image_path')->nullable();
            $table->string('payment_note', 240)->default('Scan QRIS sesuai nominal tagihan, lalu tunggu verifikasi & approval admin.');
            $table->timestamps();
        });

        Schema::create('billing_orders', function (Blueprint $table) {
            $table->id();
            $table->string('order_code', 24)->unique();
            $table->string('psn_id', 32)->index();
            $table->string('plan_code', 16);
            $table->string('plan_label', 64);
            $table->unsignedInteger('duration_days');
            $table->unsignedInteger('amount_idr');
            $table->string('status', 20)->default('pending')->index();
            $table->string('player_note', 160)->nullable();
            $table->string('admin_note', 160)->nullable();
            $table->foreignId('reviewed_by')->nullable()->constrained('users')->nullOnDelete();
            $table->timestamp('reviewed_at')->nullable();
            $table->timestamps();
        });
    }

    public function down(): void
    {
        Schema::dropIfExists('billing_orders');
        Schema::dropIfExists('billing_configs');
        Schema::dropIfExists('server_news');
    }
};
