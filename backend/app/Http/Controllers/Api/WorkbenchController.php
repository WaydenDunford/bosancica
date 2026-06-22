<?php

namespace App\Http\Controllers\Api;

use App\Http\Controllers\Controller;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;
use Illuminate\Support\Collection;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Storage;
use Illuminate\Support\Str;
use Symfony\Component\HttpFoundation\BinaryFileResponse;
use Throwable;
use ZipArchive;

class WorkbenchController extends Controller
{
    private const IMAGE_EXTENSIONS = ['jpg', 'jpeg', 'png', 'tif', 'tiff'];

    public function health(): JsonResponse
    {
        DB::connection()->getPdo();

        return response()->json([
            'status' => 'ok',
            'database' => 'connected',
            'dbName' => config('database.connections.mysql.database'),
            'totalDocuments' => DB::table('documents')->count(),
            'ocrMode' => 'mock',
            'storageReady' => true,
        ]);
    }

    public function index(): JsonResponse
    {
        return response()->json([
            'documents' => $this->listDocuments(),
        ]);
    }

    public function storePresets(Request $request): JsonResponse
    {
        $payload = $request->validate([
            'presets' => ['required', 'array', 'min:1'],
            'presets.*.name' => ['required', 'string', 'max:255'],
            'presets.*.description' => ['nullable', 'string'],
            'presets.*.imageUrl' => ['required', 'string'],
            'presets.*.language' => ['required', 'string', 'max:120'],
            'presets.*.words' => ['required', 'array'],
            'presets.*.words.*.text' => ['required', 'string'],
            'presets.*.words.*.originalText' => ['required', 'string'],
            'presets.*.words.*.confidence' => ['required', 'integer', 'between:0,100'],
            'presets.*.words.*.alternatives' => ['nullable', 'array'],
        ]);

        $createdIds = [];

        DB::transaction(function () use ($payload, &$createdIds): void {
            foreach ($payload['presets'] as $preset) {
                $documentId = (string) Str::uuid();

                DB::table('documents')->insert([
                    'id' => $documentId,
                    'name' => $preset['name'],
                    'image_url' => $preset['imageUrl'],
                    'status' => 'completed',
                    'language' => $preset['language'],
                    'warning_text' => 'Ovo je unaprijed učitan primjer rada interfejsa i korekcije.',
                    'source_kind' => 'preset',
                    'stored_file_path' => null,
                    'created_at' => now(),
                    'updated_at' => now(),
                ]);

                $this->replaceDocumentWords($documentId, $preset['words']);
                $this->syncWorkspaceArtifacts($documentId, 'completed');
                $createdIds[] = $documentId;
            }
        });

        return response()->json([
            'documents' => $this->listDocuments($createdIds),
        ], 201);
    }

    public function storeUpload(Request $request): JsonResponse
    {
        $payload = $request->validate([
            'file' => ['required', 'file', 'max:51200', 'mimes:jpg,jpeg,png,tif,tiff,pdf'],
            'language' => ['nullable', 'string', 'max:120'],
        ], [
            'file.mimes' => 'Podržani su JPG, PNG, TIFF i PDF fajlovi.',
            'file.max' => 'Datoteka je prevelika. Maksimalna veličina je 50 MB.',
        ]);

        $file = $payload['file'];
        $documentId = (string) Str::uuid();
        $language = trim((string) ($payload['language'] ?? '')) ?: 'Bosanski';
        $displayName = trim((string) $file->getClientOriginalName()) ?: 'rukopis';
        $displayName = mb_strlen($displayName) > 255
            ? mb_substr($displayName, 0, 255)
            : $displayName;
        $extension = strtolower($file->getClientOriginalExtension());
        $storedFileName = now()->format('YmdHis').'-'.$documentId.'.'.$extension;
        $storedRelativePath = $file->storeAs('uploads/originals', $storedFileName, 'local');
        $previewRelativePath = 'uploads/previews/'.$documentId.'.png';

        if (in_array($extension, self::IMAGE_EXTENSIONS, true)) {
            $this->createImagePreview($storedRelativePath, $previewRelativePath, $displayName);
            $imageUrl = Storage::disk('public')->url($previewRelativePath);
        } else {
            $this->createPdfPreview($previewRelativePath, $displayName);
            $imageUrl = Storage::disk('public')->url($previewRelativePath);
        }

        DB::transaction(function () use (
            $documentId,
            $displayName,
            $imageUrl,
            $language,
            $storedRelativePath
        ): void {
            DB::table('documents')->insert([
                'id' => $documentId,
                'name' => $displayName,
                'image_url' => $imageUrl,
                'status' => 'pending',
                'language' => $language,
                'warning_text' => null,
                'source_kind' => 'upload',
                'stored_file_path' => $storedRelativePath,
                'created_at' => now(),
                'updated_at' => now(),
            ]);

            $this->upsertOcrResult($documentId, null, 'pending', null);
            $this->upsertTransliteration($documentId, null, 'pending');
        });

        return response()->json([
            'document' => $this->getDocument($documentId),
        ], 201);
    }

