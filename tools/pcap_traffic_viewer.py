"""
PES 2018 (PS3) PCAP Traffic Viewer & Community Server Capture Helper.

Usage:
  1. Analyze an existing .pcap file (DNS, HTTP, STUN, Konami NCL port 12000, all IP:port destinations):
       python3 tools/pcap_traffic_viewer.py trafikomunitas.pcap

  2. Live capture helper on Ubuntu (192.168.1.10) when PS3 Default Router = 192.168.1.10:
       sudo python3 tools/pcap_traffic_viewer.py --capture-ps3 192.168.1.48 --iface enp2s0 --out komunitas_live.pcap
"""

import argparse
import json
import os
import signal
import socket
import struct
import subprocess
import sys
from collections import defaultdict
from typing import Dict, List, Optional, Tuple

_ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT_DIR not in sys.path:
    sys.path.insert(0, _ROOT_DIR)

from config.config import NCL_CONFIG
from network.ncl_codec import NCL_HEADER_SIZE, NCL_VALID_FLAGS, NCLCodec, ncl_xor


def _parse_dns_name(payload: bytes, offset: int) -> Tuple[str, int]:
    """
    Read a (possibly compressed) DNS name.

    Returns:
        (name, offset right after the name in the original position).
    """
    labels: List[str] = []
    jumped = False
    orig_next = offset
    pos = offset
    seen = set()
    while pos < len(payload):
        if pos in seen:
            break
        seen.add(pos)
        length = payload[pos]
        if length == 0:
            if not jumped:
                orig_next = pos + 1
            break
        if (length & 0xC0) == 0xC0:
            if pos + 1 >= len(payload):
                break
            ptr = ((length & 0x3F) << 8) | payload[pos + 1]
            if not jumped:
                orig_next = pos + 2
            pos = ptr
            jumped = True
            continue
        pos += 1
        labels.append(payload[pos:pos + length].decode('utf-8', errors='replace'))
        pos += length
    return '.'.join(labels), orig_next


def _decode_dns(payload: bytes) -> Optional[Dict]:
    """Decode a DNS packet into {txid, is_resp, questions, answers}; None if too short."""
    if len(payload) < 12:
        return None
    txid, flags, qdcount, ancount, _, _ = struct.unpack('!HHHHHH', payload[:12])
    is_resp = bool(flags & 0x8000)
    pos = 12
    questions = []
    for _ in range(qdcount):
        qname, pos = _parse_dns_name(payload, pos)
        if pos + 4 > len(payload):
            break
        qtype, _qclass = struct.unpack('!HH', payload[pos:pos + 4])
        pos += 4
        questions.append((qname, qtype))
    answers = []
    if is_resp:
        for _ in range(ancount):
            aname, pos = _parse_dns_name(payload, pos)
            if pos + 10 > len(payload):
                break
            atype, _aclass, _ttl, rdlen = struct.unpack('!HHIH', payload[pos:pos + 10])
            pos += 10
            rdata = payload[pos:pos + rdlen]
            pos += rdlen
            if atype == 1 and len(rdata) == 4:
                answers.append(f"{aname} -> {socket.inet_ntoa(rdata)}")
            elif atype == 5:
                cname, _ = _parse_dns_name(payload, pos - rdlen)
                answers.append(f"{aname} CNAME {cname}")
    return {
        'txid': txid,
        'is_resp': is_resp,
        'questions': questions,
        'answers': answers,
    }


def _iter_pcap_packets(pcap_path: str):
    """
    Yield (index, timestamp, linktype, raw_packet) from a classic .pcap file.

    Raises:
        ValueError: If the file is not a classic pcap (convert .pcapng first).
    """
    with open(pcap_path, 'rb') as f:
        data = f.read()
    if len(data) < 24:
        raise ValueError(f"File terlalu pendek untuk PCAP: {len(data)}B")
    magic = data[:4]
    if magic == b'\xd4\xc3\xb2\xa1':
        endian = '<'
    elif magic == b'\xa1\xb2\xc3\xd4':
        endian = '>'
    else:
        raise ValueError(f"Bukan classic PCAP (magic={magic.hex()}). Jika .pcapng, konversi dulu ke .pcap.")

    _vmaj, _vmin, _tz, _sig, _snap, linktype = struct.unpack(endian + 'HHIIII', data[4:24])
    off = 24
    idx = 0
    while off + 16 <= len(data):
        ts_sec, ts_usec, incl_len, _orig_len = struct.unpack(endian + 'IIII', data[off:off + 16])
        off += 16
        pkt = data[off:off + incl_len]
        off += incl_len
        idx += 1
        yield idx, ts_sec + ts_usec / 1_000_000.0, linktype, pkt


