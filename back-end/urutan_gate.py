import json

MULAI = (2026-12-24T07:06:00, 2026-12-24T07:10:00)
SELESAI = (2026-12-24T07:09:30, 2026-12-24T07:12:00)

with open("logs/gate_12000_packets.jsonl", encoding="utf-8", errors="replace") as f:
    for baris in f:
        try:
            r = json.loads(baris)
        except ValueError:
            continue
        t = r.get("timestamp", "")
        if not any(a <= t <= b for a, b in zip(MULAI, SELESAI)):
            continue
        msg = r.get("msgid") or (r.get("ncl") or {}).get("rpc", {}).get("msgid")
        if not msg:
            teks = baris.split('"msgid": "', 1)
            msg = teks[1].split('"', 1)[0] if len(teks) > 1 else "?"
        if "HEARTBEAT" in msg:
            continue
        ada_relay = " [ada gamerelay]" if '"gamerelay":' in baris else ""
        print(t[11:23], r.get("client_ip", "?"), r.get("event", "?"), msg + ada_relay)