    public function transcribe(string $documentId): JsonResponse
    {
        $document = DB::table('documents')->where('id', $documentId)->first();

        if (! $document) {
            return response()->json(['error' => 'Dokument nije pronađen.'], 404);
        }

        if ($document->source_kind === 'preset') {
            $this->syncWorkspaceArtifacts($documentId, 'completed');

            return response()->json([
                'document' => $this->getDocument($documentId),
            ]);
        }

        try {
            DB::transaction(function () use ($documentId, $document): void {
                DB::table('documents')
                    ->where('id', $documentId)
                    ->update([
                        'status' => 'transcribing',
                        'warning_text' => null,
                        'updated_at' => now(),
                    ]);

                $this->upsertOcrResult($documentId, null, 'transcribing', null);
                $this->upsertTransliteration($documentId, null, 'transcribing');

                $words = $this->buildMockTranscription($document->name);
                $this->replaceDocumentWords($documentId, $words);
                $this->syncWorkspaceArtifacts($documentId, 'completed');

                $warning = Str::endsWith(Str::lower((string) $document->stored_file_path), '.pdf')
                    ? 'PDF je uspješno pohranjen. Trenutno se prikazuje naslovni pregled dokumenta, a prepoznavanje teksta radi kroz lokalni demo tok.'
                    : 'Trenutno se koristi lokalni demo tok za prepoznavanje. Kraken OCR još nije povezan sa web aplikacijom.';

                DB::table('documents')
                    ->where('id', $documentId)
                    ->update([
                        'status' => 'completed',
                        'warning_text' => $warning,
                        'updated_at' => now(),
                    ]);
            });
        } catch (Throwable $exception) {
            DB::table('documents')
                ->where('id', $documentId)
                ->update([
                    'status' => 'error',
                    'warning_text' => 'Obrada dokumenta nije uspjela.',
                    'updated_at' => now(),
                ]);

            $this->upsertOcrResult($documentId, null, 'error', null);
            $this->upsertTransliteration($documentId, null, 'error');

            return response()->json([
                'error' => 'Obrada dokumenta nije uspjela.',
                'details' => $exception->getMessage(),
            ], 500);
        }

        return response()->json([
            'document' => $this->getDocument($documentId),
        ]);
    }

    public function updateWord(Request $request, string $documentId, string $wordId): JsonResponse
    {
        $payload = $request->validate([
            'text' => ['required', 'string'],
            'accepted' => ['nullable', 'boolean'],
            'confidence' => ['nullable', 'integer', 'between:0,100'],
        ]);

        $updated = DB::table('document_words')
            ->where('id', $wordId)
            ->where('document_id', $documentId)
            ->update([
                'text_value' => trim($payload['text']),
                'accepted' => array_key_exists('accepted', $payload) ? (int) $payload['accepted'] : 1,
                'confidence' => $payload['confidence'] ?? 100,
                'updated_at' => now(),
            ]);

        if (! $updated) {
            return response()->json(['error' => 'Riječ nije pronađena.'], 404);
        }

        $this->syncWorkspaceArtifacts($documentId, 'completed');

        return response()->json([
            'document' => $this->getDocument($documentId),
        ]);
    }

    public function acceptAll(string $documentId): JsonResponse
    {
        $document = DB::table('documents')->where('id', $documentId)->first();

        if (! $document) {
            return response()->json(['error' => 'Dokument nije pronađen.'], 404);
        }

        DB::table('document_words')
            ->where('document_id', $documentId)
            ->update([
                'accepted' => 1,
                'confidence' => 100,
                'updated_at' => now(),
            ]);

        $this->syncWorkspaceArtifacts($documentId, 'completed');

        return response()->json([
            'document' => $this->getDocument($documentId),
        ]);
    }

