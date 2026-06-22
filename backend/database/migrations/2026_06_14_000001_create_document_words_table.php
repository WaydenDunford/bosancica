<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        if (Schema::hasTable('document_words')) {
            return;
        }

        Schema::create('document_words', function (Blueprint $table): void {
            $table->id();
            $table->uuid('document_id');
            $table->unsignedInteger('position_index');
            $table->text('text_value');
            $table->text('original_text');
            $table->unsignedInteger('confidence')->default(100);
            $table->longText('alternatives_json');
            $table->boolean('accepted')->default(false);
            $table->timestamps();

            $table->foreign('document_id')
                ->references('id')
                ->on('documents')
                ->cascadeOnDelete();

            $table->unique(['document_id', 'position_index'], 'uq_document_words_position');
        });
    }

    public function down(): void
    {
        Schema::dropIfExists('document_words');
    }
};
