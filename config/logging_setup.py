"""
Central logging for the PES 2018 (PS3) local server.

setup_logging() sends every log record to:
  - logs/pes_server.log : all records (INFO and above), rotated at 5 MB x 5 files
  - logs/error.log      : WARNING and above only, so problems are easy to find
  - the console

Each line carries an error code (or '-' for normal records) and the exact source
location of the call:

    2026-12-06 15:04:11,201 WARNING [NCL-001] PES2018_NCL core/ncl_rpc_handlers.py:1563 handle_rpc() - UNHANDLED NCL RPC ...

Uncaught exceptions (main thread and worker threads) are logged as SYS-001 with the
full traceback, which shows every file and line involved.

Use log_error() for anything that is a problem, so the code and location are recorded:

    log_error(logger, 'DNS-002', "Upstream DNS error for %s: %s", qname, exc, level=logging.WARNING)
"""

import logging
import logging.handlers
import os
import sys
import threading
import traceback

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

LOG_FORMAT = (
    '%(asctime)s %(levelname)-7s [%(error_code)s] %(name)s '
    '%(location)s - %(message)s'
)

# Error code catalog. Every code passed to log_error() should be listed here.
ERROR_CODES = {
    # System
    'SYS-001': 'Uncaught exception (main thread or worker thread); traceback attached.',
    'SRV-001': 'A server port could not be bound (in use, or root/admin rights needed).',
    # HTTP (core/server.py: NTL, WEB_API, admin API)
    'HTTP-001': 'POST body is not valid JSON on a JSON API path.',
    'HTTP-002': 'Request for an unknown HTTP path (answered 404).',
    'HTTP-003': 'WEB_API msgid answered without the NCL dispatcher (generic NOERR).',
    # Gate TCP 12000 (core/gate_server.py)
    'GATE-001': 'Unexpected error while serving a PS3 connection; traceback attached.',
    'GATE-002': 'TLS handshake failed (only with --gate-tls).',
    'GATE-003': 'Could not deliver a push to another PS3 (socket closed or broken).',
    'GATE-004': 'NCL frame MD5 checksum mismatch.',
    'GATE-005': 'NCL frame could not be decrypted/parsed into an RPC map.',
    'GATE-006': 'Non-NCL data received on the gate port (TLS/HTTP probe or garbage).',
    # NCL RPC dispatcher (core/ncl_rpc_handlers.py)
    'NCL-001': 'Unhandled RPC msgid: replied with a generic NOERR, a real handler may be needed.',
    'NCL-002': 'The PS3 reported its own error code (e.g. CMD_LEAVE_ROOM error_code VZLN128): '
               'it rejected a reply or push sent to it just before.',
    'NCL-003': 'A nested struct in a PS3 request (e.g. game_env) was incomplete; missing fields kept old values.',
    # DNS (network/dns_server.py)
    'DNS-001': 'Malformed DNS packet received.',
    'DNS-002': 'Upstream DNS forward failed (timeout or network error).',
    'DNS-003': 'Could not send a DNS reply to the client.',
    # STUN (network/stun_server.py)
    'STUN-001': 'Ignored a packet that is not a valid STUN Binding Request.',
    'STUN-002': 'Error while handling a STUN packet; traceback attached.',
    # Stage 1 traffic probe (pes_analyzer.py)
    'PROBE-001': 'Probe could not open a port (already in use or needs root/admin).',
    'PROBE-002': 'Probe failed to read from a client connection.',
}

_configured = False
_config_lock = threading.Lock()


def _short_path(path: str) -> str:
    """Return path relative to the repository root with '/' separators (absolute if outside it)."""
    try:
        rel = os.path.relpath(path, _REPO_ROOT)
        if not rel.startswith('..'):
            path = rel
    except ValueError:  # different drive on Windows
        pass
    return path.replace(os.sep, '/')


