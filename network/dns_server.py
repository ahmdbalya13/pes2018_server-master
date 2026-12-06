"""
DNS server for PES 2018 (PS3): answers Konami/PES domains with this server's LAN IP.

Queries for domains in PES2018_DOMAINS (and their subdomains) get an A record pointing
to DNS_CONFIG['target_ip']; AAAA/other types get an empty NOERROR so the PS3 falls back
to IPv4. Everything else (PSN, playstation.net, ...) is forwarded to the upstream DNS.
In research mode every query is also appended to logs/dns_discovery.jsonl.
"""

import json
import logging
import os
import socket
import struct
import sys
import threading
from datetime import datetime

_ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT_DIR not in sys.path:
    sys.path.insert(0, _ROOT_DIR)

from config.config import DNS_CONFIG, PES2018_DOMAINS, get_local_lan_ip
from config.logging_setup import log_error, setup_logging

logger = logging.getLogger('PES2018_DNS')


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
    """
    Parse the header and first question of a raw DNS query.

    Args:
        packet: UDP payload of a DNS query.

    Returns:
        (tx_id, flags, qname, qtype, qclass, question_bytes) where qname is lower-case
        and question_bytes is the raw question section (reused in the response).

    Raises:
        ValueError: If the packet is truncated, has no question, or uses name compression.
    """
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
    """
    Build an RFC 1035 response with one A record.

    Args:
        tx_id: Transaction ID of the query.
        req_flags: Flags of the query (the RD bit is echoed).
        question_bytes: Raw question section of the query.
        ip_str: IPv4 address to answer with.
        ttl: Record TTL in seconds.

    Returns:
        The DNS response packet.
    """
    rd = req_flags & 0x0100
    resp_flags = 0x8180 | rd  # QR=1, AA=0, RA=1, RCODE=0
    header = struct.pack('!HHHHHH', tx_id, resp_flags, 1, 1, 0, 0)
    # Answer uses compression pointer 0xC00C to question name at offset 12
    rdata = socket.inet_aton(ip_str)
    answer = struct.pack('!HHHIH', 0xC00C, 1, 1, ttl, 4) + rdata
    return header + question_bytes + answer


def build_dns_empty_response(tx_id: int, req_flags: int, question_bytes: bytes, rcode: int = 0) -> bytes:
    """
    Build a response without answers (e.g. AAAA for an intercepted domain, or SERVFAIL).

    Args:
        tx_id: Transaction ID of the query.
        req_flags: Flags of the query (the RD bit is echoed).
        question_bytes: Raw question section of the query.
        rcode: Response code (0 NOERROR, 2 SERVFAIL, 3 NXDOMAIN).

    Returns:
        The DNS response packet.
    """
    rd = req_flags & 0x0100
    resp_flags = 0x8180 | rd | (rcode & 0x0F)
    header = struct.pack('!HHHHHH', tx_id, resp_flags, 1, 0, 0, 0)
    return header + question_bytes


