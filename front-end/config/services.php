<?php

return [

    /*
    |--------------------------------------------------------------------------
    | Third Party Services
    |--------------------------------------------------------------------------
    |
    | This file is for storing the credentials for third party services such
    | as Resend, Postmark, AWS, and more. This file provides the de facto
    | location for this type of information, allowing packages to have
    | a conventional file to locate the various service credentials.
    |
    */

    'postmark' => [
        'key' => env('POSTMARK_API_KEY'),
    ],

    'resend' => [
        'key' => env('RESEND_API_KEY'),
    ],

    'ses' => [
        'key' => env('AWS_ACCESS_KEY_ID'),
        'secret' => env('AWS_SECRET_ACCESS_KEY'),
        'region' => env('AWS_DEFAULT_REGION', 'us-east-1'),
    ],

    'slack' => [
        'notifications' => [
            'bot_user_oauth_token' => env('SLACK_BOT_USER_OAUTH_TOKEN'),
            'channel' => env('SLACK_BOT_USER_DEFAULT_CHANNEL'),
        ],
    ],

    'pes_server' => [
        'data_mode' => env('PES_DASHBOARD_DATA_MODE', 'live'),
        'api_url' => rtrim((string) env('PES_SERVER_API_URL', 'http://127.0.0.1:5739'), '/'),
        'lan_ip' => env('PES_SERVER_LAN_IP', '103.127.133.14'),
        'rental_name' => env('PES_RENTAL_NAME', 'PES REBORN SERVER INDONESIA'),
        'dashboard_port' => (int) env('PES_DASHBOARD_PORT', 8080),
        'poll_seconds' => max(2, (int) env('PES_POLL_INTERVAL_SECONDS', 3)),
        'error_log_path' => env('PES_ERROR_LOG_PATH', base_path('../back-end/logs/error_tracker.log')),
        'sqlite_path' => env('PES_SQLITE_PATH', base_path('../back-end/data/pes2018_rental.db')),
        'secret_key' => env('PES_SERVER_SECRET', 'g442-pes2018-ps3-local-server'),
        'power_driver' => env('PES_POWER_DRIVER', 'auto'),
        'systemd_service' => env('PES_SYSTEMD_SERVICE', 'pes2018'),
        'python_bin' => env('PES_PYTHON_BIN', PHP_OS_FAMILY === 'Windows' ? 'python' : 'python3'),
        'backend_dir' => env('PES_BACKEND_DIR', base_path('../back-end')),
        'pid_file' => env('PES_PID_FILE', base_path('../back-end/logs/server.pid')),
    ],

];
