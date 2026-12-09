<?php

use Illuminate\Support\Facades\Route;

Route::view('/', 'welcome')->name('home');

Route::middleware(['auth', 'verified'])->group(function () {
    Route::view('dashboard', 'dashboard')->name('dashboard');
    Route::view('lobbies', 'pages.server.lobbies')->name('lobbies');
    Route::view('subscriptions', 'pages.server.subscriptions')->name('subscriptions');
    Route::view('players', 'pages.server.players')->name('players');
    Route::view('logs', 'pages.server.logs')->name('logs');
    Route::view('guide', 'pages.server.guide')->name('guide');
});

require __DIR__.'/settings.php';