    public function saveTransliteration(Request $request, string $documentId): JsonResponse
    {
        $payload = $request->validate([
            'modelKey' => ['nullable', 'string', 'max:120'],
        ]);

        $document = DB::table('documents')->where('id', $documentId)->first();

        if (! $document) {
            return response()->json(['error' => 'Dokument nije pronađen.'], 404);
        }

        $text = DB::table('document_words')
            ->where('document_id', $documentId)
            ->orderBy('position_index')
            ->pluck('text_value')
            ->implode(' ');

        if (trim($text) === '') {
            return response()->json(['error' => 'Nema sadržaja za spremanje.'], 422);
        }

        $this->upsertTransliteration(
            $documentId,
            $text,
            'completed',
            $payload['modelKey'] ?? null,
            true
        );

        return response()->json([
            'document' => $this->getDocument($documentId),
        ]);
    }

    public function downloadFolder(string $folderKey): BinaryFileResponse|JsonResponse
    {
        $allowedFolders = ['documents', 'results', 'edited'];

        if (! in_array($folderKey, $allowedFolders, true)) {
            return response()->json(['error' => 'Folder nije pronađen.'], 404);
        }

        $tempPath = tempnam(sys_get_temp_dir(), 'bosancica-folder-');

        if (! $tempPath) {
            return response()->json(['error' => 'Privremena ZIP datoteka nije mogla biti kreirana.'], 500);
        }

        @unlink($tempPath);
        $zipPath = $tempPath.'.zip';
        $zip = new ZipArchive();

        if ($zip->open($zipPath, ZipArchive::CREATE | ZipArchive::OVERWRITE) !== true) {
            return response()->json(['error' => 'ZIP datoteka nije mogla biti pripremljena.'], 500);
        }

        $fileCount = match ($folderKey) {
            'documents' => $this->addDocumentFilesToZip($zip),
            'results' => $this->addOcrResultsToZip($zip),
            'edited' => $this->addEditedTextsToZip($zip),
        };

        $zip->close();

        if ($fileCount === 0) {
            @unlink($zipPath);

            return response()->json(['error' => 'Folder trenutno nema sadržaj za preuzimanje.'], 404);
        }

        $downloadName = 'bosancica-'.$folderKey.'-'.now()->format('Ymd-His').'.zip';

        return response()
            ->download($zipPath, $downloadName, ['Content-Type' => 'application/zip'])
            ->deleteFileAfterSend(true);
    }

    public function destroy(string $documentId): JsonResponse
    {
        $document = DB::table('documents')->where('id', $documentId)->first();

        if (! $document) {
            return response()->json(['error' => 'Dokument nije pronađen.'], 404);
        }

        DB::table('documents')->where('id', $documentId)->delete();
        $this->removeStoredArtifacts($document);

        return response()->json([], 204);
    }

    public function destroyAll(): JsonResponse
    {
        $documents = DB::table('documents')->get();

        DB::table('documents')->delete();

        foreach ($documents as $document) {
            $this->removeStoredArtifacts($document);
        }

        return response()->json([], 204);
    }

    private function listDocuments(?array $onlyIds = null): array
    {
        $query = DB::table('documents')->orderByDesc('created_at');

        if ($onlyIds !== null) {
            $query->whereIn('id', $onlyIds);
        }

        $documents = $query->get();

        if ($documents->isEmpty()) {
            return [];
        }

        return $this->serializeDocuments($documents);
    }

    private function getDocument(string $documentId): ?array
    {
        $document = DB::table('documents')->where('id', $documentId)->first();

        if (! $document) {
            return null;
        }

        $serialized = $this->serializeDocuments(collect([$document]));

        return $serialized[0] ?? null;
    }

