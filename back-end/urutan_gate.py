#!/usr/bin/env python3
"""Print Gate packet log events for a UTC time-of-day window."""

import argparse
import datetime as dt
import json
import os
import re


def _parse_time(value: str) -> dt.time:
    try:
        parsed = dt.datetime.strptime(value, '%H:%M').time()
    except ValueError as exc:
        raise argparse.ArgumentTypeError('waktu harus berformat HH:MM (UTC)') from exc
    return parsed


def _timestamp(value: str):
    try:
        parsed = dt.datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.astimezone(dt.timezone.utc)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mulai', nargs='?', type=_parse_time, help='waktu mulai UTC, HH:MM')
    parser.add_argument('selesai', nargs='?', type=_parse_time, help='waktu selesai UTC, HH:MM')
    parser.add_argument('--log', default='logs/gate_12000_packets.jsonl', help='path log Gate JSONL')
    parser.add_argument('--tag', default=None, help='RUN_TAG YYYYmmdd_HHMMSS; default: tag terbaru')
    args = parser.parse_args(argv)

    today = dt.datetime.now(dt.timezone.utc).date()
    start_time = args.mulai or dt.time(0, 0)
    end_time = args.selesai or dt.time(23, 59, 59)
    start = dt.datetime.combine(today, start_time, tzinfo=dt.timezone.utc)
    end = dt.datetime.combine(today, end_time, tzinfo=dt.timezone.utc)
    if end < start:
        parser.error('waktu selesai harus sama atau setelah waktu mulai pada tanggal UTC yang sama')

    if not os.path.isfile(args.log):
        parser.error(f'log Gate tidak ditemukan: {args.log}')

    output_tag = args.tag
    if output_tag is None:
        logs_dir = os.path.dirname(os.path.abspath(args.log))
        run_tags = []
        try:
            for filename in os.listdir(logs_dir):
                match = re.fullmatch(r'teamplay_try_(\d{8}_\d{6})\.txt', filename)
                if match:
                    run_tags.append(match.group(1))
        except OSError as exc:
            parser.error(str(exc))
        output_tag = max(run_tags) if run_tags else dt.datetime.now(dt.timezone.utc).strftime('%Y%m%d_%H%M%S')
    if not re.fullmatch(r'\d{8}_\d{6}', output_tag):
        parser.error('tag harus berformat YYYYmmdd_HHMMSS')

    output_path = os.path.join(os.path.dirname(args.log) or '.', f'urutan_gate_{output_tag}.txt')
    selected = []
    try:
        with open(args.log, encoding='utf-8', errors='replace') as source:
            for line in source:
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                stamp = _timestamp(record.get('timestamp', ''))
                if stamp is None or not start <= stamp <= end:
                    continue
                msgid = record.get('msgid') or (record.get('ncl') or {}).get('rpc', {}).get('msgid')
                if not msgid:
                    found = re.search(r'"msgid"\s*:\s*"([^"]+)"', line)
                    msgid = found.group(1) if found else '?'
                msgid = str(msgid)
                if 'HEARTBEAT' in msgid.upper():
                    continue
                relay_mark = ' [ada gamerelay]' if re.search(r'"gamerelay"\s*:', line) else ''
                output = f"{stamp.strftime('%H:%M:%S.%f')[:-3]} {record.get('client_ip', '?')} {record.get('event', '?')} {msgid}{relay_mark}"
                selected.append(output)
    except OSError as exc:
        parser.error(str(exc))

    try:
        with open(output_path, 'x', encoding='utf-8') as destination:
            for output in selected:
                print(output)
                destination.write(output + '\n')
    except FileExistsError:
        parser.error(f'output sudah ada, tidak akan ditimpa: {output_path}')
    except OSError as exc:
        parser.error(str(exc))
    print(f'Hasil tersimpan: {os.path.abspath(output_path)}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())