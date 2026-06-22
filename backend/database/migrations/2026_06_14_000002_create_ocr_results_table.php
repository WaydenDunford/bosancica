<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        if (Schema::hasTable('ocr_results')) {
            return;
        }

        Schema::create('ocr_results', function (Blueprint $table): void {
            $table->id();
            $table->uuid('document_id');
            $table->longText('content')->nullable();
            $table->enum('status', ['pending', 'transcribing', 'completed', 'error'])->default('pending');
            $table->unsignedInteger('average_confidence')->nullable();
            $table->timestamps();

            $table->foreign('document_id')
                ->references('id')
                ->on('documents')
                ->cascadeOnDelete();

            $table->unique('document_id', 'uq_ocr_results_document');
        });
    }

    public function down(): void
    {
        Schema::dropIfExists('ocr_results');
    }
};
