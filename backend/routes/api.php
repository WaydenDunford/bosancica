<?php

use App\Http\Controllers\Api\WorkbenchController;
use Illuminate\Support\Facades\Route;

Route::get('/health', [WorkbenchController::class, 'health']);
Route::get('/documents', [WorkbenchController::class, 'index']);
Route::post('/documents/presets', [WorkbenchController::class, 'storePresets']);
Route::post('/documents/upload', [WorkbenchController::class, 'storeUpload']);
Route::post('/documents/{documentId}/transcribe', [WorkbenchController::class, 'transcribe']);
Route::patch('/documents/{documentId}/words/{wordId}', [WorkbenchController::class, 'updateWord']);
Route::post('/documents/{documentId}/accept-all', [WorkbenchController::class, 'acceptAll']);
Route::post('/documents/{documentId}/transliteration/save', [WorkbenchController::class, 'saveTransliteration']);
Route::get('/folders/{folderKey}/download', [WorkbenchController::class, 'downloadFolder']);
Route::delete('/documents/{documentId}', [WorkbenchController::class, 'destroy']);
Route::delete('/documents', [WorkbenchController::class, 'destroyAll']);
