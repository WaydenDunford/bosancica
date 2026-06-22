<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        if (Schema::hasTable('transliterations')) {
            return;
        }

        Schema::create('transliterations', function (Blueprint $table): void {
            $table->id();
            $table->uuid('document_id');
            $table->longText('content')->nullable();
            $table->enum('status', ['pending', 'transcribing', 'completed', 'error'])->default('pending');
            $table->string('model_key', 120)->default('osnovni-demo');
            $table->timestamp('saved_at')->nullable();
            $table->timestamps();

            $table->foreign('document_id')
                ->references('id')
                ->on('documents')
                ->cascadeOnDelete();

            $table->unique('document_id', 'uq_transliterations_document');
        });
    }

    public function down(): void
    {
        Schema::dropIfExists('transliterations');
    }
};
