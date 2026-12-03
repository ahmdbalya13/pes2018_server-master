import json
import logging
import os
import socket
import ssl
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

_ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT_DIR not in sys.path:
    sys.path.insert(0, _ROOT_DIR)

from config.config import DNS_CONFIG, NCL_CONFIG, SERVER_CONFIG, get_local_lan_ip
from network.ncl_codec import NCLCodec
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
        bf_hex = NCL_CONFIG.get('blowfish_key_hex')
        bf_key = bytes.fromhex(bf_hex) if bf_hex else None
        self.ncl = NCLCodec(
            blowfish_key=bf_key,
            endian=NCL_CONFIG.get('blowfish_endian', 'big'),
            md5_mode=NCL_CONFIG.get('md5_mode', 'header8_plus_cipher'),
        )
        self.lan_ip = DNS_CONFIG.get('target_ip') or get_local_lan_ip()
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
                ncl_info = None
                if NCLCodec.is_ncl_wire_frame(data):
                    info['type'] = 'Konami NCL Frame'
                    ncl_info = self.ncl.decode_frame(data)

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
                    'ncl': ncl_info,
                    'full_hex': data.hex(),
                    'ascii_preview': data.decode('utf-8', errors='replace')[:512],
                }
                self._log_event(entry)
                print(
                    f"[GATE:{self.port}] Packet #{seq} from {client_ip}:{client_port} -> "
                    f"{info['type']} ({len(data)}B)"
                    + (f" SNI={info['sni']}" if info['sni'] else "")
                    + (
                        f" [flags={ncl_info['flags_hex']} len={ncl_info['payload_len']} "
                        f"seq={ncl_info['seq']} md5_ok={ncl_info['md5_valid']}]"
                        if ncl_info else ""
                    )
                    + f"\n  HEX: {data.hex()}"
                )

                # If Blowfish key is configured and MessagePack RPC decoded, send NCL response
                if ncl_info and isinstance(ncl_info.get('msgpack'), dict):
                    rpc = ncl_info['msgpack']
                    print(f"[GATE:{self.port}] Decrypted RPC: {json.dumps(rpc, default=str)}")
                    reply_bytes = self._build_rpc_response(ncl_info)
                    if reply_bytes:
                        client_sock.sendall(reply_bytes)
                        print(f"[GATE:{self.port}] Sent NCL RPC reply ({len(reply_bytes)}B)")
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

    def _build_rpc_response(self, ncl_info: dict) -> bytes:
        rpc = ncl_info['msgpack']
        msgid = rpc.get('msgid', '')
        rqid = int(rpc.get('rqid', 1))

        if msgid == 'CMD_GET_SVRLIST':
            # Verified against PES 2018 PS3 EBOOT.ELF parser @ va=0x0159db04..0x0159e380:
            # - result MUST be string 'NOERR' (not integer 0)
            # - server_num (int) + svrlist items with svrtype, svraddr, svrport, player_num, max_player_num, svrgid
            # Routing 'MENU' back to self.port (12000) lets this NCL server handle subsequent MENU RPCs directly.
            svrlist = [
                {
                    'svrtype': 'GATE',
                    'svraddr': self.lan_ip,
                    'svrport': int(self.port),
                    'player_num': 0,
                    'max_player_num': 100,
                    'svrgid': 1,
                },
                {
                    'svrtype': 'MENU',
                    'svraddr': self.lan_ip,
                    'svrport': int(self.port),
                    'player_num': 0,
                    'max_player_num': 100,
                    'svrgid': 2,
                },
            ]
            resp_map = {
                'msgid': 'CMD_GET_SVRLIST',
                'rqid': rqid,
                'result': 'NOERR',
                'server_num': len(svrlist),
                'svrlist': svrlist,
            }
        elif msgid == 'CMD_GET_SVRVERSION':
            # Verified field names from EBOOT.ELF @ file=0x022ea374
            resp_map = {
                'msgid': 'CMD_GET_SVRVERSION',
                'rqid': rqid,
                'result': 'NOERR',
                'patch_version': rpc.get('patch_version', '1.05.02'),
                'dlc_version': rpc.get('dlc_version', '0.00'),
                'livedata_version': '0.00',
                'eula_version': 1,
                'eula_myclub_version': 1,
            }
        elif msgid == 'CMD_GET_SVRTIME':
            resp_map = {
                'msgid': 'CMD_GET_SVRTIME',
                'rqid': rqid,
                'result': 'NOERR',
                'date': int(time.time()),
            }
        else:
            # Default Konami NCL acknowledgement so subsequent MENU commands log & advance cleanly
            resp_map = {
                'msgid': msgid,
                'rqid': rqid,
                'result': 'NOERR',
            }

        return self.ncl.encode_rpc_frame(resp_map, seq=int(ncl_info.get('seq', 1)))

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
