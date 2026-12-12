<?php

namespace Tests\Feature;

use App\Livewire\AdminAccounts;
use App\Livewire\ErrorDiagnostics;
use App\Livewire\LobbiesMonitor;
use App\Livewire\NewsManager;
use App\Livewire\PlayerProfiles;
use App\Livewire\PsnSubscriptions;
use App\Livewire\PublicBillingCheck;
use App\Livewire\ServerOverview;
use App\Models\BillingConfig;
use App\Models\BillingOrder;
use App\Models\ServerNews;
use App\Models\User;
use Illuminate\Foundation\Testing\RefreshDatabase;
use Illuminate\Http\Client\ConnectionException;
use Illuminate\Http\UploadedFile;
use Illuminate\Support\Facades\Http;
use Illuminate\Support\Facades\Storage;
use Livewire\Livewire;
use Tests\TestCase;

class DashboardTest extends TestCase
{
    use RefreshDatabase;

    public function test_guests_are_redirected_to_the_login_page(): void
    {
        foreach (['dashboard', 'lobbies', 'subscriptions', 'players', 'logs', 'guide'] as $routeName) {
            $response = $this->get(route($routeName));
            $response->assertRedirect(route('login'));
        }
    }

    public function test_authenticated_users_can_visit_all_server_panel_pages(): void
    {
        $user = User::factory()->create();
        $this->actingAs($user);

        foreach (['dashboard', 'lobbies', 'subscriptions', 'players', 'logs', 'guide'] as $routeName) {
            $response = $this->get(route($routeName));
            $response->assertOk();
        }
    }

    public function test_server_overview_renders_online_and_offline_visual_states(): void
    {
        $user = User::factory()->create();
        $this->actingAs($user);

        Livewire::test(ServerOverview::class)
            ->assertSee('Server Siap Digunakan')
            ->assertSee('5/5 aktif')
            ->assertSee('Daftar Room')
            ->assertSee('G442 Bilik Utama #1')
            ->call('setPreviewMode', 'offline')
            ->assertSee('Server Mati / Tidak Terjangkau')
            ->assertSee('Mesin Server PES 2018 Belum Menyala')
            ->assertSee('0/5 aktif')
            ->assertSee('Langkah Penanganan Cepat Operator')
            ->call('refreshStatus')
            ->assertHasNoErrors();
    }

    public function test_lobbies_monitor_filters_rooms_and_handles_empty_state(): void
    {
        $user = User::factory()->create();
        $this->actingAs($user);

        Livewire::test(LobbiesMonitor::class)
            ->assertSee('G442 Bilik Utama #1')
            ->assertSee('Tantangan Rental Sore')
            ->call('setRoomFilter', 'playing')
            ->assertSee('G442 Bilik Utama #1')
            ->assertDontSee('Tantangan Rental Sore')
            ->call('setRoomFilter', 'all')
            ->call('setScenario', 'empty')
            ->assertSee('Tidak Ada Room Pertandingan yang Ditampilkan')
            ->assertSee('Belum Ada Konsol PS3 yang Login')
            ->assertHasNoErrors();
    }

    public function test_player_profiles_supports_search_and_creating_or_editing_profile(): void
    {
        $user = User::factory()->create();
        $this->actingAs($user);

        Livewire::test(PlayerProfiles::class)
            ->assertSee('G442 Bilik 01')
            ->set('search', 'Arsenal')
            ->assertSee('Andi (Member)')
            ->assertDontSee('G442 Bilik 01')
            ->set('search', '')
            ->call('openCreateModal')
            ->set('formAccountName', 'bilik_06')
            ->set('formDisplayName', 'G442 Bilik 06')
            ->set('formPreferredTeam', 'Liverpool FC')
            ->set('formFormation', '4-3-3')
            ->call('saveProfile')
            ->assertHasNoErrors()
            ->assertSee('G442 Bilik 06')
            ->assertSee('Liverpool FC');
    }

