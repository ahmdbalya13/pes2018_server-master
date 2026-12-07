"""
Single-file real-time error tracker for PES 2018 PS3 LAN Server.

Writes all PS3 protocol error codes (e.g. UQOW108, VZLN128), abnormal
disconnect telemetry, NCL frame/MD5 failures, socket push errors, HTTP 4xx/5xx,
WARNING/ERROR logger records, and Python tracebacks into ONE live-flushed file:
    <log_dir>/error_tracker.log

Also keeps an in-memory per-client ring buffer of recent non-heartbeat RPCs so
every PS3 error automatically dumps the exact preceding packet trail.
"""

from collections import deque
from datetime import datetime
import json
import logging
import os
import re
import sys
import threading
import traceback
from typing import Any, Deque, Dict, Optional


class _ErrorTrackerLoggingHandler(logging.Handler):
    """Forwards Python WARNING/ERROR/CRITICAL log records into ErrorTracker."""

    def __init__(self, tracker: 'ErrorTracker'):
        super().__init__(level=logging.WARNING)
        self.tracker = tracker

    def emit(self, record: logging.LogRecord) -> None:
        try:
            if getattr(record, '_from_error_tracker', False):
                return
            msg = self.format(record)
            self.tracker.log_error(
                category=f"LOG_{record.levelname}",
                message=msg,
                include_context=False,
            )
        except Exception:
            pass


