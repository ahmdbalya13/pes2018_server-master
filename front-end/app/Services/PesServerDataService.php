<?php

namespace App\Services;

use Carbon\Carbon;
use Illuminate\Support\Facades\Http;
use PDO;
use Throwable;

class PesServerDataService
{
    protected ?string $resolvedDnsIp = null;

    public function isLiveMode(): bool
    {
        return config('services.pes_server.data_mode', 'live') === 'live';
    }

    public function pollIntervalSeconds(): int
    {
        return max(2, (int) config('services.pes_server.poll_seconds', 3));
    }

    /**
     * Satu pintu sumber IP Primary DNS PS3 untuk seluruh halaman (dashboard, panduan admin, & portal publik).
     */
    public function getPrimaryDnsIp(): string
    {
        if ($this->resolvedDnsIp !== null && $this->resolvedDnsIp !== '') {
            return $this->resolvedDnsIp;
        }

        $overview = $this->getOverview('online');

        return (string) ($overview['server']['lan_ip'] ?? config('services.pes_server.lan_ip', '103.127.133.14'));
    }

    /**
     * Kendalikan daya mesin server Python ('start', 'stop', 'restart') dari website dashboard.
     *
     * @return array{ok: bool, target_state: string, message: string}
     */
    public function controlServerPower(string $action): array
    {
        $action = strtolower(trim($action));
        if (! in_array($action, ['start', 'stop', 'restart'], true)) {
            return [
                'ok' => false,
                'target_state' => 'offline',
                'message' => 'Perintah kontrol daya tidak dikenali.',
            ];
        }

        if (! $this->isLiveMode()) {
            return match ($action) {
                'start' => [
                    'ok' => true,
                    'target_state' => 'online',
                    'message' => 'Server PES 2018 berhasil dinyalakan (Mode Simulasi).',
                ],
                'stop' => [
                    'ok' => true,
                    'target_state' => 'offline',
                    'message' => 'Server PES 2018 telah dimatikan dengan aman (Mode Simulasi).',
                ],
                'restart' => [
                    'ok' => true,
                    'target_state' => 'online',
                    'message' => 'Server PES 2018 berhasil dimulai ulang / restart (Mode Simulasi).',
                ],
            };
        }

        if ($action === 'stop') {
            return $this->stopLiveServer();
        }

        if ($action === 'start') {
            return $this->startLiveServer();
        }

        $stopResult = $this->stopLiveServer();
        if (! $stopResult['ok']) {
            return $stopResult;
        }

        usleep(300_000);
        $startResult = $this->startLiveServer();
        if ($startResult['ok']) {
            $startResult['message'] = 'Server PES 2018 berhasil di-restart dan siap digunakan kembali!';
        }

        return $startResult;
    }

    public function isServerReachable(): bool
    {
        try {
            $resp = Http::timeout(1)
                ->acceptJson()
                ->get($this->apiUrl('/api/admin/status'));

            return $resp->successful();
        } catch (Throwable) {
            return false;
        }
    }

    protected function shouldUseSystemd(): bool
    {
        $driver = strtolower((string) config('services.pes_server.power_driver', 'auto'));
        if ($driver === 'systemd') {
            return true;
        }
        if ($driver === 'process' || PHP_OS_FAMILY === 'Windows') {
            return false;
        }

        $service = (string) config('services.pes_server.systemd_service', 'pes2018');

        return is_file("/etc/systemd/system/{$service}.service");
    }

    /**
     * @return array{ok: bool, target_state: string, message: string}
     */
    protected function stopLiveServer(): array
    {
        if (! $this->isServerReachable()) {
            return [
                'ok' => true,
                'target_state' => 'offline',
                'message' => 'Server PES 2018 sudah dalam kondisi mati.',
            ];
        }

        if ($this->shouldUseSystemd()) {
            $service = escapeshellarg((string) config('services.pes_server.systemd_service', 'pes2018'));
            @exec("sudo -n systemctl stop {$service} 2>&1");
        }

        if ($this->isServerReachable()) {
            try {
                Http::timeout(2)
                    ->acceptJson()
                    ->post($this->apiUrl('/api/admin/power'), [
                        'action' => 'stop',
                        'secret' => (string) config('services.pes_server.secret_key', ''),
                    ]);
            } catch (Throwable) {
                // Server may close socket immediately during shutdown
            }
        }

        for ($i = 0; $i < 12; $i++) {
            usleep(250_000);
            if (! $this->isServerReachable()) {
                return [
                    'ok' => true,
                    'target_state' => 'offline',
                    'message' => 'Mesin server PES 2018 berhasil dimatikan dengan aman.',
                ];
            }
        }

        // Last-resort PID termination if PID file exists
        $pidFile = (string) config('services.pes_server.pid_file', '');
        if ($pidFile !== '' && is_file($pidFile)) {
            $pid = (int) trim((string) @file_get_contents($pidFile));
            if ($pid > 0) {
                if (PHP_OS_FAMILY === 'Windows') {
                    @exec("taskkill /PID {$pid} /F >NUL 2>&1");
                } else {
                    @exec("kill -15 {$pid} >/dev/null 2>&1");
                }
                usleep(400_000);
            }
        }

        if (! $this->isServerReachable()) {
            return [
                'ok' => true,
                'target_state' => 'offline',
                'message' => 'Mesin server PES 2018 berhasil dihentikan.',
            ];
        }

        return [
            'ok' => false,
            'target_state' => 'online',
            'message' => 'Server masih berjalan. Jika di Ubuntu/VPS, pastikan skrip setup_power_ubuntu.sh sudah dijalankan.',
        ];
    }

    /**
     * @return array{ok: bool, target_state: string, message: string}
     */
    protected function startLiveServer(): array
    {
        if ($this->isServerReachable()) {
            return [
                'ok' => true,
                'target_state' => 'online',
                'message' => 'Server PES 2018 sudah menyala.',
            ];
        }

        if ($this->shouldUseSystemd()) {
            $service = escapeshellarg((string) config('services.pes_server.systemd_service', 'pes2018'));
            $out = [];
            $code = 0;
            @exec("sudo -n systemctl start {$service} 2>&1", $out, $code);
            if ($code !== 0) {
                return [
                    'ok' => false,
                    'target_state' => 'offline',
                    'message' => 'Izin systemctl belum aktif. Jalankan "sudo bash back-end/setup_power_ubuntu.sh" satu kali di server Ubuntu.',
                ];
            }
        } else {
            $backendDir = (string) config('services.pes_server.backend_dir', base_path('../back-end'));
            $realBackendDir = realpath($backendDir) ?: $backendDir;
            $entryScript = $realBackendDir.DIRECTORY_SEPARATOR.'core'.DIRECTORY_SEPARATOR.'server.py';

            if (! is_file($entryScript)) {
                return [
                    'ok' => false,
                    'target_state' => 'offline',
                    'message' => 'File back-end/core/server.py tidak ditemukan.',
                ];
            }

            $pythonBin = (string) config('services.pes_server.python_bin', PHP_OS_FAMILY === 'Windows' ? 'python' : 'python3');
            @mkdir($realBackendDir.DIRECTORY_SEPARATOR.'logs', 0775, true);

            if (PHP_OS_FAMILY === 'Windows') {
                $psPython = str_replace("'", "''", $pythonBin);
                $psWorkDir = str_replace("'", "''", $realBackendDir);
                $cmd = 'powershell -NoProfile -NonInteractive -Command "Start-Process -FilePath \''.$psPython.'\' -ArgumentList \'core/server.py\' -WorkingDirectory \''.$psWorkDir.'\' -WindowStyle Hidden"';
                @exec($cmd);
            } else {
                if (function_exists('posix_geteuid') && posix_geteuid() !== 0) {
                    return [
                        'ok' => false,
                        'target_state' => 'offline',
                        'message' => 'Port 53 & 80 membutuhkan izin root di Linux/VPS. Jalankan 1x di terminal VPS: sudo bash back-end/setup_power_ubuntu.sh',
                    ];
                }
                $escapedDir = escapeshellarg($realBackendDir);
                $escapedPy = escapeshellarg($pythonBin);
                @exec("cd {$escapedDir} && nohup {$escapedPy} core/server.py > logs/power_stdout.log 2>&1 </dev/null &");
            }
        }

        for ($i = 0; $i < 16; $i++) {
            usleep(250_000);
            if ($this->isServerReachable()) {
                return [
                    'ok' => true,
                    'target_state' => 'online',
                    'message' => 'Server PES 2018 berhasil dinyalakan dan siap digunakan!',
                ];
            }
        }

        return [
            'ok' => false,
            'target_state' => 'offline',
            'message' => 'Server belum merespons di Port 5739. Di Linux/VPS, jalankan "sudo bash back-end/setup_power_ubuntu.sh" agar panel memiliki izin membuka Port 53 & 80.',
        ];
    }