    public function test_error_diagnostics_filters_incidents_and_shows_clean_state(): void
    {
        $user = User::factory()->create();
        $this->actingAs($user);

        Livewire::test(ErrorDiagnostics::class)
            ->assertSee('CODE:UQOW108')
            ->assertSee('Kamus Cepat Kode Error PS3')
            ->call('setCategoryFilter', 'network_port')
            ->assertSee('PORT_BIND_ERROR')
            ->assertDontSee('Layar PS3 Menampilkan Error Kode UQOW108')
            ->call('setCategoryFilter', 'all')
            ->call('setScenario', 'clean')
            ->assertSee('Tidak Ada Gangguan yang Tercatat')
            ->assertHasNoErrors();
    }

    public function test_live_mode_maps_python_api_and_gracefully_handles_offline_python_server(): void
    {
        config([
            'services.pes_server.data_mode' => 'live',
            'services.pes_server.api_url' => 'http://127.0.0.1:5739',
            'services.pes_server.error_log_path' => '',
        ]);

        Http::fake([
            'http://127.0.0.1:5739/api/admin/overview' => Http::response([
                'status' => 'online',
                'rental_name' => 'PES PS3 INDONESIA',
                'lan_ip' => '192.168.1.10',
                'gate_tcp_port' => 12000,
                'uptime_seconds' => 7200,
                'services' => [
                    'dns' => true,
                    'http_ntl' => true,
                    'gate_ncl' => true,
                    'stun' => true,
                    'internal_api' => true,
                ],
                'modes_enabled' => [
                    'friendly_match' => true,
                    'quick_match' => true,
                    'saved_lineup' => true,
                ],
                'stats' => [
                    'connected_ps3' => 2,
                    'active_rooms' => 1,
                    'waiting_rooms' => 0,
                    'active_matches' => 1,
                    'saved_profiles' => 9,
                ],
                'active_rooms' => [
                    [
                        'room_id' => 105,
                        'room_name' => 'Live Python Match',
                        'lobby_name' => 'G442 Friendly 01',
                        'status' => 'playing',
                        'status_label' => 'Sedang Bertanding (2/2)',
                        'is_locked' => false,
                        'home' => ['name' => 'PS3-A', 'ip' => '192.168.1.41'],
                        'away' => ['name' => 'PS3-B', 'ip' => '192.168.1.42'],
                    ],
                ],
                'recent_logs' => [],
            ], 200),
            'http://127.0.0.1:5739/api/admin/logs*' => Http::response([
                'entries' => [
                    [
                        'timestamp' => '2026-12-07T19:30:00.000',
                        'category' => 'PS3_CLIENT_ERROR',
                        'client_ip' => '192.168.1.41',
                        'message' => 'CMD_JOIN_ROOM reported error_code=UQOW108',
                        'raw_trace' => '[2026-12-07T19:30:00.000] [PS3_CLIENT_ERROR] UQOW108',
                    ],
                ],
            ], 200),
        ]);

        $user = User::factory()->create();
        $this->actingAs($user);

        Livewire::test(ServerOverview::class)
            ->assertSee('Auto-refresh 3 dtk')
            ->assertDontSee('Simulasi UI:')
            ->assertSee('Live Python Match')
            ->assertSee('2 jam 0 menit')
            ->call('pollRefresh')
            ->assertHasNoErrors();

        Livewire::test(ErrorDiagnostics::class)
            ->assertSee('CODE:UQOW108')
            ->assertSee('192.168.1.41')
            ->assertHasNoErrors();
    }

    public function test_live_mode_shows_friendly_offline_banner_when_python_api_is_unreachable(): void
    {
        config([
            'services.pes_server.data_mode' => 'live',
            'services.pes_server.api_url' => 'http://127.0.0.1:5739',
            'services.pes_server.error_log_path' => '',
        ]);

        Http::fake(fn () => throw new ConnectionException('Connection refused'));

        $user = User::factory()->create();
        $this->actingAs($user);

        Livewire::test(ServerOverview::class)
            ->assertSee('Server Mati / Tidak Terjangkau')
            ->assertSee('Mesin Server PES 2018 Belum Menyala')
            ->assertSee('Langkah Penanganan Cepat Operator')
            ->assertHasNoErrors();
    }