def _extract_ip_l4(linktype: int, pkt: bytes) -> Optional[Tuple[int, str, str, bytes]]:
    """
    Strip the link layer (Ethernet, Linux SLL, SLL2) and the IPv4 header.

    Returns:
        (ip_protocol, src_ip, dst_ip, l4_bytes), or None for non-IPv4 packets.
    """
    if linktype == 1 and len(pkt) >= 14:  # Ethernet
        eth_type = struct.unpack('!H', pkt[12:14])[0]
        if eth_type != 0x0800:
            return None
        ip = pkt[14:]
    elif linktype == 113 and len(pkt) >= 16:  # Linux SLL
        eth_type = struct.unpack('!H', pkt[14:16])[0]
        if eth_type != 0x0800:
            return None
        ip = pkt[16:]
    elif linktype == 276 and len(pkt) >= 20:  # Linux SLL2
        eth_type = struct.unpack('!H', pkt[0:2])[0]
        if eth_type != 0x0800:
            return None
        ip = pkt[20:]
    else:
        return None

    if len(ip) < 20 or (ip[0] >> 4) != 4:
        return None
    ihl = (ip[0] & 0x0F) * 4
    proto = ip[9]
    src_ip = socket.inet_ntoa(ip[12:16])
    dst_ip = socket.inet_ntoa(ip[16:20])
    return proto, src_ip, dst_ip, ip[ihl:]


def analyze_pcap(pcap_path: str):
    """
    Print endpoints, DNS queries/answers, STUN packets, HTTP requests and decrypted NCL
    RPCs found in a pcap file.
    """
    bf_hex = NCL_CONFIG.get('blowfish_key_hex')
    codec = NCLCodec(
        blowfish_key=bytes.fromhex(bf_hex) if bf_hex else None,
        endian=NCL_CONFIG.get('blowfish_endian', 'big'),
        md5_mode=NCL_CONFIG.get('md5_mode', 'header8_plus_cipher'),
    )

    endpoints = defaultdict(lambda: {'packets': 0, 'bytes': 0})
    dns_queries = []
    dns_answers = []
    stun_events = []
    tcp_streams: Dict[Tuple[str, int, str, int], bytearray] = defaultdict(bytearray)
    total_packets = 0

    for _idx, ts, linktype, pkt in _iter_pcap_packets(pcap_path):
        total_packets += 1
        parsed = _extract_ip_l4(linktype, pkt)
        if not parsed:
            continue
        proto, src_ip, dst_ip, l4 = parsed

        if proto == 6 and len(l4) >= 20:
            sp, dp = struct.unpack('!HH', l4[:4])
            doff = (l4[12] >> 4) * 4
            payload = l4[doff:]
            endpoints[('TCP', src_ip, sp, dst_ip, dp)]['packets'] += 1
            endpoints[('TCP', src_ip, sp, dst_ip, dp)]['bytes'] += len(payload)
            if payload:
                tcp_streams[(src_ip, sp, dst_ip, dp)].extend(payload)
        elif proto == 17 and len(l4) >= 8:
            sp, dp = struct.unpack('!HH', l4[:4])
            payload = l4[8:]
            endpoints[('UDP', src_ip, sp, dst_ip, dp)]['packets'] += 1
            endpoints[('UDP', src_ip, sp, dst_ip, dp)]['bytes'] += len(payload)
            if sp == 53 or dp == 53:
                d = _decode_dns(payload)
                if d:
                    if d['is_resp']:
                        dns_answers.extend(d['answers'])
                    else:
                        for qname, qtype in d['questions']:
                            dns_queries.append((src_ip, dst_ip, qname, qtype))
            elif len(payload) >= 20 and payload[4:8] == b'\x21\x12\xa4\x42':
                mtype, mlen = struct.unpack('!HH', payload[:4])
                stun_events.append(f"{src_ip}:{sp} -> {dst_ip}:{dp} type=0x{mtype:04x} len={mlen}")

    print(f"=== Analisis PCAP: {pcap_path} (total {total_packets} paket) ===\n")

    print("1. Ringkasan Tujuan Network (IP:Port):")
    for (proto, sip, sp, dip, dp), stat in sorted(endpoints.items()):
        if dip == '239.255.255.250' and dp == 1900:
            continue
        print(f"   - {proto} {sip}:{sp} -> {dip}:{dp} ({stat['packets']} pkt, {stat['bytes']} B payload)")

    print("\n2. Query & Jawaban DNS:")
    seen_q = set()
    for sip, dip, qname, qtype in dns_queries:
        key = (sip, dip, qname, qtype)
        if key not in seen_q:
            seen_q.add(key)
            print(f"   - [Q] {sip} -> DNS {dip}: {qname} (qtype={qtype})")
    for ans in dict.fromkeys(dns_answers):
        print(f"   - [A] {ans}")

    if stun_events:
        print("\n3. Paket STUN:")
        for ev in stun_events[:20]:
            print(f"   - {ev}")

    print("\n4. Stream HTTP & Konami NCL (Port 12000 / terenkripsi):")
    found_app = False
    for (sip, sp, dip, dp), raw in tcp_streams.items():
        data = bytes(raw)
        if data.startswith((b'GET ', b'POST ', b'HTTP/')):
            found_app = True
            preview = data.decode('utf-8', errors='replace')
            print(f"\n   [HTTP] {sip}:{sp} -> {dip}:{dp} ({len(data)}B)")
            for line in preview.splitlines()[:12]:
                print(f"     {line}")
        else:
            pos = 0
            while pos + NCL_HEADER_SIZE <= len(data):
                unx = ncl_xor(data[pos:pos + 8])
                flags, plen, _seq = struct.unpack('>HHI', unx)
                if flags in NCL_VALID_FLAGS and pos + NCL_HEADER_SIZE + plen <= len(data):
                    frame = data[pos:pos + NCL_HEADER_SIZE + plen]
                    pos += NCL_HEADER_SIZE + plen
                    found_app = True
                    try:
                        dec = codec.decode_frame(frame)
                        print(f"\n   [NCL] {sip}:{sp} -> {dip}:{dp} ({len(frame)}B, md5={dec['md5_valid']})")
                        print(f"     {json.dumps(dec.get('msgpack'), ensure_ascii=False)}")
                    except Exception as exc:
                        print(f"\n   [NCL ERR] {sip}:{sp} -> {dip}:{dp}: {exc}")
                else:
                    break
    if not found_app:
        print("   (Belum ada stream HTTP atau frame Konami NCL di file PCAP ini.)")