class LocalDNS:
    """Resolver logic: decides per query whether to intercept (answer locally) or forward."""

    def __init__(self, target_ip=None, upstream_dns=None, domains=None, research_mode=None, log_dir='logs'):
        """
        Args:
            target_ip: IP returned for intercepted domains (default DNS_CONFIG['target_ip'] or LAN IP).
            upstream_dns: Resolver for forwarded queries (default DNS_CONFIG['upstream_dns']).
            domains: Domains to intercept (default PES2018_DOMAINS); subdomains match too.
            research_mode: Write every query to dns_discovery.jsonl (default DNS_CONFIG['research_mode']).
            log_dir: Directory for dns_discovery.jsonl.
        """
        self.target_ip = target_ip or DNS_CONFIG.get('target_ip') or get_local_lan_ip()
        self.upstream_dns = upstream_dns or DNS_CONFIG.get('upstream_dns', '8.8.8.8')
        self.domains = [d.lower().lstrip('*.') for d in (domains or PES2018_DOMAINS)]
        self.research_mode = DNS_CONFIG.get('research_mode', True) if research_mode is None else research_mode
        self.lock = threading.Lock()
        self.discovered_domains = set()
        self.logger = logger

        os.makedirs(log_dir, exist_ok=True)
        self.discovery_file = os.path.join(log_dir, 'dns_discovery.jsonl')

    def should_intercept(self, qname: str) -> bool:
        """Return True if qname equals, or is a subdomain of, an intercepted domain."""
        qname = qname.rstrip('.').lower()
        return any(qname == d or qname.endswith('.' + d) for d in self.domains)

    def _record_discovery(self, client_ip: str, qname: str, qtype_name: str, action: str):
        """Append one query to dns_discovery.jsonl (research mode only)."""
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
        """
        Forward a raw query to the upstream DNS over UDP (3 s timeout).

        Reverse lookups (*.in-addr.arpa / *.ip6.arpa) are not forwarded.

        Returns:
            The upstream response, or b'' on failure / reverse lookup.
        """
        if qname.endswith('.in-addr.arpa') or qname.endswith('.ip6.arpa'):
            return b''
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.settimeout(3.0)
                sock.sendto(raw_packet, (self.upstream_dns, 53))
                resp, _ = sock.recvfrom(4096)
                return resp
        except Exception as e:
            log_error(self.logger, 'DNS-002', "Upstream DNS %s error for %s: %s",
                      self.upstream_dns, qname, e, level=logging.WARNING)
            return b''

    def handle_packet(self, raw_packet: bytes, client_ip: str) -> bytes:
        """
        Resolve one query.

        Args:
            raw_packet: UDP payload received from the client.
            client_ip: Client address (for logging).

        Returns:
            The response packet, or b'' if the query was malformed (no reply is sent).
        """
        try:
            tx_id, flags, qname, qtype, _qclass, question_bytes = parse_dns_question(raw_packet)
        except ValueError as e:
            log_error(self.logger, 'DNS-001', "Malformed DNS packet from %s: %s", client_ip, e, level=logging.WARNING)
            return b''

        qtype_name = QTYPE_NAMES.get(qtype, str(qtype))
        intercept = self.should_intercept(qname)
        action = 'intercepted' if intercept else 'forwarded'

        self.logger.info("DNS %s: %s -> %s (%s)", action, client_ip, qname, qtype_name)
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
    """UDP listener that hands each DNS query to a LocalDNS resolver on its own thread."""

    def __init__(self, resolver: LocalDNS, host='0.0.0.0', port=53):
        """
        Args:
            resolver: Resolver that builds the responses.
            host: Bind address.
            port: UDP port (53 needs root/admin).
        """
        self.resolver = resolver
        self.host = host
        self.port = port
        self.running = False
        self.sock = None

    def start(self):
        """
        Bind and serve until stop() or Ctrl+C.

        Raises:
            OSError: If the port cannot be bound (PermissionError without root on port 53).
        """
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind((self.host, self.port))
        self.sock.settimeout(1.0)
        self.running = True

        logger.info("[DNS] PES 2018 PS3 DNS Server listening on %s:%s -> %s",
                    self.host, self.port, self.resolver.target_ip)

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
            logger.info("Shutting down DNS server...")
        finally:
            self.stop()

    def _process(self, data: bytes, addr):
        """Resolve one query and send the response back to addr."""
        resp = self.resolver.handle_packet(data, addr[0])
        if resp and self.sock:
            try:
                self.sock.sendto(resp, addr)
            except OSError as e:
                log_error(logger, 'DNS-003', "Could not send DNS reply to %s:%s: %s",
                          addr[0], addr[1], e, level=logging.WARNING)

    def stop(self):
        """Stop serving and close the socket."""
        self.running = False
        if self.sock:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None


def run_dns_server(target_ip=None, port=None):
    """
    Run the DNS server standalone (Stage 1 research, without core/server.py).

    Args:
        target_ip: IP for intercepted domains (default from DNS_CONFIG / LAN IP).
        port: UDP port (default DNS_CONFIG['listen_port']).
    """
    setup_logging()
    target_ip = target_ip or DNS_CONFIG.get('target_ip') or get_local_lan_ip()
    port = port or DNS_CONFIG.get('listen_port', 53)
    resolver = LocalDNS(target_ip=target_ip)
    server = SimpleDNSServer(resolver, host=DNS_CONFIG.get('listen_host', '0.0.0.0'), port=port)
    server.start()


if __name__ == '__main__':
    run_dns_server()