    /**
     * Ambil ringkasan utama untuk halaman `/dashboard` (ServerOverview).
     *
     * @return array{
     *     server: array<string, mixed>,
     *     stats: array<string, int>,
     *     services: array<int, array<string, mixed>>,
     *     activeRooms: array<int, array<string, mixed>>,
     *     recentAlerts: array<int, array<string, mixed>>
     * }
     */
    public function getOverview(string $mockScenario = 'online'): array
    {
        if (! $this->isLiveMode()) {
            $snapshot = $this->buildMockOverview($mockScenario === 'online');
            $this->resolvedDnsIp = (string) ($snapshot['server']['lan_ip'] ?? '');

            return $snapshot;
        }

        try {
            $response = Http::timeout(2)
                ->acceptJson()
                ->get($this->apiUrl('/api/admin/overview'));

            if (! $response->successful()) {
                $offline = $this->buildOfflineOverviewFromFallback();
                $this->resolvedDnsIp = (string) ($offline['server']['lan_ip'] ?? '');

                return $offline;
            }

            $payload = $response->json() ?? [];
            $live = $this->mapLiveOverviewPayload($payload);
            $this->resolvedDnsIp = (string) ($live['server']['lan_ip'] ?? '');

            return $live;
        } catch (Throwable) {
            $offline = $this->buildOfflineOverviewFromFallback();
            $this->resolvedDnsIp = (string) ($offline['server']['lan_ip'] ?? '');

            return $offline;
        }
    }

    /**
     * Ambil daftar konsol PS3, Room Friendly Match 1v1, dan antrean Quick Match untuk `/lobbies`.
     *
     * @return array{
     *     isServerOnline: bool,
     *     consoles: array<int, array<string, mixed>>,
     *     rooms: array<int, array<string, mixed>>,
     *     quickMatchQueue: array<int, array<string, mixed>>
     * }
     */
    public function getConsolesAndRooms(string $mockScenario = 'active'): array
    {
        if (! $this->isLiveMode()) {
            return $this->buildMockConsolesAndRooms($mockScenario === 'active');
        }

        try {
            $response = Http::timeout(2)
                ->acceptJson()
                ->get($this->apiUrl('/api/admin/consoles'));

            if (! $response->successful()) {
                return [
                    'isServerOnline' => false,
                    'consoles' => [],
                    'rooms' => [],
                    'quickMatchQueue' => [],
                ];
            }

            $data = $response->json() ?? [];

            $consoles = array_map(fn (array $c): array => [
                'pid' => (int) ($c['pid'] ?? 0),
                'name' => (string) ($c['name'] ?? 'PS3'),
                'ip' => (string) ($c['ip'] ?? '-'),
                'nat_label' => (string) ($c['nat_label'] ?? 'Publik Online'),
                'state' => (string) ($c['state'] ?? 'online_menu'),
                'state_label' => (string) ($c['state_label'] ?? 'Aktif di Menu Online'),
                'connected_since' => 'Sesi aktif',
            ], $data['consoles'] ?? []);

            $rooms = array_map(fn (array $r): array => [
                'room_id' => (int) ($r['room_id'] ?? 0),
                'room_name' => (string) ($r['room_name'] ?? 'Friendly Match'),
                'room_mode' => (string) ($r['room_mode'] ?? 'friendly'),
                'lobby_name' => (string) ($r['lobby_name'] ?? 'G442 Friendly 01'),
                'is_locked' => (bool) ($r['is_locked'] ?? false),
                'status' => (string) ($r['status'] ?? 'waiting'),
                'status_label' => (string) ($r['status_label'] ?? 'Menunggu Lawan'),
                'duration' => ($r['status'] ?? 'waiting') === 'playing'
                    ? 'Sesi Laga P2P Aktif ('.($r['game_phase'] ?? 'SETENV').')'
                    : 'Room Terbuka (WAITING)',
                'home' => isset($r['home']) && is_array($r['home']) ? [
                    'name' => (string) ($r['home']['name'] ?? 'Host'),
                    'ip' => (string) ($r['home']['ip'] ?? '-'),
                    'team' => (string) ($r['home']['team'] ?? 'Tim Pilihan PS3'),
                    'is_owner' => true,
                ] : [
                    'name' => 'Menunggu Host',
                    'ip' => '-',
                    'team' => '-',
                    'is_owner' => true,
                ],
                'away' => isset($r['away']) && is_array($r['away']) ? [
                    'name' => (string) ($r['away']['name'] ?? 'Tamu'),
                    'ip' => (string) ($r['away']['ip'] ?? '-'),
                    'team' => (string) ($r['away']['team'] ?? 'Tim Pilihan PS3'),
                    'is_owner' => false,
                ] : null,
            ], $data['rooms'] ?? []);

            $quickMatchQueue = array_map(fn (array $q): array => [
                'name' => (string) ($q['name'] ?? 'PS3'),
                'ip' => (string) ($q['ip'] ?? '-'),
                'waiting_for' => 'Mencari lawan',
            ], $data['quickmatch_queue'] ?? []);

            return [
                'isServerOnline' => true,
                'consoles' => $consoles,
                'rooms' => $rooms,
                'quickMatchQueue' => $quickMatchQueue,
            ];
        } catch (Throwable) {
            return [
                'isServerOnline' => false,
                'consoles' => [],
                'rooms' => [],
                'quickMatchQueue' => [],
            ];
        }
    }

    /**
     * Ambil daftar profil pemain rental dari `/api/profile` (atau mock).
     *
     * @return array<int, array<string, string>>
     */
    public function getProfiles(): array
    {
        if (! $this->isLiveMode()) {
            return $this->buildMockProfiles();
        }

        try {
            $response = Http::timeout(2)
                ->acceptJson()
                ->get($this->apiUrl('/api/profile'));

            if (! $response->successful()) {
                return $this->readFallbackProfilesFromSqlite();
            }

            $rows = $response->json('profiles') ?? [];

            return array_map(fn (array $row): array => [
                'account_name' => (string) ($row['account_name'] ?? ''),
                'display_name' => (string) ($row['display_name'] ?? $row['account_name'] ?? ''),
                'preferred_team' => (string) (($row['preferred_team'] ?? '') !== '' ? $row['preferred_team'] : 'Belum dipilih'),
                'formation' => (string) ($row['formation'] ?? '4-4-2'),
                'updated_at' => $this->formatTimestamp((string) ($row['updated_at'] ?? '')),
            ], $rows);
        } catch (Throwable) {
            return $this->readFallbackProfilesFromSqlite();
        }
    }

    /**
     * Simpan atau perbarui profil pemain ke `/api/profile` saat mode `live`.
     *
     * @param  array{account_name: string, display_name: string, preferred_team: string, formation: string}  $payload
     * @return array{ok: bool, record: array<string, string>, message: string}
     */
    public function saveProfile(array $payload): array
    {
        $record = [
            'account_name' => strtolower($payload['account_name']),
            'display_name' => $payload['display_name'],
            'preferred_team' => $payload['preferred_team'] !== '' ? $payload['preferred_team'] : 'Belum dipilih',
            'formation' => $payload['formation'],
            'updated_at' => 'Baru saja',
        ];

        if (! $this->isLiveMode()) {
            return [
                'ok' => true,
                'record' => $record,
                'message' => "Profil '{$record['display_name']}' berhasil disimpan (Mode Simulasi).",
            ];
        }

        try {
            $response = Http::timeout(3)
                ->acceptJson()
                ->post($this->apiUrl('/api/profile'), [
                    'account_name' => $record['account_name'],
                    'display_name' => $record['display_name'],
                    'preferred_team' => $payload['preferred_team'],
                    'formation' => $record['formation'],
                ]);

            if (! $response->successful()) {
                return [
                    'ok' => false,
                    'record' => $record,
                    'message' => 'Gagal menyimpan ke server Python. Pastikan server utama sedang menyala.',
                ];
            }

            return [
                'ok' => true,
                'record' => $record,
                'message' => "Profil '{$record['display_name']}' berhasil disimpan ke database server.",
            ];
        } catch (Throwable) {
            return [
                'ok' => false,
                'record' => $record,
                'message' => 'Tidak dapat menghubungi server Python (Port 5739 sedang offline).',
            ];
        }
    }

    /**
     * Ambil daftar insiden error terjemahan untuk halaman `/logs`.
     * Jika mode `live` tetapi server Python mati, otomatis jatuh-balik (fallback) membaca file `error_tracker.log` di disk!
     *
     * @return array<int, array<string, mixed>>
     */
    public function getDiagnostics(string $mockScenario = 'incidents'): array
    {
        if (! $this->isLiveMode()) {
            return $mockScenario === 'clean' ? [] : $this->buildMockIncidents();
        }

        $rawEntries = [];

        try {
            $response = Http::timeout(2)
                ->acceptJson()
                ->get($this->apiUrl('/api/admin/logs'), ['limit' => 30]);

            if ($response->successful()) {
                $rawEntries = $response->json('entries') ?? [];
            }
        } catch (Throwable) {
            $rawEntries = $this->readFallbackLogFileFromDisk(30);
        }

        return array_values(array_map(
            fn (array $entry, int $idx): array => $this->translateRawLogEntry($entry, $idx + 1),
            $rawEntries,
            array_keys($rawEntries)
        ));
    }