    public function test_live_mode_reads_fallback_error_tracker_log_from_disk_when_python_crashes(): void
    {
        $tmpLog = tempnam(sys_get_temp_dir(), 'pes_err_');
        file_put_contents(
            $tmpLog,
            "==================== SERVER START 2026-12-07T19:55:00 ====================\n".
            "[2026-12-07T19:55:01.050] [PORT_BIND_ERROR] Cannot bind HTTP port 80 without root\n".
            "  details: {\"port\": 80}\n"
        );

        try {
            config([
                'services.pes_server.data_mode' => 'live',
                'services.pes_server.api_url' => 'http://127.0.0.1:5739',
                'services.pes_server.error_log_path' => $tmpLog,
            ]);

            Http::fake(fn () => throw new ConnectionException('Connection refused'));

            $user = User::factory()->create();
            $this->actingAs($user);

            Livewire::test(ServerOverview::class)
                ->assertSee('Server Mati / Tidak Terjangkau')
                ->assertSee('Salah Satu Port Utama Server Gagal Dibuka')
                ->assertHasNoErrors();

            Livewire::test(ErrorDiagnostics::class)
                ->assertSee('PORT_BIND_ERROR')
                ->assertSee('Salah Satu Port Utama Server Gagal Dibuka')
                ->assertHasNoErrors();
        } finally {
            @unlink($tmpLog);
        }
    }

    public function test_psn_subscriptions_manages_trial_extension_blocking_and_settings(): void
    {
        $user = User::factory()->create();
        $this->actingAs($user);

        Livewire::test(PsnSubscriptions::class)
            ->assertSee('linggar_gaming')
            ->assertSee('budi_pes2018')
            ->call('quickExtend30Days', 'budi_pes2018')
            ->assertHasNoErrors()
            ->call('blockAndKick', 'pendatang_baru99')
            ->assertHasNoErrors()
            ->call('openCreateModal')
            ->set('formPsnId', 'member_baru77')
            ->set('formPlanPreset', '30d')
            ->set('formNotes', 'WA 0812-0000-7777')
            ->call('submitGrantModal')
            ->assertHasNoErrors()
            ->assertSee('member_baru77')
            ->call('toggleSettingsPanel')
            ->set('trialHours', 12)
            ->set('adminContact', 'Hubungi WA Admin 0812-9999-8888 untuk langganan.')
            ->call('saveSettings')
            ->assertHasNoErrors();
    }

    public function test_server_overview_power_controls_stop_start_and_restart_server(): void
    {
        $user = User::factory()->create();
        $this->actingAs($user);

        Livewire::test(ServerOverview::class)
            ->assertSee('Server Siap Digunakan')
            ->assertSee('Matikan Server')
            ->assertSee('Restart Server')
            ->call('confirmPowerAction', 'stop')
            ->assertSet('showPowerModal', true)
            ->assertSet('pendingPowerAction', 'stop')
            ->assertSee('Peringatan Sesi Aktif')
            ->call('executeConfirmedPowerAction')
            ->assertSet('showPowerModal', false)
            ->assertSee('Server Mati / Tidak Terjangkau')
            ->assertSee('Nyalakan Server PES 2018')
            ->call('startServer')
            ->assertSee('Server Siap Digunakan')
            ->call('confirmPowerAction', 'restart')
            ->assertSet('showPowerModal', true)
            ->assertSet('pendingPowerAction', 'restart')
            ->call('executeConfirmedPowerAction')
            ->assertSet('showPowerModal', false)
            ->assertSee('Server Siap Digunakan')
            ->assertHasNoErrors();
    }

    public function test_admin_role_can_start_offline_server_but_cannot_stop_or_restart_running_server(): void
    {
        $admin = User::factory()->admin()->create();
        $this->actingAs($admin);

        Livewire::test(ServerOverview::class)
            ->assertSee('Server Siap Digunakan')
            ->assertDontSee('Matikan Server')
            ->assertDontSee('Restart Server')
            ->call('confirmPowerAction', 'stop')
            ->assertSet('showPowerModal', false)
            ->call('executeConfirmedPowerAction')
            ->assertSee('Server Siap Digunakan')
            ->call('setPreviewMode', 'offline')
            ->assertSee('Nyalakan Server PES 2018')
            ->call('startServer')
            ->assertSee('Server Siap Digunakan')
            ->assertHasNoErrors();
    }