def run_live_capture(ps3_ip: str, iface: str, out_path: str):
    """Set up temporary Ubuntu gateway forwarding + tcpdump, then clean up on Ctrl+C."""
    print(f"[CAPTURE] Mengaktifkan forwarding & merekam PS3 {ps3_ip} di {iface} -> {out_path}")
    print("[CAPTURE] Pastikan Default Router PS3 diarahkan ke IP Ubuntu ini & Primary DNS ke DNS komunitas.")
    cmds_up = [
        ['sysctl', '-w', 'net.ipv4.ip_forward=1'],
        ['sysctl', '-w', 'net.ipv4.conf.all.send_redirects=0'],
        ['sysctl', '-w', f'net.ipv4.conf.{iface}.send_redirects=0'],
        ['iptables', '-I', 'FORWARD', '1', '-s', ps3_ip, '-j', 'ACCEPT'],
        ['iptables', '-I', 'FORWARD', '1', '-d', ps3_ip, '-j', 'ACCEPT'],
        ['iptables', '-t', 'nat', '-A', 'POSTROUTING', '-o', iface, '-j', 'MASQUERADE'],
    ]
    cmds_down = [
        ['iptables', '-t', 'nat', '-D', 'POSTROUTING', '-o', iface, '-j', 'MASQUERADE'],
        ['iptables', '-D', 'FORWARD', '-s', ps3_ip, '-j', 'ACCEPT'],
        ['iptables', '-D', 'FORWARD', '-d', ps3_ip, '-j', 'ACCEPT'],
        ['sysctl', '-w', 'net.ipv4.ip_forward=0'],
    ]
    for c in cmds_up:
        subprocess.run(c, check=False)
    proc = subprocess.Popen(['tcpdump', '-i', iface, 'host', ps3_ip, '-w', out_path])
    try:
        proc.wait()
    except KeyboardInterrupt:
        proc.send_signal(signal.SIGINT)
        proc.wait()
    finally:
        print("\n[CAPTURE] Membersihkan rule iptables...")
        for c in cmds_down:
            subprocess.run(c, check=False)
    if os.path.exists(out_path):
        print(f"[CAPTURE] Selesai! Menganalisis {out_path}...\n")
        analyze_pcap(out_path)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='PES 2018 PS3 PCAP Traffic Viewer & Capture Helper')
    parser.add_argument('pcap', nargs='?', help='Path ke file .pcap yang ingin dianalisis')
    parser.add_argument('--capture-ps3', help='IP PS3 untuk mode live capture gateway (Ubuntu root)')
    parser.add_argument('--iface', default='enp2s0', help='Interface jaringan Ubuntu (default: enp2s0)')
    parser.add_argument('--out', default='komunitas_live.pcap', help='Output file .pcap saat --capture-ps3')
    args = parser.parse_args()

    if args.capture_ps3:
        run_live_capture(args.capture_ps3, args.iface, args.out)
    elif args.pcap:
        analyze_pcap(args.pcap)
    else:
        parser.print_help()