    /**
     * Kamus tetap kode error PS3 untuk panel kanan `/logs`.
     *
     * @return array<int, array<string, string>>
     */
    public function getErrorDictionary(): array
    {
        $dnsIp = (string) config('services.pes_server.lan_ip', '103.127.133.14');

        return [
            [
                'code' => 'CODE:UQOW108',
                'meaning' => 'Gagal sinkronisasi data Room / lawan saat masuk kamar Friendly Match atau Team Play.',
                'fix' => 'Minta pemain keluar ke menu Online utama, lalu buat atau masuk kembali ke Room secara bergantian.',
            ],
            [
                'code' => 'DNS / Gate Gagal Login',
                'meaning' => 'DNS konsol PS3 belum mengarah ke IP server aktif atau koneksi internet PS3 terputus.',
                'fix' => "Pastikan Primary DNS & Secondary DNS di PS3 diisi {$dnsIp}, lalu coba masuk kembali ke menu Online.",
            ],
            [
                'code' => 'PORT_BIND_ERROR (53 / 80)',
                'meaning' => 'Program server gagal membuka port DNS (53) atau Web NTL (80).',
                'fix' => 'Jalankan "sudo bash back-end/setup_power_ubuntu.sh" di VPS Ubuntu dan pastikan tidak ada layanan lain yang mengunci port 53 atau 80.',
            ],
            [
                'code' => 'PS3_ABNORMAL_DISCON',
                'meaning' => 'Konsol PS3 dimatikan mendadak atau koneksi internet terputus saat masih di dalam lobi.',
                'fix' => 'Tidak berbahaya — server otomatis membersihkan sisa sesi konsol tersebut.',
            ],
        ];
    }

    protected function apiUrl(string $path): string
    {
        $base = rtrim((string) config('services.pes_server.api_url', 'http://127.0.0.1:5739'), '/');

        return $base.'/'.ltrim($path, '/');
    }

    /**
     * @param  array<string, mixed>  $payload
     * @return array<string, mixed>
     */
    protected function mapLiveOverviewPayload(array $payload): array
    {
        $lanIp = (string) ($payload['lan_ip'] ?? config('services.pes_server.lan_ip', '103.127.133.14'));
        $rentalName = (string) ($payload['rental_name'] ?? config('services.pes_server.rental_name', 'PES REBORN SERVER INDONESIA'));
        $dashboardPort = (int) config('services.pes_server.dashboard_port', 8080);
        $uptimeSec = (int) ($payload['uptime_seconds'] ?? 0);
        $modesMap = (array) ($payload['modes_enabled'] ?? []);
        $svcFlags = (array) ($payload['services'] ?? []);
        $rawStats = (array) ($payload['stats'] ?? []);

        $uptimeLabel = $this->formatUptime($uptimeSec);

        $server = [
            'is_online' => true,
            'rental_name' => $rentalName,
            'game_title' => 'Pro Evolution Soccer 2018 (PS3)',
            'game_edition' => 'BLUS31612 • Patch 1.05.02',
            'lan_ip' => $lanIp,
            'secondary_dns' => $lanIp,
            'dashboard_port' => $dashboardPort,
            'gate_port' => (int) ($payload['gate_tcp_port'] ?? 12000),
            'uptime_label' => $uptimeLabel,
            'uptime_phrase' => $this->formatUptimePhrase($uptimeLabel, true),
            'last_checked' => now()->format('H:i:s'),
            'modes' => [
                ['label' => 'Friendly Match (1v1)', 'enabled' => (bool) ($modesMap['friendly_match'] ?? true)],
                ['label' => 'Team Play (Hingga 22p)', 'enabled' => (bool) ($modesMap['team_play'] ?? true)],
                ['label' => 'Quick Match', 'enabled' => (bool) ($modesMap['quick_match'] ?? true)],
                ['label' => 'Division & Competition', 'enabled' => (bool) (($modesMap['online_division'] ?? true) || ($modesMap['online_competition'] ?? true))],
                ['label' => 'Formasi Tersimpan', 'enabled' => (bool) ($modesMap['saved_lineup'] ?? true)],
            ],
        ];

        $waitingRooms = (int) ($rawStats['waiting_rooms'] ?? 0);
        $qmQueue = (int) ($rawStats['quickmatch_queue'] ?? 0);
        $queuedPlayers = isset($rawStats['queued_players'])
            ? (int) $rawStats['queued_players']
            : ($waitingRooms + $qmQueue);

        $stats = [
            'connected_ps3' => (int) ($rawStats['connected_ps3'] ?? 0),
            'active_rooms' => (int) ($rawStats['active_rooms'] ?? 0),
            'waiting_rooms' => $waitingRooms,
            'quickmatch_queue' => $qmQueue,
            'queued_players' => $queuedPlayers,
            'active_matches' => (int) ($rawStats['active_matches'] ?? 0),
            'saved_profiles' => (int) ($rawStats['saved_profiles'] ?? 0),
        ];

        $services = $this->buildServiceCards([
            'dns' => (bool) ($svcFlags['dns'] ?? true),
            'http_ntl' => (bool) ($svcFlags['http_ntl'] ?? true),
            'gate_ncl' => (bool) ($svcFlags['gate_ncl'] ?? true),
            'stun' => (bool) ($svcFlags['stun'] ?? true),
            'internal_api' => true,
        ]);

        $activeRooms = array_map(function (array $rm): array {
            $home = is_array($rm['home'] ?? null) ? $rm['home'] : null;
            $away = is_array($rm['away'] ?? null) ? $rm['away'] : null;

            return [
                'room_id' => (int) ($rm['room_id'] ?? 0),
                'room_name' => (string) ($rm['room_name'] ?? 'Friendly Match'),
                'lobby_name' => (string) ($rm['lobby_name'] ?? 'G442 Friendly 01'),
                'home_player' => $home ? "{$home['name']} ({$home['ip']})" : 'Menunggu Host',
                'away_player' => $away ? "{$away['name']} ({$away['ip']})" : null,
                'status' => (string) ($rm['status'] ?? 'waiting'),
                'status_label' => (string) ($rm['status_label'] ?? 'Menunggu Lawan'),
                'is_locked' => (bool) ($rm['is_locked'] ?? false),
            ];
        }, (array) ($payload['active_rooms'] ?? []));

        $recentLogs = (array) ($payload['recent_logs'] ?? []);
        $recentAlerts = [];
        foreach (array_slice($recentLogs, 0, 3) as $idx => $entry) {
            if (is_array($entry)) {
                $translated = $this->translateRawLogEntry($entry, $idx + 1);
                $recentAlerts[] = [
                    'level' => $translated['severity'] === 'danger' ? 'danger' : 'warning',
                    'time' => $translated['time'],
                    'title' => $translated['title'],
                    'summary' => $translated['plain_cause'],
                ];
            }
        }

        if ($recentAlerts === []) {
            $recentAlerts[] = [
                'level' => 'success',
                'time' => 'Baru saja',
                'title' => 'Server berjalan stabil tanpa catatan gangguan baru',
                'summary' => 'Seluruh komunikasi konsol PS3 dan lobi pertandingan terpantau bersih.',
            ];
        }

        return [
            'server' => $server,
            'stats' => $stats,
            'services' => $services,
            'activeRooms' => $activeRooms,
            'recentAlerts' => $recentAlerts,
        ];
    }

    /**
     * @return array<string, mixed>
     */
    protected function buildOfflineOverviewFromFallback(): array
    {
        $snapshot = $this->buildMockOverview(false);
        $snapshot['stats']['saved_profiles'] = count($this->readFallbackProfilesFromSqlite());

        $diskLogs = $this->readFallbackLogFileFromDisk(2);
        if ($diskLogs !== []) {
            $first = $this->translateRawLogEntry($diskLogs[0], 1);
            $snapshot['recentAlerts'][] = [
                'level' => 'warning',
                'time' => $first['time'],
                'title' => 'Catatan terakhir sebelum server berhenti: '.$first['title'],
                'summary' => $first['plain_cause'],
            ];
        }

        return $snapshot;
    }

