"""
Stage 1 research tool (Tahap 1: Riset).

  python pes_analyzer.py --probe    listen on RESEARCH_PROBE_PORTS and record what the PS3 sends
  python pes_analyzer.py            write connection_analysis.txt from the recorded logs
"""

import argparse
import json
import logging
import os
import socket
import threading
from collections import defaultdict
from datetime import datetime

from config.config import RESEARCH_PROBE_PORTS
from config.logging_setup import log_error, setup_logging
from network.packet_decoder import PESPacketDecoder

logger = logging.getLogger('PES2018_PROBE')


class PES2018Stage1Analyzer:
    """
    Stage 1 Research Tool (Proposal Section 6 - Tahap 1: Riset):
    - Probes TCP/UDP ports to record what PES 2018 (PS3) sends when entering Online menu.
    - Summarizes discovered domains (from logs/dns_discovery.jsonl) and traffic (logs/traffic_research.jsonl).
    """

    def __init__(self, log_dir='logs'):
        """
        Args:
            log_dir: Directory holding dns_discovery.jsonl and traffic_research.jsonl.
        """
        self.log_dir = log_dir
        os.makedirs(self.log_dir, exist_ok=True)
        self.dns_log = os.path.join(self.log_dir, 'dns_discovery.jsonl')
        self.traffic_log = os.path.join(self.log_dir, 'traffic_research.jsonl')
        self.decoder = PESPacketDecoder()
        self.lock = threading.Lock()
        self.running = False
        self.sockets = []

    def _record_traffic(self, proto: str, port: int, client_ip: str, data: bytes):
        """Classify one payload and append it to traffic_research.jsonl."""
        info = self.decoder.analyze_bytes(data)
        entry = {
            'timestamp': datetime.now().isoformat(),
            'protocol': proto,
            'port': port,
            'client_ip': client_ip,
            'detected_type': info['type'],
            'tls_version': info['tls_version'],
            'sni': info['sni'],
            'size': info['size'],
            'hex_preview': info['hex_preview'],
            'full_hex': data.hex(),
            'ascii_preview': data.decode('utf-8', errors='replace')[:512],
        }
        with self.lock:
            with open(self.traffic_log, 'a', encoding='utf-8') as f:
                f.write(json.dumps(entry) + '\n')
        logger.info("[PROBE %s:%s] %s -> %s (%sB)%s", proto, port, client_ip, info['type'], info['size'],
                    f" SNI={info['sni']}" if info['sni'] else "")

    def _tcp_listener(self, port: int):
        """Accept TCP connections on port and record the first 4 KB each client sends."""
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(('0.0.0.0', port))
            sock.listen(16)
            sock.settimeout(1.0)
            self.sockets.append(sock)
            logger.info("[PROBE] Listening TCP :%s", port)
            while self.running:
                try:
                    client, addr = sock.accept()
                except socket.timeout:
                    continue
                try:
                    client.settimeout(2.0)
                    data = client.recv(4096)
                    self._record_traffic('TCP', port, addr[0], data)
                except Exception as e:
                    log_error(logger, 'PROBE-002', "TCP :%s read from %s failed: %s", port, addr[0], e,
                              level=logging.WARNING)
                finally:
                    client.close()
        except OSError as e:
            log_error(logger, 'PROBE-001', "Skip TCP :%s (%s)", port, e, level=logging.WARNING)

    def _udp_listener(self, port: int):
        """Record every UDP datagram received on port."""
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.bind(('0.0.0.0', port))
            sock.settimeout(1.0)
            self.sockets.append(sock)
            logger.info("[PROBE] Listening UDP :%s", port)
            while self.running:
                try:
                    data, addr = sock.recvfrom(4096)
                    self._record_traffic('UDP', port, addr[0], data)
                except socket.timeout:
                    continue
                except OSError:
                    break
        except OSError as e:
            log_error(logger, 'PROBE-001', "Skip UDP :%s (%s)", port, e, level=logging.WARNING)

    def start_probe(self, tcp_ports=None, udp_ports=None):
        """
        Open all probe ports and block until Ctrl+C, then write the report.

        Args:
            tcp_ports: TCP ports (default RESEARCH_PROBE_PORTS['tcp']).
            udp_ports: UDP ports (default RESEARCH_PROBE_PORTS['udp']).
        """
        tcp_ports = tcp_ports or RESEARCH_PROBE_PORTS['tcp']
        udp_ports = udp_ports or RESEARCH_PROBE_PORTS['udp']
        self.running = True
        threads = []
        for p in tcp_ports:
            t = threading.Thread(target=self._tcp_listener, args=(p,), daemon=True)
            t.start()
            threads.append(t)
        for p in udp_ports:
            t = threading.Thread(target=self._udp_listener, args=(p,), daemon=True)
            t.start()
            threads.append(t)

        logger.info("PES 2018 (PS3) Stage 1 Traffic Probe running. Press Ctrl+C to stop and generate report.")
        try:
            while self.running:
                threading.Event().wait(0.5)
        except KeyboardInterrupt:
            self.stop_probe()
            self.generate_report()

    def stop_probe(self):
        """Stop all listeners and close their sockets."""
        self.running = False
        for s in self.sockets:
            try:
                s.close()
            except OSError:
                pass
        self.sockets.clear()

    def generate_report(self, output_file='connection_analysis.txt'):
        """
        Summarise discovered domains, ports/protocols, TLS versions and SNI names.

        Args:
            output_file: Where the text report is written.

        Returns:
            The report text (also printed).
        """
        domains = defaultdict(set)
        if os.path.exists(self.dns_log):
            with open(self.dns_log, 'r', encoding='utf-8') as f:
                for line in f:
                    if not line.strip():
                        continue
                    rec = json.loads(line)
                    domains[rec['domain']].add((rec['qtype'], rec['action']))

        ports_summary = defaultdict(int)
        tls_seen = set()
        sni_seen = set()
        if os.path.exists(self.traffic_log):
            with open(self.traffic_log, 'r', encoding='utf-8') as f:
                for line in f:
                    if not line.strip():
                        continue
                    rec = json.loads(line)
                    key = f"{rec['protocol']}:{rec['port']} ({rec['detected_type']})"
                    ports_summary[key] += 1
                    if rec.get('tls_version'):
                        tls_seen.add(rec['tls_version'])
                    if rec.get('sni'):
                        sni_seen.add(rec['sni'])

        lines = [
            "=== PES 2018 (PS3) Stage 1 Research Report - G442 Playstation ===",
            f"Generated: {datetime.now().isoformat()}",
            "",
            "1. Discovered Domains (from DNS Logger):",
        ]
        if domains:
            for dom, meta in sorted(domains.items()):
                meta_str = ", ".join(f"{qt}/{act}" for qt, act in sorted(meta))
                lines.append(f"   - {dom} [{meta_str}]")
        else:
            lines.append("   - (No DNS queries recorded yet)")

        lines.append("")
        lines.append("2. Observed Ports & Protocols (from Traffic Probe):")
        if ports_summary:
            for key, count in sorted(ports_summary.items()):
                lines.append(f"   - {key}: {count} packets")
        else:
            lines.append("   - (No traffic recorded yet)")

        lines.append("")
        lines.append("3. TLS / Security Assessment (Tahap 1 Titik Keputusan):")
        lines.append(f"   - TLS Versions Seen: {', '.join(sorted(tls_seen)) if tls_seen else 'None'}")
        lines.append(f"   - SNI Hostnames Seen: {', '.join(sorted(sni_seen)) if sni_seen else 'None'}")

        report = "\n".join(lines) + "\n"
        with open(output_file, 'w', encoding='utf-8') as f:
            f.write(report)
        print(report)
        return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="PES 2018 (PS3) Stage 1 Research Analyzer")
    parser.add_argument('--probe', action='store_true', help="Start live TCP/UDP research probe")
    parser.add_argument('--analyze', action='store_true', help="Generate connection_analysis.txt from logs")
    args = parser.parse_args()

    setup_logging()
    analyzer = PES2018Stage1Analyzer()
    if args.probe:
        analyzer.start_probe()
    else:
        analyzer.generate_report()
