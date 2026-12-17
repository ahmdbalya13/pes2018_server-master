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

from config.config import SERVER_CONFIG

MAGIC_COOKIE = b'\x21\x12\xa4\x42'


class STUNServer:
    """
    RFC 5389 / RFC 3489 STUN Server for PES 2018 (PS3) Local LAN (pes18-ps3*-stun.cs.konami.net).
    Responds directly to 0x0001 Binding Requests (including Konami 0xf000 custom attributes)
    without requiring WordPress/TURN 401 authentication.
    """

    def __init__(self, host='0.0.0.0', port=None, log_dir='logs', non_stun_handler=None):
        self.host = host
        self.port = port or SERVER_CONFIG.get('stun_port', 3478)
        self.log_dir = log_dir
        self.non_stun_handler = non_stun_handler
        self.sock = None
        self.running = False
        self.lock = threading.Lock()

        os.makedirs(self.log_dir, exist_ok=True)
        log_filename = os.path.join(self.log_dir, f"stun_server_{datetime.now().strftime('%Y-%m-%d')}.log")
        self.jsonl_path = os.path.join(self.log_dir, 'stun_requests.jsonl')

        self.logger = logging.getLogger('PES2018_STUN')
        self.logger.setLevel(logging.INFO)
        if not self.logger.handlers:
            fh = logging.FileHandler(log_filename, encoding='utf-8')
            fh.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))
            self.logger.addHandler(fh)

    @staticmethod
    def build_binding_response(data: bytes, client_addr) -> bytes:
        """
        Validate a STUN Binding Request (0x0001) and build a 0x0101 Binding Success Response
        containing both XOR-MAPPED-ADDRESS (0x0020) and MAPPED-ADDRESS (0x0001).
        Returns b'' if the packet is not a valid STUN Binding Request.
        """
        if len(data) < 20:
            return b''

        msg_type, msg_len = struct.unpack('!HH', data[:4])
        if msg_type != 0x0001 or len(data) < 20 + msg_len:
            return b''

        magic_and_txid = data[4:20]
        client_ip, client_port = client_addr[0], int(client_addr[1])
        ip_bytes = socket.inet_aton(client_ip)

        # XOR-MAPPED-ADDRESS (0x0020) for RFC 5389 clients
        xor_port = client_port ^ 0x2112
        xor_ip = bytes(ip_bytes[i] ^ MAGIC_COOKIE[i] for i in range(4))
        xor_mapped_attr = struct.pack('!HHBBH', 0x0020, 8, 0x00, 0x01, xor_port) + xor_ip

        # MAPPED-ADDRESS (0x0001) for legacy RFC 3489 / PS3 clients
        mapped_attr = struct.pack('!HHBBH', 0x0001, 8, 0x00, 0x01, client_port) + ip_bytes

        attrs = xor_mapped_attr + mapped_attr
        header = struct.pack('!HH', 0x0101, len(attrs)) + magic_and_txid
        return header + attrs

    def _log_exchange(self, addr, req_bytes: bytes, resp_bytes: bytes):
        entry = {
            'timestamp': datetime.now().isoformat(),
            'client_ip': addr[0],
            'client_port': addr[1],
            'req_size': len(req_bytes),
            'req_hex': req_bytes.hex(),
            'resp_size': len(resp_bytes),
            'resp_hex': resp_bytes.hex(),
        }
        with self.lock:
            with open(self.jsonl_path, 'a', encoding='utf-8') as f:
                f.write(json.dumps(entry) + '\n')
        self.logger.info(f"STUN Binding Success -> {addr[0]}:{addr[1]} (req={len(req_bytes)}B, resp={len(resp_bytes)}B)")
        print(f"[STUN] {addr[0]}:{addr[1]} -> Binding Success ({len(resp_bytes)}B)")

    def _send_raw(self, payload: bytes, addr):
        if self.sock:
            self.sock.sendto(payload, addr)

    def handle_request(self, data: bytes, addr):
        try:
            resp = self.build_binding_response(data, addr)
            if resp and self.sock:
                self.sock.sendto(resp, addr)
                self._log_exchange(addr, data, resp)
            elif self.non_stun_handler is not None:
                self.non_stun_handler(data, addr, self._send_raw)
            else:
                self.logger.warning(f"Ignored non-binding/malformed STUN packet from {addr}: {data[:32].hex()}")
        except Exception as e:
            self.logger.error(f"Error handling STUN packet from {addr}: {e}")

    def start(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind((self.host, self.port))
        self.sock.settimeout(1.0)
        self.running = True

        print(f"[STUN] PES 2018 PS3 STUN Server listening on {self.host}:{self.port}")
        self.logger.info(f"STUN server started on {self.host}:{self.port}")

        try:
            while self.running:
                try:
                    data, addr = self.sock.recvfrom(2048)
                except socket.timeout:
                    continue
                except OSError:
                    if not self.running:
                        break
                    raise
                self.handle_request(data, addr)
        except KeyboardInterrupt:
            print("\nShutting down STUN server...")
        finally:
            self.stop()

    def stop(self):
        self.running = False
        if self.sock:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None


def run_stun_server(host='0.0.0.0', port=None):
    server = STUNServer(host=host, port=port)
    server.start()


if __name__ == '__main__':
    run_stun_server()