    /**
     * Menerjemahkan 1 blok entri mentah `error_tracker.log` menjadi bahasa awam untuk operator.
     *
     * @param  array<string, mixed>  $entry
     * @return array<string, mixed>
     */
    protected function translateRawLogEntry(array $entry, int $seq): array
    {
        $category = strtoupper((string) ($entry['category'] ?? 'LOG_WARNING'));
        $message = (string) ($entry['message'] ?? '');
        $clientIp = (string) ($entry['client_ip'] ?? 'Server Utama');
        $rawTimestamp = (string) ($entry['timestamp'] ?? '-');
        $timestamp = $this->formatTimestamp($rawTimestamp);
        $rawTrace = (string) ($entry['raw_trace'] ?? "[{$rawTimestamp}] [{$category}] {$message}");

        if (str_contains($message, 'UQOW108') || $category === 'PS3_CLIENT_ERROR') {
            preg_match('/(UQOW\d+|VZLN\d+|FDDN\d+)/i', $message, $m);
            $code = isset($m[1]) ? 'CODE:'.strtoupper($m[1]) : 'PS3_CLIENT_ERROR';

            return [
                'id' => 'LIVE-'.$seq,
                'group' => 'ps3_error',
                'severity' => 'danger',
                'severity_label' => 'Perlu Cek PS3',
                'code' => $code,
                'client_ip' => $clientIp,
                'time' => $timestamp,
                'title' => "Konsol PS3 ({$clientIp}) Melaporkan Error {$code}",
                'plain_cause' => 'Terjadi jeda komunikasi ketika konsol PS3 memuat daftar room atau menyinkronkan lawan.',
                'steps' => [
                    'Minta pemain menekan OK di layar PS3 lalu keluar ke menu Online utama.',
                    'Masuk kembali ke Room dan pastikan koneksi internet konsol PS3 stabil.',
                ],
                'raw_trace' => $rawTrace,
            ];
        }

        if ($category === 'PORT_BIND_ERROR') {
            return [
                'id' => 'LIVE-'.$seq,
                'group' => 'network_port',
                'severity' => 'danger',
                'severity_label' => 'Masalah Server',
                'code' => 'PORT_BIND_ERROR',
                'client_ip' => 'Server Utama',
                'time' => $timestamp,
                'title' => 'Salah Satu Port Utama Server Gagal Dibuka',
                'plain_cause' => 'Program server belum dijalankan dengan hak akses root/sudo atau port 53/80 sedang dipakai layanan lain.',
                'steps' => [
                    'Jalankan skrip layanan di VPS: sudo bash back-end/setup_power_ubuntu.sh',
                    'Pastikan tidak ada web server atau DNS stub lain yang mengunci Port 53 dan Port 80.',
                ],
                'raw_trace' => $rawTrace,
            ];
        }

        if ($category === 'PS3_ABNORMAL_DISCON') {
            return [
                'id' => 'LIVE-'.$seq,
                'group' => 'disconnect',
                'severity' => 'warning',
                'severity_label' => 'Peringatan Ringan',
                'code' => 'PS3_ABNORMAL_DISCON',
                'client_ip' => $clientIp,
                'time' => $timestamp,
                'title' => "Konsol PS3 ({$clientIp}) Keluar Mendadak dari Sesi Online",
                'plain_cause' => 'Konsol dimatikan langsung atau koneksi internet pemain sempat terputus tanpa keluar lewat menu game.',
                'steps' => [
                    'Pemain dapat langsung login kembali ke menu Online PES 2018.',
                    'Sesi lama di server sudah dibersihkan otomatis saat koneksi terputus.',
                ],
                'raw_trace' => $rawTrace,
            ];
        }

        return [
            'id' => 'LIVE-'.$seq,
            'group' => 'network_port',
            'severity' => 'warning',
            'severity_label' => 'Catatan Sistem',
            'code' => $category,
            'client_ip' => $clientIp,
            'time' => $timestamp,
            'title' => "Catatan Sistem Server ({$category})",
            'plain_cause' => $message !== '' ? $message : 'Tercatat peringatan teknis pada log server.',
            'steps' => [
                'Pantau halaman Status Server; selama ke-5 lampu layanan berwarna hijau, permainan tetap aman.',
                'Buka detail teknis di bawah jika ingin melaporkan ke teknisi.',
            ],
            'raw_trace' => $rawTrace,
        ];
    }

    /**
     * Fallback pembacaan file `back-end/logs/error_tracker.log` langsung dari disk saat API Python mati.
     *
     * @return array<int, array<string, string>>
     */
    protected function readFallbackLogFileFromDisk(int $limit = 20): array
    {
        $path = (string) config('services.pes_server.error_log_path', '');
        if ($path === '' || ! is_file($path) || ! is_readable($path)) {
            return [];
        }

        $lines = @file($path, FILE_IGNORE_NEW_LINES) ?: [];
        $entries = [];
        $current = null;

        foreach ($lines as $line) {
            if ($line === '' || str_starts_with($line, '====') || str_starts_with($line, 'Info:')) {
                continue;
            }

            if (preg_match('/^\[([^\]]+)\]\s+\[([^\]]+)\](?:\s+\[client=([^\]]+)\])?\s*(.*)$/', $line, $m)) {
                if ($current !== null) {
                    $current['raw_trace'] = implode("\n", $current['_lines']);
                    unset($current['_lines']);
                    $entries[] = $current;
                }
                $current = [
                    'timestamp' => $m[1],
                    'category' => $m[2],
                    'client_ip' => ($m[3] ?? '') !== '' ? $m[3] : 'Server Lokal',
                    'message' => trim($m[4] ?? ''),
                    '_lines' => [$line],
                ];
            } elseif ($current !== null) {
                $current['_lines'][] = $line;
            }
        }

        if ($current !== null) {
            $current['raw_trace'] = implode("\n", $current['_lines']);
            unset($current['_lines']);
            $entries[] = $current;
        }

        return array_slice(array_reverse($entries), 0, max(1, $limit));
    }

    protected function formatUptime(int $seconds): string
    {
        if ($seconds < 60) {
            return 'Baru saja menyala';
        }

        $hours = intdiv($seconds, 3600);
        $minutes = intdiv($seconds % 3600, 60);

        if ($hours > 0) {
            return "{$hours} jam {$minutes} menit";
        }

        return "{$minutes} menit";
    }

    protected function formatUptimePhrase(string $uptimeLabel, bool $isOnline = true): string
    {
        if (! $isOnline) {
            return 'Tidak aktif';
        }

        if (str_starts_with(mb_strtolower($uptimeLabel), 'baru')) {
            return 'Baru saja menyala';
        }

        return "Aktif {$uptimeLabel}";
    }

    protected function formatTimestamp(string $raw): string
    {
        $raw = trim($raw);
        if ($raw === '' || $raw === '-') {
            return '-';
        }

        try {
            $dt = Carbon::parse($raw)->timezone(config('app.timezone', 'Asia/Jakarta'));
            if ($dt->isToday()) {
                return 'Hari ini, '.$dt->format('H:i:s');
            }
            if ($dt->isYesterday()) {
                return 'Kemarin, '.$dt->format('H:i:s');
            }

            return $dt->format('d/m/Y H:i');
        } catch (Throwable) {
            return $raw;
        }
    }

    /**
     * Fallback membaca profil pemain langsung dari SQLite `back-end/data/pes2018_rental.db` saat API Python mati.
     *
     * @return array<int, array<string, string>>
     */
    protected function readFallbackProfilesFromSqlite(): array
    {
        $dbPath = (string) config('services.pes_server.sqlite_path', '');
        if ($dbPath === '' || ! is_file($dbPath) || ! is_readable($dbPath)) {
            return [];
        }

        try {
            $pdo = new PDO('sqlite:'.$dbPath);
            $pdo->setAttribute(PDO::ATTR_ERRMODE, PDO::ERRMODE_EXCEPTION);
            $stmt = $pdo->query('SELECT account_name, display_name, preferred_team, formation, updated_at FROM player_profiles ORDER BY updated_at DESC');
            $rows = $stmt ? $stmt->fetchAll(PDO::FETCH_ASSOC) : [];

            return array_map(fn (array $row): array => [
                'account_name' => (string) ($row['account_name'] ?? ''),
                'display_name' => (string) ($row['display_name'] ?? $row['account_name'] ?? ''),
                'preferred_team' => (string) (($row['preferred_team'] ?? '') !== '' ? $row['preferred_team'] : 'Belum dipilih'),
                'formation' => (string) ($row['formation'] ?? '4-4-2'),
                'updated_at' => $this->formatTimestamp((string) ($row['updated_at'] ?? '')),
            ], $rows);
        } catch (Throwable) {
            return [];
        }
    }

    /**
     * @param  array<string, bool>  $flags
     * @return array<int, array<string, mixed>>
     */
    protected function buildServiceCards(array $flags): array
    {
        $dns = (bool) ($flags['dns'] ?? false);
        $http = (bool) ($flags['http_ntl'] ?? false);
        $gate = (bool) ($flags['gate_ncl'] ?? false);
        $stun = (bool) ($flags['stun'] ?? false);
        $api = (bool) ($flags['internal_api'] ?? false);

        return [
            [
                'key' => 'dns',
                'name' => 'Pengarah Domain (DNS)',
                'port' => 'UDP & TCP 53',
                'description' => 'Mengarahkan domain Konami dari PS3 ke IP server PES 2018.',
                'online' => $dns,
                'status_label' => $dns ? 'Normal' : 'Mati',
            ],
            [
                'key' => 'http_ntl',
                'name' => 'Login Awal PS3 (Web NTL)',
                'port' => 'TCP 80',
                'description' => 'Melayani pemeriksaan GateInfo saat PS3 pertama kali masuk menu Online.',
                'online' => $http,
                'status_label' => $http ? 'Normal' : 'Mati',
            ],
            [
                'key' => 'gate_ncl',
                'name' => 'Gerbang Lobi & Room (Gate)',
                'port' => 'TCP 12000',
                'description' => 'Jalur utama login pemain, Friendly Match, Team Play, Quick Match, Division, & Competition.',
                'online' => $gate,
                'status_label' => $gate ? 'Normal' : 'Mati',
            ],
            [
                'key' => 'stun',
                'name' => 'STUN & GameRelay P2P',
                'port' => 'UDP 3478, 3479 & 5740',
                'description' => 'Mempertemukan koneksi P2P & relay pertandingan 1v1 maupun Team Play antar-PS3.',
                'online' => $stun,
                'status_label' => $stun ? 'Normal' : 'Mati',
            ],
            [
                'key' => 'internal_api',
                'name' => 'Jembatan Data Panel (API)',
                'port' => 'TCP 5739',
                'description' => 'Menghubungkan mesin server Python dengan website dashboard pengelola ini.',
                'online' => $api,
                'status_label' => $api ? 'Terhubung' : 'Putus',
            ],
        ];
    }