    public function test_admin_role_can_extend_expired_psn_billing_but_cannot_block_or_unblock_super_admin_blocks(): void
    {
        $admin = User::factory()->admin()->create();
        $this->actingAs($admin);

        $component = Livewire::test(PsnSubscriptions::class)
            ->assertDontSee('Aturan Trial & Kontak')
            ->assertDontSee('Blokir & Kick')
            ->assertSee('Dikunci Super Admin')
            // Admin CAN reopen/extend an expired PSN account
            ->call('quickExtend30Days', 'budi_pes2018')
            ->assertHasNoErrors()
            // Admin CANNOT block a player
            ->call('blockAndKick', 'pendatang_baru99')
            // Admin CANNOT unblock an account blocked by Super Admin
            ->call('quickExtend30Days', 'rusuh_quit01');

        $subs = collect($component->get('subscriptions'));
        $this->assertSame('active', $subs->firstWhere('psn_id', 'budi_pes2018')['effective_status']);
        $this->assertSame('trial', $subs->firstWhere('psn_id', 'pendatang_baru99')['effective_status']);
        $this->assertSame('blocked', $subs->firstWhere('psn_id', 'rusuh_quit01')['effective_status']);
    }

    public function test_only_super_admin_can_manage_accounts_and_reset_passwords(): void
    {
        $admin = User::factory()->admin()->create();
        $this->actingAs($admin)
            ->get(route('accounts'))
            ->assertForbidden();

        $superAdmin = User::factory()->superAdmin()->create();
        $this->actingAs($superAdmin)
            ->get(route('accounts'))
            ->assertOk();

        Livewire::actingAs($superAdmin)
            ->test(AdminAccounts::class)
            ->call('openCreateModal')
            ->set('formName', 'Admin Jaga Malam')
            ->set('formEmail', 'jagamalam@g442.local')
            ->set('formRole', User::ROLE_ADMIN)
            ->set('formPassword', 'rahasia123')
            ->set('formPasswordConfirmation', 'rahasia123')
            ->call('createAccount')
            ->assertHasNoErrors()
            ->assertSee('Admin Jaga Malam');

        $created = User::where('email', 'jagamalam@g442.local')->firstOrFail();
        $this->assertTrue($created->isAdmin());
        $this->assertNotNull($created->email_verified_at);

        Livewire::actingAs($superAdmin)
            ->test(AdminAccounts::class)
            ->call('openResetModal', $created->id)
            ->set('resetPassword', 'passwordbaru99')
            ->set('resetPasswordConfirmation', 'passwordbaru99')
            ->call('updateAccountPassword')
            ->assertHasNoErrors()
            // Super Admin cannot delete themselves
            ->call('confirmDeleteAccount', $superAdmin->id)
            ->assertSet('showDeleteModal', false);

        $this->assertNotNull($superAdmin->fresh());
    }

