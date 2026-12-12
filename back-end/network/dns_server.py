import json
import logging
import os
import socket
import struct
import sys
import threading
import time
from datetime import datetime

_ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT_DIR not in sys.path:
    sys.path.insert(0, _ROOT_DIR)

from config.config import DNS_CONFIG, PES2018_DOMAINS, get_local_lan_ip, select_advertise_ip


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
    rdata = socket.inet_aton(ip_str)
    answer = struct.pack('!HHHIH', 0xC00C, 1, 1, ttl, 4) + rdata
    return header + question_bytes + answer


def build_dns_empty_response(tx_id: int, req_flags: int, question_bytes: bytes, rcode: int = 0) -> bytes:
    """Build an empty NOERROR/NXDOMAIN DNS response (e.g., for AAAA or PTR queries)."""
    rd = req_flags & 0x0100
    resp_flags = 0x8180 | rd | (rcode & 0x0F)
    header = struct.pack('!HHHHHH', tx_id, resp_flags, 1, 0, 0, 0)
    return header + question_bytes


class LocalDNS:
    def __init__(self, target_ip=None, upstream_dns=None, domains=None, research_mode=True, public_ip=None, local_ip=None, log_dir='logs'):
        self.explicit_target_ip = (target_ip or '').strip() or None
        self.local_ip = (local_ip or DNS_CONFIG.get('local_ip') or '').strip() or get_local_lan_ip()
        self.public_ip = (public_ip or DNS_CONFIG.get('public_ip') or DNS_CONFIG.get('target_ip') or '').strip() or None
        self.target_ip = self.explicit_target_ip or self.public_ip or self.local_ip

        configured_upstreams = list(DNS_CONFIG.get('upstream_dns_list') or [])
        primary_up = upstream_dns or DNS_CONFIG.get('upstream_dns', '8.8.8.8')
        self.upstream_dns = primary_up
        self.upstream_servers = [primary_up] + [u for u in configured_upstreams if u != primary_up]

        self.domains = [d.lower().lstrip('*.') for d in (domains or PES2018_DOMAINS)]
        self.research_mode = research_mode
        self.query_count = 0
        self.start_time = time.time()
        self.lock = threading.Lock()
        self.discovered_domains = set()

        os.makedirs(log_dir, exist_ok=True)
        log_filename = os.path.join(log_dir, f"dns_tracker_{datetime.now().strftime('%Y-%m-%d')}.log")
        self.discovery_file = os.path.join(log_dir, 'dns_discovery.jsonl')

        self.logger = logging.getLogger('PES2018_DNS')
        self.logger.setLevel(logging.DEBUG)
        if not self.logger.handlers:
            try:
                fh = logging.FileHandler(log_filename, encoding='utf-8')
                fh.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))
                self.logger.addHandler(fh)
            except OSError:
                self.logger.addHandler(logging.NullHandler())

    def resolve_ip_for_client(self, client_ip: str) -> str:
        """Return explicit target_ip if pinned directly, otherwise split-horizon between public VPS IP and local LAN IP."""
        if self.explicit_target_ip and not self.public_ip:
            return self.explicit_target_ip
        return select_advertise_ip(
            client_ip=client_ip,
            public_ip=self.public_ip or self.explicit_target_ip,
            local_ip=self.local_ip,
        )

    def should_intercept(self, qname: str) -> bool:
        qname = qname.rstrip('.').lower()
        return any(qname == d or qname.endswith('.' + d) for d in self.domains)

    def _record_discovery(self, client_ip: str, qname: str, qtype_name: str, action: str, resolved_ip: str = None):
        if not self.research_mode:
            return
        entry = {
            'timestamp': datetime.now().isoformat(),
            'client_ip': client_ip,
            'domain': qname,
            'qtype': qtype_name,
            'action': action,
            'target_ip': resolved_ip if action == 'intercepted' else None,
        }
        with self.lock:
            self.discovered_domains.add((qname, qtype_name, action))
            with open(self.discovery_file, 'a', encoding='utf-8') as f:
                f.write(json.dumps(entry) + '\n')

    def forward_raw_query(self, raw_packet: bytes, qname: str, use_tcp: bool = False) -> bytes:
        """Forward raw DNS query to upstream DNS servers (with automatic failover across 8.8.8.8 / 1.1.1.1)."""
        for upstream in self.upstream_servers:
            try:
                if use_tcp:
                    with socket.create_connection((upstream, 53), timeout=3.0) as tsock:
                        framed = struct.pack('!H', len(raw_packet)) + raw_packet
                        tsock.sendall(framed)
                        hdr = self._recv_exact(tsock, 2)
                        if not hdr:
                            continue
                        (resp_len,) = struct.unpack('!H', hdr)
                        resp = self._recv_exact(tsock, resp_len)
                        if resp:
                            return resp
                else:
                    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                        sock.settimeout(2.0)
                        sock.sendto(raw_packet, (upstream, 53))
                        resp, _ = sock.recvfrom(4096)
                        if resp:
                            return resp
            except Exception as e:
                self.logger.warning(f"Upstream DNS ({upstream}, tcp={use_tcp}) failed for {qname}: {e}")
        return b''

    @staticmethod
    def _recv_exact(sock: socket.socket, n: int) -> bytes:
        buf = bytearray()
        while len(buf) < n:
            chunk = sock.recv(n - len(buf))
            if not chunk:
                return b''
            buf.extend(chunk)
        return bytes(buf)

    def handle_packet(self, raw_packet: bytes, client_ip: str, use_tcp: bool = False) -> bytes:
        try:
            tx_id, flags, qname, qtype, _qclass, question_bytes = parse_dns_question(raw_packet)
        except ValueError as e:
            self.logger.warning(f"Malformed DNS packet from {client_ip}: {e}")
            return b''

        qtype_name = QTYPE_NAMES.get(qtype, str(qtype))
        intercept = self.should_intercept(qname)
        action = 'intercepted' if intercept else 'forwarded'
        target_for_client = self.resolve_ip_for_client(client_ip) if intercept else None

        self.logger.info(f"DNS {action}: {client_ip} -> {qname} ({qtype_name})" + (f" => {target_for_client}" if target_for_client else ""))
        self._record_discovery(client_ip, qname, qtype_name, action, resolved_ip=target_for_client)

        if intercept:
            if qtype == 1:  # A
                return build_dns_a_response(tx_id, flags, question_bytes, target_for_client)
            # Return empty NOERROR for AAAA/other so PS3 falls back to IPv4 A record
            return build_dns_empty_response(tx_id, flags, question_bytes, rcode=0)

        # Return clean NXDOMAIN (rcode=3, not SERVFAIL) for reverse PTR queries so resolvers stay healthy
        if qname.endswith('.in-addr.arpa') or qname.endswith('.ip6.arpa'):
            return build_dns_empty_response(tx_id, flags, question_bytes, rcode=3)

        resp = self.forward_raw_query(raw_packet, qname, use_tcp=use_tcp)
        if resp:
            return resp
        return build_dns_empty_response(tx_id, flags, question_bytes, rcode=2)