    /**
     * @return array<string, mixed>
     */
    protected function buildMockOverview(bool $isOnline): array
    {
        $lanIp = (string) config('services.pes_server.lan_ip', '103.127.133.14');
        $rentalName = (string) config('services.pes_server.rental_name', 'PES REBORN SERVER INDONESIA');
        $dashboardPort = (int) config('services.pes_server.dashboard_port', 8080);

        return [
            'server' => [
                'is_online' => $isOnline,
                'rental_name' => $rentalName,
                'game_title' => 'Pro Evolution Soccer 2018 (PS3)',
                'game_edition' => 'BLUS31612 • Patch 1.05.02',
                'lan_ip' => $lanIp,
                'secondary_dns' => $lanIp,
                'dashboard_port' => $dashboardPort,
                'gate_port' => 12000,
                'uptime_label' => $isOnline ? '4 jam 18 menit' : 'Tidak aktif',
                'uptime_phrase' => $isOnline ? 'Aktif 4 jam 18 menit' : 'Tidak aktif',
                'last_checked' => now()->format('H:i:s'),
                'modes' => [
                    ['label' => 'Friendly Match (1v1)', 'enabled' => true],
                    ['label' => 'Team Play (Hingga 22p)', 'enabled' => true],
                    ['label' => 'Quick Match', 'enabled' => true],
                    ['label' => 'Division & Competition', 'enabled' => true],
                    ['label' => 'Formasi Tersimpan', 'enabled' => true],
                ],
            ],
            'stats' => [
                'connected_ps3' => $isOnline ? 4 : 0,
                'active_rooms' => $isOnline ? 2 : 0,
                'waiting_rooms' => $isOnline ? 1 : 0,
                'quickmatch_queue' => $isOnline ? 1 : 0,
                'queued_players' => $isOnline ? 2 : 0,
                'active_matches' => $isOnline ? 1 : 0,
                'saved_profiles' => 18,
            ],
            'services' => $this->buildServiceCards([
                'dns' => $isOnline,
                'http_ntl' => $isOnline,
                'gate_ncl' => $isOnline,
                'stun' => $isOnline,
                'internal_api' => $isOnline,
            ]),
            'activeRooms' => $isOnline
                ? [
                    [
                        'room_id' => 101,
                        'room_name' => 'G442 Bilik Utama #1',
                        'lobby_name' => 'G442 Friendly 01',
                        'home_player' => 'Bilik-01 (192.168.1.31)',
                        'away_player' => 'Bilik-02 (192.168.1.32)',
                        'status' => 'playing',
                        'status_label' => 'Sedang Bertanding',
                        'is_locked' => false,
                    ],
                    [
                        'room_id' => 102,
                        'room_name' => 'Tantangan Rental Sore',
                        'lobby_name' => 'G442 Friendly 01',
                        'home_player' => 'Bilik-04 (192.168.1.34)',
                        'away_player' => null,
                        'status' => 'waiting',
                        'status_label' => 'Menunggu Lawan (1/2)',
                        'is_locked' => false,
                    ],
                ]
                : [],
            'recentAlerts' => $isOnline
                ? [
                    [
                        'level' => 'success',
                        'time' => 'Baru saja',
                        'title' => 'Pertandingan 1v1 dimulai di Room #101',
                        'summary' => 'Bilik-01 dan Bilik-02 berhasil terhubung lewat jalur P2P LAN.',
                    ],
                    [
                        'level' => 'info',
                        'time' => '12 menit lalu',
                        'title' => 'Konsol PS3 baru masuk ke Lobi Friendly Match',
                        'summary' => 'PS3 dengan IP 192.168.1.34 login sebagai Bilik-04.',
                    ],
                    [
                        'level' => 'warning',
                        'time' => '45 menit lalu',
                        'title' => 'PS3 Bilik-03 keluar mendadak (Sudah Pulih)',
                        'summary' => 'Koneksi sempat terputus karena konsol di-restart, sesi lama sudah dibersihkan otomatis.',
                    ],
                ]
                : [
                    [
                        'level' => 'danger',
                        'time' => 'Sekarang',
                        'title' => 'Tidak dapat menghubungi mesin server PES 2018 (Port 5739)',
                        'summary' => 'Pastikan server utama Python sudah dinyalakan di komputer server dengan hak akses administrator/sudo.',
                    ],
                    [
                        'level' => 'warning',
                        'time' => 'Info Operator',
                        'title' => 'Konsol PS3 tidak bisa masuk menu Online saat server mati',
                        'summary' => 'Pelanggan tetap bisa bermain pertandingan biasa (2 stik di 1 PS3) tanpa gangguan.',
                    ],
                ],
        ];
    }

    /**
     * @return array<string, mixed>
     */
    protected function buildMockConsolesAndRooms(bool $active): array
    {
        if (! $active) {
            return [
                'isServerOnline' => true,
                'consoles' => [],
                'rooms' => [],
                'quickMatchQueue' => [],
            ];
        }

        return [
            'isServerOnline' => true,
            'consoles' => [
                [
                    'pid' => 1001,
                    'name' => 'Bilik-01',
                    'ip' => '192.168.1.31',
                    'nat_label' => 'LAN Langsung (Stabil)',
                    'state' => 'playing',
                    'state_label' => 'Bertanding di Room #101',
                    'connected_since' => '42 menit lalu',
                ],
                [
                    'pid' => 1002,
                    'name' => 'Bilik-02',
                    'ip' => '192.168.1.32',
                    'nat_label' => 'LAN Langsung (Stabil)',
                    'state' => 'playing',
                    'state_label' => 'Bertanding di Room #101',
                    'connected_since' => '39 menit lalu',
                ],
                [
                    'pid' => 1004,
                    'name' => 'Bilik-04',
                    'ip' => '192.168.1.34',
                    'nat_label' => 'LAN Langsung (Stabil)',
                    'state' => 'waiting_room',
                    'state_label' => 'Menunggu Lawan (Room #102)',
                    'connected_since' => '12 menit lalu',
                ],
                [
                    'pid' => 1005,
                    'name' => 'Bilik-05',
                    'ip' => '192.168.1.35',
                    'nat_label' => 'LAN Langsung (Stabil)',
                    'state' => 'quick_match',
                    'state_label' => 'Mencari Lawan Quick Match',
                    'connected_since' => '4 menit lalu',
                ],
            ],
            'rooms' => [
                [
                    'room_id' => 101,
                    'room_name' => 'G442 Bilik Utama #1',
                    'lobby_name' => 'G442 Friendly 01',
                    'is_locked' => false,
                    'status' => 'playing',
                    'status_label' => 'Sedang Bertanding (2/2)',
                    'duration' => 'Sesi Laga P2P Aktif (SETENV)',
                    'home' => [
                        'name' => 'Bilik-01',
                        'ip' => '192.168.1.31',
                        'team' => 'Tim Profil: FC Barcelona',
                        'is_owner' => true,
                    ],
                    'away' => [
                        'name' => 'Bilik-02',
                        'ip' => '192.168.1.32',
                        'team' => 'Tim Profil: Real Madrid',
                        'is_owner' => false,
                    ],
                ],
                [
                    'room_id' => 102,
                    'room_name' => 'Tantangan Rental Sore',
                    'lobby_name' => 'G442 Friendly 01',
                    'is_locked' => false,
                    'status' => 'waiting',
                    'status_label' => 'Menunggu Lawan (1/2)',
                    'duration' => 'Room Terbuka (WAITING)',
                    'home' => [
                        'name' => 'Bilik-04',
                        'ip' => '192.168.1.34',
                        'team' => 'Tim Profil: Manchester United',
                        'is_owner' => true,
                    ],
                    'away' => null,
                ],
                [
                    'room_id' => 103,
                    'room_name' => 'Duel Turnamen Internal',
                    'lobby_name' => 'G442 Friendly 02',
                    'is_locked' => true,
                    'status' => 'waiting',
                    'status_label' => 'Menunggu Lawan (1/2)',
                    'duration' => 'Room Terbuka (WAITING)',
                    'home' => [
                        'name' => 'Pelanggan-VIP',
                        'ip' => '192.168.1.36',
                        'team' => 'Tim Profil: Juventus',
                        'is_owner' => true,
                    ],
                    'away' => null,
                ],
            ],
            'quickMatchQueue' => [
                [
                    'name' => 'Bilik-05',
                    'ip' => '192.168.1.35',
                    'waiting_for' => '45 detik',
                ],
            ],
        ];
    }

    /**
     * @return array<int, array<string, string>>
     */
    protected function buildMockProfiles(): array
    {
        return [
            [
                'account_name' => 'bilik_01',
                'display_name' => 'G442 Bilik 01',
                'preferred_team' => 'FC Barcelona',
                'formation' => '4-3-3',
                'updated_at' => 'Hari ini, 18:40',
            ],
            [
                'account_name' => 'bilik_02',
                'display_name' => 'G442 Bilik 02',
                'preferred_team' => 'Real Madrid',
                'formation' => '4-3-3',
                'updated_at' => 'Hari ini, 18:38',
            ],
            [
                'account_name' => 'bilik_03',
                'display_name' => 'G442 Bilik 03',
                'preferred_team' => 'Manchester United',
                'formation' => '4-2-3-1',
                'updated_at' => 'Hari ini, 17:15',
            ],
            [
                'account_name' => 'bilik_04',
                'display_name' => 'G442 Bilik 04',
                'preferred_team' => 'Juventus',
                'formation' => '4-4-2',
                'updated_at' => 'Hari ini, 16:50',
            ],
            [
                'account_name' => 'andi_pes',
                'display_name' => 'Andi (Member)',
                'preferred_team' => 'Arsenal FC',
                'formation' => '4-2-3-1',
                'updated_at' => 'Kemarin, 21:10',
            ],
            [
                'account_name' => 'rizky_99',
                'display_name' => 'Rizky Pratama',
                'preferred_team' => 'AC Milan',
                'formation' => '4-1-2-1-2',
                'updated_at' => 'Kemarin, 20:05',
            ],
        ];
    }

