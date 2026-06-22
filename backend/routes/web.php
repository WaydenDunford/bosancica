<?php

use Illuminate\Support\Facades\Route;

Route::get('/', function () {
    $frontendEntry = public_path('app/index.html');

    if (is_file($frontendEntry)) {
        return response()->file($frontendEntry);
    }

    return view('frontend-unavailable');
});
