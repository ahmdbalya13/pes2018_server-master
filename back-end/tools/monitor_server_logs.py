#!/usr/bin/env python3
"""Read-only live viewer for the PES server's existing runtime log files.

This utility does not start the server, bind sockets, or modify log contents.
Run from any working directory with:
    python tools/monitor_server_logs.py
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import TextIO


BACKEND_DIR = Path(__file__).resolve().parents[1]
DEFAULT_LOG_DIR = BACKEND_DIR / "logs"
LOG_NAMES = (
    "pes_server.log",
    "error_tracker.log",
    "gate_12000_packets.jsonl",
    "ntl_http_requests.jsonl",
    "stun_requests.jsonl",
    "gamerelay_3479_packets.jsonl",
)


def render_line(name: str, line: str, json_pretty: bool) -> str:
    """Format one line while preserving raw text if it is not valid JSON."""
    if json_pretty and name.endswith(".jsonl"):
        try:
            record = json.loads(line)
        except (json.JSONDecodeError, TypeError):
            return f"[{name}] {line}"
        timestamp = record.get("timestamp", "")
        event = record.get("event") or record.get("msgid") or record.get("category") or "event"
        client = record.get("client_ip") or record.get("ip") or ""
        details = json.dumps(record, ensure_ascii=False, separators=(", ", ": "))
        return f"[{name}] {timestamp} {event} {client} {details}"
    return f"[{name}] {line}"


def follow(log_dir: Path, poll_seconds: float, from_end: bool, json_pretty: bool) -> None:
    streams: dict[Path, tuple[TextIO, int]] = {}
    print(f"PES log monitor (read-only) — {log_dir}", flush=True)
    print("Ctrl+C untuk berhenti. Tidak menjalankan server atau membuka port.\n", flush=True)

    try:
        while True:
            for name in LOG_NAMES:
                path = log_dir / name
                try:
                    stat = path.stat()
                except FileNotFoundError:
                    continue

                current = streams.get(path)
                if current is None:
                    stream = path.open("r", encoding="utf-8", errors="replace")
                    if from_end:
                        stream.seek(0, os.SEEK_END)
                    else:
                        print(f"--- Following existing log: {name} ---", flush=True)
                    streams[path] = (stream, stat.st_ino)
                    current = streams[path]
                else:
                    stream, old_inode = current
                    # Reopen when replaced/rotated, or seek to start after truncation.
                    if old_inode != stat.st_ino:
                        stream.close()
                        stream = path.open("r", encoding="utf-8", errors="replace")
                        streams[path] = (stream, stat.st_ino)
                    elif stat.st_size < stream.tell():
                        stream.seek(0)

                stream = streams[path][0]
                while True:
                    line = stream.readline()
                    if not line:
                        break
                    print(render_line(name, line.rstrip("\r\n"), json_pretty), flush=True)

            time.sleep(poll_seconds)
    except KeyboardInterrupt:
        print("\nMonitor berhenti.", flush=True)
    finally:
        for stream, _inode in streams.values():
            stream.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--log-dir",
        type=Path,
        default=DEFAULT_LOG_DIR,
        help=f"Folder log server (default: {DEFAULT_LOG_DIR})",
    )
    parser.add_argument(
        "--from-start",
        action="store_true",
        help="Cetak isi log yang sudah ada, lalu lanjut monitor (default: mulai dari akhir)",
    )
    parser.add_argument(
        "--poll",
        type=float,
        default=0.25,
        help="Interval polling dalam detik (default: 0.25)",
    )
    parser.add_argument(
        "--raw-jsonl",
        action="store_true",
        help="Tampilkan JSONL mentah tanpa ringkasan format",
    )
    args = parser.parse_args()
    if args.poll <= 0:
        parser.error("--poll harus lebih besar dari 0")
    if not args.log_dir.is_dir():
        print(f"Folder log belum ada: {args.log_dir}", file=sys.stderr)
        return 2

    follow(args.log_dir, args.poll, from_end=not args.from_start, json_pretty=not args.raw_jsonl)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())