    /**
     * @return array<int, array<string, mixed>>
     */
    protected function buildMockIncidents(): array
    {
        return [
            [
                'id' => 'ERR-01',
                'group' => 'disconnect',
                'severity' => 'warning',
                'severity_label' => 'Peringatan Ringan',
                'code' => 'PS3_ABNORMAL_DISCON',
                'client_ip' => '192.168.1.33',
                'time' => 'Hari ini, 18:15:22',
                'title' => 'Konsol PS3 (192.168.1.33) Terputus Mendadak dari Lobi',
                'plain_cause' => 'Konsol di Bilik 3 kemungkinan di-restart atau keluar dari game tanpa lewat menu Exit Online.',
                'steps' => [
                    'Cek apakah kabel LAN di konsol IP 192.168.1.33 terpasang rapat.',
                    'Jika pemain sudah selesai menyewa, abaikan pesan ini karena sesi sudah dibersihkan otomatis.',
                ],
                'raw_trace' => "[18:15:22.104] [PS3_ABNORMAL_DISCON] client=192.168.1.33 Socket closed abruptly during room watch\nRecent RPC Trail (192.168.1.33):\n  18:14:50.211 | CMD_ENTER_ROOM room_id=102 -> NOERR\n  18:14:51.008 | CMD_REQWATCHL_ROOMPLAYERLIST_NTL -> pushed 2 entries",
            ],
            [
                'id' => 'ERR-02',
                'group' => 'ps3_error',
                'severity' => 'danger',
                'severity_label' => 'Perlu Cek PS3',
                'code' => 'CODE:UQOW108',
                'client_ip' => '192.168.1.34',
                'time' => 'Hari ini, 16:42:09',
                'title' => 'Layar PS3 Menampilkan Error Kode UQOW108 Saat Masuk Room',
                'plain_cause' => 'Terjadi jeda jaringan (timeout 10 detik) ketika PS3 menerima daftar pemain di dalam kamar tanding.',
                'steps' => [
                    'Minta pemain menekan tombol OK pada pesan error di layar TV PS3.',
                    'Keluar sejenak dari Room, lalu buat Room Friendly Match baru.',
                    'Pastikan switch/kabel LAN bilik tersebut tidak sedang longgar.',
                ],
                'raw_trace' => "[16:42:09.882] [PS3_CLIENT_ERROR] client=192.168.1.34 PutLog telemetry reported CODE:UQOW108\nRecent RPC Trail (192.168.1.34):\n  16:41:58.902 | CMD_GET_ROOMLIST -> 2 rooms\n  16:41:59.440 | CMD_JOIN_ROOM room_id=101 -> COMPOUND (2 chunks)",
            ],
            [
                'id' => 'ERR-03',
                'group' => 'network_port',
                'severity' => 'danger',
                'severity_label' => 'Masalah Server',
                'code' => 'PORT_BIND_ERROR',
                'client_ip' => 'Server Lokal',
                'time' => 'Kemarin, 09:02:11',
                'title' => 'Port 80 Gagal Dibuka Saat Server Pertama Kali Dinyalakan',
                'plain_cause' => 'Program server dijalankan tanpa izin Administrator/sudo, atau ada aplikasi web lain yang mengunci Port 80.',
                'steps' => [
                    'Tutup program server, lalu jalankan ulang menggunakan perintah: sudo python3 core/server.py',
                    'Pastikan dashboard Laravel tetap berjalan di Port 8080 (bukan Port 80).',
                ],
                'raw_trace' => "[09:02:11.015] [PORT_BIND_ERROR] Cannot bind HTTP port 80 without root: PermissionError(13, 'Permission denied')",
            ],
        ];
    }

    /**
     * Ambil pengaturan sistem billing, ringkasan, dan daftar ID PSN (Trial 12 Jam / Langganan / Blacklist).
     *
     * @return array{
     *     isServerOnline: bool,
     *     settings: array<string, mixed>,
     *     summary: array<string, int>,
     *     subscriptions: array<int, array<string, mixed>>
     * }
     */
    public function getSubscriptionsData(): array
    {
        if (! $this->isLiveMode()) {
            return $this->buildMockSubscriptionsData();
        }

        try {
            $response = Http::timeout(2)
                ->acceptJson()
                ->get($this->apiUrl('/api/admin/subscriptions'));

            if (! $response->successful()) {
                return $this->readFallbackSubscriptionsFromSqlite();
            }

            $data = $response->json() ?? [];
            $settings = (array) ($data['settings'] ?? []);
            $summary = (array) ($data['summary'] ?? []);
            $rows = (array) ($data['subscriptions'] ?? []);

            return [
                'isServerOnline' => true,
                'settings' => [
                    'billing_enabled' => (bool) ($settings['billing_enabled'] ?? true),
                    'auto_trial_enabled' => (bool) ($settings['auto_trial_enabled'] ?? true),
                    'trial_hours' => (int) ($settings['trial_hours'] ?? 12),
                    'admin_contact' => (string) ($settings['admin_contact'] ?? 'Hubungi Admin Server untuk aktivasi ID PSN Anda.'),
                ],
                'summary' => [
                    'total' => (int) ($summary['total'] ?? count($rows)),
                    'active' => (int) ($summary['active'] ?? 0),
                    'trial' => (int) ($summary['trial'] ?? 0),
                    'expired' => (int) ($summary['expired'] ?? 0),
                    'blocked' => (int) ($summary['blocked'] ?? 0),
                ],
                'subscriptions' => array_values(array_map(
                    fn (array $row): array => $this->mapSubscriptionRow($row),
                    $rows
                )),
            ];
        } catch (Throwable) {
            return $this->readFallbackSubscriptionsFromSqlite();
        }
    }

    /**
     * Pencarian publik terbatas untuk 1 ID PSN (exact match, case-insensitive).
     * Hanya mengembalikan Nama Akun PSN dan Sisa Waktu tanpa mengekspos IP, catatan, atau daftar akun lain.
     *
     * @return array{psn_id: string, remaining_label: string}|null
     */
    public function lookupPublicPsnBilling(string $queryPsnId): ?array
    {
        $needle = mb_strtolower(trim($queryPsnId));
        if ($needle === '') {
            return null;
        }

        $snapshot = $this->getSubscriptionsData();
        foreach ($snapshot['subscriptions'] as $item) {
            $candidate = trim((string) ($item['psn_id'] ?? ''));
            if ($candidate !== '' && mb_strtolower($candidate) === $needle) {
                return [
                    'psn_id' => $candidate,
                    'remaining_label' => (string) ($item['remaining_label'] ?? '-'),
                ];
            }
        }

        return null;
    }

    /**
     * Kirim aksi kelola langganan ID PSN (`grant`, `block`, `kick`, `delete`, `update_settings`) ke server Python.
     *
     * @param  array<string, mixed>  $payload
     * @return array{ok: bool, message: string, data: array<string, mixed>}
     */
    public function manageSubscription(array $payload): array
    {
        $action = (string) ($payload['action'] ?? '');
        $psnId = trim((string) ($payload['psn_id'] ?? ''));

        if (! $this->isLiveMode()) {
            return [
                'ok' => true,
                'message' => $action === 'update_settings'
                    ? 'Pengaturan billing berhasil disimpan (Mode Simulasi).'
                    : "Aksi '{$action}' untuk ID PSN '{$psnId}' berhasil diterapkan (Mode Simulasi).",
                'data' => $payload,
            ];
        }

        try {
            $response = Http::timeout(3)
                ->acceptJson()
                ->post($this->apiUrl('/api/admin/subscriptions'), $payload);

            if (! $response->successful()) {
                $err = (string) ($response->json('error') ?? 'Gagal memproses permintaan di server Python.');

                return [
                    'ok' => false,
                    'message' => $err,
                    'data' => [],
                ];
            }

            $json = $response->json() ?? [];
            $kicked = (bool) ($json['kicked'] ?? false);

            $msg = match ($action) {
                'grant' => "Langganan ID PSN '{$psnId}' berhasil diaktifkan/diperpanjang.",
                'block' => $kicked
                    ? "ID PSN '{$psnId}' diblokir dan langsung di-kick dari sesi aktif!"
                    : "ID PSN '{$psnId}' berhasil dimasukkan ke daftar blokir.",
                'kick' => $kicked
                    ? "Konsol dengan ID PSN '{$psnId}' berhasil diputus dari server."
                    : "ID PSN '{$psnId}' sedang tidak memiliki koneksi TCP aktif.",
                'delete' => "Data ID PSN '{$psnId}' dihapus dari daftar.",
                'update_settings' => 'Pengaturan sistem billing & trial berhasil diperbarui.',
                default => 'Perubahan berhasil disimpan.',
            };

            return [
                'ok' => true,
                'message' => $msg,
                'data' => $json,
            ];
        } catch (Throwable) {
            return [
                'ok' => false,
                'message' => 'Tidak dapat menghubungi server Python (Port 5739 sedang offline). Nyalakan server utama untuk mengubah akses.',
                'data' => [],
            ];
        }
    }