class SimpleDNSServer:
    """Dual UDP + TCP Port 53 DNS Server so truncated (>512B) Sony PSN / CDN DNS answers never break PS3 internet tests."""

    def __init__(self, resolver: LocalDNS, host='0.0.0.0', port=53, enable_tcp=None):
        self.resolver = resolver
        self.host = host
        self.port = port
        self.enable_tcp = DNS_CONFIG.get('enable_tcp_dns', True) if enable_tcp is None else bool(enable_tcp)
        self.running = False
        self.sock = None
        self.tcp_sock = None

    def start(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind((self.host, self.port))
        self.sock.settimeout(1.0)
        self.running = True

        if self.enable_tcp:
            try:
                self.tcp_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                self.tcp_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                self.tcp_sock.bind((self.host, self.port))
                self.tcp_sock.listen(32)
                self.tcp_sock.settimeout(1.0)
                threading.Thread(target=self._tcp_accept_loop, daemon=True).start()
            except OSError as e:
                self.resolver.logger.warning(f"Could not bind TCP DNS on {self.host}:{self.port}: {e}")
                self.tcp_sock = None

        proto_label = "UDP+TCP" if self.tcp_sock else "UDP"
        print(f"[DNS] PES 2018 PS3 DNS Server listening on {self.host}:{self.port} ({proto_label}) -> {self.resolver.target_ip}")
        self.resolver.logger.info(f"DNS server started on {self.host}:{self.port} ({proto_label}) -> {self.resolver.target_ip}")

        try:
            while self.running:
                try:
                    data, addr = self.sock.recvfrom(4096)
                except socket.timeout:
                    continue
                except OSError:
                    break
                threading.Thread(
                    target=self._process_udp,
                    args=(data, addr),
                    daemon=True,
                ).start()
        except KeyboardInterrupt:
            print("\nShutting down DNS server...")
        finally:
            self.stop()

    def _process_udp(self, data: bytes, addr):
        resp = self.resolver.handle_packet(data, addr[0], use_tcp=False)
        if resp and self.sock:
            try:
                self.sock.sendto(resp, addr)
            except OSError:
                pass

    def _tcp_accept_loop(self):
        while self.running and self.tcp_sock:
            try:
                conn, addr = self.tcp_sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=self._handle_tcp_client, args=(conn, addr), daemon=True).start()

    def _handle_tcp_client(self, conn: socket.socket, addr):
        with conn:
            conn.settimeout(4.0)
            try:
                while self.running:
                    hdr = LocalDNS._recv_exact(conn, 2)
                    if not hdr:
                        break
                    (q_len,) = struct.unpack('!H', hdr)
                    if q_len <= 0 or q_len > 8192:
                        break
                    raw_q = LocalDNS._recv_exact(conn, q_len)
                    if not raw_q:
                        break
                    resp = self.resolver.handle_packet(raw_q, addr[0], use_tcp=True)
                    if resp:
                        conn.sendall(struct.pack('!H', len(resp)) + resp)
            except OSError:
                pass

    def stop(self):
        self.running = False
        for s in (self.sock, self.tcp_sock):
            if s:
                try:
                    s.close()
                except OSError:
                    pass
        self.sock = None
        self.tcp_sock = None


def run_dns_server(target_ip=None, port=None):
    target_ip = target_ip or DNS_CONFIG.get('target_ip') or get_local_lan_ip()
    port = port or DNS_CONFIG.get('listen_port', 53)
    resolver = LocalDNS(target_ip=target_ip)
    server = SimpleDNSServer(resolver, host=DNS_CONFIG.get('listen_host', '0.0.0.0'), port=port)
    server.start()


if __name__ == '__main__':
    run_dns_server()
