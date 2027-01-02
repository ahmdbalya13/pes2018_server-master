<?php

namespace Tests\Feature;

use App\Livewire\PublicPlayerStats;
use Illuminate\Foundation\Testing\RefreshDatabase;
use Livewire\Livewire;
use Tests\TestCase;

class PublicStatsTest extends TestCase
{
    use RefreshDatabase;

    public function test_public_stats_page_is_accessible_without_login(): void
    {
        config()->set('services.pes_server.data_mode', 'mock');

        $response = $this->get(route('public.stats'));

        $response->assertOk();
        $response->assertSee('Statistik & Klasemen Pemain');
        $response->assertSee('linggar_gaming');
    }

    public function test_public_stats_livewire_tabs_and_search_work(): void
    {
        config()->set('services.pes_server.data_mode', 'mock');

        Livewire::test(PublicPlayerStats::class)
            ->assertSee('Klasemen Online Divisions')
            ->set('searchQuery', 'linggar_gaming')
            ->call('applySearch')
            ->assertSee('Profil Pemain')
            ->call('setTab', 'competitions')
            ->assertSee('G442 LAN Cup')
            ->call('setTab', 'teamplay')
            ->assertSee('Peringkat Team Play 11v11')
            ->call('setTab', 'matches')
            ->assertSee('Riwayat Pertandingan Terbaru');
    }
}