    private function serializeDocuments(Collection $documents): array
    {
        $documentIds = $documents->pluck('id')->all();
        $words = DB::table('document_words')
            ->whereIn('document_id', $documentIds)
            ->orderBy('document_id')
            ->orderBy('position_index')
            ->get()
            ->groupBy('document_id');

        $ocrResults = DB::table('ocr_results')
            ->whereIn('document_id', $documentIds)
            ->get()
            ->keyBy('document_id');

        $transliterations = DB::table('transliterations')
            ->whereIn('document_id', $documentIds)
            ->get()
            ->keyBy('document_id');

        return $documents->map(function (object $document) use ($words, $ocrResults, $transliterations): array {
            $documentWords = $words->get($document->id, collect())->map(function (object $word): array {
                return [
                    'id' => (string) $word->id,
                    'text' => $word->text_value,
                    'originalText' => $word->original_text,
                    'confidence' => (int) $word->confidence,
                    'alternatives' => $this->parseAlternatives($word->alternatives_json),
                    'accepted' => (bool) $word->accepted,
                ];
            })->values()->all();

            $ocrRow = $ocrResults->get($document->id);
            $transliterationRow = $transliterations->get($document->id);
            $derivedOcrText = $this->joinSerializedWords($documentWords, 'originalText');
            $derivedTransliterationText = $this->joinSerializedWords($documentWords, 'text');

            return [
                'id' => $document->id,
                'name' => $document->name,
                'image' => $document->image_url,
                'status' => $document->status,
                'words' => $documentWords,
                'language' => $document->language,
                'created' => $document->created_at
                    ? date(DATE_ATOM, strtotime((string) $document->created_at))
                    : now()->toAtomString(),
                'warning' => $document->warning_text ?: null,
                'ocrResult' => [
                    'id' => $ocrRow ? (string) $ocrRow->id : null,
                    'name' => $this->workspaceFileName($document->name, 'ocr-rezultat.txt'),
                    'text' => $ocrRow->content ?? $derivedOcrText,
                    'status' => $ocrRow->status ?? $document->status,
                    'averageConfidence' => $ocrRow->average_confidence ?? null,
                ],
                'transliteration' => [
                    'id' => $transliterationRow ? (string) $transliterationRow->id : null,
                    'name' => $this->workspaceFileName($document->name, 'uredjena-verzija.txt'),
                    'text' => $derivedTransliterationText,
                    'savedText' => $transliterationRow->content ?? null,
                    'savedAt' => $transliterationRow?->saved_at
                        ? date(DATE_ATOM, strtotime((string) $transliterationRow->saved_at))
                        : null,
                    'isSaved' => (bool) ($transliterationRow?->saved_at),
                    'status' => $transliterationRow->status ?? $document->status,
                    'modelKey' => $transliterationRow->model_key ?? 'osnovni-demo',
                ],
            ];
        })->values()->all();
    }

    private function parseAlternatives(?string $raw): array
    {
        if (! $raw) {
            return [];
        }

        $decoded = json_decode($raw, true);

        if (! is_array($decoded)) {
            return [];
        }

        return array_values(array_filter($decoded, static fn ($value): bool => is_string($value)));
    }

    private function replaceDocumentWords(string $documentId, array $words): void
    {
        DB::table('document_words')->where('document_id', $documentId)->delete();

        if ($words === []) {
            return;
        }

        $rows = [];

        foreach (array_values($words) as $index => $word) {
            $rows[] = [
                'document_id' => $documentId,
                'position_index' => $index,
                'text_value' => $word['text'],
                'original_text' => $word['originalText'],
                'confidence' => $word['confidence'],
                'alternatives_json' => json_encode($word['alternatives'] ?? [], JSON_UNESCAPED_UNICODE),
                'accepted' => (int) ($word['accepted'] ?? false),
                'created_at' => now(),
                'updated_at' => now(),
            ];
        }

        DB::table('document_words')->insert($rows);
    }

    private function syncWorkspaceArtifacts(string $documentId, string $status): void
    {
        $words = DB::table('document_words')
            ->where('document_id', $documentId)
            ->orderBy('position_index')
            ->get();

        $ocrText = $words->pluck('original_text')->implode(' ');
        $transliterationText = $words->pluck('text_value')->implode(' ');
        $averageConfidence = $words->isEmpty()
            ? null
            : (int) round((float) $words->avg('confidence'));

        $this->upsertOcrResult(
            $documentId,
            $ocrText !== '' ? $ocrText : null,
            $status,
            $averageConfidence
        );

        $this->upsertTransliteration($documentId, null, $status);
    }