    /**
     * @param  array<string, mixed>  $row
     * @return array<string, mixed>
     */
    protected function mapSubscriptionRow(array $row): array
    {
        $expiresRaw = $row['expires_at'] ?? null;

        return [
            'psn_id' => (string) ($row['psn_id'] ?? ''),
            'effective_status' => (string) ($row['effective_status'] ?? 'trial'),
            'plan_label' => (string) ($row['plan_label'] ?? 'Trial 12 Jam'),
            'remaining_label' => (string) ($row['remaining_label'] ?? '-'),
            'last_ip' => (string) (($row['last_ip'] ?? '') !== '' ? $row['last_ip'] : '-'),
            'first_seen_at' => $this->formatTimestamp((string) ($row['first_seen_at'] ?? '')),
            'expires_at_formatted' => $expiresRaw ? $this->formatTimestamp((string) $expiresRaw) : 'Tanpa Batas (VIP)',
            'notes' => (string) ($row['notes'] ?? ''),
            'is_online_now' => (bool) ($row['is_online_now'] ?? false),
        ];
    }

    /**
     * @return array{
     *     isServerOnline: bool,
     *     settings: array<string, mixed>,
     *     summary: array<string, int>,
     *     subscriptions: array<int, array<string, mixed>>
     * }
     */
    protected function readFallbackSubscriptionsFromSqlite(): array
    {
        $default = [
            'isServerOnline' => false,
            'settings' => [
                'billing_enabled' => true,
                'auto_trial_enabled' => true,
                'trial_hours' => 12,
                'admin_contact' => 'Hubungi Admin Server untuk aktivasi/perpanjangan langganan ID PSN Anda.',
            ],
            'summary' => ['total' => 0, 'active' => 0, 'trial' => 0, 'expired' => 0, 'blocked' => 0],
            'subscriptions' => [],
        ];

        $dbPath = (string) config('services.pes_server.sqlite_path', '');
        if ($dbPath === '' || ! is_file($dbPath) || ! is_readable($dbPath)) {
            return $default;
        }

        try {
            $pdo = new PDO('sqlite:'.$dbPath);
            $pdo->setAttribute(PDO::ATTR_ERRMODE, PDO::ERRMODE_EXCEPTION);
            $stmt = $pdo->query('SELECT * FROM psn_subscriptions ORDER BY updated_at DESC');
            $rows = $stmt ? $stmt->fetchAll(PDO::FETCH_ASSOC) : [];

            $mapped = [];
            $now = Carbon::now();
            foreach ($rows as $r) {
                $rawStatus = (string) ($r['status'] ?? 'trial');
                $expRaw = $r['expires_at'] ?? null;
                $eff = $rawStatus;
                $remLabel = 'Tanpa Batas (VIP)';

                if ($rawStatus === 'blocked') {
                    $eff = 'blocked';
                    $remLabel = 'Diblokir Admin';
                } elseif ($expRaw) {
                    $expDt = Carbon::parse((string) $expRaw);
                    if ($expDt->lessThanOrEqualTo($now)) {
                        $eff = 'expired';
                        $remLabel = 'Masa aktif habis';
                    } else {
                        $remLabel = 'Aktif s/d '.$expDt->format('d/m H:i');
                    }
                }

                $default['summary']['total']++;
                if (isset($default['summary'][$eff])) {
                    $default['summary'][$eff]++;
                }

                $mapped[] = [
                    'psn_id' => (string) ($r['psn_id'] ?? ''),
                    'effective_status' => $eff,
                    'plan_label' => (string) ($r['plan_label'] ?? ''),
                    'remaining_label' => $remLabel,
                    'last_ip' => (string) (($r['last_ip'] ?? '') !== '' ? $r['last_ip'] : '-'),
                    'first_seen_at' => $this->formatTimestamp((string) ($r['first_seen_at'] ?? '')),
                    'expires_at_formatted' => $expRaw ? $this->formatTimestamp((string) $expRaw) : 'Tanpa Batas (VIP)',
                    'notes' => (string) ($r['notes'] ?? ''),
                    'is_online_now' => false,
                ];
            }

            $default['subscriptions'] = $mapped;

            return $default;
        } catch (Throwable) {
            return $default;
        }
    }

    /**
     * @return array{
     *     isServerOnline: bool,
     *     settings: array<string, mixed>,
     *     summary: array<string, int>,
     *     subscriptions: array<int, array<string, mixed>>
     * }
     */
    protected function buildMockSubscriptionsData(): array
    {
        return [
            'isServerOnline' => true,
            'settings' => [
                'billing_enabled' => true,
                'auto_trial_enabled' => true,
                'trial_hours' => 12,
                'admin_contact' => 'Hubungi WA Admin 0812-XXXX-XXXX dengan menyertakan ID PSN Anda untuk aktivasi langganan.',
            ],
            'summary' => [
                'total' => 4,
                'active' => 1,
                'trial' => 1,
                'expired' => 1,
                'blocked' => 1,
            ],
            'subscriptions' => [
                [
                    'psn_id' => 'linggar_gaming',
                    'effective_status' => 'active',
                    'plan_label' => 'Langganan 30 Hari',
                    'remaining_label' => 'Sisa 26 hari 14 jam',
                    'last_ip' => '192.168.1.31',
                    'first_seen_at' => '01/12/2026 19:00',
                    'expires_at_formatted' => '05/01/2027 19:00',
                    'notes' => 'Member Bulanan (WA: 0812-xxxx-111)',
                    'is_online_now' => true,
                ],
                [
                    'psn_id' => 'pendatang_baru99',
                    'effective_status' => 'trial',
                    'plan_label' => 'Trial 12 Jam',
                    'remaining_label' => 'Sisa 9 jam 40 mnt',
                    'last_ip' => '192.168.1.34',
                    'first_seen_at' => 'Hari ini, 06:20:00',
                    'expires_at_formatted' => 'Hari ini, 18:20:00',
                    'notes' => '',
                    'is_online_now' => true,
                ],
                [
                    'psn_id' => 'budi_pes2018',
                    'effective_status' => 'expired',
                    'plan_label' => 'Trial 12 Jam',
                    'remaining_label' => 'Habis 3 jam lalu',
                    'last_ip' => '192.168.1.38',
                    'first_seen_at' => 'Kemarin, 17:00:00',
                    'expires_at_formatted' => 'Hari ini, 05:00:00',
                    'notes' => 'Trial selesai, menunggu konfirmasi langganan',
                    'is_online_now' => false,
                ],
                [
                    'psn_id' => 'rusuh_quit01',
                    'effective_status' => 'blocked',
                    'plan_label' => 'Diblokir / Blacklist',
                    'remaining_label' => 'Diblokir Admin',
                    'last_ip' => '192.168.1.45',
                    'first_seen_at' => '05/12/2026 20:10',
                    'expires_at_formatted' => '-',
                    'notes' => 'Sering sengaja putus koneksi saat kalah',
                    'is_online_now' => false,
                ],
            ],
        ];
    }

    /**
     * Ambil ringkasan publik lintas 5 mode online untuk halaman `/statistik` (tanpa login).
     * Tidak pernah mengekspos alamat IP, catatan billing, atau kredensial.
     *
     * @return array<string, mixed>
     */
    public function getPublicSummary(string $searchQuery = '', int $limit = 20): array
    {
        $q = trim($searchQuery);
        $lim = max(1, min($limit, 50));

        if (! $this->isLiveMode()) {
            return $this->buildMockPublicSummary($q);
        }

        try {
            $resp = Http::timeout(2)
                ->acceptJson()
                ->get($this->apiUrl('/api/public/summary'), [
                    'q' => $q,
                    'limit' => $lim,
                ]);

            if ($resp->successful()) {
                $data = $resp->json() ?? [];
                $data['source'] = 'live';
                $data['server_online'] = (bool) ($data['server_online'] ?? true);

                return $data;
            }
        } catch (Throwable) {
            // Fall back to direct read-only SQLite summary
        }

        return $this->readFallbackPublicSummaryFromSqlite($q, $lim);
    }

