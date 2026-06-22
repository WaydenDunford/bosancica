<?php

use Illuminate\Foundation\Inspiring;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Storage;
use Illuminate\Support\Str;

Artisan::command('inspire', function () {
    $this->comment(Inspiring::quote());
})->purpose('Display an inspiring quote');

Artisan::command(
    'documents:migrate-stored-paths {--dry-run : Only show the changes without writing them} {--from=uploads/documents : Legacy relative prefix} {--to=uploads/originals : Target relative prefix}',
    function (): int {
        $legacyPrefix = trim(str_replace('\\', '/', (string) $this->option('from')), '/');
        $targetPrefix = trim(str_replace('\\', '/', (string) $this->option('to')), '/');
        $dryRun = (bool) $this->option('dry-run');

        if ($legacyPrefix === '' || $targetPrefix === '') {
            $this->error('Opcije --from i --to moraju biti validne relativne putanje.');

            return 1;
        }

        $documents = DB::table('documents')
            ->whereNotNull('stored_file_path')
            ->orderBy('created_at')
            ->get();

        if ($documents->isEmpty()) {
            $this->info('Nema dokumenata sa pohranjenom putanjom za migraciju.');

            return 0;
        }

        $updatedRows = 0;
        $movedFiles = 0;
        $warnings = 0;

        foreach ($documents as $document) {
            $currentPath = normalizeStoredPath((string) $document->stored_file_path);
            $targetPath = resolveTargetStoredPath($currentPath, $legacyPrefix, $targetPrefix);

            if ($targetPath === null) {
                continue;
            }

            $sourceCandidates = array_values(array_unique(array_filter([
                $currentPath,
                Str::startsWith($currentPath, $targetPrefix.'/')
                    ? null
                    : $legacyPrefix.'/'.ltrim(Str::after($targetPath, $targetPrefix.'/'), '/'),
            ])));

            $sourceFile = locateStoredDocumentFile($sourceCandidates);
            $targetExistsOnLocal = Storage::disk('local')->exists($targetPath);
            $shouldMoveFile = $sourceFile !== null
                && (
                    $sourceFile['disk'] !== 'local'
                    || normalizeStoredPath($sourceFile['path']) !== $targetPath
                    || ! $targetExistsOnLocal
                );

            if ($shouldMoveFile) {
                if ($dryRun) {
                    $this->line(
                        sprintf(
                            '[dry-run] Datoteka %s: %s (%s) -> %s (local)',
                            $document->id,
                            $sourceFile['path'],
                            $sourceFile['disk'],
                            $targetPath
                        )
                    );
                } else {
                    Storage::disk('local')->makeDirectory(dirname($targetPath));

                    $stream = Storage::disk($sourceFile['disk'])->readStream($sourceFile['path']);
                    if ($stream === false) {
                        $this->warn(
                            sprintf(
                                'Dokument %s: datoteka nije mogla biti procitana sa %s.',
                                $document->id,
                                $sourceFile['path']
                            )
                        );
                        $warnings += 1;
                    } else {
                        $written = Storage::disk('local')->writeStream($targetPath, $stream);
                        if (is_resource($stream)) {
                            fclose($stream);
                        }

                        if (! $written) {
                            $this->warn(
                                sprintf(
                                    'Dokument %s: datoteka nije mogla biti upisana na %s.',
                                    $document->id,
                                    $targetPath
                                )
                            );
                            $warnings += 1;
                        } else {
                            if (
                                $sourceFile['disk'] !== 'local'
                                || normalizeStoredPath($sourceFile['path']) !== $targetPath
                            ) {
                                Storage::disk($sourceFile['disk'])->delete($sourceFile['path']);
                            }

                            $movedFiles += 1;
                        }
                    }
                }
            } elseif ($sourceFile === null && ! $targetExistsOnLocal) {
                $this->warn(
                    sprintf(
                        'Dokument %s: nije pronađena datoteka ni za %s ni za %s.',
                        $document->id,
                        $currentPath,
                        $targetPath
                    )
                );
                $warnings += 1;
            }

            if ($currentPath !== $targetPath) {
                if ($dryRun) {
                    $this->line(
                        sprintf(
                            '[dry-run] Baza %s: %s -> %s',
                            $document->id,
                            $currentPath,
                            $targetPath
                        )
                    );
                } else {
                    DB::table('documents')
                        ->where('id', $document->id)
                        ->update([
                            'stored_file_path' => $targetPath,
                            'updated_at' => now(),
                        ]);
                }

                $updatedRows += 1;
            }
        }

        $this->newLine();
        $this->info('Migracija putanja je završena.');
        $this->line("Ažurirani redovi: {$updatedRows}");
        $this->line("Premještene datoteke: {$movedFiles}");
        $this->line("Upozorenja: {$warnings}");

        return 0;
    }
)->purpose('Migrira stare document stored_file_path vrijednosti i premješta fajlove na local/originals disk.');

if (! function_exists('normalizeStoredPath')) {
    function normalizeStoredPath(string $path): string
    {
        $normalized = str_replace('\\', '/', trim($path));
        $normalized = ltrim($normalized, '/');

        foreach ([
            'backend/storage/app/private/',
            'backend/storage/app/public/',
            'storage/app/private/',
            'storage/app/public/',
        ] as $prefix) {
            if (Str::startsWith($normalized, $prefix)) {
                return ltrim(Str::after($normalized, $prefix), '/');
            }
        }

        return $normalized;
    }
}

if (! function_exists('resolveTargetStoredPath')) {
    function resolveTargetStoredPath(string $path, string $legacyPrefix, string $targetPrefix): ?string
    {
        if (Str::startsWith($path, $legacyPrefix.'/')) {
            return $targetPrefix.'/'.ltrim(Str::after($path, $legacyPrefix.'/'), '/');
        }

        if (Str::startsWith($path, $targetPrefix.'/')) {
            return $path;
        }

        return null;
    }
}

if (! function_exists('locateStoredDocumentFile')) {
    function locateStoredDocumentFile(array $relativePaths): ?array
    {
        foreach ($relativePaths as $relativePath) {
            foreach (['local', 'public'] as $disk) {
                if (Storage::disk($disk)->exists($relativePath)) {
                    return [
                        'disk' => $disk,
                        'path' => $relativePath,
                    ];
                }
            }
        }

        return null;
    }
}