    private function upsertOcrResult(
        string $documentId,
        ?string $content,
        string $status,
        ?int $averageConfidence
    ): void {
        DB::table('ocr_results')->updateOrInsert(
            ['document_id' => $documentId],
            [
                'content' => $content,
                'status' => $status,
                'average_confidence' => $averageConfidence,
                'created_at' => now(),
                'updated_at' => now(),
            ]
        );
    }

    private function upsertTransliteration(
        string $documentId,
        ?string $content,
        string $status,
        ?string $modelKey = null,
        bool $markSaved = false
    ): void
    {
        $values = [
            'status' => $status,
            'model_key' => $modelKey
                ?: DB::table('transliterations')->where('document_id', $documentId)->value('model_key')
                ?: 'osnovni-demo',
            'created_at' => now(),
            'updated_at' => now(),
        ];

        if ($content !== null) {
            $values['content'] = $content;
        }

        if ($markSaved) {
            $values['saved_at'] = now();
        }

        DB::table('transliterations')->updateOrInsert(['document_id' => $documentId], $values);
    }

    private function buildMockTranscription(string $documentName): array
    {
        $name = Str::lower($documentName);

        if (Str::contains($name, ['kulin', 'ban'])) {
            return [
                ['text' => 'U', 'originalText' => 'U', 'confidence' => 99, 'alternatives' => [], 'accepted' => false],
                ['text' => 'ime', 'originalText' => 'ime', 'confidence' => 97, 'alternatives' => [], 'accepted' => false],
                ['text' => 'Boga', 'originalText' => 'Boga', 'confidence' => 92, 'alternatives' => ['Boga', 'Bogha'], 'accepted' => false],
                ['text' => 'amen', 'originalText' => 'amen', 'confidence' => 91, 'alternatives' => ['amen', 'amem'], 'accepted' => false],
                ['text' => 'ja', 'originalText' => 'ja', 'confidence' => 99, 'alternatives' => [], 'accepted' => false],
                ['text' => 'ban', 'originalText' => 'ban', 'confidence' => 84, 'alternatives' => ['ban', 'pan'], 'accepted' => false],
                ['text' => 'bosanski', 'originalText' => 'bosanski', 'confidence' => 78, 'alternatives' => ['bosanski', 'bosanjski'], 'accepted' => false],
                ['text' => 'Kulin', 'originalText' => 'Kulin', 'confidence' => 66, 'alternatives' => ['Kulin', 'Kulim', 'Chulin'], 'accepted' => false],
                ['text' => 'prisežem', 'originalText' => 'prisežem', 'confidence' => 49, 'alternatives' => ['prisežem', 'prisegnem', 'prisezam'], 'accepted' => false],
            ];
        }

        if (Str::contains($name, ['tvrtko', 'kralj'])) {
            return [
                ['text' => 'Mi', 'originalText' => 'Mi', 'confidence' => 98, 'alternatives' => [], 'accepted' => false],
                ['text' => 'Stefan', 'originalText' => 'Stefan', 'confidence' => 91, 'alternatives' => ['Stefan', 'Stjepan'], 'accepted' => false],
                ['text' => 'Tvrtko', 'originalText' => 'Tvrtko', 'confidence' => 74, 'alternatives' => ['Tvrtko', 'Tvertko'], 'accepted' => false],
                ['text' => 'u', 'originalText' => 'u', 'confidence' => 99, 'alternatives' => [], 'accepted' => false],
                ['text' => 'Hristu', 'originalText' => 'Hristu', 'confidence' => 86, 'alternatives' => ['Hristu', 'Kristu'], 'accepted' => false],
                ['text' => 'Bogu', 'originalText' => 'Bogu', 'confidence' => 97, 'alternatives' => [], 'accepted' => false],
                ['text' => 'blagovjerni', 'originalText' => 'blagovjerni', 'confidence' => 63, 'alternatives' => ['blagovjerni', 'blagovjerni'], 'accepted' => false],
                ['text' => 'kralj', 'originalText' => 'kralj', 'confidence' => 82, 'alternatives' => ['kralj', 'kral'], 'accepted' => false],
                ['text' => 'Bosni', 'originalText' => 'Bosni', 'confidence' => 89, 'alternatives' => ['Bosni', 'Bosne'], 'accepted' => false],
            ];
        }

        return [
            ['text' => 'U', 'originalText' => 'U', 'confidence' => 99, 'alternatives' => [], 'accepted' => false],
            ['text' => 'ime', 'originalText' => 'ime', 'confidence' => 98, 'alternatives' => [], 'accepted' => false],
            ['text' => 'vječne', 'originalText' => 'vječne', 'confidence' => 77, 'alternatives' => ['vječne', 'vječno'], 'accepted' => false],
            ['text' => 'istine', 'originalText' => 'istine', 'confidence' => 93, 'alternatives' => ['istine'], 'accepted' => false],
            ['text' => 'ovaj', 'originalText' => 'ovaj', 'confidence' => 92, 'alternatives' => [], 'accepted' => false],
            ['text' => 'dokument', 'originalText' => 'dokument', 'confidence' => 72, 'alternatives' => ['dokument', 'dokumenat'], 'accepted' => false],
            ['text' => 'čeka', 'originalText' => 'čeka', 'confidence' => 66, 'alternatives' => ['čeka', 'čekao'], 'accepted' => false],
            ['text' => 'Kraken', 'originalText' => 'Kraken', 'confidence' => 94, 'alternatives' => [], 'accepted' => false],
            ['text' => 'OCR', 'originalText' => 'OCR', 'confidence' => 98, 'alternatives' => [], 'accepted' => false],
            ['text' => 'integraciju', 'originalText' => 'integraciju', 'confidence' => 81, 'alternatives' => ['integraciju'], 'accepted' => false],
        ];
    }

