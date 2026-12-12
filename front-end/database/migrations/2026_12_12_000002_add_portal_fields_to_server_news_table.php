<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        Schema::table('server_news', function (Blueprint $table) {
            $table->string('title', 160)->nullable()->after('tag');
            $table->text('description')->nullable()->after('content');
            $table->string('image_path')->nullable()->after('description');
        });
    }

    public function down(): void
    {
        Schema::table('server_news', function (Blueprint $table) {
            $table->dropColumn(['title', 'description', 'image_path']);
        });
    }
};
