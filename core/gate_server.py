import json
import logging
import os
import socket
import ssl
import sys
import threading
from datetime import datetime
from pathlib import Path

_ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT_DIR not in sys.path:
    sys.path.insert(0, _ROOT_DIR)

from config.config import SERVER_CONFIG
from network.packet_decoder import PESPacketDecoder


class PES2018GateServer:
    """
    TCP Gate Server for PES 2018 (PS3) on pes18-ps3*-gate.cs.konami.net:12000.
    Captures full handshake packets (binary Konami NCL / TLS / HTTP) into logs/gate_12000_packets.jsonl
    and optionally wraps connections with PS3-compatible TLS 1.0-1.2 when use_tls=True.
    """

    def __init__(self, host='0.0.0.0', port=None, log_dir='logs', use_tls=False):
        self.host = host
        self.port = port or SERVER_CONFIG.get('gate_tcp_port', 12000)
        self.log_dir = log_dir
        self.use_tls = use_tls
        os.makedirs(self.log_dir, exist_ok=True)
        self.jsonl_path = os.path.join(self.log_dir, 'gate_12000_packets.jsonl')
        self.decoder = PESPacketDecoder()
        self.lock = threading.Lock()
        self.running = False
        self.server_sock = None
        self.logger = logging.getLogger('PES2018_GATE_12000')
        self.ssl_ctx = self._build_ssl_context() if self.use_tls else None

    def _build_ssl_context(self):
        cert_file = Path('certs/server.crt')
        key_file = Path('certs/server.key')
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(str(cert_file), str(key_file))
        ctx.verify_mode = ssl.CERT_NONE
        ctx.minimum_version = ssl.TLSVersion.TLSv1
        ctx.maximum_version = ssl.TLSVersion.TLSv1_2
        return ctx

    def _log_event(self, entry: dict):
        with self.lock:
            with open(self.jsonl_path, 'a', encoding='utf-8') as f:
                f.write(json.dumps(entry) + '\n')

    def handle_client(self, client_sock: socket.socket, addr):
        client_ip, client_port = addr[0], addr[1]
        print(f"[GATE:{self.port}] Connection accepted from {client_ip}:{client_port} (tls={self.use_tls})")
        self._log_event({
            'timestamp': datetime.now().isoformat(),
            'event': 'connected',
            'client_ip': client_ip,
            'client_port': client_port,
            'tls_mode': self.use_tls,
        })

        try:
            if self.use_tls and self.ssl_ctx:
                client_sock.settimeout(10.0)
                client_sock = self.ssl_ctx.wrap_socket(client_sock, server_side=True)

            seq = 0
            client_sock.settimeout(6.0)
            while self.running:
                try:
                    data = client_sock.recv(8192)
                except socket.timeout:
                    if seq == 0:
                        print(f"[GATE:{self.port}] {client_ip}:{client_port} sent 0 bytes in 6s (waiting for server greeting?)")
                        self._log_event({
                            'timestamp': datetime.now().isoformat(),
                            'event': 'client_waited_for_server_greeting',
                            'client_ip': client_ip,
                            'client_port': client_port,
                        })
                    break

                if not data:
                    print(f"[GATE:{self.port}] {client_ip}:{client_port} closed connection (after {seq} packets)")
                    break

                info = self.decoder.analyze_bytes(data)
                entry = {
                    'timestamp': datetime.now().isoformat(),
                    'event': 'packet',
                    'seq': seq,
                    'client_ip': client_ip,
                    'client_port': client_port,
                    'size': len(data),
                    'detected_type': info['type'],
                    'tls_version': info['tls_version'],
                    'sni': info['sni'],
                    'full_hex': data.hex(),
                    'ascii_preview': data.decode('utf-8', errors='replace')[:512],
                }
                self._log_event(entry)
                print(
                    f"[GATE:{self.port}] Packet #{seq} from {client_ip}:{client_port} -> "
                    f"{info['type']} ({len(data)}B)"
                    + (f" SNI={info['sni']}" if info['sni'] else "")
                    + f"\n  HEX: {data.hex()}"
                )
                seq += 1

        except ssl.SSLError as e:
            print(f"[GATE:{self.port}] TLS Handshake error from {client_ip}:{client_port}: {e}")
            self._log_event({
                'timestamp': datetime.now().isoformat(),
                'event': 'tls_error',
                'client_ip': client_ip,
                'client_port': client_port,
                'error': str(e),
            })
        except Exception as e:
            self.logger.error(f"Gate client error {addr}: {e}")
        finally:
            try:
                client_sock.close()
            except OSError:
                pass

    def start(self):
        self.server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.server_sock.bind((self.host, self.port))
        self.server_sock.listen(16)
        self.server_sock.settimeout(1.0)
        self.running = True

        print(f"[GATE:{self.port}] PES 2018 PS3 Gate TCP Server listening on {self.host}:{self.port} (tls={self.use_tls})")
        try:
            while self.running:
                try:
                    client, addr = self.server_sock.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break
                threading.Thread(
                    target=self.handle_client,
                    args=(client, addr),
                    daemon=True,
                ).start()
        finally:
            self.stop()

    def stop(self):
        self.running = False
        if self.server_sock:
            try:
                self.server_sock.close()
            except OSError:
                pass
            self.server_sock = None


if __name__ == '__main__':
    PES2018GateServer().start()