class ErrorTracker:
    """Thread-safe, live-flushed single-file error tracker with per-IP context."""

    def __init__(self, log_dir: str = 'logs', filename: str = 'error_tracker.log', context_size: int = 12):
        self.log_dir = log_dir
        os.makedirs(self.log_dir, exist_ok=True)
        self.log_path = os.path.join(self.log_dir, filename)
        self.context_size = max(1, int(context_size))
        self._lock = threading.Lock()
        self._context: Dict[str, Deque[str]] = {}
        self._hooks_installed = False
        self._log_handler: Optional[_ErrorTrackerLoggingHandler] = None

    def _write_block(self, text: str) -> None:
        with self._lock:
            with open(self.log_path, 'a', encoding='utf-8') as f:
                f.write(text)
                if not text.endswith('\n'):
                    f.write('\n')
                f.flush()

    def record_context(self, client_ip: str, summary: str) -> None:
        """Keep last N events per client IP in RAM; only written to disk if an error fires."""
        if not client_ip:
            client_ip = 'unknown'
        ts = datetime.now().strftime('%H:%M:%S.%f')[:-3]
        line = f"{ts} | {summary}"
        with self._lock:
            dq = self._context.get(client_ip)
            if dq is None:
                dq = deque(maxlen=self.context_size)
                self._context[client_ip] = dq
            dq.append(line)

    def _snapshot_context(self, client_ip: Optional[str]) -> list:
        if not client_ip:
            return []
        with self._lock:
            dq = self._context.get(client_ip)
            return list(dq) if dq else []

    def log_session_start(self, info: str = '') -> None:
        ts = datetime.now().isoformat(timespec='seconds')
        banner = f"\n==================== SERVER START {ts} ====================\n"
        if info:
            banner += f"Info: {info}\n"
        self._write_block(banner)

    def log_session_stop(self) -> None:
        ts = datetime.now().isoformat(timespec='seconds')
        self._write_block(f"==================== SERVER STOP {ts} =====================")

    def log_error(
        self,
        category: str,
        message: str,
        client_ip: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
        exc: Optional[BaseException] = None,
        include_context: bool = True,
        echo: bool = True,
    ) -> None:
        ts = datetime.now().isoformat(timespec='milliseconds')
        lines = [f"[{ts}] [{category}]" + (f" [client={client_ip}]" if client_ip else "") + f" {message}"]

        if details:
            try:
                lines.append("  details: " + json.dumps(details, default=str, ensure_ascii=False))
            except Exception:
                lines.append(f"  details: {details}")

        if exc is not None:
            tb = ''.join(traceback.format_exception(type(exc), exc, exc.__traceback__)).rstrip()
            if tb:
                lines.append("  traceback:")
                for tb_line in tb.splitlines():
                    lines.append("    " + tb_line)

        if include_context and client_ip:
            ctx = self._snapshot_context(client_ip)
            if ctx:
                lines.append(f"  recent_trail ({len(ctx)}):")
                for c in ctx:
                    lines.append(f"    -> {c}")

        block = '\n'.join(lines) + '\n'
        self._write_block(block)
        if echo:
            print(f"[ERROR_TRACKER -> {self.log_path}] {lines[0]}")

    def inspect_incoming_rpc(self, client_ip: str, rpc: Dict[str, Any], wire_size: int) -> None:
        """Record non-heartbeat RPC context and immediately log PS3-reported errors."""
        msgid = str(rpc.get('msgid') or '')
        rqid = rpc.get('rqid')
        if msgid != 'CMD_SEND_HEARTBEAT':
            extra = ''
            if 'room_id' in rpc:
                extra += f" room_id={rpc.get('room_id')}"
            if 'error_code' in rpc and rpc.get('error_code'):
                extra += f" error_code={rpc.get('error_code')}"
            self.record_context(client_ip, f"IN  {msgid} rqid={rqid} ({wire_size}B){extra}")

        err_code = str(rpc.get('error_code') or '').strip()
        if err_code:
            self.log_error(
                category='PS3_CLIENT_ERROR',
                client_ip=client_ip,
                message=f"{msgid} (rqid={rqid}) reported error_code={err_code}",
                details={'msgid': msgid, 'rqid': rqid, 'error_code': err_code, 'rpc': rpc},
            )

        if msgid == 'CMD_SET_CURRENTPLAYER':
            abnormal = str(rpc.get('abnormal_disocn') or 'NO').upper()
            cmd_err = str(rpc.get('cmd_err') or '').strip()
            if abnormal == 'YES' or cmd_err:
                self.log_error(
                    category='PS3_ABNORMAL_DISCON',
                    client_ip=client_ip,
                    message=(
                        f"Previous PS3 abnormal disconnect: cmd_err={cmd_err or '(none)'} "
                        f"kind={rpc.get('discon_kind')} mode={rpc.get('discon_game_mode')}"
                    ),
                    details={
                        'name': rpc.get('name'),
                        'abnormal_disocn': abnormal,
                        'cmd_err': cmd_err,
                        'discon_kind': rpc.get('discon_kind'),
                        'discon_game_mode': rpc.get('discon_game_mode'),
                    },
                    include_context=False,
                )

    def inspect_outgoing_rpc(self, client_ip: str, resp_map: Dict[str, Any], wire_size: int, is_push: bool = False) -> None:
        msgid = str(resp_map.get('msgid') or '')
        rqid = resp_map.get('rqid')
        result = resp_map.get('result')
        if msgid != 'CMD_SEND_HEARTBEAT':
            tag = 'PUSH' if is_push else 'OUT '
            extra = f" result={result}"
            if 'list_num' in resp_map:
                extra += f" list_num={resp_map.get('list_num')}"
            if 'room_id' in resp_map:
                extra += f" room_id={resp_map.get('room_id')}"
            if msgid == 'CMD_REQWATCHL_ROOMPLAYERLIST_NTL' and isinstance(resp_map.get('list_data'), list):
                opts = []
                for item in resp_map['list_data']:
                    if isinstance(item, dict):
                        npid = item.get('npid') if isinstance(item.get('npid'), dict) else {}
                        opts.append(f"{item.get('name')}:{npid.get('opt')!r}")
                if opts:
                    extra += " players=[" + ', '.join(opts) + "]"
            self.record_context(client_ip, f"{tag} {msgid} rqid={rqid} ({wire_size}B){extra}")

        if result not in (None, 'NOERR'):
            self.log_error(
                category='RPC_ERROR_REPLY',
                client_ip=client_ip,
                message=f"{msgid} (rqid={rqid}) returned result={result}",
                details={'msgid': msgid, 'rqid': rqid, 'result': result, 'is_push': is_push},
            )

    def install_global_hooks(self) -> None:
        """Route root logging WARNING+ and uncaught Python/thread exceptions into error_tracker.log."""
        with self._lock:
            if self._hooks_installed:
                return
            self._hooks_installed = True

        handler = _ErrorTrackerLoggingHandler(self)
        handler.setFormatter(logging.Formatter('%(name)s: %(message)s'))
        logging.getLogger().addHandler(handler)
        self._log_handler = handler

        orig_excepthook = sys.excepthook

        def _sys_excepthook(exc_type, exc_val, exc_tb):
            if not issubclass(exc_type, KeyboardInterrupt):
                self.log_error(
                    category='UNCAUGHT_EXCEPTION',
                    message=f"{exc_type.__name__}: {exc_val}",
                    exc=exc_val,
                    include_context=False,
                )
            orig_excepthook(exc_type, exc_val, exc_tb)

        sys.excepthook = _sys_excepthook

        if hasattr(threading, 'excepthook'):
            orig_thread_hook = threading.excepthook

            def _thread_excepthook(args):
                if not issubclass(args.exc_type, SystemExit):
                    tname = getattr(args.thread, 'name', 'unknown')
                    self.log_error(
                        category='THREAD_EXCEPTION',
                        message=f"Thread '{tname}' crashed: {args.exc_type.__name__}: {args.exc_value}",
                        exc=args.exc_value,
                        include_context=False,
                    )
                orig_thread_hook(args)

            threading.excepthook = _thread_excepthook

    def read_recent_entries(self, limit: int = 25) -> list:
        """Read and parse the most recent structured entries from error_tracker.log for dashboard monitoring."""
        limit = max(1, min(int(limit), 200))
        with self._lock:
            if not os.path.exists(self.log_path):
                return []
            try:
                with open(self.log_path, 'r', encoding='utf-8', errors='replace') as f:
                    raw_lines = f.readlines()
            except OSError:
                return []

        header_re = re.compile(r'^\[([^\]]+)\]\s+\[([^\]]+)\](?:\s+\[client=([^\]]+)\])?\s*(.*)$')
        entries = []
        current = None

        for raw in raw_lines:
            line = raw.rstrip('\r\n')
            if not line or line.startswith('====') or line.startswith('Info:'):
                continue
            m = header_re.match(line)
            if m:
                if current is not None:
                    current['raw_trace'] = '\n'.join(current.pop('_lines'))
                    entries.append(current)
                current = {
                    'timestamp': m.group(1),
                    'category': m.group(2),
                    'client_ip': m.group(3) or 'Server Lokal',
                    'message': m.group(4).strip(),
                    '_lines': [line],
                }
            elif current is not None:
                current['_lines'].append(line)

        if current is not None:
            current['raw_trace'] = '\n'.join(current.pop('_lines'))
            entries.append(current)

        entries.reverse()
        return entries[:limit]