    public function test_public_portal_pages_and_privacy_safe_single_psn_billing_search(): void
    {
        $this->get(route('home'))
            ->assertOk()
            ->assertSee('PES REBORN SERVER INDONESIA')
            ->assertSee('Server Menyala Normal')
            ->assertSee('Pemain Online Saat Ini')
            ->assertDontSee('Login Admin')
            ->assertDontSee('Matikan Server')
            ->assertDontSee('192.168.1.31');

        $this->get(route('public.news'))
            ->assertOk()
            ->assertSee('Portal Berita PES Reborn');

        $this->get(route('public.guide'))
            ->assertOk()
            ->assertSee('11 Langkah Pengaturan di Menu PS3')
            ->assertSee('https://drive.google.com/drive/folders/1spXjDpRevSXuJ_uwj14ZPAeoX2FXeeY4?usp=sharing');

        $this->get(route('public.billing'))
            ->assertOk()
            ->assertSee('Cek Sisa Waktu Billing Akun PSN')
            ->assertDontSee('linggar_gaming')
            ->assertDontSee('budi_pes2018');

        // Partial query does not enumerate multiple PSN accounts; exact PSN ID returns ONLY name & remaining time
        Livewire::test(PublicBillingCheck::class)
            ->assertDontSee('linggar_gaming')
            ->set('psnQuery', 'linggar')
            ->call('searchPsn')
            ->assertSee('Akun PSN Tidak Ditemukan')
            ->assertDontSee('linggar_gaming')
            ->set('psnQuery', 'linggar_gaming')
            ->call('searchPsn')
            ->assertSee('linggar_gaming')
            ->assertSee('Sisa 26 hari 14 jam')
            ->assertDontSee('192.168.1.31')
            ->assertDontSee('0812-xxxx-111')
            ->assertDontSee('budi_pes2018')
            ->assertHasNoErrors();
    }

    public function test_primary_dns_ip_uses_single_source_and_short_uptime_label_is_non_redundant(): void
    {
        config([
            'services.pes_server.data_mode' => 'live',
            'services.pes_server.api_url' => 'http://127.0.0.1:5739',
            'services.pes_server.lan_ip' => '192.168.1.10',
            'services.pes_server.error_log_path' => '',
        ]);

        Http::fake([
            'http://127.0.0.1:5739/api/admin/overview' => Http::response([
                'status' => 'online',
                'rental_name' => 'PES PS3 INDONESIA',
                'lan_ip' => '192.168.1.185',
                'gate_tcp_port' => 12000,
                'uptime_seconds' => 25,
                'services' => [
                    'dns' => true,
                    'http_ntl' => true,
                    'gate_ncl' => true,
                    'stun' => true,
                    'internal_api' => true,
                ],
                'stats' => [
                    'connected_ps3' => 0,
                    'active_rooms' => 0,
                    'waiting_rooms' => 0,
                    'active_matches' => 0,
                    'saved_profiles' => 0,
                ],
                'active_rooms' => [],
                'recent_logs' => [],
            ], 200),
            'http://127.0.0.1:5739/api/admin/logs*' => Http::response(['entries' => []], 200),
        ]);

        $user = User::factory()->create();
        $this->actingAs($user);

        $this->get(route('dashboard'))
            ->assertOk()
            ->assertSee('192.168.1.185')
            ->assertDontSee('192.168.1.10')
            ->assertSee('Baru saja menyala')
            ->assertDontSee('Aktif Baru')
            ->assertSee('Auto-refresh 3 dtk')
            ->assertSee('5/5 aktif');

        $this->get(route('guide'))
            ->assertOk()
            ->assertSee('192.168.1.185')
            ->assertDontSee('192.168.1.10');

        $this->get(route('public.guide'))
            ->assertOk()
            ->assertSee('192.168.1.185')
            ->assertDontSee('192.168.1.10');
    }

    public function test_dashboard_defaults_to_live_data_mode_in_env_example_and_service(): void
    {
        $envExample = (string) file_get_contents(base_path('.env.example'));
        $this->assertStringContainsString('PES_DASHBOARD_DATA_MODE=live', $envExample);
        $this->assertStringNotContainsString('PES_DASHBOARD_DATA_MODE=mock', $envExample);

        $servicesConfig = (string) file_get_contents(config_path('services.php'));
        $this->assertStringContainsString("env('PES_DASHBOARD_DATA_MODE', 'live')", $servicesConfig);

        config(['services.pes_server' => []]);
        $this->assertTrue(app(\App\Services\PesServerDataService::class)->isLiveMode());
    }