    private function createPdfPreview(string $relativePath, string $documentName): void
    {
        $this->createPlaceholderPreview(
            $relativePath,
            $documentName,
            'PDF rukopis',
            'Pregled stranica jos nije automatski izvucen.'
        );
    }

    private function createImagePreview(
        string $sourceRelativePath,
        string $previewRelativePath,
        string $documentName
    ): void {
        Storage::disk('public')->makeDirectory(dirname($previewRelativePath));

        $sourcePath = Storage::disk('local')->path($sourceRelativePath);
        $previewPath = Storage::disk('public')->path($previewRelativePath);
        $rawBytes = @file_get_contents($sourcePath);

        if ($rawBytes !== false) {
            $sourceImage = @imagecreatefromstring($rawBytes);

            if ($sourceImage !== false) {
                $sourceWidth = imagesx($sourceImage);
                $sourceHeight = imagesy($sourceImage);
                $maxDimension = 1400;
                $scale = min($maxDimension / max(1, $sourceWidth), $maxDimension / max(1, $sourceHeight), 1);
                $targetWidth = max(1, (int) round($sourceWidth * $scale));
                $targetHeight = max(1, (int) round($sourceHeight * $scale));
                $previewImage = imagecreatetruecolor($targetWidth, $targetHeight);

                imagecopyresampled(
                    $previewImage,
                    $sourceImage,
                    0,
                    0,
                    0,
                    0,
                    $targetWidth,
                    $targetHeight,
                    $sourceWidth,
                    $sourceHeight
                );

                imagepng($previewImage, $previewPath);
                imagedestroy($previewImage);
                imagedestroy($sourceImage);

                return;
            }
        }

        $this->createPlaceholderPreview(
            $previewRelativePath,
            $documentName,
            'Slikovni rukopis',
            'Pregled slike nije automatski generisan.'
        );
    }

    private function createPlaceholderPreview(
        string $relativePath,
        string $documentName,
        string $title,
        string $footer
    ): void
    {
        Storage::disk('public')->makeDirectory(dirname($relativePath));

        $absolutePath = Storage::disk('public')->path($relativePath);
        $image = imagecreatetruecolor(900, 1200);

        $background = imagecolorallocate($image, 244, 232, 206);
        $panel = imagecolorallocate($image, 252, 245, 230);
        $border = imagecolorallocate($image, 170, 123, 74);
        $text = imagecolorallocate($image, 79, 57, 34);
        $accent = imagecolorallocate($image, 136, 73, 45);

        imagefilledrectangle($image, 0, 0, 900, 1200, $background);
        imagefilledrectangle($image, 70, 70, 830, 1130, $panel);
        imagerectangle($image, 70, 70, 830, 1130, $border);

        imagefilledrectangle($image, 120, 170, 340, 430, $accent);
        imagefilledrectangle($image, 145, 205, 315, 395, $panel);
        imagerectangle($image, 145, 205, 315, 395, $border);

        imagestring($image, 5, 185, 290, 'PDF', $accent);
        imagestring($image, 5, 120, 490, $title, $text);
        imagestring($image, 4, 120, 540, 'Datoteka je pohranjena u backendu.', $text);
        imagestring($image, 3, 120, 610, $this->truncateText($documentName, 48), $text);
        imagestring($image, 3, 120, 655, $footer, $text);

        imagepng($image, $absolutePath);
        imagedestroy($image);
    }