    /**
     * @return array<string, mixed>
     */
    protected function readFallbackPublicSummaryFromSqlite(string $searchQuery = '', int $limit = 20): array
    {
        $qLow = strtolower(trim($searchQuery));
        $empty = [
            'generated_at' => Carbon::now()->toIso8601String(),
            'server_online' => false,
            'source' => 'sqlite_fallback',
            'totals' => [
                'registered_players' => 0,
                'online_now' => 0,
                'total_matches' => 0,
                'by_mode' => [
                    'online_divisions' => 0,
                    'quick_match' => 0,
                    'friendly' => 0,
                    'online_competition' => 0,
                    'teamplay' => 0,
                ],
            ],
            'divisions_leaderboard' => [],
            'competitions' => ['complg' => [], 'compev' => []],
            'teamplay_leaderboard' => [],
            'recent_matches' => [],
            'player_detail' => null,
        ];

        $dbPath = (string) config('services.pes_server.sqlite_path', '');
        if ($dbPath === '' || ! is_file($dbPath)) {
            return $empty;
        }

        try {
            $pdo = new PDO('sqlite:'.$dbPath);
            $pdo->setAttribute(PDO::ATTR_ERRMODE, PDO::ERRMODE_EXCEPTION);

            $safeAll = function (string $sql, array $params = []) use ($pdo): array {
                try {
                    $st = $pdo->prepare($sql);
                    $st->execute($params);

                    return $st->fetchAll(PDO::FETCH_ASSOC) ?: [];
                } catch (Throwable) {
                    return [];
                }
            };

            $safeScalar = function (string $sql, array $params = [], int $default = 0) use ($pdo): int {
                try {
                    $st = $pdo->prepare($sql);
                    $st->execute($params);
                    $val = $st->fetchColumn();

                    return $val !== false && $val !== null ? (int) $val : $default;
                } catch (Throwable) {
                    return $default;
                }
            };

            $nameMap = [];
            foreach ($safeAll('SELECT pid, psn_id FROM psn_pid_bindings') as $r) {
                if ((int) $r['pid'] > 0 && ! empty($r['psn_id'])) {
                    $nameMap[(int) $r['pid']] = (string) $r['psn_id'];
                }
            }
            foreach ($safeAll('SELECT pid, player_name FROM division_seasons') as $r) {
                $pid = (int) $r['pid'];
                if ($pid > 0 && ! isset($nameMap[$pid]) && ! empty($r['player_name'])) {
                    $nameMap[$pid] = (string) $r['player_name'];
                }
            }

            $divMatches = $safeScalar('SELECT COUNT(DISTINCT match_id) FROM division_match_history');
            $qmMatches = $safeScalar('SELECT COUNT(*) FROM quickmatch_history');
            $frMatches = $safeScalar('SELECT COUNT(*) FROM friendly_match_history');
            $compMatches = $safeScalar('SELECT COUNT(*) FROM complg_matches');
            $tpMatches = $safeScalar('SELECT COUNT(DISTINCT match_id) FROM tp_match_history WHERE match_id > 0');

            $empty['totals'] = [
                'registered_players' => max(count($nameMap), $safeScalar('SELECT COUNT(*) FROM player_profiles')),
                'online_now' => 0,
                'total_matches' => $divMatches + $qmMatches + $frMatches + $compMatches + $tpMatches,
                'by_mode' => [
                    'online_divisions' => $divMatches,
                    'quick_match' => $qmMatches,
                    'friendly' => $frMatches,
                    'online_competition' => $compMatches,
                    'teamplay' => $tpMatches,
                ],
            ];

            $divBoard = [];
            $rank = 0;
            foreach ($safeAll('SELECT pid, player_name, division, max_division, rating, manner, total_wins, total_draws, total_losses, total_goals, total_lost_goals, cont_win_max, season_points FROM division_seasons ORDER BY rating DESC, total_wins DESC, pid ASC') as $r) {
                $rank++;
                $pid = (int) $r['pid'];
                $pname = $nameMap[$pid] ?? (string) ($r['player_name'] ?: "PS3_{$pid}");
                if ($qLow !== '' && ! str_contains(strtolower($pname), $qLow)) {
                    continue;
                }
                $w = (int) $r['total_wins'];
                $d = (int) $r['total_draws'];
                $l = (int) $r['total_losses'];
                $g = (int) $r['total_goals'];
                $ga = (int) $r['total_lost_goals'];
                $divBoard[] = [
                    'rank' => $rank,
                    'pid' => $pid,
                    'name' => $pname,
                    'division' => (string) ($r['division'] ?: 'D12'),
                    'max_division' => (string) ($r['max_division'] ?: 'D12'),
                    'rating' => (int) ($r['rating'] ?: 400),
                    'manner' => (string) ($r['manner'] ?: 'A'),
                    'wins' => $w,
                    'draws' => $d,
                    'losses' => $l,
                    'matches' => $w + $d + $l,
                    'goals' => $g,
                    'lost_goals' => $ga,
                    'goal_diff' => $g - $ga,
                    'cont_win_max' => (int) ($r['cont_win_max'] ?? 0),
                    'season_points' => (int) ($r['season_points'] ?? 0),
                ];
                if (count($divBoard) >= $limit) {
                    break;
                }
            }
            $empty['divisions_leaderboard'] = $divBoard;

            return $empty;
        } catch (Throwable) {
            return $empty;
        }
    }

    /**
     * @return array<string, mixed>
     */
    protected function buildMockPublicSummary(string $searchQuery = ''): array
    {
        $qLow = strtolower(trim($searchQuery));
        $divBoard = [
            ['rank' => 1, 'pid' => 10101, 'name' => 'linggar_gaming', 'division' => 'D3', 'max_division' => 'D2', 'rating' => 785, 'manner' => 'AAA', 'wins' => 18, 'draws' => 4, 'losses' => 3, 'matches' => 25, 'goals' => 52, 'lost_goals' => 21, 'goal_diff' => 31, 'cont_win_max' => 6, 'season_points' => 2140],
            ['rank' => 2, 'pid' => 10102, 'name' => 'garuda_pro18', 'division' => 'D4', 'max_division' => 'D4', 'rating' => 690, 'manner' => 'AA', 'wins' => 14, 'draws' => 5, 'losses' => 6, 'matches' => 25, 'goals' => 41, 'lost_goals' => 29, 'goal_diff' => 12, 'cont_win_max' => 4, 'season_points' => 1680],
        ];
        if ($qLow !== '') {
            $divBoard = array_values(array_filter($divBoard, fn (array $r): bool => str_contains(strtolower($r['name']), $qLow)));
        }

        return [
            'generated_at' => Carbon::now()->toIso8601String(),
            'server_online' => true,
            'source' => 'mock',
            'totals' => [
                'registered_players' => 24,
                'online_now' => 4,
                'total_matches' => 68,
                'by_mode' => [
                    'online_divisions' => 25,
                    'quick_match' => 14,
                    'friendly' => 12,
                    'online_competition' => 9,
                    'teamplay' => 8,
                ],
            ],
            'divisions_leaderboard' => $divBoard,
            'competitions' => [
                'complg' => [
                    [
                        'compe_id' => 1,
                        'compe_name' => 'G442 LAN Cup',
                        'status' => 'STARTED',
                        'is_pre_end' => 'NO',
                        'playoff_round' => 'NONE',
                        'champion_name' => '',
                        'player_count' => 8,
                        'match_count' => 9,
                        'standings' => [
                            ['rank' => 1, 'pid' => 10101, 'name' => 'linggar_gaming', 'team_name' => 'REAL MADRID', 'wins' => 3, 'draws' => 0, 'losses' => 0, 'points' => 9, 'goals' => 8, 'lost_goals' => 2],
                            ['rank' => 2, 'pid' => 10102, 'name' => 'garuda_pro18', 'team_name' => 'FC BARCELONA', 'wins' => 2, 'draws' => 0, 'losses' => 1, 'points' => 6, 'goals' => 5, 'lost_goals' => 4],
                        ],
                        'top_scorers' => [
                            ['pid' => 10101, 'name' => 'linggar_gaming', 'team_name' => 'REAL MADRID', 'goals' => 8],
                        ],
                        'top_assists' => [
                            ['pid' => 10101, 'name' => 'linggar_gaming', 'team_name' => 'REAL MADRID', 'assists' => 4],
                        ],
                    ],
                ],
                'compev' => [
                    ['compe_id' => 101, 'compe_name' => 'G442 Online Challenge Cup', 'compe_mode' => 'ONLINE_CHALLENGE', 'status' => 'STARTED', 'entry_count' => 5, 'clear_match_num' => 3, 'clear_win_point' => 4],
                ],
            ],
            'teamplay_leaderboard' => [
                ['rank' => 1, 'pid' => 10101, 'name' => 'linggar_gaming', 'best_position' => 'CF', 'position_rating' => 560, 'position_matches' => 6, 'role_rating' => 520, 'role_matches' => 6],
            ],
            'recent_matches' => [
                ['mode_key' => 'online_divisions', 'mode_label' => 'Online Divisions', 'home_name' => 'linggar_gaming', 'away_name' => 'garuda_pro18', 'home_score' => 3, 'away_score' => 1, 'played_at' => Carbon::now()->subMinutes(12)->timestamp, 'reason' => 'NORMAL_END'],
            ],
            'player_detail' => $divBoard !== [] && $qLow !== '' ? [
                'pid' => $divBoard[0]['pid'],
                'name' => $divBoard[0]['name'],
                'division' => $divBoard[0]['division'],
                'max_division' => $divBoard[0]['max_division'],
                'rating' => $divBoard[0]['rating'],
                'manner' => $divBoard[0]['manner'],
                'gp' => 14500,
                'divisions' => ['matches' => $divBoard[0]['matches'], 'wins' => $divBoard[0]['wins'], 'draws' => $divBoard[0]['draws'], 'losses' => $divBoard[0]['losses'], 'goals' => $divBoard[0]['goals'], 'lost_goals' => $divBoard[0]['lost_goals']],
                'quickmatch' => ['matches' => 5, 'wins' => 3, 'draws' => 1, 'losses' => 1],
                'friendly' => ['matches' => 4, 'wins' => 2, 'draws' => 1, 'losses' => 1],
                'teamplay' => ['matches' => 6, 'position_rating' => 560, 'role_rating' => 520],
                'competition' => ['entries' => 1, 'wins' => 3, 'goals' => 8],
            ] : null,
        ];
    }
}
