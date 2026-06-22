<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        if (Schema::hasTable('documents')) {
            return;
        }

        Schema::create('documents', function (Blueprint $table): void {
            $table->uuid('id')->primary();
            $table->string('name');
            $table->longText('image_url');
            $table->enum('status', ['pending', 'transcribing', 'completed', 'error'])->default('pending');
            $table->string('language', 120)->default('Bosanski');
            $table->text('warning_text')->nullable();
            $table->enum('source_kind', ['upload', 'preset'])->default('upload');
            $table->text('stored_file_path')->nullable();
            $table->timestamps();
        });
    }

    public function down(): void
    {
        Schema::dropIfExists('documents');
    }
};
