<?php

namespace App\Providers;

use Carbon\CarbonImmutable;
use Illuminate\Support\Facades\Date;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\URL;
use Illuminate\Support\ServiceProvider;
use Illuminate\Validation\Rules\Password;

class AppServiceProvider extends ServiceProvider
{
    /**
     * Register any application services.
     */
    public function register(): void
    {
        //
    }

    /**
     * Bootstrap any application services.
     */
    public function boot(): void
    {
        $this->configureDefaults();
        $this->configureHttpsScheme();
    }

    /**
     * Force HTTPS URLs when served behind Cloudflare / reverse proxy or HTTPS APP_URL
     * so Livewire (/livewire/update) and assets are never blocked as Mixed Content.
     */
    protected function configureHttpsScheme(): void
    {
        if (app()->runningInConsole()) {
            return;
        }

        $appUrl = (string) config('app.url', '');
        $forwardedProto = strtolower((string) request()->header('X-Forwarded-Proto', ''));
        $cfVisitor = (string) request()->header('CF-Visitor', '');

        if (
            str_starts_with($appUrl, 'https://')
            || $forwardedProto === 'https'
            || str_contains($cfVisitor, '"https"')
            || app()->isProduction()
        ) {
            URL::forceScheme('https');
        }
    }

    /**
     * Configure default behaviors for production-ready applications.
     */
    protected function configureDefaults(): void
    {
        Date::use(CarbonImmutable::class);

        DB::prohibitDestructiveCommands(
            app()->isProduction(),
        );

        Password::defaults(fn (): ?Password => app()->isProduction()
            ? Password::min(12)
                ->mixedCase()
                ->letters()
                ->numbers()
                ->symbols()
                ->uncompromised()
            : null,
        );
    }
}
