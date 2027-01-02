<?php

use App\Http\Middleware\EnsureSuperAdmin;
use App\Models\BillingConfig;
use App\Models\BillingOrder;
use App\Models\ServerNews;
use Illuminate\Support\Facades\Route;
use Illuminate\Support\Facades\Storage;

Route::view('/', 'welcome')->name('home');
Route::view('statistik', 'pages.public.stats')->name('public.stats');
Route::view('berita', 'pages.public.news')->name('public.news');
Route::view('panduan', 'pages.public.guide')->name('public.guide');
Route::view('cek-billing', 'pages.public.billing')->name('public.billing');
Route::get('berita/gambar/{news}', function (ServerNews $news) {
    if (! $news->image_path || ! Storage::disk('public')->exists($news->image_path)) {
        abort(404);
    }

    return Storage::disk('public')->response($news->image_path);
})->name('news.image');
Route::get('billing/qris-image', function () {
    $path = BillingConfig::current()->qris_image_path;
    if (! $path || ! Storage::disk('public')->exists($path)) {
        abort(404);
    }

    return Storage::disk('public')->response($path);
})->name('billing.qris');
Route::get('billing/bukti/{order}', function (BillingOrder $order) {
    if (! $order->payment_proof_path || ! Storage::disk('public')->exists($order->payment_proof_path)) {
        abort(404);
    }

    return Storage::disk('public')->response($order->payment_proof_path);
})->name('billing.proof');

Route::middleware(['auth', 'verified'])->group(function () {
    Route::view('dashboard', 'dashboard')->name('dashboard');
    Route::view('lobbies', 'pages.server.lobbies')->name('lobbies');
    Route::view('subscriptions', 'pages.server.subscriptions')->name('subscriptions');
    Route::view('players', 'pages.server.players')->name('players');
    Route::view('news', 'pages.server.news')->name('news');
    Route::view('logs', 'pages.server.logs')->name('logs');
    Route::view('guide', 'pages.server.guide')->name('guide');

    Route::view('accounts', 'pages.server.accounts')
        ->middleware(EnsureSuperAdmin::class)
        ->name('accounts');
});

require __DIR__.'/settings.php';