    private function truncateText(string $value, int $limit): string
    {
        return mb_strlen($value) > $limit
            ? mb_substr($value, 0, $limit - 3).'...'
            : $value;
    }

    private function removeStoredArtifacts(object $document): void
    {
        if ($document->stored_file_path) {
            $this->deleteStoredOriginal((string) $document->stored_file_path);
        }

        if (Str::contains($document->image_url, '/storage/')) {
            $previewRelativePath = Str::after($document->image_url, '/storage/');

            if ($previewRelativePath !== $document->stored_file_path) {
                Storage::disk('public')->delete($previewRelativePath);
            }
        }
    }

    private function addDocumentFilesToZip(ZipArchive $zip): int
    {
        $documents = DB::table('documents')
            ->whereNotNull('stored_file_path')
            ->orderBy('created_at')
            ->get();

        $count = 0;

        foreach ($documents as $document) {
            $storedAbsolutePath = $this->resolveStoredOriginalPath((string) $document->stored_file_path);

            if (! $storedAbsolutePath) {
                continue;
            }

            $count += 1;

            $zip->addFile(
                $storedAbsolutePath,
                sprintf('%03d-%s', $count, $this->sanitizeArchiveName((string) $document->name))
            );
        }

        return $count;
    }

    private function addOcrResultsToZip(ZipArchive $zip): int
    {
        $results = DB::table('documents')
            ->join('ocr_results', 'ocr_results.document_id', '=', 'documents.id')
            ->select('documents.name', 'ocr_results.content')
            ->orderBy('documents.created_at')
            ->get();

        $count = 0;

        foreach ($results as $result) {
            $content = trim((string) ($result->content ?? ''));

            if ($content === '') {
                continue;
            }

            $count += 1;

            $zip->addFromString(
                sprintf(
                    '%03d-%s',
                    $count,
                    $this->workspaceFileName((string) $result->name, 'ocr-rezultat.txt')
                ),
                $content
            );
        }

        return $count;
    }

    private function addEditedTextsToZip(ZipArchive $zip): int
    {
        $results = DB::table('documents')
            ->join('transliterations', 'transliterations.document_id', '=', 'documents.id')
            ->whereNotNull('transliterations.saved_at')
            ->select('documents.name', 'transliterations.content')
            ->orderBy('documents.created_at')
            ->get();

        $count = 0;

        foreach ($results as $result) {
            $content = trim((string) ($result->content ?? ''));

            if ($content === '') {
                continue;
            }

            $count += 1;

            $zip->addFromString(
                sprintf(
                    '%03d-%s',
                    $count,
                    $this->workspaceFileName((string) $result->name, 'uredjena-verzija.txt')
                ),
                $content
            );
        }

        return $count;
    }

    private function joinSerializedWords(array $words, string $field): string
    {
        return collect($words)
            ->pluck($field)
            ->filter(static fn ($value): bool => is_string($value) && $value !== '')
            ->implode(' ');
    }

    private function workspaceFileName(string $documentName, string $suffix): string
    {
        $baseName = preg_replace('/\.[^.]+$/u', '', $documentName) ?: $documentName;

        return $baseName.'-'.$suffix;
    }

    private function sanitizeArchiveName(string $value): string
    {
        return str_replace(['\\', '/'], '-', $value);
    }

    private function deleteStoredOriginal(string $relativePath): void
    {
        foreach (['local', 'public'] as $disk) {
            if (Storage::disk($disk)->exists($relativePath)) {
                Storage::disk($disk)->delete($relativePath);
            }
        }
    }

    private function resolveStoredOriginalPath(string $relativePath): ?string
    {
        foreach (['local', 'public'] as $disk) {
            if (Storage::disk($disk)->exists($relativePath)) {
                return Storage::disk($disk)->path($relativePath);
            }
        }

        return null;
    }
}
