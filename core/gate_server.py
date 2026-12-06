"""
Konami NCL Gate / Account / Menu TCP server for PES 2018 (PS3) on port 12000.

Reassembles NCL frames from the TCP stream, decodes them with NCLCodec, hands the RPC
map to PES2018NCLDispatcher, sends the encoded reply, then flushes any queued pushes
(room/lobby watch events) to the caller and to the other connected PS3 consoles.
Every packet, reply and push is appended to logs/gate_12000_packets.jsonl.
"""

import json
import logging
import os
import socket
import ssl
import struct
import sys
import threading
from datetime import datetime
from pathlib import Path

_ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT_DIR not in sys.path:
    sys.path.insert(0, _ROOT_DIR)

from config.config import DNS_CONFIG, NCL_CONFIG, SERVER_CONFIG, get_local_lan_ip
from config.logging_setup import log_error, setup_logging
from core.ncl_rpc_handlers import PES2018NCLDispatcher
from network.ncl_codec import NCL_HEADER_SIZE, NCL_VALID_FLAGS, NCLCodec, ncl_xor
from network.packet_decoder import PESPacketDecoder


class PES2018GateServer:
    """
    TCP Gate / Account / Menu NCL Server for PES 2018 (PS3) on port 12000.
    Handles full Konami NCL stream framing, Blowfish-ECB + MD5 + XOR decoding/encoding,
    and dispatches GATE, ACCOUNT, MENU, Friendly Match Lobby, and Quick Match RPCs.
    """

    def __init__(
        self,
        host='0.0.0.0',
        port=None,
        log_dir='logs',
        use_tls=False,
        dispatcher=None,
        state=None,
    ):
        """
        Args:
            host: Bind address.
            port: TCP port; defaults to SERVER_CONFIG['gate_tcp_port'] (12000).
            log_dir: Directory for gate_12000_packets.jsonl.
            use_tls: Wrap connections in TLS 1.0-1.2 (experimental; real PS3 traffic is plain NCL).
            dispatcher: RPC dispatcher to use; built from `state` when omitted.
            state: Shared PES2018ServerState (profiles, lobbies, matches, LAN IP). When given,
                the dispatcher is also attached to it so the HTTP WEB_API can reuse it.
        """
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
        self.lan_ip = (
            (state.lan_ip if state is not None else None)
            or DNS_CONFIG.get('target_ip')
            or get_local_lan_ip()
        )
        self.dispatcher = dispatcher or PES2018NCLDispatcher(
            lan_ip=self.lan_ip,
            gate_port=self.port,
            http_port=SERVER_CONFIG.get('http_port', 80),
            profiles=getattr(state, 'profiles', None),
            lobbies=getattr(state, 'lobbies', None),
            matches=getattr(state, 'matches', None),
        )
        if state is not None:
            state.ncl_dispatcher = self.dispatcher
        self.lock = threading.Lock()
        self.clients_lock = threading.Lock()
        self.active_clients = {}
        self.running = False
        self.server_sock = None
        self.logger = logging.getLogger('PES2018_GATE_12000')
        self.ssl_ctx = self._build_ssl_context() if self.use_tls else None

    def _build_ssl_context(self) -> ssl.SSLContext:
        """
        Build a TLS 1.0-1.2 server context from certs/server.crt and certs/server.key.

        A self-signed certificate is generated first if either file is missing.
        """
        cert_dir = Path('certs')
        cert_file = cert_dir / 'server.crt'
        key_file = cert_dir / 'server.key'
        if not cert_file.exists() or not key_file.exists():
            from tools.generate_certificates import generate_certificates
            generate_certificates(cert_dir)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(str(cert_file), str(key_file))
        ctx.verify_mode = ssl.CERT_NONE
        ctx.minimum_version = ssl.TLSVersion.TLSv1
        ctx.maximum_version = ssl.TLSVersion.TLSv1_2
        return ctx

    def _log_event(self, entry: dict):
        """Append one event as a JSON line to gate_12000_packets.jsonl (thread-safe)."""
        with self.lock:
            with open(self.jsonl_path, 'a', encoding='utf-8') as f:
                f.write(json.dumps(entry, default=str) + '\n')

    @staticmethod
    def _peek_ncl_frame_len(buf: bytearray):
        """
        Read the total length of the NCL frame at the start of a receive buffer.

        Args:
            buf: Bytes received so far on this connection.

        Returns:
            24 + payload_len if buf starts with a plausible NCL header, otherwise None
            (fewer than 8 bytes buffered, or not NCL at all).
        """
        if len(buf) < 8:
            return None
        unx = ncl_xor(bytes(buf[:8]))
        flags, payload_len, _seq = struct.unpack('>HHI', unx)
        if flags in NCL_VALID_FLAGS and payload_len % 8 == 0:
            return NCL_HEADER_SIZE + payload_len
        return None

    def _register_active_client(self, client_ip: str, client_sock: socket.socket, send_lock: threading.Lock):
        """Remember the latest socket of a PS3 so pushes from other consoles can reach it."""
        with self.clients_lock:
            self.active_clients[client_ip] = (client_sock, send_lock)

    def _unregister_active_client(self, client_ip: str, client_sock: socket.socket):
        """Forget a PS3 socket, but only if it is still the one registered for that IP."""
        with self.clients_lock:
            cur = self.active_clients.get(client_ip)
            if cur is not None and cur[0] is client_sock:
                del self.active_clients[client_ip]

    def _flush_all_pending_pushes(self, caller_ip: str, caller_sock: socket.socket, caller_lock: threading.Lock, seq: int):
        """
        Send every push queued by the dispatcher.

        Pushes for the caller go out first on the caller's own socket; pushes for other
        PS3 consoles go to their registered MENU sockets. Targets that are not connected
        are skipped (their pushes are dropped).

        Args:
            caller_ip: IP of the PS3 whose request triggered the pushes.
            caller_sock: That PS3's socket.
            caller_lock: Send lock of caller_sock.
            seq: Packet counter of the triggering request (for the log only).
        """
        all_pushes = self.dispatcher.pop_all_pending_pushes()
        if not all_pushes:
            return

        # Deliver pushes queued for caller first on the current socket, then cross-PS3 pushes on peer MENU sockets
        ordered_targets = []
        if caller_ip in all_pushes:
            ordered_targets.append((caller_ip, all_pushes.pop(caller_ip)))
        ordered_targets.extend(all_pushes.items())

        for target_ip, push_list in ordered_targets:
            if target_ip == caller_ip:
                target_sock, target_lock = caller_sock, caller_lock
            else:
                with self.clients_lock:
                    entry = self.active_clients.get(target_ip)
                if entry is None:
                    continue
                target_sock, target_lock = entry

            for push_map in push_list:
                push_seq = int(push_map.get('rqid') or 1)
                push_bytes = self.ncl.encode_rpc_frame(push_map, seq=push_seq)
                try:
                    with target_lock:
                        target_sock.sendall(push_bytes)
                except OSError as exc:
                    log_error(self.logger, 'GATE-003', "Failed sending push %s to %s: %s",
                              push_map.get('msgid'), target_ip, exc, level=logging.WARNING)
                    break
                self._log_event({
                    'timestamp': datetime.now().isoformat(),
                    'event': 'rpc_push',
                    'seq': seq,
                    'client_ip': target_ip,
                    'size': len(push_bytes),
                    'msgid': push_map.get('msgid'),
                    'rqid': push_map.get('rqid'),
                    'result': push_map.get('result'),
                    'reply_obj': push_map,
                })
                self.logger.info(
                    "[GATE:%s] Sent NCL RPC push (%dB) to %s -> %s (rqid=%s, result=%s)",
                    self.port, len(push_bytes), target_ip,
                    push_map.get('msgid'), push_map.get('rqid'), push_map.get('result'),
                )

    def _process_one_frame(
        self,
        data: bytes,
        seq: int,
        client_sock: socket.socket,
        send_lock: threading.Lock,
        client_ip: str,
        client_port: int,
    ) -> bool:
        """
        Log one received frame and, if it holds an RPC, reply and flush pending pushes.

        Args:
            data: One NCL frame (or a non-NCL chunk such as a TLS/HTTP probe).
            seq: Per-connection packet counter.
            client_sock: Socket to reply on.
            send_lock: Lock guarding writes to client_sock.
            client_ip: PS3 IP address.
            client_port: PS3 source port.

        Returns:
            True if the frame was CMD_DISCONNECT and the connection should be closed.
        """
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
        }
        self._log_event(entry)
        self.logger.info(
            "[GATE:%s] Packet #%s from %s:%s -> %s (%dB)%s%s\n  HEX: %s",
            self.port, seq, client_ip, client_port, info['type'], len(data),
            f" SNI={info['sni']}" if info['sni'] else "",
            (
                f" [flags={ncl_info['flags_hex']} len={ncl_info['payload_len']} "
                f"seq={ncl_info['seq']} md5_ok={ncl_info['md5_valid']}]"
                if ncl_info else ""
            ),
            data.hex(),
        )

        if ncl_info is None:
            log_error(self.logger, 'GATE-006', "Non-NCL data from %s:%s on gate port (%s, %dB)",
                      client_ip, client_port, info['type'], len(data), level=logging.WARNING)
        else:
            if not ncl_info['md5_valid']:
                log_error(self.logger, 'GATE-004', "NCL frame #%s from %s:%s has an invalid MD5 checksum",
                          seq, client_ip, client_port, level=logging.WARNING)
            if not isinstance(ncl_info.get('msgpack'), dict):
                log_error(self.logger, 'GATE-005', "NCL frame #%s from %s:%s could not be decrypted into an RPC map",
                          seq, client_ip, client_port, level=logging.WARNING)

        if ncl_info and isinstance(ncl_info.get('msgpack'), dict):
            rpc = ncl_info['msgpack']
            is_disconnect = rpc.get('msgid') == 'CMD_DISCONNECT'
            if not is_disconnect:
                self._register_active_client(client_ip, client_sock, send_lock)
            self.logger.info("[GATE:%s] Decrypted RPC: %s", self.port, json.dumps(rpc, default=str))
            resp_map, reply_bytes = self._build_rpc_response_with_map(ncl_info, client_ip=client_ip)
            if reply_bytes:
                with send_lock:
                    client_sock.sendall(reply_bytes)
                self._log_event({
                    'timestamp': datetime.now().isoformat(),
                    'event': 'rpc_reply',
                    'seq': seq,
                    'client_ip': client_ip,
                    'client_port': client_port,
                    'size': len(reply_bytes),
                    'msgid': resp_map.get('msgid'),
                    'rqid': resp_map.get('rqid'),
                    'result': resp_map.get('result'),
                    'reply_obj': resp_map,
                })
                self.logger.info(
                    "[GATE:%s] Sent NCL RPC reply (%dB) -> %s (rqid=%s, result=%s)",
                    self.port, len(reply_bytes),
                    resp_map.get('msgid'), resp_map.get('rqid'), resp_map.get('result'),
                )
            self._flush_all_pending_pushes(
                caller_ip=client_ip,
                caller_sock=client_sock,
                caller_lock=send_lock,
                seq=seq,
            )
            if is_disconnect:
                self._unregister_active_client(client_ip, client_sock)
            return is_disconnect
        return False

    def handle_client(self, client_sock: socket.socket, addr):
        """
        Serve one PS3 TCP connection until it closes, sends CMD_DISCONNECT or goes idle.

        A connection that sends nothing in its first 10 seconds is closed; an active
        MENU session may stay idle for up to 30 minutes (heartbeats, matches).

        Args:
            client_sock: Accepted socket.
            addr: (ip, port) of the PS3.
        """
        client_ip, client_port = addr[0], addr[1]
        self.logger.info("[GATE:%s] Connection accepted from %s:%s (tls=%s)", self.port, client_ip, client_port, self.use_tls)
        self._log_event({
            'timestamp': datetime.now().isoformat(),
            'event': 'connected',
            'client_ip': client_ip,
            'client_port': client_port,
            'tls_mode': self.use_tls,
        })

        send_lock = threading.Lock()
        try:
            if self.use_tls and self.ssl_ctx:
                client_sock.settimeout(10.0)
                client_sock = self.ssl_ctx.wrap_socket(client_sock, server_side=True)

            seq = 0
            rx_buf = bytearray()
            # Keep MENU/LOBBY TCP connections alive across 30s heartbeats while player navigates menus or plays matches
            client_sock.settimeout(10.0)
            idle_seconds = 0

            while self.running:
                try:
                    chunk = client_sock.recv(8192)
                except socket.timeout:
                    idle_seconds += 10
                    if seq == 0 and idle_seconds >= 10:
                        self.logger.info("[GATE:%s] %s:%s sent 0 bytes in 10s (closing idle connection)",
                                         self.port, client_ip, client_port)
                        break
                    if idle_seconds >= 1800:
                        self.logger.info("[GATE:%s] %s:%s idle for 1800s (closing session)",
                                         self.port, client_ip, client_port)
                        break
                    continue

                if not chunk:
                    self.logger.info("[GATE:%s] %s:%s closed connection (after %s packets)",
                                     self.port, client_ip, client_port, seq)
                    break

                idle_seconds = 0
                rx_buf.extend(chunk)

                # Extract all complete Konami NCL frames from TCP stream buffer
                while len(rx_buf) > 0:
                    expected_len = self._peek_ncl_frame_len(rx_buf)
                    if expected_len is not None:
                        if len(rx_buf) < expected_len:
                            break  # Wait for remaining TCP segment(s) of this NCL frame
                        frame_bytes = bytes(rx_buf[:expected_len])
                        del rx_buf[:expected_len]
                        should_close = self._process_one_frame(
                            frame_bytes, seq, client_sock, send_lock, client_ip, client_port
                        )
                        seq += 1
                        if should_close:
                            return
                    elif len(rx_buf) < 8:
                        break  # Wait until 8-byte NCL header is available
                    else:
                        # Non-NCL packet (e.g. TLS probe or HTTP test)
                        raw_bytes = bytes(rx_buf)
                        rx_buf.clear()
                        self._process_one_frame(
                            raw_bytes, seq, client_sock, send_lock, client_ip, client_port
                        )
                        seq += 1

        except ssl.SSLError as e:
            log_error(self.logger, 'GATE-002', "TLS handshake error from %s:%s: %s",
                      client_ip, client_port, e, level=logging.WARNING)
            self._log_event({
                'timestamp': datetime.now().isoformat(),
                'event': 'tls_error',
                'client_ip': client_ip,
                'client_port': client_port,
                'error': str(e),
            })
        except Exception as e:
            log_error(self.logger, 'GATE-001', "Gate client error %s:%s: %s", client_ip, client_port, e, exc_info=True)
        finally:
            self._unregister_active_client(client_ip, client_sock)
            try:
                client_sock.close()
            except OSError:
                pass

    def _build_rpc_response_with_map(self, ncl_info: dict, client_ip: str = '127.0.0.1'):
        """
        Dispatch a decoded RPC and encode the reply.

        Args:
            ncl_info: Result of NCLCodec.decode_frame with a decoded 'msgpack' map.
            client_ip: PS3 IP used to look up the caller's identity.

        Returns:
            (reply_map, reply_wire_bytes); the reply echoes the request seq.
        """
        rpc = ncl_info['msgpack']
        resp_map = self.dispatcher.handle_rpc(rpc, client_ip=client_ip)
        wire_bytes = self.ncl.encode_rpc_frame(resp_map, seq=int(ncl_info.get('seq', 1)))
        return resp_map, wire_bytes

    def _build_rpc_response(self, ncl_info: dict, client_ip: str = '127.0.0.1') -> bytes:
        """Same as _build_rpc_response_with_map but returns only the wire bytes."""
        _resp_map, wire_bytes = self._build_rpc_response_with_map(ncl_info, client_ip=client_ip)
        return wire_bytes

    def start(self):
        """Bind, listen and serve each PS3 connection on its own thread (blocks until stop())."""
        self.server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.server_sock.bind((self.host, self.port))
        self.server_sock.listen(16)
        self.server_sock.settimeout(1.0)
        self.running = True

        self.logger.info("[GATE:%s] PES 2018 PS3 Gate/Account/Menu NCL Server listening on %s:%s (tls=%s)",
                         self.port, self.host, self.port, self.use_tls)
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
        """Stop accepting connections and close the listening socket."""
        self.running = False
        if self.server_sock:
            try:
                self.server_sock.close()
            except OSError:
                pass
            self.server_sock = None


if __name__ == '__main__':
    setup_logging()
    PES2018GateServer().start()
