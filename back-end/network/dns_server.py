import os
import sys
import json
import socket
import struct
import logging
import threading
import time
from datetime import datetime

_ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT_DIR not in sys.path:
    sys.path.insert(0, _ROOT_DIR)

from config.config import DNS_CONFIG, PES2018_DOMAINS, get_local_lan_ip


QTYPE_NAMES = {
    1: 'A',
    2: 'NS',
    5: 'CNAME',
    12: 'PTR',
    15: 'MX',
    16: 'TXT',
    28: 'AAAA',
    33: 'SRV',
    255: 'ANY',
}


def parse_dns_question(packet: bytes):
    """Parse transaction ID, flags, qname, qtype, qclass, and question end offset from raw DNS packet."""
    if len(packet) < 12:
        raise ValueError("Packet too short for DNS header")

    tx_id, flags, qdcount, _, _, _ = struct.unpack('!HHHHHH', packet[:12])
    if qdcount < 1:
        raise ValueError("No DNS questions in packet")

    labels = []
    offset = 12
    while offset < len(packet):
        length = packet[offset]
        offset += 1
        if length == 0:
            break
        if length & 0xC0 == 0xC0:
            raise ValueError("Unexpected compression pointer in question")
        if offset + length > len(packet):
            raise ValueError("Truncated DNS label")
        labels.append(packet[offset:offset + length].decode('utf-8', errors='replace'))
        offset += length

    if offset + 4 > len(packet):
        raise ValueError("Truncated DNS question trailer")

    qtype, qclass = struct.unpack('!HH', packet[offset:offset + 4])
    q_end = offset + 4
    qname = '.'.join(labels).lower()
    return tx_id, flags, qname, qtype, qclass, packet[12:q_end]


def build_dns_a_response(tx_id: int, req_flags: int, question_bytes: bytes, ip_str: str, ttl: int = 60) -> bytes:
    """Build a standard RFC 1035 DNS A-record response."""
    rd = req_flags & 0x0100
    resp_flags = 0x8180 | rd  # QR=1, AA=0, RA=1, RCODE=0
    header = struct.pack('!HHHHHH', tx_id, resp_flags, 1, 1, 0, 0)
    # Answer uses compression pointer 0xC00C to question name at offset 12
    rdata = socket.inet_aton(ip_str)
    answer = struct.pack('!HHHIH', 0xC00C, 1, 1, ttl, 4) + rdata
    return header + question_bytes + answer


def build_dns_empty_response(tx_id: int, req_flags: int, question_bytes: bytes, rcode: int = 0) -> bytes:
    """Build an empty NOERROR/NXDOMAIN DNS response (e.g., for AAAA on intercepted domains)."""
    rd = req_flags & 0x0100
    resp_flags = 0x8180 | rd | (rcode & 0x0F)
    header = struct.pack('!HHHHHH', tx_id, resp_flags, 1, 0, 0, 0)
    return header + question_bytes