    public function test_admin_can_manage_news_and_active_news_shows_as_public_ticker(): void
    {
        Storage::fake('public');

        $admin = User::factory()->admin()->create();
        $this->actingAs($admin);

        $this->get(route('news'))->assertOk();

        $newsImage = UploadedFile::fake()->image('turnamen.png', 640, 360);

        Livewire::test(NewsManager::class)
            ->set('formTag', 'EVENT')
            ->set('formTitle', 'Turnamen Akhir Pekan PES Reborn')
            ->set('formContent', 'Turnamen Akhir Pekan G442 Dibuka Malam Ini!')
            ->set('formDescription', 'Pendaftaran dibuka untuk seluruh pemain PES 2018 PS3 Indonesia.')
            ->set('imageUpload', $newsImage)
            ->set('formIsActive', true)
            ->call('saveNews')
            ->assertHasNoErrors()
            ->assertSee('Turnamen Akhir Pekan PES Reborn')
            ->assertSee('Turnamen Akhir Pekan G442 Dibuka Malam Ini!');

        $news = ServerNews::firstOrFail();
        $this->assertNotNull($news->image_path);
        Storage::disk('public')->assertExists($news->image_path);

        $this->get(route('home'))
            ->assertOk()
            ->assertSee('Turnamen Akhir Pekan PES Reborn')
            ->assertSee('Pendaftaran dibuka untuk seluruh pemain PES 2018 PS3 Indonesia.')
            ->assertSee('Turnamen Akhir Pekan G442 Dibuka Malam Ini!');

        $this->get(route('public.news'))
            ->assertOk()
            ->assertSee('Turnamen Akhir Pekan PES Reborn');

        $this->get(route('news.image', ['news' => $news->id]))->assertOk();

        Livewire::test(NewsManager::class)
            ->call('toggleActive', $news->id)
            ->assertHasNoErrors();

        $this->get(route('home'))
            ->assertOk()
            ->assertDontSee('Turnamen Akhir Pekan G442 Dibuka Malam Ini!');
    }

    public function test_user_self_service_billing_pricing_qris_and_admin_approval(): void
    {
        Storage::fake('public');

        $superAdmin = User::factory()->superAdmin()->create();
        $admin = User::factory()->admin()->create();

        // Super Admin sets custom prices and uploads QRIS image
        Livewire::actingAs($superAdmin)
            ->test(PsnSubscriptions::class)
            ->call('toggleSettingsPanel')
            ->set('trialHours', 12)
            ->set('adminContact', 'Hubungi WA Admin 0812-9999-8888')
            ->set('price7d', 15000)
            ->set('price30d', 45000)
            ->set('price90d', 120000)
            ->set('paymentNote', 'Scan QRIS lalu tunggu konfirmasi admin.')
            ->set('qrisUpload', UploadedFile::fake()->image('qris.png', 300, 300))
            ->call('saveSettings')
            ->assertHasNoErrors();

        $cfg = BillingConfig::current();
        $this->assertSame(45000, $cfg->price_30d);
        $this->assertNotNull($cfg->qris_image_path);
        Storage::disk('public')->assertExists($cfg->qris_image_path);

        // Public user selects 30d plan -> sees Rp 45.000 automatically, submits order, sees QRIS + pending status
        Livewire::test(PublicBillingCheck::class)
            ->set('orderPsnId', 'pemain_baru_01')
            ->set('selectedPlan', '30d')
            ->assertSee('Rp 45.000')
            ->set('playerNote', 'Transfer a.n. Budi')
            ->call('submitOrder')
            ->assertHasNoErrors()
            ->assertSee('Menunggu Approval Admin')
            ->assertSee(route('billing.qris'));

        $order = BillingOrder::firstOrFail();
        $this->assertSame('pemain_baru_01', $order->psn_id);
        $this->assertSame(45000, $order->amount_idr);
        $this->assertSame(BillingOrder::STATUS_PENDING, $order->status);

        // Regular Admin approves the pending billing order
        Livewire::actingAs($admin)
            ->test(PsnSubscriptions::class)
            ->assertSee($order->order_code)
            ->assertSee('pemain_baru_01')
            ->call('approveOrder', $order->id)
            ->assertHasNoErrors();

        $this->assertSame(BillingOrder::STATUS_APPROVED, $order->fresh()->status);
        $this->assertSame($admin->id, $order->fresh()->reviewed_by);
    }
}
