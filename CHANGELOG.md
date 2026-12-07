# Changelog

## [1.1.0] - 2026-12-07

### Fixed
- **Quick Match (`OC_QUICK`) P2P Matchmaking (`core/ncl_rpc_handlers.py`)**:
  - Updated `CMD_GET_GAMERELAY` to return `game_sycom: "P2P"` without a `gamerelay` object (matching live community server behavior and resolving `EYRH1835` timeouts).
  - Updated `CMD_START_MATCHING` to push `CMD_WATCH_MATCHING` sequentially (`FOUND` then `FINISH`) using each peer's `start_matching_rqid` (`watch_matching_rqid` defaults to `None`).
  - Added `CMD_SET_GAMERELAY_CHECK_RES` handler to synchronize both Quick Match peers and push `CMD_WATCH_GAMERELAY_CHECK_RES` (`error_code: "NOERR"`).
  - Kept `CMD_GET_SERVER_ENV` `KeyExchangeEncryptionKey` scoped to Friendly Match (`room_id`) while Quick Match uses standard `proto_opt`.
- **Tests (`tests/verify_pes2018.py`)**:
  - Expanded `test_quick_match_end_to_end_and_isolation_from_friendly_match` to verify `FOUND` -> `FINISH` pushes, `CMD_GET_GAMERELAY`, `CMD_GET_SERVER_ENV`, and `CMD_SET_GAMERELAY_CHECK_RES` -> `CMD_WATCH_GAMERELAY_CHECK_RES`.

---

## [1.0.0] - 2025-01-05

### Added
- **English**: Initial server implementation with Team Play Lobby functionality
- **Български**: Първоначална имплементация на сървъра с функционалност за Team Play Lobby

- **English**: WordPress authentication integration
- **Български**: Интеграция с WordPress за автентикация

- **English**: DNS and STUN server implementations
- **Български**: Имплементация на DNS и STUN сървъри

### Changed
- **English**: Improved server architecture documentation
- **Български**: Подобрена документация за архитектурата на сървъра

- **English**: Updated README.md with detailed component integration
- **Български**: Обновен README.md с подробна информация за интеграцията на компонентите

### Fixed
- **English**: Resolved authentication issues with WordPress database
- **Български**: Решени проблеми с автентикацията към WordPress базата данни

- **English**: Fixed NAT traversal issues in STUN implementation
- **Български**: Решени проблеми с NAT traversal в STUN имплементацията

---

## [0.9.0] - 2025-01-04

### Added
- **English**: Initial server framework implementation
- **Български**: Първоначална имплементация на сървърната рамка

- **English**: Basic lobby management system
- **Български**: Основна система за управление на лобита

### Changed
- **English**: Improved network packet handling
- **Български**: Подобрена обработка на мрежовите пакети

### Fixed
- **English**: Resolved connection stability issues
- **Български**: Решени проблеми със стабилността на връзките

---

## [0.8.0] - 2025-01-03

### Added
- **English**: Initial authentication system
- **Български**: Първоначална система за автентикация

- **English**: Basic match coordination system
- **Български**: Основна система за координация на мачове

### Changed
- **English**: Improved server logging system
- **Български**: Подобрена система за логване на сървъра

### Fixed
- **English**: Resolved memory leaks in network manager
- **Български**: Решени проблеми с изтичане на памет в мрежовия мениджър

---

## [0.7.0] - 2025-01-02

### Added
- **English**: Initial network infrastructure implementation
- **Български**: Първоначална имплементация на мрежовата инфраструктура

- **English**: Basic packet decoding system
- **Български**: Основна система за декодиране на пакети

### Changed
- **English**: Improved server configuration system
- **Български**: Подобрена система за конфигурация на сървъра

### Fixed
- **English**: Resolved DNS resolution issues
- **Български**: Решени проблеми с DNS резолюцията


missing olderer 2024 logs/липсват стари записи от 20240-та...