class LocalDNS:
    def __init__(self, target_ip=None, upstream_dns=None, domains=None, research_mode=True):
        self.target_ip = target_ip or DNS_CONFIG.get('target_ip') or get_local_lan_ip()
        self.upstream_dns = upstream_dns or DNS_CONFIG.get('upstream_dns', '8.8.8.8')
        self.domains = [d.lower().lstrip('*.') for d in (domains or PES2018_DOMAINS)]
        self.research_mode = research_mode
        self.query_count = 0
        self.start_time = time.time()
        self.lock = threading.Lock()
        self.discovered_domains = set()

        os.makedirs('logs', exist_ok=True)
        log_filename = f"logs/dns_tracker_{datetime.now().strftime('%Y-%m-%d')}.log"
        self.discovery_file = os.path.join('logs', 'dns_discovery.jsonl')

        self.logger = logging.getLogger('PES2018_DNS')
        self.logger.setLevel(logging.DEBUG)
        if not self.logger.handlers:
            fh = logging.FileHandler(log_filename, encoding='utf-8')
            fh.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))
            self.logger.addHandler(fh)

    def should_intercept(self, qname: str) -> bool:
        qname = qname.rstrip('.').lower()
        return any(qname == d or qname.endswith('.' + d) for d in self.domains)

    def _record_discovery(self, client_ip: str, qname: str, qtype_name: str, action: str):
        if not self.research_mode:
            return
        entry = {
            'timestamp': datetime.now().isoformat(),
            'client_ip': client_ip,
            'domain': qname,
            'qtype': qtype_name,
            'action': action,
            'target_ip': self.target_ip if action == 'intercepted' else None,
        }
        with self.lock:
            self.discovered_domains.add((qname, qtype_name, action))
            with open(self.discovery_file, 'a', encoding='utf-8') as f:
                f.write(json.dumps(entry) + '\n')

    def forward_raw_query(self, raw_packet: bytes, qname: str) -> bytes:
        """Forward raw DNS query to upstream DNS over UDP."""
        if qname.endswith('.in-addr.arpa') or qname.endswith('.ip6.arpa'):
            return b''
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.settimeout(3.0)
                sock.sendto(raw_packet, (self.upstream_dns, 53))
                resp, _ = sock.recvfrom(4096)
                return resp
        except Exception as e:
            self.logger.error(f"Upstream DNS error for {qname}: {e}")
            return b''

    def handle_packet(self, raw_packet: bytes, client_ip: str) -> bytes:
        try:
            tx_id, flags, qname, qtype, _qclass, question_bytes = parse_dns_question(raw_packet)
        except ValueError as e:
            self.logger.warning(f"Malformed DNS packet from {client_ip}: {e}")
            return b''

        qtype_name = QTYPE_NAMES.get(qtype, str(qtype))
        intercept = self.should_intercept(qname)
        action = 'intercepted' if intercept else 'forwarded'

        self.logger.info(f"DNS {action}: {client_ip} -> {qname} ({qtype_name})")
        self._record_discovery(client_ip, qname, qtype_name, action)

        if intercept:
            if qtype == 1:  # A
                return build_dns_a_response(tx_id, flags, question_bytes, self.target_ip)
            # Return empty NOERROR for AAAA/other so PS3 falls back to IPv4 A record
            return build_dns_empty_response(tx_id, flags, question_bytes, rcode=0)

        resp = self.forward_raw_query(raw_packet, qname)
        if resp:
            return resp
        return build_dns_empty_response(tx_id, flags, question_bytes, rcode=2)  # SERVFAIL


class SimpleDNSServer:
    def __init__(self, resolver: LocalDNS, host='0.0.0.0', port=53):
        self.resolver = resolver
        self.host = host
        self.port = port
        self.running = False
        self.sock = None

    def start(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind((self.host, self.port))
        self.sock.settimeout(1.0)
        self.running = True

        print(f"[DNS] PES 2018 PS3 DNS Server listening on {self.host}:{self.port} -> {self.resolver.target_ip}")
        self.resolver.logger.info(f"DNS server started on {self.host}:{self.port} -> {self.resolver.target_ip}")

        try:
            while self.running:
                try:
                    data, addr = self.sock.recvfrom(4096)
                except socket.timeout:
                    continue
                except OSError:
                    break
                threading.Thread(
                    target=self._process,
                    args=(data, addr),
                    daemon=True,
                ).start()
        except KeyboardInterrupt:
            print("\nShutting down DNS server...")
        finally:
            self.stop()

    def _process(self, data: bytes, addr):
        resp = self.resolver.handle_packet(data, addr[0])
        if resp and self.sock:
            try:
                self.sock.sendto(resp, addr)
            except OSError:
                pass

    def stop(self):
        self.running = False
        if self.sock:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None


def run_dns_server(target_ip=None, port=None):
    target_ip = target_ip or DNS_CONFIG.get('target_ip') or get_local_lan_ip()
    port = port or DNS_CONFIG.get('listen_port', 53)
    resolver = LocalDNS(target_ip=target_ip)
    server = SimpleDNSServer(resolver, host=DNS_CONFIG.get('listen_host', '0.0.0.0'), port=port)
    server.start()


if __name__ == '__main__':
    run_dns_server()
