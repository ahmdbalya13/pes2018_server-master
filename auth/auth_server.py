import json
import logging
import os
import sys
import socket
import ssl
import threading
from datetime import datetime
from pathlib import Path

_ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT_DIR not in sys.path:
    sys.path.insert(0, _ROOT_DIR)

from config.config import SERVER_CONFIG, get_local_lan_ip

os.makedirs('logs', exist_ok=True)
logging.basicConfig(
    filename='logs/auth_server.log',
    level=logging.INFO,
    format='%(asctime)s - %(message)s',
)
logger = logging.getLogger('PES2018_AUTH_SERVER')


class PESAuthServer:
    """
    PES 2018 (PS3) Gate / Auth Server.
    Uses PS3-compatible TLS (TLS 1.0 - 1.2) instead of TLS 1.3-only.
    Never stores PSN credentials (Proposal Section 4.2 & 10).
    """

    def __init__(self, host='0.0.0.0', port=None, target_ip=None):
        self.host = host
        self.port = port or SERVER_CONFIG.get('auth_port', 50137)
        self.target_ip = target_ip or get_local_lan_ip()
        self.cert_path = Path("certs")
        self.cert_path.mkdir(exist_ok=True)
        self.cert_file = self.cert_path / "server.crt"
        self.key_file = self.cert_path / "server.key"

        if not self.cert_file.exists() or not self.key_file.exists():
            from generate_certificates import generate_certificates
            generate_certificates(self.cert_path)

        self.context = self._setup_ssl_context()
        self.running = False

    def _setup_ssl_context(self):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(str(self.cert_file), str(self.key_file))
        context.verify_mode = ssl.CERT_NONE
        # PS3 CellOS SSL stack typically negotiates TLS 1.0 - 1.2 (not TLS 1.3)
        context.minimum_version = ssl.TLSVersion.TLSv1
        context.maximum_version = ssl.TLSVersion.TLSv1_2
        return context

    def handle_client(self, client_socket, address):
        try:
            logger.info(f"PES 2018 PS3 auth connection from {address}")
            auth_response = {
                'status': 'authenticated',
                'game': 'PES2018',
                'platform': 'PS3',
                'timestamp': datetime.now().isoformat(),
                'redirect': {
                    'server': self.target_ip,
                    'port': SERVER_CONFIG.get('port', 5739),
                },
            }
            client_socket.send(json.dumps(auth_response).encode('utf-8'))

            while True:
                data = client_socket.recv(4096)
                if not data:
                    break
                logger.info(f"Auth payload from {address} ({len(data)}B): {data[:64].hex()}")
        except Exception as e:
            logger.error(f"Error handling client {address}: {e}")
        finally:
            try:
                client_socket.close()
            except OSError:
                pass

    def start(self):
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.running = True

        try:
            server.bind((self.host, self.port))
            server.listen(16)
            server.settimeout(1.0)
            logger.info(f"PES 2018 Auth server listening on {self.host}:{self.port}")
            print(f"[AUTH] PES 2018 PS3 Auth server listening on {self.host}:{self.port}")

            while self.running:
                try:
                    client, address = server.accept()
                except socket.timeout:
                    continue
                client.settimeout(30)
                try:
                    ssl_client = self.context.wrap_socket(client, server_side=True)
                    threading.Thread(
                        target=self.handle_client,
                        args=(ssl_client, address),
                        daemon=True,
                    ).start()
                except ssl.SSLError as e:
                    logger.error(f"TLS handshake error with {address}: {e}")
                    client.close()
        except Exception as e:
            logger.error(f"Auth server error: {e}")
        finally:
            server.close()


if __name__ == "__main__":
    PESAuthServer().start()