class _ContextFilter(logging.Filter):
    """
    Add the fields used by LOG_FORMAT to every record.

    error_code: the code given via log_error(), or '-' for normal records.
    location:   'path/relative/to/repo.py:LINE func()' of the logging call. When the record
                carries an exception, ' <- raised at file:LINE func()' (innermost frame) is
                appended; for SYS-001 only the raise site is shown, since the call site is
                the exception hook itself.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        """Fill in error_code and location; never drops a record."""
        if not getattr(record, 'error_code', None):
            record.error_code = '-'
        location = f"{_short_path(record.pathname)}:{record.lineno} {record.funcName}()"
        tb = record.exc_info[2] if record.exc_info else None
        if tb is not None:
            frame = traceback.extract_tb(tb)[-1]
            raised_at = f"{_short_path(frame.filename)}:{frame.lineno} {frame.name}()"
            location = raised_at if record.error_code == 'SYS-001' else f"{location} <- raised at {raised_at}"
        record.location = location
        return True


def log_error(logger: logging.Logger, code: str, msg: str, *args, level: int = logging.ERROR, exc_info=False) -> None:
    """
    Log a problem with an error code; the location recorded is the caller's line.

    Args:
        logger: Logger of the calling module.
        code: Key from ERROR_CODES (e.g. 'GATE-001').
        msg: %-style message.
        *args: Values for msg.
        level: logging.WARNING or logging.ERROR (default).
        exc_info: True (or an exception) to append the traceback.
    """
    if code not in ERROR_CODES:
        logger.warning("Unknown error code %s used (add it to ERROR_CODES)", code,
                       extra={'error_code': code}, stacklevel=2)
    logger.log(level, msg, *args, exc_info=exc_info, extra={'error_code': code}, stacklevel=2)


def _log_uncaught(exc_type, exc_value, exc_tb) -> None:
    """sys.excepthook: log uncaught exceptions as SYS-001 (Ctrl+C is passed through)."""
    if issubclass(exc_type, KeyboardInterrupt):
        sys.__excepthook__(exc_type, exc_value, exc_tb)
        return
    logging.getLogger('PES2018').critical(
        "Uncaught exception: %s", exc_value,
        exc_info=(exc_type, exc_value, exc_tb), extra={'error_code': 'SYS-001'},
    )


def _log_uncaught_thread(args) -> None:
    """threading.excepthook: log uncaught worker-thread exceptions as SYS-001."""
    if args.exc_type is SystemExit:
        return
    thread_name = args.thread.name if args.thread else '?'
    logging.getLogger('PES2018').critical(
        "Uncaught exception in thread %s: %s", thread_name, args.exc_value,
        exc_info=(args.exc_type, args.exc_value, args.exc_traceback), extra={'error_code': 'SYS-001'},
    )


def setup_logging(log_dir: str = 'logs', level: int = logging.INFO, console: bool = True) -> None:
    """
    Configure the root logger once per process (later calls do nothing).

    Args:
        log_dir: Directory for pes_server.log and error.log (created if missing).
        level: Minimum level written to pes_server.log and the console.
        console: Also print records to the terminal.
    """
    global _configured
    with _config_lock:
        if _configured:
            return
        os.makedirs(log_dir, exist_ok=True)
        formatter = logging.Formatter(LOG_FORMAT)
        context = _ContextFilter()

        main_file = logging.handlers.RotatingFileHandler(
            os.path.join(log_dir, 'pes_server.log'), maxBytes=5 * 1024 * 1024, backupCount=5, encoding='utf-8',
        )
        main_file.setLevel(level)

        error_file = logging.handlers.RotatingFileHandler(
            os.path.join(log_dir, 'error.log'), maxBytes=5 * 1024 * 1024, backupCount=5, encoding='utf-8',
        )
        error_file.setLevel(logging.WARNING)

        handlers = [main_file, error_file]
        if console:
            stream = logging.StreamHandler()
            stream.setLevel(level)
            handlers.append(stream)

        root = logging.getLogger()
        root.setLevel(min(level, logging.WARNING))
        for handler in handlers:
            handler.setFormatter(formatter)
            handler.addFilter(context)
            root.addHandler(handler)

        sys.excepthook = _log_uncaught
        threading.excepthook = _log_uncaught_thread
        _configured = True
