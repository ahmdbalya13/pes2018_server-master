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
from core.error_tracker import ErrorTracker
from core.ncl_rpc_handlers import PES2018NCLDispatcher
from network.ncl_codec import NCL_HEADER_SIZE, NCL_VALID_FLAGS, NCLCodec, NCLCompoundAssembler, ncl_xor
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
        error_tracker=None,
    ):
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
            subscriptions=getattr(state, 'subscriptions', None),
            public_ip=getattr(state, 'public_ip', None),
            local_ip=getattr(state, 'local_ip', None),
        )
        if state is not None:
            state.ncl_dispatcher = self.dispatcher
        self.lock = threading.Lock()
        self.clients_lock = threading.Lock()
        self.active_clients = {}
        self.running = False
        self.server_sock = None
        self.logger = logging.getLogger('PES2018_GATE_12000')
        self.error_tracker = error_tracker or getattr(state, 'error_tracker', None) or ErrorTracker(log_dir=self.log_dir)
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
                f.write(json.dumps(entry, default=str) + '\n')

    @staticmethod
    def _peek_ncl_frame_len(buf: bytearray):
        """If buf starts with a Konami NCL wire header, return total expected frame length (24 + payload_len)."""
        if len(buf) < 8:
            return None
        unx = ncl_xor(bytes(buf[:8]))
        flags, payload_len, _seq = struct.unpack('>HHI', unx)
        if flags in NCL_VALID_FLAGS and payload_len <= 65535 and (payload_len % 8 == 0):
            return NCL_HEADER_SIZE + payload_len
        return None

    @staticmethod
    def _session_key(client_ip: str, client_port: int = 0) -> str:
        return f"{client_ip}:{client_port}" if client_port else client_ip

    def _register_active_client(self, session_key: str, client_sock: socket.socket, send_lock: threading.Lock):
        with self.clients_lock:
            self.active_clients[session_key] = (client_sock, send_lock)

    def _unregister_active_client(self, session_key: str, client_sock: socket.socket):
        removed = False
        with self.clients_lock:
            cur = self.active_clients.get(session_key)
            if cur is not None and cur[0] is client_sock:
                del self.active_clients[session_key]
                removed = True
        if removed and self.dispatcher is not None and hasattr(self.dispatcher, 'release_session_socket'):
            self.dispatcher.release_session_socket(session_key)

    def kick_session(self, session_key: str) -> bool:
        """Force-close a specific active TCP 12000 session (ip:port or ip) without affecting peers on the same IP."""
        if not session_key:
            return False
        with self.clients_lock:
            entry = self.active_clients.pop(session_key, None)
        if self.dispatcher is not None:
            self.dispatcher.evict_player_session(session_key)
        if entry is not None:
            sock, _lock = entry
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass
            print(f"[GATE:{self.port}] Kicked active PS3 connection for {session_key}")
            return True
        return False

    def kick_ip(self, target_ip: str) -> bool:
        """Force-close active TCP 12000 socket(s) matching target_ip and clean up their sessions."""
        if not target_ip:
            return False
        with self.clients_lock:
            matched_keys = [
                key for key in self.active_clients.keys()
                if key == target_ip or key.startswith(f"{target_ip}:")
            ]
        kicked = False
        for key in matched_keys:
            if self.kick_session(key):
                kicked = True
        if not matched_keys and self.dispatcher is not None:
            self.dispatcher.evict_player_session(target_ip)
        return kicked

    def _send_push_frame(
        self,
        target_ip: str,
        target_sock: socket.socket,
        target_lock: threading.Lock,
        push_map: dict,
        seq: int,
    ) -> bool:
        push_seq = int(push_map.get('rqid') or 1)
        push_bytes = self.ncl.encode_rpc_frame(push_map, seq=push_seq)
        try:
            with target_lock:
                target_sock.sendall(push_bytes)
        except OSError as exc:
            self.logger.warning(f"Failed sending push {push_map.get('msgid')} to {target_ip}: {exc}")
            self.error_tracker.log_error(
                category='PUSH_SEND_ERROR',
                client_ip=target_ip,
                message=f"Failed sending push {push_map.get('msgid')} (rqid={push_map.get('rqid')}): {exc}",
                exc=exc,
            )
            return False
        self.error_tracker.inspect_outgoing_rpc(target_ip, push_map, len(push_bytes), is_push=True)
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
        print(
            f"[GATE:{self.port}] Sent NCL RPC push ({len(push_bytes)}B) to {target_ip} -> "
            f"{push_map.get('msgid')} (rqid={push_map.get('rqid')}, result={push_map.get('result')})"
        )
        return True

    def _flush_all_pending_pushes(
        self,
        caller_ip: str,
        caller_sock: socket.socket,
        caller_lock: threading.Lock,
        seq: int,
        caller_port: int = 0,
    ):
        all_pushes = self.dispatcher.pop_all_pending_pushes()
        if not all_pushes:
            return

        caller_key = self._session_key(caller_ip, caller_port)
        # Deliver pushes queued for caller first on the current socket, then cross-PS3 pushes on peer MENU sockets
        ordered_targets = []
        if caller_key in all_pushes:
            ordered_targets.append((caller_key, all_pushes.pop(caller_key)))
        if caller_ip != caller_key and caller_ip in all_pushes:
            ordered_targets.append((caller_ip, all_pushes.pop(caller_ip)))
        ordered_targets.extend(all_pushes.items())

        for target_key, push_list in ordered_targets:
            target_ip = str(target_key).split(':', 1)[0]
            if target_key in (caller_key, caller_ip):
                target_sock, target_lock = caller_sock, caller_lock
            else:
                with self.clients_lock:
                    entry = self.active_clients.get(target_key)
                    if entry is None and ':' not in str(target_key):
                        for k, v in self.active_clients.items():
                            if k == target_key or k.startswith(f"{target_key}:"):
                                entry = v
                                break
                if entry is None:
                    continue
                target_sock, target_lock = entry

            for push_map in push_list:
                # Give caller PS3 200ms after OUT CMD_START_MATCHING to register CmdWatchMatching before FINISH push
                if target_key in (caller_key, caller_ip) and push_map.get('msgid') == 'CMD_WATCH_MATCHING':
                    timer = threading.Timer(
                        0.2,
                        self._send_push_frame,
                        args=(target_ip, target_sock, target_lock, push_map, seq),
                    )
                    timer.daemon = True
                    timer.start()
                    continue
                if not self._send_push_frame(target_ip, target_sock, target_lock, push_map, seq):
                    break

    def _process_one_frame(
        self,
        data: bytes,
        seq: int,
        client_sock: socket.socket,
        send_lock: threading.Lock,
        client_ip: str,
        client_port: int,
        compound_assembler=None,
    ):
        info = self.decoder.analyze_bytes(data)
        ncl_info = None
        awaiting_compound = False
        if NCLCodec.is_ncl_wire_frame(data):
            info['type'] = 'Konami NCL Frame'
            ncl_info = self.ncl.decode_frame(data)
            if compound_assembler is not None and isinstance(ncl_info.get('compound'), dict):
                assembled = compound_assembler.feed(ncl_info)
                if assembled is not None:
                    ncl_info['msgpack'] = assembled
                elif ncl_info['compound'].get('role') in ('start', 'mid'):
                    awaiting_compound = True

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

        if ncl_info is not None:
            if not ncl_info.get('md5_valid'):
                self.error_tracker.log_error(
                    category='NCL_MD5_ERROR',
                    client_ip=client_ip,
                    message=f"Invalid NCL frame MD5 (seq={seq}, size={len(data)}B)",
                    details={'flags': ncl_info.get('flags_hex'), 'payload_len': ncl_info.get('payload_len')},
                )
            elif not awaiting_compound and not isinstance(ncl_info.get('msgpack'), dict):
                self.error_tracker.log_error(
                    category='NCL_DECODE_ERROR',
                    client_ip=client_ip,
                    message=f"Could not decode MessagePack inside NCL frame (seq={seq}, size={len(data)}B)",
                    details={'decrypted_hex': ncl_info.get('decrypted_hex')},
                )
        elif info['type'] == 'Unknown PES Data':
            self.error_tracker.log_error(
                category='NON_NCL_PACKET',
                client_ip=client_ip,
                message=f"Unexpected non-NCL packet on Gate port {self.port} ({len(data)}B)",
                details={'hex_prefix': data[:64].hex()},
            )

        if ncl_info and isinstance(ncl_info.get('msgpack'), dict):
            rpc = ncl_info['msgpack']
            session_key = self._session_key(client_ip, client_port)
            self.error_tracker.inspect_incoming_rpc(client_ip, rpc, len(data))
            is_disconnect = rpc.get('msgid') == 'CMD_DISCONNECT'
            if not is_disconnect:
                self._register_active_client(session_key, client_sock, send_lock)
            print(f"[GATE:{self.port}] Decrypted RPC: {json.dumps(rpc, default=str)}")
            try:
                resp_map, reply_bytes = self._build_rpc_response_with_map(
                    ncl_info,
                    client_ip=client_ip,
                    client_port=client_port,
                )
            except Exception as exc:
                self.error_tracker.log_error(
                    category='RPC_DISPATCH_ERROR',
                    client_ip=client_ip,
                    message=f"Exception handling {rpc.get('msgid')} (rqid={rpc.get('rqid')}): {exc}",
                    details={'rpc': rpc},
                    exc=exc,
                )
                raise
            if reply_bytes:
                with send_lock:
                    client_sock.sendall(reply_bytes)
                self.error_tracker.inspect_outgoing_rpc(client_ip, resp_map, len(reply_bytes), is_push=False)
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
                print(
                    f"[GATE:{self.port}] Sent NCL RPC reply ({len(reply_bytes)}B) -> "
                    f"{resp_map.get('msgid')} (rqid={resp_map.get('rqid')}, result={resp_map.get('result')})"
                )
            self._flush_all_pending_pushes(
                caller_ip=client_ip,
                caller_sock=client_sock,
                caller_lock=send_lock,
                seq=seq,
                caller_port=client_port,
            )
            force_kick = bool(resp_map.get('_force_disconnect'))
            if force_kick:
                kick_reason = resp_map.get('_kick_reason', 'subscription_expired')
                print(f"[GATE:{self.port}] [SUBSCRIPTION_KICK] Disconnecting {session_key} -> {kick_reason}")
                self.error_tracker.log_error(
                    category='SUBSCRIPTION_KICK',
                    client_ip=client_ip,
                    message=f"PS3 kicked due to expired/blocked PSN access: {kick_reason}",
                    include_context=False,
                )
            if is_disconnect or force_kick:
                self._unregister_active_client(session_key, client_sock)
            return is_disconnect or force_kick
        return False

    def handle_client(self, client_sock: socket.socket, addr):
        client_ip, client_port = addr[0], addr[1]
        session_key = self._session_key(client_ip, client_port)
        self.logger.info(f"[GATE:{self.port}] Connection accepted from {session_key} (tls={self.use_tls})")
        print(f"[GATE:{self.port}] Connection accepted from {session_key} (tls={self.use_tls})")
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
            compound_assembler = NCLCompoundAssembler()
            # Keep MENU/LOBBY TCP connections alive across 30s heartbeats while player navigates menus or plays matches
            client_sock.settimeout(10.0)
            idle_seconds = 0

            while self.running:
                try:
                    chunk = client_sock.recv(8192)
                except socket.timeout:
                    idle_seconds += 10
                    if seq == 0 and idle_seconds >= 10:
                        print(f"[GATE:{self.port}] {client_ip}:{client_port} sent 0 bytes in 10s (closing idle connection)")
                        break
                    if idle_seconds >= 1800:
                        print(f"[GATE:{self.port}] {client_ip}:{client_port} idle for 1800s (closing session)")
                        break
                    continue

                if not chunk:
                    print(f"[GATE:{self.port}] {client_ip}:{client_port} closed connection (after {seq} packets)")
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
                            frame_bytes, seq, client_sock, send_lock, client_ip, client_port,
                            compound_assembler=compound_assembler,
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
            print(f"[GATE:{self.port}] TLS Handshake error from {client_ip}:{client_port}: {e}")
            self.error_tracker.log_error(
                category='TLS_ERROR',
                client_ip=client_ip,
                message=f"TLS handshake error on port {client_port}: {e}",
                exc=e,
            )
            self._log_event({
                'timestamp': datetime.now().isoformat(),
                'event': 'tls_error',
                'client_ip': client_ip,
                'client_port': client_port,
                'error': str(e),
            })
        except Exception as e:
            self.logger.error(f"Gate client error {addr}: {e}")
            self.error_tracker.log_error(
                category='GATE_CLIENT_ERROR',
                client_ip=client_ip,
                message=f"Unhandled Gate exception from {client_ip}:{client_port}: {e}",
                exc=e,
            )
        finally:
            self._unregister_active_client(session_key, client_sock)
            try:
                client_sock.close()
            except OSError:
                pass

    def _build_rpc_response_with_map(self, ncl_info: dict, client_ip: str = '127.0.0.1', client_port: int = 0):
        rpc = ncl_info['msgpack']
        resp_map = self.dispatcher.handle_rpc(rpc, client_ip=client_ip, client_port=client_port or None)
        wire_map = {k: v for k, v in resp_map.items() if not str(k).startswith('_')}
        wire_bytes = self.ncl.encode_rpc_frame(wire_map, seq=int(ncl_info.get('seq', 1)))
        return resp_map, wire_bytes

    def _build_rpc_response(self, ncl_info: dict, client_ip: str = '127.0.0.1', client_port: int = 0) -> bytes:
        _resp_map, wire_bytes = self._build_rpc_response_with_map(ncl_info, client_ip=client_ip, client_port=client_port)
        return wire_bytes

    def start(self):
        self.server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.server_sock.bind((self.host, self.port))
        self.server_sock.listen(16)
        self.server_sock.settimeout(1.0)
        self.running = True

        print(f"[GATE:{self.port}] PES 2018 PS3 Gate/Account/Menu NCL Server listening on {self.host}:{self.port} (tls={self.use_tls})")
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
