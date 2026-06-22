<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        if (! Schema::hasTable('transliterations')) {
            return;
        }

        Schema::table('transliterations', function (Blueprint $table): void {
            if (! Schema::hasColumn('transliterations', 'saved_at')) {
                $table->timestamp('saved_at')->nullable()->after('model_key');
            }
        });
    }

    public function down(): void
    {
        if (! Schema::hasTable('transliterations') || ! Schema::hasColumn('transliterations', 'saved_at')) {
            return;
        }

        Schema::table('transliterations', function (Blueprint $table): void {
            $table->dropColumn('saved_at');
        });
    }
};
