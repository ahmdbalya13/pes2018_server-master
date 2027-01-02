import json
import os
import socket
import struct
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from unittest.mock import patch

from config.config import GAME_CONFIG, NCL_CONFIG
from core.server import create_server
from game.lobby_manager import LobbyManager
from game.match_manager import MatchManager
from game.profile_store import PlayerProfileStore
from network.dns_server import LocalDNS, parse_dns_question
from network.gamerelay_server import (
    GameRelayHandler,
    decode_key_exchange_259b,
    decode_state4_packet,
    encode_channel_chunk,
    encode_state4_packet,
    encode_transport_body,
    parse_channel_chunks,
    parse_transport_body,
    rc4_keystream,
)
from network.ncl_codec import BlowfishCipher, NCLCodec, msgpack_decode_one, msgpack_encode
from network.packet_decoder import PESPacketDecoder
from network.stun_server import STUNServer
from pes_analyzer import PES2018Stage1Analyzer


def build_dns_query(domain: str, qtype: int = 1, tx_id: int = 0x1234) -> bytes:
    header = struct.pack('!HHHHHH', tx_id, 0x0100, 1, 0, 0, 0)
    qname = b''.join(bytes([len(part)]) + part.encode('ascii') for part in domain.split('.')) + b'\x00'
    return header + qname + struct.pack('!HH', qtype, 1)


class TestPES2018Server(unittest.TestCase):
    def test_gamerelay_teamplay_forward_shadow_is_room_scoped_and_sends_nothing_extra(self):
        room_by_ip = {
            '192.168.1.23': 101,
            '192.168.1.29': 101,
            '192.168.1.30': 202,
        }
        handler = GameRelayHandler(teamplay_room_lookup=room_by_ip.get, enable_tick_thread=False)
        try:
            sent_by_addr = {}

            def send_fn(payload, target):
                sent_by_addr.setdefault(target, []).append(payload)

            def drain_decoded(target, skey):
                out = []
                for raw in sent_by_addr.pop(target, []):
                    dec = decode_state4_packet(raw, skey)
                    self.assertIsNotNone(dec)
                    pseq, f2, pong, rest = parse_transport_body(dec[1])
                    out.append((pseq, f2, pong, parse_channel_chunks(rest)))
                return out

            def send_s4(addr, skey, pseq, chunks_bytes, ping=False):
                body = encode_transport_body(pseq, chunks_bytes, ping_req=ping)
                handler.handle_packet(encode_state4_packet(body, skey), addr, send_fn)

            a1 = ('192.168.1.23', 12001)
            a2 = ('192.168.1.29', 12002)
            a3 = ('192.168.1.30', 12003)

            keys = {}
            for addr, probe in ((a1, b'1234567'), (a2, b'abcdefg'), (a3, b'7654321')):
                handler.handle_packet(probe, addr, send_fn)
                raw_hs = sent_by_addr.pop(addr)
                self.assertEqual(len(raw_hs), 1)
                skey = decode_key_exchange_259b(raw_hs[0])
                self.assertIsNotNone(skey)
                keys[addr] = skey

            self.assertEqual(len(set(keys.values())), 3)

            # Open Ch 0x05, 0x0e, 0x0f on all three clients
            nodes = {}
            last_topo_by_addr = {}
            for addr in (a1, a2, a3):
                c = encode_channel_chunk(
                    0x01, 0, reliable_segments=[(0, [b'\x80\x05', b'\x80\x0e', b'\x80\x0f'])]
                )
                send_s4(addr, keys[addr], 0, c)
                pkts = drain_decoded(addr, keys[addr])
                topo_items = [
                    item
                    for _, _, _, chs in pkts
                    for ch in chs
                    if ch['ch'] == 0x05
                    for _, item in ch['reliable']
                ]
                self.assertTrue(topo_items)
                last_topo = topo_items[-1]
                self.assertEqual(last_topo[0], handler.SERVER_NODE_ID)
                self.assertEqual(last_topo[1] & 0xC0, 0xC0)
                nodes[addr] = last_topo[1] & 0x1F
                last_topo_by_addr[addr] = last_topo

            # Drain any topology update queued on a1 if a2 joined after a1 opened Ch 0x05
            a1_updates = drain_decoded(a1, keys[a1])
            a1_topo_items = [
                item
                for _, _, _, chs in a1_updates
                for ch in chs
                if ch['ch'] == 0x05
                for _, item in ch['reliable']
            ]
            if a1_topo_items:
                self.assertEqual(list(a1_topo_items[-1]), [1, 0xC0 | nodes[a1], 0x80 | nodes[a2]])
            else:
                self.assertEqual(list(last_topo_by_addr[a1]), [1, 0xC0 | nodes[a1], 0x80 | nodes[a2]])
            self.assertEqual(list(last_topo_by_addr[a3]), [1, 0xC0 | nodes[a3]])  # room 202 isolated
            self.assertEqual(drain_decoded(a3, keys[a3]), [])  # room 202 isolated

            # Ch 0x0f broadcast from a2 reaches ONLY a1 with 2B src header, never a3
            send_s4(a2, keys[a2], 1, encode_channel_chunk(0x0F, 0, reliable_segments=[(0, [b'HELLO101'])]))
            a1_bcast = drain_decoded(a1, keys[a1])
            a1_f_items = [
                item
                for _, _, _, chs in a1_bcast
                for ch in chs
                if ch['ch'] == 0x0F
                for _, item in ch['reliable']
            ]
            expected_hdr = struct.pack('!H', 0x4000 | (nodes[a2] << 4))
            self.assertEqual(a1_f_items, [expected_hdr + b'HELLO101'])
            self.assertEqual(drain_decoded(a3, keys[a3]), [])

            # Ch 0x0e unicast from a2 -> a3 (cross-room) must be dropped
            cross_hdr = struct.pack('!H', 0x8000 | (nodes[a3] << 9))
            send_s4(a2, keys[a2], 2, encode_channel_chunk(0x0E, 0, reliable_segments=[(0, [cross_hdr + b'NOPE'])]))
            self.assertEqual(drain_decoded(a3, keys[a3]), [])

            # Ch 0x0e unicast from a2 -> a1 (same room) succeeds with 2B src header
            same_hdr = struct.pack('!H', 0x8000 | (nodes[a1] << 9))
            send_s4(a2, keys[a2], 3, encode_channel_chunk(0x0E, 0, reliable_segments=[(1, [same_hdr + b'YES'])]))
            a1_uni = drain_decoded(a1, keys[a1])
            a1_e_items = [
                item
                for _, _, _, chs in a1_uni
                for ch in chs
                if ch['ch'] == 0x0E
                for _, item in ch['reliable']
            ]
            self.assertEqual(a1_e_items, [expected_hdr + b'YES'])
        finally:
            handler.stop()

    def test_config_is_pes2018_ps3(self):
        self.assertEqual(GAME_CONFIG['version'], '2018')
        self.assertEqual(GAME_CONFIG['platform'], 'PS3')
        self.assertTrue(GAME_CONFIG['modes_enabled']['friendly_match'])

    def test_dns_intercepts_pes2018_domains(self):
        import tempfile
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            dns = LocalDNS(target_ip='192.168.1.50', research_mode=False, log_dir=td)
            for domain in ('pes18-ps3.konamionline.com', 'ntleu.service.konami.net', 'pes18-ps3-gate.cs.konami.net'):
                query = build_dns_query(domain, qtype=1)
                resp = dns.handle_packet(query, '192.168.1.101')
                self.assertGreater(len(resp), len(query))
                # Last 4 bytes of A-record response are the IPv4 address
                self.assertEqual(socket.inet_ntoa(resp[-4:]), '192.168.1.50')

    def test_packet_decoder_tls_and_stun(self):
        dec = PESPacketDecoder()
        tls_hello = bytes.fromhex('16030100220100001e0303') + b'\x00' * 24
        res = dec.analyze_bytes(tls_hello)
        self.assertEqual(res['tls_version'], 'TLS 1.0')
        self.assertIn('TLS ClientHello', res['type'])

        stun_req = b'\x00\x01\x00\x00\x21\x12\xa4\x42' + b'\x00' * 12
        self.assertEqual(dec.analyze_bytes(stun_req)['type'], 'STUN')

    def test_ps3_real_stun_binding_response(self):
        ps3_stun = bytes.fromhex("0001000c2112a442c17c7f0a6fcca9027c279e14f00000080573000000000002")
        resp = STUNServer.build_binding_response(ps3_stun, ('192.168.1.130', 3658))
        self.assertEqual(len(resp), 44)
        msg_type, msg_len = struct.unpack('!HH', resp[:4])
        self.assertEqual(msg_type, 0x0101)
        self.assertEqual(msg_len, 24)
        # Transaction ID + magic cookie echoed faithfully
        self.assertEqual(resp[4:20], ps3_stun[4:20])
        # Last 4 bytes of MAPPED-ADDRESS attribute are 192.168.1.130
        self.assertEqual(socket.inet_ntoa(resp[-4:]), '192.168.1.130')

    def test_friendly_match_and_lobby(self):
        lm = LobbyManager()
        lobby = lm.create_lobby('room1', 'G442 Friendly', mode='friendly', max_players=2)
        self.assertTrue(lobby.add_player('ps3_unit_1'))
        self.assertTrue(lobby.add_player('ps3_unit_2'))
        self.assertFalse(lobby.add_player('ps3_unit_3'))

        mm = MatchManager()
        mid = mm.create_match([{'player_id': 'ps3_unit_1'}, {'player_id': 'ps3_unit_2'}], mode='friendly')
        self.assertTrue(mm.start_match(mid))

    def test_sqlite_profile_store(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            db_path = os.path.join(tmp, 'rental.db')
            store = PlayerProfileStore(db_path=db_path)
            saved = store.upsert_profile('andi_g442', preferred_team='Real Madrid', formation='4-3-3', lineup={'GK': 'Navas'})
            self.assertEqual(saved['preferred_team'], 'Real Madrid')
            self.assertEqual(store.count_profiles(), 1)
            backup_file = store.backup_profiles(os.path.join(tmp, 'backup.json'))
            self.assertTrue(os.path.exists(backup_file))

    def test_http_server_endpoints(self):
        from core.server import PES2018ServerState, make_handler
        import io

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            db_path = os.path.join(tmp, 'http_test.db')
            state = PES2018ServerState(db_path=db_path, log_dir=tmp)
            handler_cls = make_handler(state)

            def call_handler(method: str, path: str, body_dict=None, raw_body: bytes = None, content_type='application/json'):
                if raw_body is not None:
                    body_bytes = raw_body
                elif body_dict is not None:
                    body_bytes = json.dumps(body_dict).encode('utf-8')
                else:
                    body_bytes = b''
                raw_req = (
                    f"{method} {path} HTTP/1.1\r\n"
                    f"Host: ntl.service.konami.net\r\n"
                    f"Content-Type: {content_type}\r\n"
                    f"Content-Length: {len(body_bytes)}\r\n\r\n"
                ).encode('utf-8') + body_bytes

                class FakeSocket:
                    def __init__(self, data):
                        self._rfile = io.BytesIO(data)
                        self._wfile = io.BytesIO()
                    def makefile(self, mode, *args, **kwargs):
                        return self._rfile if 'r' in mode else self._wfile
                    def sendall(self, data):
                        self._wfile.write(data)
                    def close(self):
                        pass

                fsock = FakeSocket(raw_req)
                handler_cls(fsock, ('192.168.1.101', 50000), None)
                raw_resp = fsock._wfile.getvalue().decode('utf-8')
                head, resp_body = raw_resp.split('\r\n\r\n', 1)
                status_code = int(head.splitlines()[0].split()[1])
                if 'application/json' in head:
                    return status_code, json.loads(resp_body)
                return status_code, resp_body

            code, status = call_handler('GET', '/api/admin/status')
            self.assertEqual(code, 200)
            self.assertEqual(status['version'], '2018')
            self.assertEqual(status['platform'], 'PS3')

            code, err = call_handler('POST', '/api/game/connect', {'version': '2021', 'player_id': 'p1'})
            self.assertEqual(code, 400)
            self.assertIn('Unsupported', err['error'])

            code, conn_resp = call_handler('POST', '/api/game/connect', {'version': '2018', 'player_id': 'ps3_1', 'platform': 'PS3'})
            self.assertEqual(code, 200)
            self.assertEqual(conn_resp['status'], 'connected')
            self.assertEqual(conn_resp['game'], 'PES2018')

            code, lobby_resp = call_handler('POST', '/api/lobbies', {'name': 'G442 Friendly', 'mode': 'friendly', 'player_id': 'ps3_1'})
            self.assertEqual(code, 201)
            lid = lobby_resp['lobby']['lobby_id']

            code, join_resp = call_handler('POST', '/api/lobbies/join', {'lobby_id': lid, 'player_id': 'ps3_2'})
            self.assertEqual(code, 200)
            self.assertEqual(join_resp['lobby']['player_count'], 2)

            # Test Konami NTL POST /ntl/api/GateInfo.php (verified text key:value format)
            form_body = b'req=7b227469746c65436f6465223a2250455332303138222c226c6f63616c65223a225553227d'
            code, gate_resp = call_handler(
                'POST',
                '/ntl/api/GateInfo.php',
                raw_body=form_body,
                content_type='application/x-www-form-urlencoded',
            )
            self.assertEqual(code, 200)
            self.assertIn('STATUS: 200', gate_resp)
            self.assertIn('API_STATUS: 0', gate_resp)
            self.assertIn('SERVER_TIME:', gate_resp)
            self.assertTrue(os.path.exists(os.path.join(tmp, 'ntl_http_requests.jsonl')))

            # Test Konami PS3 info_us.txt endpoint
            code, info_text = call_handler('GET', '/VT088-U1/info/info_us.txt')
            self.assertEqual(code, 200)
            self.assertIn('PES PS3 INDONESIA', info_text)

    def test_analyzer_report_generation(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            analyzer = PES2018Stage1Analyzer(log_dir=tmp)
            out = os.path.join(tmp, 'report.txt')
            report = analyzer.generate_report(output_file=out)
            self.assertIn('PES 2018 (PS3)', report)
            self.assertTrue(os.path.exists(out))

    def test_blowfish_schneier_vectors(self):
        bf0 = BlowfishCipher(bytes.fromhex('0000000000000000'))
        ct0 = bf0.encrypt_ecb(bytes.fromhex('0000000000000000'))
        self.assertEqual(ct0.hex(), '4ef997456198dd78')
        self.assertEqual(bf0.decrypt_ecb(ct0), bytes.fromhex('0000000000000000'))

        bf1 = BlowfishCipher(bytes.fromhex('ffffffffffffffff'))
        ct1 = bf1.encrypt_ecb(bytes.fromhex('ffffffffffffffff'))
        self.assertEqual(ct1.hex(), '51866fd5b85ecb8a')
        self.assertEqual(bf1.decrypt_ecb(ct1), bytes.fromhex('ffffffffffffffff'))

    def test_ncl_codec_and_real_ps3_gate_packet(self):
        real_ps3_hex = (
            "5bff2ee45b9f2e65862a258c2e572323f5b24fdfac427303"
            "214b2ac45d8523c3adef0d0e3eb0f485118e8f13a3b9d1d5"
            "aad9728708edf459dca1fd34cab1c21b5903ef05799fb23d"
            "6c13a6fdc66f3f80b3e9c8a7d18b5cabb5b1b9f90194a3ea"
            "6da22245786a95c3f9e13fc970f38c18c95e37d7da174b92"
            "cff73d50677a97f1ed2a41d42d748e6ca18bf3b867cb871a"
            "d7e11763ee1e4042"
        )
        wire = bytes.fromhex(real_ps3_hex)
        self.assertTrue(NCLCodec.is_ncl_wire_frame(wire))

        codec = NCLCodec(
            blowfish_key=bytes.fromhex(NCL_CONFIG['blowfish_key_hex']),
            endian=NCL_CONFIG['blowfish_endian'],
            md5_mode=NCL_CONFIG['md5_mode'],
        )
        parsed = codec.decode_frame(wire)
        self.assertEqual(parsed['flags_hex'], '0x0060')
        self.assertEqual(parsed['payload_len'], 128)
        self.assertEqual(parsed['seq'], 1)
        self.assertTrue(parsed['md5_valid'])
        self.assertEqual(len(parsed['blocks_8b']), 16)
        self.assertEqual(parsed['inner_offset'], 9)
        self.assertEqual(parsed['msgpack']['msgid'], 'CMD_GET_SVRLIST')
        self.assertEqual(parsed['msgpack']['svrtype'], 'GATE')
        self.assertEqual(parsed['msgpack']['patch_version'], '1.05.02')

        # Round-trip test with canonical 9-byte NCL inner header + MessagePack RPC
        rpc_reply = {
            'msgid': 'CMD_GET_SVRLIST',
            'rqid': 1,
            'result': 'NOERR',
            'server_num': 1,
            'svrlist': [
                {
                    'svrtype': 'MENU',
                    'svraddr': '192.168.1.10',
                    'svrport': 12000,
                    'player_num': 0,
                    'max_player_num': 100,
                    'svrgid': 2,
                }
            ],
        }
        encoded_wire = codec.encode_rpc_frame(rpc_reply, seq=1)
        roundtrip = codec.decode_frame(encoded_wire)
        self.assertTrue(roundtrip['md5_valid'])
        self.assertEqual(roundtrip['inner_offset'], 9)
        self.assertIsInstance(roundtrip['msgpack']['svrlist'][0], bytes)
        self.assertIn(b'192.168.1.10', roundtrip['msgpack']['svrlist'][0])

    def test_real_ps3_captured_handshake_and_online_flow(self):
        from core.gate_server import PES2018GateServer

        captured_frames = [
            # Connection #1 (GATE): SVRLIST -> URLLIST -> SVRVERSION -> SVRTIME -> DISCONNECT
            (
                'CMD_GET_SVRLIST',
                "5bff2ee45b9f2e65862a258c2e572323f5b24fdfac427303214b2ac45d8523c3"
                "adef0d0e3eb0f485118e8f13a3b9d1d5aad9728708edf459dca1fd34cab1c21b"
                "5903ef05799fb23d6c13a6fdc66f3f80b3e9c8a7d18b5cabb5b1b9f90194a3ea"
                "6da22245786a95c3f9e13fc970f38c18c95e37d7da174b92cff73d50677a97f1"
                "ed2a41d42d748e6ca18bf3b867cb871ad7e11763ee1e4042",
            ),
            (
                'CMD_GET_URLLIST',
                "5bff2eec5b9f2e652bd2ecdbbba63eb39ba57276f04e6d571a7c595b9b5f6198"
                "adef0d0e3eb0f485118e8f13a3b9d1d51fde33b991cb9999799541ce3b2761e4"
                "5903ef05799fb23d6c13a6fdc66f3f80b3e9c8a7d18b5cab8a6eb89acee51e7f"
                "3e14cfc9fc1de449d0a811558b19ee4ca90e6c63f08e81c2c95e37d7da174b92"
                "cff73d50677a97f1ed2a41d42d748e6ca18bf3b867cb871ad7e11763ee1e4042",
            ),
            (
                'CMD_GET_SVRVERSION',
                "5bff2ee45b9f2e656f4cb911f6c3810bfe24c34dcb74ca6f2aca3e1d4c201d4f"
                "a3004fe5f68b2e856ff3fa8f620d394c195f106ffa41b1946026c84993aaecb5"
                "b7703d4d499a9372f8d4d26b279f15b073710b783942501032aa4e029e71bd3f"
                "ac497d26b22bf3677d23bc7d870b169630c2783ba7227424b068ace05707c126"
                "d18a1c8ab00435c86bc80041e2963ed12947f6d5cc48a9e2",
            ),
            (
                'CMD_GET_SVRTIME',
                "5bff2e2c5b9f2e6501d4199f7884e38410030a952be1bc03d8f15be97991622a"
                "6fb637f3241be9cc118e8f13a3b9d1d5c52004eace4b0d310425228214c6fb44"
                "5903ef05799fb23d6c13a6fdc66f3f80b3e9c8a7d18b5cab12faa2d1bcb094dd",
            ),
            # Connection #2 (GATE Info): GLOBALINFOTITLELIST -> DISCONNECT
            (
                'CMD_GET_GLOBALINFOTITLELIST',
                "5bff2ef45b9f2e65f203f675b13311dc535b4695a4d4d2cfd3db576418ebcf99"
                "adef0d0e3eb0f485d0c65439e37323575080813dd5e19f4506e58babc560c53c"
                "411af8d9246391ea6b765aee7c8c29374a18c7e2e90161a7bde7c39d7ddf61b3"
                "4019d680a233517f8bac767430b7d10c5e271d7d619c703a35435c8f41c759b4"
                "255bf0f997d44cab27b04a69336ee2ee9a27905bd79f783a184168e3fda6ddc0"
                "d1ba8e1452061653",
            ),
            (
                'CMD_DISCONNECT',
                "5bff2e045b9f2e65503d30d006dd1ee411555bf97a5074cadcd630a1e7455374"
                "8dd8090e93d4aef18d7083fe58bd725351526c1b0aa5fe5a873b4f0ad4c267b1"
                "c7253e3e5e46b387efcf37ea2d45365edef6e74a8be500ee7b2079d464ed163e"
                "b8dfcd6eddc98c97f709c405f2bf0b7cbdddcb720fc2d2b1",
            ),
        ]

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            from core.server import PES2018ServerState

            state = PES2018ServerState(db_path=os.path.join(tmp, 'test.db'), log_dir=tmp)
            gate = PES2018GateServer(log_dir=tmp, state=state)

            for expected_cmd, hex_str in captured_frames:
                req_info = gate.ncl.decode_frame(bytes.fromhex(hex_str))
                self.assertTrue(req_info['md5_valid'])
                self.assertEqual(req_info['msgpack']['msgid'], expected_cmd)

                reply_wire = gate._build_rpc_response(req_info, client_ip='192.168.1.106')
                reply_info = gate.ncl.decode_frame(reply_wire)
                self.assertTrue(reply_info['md5_valid'])
                resp = reply_info['msgpack']
                self.assertEqual(resp['msgid'], expected_cmd)
                self.assertEqual(resp['result'], 'NOERR')

                if expected_cmd == 'CMD_GET_SVRLIST':
                    self.assertTrue(all(isinstance(s, bytes) for s in resp['svrlist']))
                    joined_svrs = b' '.join(resp['svrlist']).decode('latin1')
                    for role in ('GATE', 'ACCOUNT', 'MENU'):
                        self.assertIn(role, joined_svrs)
                elif expected_cmd == 'CMD_GET_URLLIST':
                    self.assertGreaterEqual(resp['url_num'], 12)
                    self.assertLess(len(reply_wire), 1024)
                    self.assertEqual(resp['url_num'], len(resp['ulist']))
                    self.assertTrue(all(isinstance(u, bytes) for u in resp['ulist']))
                    joined_urls = b' '.join(resp['ulist']).decode('latin1')
                    for utype in ('EULA_PES', 'EULA_MYCLUB', 'HTTP_TEST', 'FLOW', 'AVATAR', 'RANK', 'DIVISION_RANK'):
                        self.assertIn(utype, joined_urls)
                elif expected_cmd == 'CMD_GET_SVRVERSION':
                    for key in ('version', 'patch_version', 'dlc_version', 'livedata_version', 'eula_version', 'eula_myclub_version'):
                        self.assertIsInstance(resp[key], str)
                    self.assertEqual(resp['version'], '1.00')
                    ld_manifest = gate.dispatcher._load_livedata_manifest()
                    expected_ld_version = ld_manifest['version'] if ld_manifest else '0'
                    self.assertEqual(resp['livedata_version'], expected_ld_version)
                elif expected_cmd == 'CMD_GET_GLOBALINFOTITLELIST':
                    self.assertIn('announce_info_list', resp)
                    self.assertIn('annnounce_info_list_num', resp)

            # Verify subsequent Account, Menu, Friendly Match Room, and Quick Match RPCs across 2 PS3 consoles
            r_auth = gate.dispatcher.handle_rpc({'msgid': 'CMD_AUTH_NPTICKET', 'rqid': 20}, client_ip='192.168.1.106')
            self.assertIsInstance(r_auth['account_id'], str)

            r_plist = gate.dispatcher.handle_rpc({'msgid': 'CMD_GET_PLAYERLIST', 'rqid': 21}, client_ip='192.168.1.106')
            self.assertEqual(r_plist['player_count'], 1)
            self.assertIsInstance(r_plist['player_data'], dict)
            self.assertIsInstance(r_plist['player_data']['division'], int)

            r_env = gate.dispatcher.handle_rpc({'msgid': 'CMD_GET_SERVER_ENV', 'rqid': 21}, client_ip='192.168.1.106')
            self.assertEqual(r_env['result'], 'NOERR')
            proto_opt = json.loads(r_env['proto_opt'])
            self.assertTrue(proto_opt['CS']['OnlineSystem']['VoiceChatEnable'])
            self.assertTrue(proto_opt['P2P']['OnlineSystem']['VoiceChatEnable'])
            self.assertLess(len(gate.ncl.encode_rpc_frame(r_env, seq=1)), 700)

            r_cur = gate.dispatcher.handle_rpc({
                'msgid': 'CMD_SET_CURRENTPLAYER',
                'rqid': 22,
                'name': 'linggar_gaming',
                'npid': '\ufffd\ufffdhandler\ufffd\u0000%\ufffd\ufffddata\ufffdlinggar_gaming\ufffdterm\u0000\ufffddummy\ufffd\u0000\u0000\u0000\ufffdopt\ufffda5idps3\x00\ufffdreserved\ufffd\u0001\u0000\u0000\u0000\u0000\u0000\u0000\u0000',
            }, client_ip='192.168.1.106')
            self.assertEqual(r_cur['key_size'], 0)
            gate.dispatcher.handle_rpc({
                'msgid': 'CMD_SET_CURRENTPLAYER',
                'rqid': 18,
                'name': 'gaming442_',
                'npid': '\ufffd\ufffdhandler\ufffd\u0000!\ufffd\ufffddata\ufffdgaming442_\ufffdterm\u0000\ufffddummy\ufffd\u0000\u0000\u0000\ufffdopt\ufffda0idps3\x00\ufffdreserved\ufffd\u0001\u0000\u0000\u0000\u0000\u0000\u0000\u0000',
            }, client_ip='192.168.1.107')

            r_pinfo = gate.dispatcher.handle_rpc({'msgid': 'CMD_GET_PLAYERINFO', 'rqid': 220, 'pid': 0}, client_ip='192.168.1.106')
            self.assertEqual(r_pinfo['result'], 'NOERR')
            self.assertIsInstance(r_pinfo['favoriteTeam'], str)
            self.assertIsInstance(r_pinfo['favoritePlayer'], str)
            self.assertIn('psn_user_id', r_pinfo)
            self.assertIn('rankmatch_stats', r_pinfo)
            self.assertLess(len(gate.ncl.encode_rpc_frame(r_pinfo, seq=1)), 512)

            r_tx = gate.dispatcher.handle_rpc({'msgid': 'CMD_GET_STORE_TRANSACTION_STATE', 'rqid': 2201}, client_ip='192.168.1.106')
            self.assertEqual(r_tx['result'], 'NOERR')
            self.assertEqual(r_tx['used_present_product_id_list'], [])

            r_dmm = gate.dispatcher.handle_rpc({'msgid': 'CMD_GET_DMM_NOTIFICATION', 'rqid': 221, 'kind': 'LOADING'}, client_ip='192.168.1.106')
            self.assertEqual(r_dmm['info_list_num'], 0)
            self.assertEqual(r_dmm['info_list'], [])

            r_ip = gate.dispatcher.handle_rpc({
                'msgid': 'CMD_SEND_IPANDPORT_NTL',
                'rqid': 222,
                'host_addr': '\ufffd\ufffdaddress_family\u0001\ufffdsa_data\ufffdQe8AAMCoAa4AAAAAAAA=',
            }, client_ip='192.168.1.106')
            self.assertEqual(r_ip['result'], 'NOERR')
            self.assertEqual(gate.dispatcher.pid_info[10106]['host_addr']['sa_data'], 'Qe8AAMCoAa4AAAAAAAA=')

            from core.ncl_rpc_handlers import encode_sockaddr_in_b64
            self.assertEqual(encode_sockaddr_in_b64('192.168.1.35', 1392), 'BXAAAMCoASMAAAAAAAA=')

            r_room = gate.dispatcher.handle_rpc(
                {'msgid': 'CMD_CREATEJOIN_ROOM', 'rqid': 23, 'name': 'G442 Match 1'},
                client_ip='192.168.1.106',
            )
            r_rplist = gate.dispatcher.handle_rpc(
                {'msgid': 'CMD_REQWATCHL_ROOMPLAYERLIST_NTL', 'rqid': 232, 'room_id': r_room['room_id']},
                client_ip='192.168.1.106',
            )
            self.assertEqual(r_rplist['result'], 'NOERR')
            self.assertEqual(r_rplist['list_num'], 1)
            self.assertIsInstance(r_rplist['list_data'][0]['npid']['opt'], bytes)
            self.assertIsInstance(r_rplist['list_data'][0]['xnaddr']['ab_enet'], list)
            wire_1p = gate.ncl.encode_rpc_frame(r_rplist, seq=1)
            self.assertGreater(len(wire_1p), 700)
            self.assertLess(len(wire_1p), 820)
            gate.dispatcher.pop_all_pending_pushes()

            r_blist = gate.dispatcher.handle_rpc({'msgid': 'CMD_GET_BLOCKLIST', 'rqid': 230}, client_ip='192.168.1.107')
            self.assertGreaterEqual(r_blist['count'], 1)
            self.assertEqual(r_blist['bklist'][0]['block_id'], 1)
            r_jblk = gate.dispatcher.handle_rpc({'msgid': 'CMD_JOIN_BLOCK', 'rqid': 231, 'block_id': 1}, client_ip='192.168.1.107')
            self.assertEqual(r_jblk['result'], 'NOERR')
            r_rlist = gate.dispatcher.handle_rpc({'msgid': 'CMD_REQWATCHL_ROOMLIST', 'rqid': 71}, client_ip='192.168.1.107')
            self.assertEqual(r_rlist['list_num'], 1)
            self.assertEqual(len(r_rlist['list_data'][0].keys()), 15)

            r_join = gate.dispatcher.handle_rpc(
                {'msgid': 'CMD_JOIN_ROOM_NTL', 'rqid': 74, 'room_id': r_room['room_id']},
                client_ip='192.168.1.107',
            )
            self.assertEqual(r_join['result'], 'NOERR')
            self.assertEqual(r_join['room_owner']['pid'], 10106)
            self.assertEqual(r_join['room_owner']['xuid_one'], 'NotImplement')
            pushes_join = gate.dispatcher.pop_all_pending_pushes()
            owner_push_ids = [p['msgid'] for p in pushes_join.get('192.168.1.106', [])]
            joiner_push_ids = [p['msgid'] for p in pushes_join.get('192.168.1.107', [])]
            self.assertIn('CMD_REQWATCHL_ROOMPLAYERLIST_NTL', owner_push_ids)
            self.assertIn('CMD_WATCH_ENTRY_GAME', owner_push_ids)
            self.assertIn('CMD_WATCH_DECIDE_GAMEENV', joiner_push_ids)

            # 2-player CMD_REQWATCHL_ROOMPLAYERLIST_NTL & in-room CMD_GET_SERVER_ENV auto-compress (< 700B / < 350B)
            r_rplist_2p = gate.dispatcher.handle_rpc(
                {'msgid': 'CMD_REQWATCHL_ROOMPLAYERLIST_NTL', 'rqid': 75, 'room_id': r_room['room_id']},
                client_ip='192.168.1.107',
            )
            self.assertEqual(r_rplist_2p['list_data'][0]['npid']['opt'], b'a5idps3\x00')
            self.assertEqual(r_rplist_2p['list_data'][1]['npid']['opt'], b'a0idps3\x00')
            wire_2p = gate.ncl.encode_rpc_frame(r_rplist_2p, seq=75)
            self.assertLess(len(wire_2p), 700)
            decoded_2p = gate.ncl.decode_frame(wire_2p)
            self.assertEqual(decoded_2p['msgpack']['list_num'], 2)
            # Verify EBOOT.ELF inner header order: (body_len, uncompressed_len, comp_flag=1)
            body_len_2p, uncomp_len_2p, comp_flag_2p = struct.unpack('>IIB', bytes.fromhex(decoded_2p['decrypted_hex'])[:9])
            self.assertEqual(comp_flag_2p, 1)
            self.assertLess(body_len_2p, uncomp_len_2p)
            self.assertGreater(uncomp_len_2p, 1000)

            r_env_room = gate.dispatcher.handle_rpc({'msgid': 'CMD_GET_SERVER_ENV', 'rqid': 76}, client_ip='192.168.1.107')
            self.assertIn('KeyExchangeEncryptionKey', r_env_room['proto_opt'])
            wire_env_room = gate.ncl.encode_rpc_frame(r_env_room, seq=76)
            self.assertLess(len(wire_env_room), 350)
            self.assertIn('KeyExchangeEncryptionKey', gate.ncl.decode_frame(wire_env_room)['msgpack']['proto_opt'])

            # Cross-PS3 System Notice, Room Notice, and SETENV RoomState transitions
            gate.dispatcher.handle_rpc(
                {'msgid': 'CMD_SEND_SYSTEM_NOTICE', 'rqid': 77, 'pid_list': [10106], 'data': 'START:pid=10107;'},
                client_ip='192.168.1.107',
            )
            p_sys = gate.dispatcher.pop_all_pending_pushes()
            self.assertEqual(p_sys['192.168.1.106'][0]['msgid'], 'CMD_WATCH_SYSTEM_NOTICE')

            gate.dispatcher.handle_rpc(
                {'msgid': 'CMD_CHANGE_GAMEPHASE', 'rqid': 82, 'phase': 'DATASYNC', 'gtimer': 0},
                client_ip='192.168.1.106',
            )
            p_phase = gate.dispatcher.pop_all_pending_pushes()
            self.assertEqual(p_phase['192.168.1.107'][0]['msgid'], 'CMD_WATCH_ROOMSTATE')
            self.assertEqual(p_phase['192.168.1.107'][0]['state'], 'SETENV')

            # Verify HTTP POST //VT088-U1/webapi/ (CMD_SEND_AUTHORIZATION_CODE)
            import http.client
            from core.server import create_server

            srv, srv_state = create_server(host='127.0.0.1', port=0, db_path=os.path.join(tmp, 'http.db'), log_dir=tmp)
            srv_state.ncl_dispatcher = gate.dispatcher
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                conn = http.client.HTTPConnection('127.0.0.1', srv.server_port, timeout=3)
                body = (
                    'msgid=CMD_SEND_AUTHORIZATION_CODE&rqid=0&urltype=WEB_API&client=NotImplement'
                    '&authorization_code=YhoY7c&issuer_id=256&pid=0&onlineid_data=linggar_gaming'
                    '&onlineid_term=0&onlineid_dummy=[]&region=REGION_NA&package_type=DEFAULT'
                )
                conn.request('POST', '//VT088-U1/webapi/', body=body, headers={'Content-Type': 'application/x-www-form-urlencoded'})
                http_resp = conn.getresponse()
                self.assertEqual(http_resp.status, 200)
                data = json.loads(http_resp.read().decode('utf-8'))
                self.assertEqual(data['msgid'], 'CMD_SEND_AUTHORIZATION_CODE')
                self.assertEqual(data['rqid'], 0)
                self.assertEqual(data['result'], 'NOERR')
                self.assertIsInstance(data['account_id'], int)

                # Verify HTTP POST /VT088-U1/flow/ (CMD_GET_DLC_FILELIST), POST // (CMD_GET_AVATAR_HTTP), and POST / telemetry
                flow_body = 'msgid=CMD_GET_DLC_FILELIST&rqid=1&urltype=FLOW&file_type=LIVEDATA&region=REGION_NA&pid=10106'
                conn.request('POST', '/VT088-U1/flow/', body=flow_body, headers={'Content-Type': 'application/x-www-form-urlencoded'})
                flow_resp = conn.getresponse()
                self.assertEqual(flow_resp.status, 200)
                flow_data = json.loads(flow_resp.read().decode('utf-8'))
                self.assertEqual(flow_data['msgid'], 'CMD_GET_DLC_FILELIST')
                self.assertEqual(flow_data['result'], 'NOERR')
                ld_manifest = gate.dispatcher._load_livedata_manifest()
                expected_livedata_count = 1 if ld_manifest else 0
                self.assertEqual(flow_data['dlcfile_list_count'], expected_livedata_count)

                avatar_body = 'msgid=CMD_GET_AVATAR_HTTP&rqid=0&urltype=AVATAR&client=NotImplement&pid=10106'
                conn.request('POST', '//', body=avatar_body, headers={'Content-Type': 'application/x-www-form-urlencoded'})
                av_resp = conn.getresponse()
                self.assertEqual(av_resp.status, 200)
                av_data = json.loads(av_resp.read().decode('utf-8'))
                self.assertEqual(av_data['msgid'], 'CMD_GET_AVATAR_HTTP')
                self.assertEqual(av_data['result'], 'NOERR')

                telem_body = 'pid=10106&use_team_id_exhibition=387,4200'
                conn.request('POST', '/', body=telem_body, headers={'Content-Type': 'application/x-www-form-urlencoded'})
                tel_resp = conn.getresponse()
                self.assertEqual(tel_resp.status, 200)
                self.assertEqual(json.loads(tel_resp.read().decode('utf-8'))['status'], 'ok')
                conn.close()
            finally:
                srv.shutdown()
                srv.server_close()

    def test_single_file_error_tracker(self):
        import tempfile
        from core.error_tracker import ErrorTracker

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            tracker = ErrorTracker(log_dir=tmp)
            tracker.log_session_start('unit-test')
            tracker.inspect_incoming_rpc('192.168.1.48', {'msgid': 'CMD_SEND_HEARTBEAT', 'rqid': 1}, 104)
            tracker.inspect_incoming_rpc('192.168.1.48', {'msgid': 'CMD_JOIN_ROOM_NTL', 'rqid': 71, 'room_id': 101}, 128)
            tracker.inspect_outgoing_rpc('192.168.1.48', {'msgid': 'CMD_JOIN_ROOM_NTL', 'rqid': 71, 'result': 'NOERR'}, 528)
            tracker.inspect_incoming_rpc(
                '192.168.1.48',
                {'msgid': 'CMD_LEAVE_ROOM', 'rqid': 73, 'error_code': 'UQOW108'},
                112,
            )
            tracker.inspect_incoming_rpc(
                '192.168.1.48',
                {
                    'msgid': 'CMD_SET_CURRENTPLAYER',
                    'rqid': 18,
                    'name': 'gaming442_',
                    'abnormal_disocn': 'YES',
                    'cmd_err': 'CMD_GET_SERVER_ENV:ERR_CLIENT_TIMEOUT',
                    'discon_kind': 'MENU_SERVER_DISCONNECT_CLIENT',
                    'discon_game_mode': 'ONLINE_LOBBY',
                },
                472,
            )
            tracker.inspect_outgoing_rpc('192.168.1.48', {'msgid': 'CMD_JOIN_ROOM_NTL', 'rqid': 99, 'result': 'ERR_FAIL'}, 96)

            content = open(tracker.log_path, 'r', encoding='utf-8').read()
            self.assertIn('SERVER START', content)
            self.assertIn('[PS3_CLIENT_ERROR]', content)
            self.assertIn('UQOW108', content)
            self.assertIn('CMD_JOIN_ROOM_NTL rqid=71', content)
            self.assertNotIn('CMD_SEND_HEARTBEAT', content)
            self.assertIn('[PS3_ABNORMAL_DISCON]', content)
            self.assertIn('[RPC_ERROR_REPLY]', content)

    def test_ncl_compressed_header_order_and_compound_chunking(self):
        import struct
        from network.ncl_codec import NCL_MAX_FRAME_PAYLOAD_LEN, NCLCodec, NCLCompoundAssembler
        from config.config import NCL_CONFIG

        codec = NCLCodec(
            blowfish_key=bytes.fromhex(NCL_CONFIG['blowfish_key_hex']),
            endian=NCL_CONFIG['blowfish_endian'],
            md5_mode=NCL_CONFIG['md5_mode'],
        )

        # Verify compressed >800B RPC puts body_len BEFORE uncompressed_len in 9-byte '>IIB' header
        rep_rpc = {
            'msgid': 'CMD_REQWATCHL_ROOMPLAYERLIST_NTL',
            'rqid': 99,
            'client': 'NETCLIENT',
            'result': 'NOERR',
            'blob': 'A' * 1200,
        }
        frames_single = codec.encode_rpc_frames(rep_rpc, seq=99)
        self.assertEqual(len(frames_single), 1)
        dec = codec.decode_frame(frames_single[0])
        self.assertLessEqual(dec['payload_len'], NCL_MAX_FRAME_PAYLOAD_LEN)
        body_len, uncomp_len, comp_flag = struct.unpack('>IIB', bytes.fromhex(dec['decrypted_hex'])[:9])
        self.assertEqual(comp_flag, 1)
        self.assertLess(body_len, 200)
        self.assertLess(body_len, uncomp_len)
        self.assertGreater(uncomp_len, 1200)
        self.assertEqual(dec['msgpack']['blob'], 'A' * 1200)

        # Verify >1040B uncompressible RPC splits into COMPOUND 0x0070 -> 0x0071 -> 0x0072, all <= 1040B
        huge_tokens = [''.join(f"{(i * 37 + j) % 90 + 33:02x}" for j in range(32)) for i in range(50)]
        huge_rpc = {'msgid': 'CMD_TEST_HUGE', 'rqid': 123, 'client': 'NETCLIENT', 'items': huge_tokens}
        chunks = codec.encode_rpc_frames(huge_rpc, seq=123, compress=False)
        self.assertGreaterEqual(len(chunks), 3)
        decoded_chunks = [codec.decode_frame(c) for c in chunks]
        for dc in decoded_chunks:
            self.assertTrue(dc['md5_valid'])
            self.assertLessEqual(dc['payload_len'], NCL_MAX_FRAME_PAYLOAD_LEN)
        self.assertEqual(decoded_chunks[0]['flags_hex'], '0x0070')
        start_pt = bytes.fromhex(decoded_chunks[0]['decrypted_hex'])
        c_total_len, c_chunk_len, c_uncomp_len, c_comp_flag = struct.unpack_from('>IIIB', start_pt, 0)
        self.assertGreater(c_total_len, c_chunk_len)
        self.assertEqual(c_chunk_len, len(decoded_chunks[0]['compound']['chunk']))
        self.assertEqual(c_total_len, decoded_chunks[0]['compound']['total_body_len'])
        self.assertEqual(c_uncomp_len, decoded_chunks[0]['compound']['uncompressed_len'])
        self.assertEqual(c_comp_flag, 0)
        for mid in decoded_chunks[1:-1]:
            self.assertEqual(mid['flags_hex'], '0x0071')
        self.assertEqual(decoded_chunks[-1]['flags_hex'], '0x0072')

        assembler = NCLCompoundAssembler()
        out_rpc = None
        for dc in decoded_chunks:
            res = assembler.feed(dc)
            if res is not None:
                out_rpc = res
        self.assertEqual(out_rpc, huge_rpc)

    def test_dashboard_admin_overview_consoles_and_logs_endpoints(self):
        import http.client
        import tempfile
        from core.ncl_rpc_handlers import PES2018NCLDispatcher
        from core.server import create_server

        def http_get_json(port_num: int, path_str: str) -> dict:
            conn = http.client.HTTPConnection('127.0.0.1', port_num, timeout=3)
            try:
                conn.request('GET', path_str)
                resp = conn.getresponse()
                self.assertEqual(resp.status, 200)
                return json.loads(resp.read().decode('utf-8'))
            finally:
                conn.close()

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            db_file = os.path.join(tmpdir, 'pes_test.db')
            srv, state = create_server(host='127.0.0.1', port=0, db_path=db_file, log_dir=tmpdir)
            port = srv.server_port
            disp = PES2018NCLDispatcher(
                lan_ip='127.0.0.1',
                gate_port=12000,
                http_port=port,
                profiles=state.profiles,
                lobbies=state.lobbies,
                matches=state.matches,
            )
            state.ncl_dispatcher = disp

            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                # Simulate PS3 #1 creating room and PS3 #2 joining + transitioning room into SETENV match phase
                disp.handle_rpc({'msgid': 'CMD_CREATEJOIN_ROOM', 'rqid': 10, 'name': 'Room Uji 1v1'}, '192.168.1.31')
                disp.handle_rpc({'msgid': 'CMD_JOIN_ROOM_NTL', 'rqid': 11, 'room_id': 101}, '192.168.1.32')
                disp.handle_rpc({'msgid': 'CMD_SET_GAMEMEMBER', 'rqid': 12}, '192.168.1.31')
                state.error_tracker.log_error(
                    category='PS3_CLIENT_ERROR',
                    client_ip='192.168.1.32',
                    message='Simulated CODE:UQOW108 for dashboard endpoint check',
                    include_context=False,
                    echo=False,
                )

                overview = http_get_json(port, '/api/admin/overview')
                self.assertEqual(overview['status'], 'online')
                self.assertEqual(overview['stats']['connected_ps3'], 2)
                self.assertEqual(overview['stats']['active_rooms'], 1)
                self.assertEqual(overview['stats']['active_matches'], 1)
                self.assertEqual(overview['active_rooms'][0]['status'], 'playing')
                self.assertEqual(overview['active_rooms'][0]['game_phase'], 'SETENV')

                consoles_data = http_get_json(port, '/api/admin/consoles')
                self.assertEqual(len(consoles_data['consoles']), 2)
                self.assertEqual(consoles_data['consoles'][0]['state'], 'playing')

                logs_data = http_get_json(port, '/api/admin/logs?limit=5')
                self.assertGreaterEqual(logs_data['count'], 1)
                self.assertEqual(logs_data['entries'][0]['category'], 'PS3_CLIENT_ERROR')
            finally:
                srv.shutdown()
                srv.server_close()

    def test_quick_match_end_to_end_and_isolation_from_friendly_match(self):
        import tempfile
        from core.gate_server import PES2018GateServer
        from network.ncl_codec import NCL_MAX_FRAME_PAYLOAD_LEN, NCLCompoundAssembler

        from core.server import PES2018ServerState

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            state = PES2018ServerState(db_path=os.path.join(tmp, 'qm_test.db'), log_dir=tmp)
            gate = PES2018GateServer(port=0, log_dir=tmp, state=state)
            # Login 2 PS3 consoles
            gate.dispatcher.handle_rpc(
                {'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 1, 'name': 'ps3_alpha', 'npid': {'opt': b'a5idps3\x00'}},
                client_ip='192.168.1.106',
            )
            gate.dispatcher.handle_rpc(
                {'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 2, 'name': 'ps3_beta', 'npid': {'opt': b'a0idps3\x00'}},
                client_ip='192.168.1.107',
            )

            # PS3 #1 starts Quick Match & watches
            r_opt = gate.dispatcher.handle_rpc({'msgid': 'CMD_GET_QUICKMATCHOPTION', 'rqid': 10}, client_ip='192.168.1.106')
            self.assertEqual(r_opt['result'], 'NOERR')
            r_s1 = gate.dispatcher.handle_rpc(
                {'msgid': 'CMD_START_MATCHING', 'rqid': 11, 'base_team_id': 108, 'team_name': 'REAL MADRID'},
                client_ip='192.168.1.106',
            )
            self.assertEqual(r_s1['result'], 'NOERR')
            r_w1 = gate.dispatcher.handle_rpc({'msgid': 'CMD_WATCH_MATCHING', 'rqid': 301}, client_ip='192.168.1.106')
            self.assertEqual(r_w1['matching_state'], 'SEARCHING')
            self.assertEqual(gate.dispatcher.pop_all_pending_pushes(), {})

            # PS3 #2 starts Quick Match -> pairs [10106, 10107] & pushes FOUND to PS3 #1 (rqid=301)
            r_s2 = gate.dispatcher.handle_rpc(
                {'msgid': 'CMD_START_MATCHING', 'rqid': 21, 'base_team_id': 101, 'team_name': 'FC BARCELONA'},
                client_ip='192.168.1.107',
            )
            self.assertEqual(r_s2['result'], 'NOERR')
            pushes_pair = gate.dispatcher.pop_all_pending_pushes()
            p1_pushes = pushes_pair.get('192.168.1.106', [])
            p2_pushes = pushes_pair.get('192.168.1.107', [])
            self.assertEqual(len(p1_pushes), 2)
            self.assertEqual(len(p2_pushes), 2)
            self.assertEqual(p1_pushes[0]['msgid'], 'CMD_WATCH_MATCHING')
            self.assertEqual(p1_pushes[0]['rqid'], 301)
            self.assertEqual(p1_pushes[0]['matching_state'], 'FOUND')
            self.assertEqual(p1_pushes[1]['matching_state'], 'FINISH')
            self.assertEqual(p1_pushes[1]['player_num'], 2)
            self.assertEqual(p2_pushes[0]['msgid'], 'CMD_WATCH_MATCHING')
            self.assertEqual(p2_pushes[0]['rqid'], 21)
            self.assertEqual(p2_pushes[0]['matching_state'], 'FOUND')
            self.assertEqual(p2_pushes[1]['matching_state'], 'FINISH')
            self.assertEqual(p2_pushes[1]['player_num'], 2)
            m0 = p1_pushes[1]['member'][0]
            self.assertIsInstance(m0['team_power_lv'], str)
            self.assertIsInstance(m0['league'], str)
            self.assertIsInstance(m0['hometown_info']['label'], str)
            self.assertIsInstance(m0['game_result_wdl'], list)
            self.assertIsInstance(m0['game_result_wdl'][0]['game_result'], str)

            # Wire-encode FINISH payload (handles compression / COMPOUND <=1040B cleanly)
            wire_chunks = gate.ncl.encode_rpc_frames(p1_pushes[1], seq=301)
            asm = NCLCompoundAssembler()
            rebuilt = None
            for wc in wire_chunks:
                dc = gate.ncl.decode_frame(wc)
                self.assertTrue(dc['md5_valid'])
                self.assertLessEqual(dc['payload_len'], NCL_MAX_FRAME_PAYLOAD_LEN)
                res = asm.feed(dc)
                if res is not None:
                    rebuilt = res
            self.assertIsNotNone(rebuilt)
            self.assertEqual(rebuilt['matching_state'], 'FINISH')
            self.assertEqual(rebuilt['player_num'], 2)

            # PS3 #2 also receives FINISH on CMD_WATCH_MATCHING
            r_w2 = gate.dispatcher.handle_rpc({'msgid': 'CMD_WATCH_MATCHING', 'rqid': 302}, client_ip='192.168.1.107')
            self.assertEqual(r_w2['matching_state'], 'FINISH')
            self.assertEqual(r_w2['player_num'], 2)

            # In-match session RPCs work for Quick Match pair without touching Friendly Match rooms
            self.assertEqual(len(gate.dispatcher.rooms), 0)
            r_ip2 = gate.dispatcher.handle_rpc({'msgid': 'CMD_GET_IPANDPORT_NTL', 'rqid': 303}, client_ip='192.168.1.107')
            self.assertEqual(r_ip2['pid'], 10106)
            gate.dispatcher.handle_rpc({'msgid': 'CMD_ENTRY_GAME', 'rqid': 304, 'entry': 'TRUE', 'side': 'HOME'}, client_ip='192.168.1.106')
            p_ent = gate.dispatcher.pop_all_pending_pushes()
            self.assertEqual(p_ent['192.168.1.107'][0]['msgid'], 'CMD_WATCH_ENTRY_GAME')

            gate.dispatcher.handle_rpc({'msgid': 'CMD_CHANGE_GAMEPHASE', 'rqid': 305, 'phase': 'SETENV'}, client_ip='192.168.1.106')
            p_rs = gate.dispatcher.pop_all_pending_pushes()
            self.assertEqual(p_rs['192.168.1.107'][0]['msgid'], 'CMD_WATCH_ROOMSTATE')
            self.assertEqual(p_rs['192.168.1.107'][0]['state'], 'SETENV')
            self.assertEqual(len(gate.dispatcher.rooms), 0)

            # Quick Match P2P relay & server env checks (matching quickmatch_komunitas.pcap)
            r_gr = gate.dispatcher.handle_rpc({'msgid': 'CMD_GET_GAMERELAY', 'rqid': 307}, client_ip='192.168.1.106')
            self.assertEqual(r_gr['game_sycom'], 'P2P')
            self.assertNotIn('gamerelay', r_gr)
            r_qm_env = gate.dispatcher.handle_rpc({'msgid': 'CMD_GET_SERVER_ENV', 'rqid': 308}, client_ip='192.168.1.106')
            self.assertNotIn('KeyExchangeEncryptionKey', r_qm_env['proto_opt'])

            gate.dispatcher.handle_rpc(
                {'msgid': 'CMD_SET_GAMERELAY_CHECK_RES', 'rqid': 309, 'game_sycom': 'P2P', 'error_code': 'NOERR'},
                client_ip='192.168.1.106',
            )
            self.assertEqual(gate.dispatcher.pop_all_pending_pushes(), {})
            gate.dispatcher.handle_rpc(
                {'msgid': 'CMD_SET_GAMERELAY_CHECK_RES', 'rqid': 310, 'game_sycom': 'P2P', 'error_code': 'NOERR'},
                client_ip='192.168.1.107',
            )
            p_gr_chk = gate.dispatcher.pop_all_pending_pushes()
            self.assertEqual(p_gr_chk['192.168.1.106'][0]['msgid'], 'CMD_WATCH_GAMERELAY_CHECK_RES')
            self.assertEqual(p_gr_chk['192.168.1.106'][0]['error_code'], 'NOERR')
            self.assertEqual(p_gr_chk['192.168.1.107'][0]['msgid'], 'CMD_WATCH_GAMERELAY_CHECK_RES')

            # Cleanup via CMD_CANCEL_MATCHING leaves both players free for next match or Friendly Match
            gate.dispatcher.handle_rpc({'msgid': 'CMD_CANCEL_MATCHING', 'rqid': 306}, client_ip='192.168.1.106')
            self.assertEqual(gate.dispatcher.quickmatch_pairs, {})

    def test_teamplay_gamerelay_isolated_from_friendly_1v1(self):
        import tempfile
        from core.gate_server import PES2018GateServer
        from core.server import PES2018ServerState

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            state = PES2018ServerState(db_path=os.path.join(tmp, 'tp_test.db'), log_dir=tmp)
            gate = PES2018GateServer(port=0, log_dir=tmp, state=state)

            gate.dispatcher.handle_rpc({
                'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 1, 'name': 'friendly_host',
                'npid': {'opt': b'a5idps3\x00'},
            }, client_ip='192.168.1.106')
            r_friendly_create = gate.dispatcher.handle_rpc({
                'msgid': 'CMD_CREATEJOIN_ROOM', 'rqid': 2,
                'name': 'Friendly 1v1', 'max_players': 2,
            }, client_ip='192.168.1.106')
            r_friendly = gate.dispatcher.handle_rpc({'msgid': 'CMD_GET_GAMERELAY', 'rqid': 3}, client_ip='192.168.1.106')
            self.assertEqual(r_friendly['game_sycom'], 'P2P')
            self.assertNotIn('gamerelay', r_friendly)
            self.assertNotIn('gamerelay_index', r_friendly)
            self.assertNotIn('grid', r_friendly)
            self.assertEqual(gate.dispatcher.rooms[r_friendly_create['room_id']]['room_mode'], 'friendly')

            gate.dispatcher.handle_rpc({
                'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 4, 'name': 'teamplay_host',
                'npid': {'opt': b'a5idps3\x00'},
            }, client_ip='192.168.1.108')
            r_tp_create = gate.dispatcher.handle_rpc({
                'msgid': 'CMD_CREATEJOIN_ROOM', 'rqid': 5,
                'name': 'Team Play 11v11', 'max_players': 22,
            }, client_ip='192.168.1.108')
            self.assertEqual(gate.dispatcher.rooms[r_tp_create['room_id']]['room_mode'], 'teamplay')
            r_tp = gate.dispatcher.handle_rpc({'msgid': 'CMD_GET_GAMERELAY', 'rqid': 6}, client_ip='192.168.1.108')
            self.assertEqual(r_tp['game_sycom'], 'P2P')
            self.assertNotIn('gamerelay_index', r_tp)
            self.assertNotIn('grid', r_tp)
            self.assertIn('gamerelay', r_tp)
            self.assertEqual(r_tp['gamerelay']['gamerelay_index'], 0)
            self.assertEqual(r_tp['gamerelay']['grid'], 1)
            self.assertEqual(r_tp['gamerelay']['sg_identifier'], '')
            self.assertEqual(r_tp['gamerelay']['port'], 3479)

            r_friendly_again = gate.dispatcher.handle_rpc({'msgid': 'CMD_GET_GAMERELAY', 'rqid': 7}, client_ip='192.168.1.106')
            r_friendly_no_rqid = dict(r_friendly)
            r_friendly_no_rqid.pop('rqid', None)
            r_friendly_again_no_rqid = dict(r_friendly_again)
            r_friendly_again_no_rqid.pop('rqid', None)
            self.assertEqual(r_friendly_again_no_rqid, r_friendly_no_rqid)

    def test_gamerelay_diagnostic_classifies_verified_pcap_shapes(self):
        from network.gamerelay_diagnostic import GameRelayDiagnosticServer

        probe = GameRelayDiagnosticServer.classify_packet(bytes.fromhex('c6236bc861e32c0000000000000000000000'))
        self.assertTrue(probe['is_probe_18b'])
        self.assertTrue(probe['zero_padding_ok'])
        self.assertEqual(probe['meaningful_nonce'], 'c6236bc861e32c')
        self.assertIn('PROBE18', probe['tags'])

        resp = GameRelayDiagnosticServer.classify_packet(bytes.fromhex('c4db0c') + b'\x00' * 256)
        self.assertTrue(resp['is_response_259b'])
        self.assertEqual(resp['header3'], 'c4db0c')
        self.assertEqual(resp['blob_len'], 256)
        self.assertIn('RESP259', resp['tags'])

    def test_psn_12h_trial_expiry_autokick_and_subscription_grant(self):
        from datetime import datetime, timedelta
        import http.client
        import tempfile
        from core.ncl_rpc_handlers import PES2018NCLDispatcher
        from core.server import create_server

        def http_json(port_num: int, method: str, path_str: str, payload: dict = None) -> dict:
            conn = http.client.HTTPConnection('127.0.0.1', port_num, timeout=3)
            try:
                body = json.dumps(payload).encode('utf-8') if payload is not None else None
                headers = {'Content-Type': 'application/json'} if body is not None else {}
                conn.request(method, path_str, body=body, headers=headers)
                resp = conn.getresponse()
                self.assertEqual(resp.status, 200)
                return json.loads(resp.read().decode('utf-8'))
            finally:
                conn.close()

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            db_file = os.path.join(tmpdir, 'pes_sub_test.db')
            srv, state = create_server(host='127.0.0.1', port=0, db_path=db_file, log_dir=tmpdir)
            port = srv.server_port
            disp = PES2018NCLDispatcher(
                lan_ip='127.0.0.1',
                gate_port=12000,
                http_port=port,
                profiles=state.profiles,
                lobbies=state.lobbies,
                matches=state.matches,
                subscriptions=state.subscriptions,
            )
            state.ncl_dispatcher = disp

            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                # 1. First-time login automatically grants 12-hour free trial
                r_login = disp.handle_rpc(
                    {'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 1, 'name': 'trial_gamer01'},
                    client_ip='192.168.1.51',
                )
                self.assertEqual(r_login['result'], 'NOERR')
                sub = state.subscriptions.get_subscription('trial_gamer01')
                self.assertIsNotNone(sub)
                self.assertEqual(sub['effective_status'], 'trial')
                self.assertTrue(sub['allowed'])

                # 2. Simulate 12-hour trial expiration -> urgent TV announcement + auto-kick on heartbeat
                past_iso = (datetime.now() - timedelta(minutes=15)).isoformat(timespec='seconds')
                with state.subscriptions._connect() as conn:
                    conn.execute(
                        "UPDATE psn_subscriptions SET expires_at = ? WHERE psn_key = ?",
                        (past_iso, 'trial_gamer01'),
                    )
                    conn.commit()

                r_ann = disp.handle_rpc({'msgid': 'CMD_GET_URGENT_ANNOUNCEMENT', 'rqid': 2}, client_ip='192.168.1.51')
                self.assertEqual(r_ann['is_announcement'], 'YES')
                self.assertIn('trial_gamer01', r_ann['announcement_data']['body'])

                r_hb = disp.handle_rpc({'msgid': 'CMD_SEND_HEARTBEAT', 'rqid': 3}, client_ip='192.168.1.51')
                self.assertEqual(r_hb['result'], 'ERR_AUTH')
                self.assertTrue(r_hb.get('_force_disconnect'))

                # 3. Admin grants +30 days via HTTP API -> player can immediately log back in & create room
                res_grant = http_json(port, 'POST', '/api/admin/subscriptions', {
                    'action': 'grant',
                    'psn_id': 'trial_gamer01',
                    'duration_days': 30,
                    'notes': 'Member Bulanan WA',
                })
                self.assertEqual(res_grant['status'], 'granted')
                self.assertEqual(res_grant['subscription']['effective_status'], 'active')

                r_relogin = disp.handle_rpc(
                    {'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 4, 'name': 'trial_gamer01'},
                    client_ip='192.168.1.51',
                )
                self.assertEqual(r_relogin['result'], 'NOERR')
                r_room = disp.handle_rpc({'msgid': 'CMD_CREATEJOIN_ROOM', 'rqid': 5, 'name': 'VIP Room'}, client_ip='192.168.1.51')
                self.assertEqual(r_room['result'], 'NOERR')
                self.assertEqual(len(disp.rooms), 1)

                # 4. Admin blocks & kicks -> room is immediately evicted and login denied
                res_blk = http_json(port, 'POST', '/api/admin/subscriptions', {
                    'action': 'block',
                    'psn_id': 'trial_gamer01',
                })
                self.assertEqual(res_blk['status'], 'blocked')
                self.assertEqual(len(disp.rooms), 0)
                r_denied = disp.handle_rpc({'msgid': 'CMD_SEND_HEARTBEAT', 'rqid': 6}, client_ip='192.168.1.51')
                self.assertEqual(r_denied['result'], 'ERR_AUTH')
            finally:
                srv.shutdown()
                srv.server_close()

    def test_online_division_and_competition_flows(self):
        import tempfile
        from core.gate_server import PES2018GateServer
        from core.server import PES2018ServerState

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            state = PES2018ServerState(db_path=os.path.join(td, 'div_test.db'), log_dir=td)
            gate = PES2018GateServer(port=0, log_dir=td, state=state)
            gate.dispatcher.handle_rpc(
                {'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 1, 'name': 'playerA', 'npid': {'opt': b'a5idps3\x00'}},
                client_ip='192.168.1.106',
            )
            gate.dispatcher.handle_rpc(
                {'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 2, 'name': 'playerB', 'npid': {'opt': b'a0idps3\x00'}},
                client_ip='192.168.1.107',
            )

            # Online Division: CMD_GET_DIVISION_INFO
            r_div = gate.dispatcher.handle_rpc({'msgid': 'CMD_GET_DIVISION_INFO', 'rqid': 401}, client_ip='192.168.1.106')
            self.assertEqual(r_div['result'], 'NOERR')
            self.assertNotIn('is_season_end', r_div)
            self.assertEqual(r_div['division_info']['division'], 'D12')
            self.assertEqual(r_div['division_info']['other_match_num'], 10)
            self.assertIn('match_record', r_div['division_info'])

            # Online Competition: list -> info -> join -> set team -> myresults -> playernum
            r_clist = gate.dispatcher.handle_rpc(
                {'msgid': 'CMD_GET_COMPLG_LIST', 'rqid': 402, 'compe_list_kind': 'NOW_PLAY', 'compe_kind': 'KONAMI_CHAMPIONSHIP'},
                client_ip='192.168.1.106',
            )
            self.assertEqual(r_clist['result'], 'NOERR')
            self.assertGreaterEqual(r_clist['compe_num'], 1)
            cid = r_clist['compe_list'][0]['compe_id']

            r_cinfo = gate.dispatcher.handle_rpc({'msgid': 'CMD_GET_COMPLG_INFO', 'rqid': 403, 'compe_id': cid}, client_ip='192.168.1.106')
            self.assertEqual(r_cinfo['compe_data']['compe_id'], cid)
            self.assertEqual(r_cinfo['compe_data']['status'], 'STARTED')

            gate.dispatcher.handle_rpc({'msgid': 'CMD_JOIN_COMPLG', 'rqid': 404, 'compe_id': cid}, client_ip='192.168.1.106')
            gate.dispatcher.handle_rpc({'msgid': 'CMD_JOIN_COMPLG', 'rqid': 405, 'compe_id': cid}, client_ip='192.168.1.107')
            r_myid = gate.dispatcher.handle_rpc({'msgid': 'CMD_GET_COMPLG_MYENTRY_COMPEID', 'rqid': 406}, client_ip='192.168.1.106')
            self.assertEqual(r_myid['compe_id'], cid)

            gate.dispatcher.handle_rpc(
                {'msgid': 'CMD_SET_COMPLG_TEAM', 'rqid': 407, 'team_id': 101, 'team_name': 'FC BARCELONA', 'member': []},
                client_ip='192.168.1.106',
            )
            r_tdata = gate.dispatcher.handle_rpc({'msgid': 'CMD_GET_COMPLG_TEAM_DATA', 'rqid': 408}, client_ip='192.168.1.106')
            self.assertEqual(r_tdata['team_id'], 101)
            r_pnum = gate.dispatcher.handle_rpc({'msgid': 'CMD_REQWATCH_COMPLG_PLAYERNUM', 'rqid': 409, 'compe_id': cid}, client_ip='192.168.1.106')
            self.assertEqual(r_pnum['player_num'], 2)

            # Queue isolation: OC_RANK does NOT pair with COMPE, only same matching_type pairs
            gate.dispatcher.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 410, 'matching_type': 'OC_RANK'}, client_ip='192.168.1.106')
            gate.dispatcher.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 411, 'matching_type': 'COMPE'}, client_ip='192.168.1.107')
            pending = gate.dispatcher.pop_all_pending_pushes()
            self.assertEqual(
                [p['matching_state'] for p in pending.get('192.168.1.106', [])],
                ['SEARCHING'],
            )
            self.assertNotIn('192.168.1.107', pending)

            # Second player switches to OC_RANK -> pairs cleanly
            gate.dispatcher.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 412, 'matching_type': 'OC_RANK'}, client_ip='192.168.1.107')
            pushes = gate.dispatcher.pop_all_pending_pushes()
            self.assertEqual(len(pushes.get('192.168.1.106', [])), 2)
            self.assertEqual(len(pushes.get('192.168.1.107', [])), 2)

    def test_admin_power_endpoint_validates_secret_and_triggers_shutdown(self):
        import http.client
        import json
        import tempfile
        import threading
        from config.config import SERVER_CONFIG
        from core.server import create_server

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            stop_event = threading.Event()
            srv, state = create_server(
                host='127.0.0.1',
                port=0,
                db_path=os.path.join(td, 'power_test.db'),
                log_dir=td,
            )
            port = srv.server_port

            def _on_stop():
                stop_event.set()
                srv.shutdown()

            state.shutdown_callback = _on_stop
            server_thread = threading.Thread(target=srv.serve_forever, daemon=True)
            server_thread.start()

            try:
                # 1. Invalid secret -> HTTP 403
                conn = http.client.HTTPConnection('127.0.0.1', port, timeout=3)
                conn.request(
                    'POST',
                    '/api/admin/power',
                    body=json.dumps({'action': 'stop', 'secret': 'wrong-secret'}),
                    headers={'Content-Type': 'application/json'},
                )
                resp_bad = conn.getresponse()
                resp_bad.read()
                conn.close()
                self.assertEqual(resp_bad.status, 403)
                self.assertFalse(stop_event.is_set())

                # 2. Unsupported action -> HTTP 400
                conn = http.client.HTTPConnection('127.0.0.1', port, timeout=3)
                conn.request(
                    'POST',
                    '/api/admin/power',
                    body=json.dumps({'action': 'reboot_os', 'secret': SERVER_CONFIG['secret_key']}),
                    headers={'Content-Type': 'application/json'},
                )
                resp_invalid_action = conn.getresponse()
                resp_invalid_action.read()
                conn.close()
                self.assertEqual(resp_invalid_action.status, 400)

                # 3. Valid stop request -> HTTP 200 and triggers shutdown callback
                conn = http.client.HTTPConnection('127.0.0.1', port, timeout=3)
                conn.request(
                    'POST',
                    '/api/admin/power',
                    body=json.dumps({'action': 'stop', 'secret': SERVER_CONFIG['secret_key']}),
                    headers={'Content-Type': 'application/json'},
                )
                resp_ok = conn.getresponse()
                payload_ok = json.loads(resp_ok.read().decode('utf-8'))
                conn.close()

                self.assertEqual(resp_ok.status, 200)
                self.assertEqual(payload_ok.get('status'), 'stopping')
                self.assertTrue(stop_event.wait(timeout=2.0))
                server_thread.join(timeout=2.0)
                self.assertFalse(server_thread.is_alive())
            finally:
                srv.shutdown()
                srv.server_close()

    def test_vps_split_horizon_ip_routing_and_tcp_dns_support(self):
        from core.ncl_rpc_handlers import PES2018NCLDispatcher
        from core.server import PES2018ServerState
        from network.dns_server import LocalDNS, SimpleDNSServer

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            # 1. Split-horizon DNS: external players get VPS public IP, same-LAN players get local LAN IP
            dns = LocalDNS(
                public_ip='203.175.10.20',
                local_ip='192.168.1.10',
                research_mode=False,
                log_dir=td,
            )
            q_gate = build_dns_query('pes18-ps3us-gate.cs.konami.net', qtype=1)
            resp_ext = dns.handle_packet(q_gate, '114.122.45.67')
            resp_lan = dns.handle_packet(q_gate, '192.168.1.35')
            self.assertEqual(socket.inet_ntoa(resp_ext[-4:]), '203.175.10.20')
            self.assertEqual(socket.inet_ntoa(resp_lan[-4:]), '192.168.1.10')

            # Reverse PTR lookup returns NXDOMAIN (rcode=3), never SERVFAIL (rcode=2)
            q_ptr = build_dns_query('10.1.168.192.in-addr.arpa', qtype=12)
            resp_ptr = dns.handle_packet(q_ptr, '114.122.45.67')
            (_, resp_flags, _, _, _, _) = struct.unpack('!HHHHHH', resp_ptr[:12])
            self.assertEqual(resp_flags & 0x0F, 3)

            # 2. GateInfo.php & NCL CMD_GET_SVRLIST / CMD_GET_URLLIST advertise VPS IP to external players
            state = PES2018ServerState(
                db_path=os.path.join(td, 'vps_test.db'),
                log_dir=td,
                public_ip='203.175.10.20',
                local_ip='192.168.1.10',
            )
            self.assertIn('http://203.175.10.20/ntl/api/PutLog.php', state.build_gate_info_text('114.122.45.67'))
            self.assertIn('http://192.168.1.10/ntl/api/PutLog.php', state.build_gate_info_text('192.168.1.35'))

            disp = PES2018NCLDispatcher(
                lan_ip=state.lan_ip,
                public_ip='203.175.10.20',
                local_ip='192.168.1.10',
                profiles=state.profiles,
                subscriptions=state.subscriptions,
            )
            svr_ext = disp.handle_rpc({'msgid': 'CMD_GET_SVRLIST', 'rqid': 1}, client_ip='114.122.45.67')
            svr_lan = disp.handle_rpc({'msgid': 'CMD_GET_SVRLIST', 'rqid': 2}, client_ip='192.168.1.35')
            self.assertEqual(svr_ext['svrlist'][0]['svraddr'], '203.175.10.20')
            self.assertEqual(svr_lan['svrlist'][0]['svraddr'], '192.168.1.10')

            urls_ext = disp.handle_rpc({'msgid': 'CMD_GET_URLLIST', 'rqid': 3}, client_ip='114.122.45.67')
            self.assertTrue(urls_ext['ulist'][0]['url'].startswith('http://203.175.10.20/'))

            # 3. SimpleDNSServer answers over TCP Port 53 as well as UDP
            sock_probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock_probe.bind(('127.0.0.1', 0))
            free_port = sock_probe.getsockname()[1]
            sock_probe.close()

            dns_srv = SimpleDNSServer(dns, host='127.0.0.1', port=free_port, enable_tcp=True)
            t = threading.Thread(target=dns_srv.start, daemon=True)
            t.start()
            try:
                deadline = threading.Event()
                for _ in range(20):
                    if dns_srv.tcp_sock is not None:
                        break
                    deadline.wait(0.05)

                with socket.create_connection(('127.0.0.1', free_port), timeout=2.0) as tsock:
                    tsock.sendall(struct.pack('!H', len(q_gate)) + q_gate)
                    hdr = LocalDNS._recv_exact(tsock, 2)
                    (rlen,) = struct.unpack('!H', hdr)
                    tcp_resp = LocalDNS._recv_exact(tsock, rlen)
                    self.assertEqual(socket.inet_ntoa(tcp_resp[-4:]), '203.175.10.20')
            finally:
                dns_srv.stop()
                t.join(timeout=2.0)

    def test_20_online_badge_does_not_leak_across_accounts_sharing_last_ip(self):
        import tempfile
        import threading
        from core.gate_server import PES2018GateServer
        from core.ncl_rpc_handlers import PES2018NCLDispatcher
        from core.server import PES2018ServerState

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            state = PES2018ServerState(
                db_path=os.path.join(tmpdir, 'pes_badge.db'),
                log_dir=tmpdir,
                public_ip='103.127.133.14',
                local_ip='192.168.1.10',
            )
            disp = PES2018NCLDispatcher(
                lan_ip='103.127.133.14',
                gate_port=12000,
                lobbies=state.lobbies,
                matches=state.matches,
                profiles=state.profiles,
                subscriptions=state.subscriptions,
            )
            gate = PES2018GateServer(host='127.0.0.1', port=0, log_dir=tmpdir, use_tls=False, state=state)
            gate.dispatcher = disp
            gate.running = True
            state.gate_server = gate
            state.ncl_dispatcher = disp

            shared_ip = '182.8.97.0'
            state.subscriptions.check_or_start_access('old_account', client_ip=shared_ip)

            class _FakeSock:
                pass

            gate._register_active_client(shared_ip, _FakeSock(), threading.Lock())
            disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 1, 'name': 'gaming442_'}, client_ip=shared_ip)

            subs_payload = state.build_admin_subscriptions_payload()
            online_by_id = {row['psn_id']: row['is_online_now'] for row in subs_payload['subscriptions']}
            self.assertTrue(online_by_id['gaming442_'])
            self.assertFalse(online_by_id['old_account'])

    def test_21_friendly_room_resets_entry_and_stale_setenv_after_match(self):
        import tempfile
        from core.ncl_rpc_handlers import PES2018NCLDispatcher
        from core.server import PES2018ServerState

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            state = PES2018ServerState(db_path=os.path.join(tmpdir, 'pes_room_reset.db'), log_dir=tmpdir)
            disp = PES2018NCLDispatcher(
                lan_ip='103.127.133.14',
                gate_port=12000,
                lobbies=state.lobbies,
                matches=state.matches,
                profiles=state.profiles,
                subscriptions=state.subscriptions,
            )
            host_ip = '192.168.1.101'
            guest_ip = '192.168.1.102'

            disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 1, 'name': 'host_ps3'}, client_ip=host_ip)
            disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 1, 'name': 'guest_ps3'}, client_ip=guest_ip)

            create_resp = disp.handle_rpc({'msgid': 'CMD_CREATEJOIN_ROOM', 'rqid': 2, 'name': 'Room Test'}, client_ip=host_ip)
            room_id = create_resp['room_id']
            disp.handle_rpc({'msgid': 'CMD_JOIN_ROOM_NTL', 'rqid': 2, 'room_id': room_id}, client_ip=guest_ip)

            # Both players ready up and start match (SETENV)
            disp.handle_rpc({'msgid': 'CMD_ENTRY_GAME', 'rqid': 3, 'entry': 'TRUE', 'side': 'HOME'}, client_ip=host_ip)
            disp.handle_rpc({'msgid': 'CMD_ENTRY_GAME', 'rqid': 3, 'entry': 'TRUE', 'side': 'AWAY'}, client_ip=guest_ip)
            disp.handle_rpc({'msgid': 'CMD_CHANGE_GAMEPHASE', 'rqid': 4, 'phase': 'SETENV'}, client_ip=host_ip)
            self.assertEqual(disp.rooms[room_id]['status'], 'SETENV')

            # Returning to lobby after match must reset status=WAITING AND entry=FALSE for all players
            disp.pop_all_pending_pushes()
            disp.handle_rpc({'msgid': 'CMD_CHANGE_GAMEPHASE', 'rqid': 5, 'phase': 'WAIT'}, client_ip=host_ip)
            self.assertEqual(disp.rooms[room_id]['status'], 'WAITING')
            for pid, entry_info in disp.rooms[room_id]['entry_map'].items():
                self.assertEqual(entry_info['entry'], 'FALSE', f'pid={pid} entry should reset to FALSE')

            # If guest leaves and room somehow still had SETENV, a new joiner must reset room to WAITING
            disp.handle_rpc({'msgid': 'CMD_LEAVE_ROOM', 'rqid': 6}, client_ip=guest_ip)
            disp.rooms[room_id]['status'] = 'SETENV'
            disp.rooms[room_id]['entry_map'][disp.ip_to_pid[host_ip]] = {'entry': 'TRUE', 'side': 'HOME'}
            disp.handle_rpc({'msgid': 'CMD_JOIN_ROOM_NTL', 'rqid': 7, 'room_id': room_id}, client_ip=guest_ip)
            self.assertEqual(disp.rooms[room_id]['status'], 'WAITING')
            self.assertEqual(disp.rooms[room_id]['entry_map'][disp.ip_to_pid[host_ip]]['entry'], 'FALSE')

    def test_22_real_ps3_cmd_set_gameenv_nested_raw_blob_persists_all_settings(self):
        import tempfile
        from config.config import NCL_CONFIG
        from core.ncl_rpc_handlers import PES2018NCLDispatcher
        from core.server import PES2018ServerState
        from network.ncl_codec import NCLCodec

        codec = NCLCodec(
            blowfish_key=bytes.fromhex(NCL_CONFIG['blowfish_key_hex']),
            endian=NCL_CONFIG['blowfish_endian'],
            md5_mode=NCL_CONFIG['md5_mode'],
        )
        raw_frame = bytes.fromhex(
            '5bff2ed45b9f2e6556941fde9b533f3a3aadb86f1f6d624d902c0271083b4713'
            '145a0268ad1ce1e595429ae64ad4c40d0895c27c337c6d37648296cbc6254d26'
            'd17d3ff9bcd3aec54c1f27523e3e85c3af594213cfd8ca86ae383686b7fa939c'
            '11b92ac2d3e8c674c55337c02237dee8efa5106f096ee82615161f497370fb58'
            'ab616c62f65601239a64102e18ea268dd7f528be09ece5901d92459709803662'
            '8b2086b45e6c9d07f35758460b1ec94df32bd55ec327f725389e5c8780db1a2e'
            '73e35aaab98546f4'
        )
        info = codec.decode_frame(raw_frame)
        rpc = info['msgpack']
        expected_env = {
            'cpuLevel': 'NORMAL',
            'gametime': 5,
            'injury': 'NO',
            'ball_type': 0,
            'exGame': 'NO',
            'pkOnOff': 'NO',
            'substitution': 0,
            'limitTime': 'SHORT',
        }
        self.assertEqual(rpc['msgid'], 'CMD_SET_GAMEENV')
        self.assertEqual(rpc['game_env'], expected_env)
        self.assertNotIn('svrtype', rpc['game_env'])

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            state = PES2018ServerState(db_path=os.path.join(tmpdir, 'pes_gameenv.db'), log_dir=tmpdir)
            disp = PES2018NCLDispatcher(
                lan_ip='192.168.1.10',
                gate_port=12000,
                lobbies=state.lobbies,
                matches=state.matches,
                profiles=state.profiles,
                subscriptions=state.subscriptions,
            )
            host_ip = '192.168.1.35'
            create_resp = disp.handle_rpc({'msgid': 'CMD_CREATEJOIN_ROOM', 'rqid': 133, 'name': 'Room Test'}, client_ip=host_ip)
            room_id = create_resp['room_id']

            set_resp = disp.handle_rpc(rpc, client_ip=host_ip)
            self.assertEqual(set_resp['result'], 'NOERR')
            self.assertEqual(disp.rooms[room_id]['gameenv'], expected_env)

            watch_resp = disp.handle_rpc({'msgid': 'CMD_WATCH_DECIDE_GAMEENV', 'rqid': 135}, client_ip=host_ip)
            self.assertEqual(watch_resp['game_env'], expected_env)

            wire = codec.encode_rpc_frame(watch_resp, seq=1)
            roundtrip = codec.decode_frame(wire)
            self.assertEqual(roundtrip['msgpack']['game_env'], expected_env)

    def test_23_invited_joiner_with_entry_false_keeps_entrygame_empty_until_to_match(self):
        import tempfile
        from config.config import NCL_CONFIG
        from core.ncl_rpc_handlers import PES2018NCLDispatcher
        from core.server import PES2018ServerState
        from network.ncl_codec import NCLCodec

        codec = NCLCodec(
            blowfish_key=bytes.fromhex(NCL_CONFIG['blowfish_key_hex']),
            endian=NCL_CONFIG['blowfish_endian'],
            md5_mode=NCL_CONFIG['md5_mode'],
        )
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            state = PES2018ServerState(db_path=os.path.join(tmpdir, 'pes_invite.db'), log_dir=tmpdir)
            disp = PES2018NCLDispatcher(
                lan_ip='192.168.1.10',
                gate_port=12000,
                lobbies=state.lobbies,
                matches=state.matches,
                profiles=state.profiles,
                subscriptions=state.subscriptions,
            )
            host_ip = '192.168.1.35'
            guest_ip = '192.168.1.6'

            create_resp = disp.handle_rpc({'msgid': 'CMD_CREATEJOIN_ROOM', 'rqid': 1, 'name': 'Room Invite'}, client_ip=host_ip)
            room_id = create_resp['room_id']
            disp.pop_all_pending_pushes()

            disp.handle_rpc({'msgid': 'CMD_REQWATCHL_ROOMPLAYERLIST_NTL', 'rqid': 2, 'room_id': room_id}, client_ip=host_ip)
            init_pushes = disp.pop_all_pending_pushes()
            init_entry = [p for p in init_pushes.get(host_ip, []) if p['msgid'] == 'CMD_WATCH_ENTRY_GAME'][0]
            self.assertEqual(init_entry['entry_count'], 0)
            self.assertEqual(init_entry['entrygame'], [])

            # Round-trip empty entrygame wire frame
            wire_empty = codec.encode_rpc_frame(init_entry, seq=1)
            decoded_empty = codec.decode_frame(wire_empty)['msgpack']
            self.assertEqual(decoded_empty['entry_count'], 0)
            self.assertEqual(decoded_empty['entrygame'], [])

            # Invited friend joins and sends CMD_ENTRY_GAME entry=FALSE (matching Packet #42 & #47)
            disp.handle_rpc(
                {'msgid': 'CMD_JOIN_ROOM_NTL', 'rqid': 58, 'room_id': room_id, 'is_invited': 'YES', 'password': ''},
                client_ip=guest_ip,
            )
            disp.pop_all_pending_pushes()
            entry_false_resp = disp.handle_rpc(
                {'msgid': 'CMD_ENTRY_GAME', 'rqid': 63, 'entry': 'FALSE', 'side': 'AWAY'},
                client_ip=guest_ip,
            )
            self.assertEqual(entry_false_resp['entryflag'], 'FALSE')
            self.assertEqual(entry_false_resp['gameNum'], 0)
            pushes_after_join = disp.pop_all_pending_pushes()
            host_entry_push = [p for p in pushes_after_join.get(host_ip, []) if p['msgid'] == 'CMD_WATCH_ENTRY_GAME'][0]
            self.assertEqual(host_entry_push['entry_count'], 0)
            self.assertEqual(host_entry_push['entrygame'], [])
            self.assertEqual(disp.rooms[room_id]['status'], 'WAITING')

            # Host clicks To Match (entry=TRUE) -> 1 ready player
            disp.handle_rpc({'msgid': 'CMD_ENTRY_GAME', 'rqid': 10, 'entry': 'TRUE', 'side': 'HOME'}, client_ip=host_ip)
            pushes_host_ready = disp.pop_all_pending_pushes()
            host_ready_push = [p for p in pushes_host_ready.get(host_ip, []) if p['msgid'] == 'CMD_WATCH_ENTRY_GAME'][0]
            self.assertEqual(host_ready_push['entry_count'], 1)
            self.assertEqual(host_ready_push['entrygame'], [{'pid': 10035, 'entryNum': 0, 'gameNum': 0}])

            # Guest clicks To Match (entry=TRUE) -> 2 ready players
            disp.handle_rpc({'msgid': 'CMD_ENTRY_GAME', 'rqid': 64, 'entry': 'TRUE', 'side': 'AWAY'}, client_ip=guest_ip)
            pushes_both_ready = disp.pop_all_pending_pushes()
            both_ready_push = [p for p in pushes_both_ready.get(host_ip, []) if p['msgid'] == 'CMD_WATCH_ENTRY_GAME'][0]
            self.assertEqual(both_ready_push['entry_count'], 2)
            self.assertEqual(
                both_ready_push['entrygame'],
                [
                    {'pid': 10035, 'entryNum': 0, 'gameNum': 0},
                    {'pid': 10006, 'entryNum': 1, 'gameNum': 0},
                ],
            )

    def test_22_teamplay_multi_server_env_and_nested_gamerelay(self):
        import json
        import tempfile
        from core.ncl_rpc_handlers import PES2018NCLDispatcher
        from core.server import PES2018ServerState

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            state = PES2018ServerState(
                db_path=os.path.join(tmpdir, 'pes_multi.db'),
                log_dir=tmpdir,
                public_ip='103.127.133.14',
                local_ip='192.168.1.10',
            )
            disp = PES2018NCLDispatcher(
                lan_ip=state.lan_ip,
                public_ip='103.127.133.14',
                local_ip='192.168.1.10',
                gate_port=12000,
                lobbies=state.lobbies,
                matches=state.matches,
                profiles=state.profiles,
                subscriptions=state.subscriptions,
            )

            lan_ip = '192.168.1.35'
            pub_ip = '182.8.97.0'

            # 1. Entering MULTI online mode enables KeyExchangeEncryptionKey & nested gamerelay
            join_resp = disp.handle_rpc({'msgid': 'CMD_JOIN_ONLINE_MODE', 'rqid': 1, 'online_mode': 'MULTI'}, client_ip=lan_ip)
            self.assertEqual(join_resp['result'], 'NOERR')

            env_resp = disp.handle_rpc({'msgid': 'CMD_GET_SERVER_ENV', 'rqid': 2}, client_ip=lan_ip)
            proto_opt = json.loads(env_resp['proto_opt'])
            self.assertIn('KeyExchangeEncryptionKey', proto_opt['CS']['Domain'])

            relay_lan = disp.handle_rpc({'msgid': 'CMD_GET_GAMERELAY', 'rqid': 3}, client_ip=lan_ip)
            self.assertEqual(relay_lan['game_sycom'], 'P2P')
            self.assertIn('gamerelay', relay_lan)
            self.assertEqual(relay_lan['gamerelay']['ip_addr'], '192.168.1.10')
            self.assertEqual(relay_lan['gamerelay']['sg_identifier'], '')
            self.assertEqual(relay_lan['gamerelay']['port'], 3479)
            self.assertEqual(relay_lan['gamerelay']['grid'], 1)

            # Public client gets public_ip via split-horizon
            disp.handle_rpc({'msgid': 'CMD_JOIN_ONLINE_MODE', 'rqid': 10, 'online_mode': 'MULTI'}, client_ip=pub_ip)
            relay_pub = disp.handle_rpc({'msgid': 'CMD_GET_GAMERELAY', 'rqid': 11}, client_ip=pub_ip)
            self.assertEqual(relay_pub['game_sycom'], 'P2P')
            self.assertEqual(relay_pub['gamerelay']['ip_addr'], '103.127.133.14')

            # 2. Leaving MULTI and entering FREE preserves proven P2P Friendly Match behavior
            disp.handle_rpc({'msgid': 'CMD_LEAVE_ONLINE_MODE', 'rqid': 4}, client_ip=lan_ip)
            disp.handle_rpc({'msgid': 'CMD_JOIN_ONLINE_MODE', 'rqid': 5, 'online_mode': 'FREE'}, client_ip=lan_ip)
            relay_free = disp.handle_rpc({'msgid': 'CMD_GET_GAMERELAY', 'rqid': 6}, client_ip=lan_ip)
            self.assertEqual(relay_free['game_sycom'], 'P2P')
            self.assertNotIn('gamerelay', relay_free)

    def test_23_udp_3479_multiplexed_stun_and_gamerelay(self):
        import socket
        import struct
        import tempfile
        import threading
        from network.gamerelay_server import (
    GameRelayHandler,
    decode_key_exchange_259b,
    decode_state4_packet,
    encode_channel_chunk,
    encode_state4_packet,
    encode_transport_body,
    parse_channel_chunks,
    parse_transport_body,
    rc4_keystream,
)
        from network.stun_server import STUNServer

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            probe_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            probe_sock.bind(('127.0.0.1', 0))
            port = probe_sock.getsockname()[1]
            probe_sock.close()

            relay_handler = GameRelayHandler(
                log_dir=tmpdir,
                teamplay_room_lookup=lambda ip: 101,
                enable_tick_thread=False,
            )
            stun_srv = STUNServer(host='127.0.0.1', port=port, log_dir=tmpdir, non_stun_handler=relay_handler.handle_packet)
            t = threading.Thread(target=stun_srv.start, daemon=True)
            t.start()
            try:
                ev = threading.Event()
                for _ in range(20):
                    if stun_srv.sock is not None:
                        break
                    ev.wait(0.05)

                addr = ('127.0.0.1', port)
                c1 = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                c2 = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                c1.settimeout(2.0)
                c2.settimeout(2.0)
                try:
                    # 1. STUN Binding Request still returns 44B Binding Success (0x0101)
                    txid = b'\x11\x22\x33\x44' * 3
                    stun_req = struct.pack('!HH', 0x0001, 0) + b'\x21\x12\xa4\x42' + txid
                    c1.sendto(stun_req, addr)
                    stun_resp, _ = c1.recvfrom(1024)
                    self.assertEqual(len(stun_resp), 44)
                    self.assertEqual(struct.unpack('!H', stun_resp[:2])[0], 0x0101)

                    # 2. 7B probe receives a valid dynamic 259B KeyExchange response
                    probe7 = bytes.fromhex('c6236bc861e32c')
                    c1.sendto(probe7, addr)
                    hs7, _ = c1.recvfrom(1024)
                    self.assertEqual(len(hs7), 259)
                    self.assertIsNotNone(decode_key_exchange_259b(hs7))

                    # Verify wire codec round-trip on real pcap 20B frame
                    sample20 = bytes.fromhex('a67c8e915414cebf4913d5089aebfa1327e0dbff')
                    dec20 = GameRelayHandler.decode_wire_packet(sample20)
                    reenc20 = GameRelayHandler.encode_wire_packet(dec20[0], dec20[1:-1], dec20[-1])
                    self.assertEqual(reenc20, sample20)

                    # 3. 18B GameRelay probes receive unique valid 259B handshake responses
                    probe1 = b'\x01\x02\x03\x04\x05\x06\x07' + (b'\x00' * 11)
                    probe2 = b'\xaa\xbb\xcc\xdd\xee\xff\x01' + (b'\x00' * 11)
                    c1.sendto(probe1, addr)
                    hs1, _ = c1.recvfrom(1024)
                    self.assertEqual(len(hs1), 259)
                    skey1 = decode_key_exchange_259b(hs1)
                    self.assertIsNotNone(skey1)

                    c2.sendto(probe2, addr)
                    hs2, _ = c2.recvfrom(1024)
                    self.assertEqual(len(hs2), 259)
                    skey2 = decode_key_exchange_259b(hs2)
                    self.assertIsNotNone(skey2)
                    self.assertNotEqual(skey1, skey2)

                    # 4. Open Ch 0x05 + Ch 0x0f on c1 & c2 and verify encrypted Ch 0x0f relay over UDP
                    open_ch = encode_channel_chunk(0x01, 0, reliable_segments=[(0, [b'\x80\x05', b'\x80\x0f'])])
                    c1.sendto(encode_state4_packet(encode_transport_body(0, open_ch), skey1), addr)
                    c1_open_resp, _ = c1.recvfrom(1024)
                    c1_dec = decode_state4_packet(c1_open_resp, skey1)
                    self.assertIsNotNone(c1_dec)
                    c1_chunks = parse_channel_chunks(parse_transport_body(c1_dec[1])[3])
                    c1_topo = [item for ch in c1_chunks if ch['ch'] == 0x05 for _, item in ch['reliable']][-1]
                    c1_node_id = c1_topo[1] & 0x1F

                    c2.sendto(encode_state4_packet(encode_transport_body(0, open_ch), skey2), addr)
                    c2.recvfrom(1024)

                    bcast_payload = b'TEST_RELAY_FRAME'
                    bcast_chunk = encode_channel_chunk(0x0F, 0, reliable_segments=[(0, [bcast_payload])])
                    c1.sendto(encode_state4_packet(encode_transport_body(1, bcast_chunk), skey1), addr)
                    fwd, _ = c2.recvfrom(1024)
                    fwd_dec = decode_state4_packet(fwd, skey2)
                    self.assertIsNotNone(fwd_dec)
                    fwd_chunks = parse_channel_chunks(parse_transport_body(fwd_dec[1])[3])
                    fwd_items = [item for ch in fwd_chunks if ch['ch'] == 0x0F for _, item in ch['reliable']]
                    expected_src_hdr = struct.pack('!H', 0x4000 | (c1_node_id << 4))
                    self.assertEqual(fwd_items, [expected_src_hdr + bcast_payload])
                finally:
                    c1.close()
                    c2.close()

                jsonl_path = os.path.join(tmpdir, 'gamerelay_3479_packets.jsonl')
                self.assertTrue(os.path.exists(jsonl_path))
                self.assertEqual(relay_handler.handshakes, 3)
                self.assertEqual(relay_handler.relayed_packets, 1)
            finally:
                relay_handler.stop()
                stun_srv.stop()
                t.join(timeout=2.0)

    def test_24_teamplay_entries_and_leave_game_resets_room_to_waiting(self):
        import tempfile
        from core.ncl_rpc_handlers import PES2018NCLDispatcher
        from core.server import PES2018ServerState

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            state = PES2018ServerState(
                db_path=os.path.join(tmpdir, 'pes_tp24.db'),
                log_dir=tmpdir,
                local_ip='192.168.1.10',
            )
            disp = PES2018NCLDispatcher(
                lan_ip='192.168.1.10', gate_port=12000, http_port=80,
                lobbies=state.lobbies, matches=state.matches,
                profiles=state.profiles, subscriptions=state.subscriptions,
            )
            p1_ip = '192.168.1.35'
            p2_ip = '192.168.1.36'

            disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 1, 'name': 'host_tp', 'npid': {'opt': b'a1idps3\x00'}}, client_ip=p1_ip)
            disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 2, 'name': 'guest_tp', 'npid': {'opt': b'a2idps3\x00'}}, client_ip=p2_ip)
            disp.handle_rpc({'msgid': 'CMD_JOIN_ONLINE_MODE', 'rqid': 3, 'online_mode': 'MULTI'}, client_ip=p1_ip)
            disp.handle_rpc({'msgid': 'CMD_JOIN_ONLINE_MODE', 'rqid': 4, 'online_mode': 'MULTI'}, client_ip=p2_ip)

            r_create = disp.handle_rpc({
                'msgid': 'CMD_CREATEJOIN_ROOM', 'rqid': 5, 'name': 'Room TP',
                'match_type': 'MULTI', 'max_players': 22,
            }, client_ip=p1_ip)
            rid = r_create['room_id']

            p1_pid = disp.ip_to_pid[p1_ip]
            p2_pid = disp.ip_to_pid[p2_ip]

            # Room list must carry owner_pname + game_phase/is_original_player/game_rating_limit
            rl_before = disp.handle_rpc({'msgid': 'CMD_REQWATCHL_ROOMLIST', 'rqid': 51}, client_ip=p2_ip)
            rm_before = [r for r in rl_before['list_data'] if r['room_id'] == rid][0]
            self.assertEqual(rm_before['game_phase'], 'WAIT')
            self.assertEqual(rm_before['is_original_player'], 'NO')
            self.assertEqual(rm_before['game_rating_limit'], 'NONE')
            self.assertEqual(rm_before['owner_pname']['name'], 'host_tp')
            self.assertEqual(rm_before['owner_pname']['psn_user_id']['online_id'], 'host_tp')
            self.assertIn('npid', rm_before['owner_pname'])

            # In Team Play, CMD_GET_ENTRY_GAME must start empty and stay empty after join
            # until players explicitly call CMD_ENTRY_GAME(entry='TRUE').
            eg1 = disp.handle_rpc({'msgid': 'CMD_GET_ENTRY_GAME', 'rqid': 6}, client_ip=p1_ip)
            self.assertEqual(eg1['entry_count'], 0)
            self.assertEqual(eg1['entrygame'], [])

            join_resp = disp.handle_rpc({'msgid': 'CMD_JOIN_ROOM_NTL', 'rqid': 7, 'room_id': rid}, client_ip=p2_ip)
            self.assertEqual(join_resp['room_owner']['name'], 'host_tp')
            eg2 = disp.handle_rpc({'msgid': 'CMD_GET_ENTRY_GAME', 'rqid': 8}, client_ip=p1_ip)
            self.assertEqual(eg2['entry_count'], 0)
            self.assertEqual(eg2['entrygame'], [])

            # owner_pname must remain Host's name after Guest joins
            rl_after = disp.handle_rpc({'msgid': 'CMD_REQWATCHL_ROOMLIST', 'rqid': 52}, client_ip=p2_ip)
            rm_after = [r for r in rl_after['list_data'] if r['room_id'] == rid][0]
            self.assertEqual(rm_after['owner_pname']['name'], 'host_tp')
            self.assertEqual(rm_after['owner_pname']['psn_user_id']['online_id'], 'host_tp')
            self.assertIn('npid', rm_after['owner_pname'])
            from config.config import NCL_CONFIG
            from network.ncl_codec import NCLCodec
            codec = NCLCodec(
                blowfish_key=bytes.fromhex(NCL_CONFIG['blowfish_key_hex']),
                endian=NCL_CONFIG['blowfish_endian'],
                md5_mode=NCL_CONFIG['md5_mode'],
            )
            rl_wire = codec.encode_rpc_frame(rl_after, seq=1)
            self.assertGreater(len(rl_wire), 0)
            rl_dec = codec.decode_frame(rl_wire)
            self.assertTrue(rl_dec['md5_valid'])

            # Explicit CMD_ENTRY_GAME toggles readiness in entry_map
            disp.handle_rpc({'msgid': 'CMD_ENTRY_GAME', 'rqid': 81, 'entry': 'TRUE', 'side': 'HOME'}, client_ip=p1_ip)
            eg_h = disp.handle_rpc({'msgid': 'CMD_GET_ENTRY_GAME', 'rqid': 82}, client_ip=p1_ip)
            self.assertEqual(eg_h['entry_count'], 1)
            self.assertEqual([e['pid'] for e in eg_h['entrygame']], [p1_pid])

            disp.handle_rpc({'msgid': 'CMD_ENTRY_GAME', 'rqid': 83, 'entry': 'TRUE', 'side': 'AWAY'}, client_ip=p2_ip)
            eg_both = disp.handle_rpc({'msgid': 'CMD_GET_ENTRY_GAME', 'rqid': 84}, client_ip=p1_ip)
            self.assertEqual(eg_both['entry_count'], 2)
            self.assertEqual([e['pid'] for e in eg_both['entrygame']], [p1_pid, p2_pid])

            disp.handle_rpc({'msgid': 'CMD_ENTRY_GAME', 'rqid': 85, 'entry': 'FALSE', 'side': 'AWAY'}, client_ip=p2_ip)
            eg_after_cancel = disp.handle_rpc({'msgid': 'CMD_GET_ENTRY_GAME', 'rqid': 86}, client_ip=p1_ip)
            self.assertEqual(eg_after_cancel['entry_count'], 1)
            self.assertEqual([e['pid'] for e in eg_after_cancel['entrygame']], [p1_pid])

            disp.handle_rpc({'msgid': 'CMD_ENTRY_GAME', 'rqid': 87, 'entry': 'TRUE', 'side': 'AWAY'}, client_ip=p2_ip)

            # Match starts -> status becomes SETENV
            disp.handle_rpc({'msgid': 'CMD_SET_GAMEMEMBER', 'rqid': 9}, client_ip=p1_ip)
            self.assertEqual(disp.rooms[rid]['status'], 'SETENV')
            disp.pop_pending_pushes(p1_ip)
            disp.pop_pending_pushes(p2_ip)

            # Match ends via CMD_SEND_GAME_RESULT -> status resets to WAITING and entrygame
            # resets to empty, pushing CMD_WATCH_ENTRY_GAME(0) to both, while NOT pushing
            # CMD_WATCH_ROOMSTATE(WAITING) prematurely before players return to lobby.
            disp.handle_rpc({'msgid': 'CMD_SEND_GAME_RESULT', 'rqid': 10}, client_ip=p1_ip)
            self.assertEqual(disp.rooms[rid]['status'], 'WAITING')
            for ip in (p1_ip, p2_ip):
                pushes = disp.pop_pending_pushes(ip)
                state_pushes = [p for p in pushes if p.get('msgid') == 'CMD_WATCH_ROOMSTATE']
                self.assertEqual(state_pushes, [])
                eg_pushes = [p for p in pushes if p.get('msgid') == 'CMD_WATCH_ENTRY_GAME']
                self.assertTrue(eg_pushes)
                self.assertEqual(eg_pushes[-1]['entry_count'], 0)
                self.assertEqual(eg_pushes[-1]['entrygame'], [])
            eg_reset = disp.handle_rpc({'msgid': 'CMD_GET_ENTRY_GAME', 'rqid': 101}, client_ip=p1_ip)
            self.assertEqual(eg_reset['entry_count'], 0)
            self.assertEqual(eg_reset['entrygame'], [])

            # When players actually return via CMD_LEAVE_GAME, each gets CMD_WATCH_ROOMSTATE(WAITING).
            disp.handle_rpc({'msgid': 'CMD_LEAVE_GAME', 'rqid': 1011}, client_ip=p1_ip)
            p1_leave_pushes = disp.pop_pending_pushes(p1_ip)
            self.assertTrue(any(
                p.get('msgid') == 'CMD_WATCH_ROOMSTATE' and p.get('state') == 'WAITING'
                for p in p1_leave_pushes
            ))

            # Trailing CMD_LEAVE_GAME from p2 while status is already WAITING must NOT wipe
            # p1's new entry='TRUE', and p2 still receives CMD_WATCH_ROOMSTATE(WAITING).
            disp.handle_rpc({'msgid': 'CMD_ENTRY_GAME', 'rqid': 102, 'entry': 'TRUE', 'side': 'HOME'}, client_ip=p1_ip)
            disp.pop_pending_pushes(p2_ip)
            disp.handle_rpc({'msgid': 'CMD_LEAVE_GAME', 'rqid': 103}, client_ip=p2_ip)
            p2_leave_pushes = disp.pop_pending_pushes(p2_ip)
            self.assertTrue(any(
                p.get('msgid') == 'CMD_WATCH_ROOMSTATE' and p.get('state') == 'WAITING'
                for p in p2_leave_pushes
            ))
            eg_after_p2_leave = disp.handle_rpc({'msgid': 'CMD_GET_ENTRY_GAME', 'rqid': 104}, client_ip=p1_ip)
            self.assertEqual(eg_after_p2_leave['entry_count'], 1)
            self.assertEqual([e['pid'] for e in eg_after_p2_leave['entrygame']], [p1_pid])

            # Verify CMD_LEAVE_GAME directly from SETENV resets room and orders
            # CMD_WATCH_ENTRY_GAME BEFORE CMD_WATCH_ROOMSTATE(WAITING).
            disp.handle_rpc({'msgid': 'CMD_SET_GAMEMEMBER', 'rqid': 11}, client_ip=p1_ip)
            self.assertEqual(disp.rooms[rid]['status'], 'SETENV')
            disp.pop_pending_pushes(p1_ip)
            disp.handle_rpc({'msgid': 'CMD_LEAVE_GAME', 'rqid': 12}, client_ip=p1_ip)
            self.assertEqual(disp.rooms[rid]['status'], 'WAITING')
            p1_setenv_leave = disp.pop_pending_pushes(p1_ip)
            msgids = [p.get('msgid') for p in p1_setenv_leave]
            self.assertIn('CMD_WATCH_ENTRY_GAME', msgids)
            self.assertIn('CMD_WATCH_ROOMSTATE', msgids)
            self.assertLess(msgids.index('CMD_WATCH_ENTRY_GAME'), msgids.index('CMD_WATCH_ROOMSTATE'))
            eg_after_leave_setenv = disp.handle_rpc({'msgid': 'CMD_GET_ENTRY_GAME', 'rqid': 13}, client_ip=p1_ip)
            self.assertEqual(eg_after_leave_setenv['entry_count'], 0)
            self.assertEqual(eg_after_leave_setenv['entrygame'], [])

    def test_25_teamplay_notice_no_self_echo_room_option_and_keepalive(self):
        import tempfile
        import time
        from core.ncl_rpc_handlers import PES2018NCLDispatcher
        from core.server import PES2018ServerState
        from network.gamerelay_server import (
    GameRelayHandler,
    decode_key_exchange_259b,
    decode_state4_packet,
    encode_channel_chunk,
    encode_state4_packet,
    encode_transport_body,
    parse_channel_chunks,
    parse_transport_body,
    rc4_keystream,
)

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            state = PES2018ServerState(
                db_path=os.path.join(tmpdir, 'pes_tp25.db'),
                log_dir=tmpdir,
                local_ip='192.168.1.10',
            )
            disp = PES2018NCLDispatcher(
                lan_ip='192.168.1.10', gate_port=12000, http_port=80,
                lobbies=state.lobbies, matches=state.matches,
                profiles=state.profiles, subscriptions=state.subscriptions,
            )
            p1_ip = '192.168.1.35'
            p2_ip = '192.168.1.36'

            disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 1, 'name': 'host_tp', 'npid': {'opt': b'a1idps3\x00'}}, client_ip=p1_ip)
            disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 2, 'name': 'guest_tp', 'npid': {'opt': b'a2idps3\x00'}}, client_ip=p2_ip)
            p1_pid = disp.ip_to_pid[p1_ip]
            p2_pid = disp.ip_to_pid[p2_ip]

            r_create = disp.handle_rpc({
                'msgid': 'CMD_CREATEJOIN_ROOM', 'rqid': 3, 'name': 'Room TP',
                'match_type': 'MULTI', 'max_players': 22, 'auto_start_num': 0,
            }, client_ip=p1_ip)
            rid = r_create['room_id']
            disp.pop_pending_pushes(p1_ip)
            disp.pop_pending_pushes(p2_ip)

            # 1. CMD_SEND_NOTICE with explicit pid_list=[self] delivers CMD_WATCH_NOTICE to self
            #    (required by /EBOOT.ELF 0x00c22d10 to set room_data+0xb0 = 1) and NOT to p2.
            notice_payload = f'{{"count_zero":1796975095,"from_pid":{p1_pid},"notice_key":"MOMROOM_START_COUNTDOWN","reason":1}}\n'
            disp.handle_rpc({
                'msgid': 'CMD_SEND_NOTICE', 'rqid': 4, 'pid_list': [p1_pid], 'data': notice_payload,
            }, client_ip=p1_ip)
            p1_self = disp.pop_pending_pushes(p1_ip)
            self.assertEqual(len(p1_self), 1)
            self.assertEqual(p1_self[0]['msgid'], 'CMD_WATCH_NOTICE')
            self.assertEqual(disp.pop_pending_pushes(p2_ip), [])

            # 2. CMD_SEND_NOTICE with pid_list=[self, p2] delivers to BOTH p1 and p2;
            #    peer-only pid_list=[p2] (e.g. MOMROOM_REQUEST_COUNTDOWN) delivers ONLY to p2.
            disp.handle_rpc({
                'msgid': 'CMD_SEND_NOTICE', 'rqid': 5, 'pid_list': [p1_pid, p2_pid], 'data': notice_payload,
            }, client_ip=p1_ip)
            p1_both = disp.pop_pending_pushes(p1_ip)
            p2_both = disp.pop_pending_pushes(p2_ip)
            self.assertEqual(len(p1_both), 1)
            self.assertEqual(p1_both[0]['msgid'], 'CMD_WATCH_NOTICE')
            self.assertEqual(len(p2_both), 1)
            self.assertEqual(p2_both[0]['msgid'], 'CMD_WATCH_NOTICE')

            req_payload = f'{{"from_pid":{p1_pid},"notice_key":"MOMROOM_REQUEST_COUNTDOWN"}}\n'
            disp.handle_rpc({
                'msgid': 'CMD_SEND_NOTICE', 'rqid': 51, 'pid_list': [p2_pid], 'data': req_payload,
            }, client_ip=p1_ip)
            self.assertEqual(disp.pop_pending_pushes(p1_ip), [])
            p2_only = disp.pop_pending_pushes(p2_ip)
            self.assertEqual(len(p2_only), 1)
            self.assertEqual(p2_only[0]['msgid'], 'CMD_WATCH_NOTICE')

            # 3. CMD_SET_ROOM_OPTION updates Team Play room fields
            disp.handle_rpc({
                'msgid': 'CMD_SET_ROOM_OPTION', 'rqid': 6, 'room_id': rid,
                'name': 'Room Updated', 'password': 'secret', 'is_anyplayers': 'NO',
                'auto_start_num': 8, 'game_rating_limit': 'SIMILAR',
            }, client_ip=p1_ip)
            rm = disp.rooms[rid]
            self.assertEqual(rm['name'], 'Room Updated')
            self.assertEqual(rm['is_passwd'], 'YES')
            self.assertEqual(rm['is_anyplayers'], 'NO')
            self.assertEqual(rm['auto_start_num'], 8)
            self.assertEqual(rm['game_rating_limit'], 'SIMILAR')

            # 4. Dynamic GameRelayHandler handles LinkUp, Open/Close, and Ping/Pong cleanly
            room_map = {'192.168.1.35': rid, '192.168.1.6': rid}
            gr = GameRelayHandler(teamplay_room_lookup=room_map.get, enable_tick_thread=False)
            try:
                sent = {}
                send_cb = lambda b, a: sent.setdefault(a, []).append(b)
                addr = ('192.168.1.35', 30536)
                peer2 = ('192.168.1.6', 41000)

                gr.handle_packet(bytes.fromhex('df4d20a678059e'), addr, send_cb)
                hs1 = sent.pop(addr)
                self.assertEqual(len(hs1), 1)
                self.assertEqual(len(hs1[0]), 259)
                skey1 = decode_key_exchange_259b(hs1[0])
                self.assertIsNotNone(skey1)

                gr.handle_packet(bytes.fromhex('df4d20a678059e'), peer2, send_cb)
                hs2 = sent.pop(peer2)
                skey2 = decode_key_exchange_259b(hs2[0])
                self.assertIsNotNone(skey2)
                self.assertNotEqual(skey1, skey2)

                # Ch 0x00 LinkUp + Ch 0x01 Open (0x05, 0x0e, 0x0f) + Ping (0x80)
                open_body = encode_transport_body(
                    22,
                    encode_channel_chunk(0x00, 0, reliable_segments=[(0, [b'\x80'])])
                    + encode_channel_chunk(0x01, 0, reliable_segments=[(0, [b'\x80\x05', b'\x80\x0e', b'\x80\x0f'])]),
                    ping_req=True,
                )
                gr.handle_packet(encode_state4_packet(open_body, skey1), addr, send_cb)
                # Control frames on peer1 must NEVER leak to peer2
                self.assertEqual(sent.get(peer2, []), [])

                r1 = sent.pop(addr)
                self.assertTrue(r1)
                p_dec = decode_state4_packet(r1[0], skey1)
                self.assertIsNotNone(p_dec)
                _, f2, pong, rest = parse_transport_body(p_dec[1])
                self.assertEqual(f2 & 0x40, 0x40)
                self.assertEqual(pong, (22, 0))
                chs = {c['ch']: c for c in parse_channel_chunks(rest)}
                self.assertEqual([m for _, m in chs[0x00]['reliable']], [b'\x90'])
                self.assertEqual([m for _, m in chs[0x01]['reliable']], [b'\x90\x05', b'\x90\x0e', b'\x90\x0f'])
                p1_node = chs[0x05]['reliable'][0][1][1] & 0x1F

                # 5. Team Play joiner must NOT receive CMD_WATCH_DECIDE_GAMEENV immediately on join
                disp.pop_pending_pushes(p2_ip)
                disp.handle_rpc({'msgid': 'CMD_JOIN_ROOM_NTL', 'rqid': 30, 'room_id': rid}, client_ip=p2_ip)
                p2_join_pushes = [m['msgid'] for m in disp.pop_pending_pushes(p2_ip)]
                self.assertNotIn('CMD_WATCH_DECIDE_GAMEENV', p2_join_pushes)

                # 6. Peer2 opens Ch 0x05 + Ch 0x0f; broadcast on Ch 0x0f relays with 2B src header,
                #    then Ch 0x01 Close advances ack cleanly from 3 -> 6.
                gr.handle_packet(
                    encode_state4_packet(
                        encode_transport_body(
                            0,
                            encode_channel_chunk(0x01, 0, reliable_segments=[(0, [b'\x80\x05', b'\x80\x0f'])]),
                        ),
                        skey2,
                    ),
                    peer2,
                    send_cb,
                )
                sent.pop(peer2, None)
                sent.pop(addr, None)

                payload_64b = b'\xcc' * 64
                gr.handle_packet(
                    encode_state4_packet(
                        encode_transport_body(
                            23,
                            encode_channel_chunk(0x0F, 0, reliable_segments=[(0, [payload_64b])]),
                        ),
                        skey1,
                    ),
                    addr,
                    send_cb,
                )
                fwd_list = sent.pop(peer2, [])
                self.assertEqual(len(fwd_list), 1)
                fwd_chs = parse_channel_chunks(parse_transport_body(decode_state4_packet(fwd_list[0], skey2)[1])[3])
                self.assertEqual(
                    [m for _, m in fwd_chs[0]['reliable']],
                    [struct.pack('!H', 0x4000 | (p1_node << 4)) + payload_64b],
                )
                sent.pop(addr, None)  # drain Ch 0x0f ACK on sender

                # Piggybacked close [02 40 0e, 02 40 0f, 02 40 05] -> ack advances to 6
                close_body = encode_transport_body(
                    24,
                    encode_channel_chunk(0x01, 3, reliable_segments=[(3, [b'\x40\x0e', b'\x40\x0f', b'\x40\x05'])]),
                )
                gr.handle_packet(encode_state4_packet(close_body, skey1), addr, send_cb)
                close_resp = sent.pop(addr)
                self.assertTrue(close_resp)
                close_chs = parse_channel_chunks(parse_transport_body(decode_state4_packet(close_resp[0], skey1)[1])[3])
                ch1_close = [c for c in close_chs if c['ch'] == 0x01]
                self.assertEqual(ch1_close[0]['ack_seq'], 6)
                self.assertEqual(ch1_close[0]['reliable'], [])
            finally:
                gr.stop()

    def test_26_gamerelay_dynamic_protocol_and_match_channels(self):
        import time

        # 1. Verify crypto helpers against real PCAP Session-1 KeyExchange 259B
        skey_s1 = decode_key_exchange_259b(GameRelayHandler.REFERENCE_HANDSHAKE_259B)
        self.assertIsNotNone(skey_s1)
        self.assertEqual(skey_s1[:16].hex(), 'b5b7ba6371ec482586a2d34a2a612d3b')
        self.assertEqual(rc4_keystream(skey_s1, 6)[3:6].hex(), '1fc540')

        # RAW & ZLIB round-trip + invalid flag / checksum / zlib rejection
        sample_body = encode_transport_body(7, b'\x00' * 80)
        raw_pkt = encode_state4_packet(sample_body, skey_s1, compress=False, rand6=0x15)
        self.assertEqual(decode_state4_packet(raw_pkt, skey_s1), (0x15, sample_body))
        zlib_pkt = encode_state4_packet(sample_body, skey_s1, compress=True, rand6=0x15)
        self.assertEqual(decode_state4_packet(zlib_pkt, skey_s1), (0x55, sample_body))
        self.assertIsNone(decode_state4_packet(GameRelayHandler.REFERENCE_HANDSHAKE_259B, skey_s1))
        bad_raw = bytearray(raw_pkt)
        bad_raw[-1] ^= 0xFF
        self.assertIsNone(decode_state4_packet(bytes(bad_raw), skey_s1))
        bad_zlib = bytearray(zlib_pkt)
        bad_zlib[-1] ^= 0xFF
        self.assertIsNone(decode_state4_packet(bytes(bad_zlib), skey_s1))

        # 2. Late room_id join + Ch 0x05 immutability + all Match/Lobby channels (0x07..0x0f) + retransmit
        room_by_ip = {'10.0.0.1': None, '10.0.0.2': 500, '10.0.0.3': 500}
        gr = GameRelayHandler(teamplay_room_lookup=room_by_ip.get, enable_tick_thread=False)
        try:
            sent = {}
            send_cb = lambda b, a: sent.setdefault(a, []).append(b)
            a1 = ('10.0.0.1', 30001)
            a2 = ('10.0.0.2', 30002)
            a3 = ('10.0.0.3', 30003)

            def hs(addr):
                gr.handle_packet(b'\x01\x02\x03\x04\x05\x06\x07', addr, send_cb)
                return decode_key_exchange_259b(sent.pop(addr)[0])

            def recv_chunks(addr, skey):
                out = []
                for pkt in sent.pop(addr, []):
                    dec = decode_state4_packet(pkt, skey)
                    self.assertIsNotNone(dec)
                    out.extend(parse_channel_chunks(parse_transport_body(dec[1])[3]))
                return out

            def send_chunk(addr, skey, pseq, chunk_bytes):
                gr.handle_packet(encode_state4_packet(encode_transport_body(pseq, chunk_bytes), skey), addr, send_cb)

            k1, k2, k3 = hs(a1), hs(a2), hs(a3)

            # Client 1 connects before room_id is known: opens Ch 0x05 -> [0x01, 0xC0 | n1]
            send_chunk(a1, k1, 0, encode_channel_chunk(0x01, 0, reliable_segments=[(0, [b'\x80\x05'])]))
            c1_chs = recv_chunks(a1, k1)
            c1_topo = [m for c in c1_chs if c['ch'] == 0x05 for _, m in c['reliable']][-1]
            n1 = c1_topo[1] & 0x1F
            self.assertEqual(list(c1_topo), [1, 0xC0 | n1])

            # Client 1 receives retransmission if Ch 0x05 is un-ACKed after RETRANSMIT_INTERVAL_SECONDS
            gr.tick(now=time.time() + gr.RETRANSMIT_INTERVAL_SECONDS + 0.05)
            retx_chs = recv_chunks(a1, k1)
            self.assertTrue(any(c['ch'] == 0x05 and c['reliable'] for c in retx_chs))

            # Client 1 ACKs Ch 0x05 (ack=1) -> no further retransmission
            send_chunk(a1, k1, 1, encode_channel_chunk(0x05, 1))
            recv_chunks(a1, k1)
            gr.tick(now=time.time() + gr.RETRANSMIT_INTERVAL_SECONDS + 0.1)
            self.assertEqual(recv_chunks(a1, k1), [])

            # Open Ch 0x05 + all data channels on a2 and a3
            all_open = [bytes([0x80, ch]) for ch in (0x05, 0x07, 0x08, 0x09, 0x0A, 0x0B, 0x0C, 0x0D, 0x0E, 0x0F)]
            send_chunk(a2, k2, 0, encode_channel_chunk(0x01, 0, reliable_segments=[(0, all_open)]))
            c2_topo = [m for c in recv_chunks(a2, k2) if c['ch'] == 0x05 for _, m in c['reliable']][-1]
            n2 = c2_topo[1] & 0x1F

            send_chunk(a3, k3, 0, encode_channel_chunk(0x01, 0, reliable_segments=[(0, all_open)]))
            c3_topo = [m for c in recv_chunks(a3, k3) if c['ch'] == 0x05 for _, m in c['reliable']][-1]
            n3 = c3_topo[1] & 0x1F
            recv_chunks(a2, k2)

            # Client 1 opens data channels and late-joins room 500 -> tick() syncs topology without mutating node_ids
            a1_data_open = [bytes([0x80, ch]) for ch in (0x07, 0x08, 0x09, 0x0A, 0x0B, 0x0C, 0x0D, 0x0E, 0x0F)]
            send_chunk(a1, k1, 2, encode_channel_chunk(0x01, 1, reliable_segments=[(1, a1_data_open)]))
            recv_chunks(a1, k1)
            room_by_ip['10.0.0.1'] = 500
            gr.tick()
            for addr, skey, self_n, others in (
                (a1, k1, n1, sorted([n2, n3])),
                (a2, k2, n2, sorted([n1, n3])),
                (a3, k3, n3, sorted([n1, n2])),
            ):
                t_items = [m for c in recv_chunks(addr, skey) if c['ch'] == 0x05 for _, m in c['reliable']]
                self.assertTrue(t_items)
                self.assertEqual(list(t_items[-1]), [1, 0xC0 | self_n] + [0x80 | o for o in others])

            # Ch 0x0e Unicast (a1 -> a2 only, NOT a3)
            u_hdr = struct.pack('!H', 0x8000 | (n2 << 9))
            send_chunk(a1, k1, 3, encode_channel_chunk(0x0E, 0, reliable_segments=[(0, [u_hdr + b'UNI'])]))
            expected_from_n1 = struct.pack('!H', 0x4000 | (n1 << 4))
            self.assertEqual([m for c in recv_chunks(a2, k2) if c['ch'] == 0x0E for _, m in c['reliable']], [expected_from_n1 + b'UNI'])
            self.assertEqual(recv_chunks(a3, k3), [])
            recv_chunks(a1, k1)

            # Ch 0x07, 0x08, 0x0a, 0x0c, 0x0f Broadcast with 2B src header (NO self-echo)
            for ch in (0x07, 0x08, 0x0A, 0x0C, 0x0F):
                pay = f'BC_{ch:02x}'.encode('ascii')
                send_chunk(a1, k1, 10 + ch, encode_channel_chunk(ch, 0, reliable_segments=[(0, [pay])]))
                a1_bcast_chs = [c for c in recv_chunks(a1, k1) if c['ch'] == ch]
                self.assertTrue(a1_bcast_chs)
                self.assertEqual([m for c in a1_bcast_chs for _, m in c['reliable']], [])
                for peer_addr, peer_key in ((a2, k2), (a3, k3)):
                    got = [m for c in recv_chunks(peer_addr, peer_key) if c['ch'] == ch for _, m in c['reliable']]
                    self.assertEqual(got, [expected_from_n1 + pay])

            # Ch 0x09 Match 60Hz commands: prepend 1B (src_node_id << 3) header (NO 2B header)
            # and forward to ALL room peers INCLUDING sender
            cmd_body = b'CMD60HZ'
            expected_ch9 = bytes([(n1 & 0x1F) << 3]) + cmd_body
            send_chunk(a1, k1, 30, encode_channel_chunk(0x09, 0, reliable_segments=[(0, [cmd_body])]))
            a1_ch9_rel = [c for c in recv_chunks(a1, k1) if c['ch'] == 0x09]
            self.assertTrue(a1_ch9_rel)
            self.assertEqual(a1_ch9_rel[0]['ack_seq'], 1)
            self.assertEqual([m for c in a1_ch9_rel for _, m in c['reliable']], [expected_ch9])
            for peer_addr, peer_key in ((a2, k2), (a3, k3)):
                got = [m for c in recv_chunks(peer_addr, peer_key) if c['ch'] == 0x09 for _, m in c['reliable']]
                self.assertEqual(got, [expected_ch9])

            send_chunk(a1, k1, 31, encode_channel_chunk(0x09, 0, unrel0=[cmd_body]))
            for peer_addr, peer_key in ((a1, k1), (a2, k2), (a3, k3)):
                got = [m for c in recv_chunks(peer_addr, peer_key) if c['ch'] == 0x09 for m in c['unrel0']]
                self.assertEqual(got, [expected_ch9])

            send_chunk(a1, k1, 32, encode_channel_chunk(0x09, 0, unrel1=[cmd_body]))
            for peer_addr, peer_key in ((a1, k1), (a2, k2), (a3, k3)):
                got = [m for c in recv_chunks(peer_addr, peer_key) if c['ch'] == 0x09 for m in c['unrel1']]
                self.assertEqual(got, [expected_ch9])

            # Ch 0x0b & Ch 0x0d Sink-only: ACK returned to sender, ZERO packets forwarded to peers
            for ch in (0x0B, 0x0D):
                send_chunk(a1, k1, 40 + ch, encode_channel_chunk(ch, 0, reliable_segments=[(0, [b'\x01\x02\x03'])]))
                ack_chs = [c for c in recv_chunks(a1, k1) if c['ch'] == ch]
                self.assertEqual(len(ack_chs), 1)
                self.assertEqual(ack_chs[0]['ack_seq'], 1)
                self.assertEqual(recv_chunks(a2, k2), [])
                self.assertEqual(recv_chunks(a3, k3), [])

            # Match 2 CLOSE + re-OPEN on Ch 0x0a resets rx_next_seq/tx_next_seq to 0
            send_chunk(a1, k1, 60, encode_channel_chunk(0x0A, 0, reliable_segments=[(1, [b'M1_SECOND'])]))
            recv_chunks(a1, k1)
            recv_chunks(a2, k2)
            recv_chunks(a3, k3)

            send_chunk(a1, k1, 61, encode_channel_chunk(0x01, 1 + len(a1_data_open), reliable_segments=[(1 + len(a1_data_open), [b'\x40\x0a'])]))
            send_chunk(a2, k2, 61, encode_channel_chunk(0x01, len(all_open), reliable_segments=[(len(all_open), [b'\x40\x0a'])]))
            recv_chunks(a1, k1)
            recv_chunks(a2, k2)
            self.assertNotIn(0x0A, gr._sessions[a1].channels)
            self.assertNotIn(0x0A, gr._sessions[a2].channels)

            send_chunk(a1, k1, 62, encode_channel_chunk(0x01, 2 + len(a1_data_open), reliable_segments=[(2 + len(a1_data_open), [b'\x80\x0a'])]))
            send_chunk(a2, k2, 62, encode_channel_chunk(0x01, 1 + len(all_open), reliable_segments=[(1 + len(all_open), [b'\x80\x0a'])]))
            recv_chunks(a1, k1)
            recv_chunks(a2, k2)
            self.assertEqual(gr._sessions[a1].channels[0x0A].rx_next_seq, 0)
            self.assertEqual(gr._sessions[a2].channels[0x0A].tx_next_seq, 0)

            send_chunk(a1, k1, 63, encode_channel_chunk(0x0A, 0, reliable_segments=[(0, [b'M2_SEQ0'])]))
            a1_m2_ack = [c for c in recv_chunks(a1, k1) if c['ch'] == 0x0A]
            self.assertTrue(a1_m2_ack)
            self.assertEqual(a1_m2_ack[0]['ack_seq'], 1)
            a2_m2_rel = [seg for c in recv_chunks(a2, k2) if c['ch'] == 0x0A for seg in c['reliable']]
            self.assertEqual(a2_m2_rel, [(0, expected_from_n1 + b'M2_SEQ0')])
            recv_chunks(a3, k3)
        finally:
            gr.stop()

    def test_27_teamplay_channel_race_reconnect_and_ghost_room_fixes(self):
        import tempfile
        from core.ncl_rpc_handlers import PES2018NCLDispatcher
        from core.server import PES2018ServerState

        # 1. GameRelay: pending_before_open buffer + reconnect node_id rotation + dynamic room leave/rejoin
        room_by_ip = {'10.1.0.1': 700, '10.1.0.2': 700}
        gr = GameRelayHandler(teamplay_room_lookup=room_by_ip.get, enable_tick_thread=False)
        try:
            sent = {}
            send_cb = lambda b, a: sent.setdefault(a, []).append(b)
            a1 = ('10.1.0.1', 40001)
            a2 = ('10.1.0.2', 40002)

            def hs(addr, probe=b'\x11\x22\x33\x44\x55\x66\x77'):
                gr.handle_packet(probe, addr, send_cb)
                return decode_key_exchange_259b(sent.pop(addr)[0])

            def recv_chunks(addr, skey):
                out = []
                for pkt in sent.pop(addr, []):
                    dec = decode_state4_packet(pkt, skey)
                    self.assertIsNotNone(dec)
                    out.extend(parse_channel_chunks(parse_transport_body(dec[1])[3]))
                return out

            def send_chunk(addr, skey, pseq, chunk_bytes):
                gr.handle_packet(encode_state4_packet(encode_transport_body(pseq, chunk_bytes), skey), addr, send_cb)

            k1 = hs(a1)
            k2 = hs(a2)

            # a1 opens 0x05, 0x0e, 0x0f; a2 opens ONLY 0x05 (has NOT opened 0x0e/0x0f yet)
            send_chunk(a1, k1, 0, encode_channel_chunk(0x01, 0, reliable_segments=[(0, [b'\x80\x05', b'\x80\x0e', b'\x80\x0f'])]))
            n1 = [m for c in recv_chunks(a1, k1) if c['ch'] == 0x05 for _, m in c['reliable']][-1][1] & 0x1F
            send_chunk(a2, k2, 0, encode_channel_chunk(0x01, 0, reliable_segments=[(0, [b'\x80\x05'])]))
            n2 = [m for c in recv_chunks(a2, k2) if c['ch'] == 0x05 for _, m in c['reliable']][-1][1] & 0x1F
            recv_chunks(a1, k1)  # drain Ch 0x05 update

            # a1 sends reliable Ch 0x0e unicast & Ch 0x0f broadcast BEFORE a2 opens 0x0e/0x0f
            u_hdr = struct.pack('!H', 0x8000 | (n2 << 9))
            send_chunk(a1, k1, 1, encode_channel_chunk(0x0E, 0, reliable_segments=[(0, [u_hdr + b'EARLY_E'])]))
            send_chunk(a1, k1, 2, encode_channel_chunk(0x0F, 0, reliable_segments=[(0, [b'EARLY_F'])]))
            recv_chunks(a1, k1)
            # Not delivered yet while channels are closed
            self.assertEqual(recv_chunks(a2, k2), [])

            # Once a2 opens 0x0e and 0x0f, buffered reliable items flush immediately with 2B src header
            send_chunk(a2, k2, 1, encode_channel_chunk(0x01, 1, reliable_segments=[(1, [b'\x80\x0e', b'\x80\x0f'])]))
            flushed = recv_chunks(a2, k2)
            expected_src = struct.pack('!H', 0x4000 | (n1 << 4))
            self.assertEqual(
                [m for c in flushed if c['ch'] == 0x0E for _, m in c['reliable']],
                [expected_src + b'EARLY_E'],
            )
            self.assertEqual(
                [m for c in flushed if c['ch'] == 0x0F for _, m in c['reliable']],
                [expected_src + b'EARLY_F'],
            )

            # Reconnect rotates node_id so peers get a fresh Ch 0x05 topology update
            k1_new = hs(a1, probe=b'\xaa\xbb\xcc\xdd\xee\xff\x01')
            send_chunk(a1, k1_new, 0, encode_channel_chunk(0x01, 0, reliable_segments=[(0, [b'\x80\x05'])]))
            n1_new = [m for c in recv_chunks(a1, k1_new) if c['ch'] == 0x05 for _, m in c['reliable']][-1][1] & 0x1F
            self.assertNotEqual(n1_new, n1)
            a2_retopo = [m for c in recv_chunks(a2, k2) if c['ch'] == 0x05 for _, m in c['reliable']]
            self.assertTrue(a2_retopo)
            self.assertEqual(list(a2_retopo[-1]), [1, 0xC0 | n2, 0x80 | n1_new])

            # Dynamic room_id leave/rejoin refreshes Ch 0x05 via tick()
            room_by_ip['10.1.0.1'] = None
            gr.tick()
            a1_left = [m for c in recv_chunks(a1, k1_new) if c['ch'] == 0x05 for _, m in c['reliable']]
            a2_left = [m for c in recv_chunks(a2, k2) if c['ch'] == 0x05 for _, m in c['reliable']]
            self.assertEqual(list(a1_left[-1]), [1, 0xC0 | n1_new])
            self.assertEqual(list(a2_left[-1]), [1, 0xC0 | n2])

            room_by_ip['10.1.0.1'] = 700
            gr.tick()
            a1_rejoin = [m for c in recv_chunks(a1, k1_new) if c['ch'] == 0x05 for _, m in c['reliable']]
            a2_rejoin = [m for c in recv_chunks(a2, k2) if c['ch'] == 0x05 for _, m in c['reliable']]
            self.assertEqual(list(a1_rejoin[-1]), [1, 0xC0 | n1_new, 0x80 | n2])
            self.assertEqual(list(a2_rejoin[-1]), [1, 0xC0 | n2, 0x80 | n1_new])
        finally:
            gr.stop()

        # 2. NCL RPC: deferred Team Play entry push, CMD_SET_GAMERELAY_ERROR reset, ghost room rejection & DEL push
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            state = PES2018ServerState(
                db_path=os.path.join(tmpdir, 'pes_tp27.db'),
                log_dir=tmpdir,
                local_ip='192.168.1.10',
            )
            disp = PES2018NCLDispatcher(
                lan_ip='192.168.1.10', gate_port=12000, http_port=80,
                lobbies=state.lobbies, matches=state.matches,
                profiles=state.profiles, subscriptions=state.subscriptions,
            )
            p1_ip = '192.168.1.71'
            p2_ip = '192.168.1.68'
            disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 1, 'name': 'host71', 'npid': {'opt': b'h71id\x00'}}, client_ip=p1_ip)
            disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 2, 'name': 'join68', 'npid': {'opt': b'j68id\x00'}}, client_ip=p2_ip)
            disp.handle_rpc({'msgid': 'CMD_JOIN_ONLINE_MODE', 'rqid': 3, 'online_mode': 'MULTI'}, client_ip=p1_ip)
            disp.handle_rpc({'msgid': 'CMD_JOIN_ONLINE_MODE', 'rqid': 4, 'online_mode': 'MULTI'}, client_ip=p2_ip)
            disp.handle_rpc({'msgid': 'CMD_REQWATCHL_ROOMLIST', 'rqid': 109}, client_ip=p1_ip)
            disp.handle_rpc({'msgid': 'CMD_REQWATCHL_ROOMLIST', 'rqid': 104}, client_ip=p2_ip)

            rid = disp.handle_rpc({
                'msgid': 'CMD_CREATEJOIN_ROOM', 'rqid': 112, 'name': 'Room TP27',
                'match_type': 'MULTI', 'max_players': 22,
            }, client_ip=p1_ip)['room_id']
            disp.pop_pending_pushes(p1_ip)
            disp.pop_pending_pushes(p2_ip)

            # Joiner joins Team Play room -> host gets ROOMPLAYERLIST ADD, NOT CMD_WATCH_ENTRY_GAME yet
            r_join = disp.handle_rpc({'msgid': 'CMD_JOIN_ROOM_NTL', 'rqid': 107, 'room_id': rid}, client_ip=p2_ip)
            self.assertEqual(r_join['result'], 'NOERR')
            p1_join_pushes = [m['msgid'] for m in disp.pop_pending_pushes(p1_ip)]
            self.assertIn('CMD_REQWATCHL_ROOMPLAYERLIST_NTL', p1_join_pushes)
            self.assertNotIn('CMD_WATCH_ENTRY_GAME', p1_join_pushes)
            disp.pop_pending_pushes(p2_ip)

            # Once joiner calls CMD_REQWATCHL_ROOMPLAYERLIST_NTL, host receives deferred CMD_WATCH_ENTRY_GAME (0; none entered yet)
            disp.handle_rpc({'msgid': 'CMD_REQWATCHL_ROOMPLAYERLIST_NTL', 'rqid': 109, 'room_id': rid}, client_ip=p2_ip)
            p1_after_rpl = disp.pop_pending_pushes(p1_ip)
            eg_pushes = [m for m in p1_after_rpl if m.get('msgid') == 'CMD_WATCH_ENTRY_GAME']
            self.assertTrue(eg_pushes)
            self.assertEqual(eg_pushes[-1]['entry_count'], 0)
            self.assertEqual(eg_pushes[-1]['entrygame'], [])

            # CMD_SET_GAMERELAY_ERROR resets stuck SETENV room back to WAITING
            disp.handle_rpc({'msgid': 'CMD_SET_GAMEMEMBER', 'rqid': 124}, client_ip=p1_ip)
            self.assertEqual(disp.rooms[rid]['status'], 'SETENV')
            disp.pop_pending_pushes(p1_ip)
            disp.pop_pending_pushes(p2_ip)
            r_gr_err = disp.handle_rpc({'msgid': 'CMD_SET_GAMERELAY_ERROR', 'rqid': 125}, client_ip=p2_ip)
            self.assertEqual(r_gr_err['result'], 'NOERR')
            self.assertEqual(disp.rooms[rid]['status'], 'WAITING')
            self.assertTrue(any(m.get('msgid') == 'CMD_WATCH_ROOMSTATE' and m.get('state') == 'WAITING' for m in disp.pop_pending_pushes(p1_ip)))

            # First leaver restores watching_roomlist; last leaver deletes room and pushes DEL to BOTH
            disp.pop_pending_pushes(p1_ip)
            disp.pop_pending_pushes(p2_ip)
            disp.handle_rpc({'msgid': 'CMD_LEAVE_ROOM', 'rqid': 119, 'error_code': 'GNCX370'}, client_ip=p2_ip)
            self.assertTrue(disp.pid_info[disp.ip_to_pid[p2_ip]]['watching_roomlist'])
            disp.handle_rpc({'msgid': 'CMD_LEAVE_ROOM', 'rqid': 136, 'error_code': 'GNCX370'}, client_ip=p1_ip)
            self.assertNotIn(rid, disp.rooms)
            for ip in (p1_ip, p2_ip):
                del_pushes = [
                    m for m in disp.pop_pending_pushes(ip)
                    if m.get('msgid') == 'CMD_REQWATCHL_ROOMLIST' and m.get('list_type') == 'DEL'
                ]
                self.assertTrue(del_pushes, f'Expected DEL roomlist push for {ip}')
                self.assertEqual(del_pushes[-1]['list_data'][0]['room_id'], rid)

            # Re-joining deleted room returns ERR_ROOMNOTFOUND, keeps room_id=0, and pushes DEL
            r_ghost = disp.handle_rpc({'msgid': 'CMD_JOIN_ROOM_NTL', 'rqid': 140, 'room_id': rid}, client_ip=p2_ip)
            self.assertEqual(r_ghost['result'], 'ERR_ROOMNOTFOUND')
            self.assertEqual(disp.pid_info[disp.ip_to_pid[p2_ip]]['room_id'], 0)
            ghost_pushes = disp.pop_pending_pushes(p2_ip)
            self.assertTrue(any(
                m.get('msgid') == 'CMD_REQWATCHL_ROOMLIST'
                and m.get('list_type') == 'DEL'
                and m['list_data'][0]['room_id'] == rid
                for m in ghost_pushes
            ))

    def test_28_gamerelay_diagnostics_and_leave_room_update(self):
        import tempfile
        from core.ncl_rpc_handlers import PES2018NCLDispatcher
        from core.server import PES2018ServerState
        from network.gamerelay_server import parse_channel_chunks_ex

        # 1. parse_channel_chunks_ex reports exact consumed byte count
        valid_chunk = encode_channel_chunk(0x0F, 3, reliable_segments=[(0, [b'AB', b'CD'])])
        chunks, consumed = parse_channel_chunks_ex(valid_chunk)
        self.assertEqual(len(chunks), 1)
        self.assertEqual(consumed, len(valid_chunk))

        trailing_buf = valid_chunk + b'\x12\x34\x56\x78\x9a\xbc'  # mismatching channel nibbles (1 != 3)
        chunks_bad, consumed_bad = parse_channel_chunks_ex(trailing_buf)
        self.assertEqual(len(chunks_bad), 1)
        self.assertEqual(consumed_bad, len(valid_chunk))
        self.assertLess(consumed_bad, len(trailing_buf))

        # 2. GameRelayHandler rate-limited diagnostic logging for previously silent paths
        room_by_ip = {'10.2.0.1': 800}
        gr = GameRelayHandler(teamplay_room_lookup=room_by_ip.get, enable_tick_thread=False)
        try:
            sent = {}
            send_cb = lambda b, a: sent.setdefault(a, []).append(b)
            a1 = ('10.2.0.1', 41001)
            gr.handle_packet(b'\x01\x02\x03\x04\x05\x06\x07', a1, send_cb)
            k1 = decode_key_exchange_259b(sent.pop(a1)[0])

            def send_chunk(pseq, chunk_bytes):
                gr.handle_packet(encode_state4_packet(encode_transport_body(pseq, chunk_bytes), k1), a1, send_cb)

            with self.assertLogs(level='INFO') as cm:
                # Corrupt State 4 packet -> Decode FAIL
                gr.handle_packet(b'\xde\xad\xbe\xef\x00\x01', a1, send_cb)

                # Unexpected Ch 0x00 payload -> LinkUp ch=0x00
                send_chunk(0, encode_channel_chunk(0x00, 0, reliable_segments=[(0, [b'\x80'])]))
                send_chunk(1, encode_channel_chunk(0x00, 0, reliable_segments=[(1, [b'\x55\x66'])]))

                # Duplicate reliable seq on Ch 0x00 (seq=0 < rx_next=2) -> Dup reliable
                send_chunk(2, encode_channel_chunk(0x00, 0, reliable_segments=[(0, [b'\x80'])]))

                # Ch 0x0e without dst bit (0x0000) -> Unicast ch=0x0e no-dst
                send_chunk(3, encode_channel_chunk(0x0E, 0, reliable_segments=[(0, [b'\x00\x00HI'])]))

                # Ch 0x0e with unmatched dst_node_id=9 -> Unmatched unicast ch=0x0e
                bad_dst = struct.pack('!H', 0x8000 | (9 << 9))
                send_chunk(4, encode_channel_chunk(0x0E, 0, reliable_segments=[(1, [bad_dst + b'HI'])]))

                # Ch 0x0f broadcast when alone in room -> Unmatched bcast ch=0x0f
                send_chunk(5, encode_channel_chunk(0x0F, 0, reliable_segments=[(0, [b'ALONE'])]))

            joined = '\n'.join(cm.output)
            self.assertIn('Decode FAIL', joined)
            self.assertIn('LinkUp ch=0x00', joined)
            self.assertIn('Dup reliable', joined)
            self.assertIn('no-dst', joined)
            self.assertIn('Unmatched unicast ch=0x0e', joined)
            self.assertIn('Unmatched bcast ch=0x0f', joined)
        finally:
            gr.stop()

        # 3. CMD_LEAVE_ROOM on a 2-player Team Play room pushes UPDATE to leaving joiner and keeps host owner
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            state = PES2018ServerState(
                db_path=os.path.join(tmpdir, 'pes_tp28.db'),
                log_dir=tmpdir,
                local_ip='192.168.1.10',
            )
            disp = PES2018NCLDispatcher(
                lan_ip='192.168.1.10', gate_port=12000, http_port=80,
                lobbies=state.lobbies, matches=state.matches,
                profiles=state.profiles, subscriptions=state.subscriptions,
            )
            p1_ip = '192.168.1.71'
            p2_ip = '192.168.1.68'
            disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 1, 'name': 'host71', 'npid': {'opt': b'h71id\x00'}}, client_ip=p1_ip)
            disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 2, 'name': 'join68', 'npid': {'opt': b'j68id\x00'}}, client_ip=p2_ip)
            p1_pid = disp.ip_to_pid[p1_ip]
            disp.handle_rpc({'msgid': 'CMD_JOIN_ONLINE_MODE', 'rqid': 3, 'online_mode': 'MULTI'}, client_ip=p1_ip)
            disp.handle_rpc({'msgid': 'CMD_JOIN_ONLINE_MODE', 'rqid': 4, 'online_mode': 'MULTI'}, client_ip=p2_ip)
            disp.handle_rpc({'msgid': 'CMD_REQWATCHL_ROOMLIST', 'rqid': 109}, client_ip=p1_ip)
            disp.handle_rpc({'msgid': 'CMD_REQWATCHL_ROOMLIST', 'rqid': 104}, client_ip=p2_ip)

            rid = disp.handle_rpc({
                'msgid': 'CMD_CREATEJOIN_ROOM', 'rqid': 112, 'name': 'Room TP28',
                'match_type': 'MULTI', 'max_players': 22,
            }, client_ip=p1_ip)['room_id']
            disp.handle_rpc({'msgid': 'CMD_JOIN_ROOM_NTL', 'rqid': 107, 'room_id': rid}, client_ip=p2_ip)
            disp.pop_pending_pushes(p1_ip)
            disp.pop_pending_pushes(p2_ip)

            disp.handle_rpc({'msgid': 'CMD_LEAVE_ROOM', 'rqid': 120, 'error_code': 'GNCX370'}, client_ip=p2_ip)
            self.assertEqual(disp.rooms[rid]['owner_pid'], p1_pid)
            p2_pushes = disp.pop_pending_pushes(p2_ip)
            upd_pushes = [
                m for m in p2_pushes
                if m.get('msgid') == 'CMD_REQWATCHL_ROOMLIST' and m.get('list_type') == 'UPDATE'
            ]
            self.assertTrue(upd_pushes, 'Expected UPDATE roomlist push for leaving joiner')
            room_data = upd_pushes[-1]['list_data'][0]
            self.assertEqual(room_data['room_id'], rid)
            self.assertEqual(room_data['room_user_count'], 1)
            self.assertEqual(room_data['gamer'][0]['pid'], p1_pid)
            self.assertEqual(room_data['gamer'][0]['is_room_owner'], 'YES')

    def test_29_gamerelay_channel_ack_priming_and_keepalive_pong(self):
        from network.gamerelay_server import parse_channel_chunks_ex

        room_by_ip = {'10.3.0.1': 900}
        gr = GameRelayHandler(teamplay_room_lookup=room_by_ip.get, enable_tick_thread=False)
        try:
            sent = {}
            send_cb = lambda b, a: sent.setdefault(a, []).append(b)
            addr = ('10.3.0.1', 42001)
            gr.handle_packet(b'\x01\x02\x03\x04\x05\x06\x07', addr, send_cb)
            key = decode_key_exchange_259b(sent.pop(addr)[0])

            def send_c2s(pseq, chunk_bytes):
                gr.handle_packet(
                    encode_state4_packet(encode_transport_body(pseq, chunk_bytes), key),
                    addr,
                    send_cb,
                )

            def drain_s2c_chunks():
                out = []
                for pkt in sent.pop(addr, []):
                    dec = decode_state4_packet(pkt, key)
                    self.assertIsNotNone(dec)
                    tp = parse_transport_body(dec[1])
                    self.assertIsNotNone(tp)
                    chunks, consumed = parse_channel_chunks_ex(tp[3])
                    self.assertEqual(consumed, len(tp[3]))
                    out.extend(chunks)
                return out

            # LinkUp SYN -> 0x90, then OPEN 0x05, 0x0e, 0x0f
            send_c2s(0, encode_channel_chunk(0x00, 0, reliable_segments=[(0, [b'\x80'])]))
            drain_s2c_chunks()
            send_c2s(1, encode_channel_chunk(0x01, 0, reliable_segments=[(0, [b'\x80\x05'])]))
            send_c2s(2, encode_channel_chunk(0x01, 1, reliable_segments=[(1, [b'\x80\x0e', b'\x80\x0f'])]))
            drain_s2c_chunks()

            # 1. First empty C->S chunks on opened 0x0e and 0x0f must emit S->C ACK-only priming headers
            # (unlocking ProtocolChannel+0x220 = 1 per 0x017d5d24..0x017d5d3c)
            send_c2s(3, encode_channel_chunk(0x0E, 0) + encode_channel_chunk(0x0F, 0))
            priming = drain_s2c_chunks()
            primed_chs = {c['ch']: c for c in priming}
            self.assertIn(0x0E, primed_chs)
            self.assertIn(0x0F, primed_chs)
            self.assertEqual(primed_chs[0x0E]['ack_seq'], 0)
            self.assertEqual(primed_chs[0x0E]['reliable'], [])
            self.assertEqual(primed_chs[0x0F]['ack_seq'], 0)
            self.assertEqual(primed_chs[0x0F]['reliable'], [])
            # Verify raw wire bytes match e0e000000000 / f0f000000000
            self.assertEqual(encode_channel_chunk(0x0E, 0).hex(), 'e0e000000000')
            self.assertEqual(encode_channel_chunk(0x0F, 0).hex(), 'f0f000000000')

            # 2. Immediate second empty C->S chunk (< 0.5s) must NOT spam ACK-only packets
            send_c2s(4, encode_channel_chunk(0x0E, 0) + encode_channel_chunk(0x0F, 0))
            self.assertEqual(drain_s2c_chunks(), [])

            # 3. After >= 0.5s idle, ACK-only heartbeat refreshes once
            sess = gr._sessions[addr]
            sess.channels[0x0E].last_s2c_chunk_at -= 0.6
            sess.channels[0x0F].last_s2c_chunk_at -= 0.6
            send_c2s(5, encode_channel_chunk(0x0E, 0) + encode_channel_chunk(0x0F, 0))
            refreshed = {c['ch'] for c in drain_s2c_chunks()}
            self.assertEqual(refreshed, {0x0E, 0x0F})

            # 4. Ch 0x00 KeepAlive Ping (0x08) must receive reliable KeepAlive Pong (0x04)
            send_c2s(6, encode_channel_chunk(0x00, 1, reliable_segments=[(1, [b'\x08'])]))
            ka_chunks = drain_s2c_chunks()
            ch0_rel = [item for c in ka_chunks if c['ch'] == 0x00 for _, item in c['reliable']]
            self.assertIn(b'\x04', ch0_rel)
        finally:
            gr.stop()

    def test_30_gamerelay_ch09_self_echo_and_diag_cap(self):
        from network.gamerelay_server import CH09_DIAG_LOG_LIMIT_PER_SESSION, parse_channel_chunks_ex

        room_by_ip = {'10.4.0.1': 1001, '10.4.0.2': 1001, '10.4.0.3': 2002}
        gr = GameRelayHandler(teamplay_room_lookup=room_by_ip.get, enable_tick_thread=False)
        try:
            sent = {}
            send_cb = lambda b, a: sent.setdefault(a, []).append(b)
            a1 = ('10.4.0.1', 43001)
            a2 = ('10.4.0.2', 43002)
            a3 = ('10.4.0.3', 43003)

            def hs(addr):
                gr.handle_packet(b'\x01\x02\x03\x04\x05\x06\x07', addr, send_cb)
                return decode_key_exchange_259b(sent.pop(addr)[0])

            def send_c2s(addr, key, pseq, chunk_bytes):
                gr.handle_packet(
                    encode_state4_packet(encode_transport_body(pseq, chunk_bytes), key),
                    addr,
                    send_cb,
                )

            def drain_s2c(addr, key):
                out = []
                for pkt in sent.pop(addr, []):
                    dec = decode_state4_packet(pkt, key)
                    self.assertIsNotNone(dec)
                    tp = parse_transport_body(dec[1])
                    self.assertIsNotNone(tp)
                    chunks, consumed = parse_channel_chunks_ex(tp[3])
                    self.assertEqual(consumed, len(tp[3]))
                    out.extend(chunks)
                return out

            k1, k2, k3 = hs(a1), hs(a2), hs(a3)
            open_ch9 = encode_channel_chunk(0x01, 0, reliable_segments=[(0, [b'\x80\x05', b'\x80\x09'])])
            for addr, key in ((a1, k1), (a2, k2), (a3, k3)):
                send_c2s(addr, key, 0, open_ch9)
                drain_s2c(addr, key)
            # Drain topology updates
            for addr, key in ((a1, k1), (a2, k2), (a3, k3)):
                drain_s2c(addr, key)

            n1 = gr._sessions[a1].node_id
            # 1-byte raw command 0xFB (Sender_Send251 at 0x01904b28) without 1B header
            raw_fb = b'\xfb'
            expected = bytes([(n1 & 0x1F) << 3]) + raw_fb
            self.assertEqual(len(expected), 2)

            # 1. reliable, unrel0, and unrel1 echo back with 1B (src_node_id << 3) header
            # to BOTH sender and same-room peer, never other room
            send_c2s(a1, k1, 1, encode_channel_chunk(0x09, 0, reliable_segments=[(0, [raw_fb])]))
            for addr, key in ((a1, k1), (a2, k2)):
                got = [m for c in drain_s2c(addr, key) if c['ch'] == 0x09 for _, m in c['reliable']]
                self.assertEqual(got, [expected])
            self.assertEqual(drain_s2c(a3, k3), [])

            send_c2s(a1, k1, 2, encode_channel_chunk(0x09, 0, unrel0=[raw_fb]))
            for addr, key in ((a1, k1), (a2, k2)):
                got = [m for c in drain_s2c(addr, key) if c['ch'] == 0x09 for m in c['unrel0']]
                self.assertEqual(got, [expected])
            self.assertEqual(drain_s2c(a3, k3), [])

            send_c2s(a1, k1, 3, encode_channel_chunk(0x09, 0, unrel1=[raw_fb]))
            for addr, key in ((a1, k1), (a2, k2)):
                got = [m for c in drain_s2c(addr, key) if c['ch'] == 0x09 for m in c['unrel1']]
                self.assertEqual(got, [expected])
            self.assertEqual(drain_s2c(a3, k3), [])

            # 2. INFO logging for Ch 0x09 is capped at CH09_DIAG_LOG_LIMIT_PER_SESSION
            gr._sessions[a1].ch09_diag_logs = 0
            with self.assertLogs(level='INFO') as cm:
                for i in range(CH09_DIAG_LOG_LIMIT_PER_SESSION + 4):
                    send_c2s(a1, k1, 10 + i, encode_channel_chunk(0x09, 0, unrel0=[raw_fb]))
                    drain_s2c(a1, k1)
                    drain_s2c(a2, k2)
            ch9_info_lines = [ln for ln in cm.output if 'Relay ch=0x09' in ln]
            self.assertEqual(len(ch9_info_lines), CH09_DIAG_LOG_LIMIT_PER_SESSION)
        finally:
            gr.stop()

    def test_31_matchmaking_cancel_and_online_competition_flow(self):
        """Verify universal matchmaking cancel push, silent COMPLG abort/end watches, and Qualifying Round data."""
        from core.gate_server import PES2018GateServer
        from core.server import PES2018ServerState

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            state = PES2018ServerState(
                db_path=os.path.join(tmpdir, 'pes_comp31.db'),
                log_dir=tmpdir,
            )
            gate = PES2018GateServer(port=0, log_dir=tmpdir, state=state)
            disp = gate.dispatcher
            p1_ip, p2_ip = '192.168.1.91', '192.168.1.92'
            disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 1, 'name': 'comp_p1'}, client_ip=p1_ip)
            disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 2, 'name': 'comp_p2'}, client_ip=p2_ip)

            # 1. Universal matchmaking cancel pushes CMD_WATCH_MATCHING(CANCEL) so PS3 exits search UI
            disp.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 10, 'matching_type': 'OC_QUICK'}, client_ip=p1_ip)
            r_w = disp.handle_rpc({'msgid': 'CMD_WATCH_MATCHING', 'rqid': 11}, client_ip=p1_ip)
            self.assertEqual(r_w['matching_state'], 'SEARCHING')
            r_cancel = disp.handle_rpc({'msgid': 'CMD_CANCEL_MATCHING', 'rqid': 12}, client_ip=p1_ip)
            self.assertEqual(r_cancel['result'], 'NOERR')
            pushes = disp.pop_all_pending_pushes().get(p1_ip, [])
            self.assertTrue(any(p.get('msgid') == 'CMD_WATCH_MATCHING' and p.get('matching_state') == 'CANCEL' and p.get('rqid') == 11 for p in pushes))
            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_WATCH_MATCHING', 'rqid': 13}, client_ip=p1_ip)['matching_state'], 'CANCEL')

            # 2. Online Competition info, join, team selection, and Qualifying Round Data
            r_info = disp.handle_rpc({'msgid': 'CMD_GET_COMPLG_INFO', 'rqid': 20, 'compe_id': 1}, client_ip=p1_ip)
            self.assertEqual(r_info['compe_data']['gametime'], ['MIDDLE'])
            self.assertEqual(r_info['compe_data']['condition'], 'CONDITION_NORMAL')
            self.assertEqual(r_info['compe_data']['usable_ball_pre_list'], [19])

            disp.handle_rpc({'msgid': 'CMD_JOIN_COMPLG', 'rqid': 21, 'compe_id': 1}, client_ip=p1_ip)
            disp.handle_rpc({'msgid': 'CMD_SET_COMPLG_TEAM', 'rqid': 22, 'team_id': 109, 'team_name': 'REAL MADRID'}, client_ip=p1_ip)
            disp.handle_rpc({'msgid': 'CMD_JOIN_COMPLG', 'rqid': 23, 'compe_id': 1}, client_ip=p2_ip)
            disp.handle_rpc({'msgid': 'CMD_SET_COMPLG_TEAM', 'rqid': 24, 'team_id': 173, 'team_name': 'MANCHESTER CITY'}, client_ip=p2_ip)

            r_pre0 = disp.handle_rpc({'msgid': 'CMD_GET_COMPLG_PRE_RESULTS', 'rqid': 25, 'compe_id': 1}, client_ip=p1_ip)
            self.assertEqual(r_pre0['rank_count'], 2)
            self.assertEqual(r_pre0['rank_num'], 2)

            # 3. Push-only abort/end watches MUST NOT send an immediate NOERR reply
            for wcmd in ('CMD_WATCH_COMPLG_ABORT', 'CMD_WATCH_COMPLG_END', 'CMD_WATCH_COMPLG_END_MATCH', 'CMD_WATCH_SERVERMATCHEND'):
                resp_map, wire = gate._build_rpc_response_with_map({'msgpack': {'msgid': wcmd, 'rqid': 30}, 'seq': 1}, client_ip=p1_ip)
                self.assertTrue(resp_map.get('_no_reply'))
                self.assertEqual(wire, b'')
            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_WATCH_COMPLG_END_PRE', 'rqid': 31}, client_ip=p1_ip)['is_pre_end'], 'NO')
            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_WATCH_COMPLG_MATCH_START', 'rqid': 32}, client_ip=p1_ip)['is_match_start'], 'YES')

            # 4. Pair both players in COMPE, verify shared match_id, record match result, verify Qualifying Round updates
            disp.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 40, 'matching_type': 'COMPE'}, client_ip=p1_ip)
            disp.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 41, 'matching_type': 'COMPE'}, client_ip=p2_ip)
            disp.pop_all_pending_pushes()
            mid1 = disp.handle_rpc({'msgid': 'CMD_GET_MATCHID', 'rqid': 42}, client_ip=p1_ip)['match_id']
            mid2 = disp.handle_rpc({'msgid': 'CMD_GET_MATCHID', 'rqid': 43}, client_ip=p2_ip)['match_id']
            self.assertEqual(mid1, mid2)

            disp.handle_rpc({'msgid': 'CMD_SEND_GAME_RESULT', 'rqid': 44, 'home_score': 2, 'away_score': 1}, client_ip=p1_ip)
            disp.handle_rpc({'msgid': 'CMD_SEND_GAME_RESULT', 'rqid': 45, 'home_score': 2, 'away_score': 1}, client_ip=p2_ip)
            self.assertEqual(disp.quickmatch_pairs, {})

            r_pre1 = disp.handle_rpc({'msgid': 'CMD_GET_COMPLG_PRE_RESULTS', 'rqid': 46, 'compe_id': 1}, client_ip=p1_ip)
            self.assertEqual(r_pre1['rank_list'][0]['name'], 'comp_p1')
            self.assertEqual(r_pre1['rank_list'][0]['point'], 3)
            self.assertEqual(r_pre1['rank_list'][0]['scorediff'], 1)
            self.assertEqual(r_pre1['rank_list'][1]['name'], 'comp_p2')
            self.assertEqual(r_pre1['rank_list'][1]['lose_count'], 1)

            r_my = disp.handle_rpc({'msgid': 'CMD_GET_COMPLG_MYRESULTS', 'rqid': 47, 'compe_id': 1}, client_ip=p1_ip)
            self.assertEqual(r_my['my_rank'], 1)
            self.assertEqual(r_my['match_result_num'], 1)
            r_tr = disp.handle_rpc({'msgid': 'CMD_GET_COMPLG_TEAMRANKING', 'rqid': 48, 'compe_id': 1}, client_ip=p1_ip)
            self.assertEqual(r_tr['rank_list_num'], 2)
            r_ml = disp.handle_rpc({'msgid': 'CMD_REQWATCHL_COMPLG_MATCHLIST', 'rqid': 49, 'compe_id': 1}, client_ip=p1_ip)
            self.assertEqual(r_ml['list_num'], 1)

    def test_31_online_divisions_full_season_ranking_addpoint_and_analyze(self):
        import json
        import tempfile
        from config.config import NCL_CONFIG
        from core.ncl_rpc_handlers import PES2018NCLDispatcher
        from core.server import PES2018ServerState
        from game.division_manager import OnlineDivisionManager
        from network.ncl_codec import NCLCodec

        codec = NCLCodec(
            blowfish_key=bytes.fromhex(NCL_CONFIG['blowfish_key_hex']),
            endian=NCL_CONFIG['blowfish_endian'],
            md5_mode=NCL_CONFIG['md5_mode'],
        )
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            db_path = os.path.join(td, 'od_full.db')
            state = PES2018ServerState(db_path=db_path, log_dir=td, local_ip='192.168.1.10')
            disp = PES2018NCLDispatcher(
                lan_ip='192.168.1.10', gate_port=12000, http_port=80,
                lobbies=state.lobbies, matches=state.matches,
                profiles=state.profiles, subscriptions=state.subscriptions,
                divisions=state.divisions,
            )
            p1_ip, p2_ip = '192.168.1.51', '192.168.1.52'
            disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 1, 'name': 'div_host', 'npid': {'opt': b'h51id\x00\x00\x00'}}, client_ip=p1_ip)
            disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 2, 'name': 'div_away', 'npid': {'opt': b'a52id\x00\x00\x00'}}, client_ip=p2_ip)
            p1_pid = disp.ip_to_pid[p1_ip]
            p2_pid = disp.ip_to_pid[p2_ip]

            # 1. Fresh player starts at D12 with 10 remaining matches and NO fake is_season_end
            dinfo0 = disp.handle_rpc({'msgid': 'CMD_GET_DIVISION_INFO', 'rqid': 3}, client_ip=p1_ip)
            self.assertNotIn('is_season_end', dinfo0)
            self.assertEqual(dinfo0['division_info']['division'], 'D12')
            self.assertEqual(dinfo0['division_info']['other_match_num'], 10)
            self.assertEqual(dinfo0['division_info']['match_record']['rating'], 400)
            wire_div = codec.encode_rpc_frame(dinfo0, seq=1)
            self.assertTrue(codec.decode_frame(wire_div)['md5_valid'])

            # 2. CMD_GET_GAME_TEAM_LIST returns division points and encodes cleanly
            tlist = disp.handle_rpc({'msgid': 'CMD_GET_GAME_TEAM_LIST', 'rqid': 4, 'team_class': ''}, client_ip=p1_ip)
            self.assertGreaterEqual(tlist['team_list_num'], 400)
            self.assertLessEqual(tlist['team_list_num'], 800)
            self.assertEqual(tlist['team_list_num'], len(tlist['team_list']))
            tids_in_list = {int(t['team_id']) for t in tlist['team_list']}
            for expected_tid in (109, 108, 7, 50, 1013, 2689, 2690, 1921, 4910):
                self.assertIn(expected_tid, tids_in_list)
            for cls_name in ('A', 'B', 'C', 'D', 'E'):
                cls_res = disp.handle_rpc(
                    {'msgid': 'CMD_GET_GAME_TEAM_LIST', 'rqid': 4, 'team_class': cls_name},
                    client_ip=p1_ip,
                )
                self.assertGreater(cls_res['team_list_num'], 0)
            from network.ncl_codec import NCLCompoundAssembler
            tlist_frames = codec.decode_stream_frames(codec.encode_rpc_frame(tlist, seq=1))
            self.assertGreaterEqual(len(tlist_frames), 1)
            self.assertTrue(all(f['md5_valid'] for f in tlist_frames))
            asm_tlist = NCLCompoundAssembler()
            rebuilt_tlist = None
            for tf in tlist_frames:
                res_tf = asm_tlist.feed(tf)
                if res_tf is not None:
                    rebuilt_tlist = res_tf
            self.assertIsNotNone(rebuilt_tlist)
            self.assertEqual(rebuilt_tlist['team_list_num'], tlist['team_list_num'])

            # 3. Profile update persists to CMD_GET_PLAYERINFO
            disp.handle_rpc({
                'msgid': 'CMD_SET_PLAYERPROFILE', 'rqid': 5,
                'favoriteTeam': 'Real Madrid', 'favoritePlayer': 'Ronaldo', 'intro': 'GG',
            }, client_ip=p1_ip)
            pinfo = disp.handle_rpc({'msgid': 'CMD_GET_PLAYERINFO', 'rqid': 6, 'pid': p1_pid}, client_ip=p1_ip)
            self.assertEqual(pinfo['favoriteTeam'], 'Real Madrid')
            self.assertEqual(pinfo['rankmatch_stats']['division'], 'D12')

            # 4. OC_RANK match flow -> both PS3s send CMD_SEND_GAME_RESULT (idempotent)
            disp.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 10, 'matching_type': 'OC_RANK', 'base_team_id': 109}, client_ip=p1_ip)
            disp.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 11, 'matching_type': 'OC_RANK', 'base_team_id': 108}, client_ip=p2_ip)
            p1_wm = [p for p in disp.pop_pending_pushes(p1_ip) if p['msgid'] == 'CMD_WATCH_MATCHING']
            self.assertTrue(p1_wm)
            self.assertEqual(p1_wm[-1]['member'][0]['division'], 'D12')
            disp.pop_pending_pushes(p2_ip)

            disp.handle_rpc({'msgid': 'CMD_WATCH_GAMEADDPOINT', 'rqid': 20}, client_ip=p1_ip)
            disp.handle_rpc({
                'msgid': 'CMD_SEND_GAME_RESULT', 'rqid': 21,
                'home_score': 2, 'away_score': 0, 'home_team_id': 109, 'away_team_id': 108,
                'gameend_reason': 'NORMAL_END',
            }, client_ip=p1_ip)
            disp.handle_rpc({
                'msgid': 'CMD_SEND_GAME_RESULT', 'rqid': 22,
                'home_score': 2, 'away_score': 0, 'home_team_id': 109, 'away_team_id': 108,
                'gameend_reason': 'NORMAL_END',
            }, client_ip=p2_ip)

            # 5. CMD_REQ_GAMEADDPOINT pushes CMD_WATCH_GAMEADDPOINT with exact /EBOOT.ELF schema
            disp.handle_rpc({'msgid': 'CMD_REQ_GAMEADDPOINT', 'rqid': 23}, client_ip=p1_ip)
            ap_pushes = [p for p in disp.pop_pending_pushes(p1_ip) if p['msgid'] == 'CMD_WATCH_GAMEADDPOINT']
            self.assertEqual(len(ap_pushes), 1)
            ap = ap_pushes[0]
            self.assertEqual(ap['player_count'], 2)
            self.assertEqual(ap['winner_side'], 'HOME')
            self.assertEqual(ap['gameend_reason'], 'NORMAL_END')
            self.assertGreater(ap['player_list'][0]['rating'], ap['player_list'][0]['oldrating'])
            self.assertEqual(ap['player_list'][0]['contWin_num'], 1)
            self.assertTrue(codec.decode_frame(codec.encode_rpc_frame(ap, seq=2))['md5_valid'])

            # 6. CMD_GET_DIVISION_INFO reflects exactly 1 match (idempotent, not 2!)
            dinfo1 = disp.handle_rpc({'msgid': 'CMD_GET_DIVISION_INFO', 'rqid': 24}, client_ip=p1_ip)
            self.assertEqual(dinfo1['division_info']['other_match_num'], 9)
            self.assertEqual(dinfo1['division_info']['match_record']['win_count'], 1)
            self.assertEqual(len(dinfo1['division_info']['match_history_list']), 1)
            hist0 = dinfo1['division_info']['match_history_list'][0]
            self.assertEqual(hist0['win_lose'], 'WIN')
            self.assertEqual(hist0['division_point'], 300)
            self.assertEqual(hist0['home_score'], 2)
            self.assertEqual(hist0['away_score'], 0)

            # 7. CMD_GET_GAMERESULTS & CMD_GET_DIVISION_POINT_INFO
            gres = disp.handle_rpc({'msgid': 'CMD_GET_GAMERESULTS', 'rqid': 25, 'game_res_type': 'RANKMATCH'}, client_ip=p1_ip)
            self.assertEqual(gres['rlist_num'], 1)
            self.assertEqual(gres['rlist'][0]['match_category'], 'RANKMATCH')
            self.assertEqual(gres['rlist'][0]['score']['score_1st'], [2, 0])
            self.assertTrue(codec.decode_frame(codec.encode_rpc_frame(gres, seq=3))['md5_valid'])

            ptinfo = disp.handle_rpc({'msgid': 'CMD_GET_DIVISION_POINT_INFO', 'rqid': 26}, client_ip=p1_ip)
            self.assertEqual(len(ptinfo['division_list']), 12)
            d12_entry = [d for d in ptinfo['division_list'] if d['division_type'] == 'D12'][0]
            self.assertEqual(d12_entry['point'], 300)
            self.assertEqual(d12_entry['rank'], 1)
            self.assertTrue(codec.decode_frame(codec.encode_rpc_frame(ptinfo, seq=4))['md5_valid'])

            # 8. HTTP WebAPI JSON Rankings (must serialize cleanly via json.dumps with npid.opt as list[int])
            for rk_cmd, extra in (
                ('CMD_GET_DIVISION_RANKING', {'division': 'D12', 'start_index': 1}),
                ('CMD_GET_DIVISION_RANKING_BYID_CLIENT', {'division': 'D12', 'pid': p1_pid}),
                ('CMD_GET_RANKING', {'sort': 'RATING', 'order': 'DESC', 'start_index': 1}),
                ('CMD_GET_RANKING_BYID_CLIENT', {'sort': 'RATING', 'order': 'DESC', 'pid': p1_pid}),
            ):
                rk = disp.handle_rpc({'msgid': rk_cmd, 'rqid': 30, **extra}, client_ip=p1_ip)
                self.assertEqual(rk['result'], 'NOERR')
                self.assertEqual(rk['total_rank_num'], 2)
                self.assertEqual(rk['rank_list'][0]['user']['pid'], p1_pid)
                self.assertIsInstance(rk['rank_list'][0]['user']['npid']['opt'], list)
                encoded_json = json.dumps(rk)
                self.assertIn('div_host', encoded_json)

            # 9. CMD_SEND_MATCH_ANALYZE -> CMD_GET_MATCH_ANALYZE
            disp.handle_rpc({
                'msgid': 'CMD_SEND_MATCH_ANALYZE', 'rqid': 35,
                'analyze_data_type': 'ONLINE_DIVISIONS',
                'analyze_data': {'game_res': 'WIN', 'posession': 58, 'pass_count': 120, 'shoot_count': 11},
            }, client_ip=p1_ip)
            an = disp.handle_rpc({
                'msgid': 'CMD_GET_MATCH_ANALYZE', 'rqid': 36,
                'target_pid': p1_pid, 'analyze_data_type': 'ONLINE_DIVISIONS',
            }, client_ip=p2_ip)
            self.assertEqual(an['analyze_data_size'], 1)
            self.assertEqual(an['analyze_data_list'][0]['posession'], 58)
            self.assertEqual(an['analyze_data_list'][0]['shoot_count'], 11)

            # 10. CMD_SET_MATCHREJECTPID / CMD_GET_MATCHREJECTLIST prevents pairing in OC_RANK
            disp.handle_rpc({'msgid': 'CMD_SET_MATCHREJECTPID', 'rqid': 40, 'reject_pid': p2_pid, 'is_reject': 'YES'}, client_ip=p1_ip)
            rlist = disp.handle_rpc({'msgid': 'CMD_GET_MATCHREJECTLIST', 'rqid': 41}, client_ip=p1_ip)
            self.assertEqual(rlist['reject_list_num'], 1)
            self.assertEqual(rlist['reject_list'][0]['pid'], p2_pid)

            disp.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 42, 'matching_type': 'OC_RANK'}, client_ip=p1_ip)
            disp.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 43, 'matching_type': 'OC_RANK'}, client_ip=p2_ip)
            self.assertNotIn(p1_pid, disp.quickmatch_pairs)
            self.assertNotIn(p2_pid, disp.quickmatch_pairs)
            disp.handle_rpc({'msgid': 'CMD_CANCEL_MATCHING', 'rqid': 431}, client_ip=p1_ip)
            disp.handle_rpc({'msgid': 'CMD_CANCEL_MATCHING', 'rqid': 432}, client_ip=p2_ip)
            disp.pop_pending_pushes(p1_ip)
            disp.pop_pending_pushes(p2_ip)

            # Unblock and confirm pairing resumes
            disp.handle_rpc({'msgid': 'CMD_SET_MATCHREJECTPID', 'rqid': 44, 'reject_pid': p2_pid, 'is_reject': 'NO'}, client_ip=p1_ip)
            disp.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 45, 'matching_type': 'OC_RANK'}, client_ip=p1_ip)
            disp.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 46, 'matching_type': 'OC_RANK'}, client_ip=p2_ip)
            self.assertIn(p1_pid, disp.quickmatch_pairs)
            self.assertIn(p2_pid, disp.quickmatch_pairs)

            # 11. Complete 9 more wins -> 10 matches done -> CMD_FINISH_SEASON promotes D12 -> D10 (double promo)
            for idx in range(2, 11):
                disp.divisions.record_match_result(
                    pid=p1_pid, player_name='div_host', match_id=5000 + idx,
                    opponent_pid=p2_pid, opponent_name='div_away',
                    my_side='HOME', home_score=1, away_score=0,
                    my_team_id=109, enemy_team_id=108, opponent_rating=400,
                )
            dinfo_end = disp.handle_rpc({'msgid': 'CMD_GET_DIVISION_INFO', 'rqid': 50}, client_ip=p1_ip)
            self.assertEqual(dinfo_end['division_info']['other_match_num'], 0)
            fin = disp.handle_rpc({'msgid': 'CMD_FINISH_SEASON', 'rqid': 51}, client_ip=p1_ip)
            self.assertEqual(fin['result'], 'NOERR')
            self.assertEqual(set(fin.keys()), {'msgid', 'rqid', 'client', 'result'})

            # Reload from fresh OnlineDivisionManager to verify SQLite persistence
            reloaded = OnlineDivisionManager(db_path=db_path)
            after = reloaded.get_division_info(p1_pid, 'div_host')
            self.assertEqual(after['division'], 'D10')
            self.assertEqual(after['other_match_num'], 10)
            self.assertEqual(after['match_history_list'], [])

    def test_32_complg_member_blob_roundtrip_and_entry_abort_guard(self):
        """Verify PS3 MessagePack v4 RAW member blobs roundtrip byte-for-byte without U+FFFD corruption."""
        from config.config import NCL_CONFIG
        from core.gate_server import PES2018GateServer
        from core.server import PES2018ServerState
        from network.ncl_codec import (
            NCL_MAX_FRAME_PAYLOAD_LEN,
            NCLCodec,
            NCLCompoundAssembler,
            msgpack_decode_one,
            msgpack_encode_ncl_rpc,
        )

        codec = NCLCodec(
            blowfish_key=bytes.fromhex(NCL_CONFIG['blowfish_key_hex']),
            endian=NCL_CONFIG['blowfish_endian'],
            md5_mode=NCL_CONFIG['md5_mode'],
        )
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            state = PES2018ServerState(
                db_path=os.path.join(tmpdir, 'pes_comp32.db'),
                log_dir=tmpdir,
            )
            gate = PES2018GateServer(port=0, log_dir=tmpdir, state=state)
            disp = gate.dispatcher
            p1_ip, p2_ip = '192.168.1.130', '192.168.1.17'

            # 1. Raw binary MessagePack v4 npid and host_addr blobs parse cleanly without U+FFFD
            raw_npid_blob = msgpack_encode_ncl_rpc({
                'handler': {'data': 'gaming442_', 'term': 0, 'dummy': [0, 0, 0]},
                'opt': b'a0idps3\x00',
                'reserved': [1, 0, 0, 0, 0, 0, 0, 0],
            })
            raw_addr_blob = msgpack_encode_ncl_rpc({
                'address_family': 1,
                'sa_data': 'FgIAAMCoAYIAAAAAAAA=',
            })
            disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 1, 'name': 'gaming442_', 'npid': raw_npid_blob}, client_ip=p1_ip)
            disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 2, 'name': 'Abidin_gaming', 'npid': {'opt': b'a7idps3\x00'}}, client_ip=p2_ip)
            disp.handle_rpc({'msgid': 'CMD_SEND_IPANDPORT_NTL', 'rqid': 3, 'host_addr': raw_addr_blob}, client_ip=p1_ip)
            p1_pid = disp.ip_to_pid[p1_ip]
            self.assertEqual(disp.pid_info[p1_pid]['npid']['opt'], b'a0idps3\x00')
            self.assertEqual(disp.pid_info[p1_pid]['host_addr']['sa_data'], 'FgIAAMCoAYIAAAAAAAA=')

            # 2. CMD_JOIN_COMPLG returns is_select_team=NO before team selection
            j0 = disp.handle_rpc({'msgid': 'CMD_JOIN_COMPLG', 'rqid': 10, 'compe_id': 1}, client_ip=p1_ip)
            self.assertEqual(j0['is_select_team'], 'NO')
            disp.handle_rpc({'msgid': 'CMD_JOIN_COMPLG', 'rqid': 11, 'compe_id': 1}, client_ip=p2_ip)

            # 3. Encode 23 Konami-schema member dicts (with nested injury_data) over NCL wire -> decode -> store -> reply
            expected_members = []
            for idx in range(23):
                expected_members.append({
                    'injury_data': {
                        'part': 0,
                        'symptom': 0,
                        'level': 0,
                        'level_no_self_conscious': 0,
                        'mcount_left': 0,
                    },
                    'injury_all': 0,
                    'injury_one': 0,
                    'uniform_number': idx + 1,
                    'now_yellow_card_count': 0,
                    'now_red_card_count': 0,
                    'gameplayer_id': 4500 + idx,
                    'goal': 0,
                    'assist': 0,
                    'total_yellow_card': 0,
                    'total_red_card': 0,
                    'tiredness': 0,
                })
            set_req = {
                'msgid': 'CMD_SET_COMPLG_TEAM',
                'rqid': 12,
                'team_id': 108,
                'team_name': 'FC BARCELONA',
                'member_num': len(expected_members),
                'member': expected_members,
            }
            req_frames = codec.encode_rpc_frames(set_req, seq=12)
            assembler = NCLCompoundAssembler()
            decoded_req = None
            for frm in req_frames:
                dec = codec.decode_frame(frm)
                self.assertTrue(dec['md5_valid'])
                self.assertLessEqual(dec['payload_len'], NCL_MAX_FRAME_PAYLOAD_LEN)
                if isinstance(dec.get('compound'), dict):
                    res = assembler.feed(dec)
                    if res is not None:
                        decoded_req = res
                else:
                    decoded_req = dec['msgpack']
            self.assertIsInstance(decoded_req, dict)
            self.assertEqual(len(decoded_req['member']), 23)
            self.assertIsInstance(decoded_req['member'][0], bytes)

            disp.handle_rpc(decoded_req, client_ip=p1_ip)

            # 4. CMD_JOIN_COMPLG now returns is_select_team=YES
            j1 = disp.handle_rpc({'msgid': 'CMD_JOIN_COMPLG', 'rqid': 13, 'compe_id': 1}, client_ip=p1_ip)
            self.assertEqual(j1['is_select_team'], 'YES')

            # 5. CMD_GET_COMPLG_TEAM_DATA wire reply fits <=1040B per frame and unpacks to exact 23 members
            get_rep = disp.handle_rpc({'msgid': 'CMD_GET_COMPLG_TEAM_DATA', 'rqid': 14, 'pid': p1_pid}, client_ip=p2_ip)
            self.assertEqual(get_rep['member_num'], 23)
            rep_frames = codec.encode_rpc_frames(get_rep, seq=14)
            rep_asm = NCLCompoundAssembler()
            decoded_rep = None
            for frm in rep_frames:
                dec = codec.decode_frame(frm)
                self.assertTrue(dec['md5_valid'])
                self.assertLessEqual(dec['payload_len'], NCL_MAX_FRAME_PAYLOAD_LEN)
                if isinstance(dec.get('compound'), dict):
                    res = rep_asm.feed(dec)
                    if res is not None:
                        decoded_rep = res
                else:
                    decoded_rep = dec['msgpack']
            self.assertIsInstance(decoded_rep, dict)
            self.assertEqual(decoded_rep['member_num'], 23)
            for idx, raw_member in enumerate(decoded_rep['member']):
                self.assertIsInstance(raw_member, bytes)
                m_obj, consumed = msgpack_decode_one(raw_member, 0)
                self.assertEqual(consumed, len(raw_member))
                self.assertEqual(m_obj['gameplayer_id'], 4500 + idx)
                self.assertEqual(m_obj['uniform_number'], idx + 1)
                self.assertIsInstance(m_obj['injury_data'], bytes)
                inj_obj, inj_consumed = msgpack_decode_one(m_obj['injury_data'], 0)
                self.assertEqual(inj_consumed, len(m_obj['injury_data']))
                self.assertEqual(inj_obj['level'], 0)
                self.assertEqual(inj_obj['mcount_left'], 0)

            # 6. Pre-kickoff ENTRY abort (JCND186 / INJURY) must NOT record a fake 0-0 draw
            disp.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 20, 'matching_type': 'COMPE'}, client_ip=p1_ip)
            disp.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 21, 'matching_type': 'COMPE'}, client_ip=p2_ip)
            disp.pop_all_pending_pushes()
            disp.handle_rpc({
                'msgid': 'CMD_SEND_GAME_RESULT',
                'rqid': 22,
                'gameend_reason': 'NotImplement',
                'error_code': 'JCND186',
                'game_phase': 'ENTRY',
                'abnormalend_reason': 'INJURY',
                'home_score': 0,
                'away_score': 0,
            }, client_ip=p2_ip)
            my_res = disp.handle_rpc({'msgid': 'CMD_GET_COMPLG_MYRESULTS', 'rqid': 23, 'compe_id': 1}, client_ip=p1_ip)
            self.assertEqual(my_res['match_result_num'], 0)
            pre_res = disp.handle_rpc({'msgid': 'CMD_GET_COMPLG_PRE_RESULTS', 'rqid': 24, 'compe_id': 1}, client_ip=p1_ip)
            self.assertEqual(pre_res['rank_list'][0]['draw_count'], 0)
            self.assertEqual(pre_res['rank_list'][0]['point'], 0)

    def test_33_online_competition_schema_persistence_and_filters(self):
        """Verify Fase 1 /EBOOT.ELF schema fixes and Fase 2 SQLite persistence across restart."""
        from config.config import NCL_CONFIG
        from core.gate_server import PES2018GateServer
        from core.server import PES2018ServerState
        from network.ncl_codec import NCLCodec, msgpack_encode_ncl_rpc

        codec = NCLCodec(
            blowfish_key=bytes.fromhex(NCL_CONFIG['blowfish_key_hex']),
            endian=NCL_CONFIG['blowfish_endian'],
            md5_mode=NCL_CONFIG['md5_mode'],
        )
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            db_path = os.path.join(tmpdir, 'pes_comp33.db')
            state = PES2018ServerState(db_path=db_path, log_dir=tmpdir)
            gate = PES2018GateServer(port=0, log_dir=tmpdir, state=state)
            disp = gate.dispatcher
            p1_ip, p2_ip = '192.168.1.201', '192.168.1.202'
            disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 1, 'name': 'c33_home'}, client_ip=p1_ip)
            disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 2, 'name': 'c33_away'}, client_ip=p2_ip)
            p1_pid = disp.ip_to_pid[p1_ip]
            p2_pid = disp.ip_to_pid[p2_ip]

            # 1. CMD_GET_COMPLG_LIST filters (NOW_PLAY/ENTRY_OK vs PLAN vs compe_kind) and includes `condition` STR
            l_now = disp.handle_rpc({'msgid': 'CMD_GET_COMPLG_LIST', 'rqid': 10, 'compe_list_kind': 'NOW_PLAY', 'compe_kind': 'KONAMI_CHAMPIONSHIP'}, client_ip=p1_ip)
            self.assertEqual(l_now['compe_num'], 2)
            for item in l_now['compe_list']:
                self.assertEqual(item['condition'], 'CONDITION_NORMAL')
            l_ok = disp.handle_rpc({'msgid': 'CMD_GET_COMPLG_LIST', 'rqid': 11, 'compe_list_kind': 'ENTRY_OK', 'compe_kind': 'KONAMI_CHAMPIONSHIP'}, client_ip=p1_ip)
            self.assertEqual(l_ok['compe_num'], 2)
            l_plan = disp.handle_rpc({'msgid': 'CMD_GET_COMPLG_LIST', 'rqid': 12, 'compe_list_kind': 'PLAN', 'compe_kind': 'KONAMI_CHAMPIONSHIP'}, client_ip=p1_ip)
            self.assertEqual(l_plan['compe_num'], 0)
            l_other = disp.handle_rpc({'msgid': 'CMD_GET_COMPLG_LIST', 'rqid': 13, 'compe_list_kind': 'NOW_PLAY', 'compe_kind': 'MyClub_Open'}, client_ip=p1_ip)
            self.assertEqual(l_other['compe_num'], 0)

            # 2. CMD_GET_COMPLG_INFO returns gametime as list[str] and condition as str
            r_info = disp.handle_rpc({'msgid': 'CMD_GET_COMPLG_INFO', 'rqid': 14, 'compe_id': 1}, client_ip=p1_ip)
            self.assertEqual(r_info['compe_data']['gametime'], ['MIDDLE'])
            self.assertEqual(r_info['compe_data']['condition'], 'CONDITION_NORMAL')
            self.assertTrue(codec.decode_frame(codec.encode_rpc_frames(r_info, seq=1)[0])['md5_valid'])

            # 3. Join & is_myclub isolation on CMD_GET_COMPLG_MYENTRY_COMPEID
            j0 = disp.handle_rpc({'msgid': 'CMD_JOIN_COMPLG', 'rqid': 15, 'compe_id': 1}, client_ip=p1_ip)
            self.assertEqual(j0['is_select_team'], 'NO')
            disp.handle_rpc({'msgid': 'CMD_JOIN_COMPLG', 'rqid': 16, 'compe_id': 1}, client_ip=p2_ip)
            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_GET_COMPLG_MYENTRY_COMPEID', 'rqid': 17, 'is_myclub': 'NO'}, client_ip=p1_ip)['compe_id'], 1)
            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_GET_COMPLG_MYENTRY_COMPEID', 'rqid': 18, 'is_myclub': 'YES'}, client_ip=p1_ip)['compe_id'], 0)

            # 4. Save 23 raw binary MessagePack v4 member blobs
            raw_members = [
                msgpack_encode_ncl_rpc({
                    'injury_data': msgpack_encode_ncl_rpc({'part': 0, 'symptom': 0, 'level': 0, 'mcount_left': 0}),
                    'gameplayer_id': 9000 + i,
                    'uniform_number': i + 1,
                })
                for i in range(23)
            ]
            disp.handle_rpc({'msgid': 'CMD_SET_COMPLG_TEAM', 'rqid': 19, 'team_id': 109, 'team_name': 'REAL MADRID', 'member': raw_members}, client_ip=p1_ip)
            disp.handle_rpc({'msgid': 'CMD_SET_COMPLG_TEAM', 'rqid': 20, 'team_id': 108, 'team_name': 'FC BARCELONA', 'member': []}, client_ip=p2_ip)

            # 5. Match result -> verify nested score map & team_id/team_name on MYRESULTS & MATCHLIST
            disp.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 21, 'matching_type': 'COMPE'}, client_ip=p1_ip)
            disp.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 22, 'matching_type': 'COMPE'}, client_ip=p2_ip)
            disp.pop_all_pending_pushes()
            mid = disp.handle_rpc({'msgid': 'CMD_GET_MATCHID', 'rqid': 23}, client_ip=p1_ip)['match_id']
            disp.handle_rpc({'msgid': 'CMD_SEND_GAME_RESULT', 'rqid': 24, 'home_score': 3, 'away_score': 1}, client_ip=p1_ip)
            disp.handle_rpc({'msgid': 'CMD_SEND_GAME_RESULT', 'rqid': 25, 'home_score': 3, 'away_score': 1}, client_ip=p2_ip)

            for check_rpc in (
                {'msgid': 'CMD_GET_COMPLG_MYRESULTS', 'rqid': 26, 'compe_id': 1},
                {'msgid': 'CMD_REQWATCHL_COMPLG_MATCHLIST', 'rqid': 27, 'compe_id': 1},
            ):
                resp = disp.handle_rpc(check_rpc, client_ip=p1_ip)
                lst = resp['match_result_list'] if check_rpc['msgid'] == 'CMD_GET_COMPLG_MYRESULTS' else resp['list_data']
                self.assertEqual(len(lst), 1)
                m0 = lst[0]
                self.assertEqual(m0['home']['team_id'], 109)
                self.assertEqual(m0['home']['team_name'], 'REAL MADRID')
                self.assertIsInstance(m0['home']['score'], dict)
                self.assertEqual(m0['home']['score']['score_1st'], 3)
                self.assertEqual(m0['away']['team_id'], 108)
                self.assertEqual(m0['away']['score']['score_1st'], 1)
                self.assertTrue(codec.decode_frame(codec.encode_rpc_frames(resp, seq=2)[0])['md5_valid'])

            # 6. start_rank, time_limit, separated PLAYOFF_RESULTS / TOURNAMENT / PLAYOFF_MATCH_NTL, COMMENDATION_DATA
            r_pre = disp.handle_rpc({'msgid': 'CMD_GET_COMPLG_PRE_RESULTS', 'rqid': 30, 'compe_id': 1, 'start_rank': 1}, client_ip=p1_ip)
            self.assertEqual(r_pre['start_rank'], 1)
            r_goal = disp.handle_rpc({'msgid': 'CMD_GET_COMPLG_GOALRANKING', 'rqid': 31, 'compe_id': 1, 'start_rank': 5}, client_ip=p1_ip)
            self.assertEqual(r_goal['start_rank'], 5)
            r_ast = disp.handle_rpc({'msgid': 'CMD_GET_COMPLG_ASSISTRANKING', 'rqid': 32, 'compe_id': 1, 'start_rank': 3}, client_ip=p1_ip)
            self.assertEqual(r_ast['start_rank'], 3)

            r_ms = disp.handle_rpc({'msgid': 'CMD_WATCH_COMPLG_MATCH_START', 'rqid': 33}, client_ip=p1_ip)
            self.assertEqual(r_ms['is_match_start'], 'YES')
            self.assertEqual(r_ms['time_limit'], 60)

            r_po = disp.handle_rpc({'msgid': 'CMD_GET_COMPLG_PLAYOFF_RESULTS', 'rqid': 34, 'compe_id': 1}, client_ip=p2_ip)
            self.assertIn('banner_file_name', r_po)
            self.assertEqual(r_po['my_pre_rank'], 2)
            for rk in ('game_result_1', 'game_result_2', 'game_result_3', 'game_result_4'):
                self.assertEqual(r_po[rk], [])
            self.assertNotIn('match_count', r_po)

            r_tn = disp.handle_rpc({'msgid': 'CMD_GET_COMPLG_TOURNAMENT', 'rqid': 35, 'compe_id': 1}, client_ip=p1_ip)
            self.assertEqual(r_tn['match_count'], 'NONE')
            self.assertIsInstance(r_tn['match_count'], str)
            for rk in ('game_result_1', 'game_result_2', 'game_result_3', 'game_result_4'):
                self.assertEqual(r_tn[rk], [])
            self.assertNotIn('compe_name', r_tn)

            r_ntl = disp.handle_rpc({'msgid': 'CMD_GET_COMPLG_PLAYOFF_MATCH_NTL', 'rqid': 36, 'compe_id': 1}, client_ip=p1_ip)
            self.assertEqual(r_ntl['match_count'], 'NONE')
            self.assertIsInstance(r_ntl['match_count'], str)

            r_comm = disp.handle_rpc({'msgid': 'CMD_GET_COMPLG_COMMENDATION_DATA', 'rqid': 37, 'compe_id': 1}, client_ip=p1_ip)
            self.assertEqual(r_comm['result'], 'NOERR')
            self.assertEqual(r_comm['compe_name'], 'G442 LAN Cup')
            self.assertEqual(r_comm['pid'], p1_pid)
            self.assertEqual(r_comm['team_id'], 109)
            self.assertEqual(r_comm['team_name'], 'REAL MADRID')
            self.assertTrue(codec.decode_frame(codec.encode_rpc_frames(r_comm, seq=3)[0])['md5_valid'])

            # 7. Simulate full server restart on the SAME SQLite db_path
            state2 = PES2018ServerState(db_path=db_path, log_dir=tmpdir)
            gate2 = PES2018GateServer(port=0, log_dir=tmpdir, state=state2)
            disp2 = gate2.dispatcher
            disp2.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 1, 'name': 'c33_home'}, client_ip=p1_ip)
            self.assertEqual(disp2.ip_to_pid[p1_ip], p1_pid)

            self.assertEqual(disp2.handle_rpc({'msgid': 'CMD_GET_COMPLG_MYENTRY_COMPEID', 'rqid': 40}, client_ip=p1_ip)['compe_id'], 1)
            j_after = disp2.handle_rpc({'msgid': 'CMD_JOIN_COMPLG', 'rqid': 41, 'compe_id': 1}, client_ip=p1_ip)
            self.assertEqual(j_after['is_select_team'], 'YES')

            td_after = disp2.handle_rpc({'msgid': 'CMD_GET_COMPLG_TEAM_DATA', 'rqid': 42, 'pid': p1_pid}, client_ip=p1_ip)
            self.assertEqual(td_after['member_num'], 23)
            self.assertEqual(td_after['member'], raw_members)

            # Duplicate match_id remains idempotent after restart
            inserted_dup = disp2.competitions.record_match_result(
                compe_id=1, match_id=mid,
                home_pid=p1_pid, home_name='c33_home', home_team_id=109, home_team_name='REAL MADRID', home_rating=400,
                away_pid=p2_pid, away_name='c33_away', away_team_id=108, away_team_name='FC BARCELONA', away_rating=400,
                home_score=3, away_score=1,
            )
            self.assertFalse(inserted_dup)

            pre_after = disp2.handle_rpc({'msgid': 'CMD_GET_COMPLG_PRE_RESULTS', 'rqid': 43, 'compe_id': 1}, client_ip=p1_ip)
            self.assertEqual(pre_after['rank_count'], 2)
            self.assertEqual(pre_after['rank_list'][0]['point'], 3)
            my_after = disp2.handle_rpc({'msgid': 'CMD_GET_COMPLG_MYRESULTS', 'rqid': 44, 'compe_id': 1}, client_ip=p1_ip)
            self.assertEqual(my_after['match_result_num'], 1)

    def test_34_online_competition_events_addpoint_and_playoff_knockout(self):
        """Verify Fase 3 (CMD_ADD_SCORE/FOUL, GOAL/ASSIST ranking, GAMEADDPOINT) and Fase 4 (Playoff Knockout)."""
        from config.config import NCL_CONFIG
        from core.gate_server import PES2018GateServer
        from core.server import PES2018ServerState
        from game.competition_manager import OnlineCompetitionManager
        from network.ncl_codec import NCLCodec, msgpack_decode_one, msgpack_encode_ncl_rpc

        codec = NCLCodec(
            blowfish_key=bytes.fromhex(NCL_CONFIG['blowfish_key_hex']),
            endian=NCL_CONFIG['blowfish_endian'],
            md5_mode=NCL_CONFIG['md5_mode'],
        )
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            db_path = os.path.join(tmpdir, 'pes_comp34.db')
            state = PES2018ServerState(db_path=db_path, log_dir=tmpdir)
            gate = PES2018GateServer(port=0, log_dir=tmpdir, state=state)
            disp = gate.dispatcher

            ips = [f'192.168.1.{210 + i}' for i in range(5)]
            names = [f'po_p{i + 1}' for i in range(5)]
            pids = []
            for ip, nm in zip(ips, names):
                disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 1, 'name': nm}, client_ip=ip)
                pids.append(disp.ip_to_pid[ip])

            # Join compe_id=1 and set 23 raw binary member blobs on p1
            raw_members_p1 = [
                msgpack_encode_ncl_rpc({
                    'injury_data': msgpack_encode_ncl_rpc({'part': 0, 'symptom': 0, 'level': 0, 'mcount_left': 0}),
                    'gameplayer_id': 7000 + i,
                    'uniform_number': i + 1,
                    'goal': 0,
                    'assist': 0,
                    'now_yellow_card_count': 0,
                    'now_red_card_count': 0,
                    'total_yellow_card': 0,
                    'total_red_card': 0,
                })
                for i in range(23)
            ]
            for idx, (ip, nm) in enumerate(zip(ips, names)):
                disp.handle_rpc({'msgid': 'CMD_JOIN_COMPLG', 'rqid': 10, 'compe_id': 1}, client_ip=ip)
                disp.handle_rpc({
                    'msgid': 'CMD_SET_COMPLG_TEAM', 'rqid': 11,
                    'team_id': 100 + idx, 'team_name': f'TEAM_{idx + 1}',
                    'member': raw_members_p1 if idx == 0 else [],
                }, client_ip=ip)
                # Register silent push-only watches
                disp.handle_rpc({'msgid': 'CMD_WATCH_COMPLG_END', 'rqid': 12}, client_ip=ip)
                disp.handle_rpc({'msgid': 'CMD_WATCH_COMPLG_END_MATCH', 'rqid': 13}, client_ip=ip)

            # ---- FASE 3: Events, Squad Stats, Goal/Assist Rankings, GAMEADDPOINT ----
            disp.handle_rpc({'msgid': 'CMD_WATCH_GAMEADDPOINT', 'rqid': 19}, client_ip=ips[0])
            disp.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 20, 'matching_type': 'COMPE'}, client_ip=ips[0])
            disp.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 21, 'matching_type': 'COMPE'}, client_ip=ips[1])
            disp.pop_all_pending_pushes()

            # 2 goals by p1 (gp=7009 assisted by gp=7010) + 1 goal by p2 (gp=7008)
            for gtimer in (15, 42):
                disp.handle_rpc({
                    'msgid': 'CMD_ADD_SCORE', 'rqid': 22,
                    'goal_side': 'HOME', 'goal_player_pid': pids[0], 'goal_gameplayer_id': 7009,
                    'assist_player_pid': pids[0], 'assist_gameplayer_id': 7010, 'gtimer': gtimer,
                }, client_ip=ips[0])
            disp.handle_rpc({
                'msgid': 'CMD_ADD_SCORE', 'rqid': 23,
                'goal_side': 'AWAY', 'goal_player_pid': pids[1], 'goal_gameplayer_id': 7008, 'gtimer': 68,
            }, client_ip=ips[1])
            # Yellow card on gp=7005 + injury on gp=7004
            disp.handle_rpc({
                'msgid': 'CMD_ADD_FOUL', 'rqid': 24,
                'card_pid': pids[0], 'card_gameplayer_id': 7005, 'card_kind': 'YELLOWCARD',
                'injury_pid': pids[0], 'injury_gameplayer_id': 7004,
                'injury_data': {'part': 2, 'symptom': 1, 'level': 1, 'mcount_left': 1},
                'gtimer': 55,
            }, client_ip=ips[0])

            # Live score check
            gs = disp.handle_rpc({'msgid': 'CMD_GET_GAME_SCORE', 'rqid': 25}, client_ip=ips[0])
            self.assertEqual(gs['home_score'], 2)
            self.assertEqual(gs['away_score'], 1)

            # Finish Qualifying match 1 (p1 beats p2 2-1)
            disp.handle_rpc({'msgid': 'CMD_SEND_GAME_RESULT', 'rqid': 26, 'home_score': 2, 'away_score': 1}, client_ip=ips[0])
            disp.handle_rpc({'msgid': 'CMD_SEND_GAME_RESULT', 'rqid': 27, 'home_score': 2, 'away_score': 1}, client_ip=ips[1])

            # CMD_WATCH_GAMEADDPOINT delivers rating_compe > 0 for winner
            disp.handle_rpc({'msgid': 'CMD_REQ_GAMEADDPOINT', 'rqid': 28}, client_ip=ips[0])
            ap_pushes = [p for p in disp.pop_pending_pushes(ips[0]) if p['msgid'] == 'CMD_WATCH_GAMEADDPOINT']
            self.assertEqual(len(ap_pushes), 1)
            ap = ap_pushes[0]
            self.assertEqual(ap['winner_side'], 'HOME')
            self.assertGreater(ap['player_list'][0]['rating'], ap['player_list'][0]['oldrating'])
            self.assertGreater(ap['player_list'][0]['rating_compe'], 0)
            self.assertTrue(codec.decode_frame(codec.encode_rpc_frames(ap, seq=1)[0])['md5_valid'])

            # Goal & Assist rankings populated and wire-valid
            gr = disp.handle_rpc({'msgid': 'CMD_GET_COMPLG_GOALRANKING', 'rqid': 29, 'compe_id': 1, 'start_rank': 1}, client_ip=ips[0])
            self.assertEqual(gr['start_rank'], 1)
            self.assertGreaterEqual(gr['rank_num'], 2)
            self.assertEqual(gr['rank_list'][0]['pid'], pids[0])
            self.assertEqual(gr['rank_list'][0]['score'], 2)
            self.assertTrue(codec.decode_frame(codec.encode_rpc_frames(gr, seq=2)[0])['md5_valid'])

            ar = disp.handle_rpc({'msgid': 'CMD_GET_COMPLG_ASSISTRANKING', 'rqid': 30, 'compe_id': 1, 'start_rank': 1}, client_ip=ips[0])
            self.assertEqual(ar['rank_num'], 1)
            self.assertEqual(ar['rank_list'][0]['pid'], pids[0])
            self.assertEqual(ar['rank_list'][0]['assist'], 2)
            self.assertTrue(codec.decode_frame(codec.encode_rpc_frames(ar, seq=3)[0])['md5_valid'])

            # Squad stats updated inside raw binary member blobs without corrupting untouched entries
            td = disp.handle_rpc({'msgid': 'CMD_GET_COMPLG_TEAM_DATA', 'rqid': 31, 'pid': pids[0]}, client_ip=ips[0])
            self.assertEqual(td['member_num'], 23)
            by_gp = {}
            for raw_m in td['member']:
                self.assertIsInstance(raw_m, bytes)
                m_obj, consumed = msgpack_decode_one(raw_m, 0)
                self.assertEqual(consumed, len(raw_m))
                by_gp[m_obj['gameplayer_id']] = m_obj
            self.assertEqual(by_gp[7009]['goal'], 2)
            self.assertEqual(by_gp[7010]['assist'], 2)
            self.assertEqual(by_gp[7005]['now_yellow_card_count'], 1)
            self.assertEqual(by_gp[7005]['total_yellow_card'], 1)
            inj4, _ = msgpack_decode_one(by_gp[7004]['injury_data'], 0)
            self.assertEqual(inj4['level'], 1)
            self.assertEqual(inj4['mcount_left'], 1)
            self.assertEqual(by_gp[7000]['goal'], 0)

            # ---- FASE 4: Playoff Knockout Bracket & Push Watches ----
            # Seed clear standings: p1(9pt) > p2(6pt) > p3(3pt) > p4(1pt) > p5(0pt)
            disp.competitions.record_match_result(1, 9001, pids[0], names[0], 100, 'TEAM_1', 416, pids[2], names[2], 102, 'TEAM_3', 400, 3, 0)
            disp.competitions.record_match_result(1, 9002, pids[0], names[0], 100, 'TEAM_1', 416, pids[4], names[4], 104, 'TEAM_5', 400, 2, 0)
            disp.competitions.record_match_result(1, 9003, pids[1], names[1], 101, 'TEAM_2', 384, pids[3], names[3], 103, 'TEAM_4', 400, 2, 0)
            disp.competitions.record_match_result(1, 9004, pids[1], names[1], 101, 'TEAM_2', 384, pids[4], names[4], 104, 'TEAM_5', 400, 1, 0)
            disp.competitions.record_match_result(1, 9005, pids[2], names[2], 102, 'TEAM_3', 400, pids[4], names[4], 104, 'TEAM_5', 400, 1, 0)
            disp.competitions.record_match_result(1, 9006, pids[3], names[3], 103, 'TEAM_4', 400, pids[4], names[4], 104, 'TEAM_5', 400, 0, 0)

            disp.pop_all_pending_pushes()
            adv = disp.advance_complg_to_playoff(compe_id=1, max_qualifiers=4)
            self.assertTrue(adv['started'])
            self.assertEqual(adv['match_count'], 'BEST4')
            self.assertEqual(adv['qualified_pids'], [pids[0], pids[1], pids[2], pids[3]])

            # END_PRE is YES and p5 is disqualified
            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_WATCH_COMPLG_END_PRE', 'rqid': 40}, client_ip=ips[0])['is_pre_end'], 'YES')
            p5_pushes = disp.pop_pending_pushes(ips[4])
            self.assertTrue(any(p['msgid'] == 'CMD_WATCH_COMPLG_END' and p['is_disqualified'] == 'YES' and p['my_last_result'] == 5 for p in p5_pushes))
            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_GET_COMPLG_PLAYOFF_PLAY_OK', 'rqid': 41}, client_ip=ips[4])['result'], 'ERR_COMPE_NOT_PLAYOFF_ENTRY')
            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_GET_COMPLG_PLAYOFF_PLAY_OK', 'rqid': 42}, client_ip=ips[0])['result'], 'NOERR')

            # Tournament & PLAYOFF_MATCH_NTL show BEST4 with 2 matches
            tn_sf = disp.handle_rpc({'msgid': 'CMD_GET_COMPLG_TOURNAMENT', 'rqid': 43, 'compe_id': 1}, client_ip=ips[0])
            self.assertEqual(tn_sf['match_count'], 'BEST4')
            self.assertEqual(tn_sf['player_list_num'], 4)
            self.assertEqual(len(tn_sf['game_result_3']), 2)
            self.assertEqual(tn_sf['game_result_3'][0]['is_end'], 'NO')
            self.assertTrue(codec.decode_frame(codec.encode_rpc_frames(tn_sf, seq=4)[0])['md5_valid'])

            ntl_sf = disp.handle_rpc({'msgid': 'CMD_GET_COMPLG_PLAYOFF_MATCH_NTL', 'rqid': 44, 'compe_id': 1}, client_ip=ips[0])
            self.assertEqual(ntl_sf['match_count'], 'BEST4')
            self.assertEqual(ntl_sf['match_table_num'], 2)
            self.assertIn('host_addr', ntl_sf['match_table'][0]['home'])
            self.assertTrue(codec.decode_frame(codec.encode_rpc_frames(ntl_sf, seq=5)[0])['md5_valid'])

            # Play SF1: p1 beats p4 (2-0)
            disp.pop_all_pending_pushes()
            disp.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 50, 'matching_type': 'COMPE'}, client_ip=ips[0])
            disp.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 51, 'matching_type': 'COMPE'}, client_ip=ips[3])
            disp.handle_rpc({'msgid': 'CMD_SEND_GAME_RESULT', 'rqid': 52, 'home_score': 2, 'away_score': 0}, client_ip=ips[0])
            disp.handle_rpc({'msgid': 'CMD_SEND_GAME_RESULT', 'rqid': 53, 'home_score': 2, 'away_score': 0}, client_ip=ips[3])
            sf1_pushes = disp.pop_pending_pushes(ips[0])
            self.assertTrue(any(p['msgid'] == 'CMD_WATCH_COMPLG_END_MATCH' and p['win_pid'] == pids[0] and p['is_degradeNum'] == 'NO' for p in sf1_pushes))

            # Play SF2: p2 beats p3 (1-0) -> auto-advances to FINAL
            disp.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 54, 'matching_type': 'COMPE'}, client_ip=ips[1])
            disp.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 55, 'matching_type': 'COMPE'}, client_ip=ips[2])
            disp.handle_rpc({'msgid': 'CMD_SEND_GAME_RESULT', 'rqid': 56, 'home_score': 1, 'away_score': 0}, client_ip=ips[1])
            disp.handle_rpc({'msgid': 'CMD_SEND_GAME_RESULT', 'rqid': 57, 'home_score': 1, 'away_score': 0}, client_ip=ips[2])

            tn_fin = disp.handle_rpc({'msgid': 'CMD_GET_COMPLG_TOURNAMENT', 'rqid': 58, 'compe_id': 1}, client_ip=ips[0])
            self.assertEqual(tn_fin['match_count'], 'FINAL')
            self.assertEqual(len(tn_fin['game_result_4']), 1)
            self.assertEqual(tn_fin['game_result_4'][0]['home_pid'], pids[0])
            self.assertEqual(tn_fin['game_result_4'][0]['away_pid'], pids[1])

            # Play Final: p1 beats p2 (2-1) -> crowns champion & pushes END_PLAYOFF
            disp.pop_all_pending_pushes()
            disp.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 60, 'matching_type': 'COMPE'}, client_ip=ips[0])
            disp.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 61, 'matching_type': 'COMPE'}, client_ip=ips[1])
            disp.handle_rpc({'msgid': 'CMD_SEND_GAME_RESULT', 'rqid': 62, 'home_score': 2, 'away_score': 1}, client_ip=ips[0])
            disp.handle_rpc({'msgid': 'CMD_SEND_GAME_RESULT', 'rqid': 63, 'home_score': 2, 'away_score': 1}, client_ip=ips[1])

            p1_end = [p for p in disp.pop_pending_pushes(ips[0]) if p['msgid'] == 'CMD_WATCH_COMPLG_END']
            p2_end = [p for p in disp.pop_pending_pushes(ips[1]) if p['msgid'] == 'CMD_WATCH_COMPLG_END']
            self.assertEqual(len(p1_end), 1)
            self.assertEqual(p1_end[0]['end_kind'], 'END_PLAYOFF')
            self.assertEqual(p1_end[0]['my_last_result'], 1)
            self.assertEqual(p2_end[0]['my_last_result'], 2)

            po_res_p1 = disp.handle_rpc({'msgid': 'CMD_GET_COMPLG_PLAYOFF_RESULTS', 'rqid': 64, 'compe_id': 1}, client_ip=ips[0])
            self.assertEqual(po_res_p1['my_result'], 1)
            self.assertEqual(po_res_p1['game_result_4'][0]['win_pid'], pids[0])
            po_res_p2 = disp.handle_rpc({'msgid': 'CMD_GET_COMPLG_PLAYOFF_RESULTS', 'rqid': 65, 'compe_id': 1}, client_ip=ips[1])
            self.assertEqual(po_res_p2['my_result'], 2)

            comm = disp.handle_rpc({'msgid': 'CMD_GET_COMPLG_COMMENDATION_DATA', 'rqid': 66, 'compe_id': 1}, client_ip=ips[0])
            self.assertEqual(comm['pid'], pids[0])
            self.assertEqual(comm['team_name'], 'TEAM_1')
            self.assertTrue(codec.decode_frame(codec.encode_rpc_frames(comm, seq=6)[0])['md5_valid'])

            # Reload from SQLite to verify full playoff bracket & champion persistence
            reloaded = OnlineCompetitionManager(db_path=db_path)
            r_po = reloaded.get_playoff_state(1, pids[0])
            self.assertEqual(r_po['my_result'], 1)
            self.assertEqual(r_po['match_count'], 'NONE')
            self.assertEqual(reloaded.get_commendation_data(1)['pid'], pids[0])

    def test_35_teamplay_fase1_schema_isolation_and_fase2_persistence(self):
        import sqlite3
        import tempfile
        from core.ncl_rpc_handlers import PES2018NCLDispatcher
        from core.server import PES2018ServerState
        from game.teamplay_manager import (
            TEAMLOBBY_GAME_RATING_BORDER_HARD,
            TEAMLOBBY_GAME_RATING_BORDER_NORMAL,
            TeamPlayManager,
        )
        from network.ncl_codec import NCLCodec

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            db_path = os.path.join(tmpdir, 'pes_tp35.db')
            state = PES2018ServerState(db_path=db_path, log_dir=tmpdir, local_ip='192.168.1.10')
            disp = PES2018NCLDispatcher(
                lan_ip='192.168.1.10', gate_port=12000, http_port=80,
                lobbies=state.lobbies, matches=state.matches,
                profiles=state.profiles, subscriptions=state.subscriptions,
                divisions=state.divisions, competitions=state.competitions,
                teamplay=state.teamplay,
            )
            codec = NCLCodec()

            p_host_ip = '192.168.1.71'
            p_join_ip = '192.168.1.68'
            p_fr_ip = '192.168.1.75'

            disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 1, 'name': 'tp_host', 'npid': {'opt': b'thost\x00'}}, client_ip=p_host_ip)
            disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 2, 'name': 'tp_join', 'npid': {'opt': b'tjoin\x00'}}, client_ip=p_join_ip)
            disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 3, 'name': 'fr_watch', 'npid': {'opt': b'frwtc\x00'}}, client_ip=p_fr_ip)

            p_host = disp.ip_to_pid[p_host_ip]
            p_join = disp.ip_to_pid[p_join_ip]

            # 1. CMD_GET_SERVER_ENV includes teamlobby rating borders & CMD_CHECK_STRING returns NOERR
            env_resp = disp.handle_rpc({'msgid': 'CMD_GET_SERVER_ENV', 'rqid': 4}, client_ip=p_host_ip)
            self.assertEqual(env_resp['teamlobby_game_rating_border_normal'], TEAMLOBBY_GAME_RATING_BORDER_NORMAL)
            self.assertEqual(env_resp['teamlobby_game_rating_border_hard'], TEAMLOBBY_GAME_RATING_BORDER_HARD)
            chk_resp = disp.handle_rpc({'msgid': 'CMD_CHECK_STRING', 'rqid': 5, 'str': 'TestRoom'}, client_ip=p_host_ip)
            self.assertEqual(chk_resp['result'], 'NOERR')

            # 2. Mode & lobby/block room isolation
            disp.handle_rpc({'msgid': 'CMD_JOIN_ONLINE_MODE', 'rqid': 6, 'online_mode': 'MULTI'}, client_ip=p_host_ip)
            disp.handle_rpc({'msgid': 'CMD_JOIN_ONLINE_MODE', 'rqid': 7, 'online_mode': 'MULTI'}, client_ip=p_join_ip)
            disp.handle_rpc({'msgid': 'CMD_REQWATCHL_ROOMLIST', 'rqid': 10}, client_ip=p_fr_ip)
            disp.handle_rpc({'msgid': 'CMD_REQWATCHL_ROOMLIST', 'rqid': 11}, client_ip=p_join_ip)
            disp.pop_pending_pushes(p_fr_ip)
            disp.pop_pending_pushes(p_join_ip)

            # Create Friendly 1v1 room -> Team Play watcher must NOT see it
            fr_rid = disp.handle_rpc({
                'msgid': 'CMD_CREATEJOIN_ROOM', 'rqid': 12, 'name': 'Friendly Only', 'max_players': 2,
            }, client_ip=p_fr_ip)['room_id']
            self.assertEqual(disp.pop_pending_pushes(p_join_ip), [])
            self.assertTrue(any(
                m['msgid'] == 'CMD_REQWATCHL_ROOMLIST' and m['list_data'][0]['room_id'] == fr_rid
                for m in disp.pop_pending_pushes(p_fr_ip)
            ))

            # Create Team Play 11vCOM room with password & NORMAL rating limit -> Friendly watcher must NOT see it
            tp_rid = disp.handle_rpc({
                'msgid': 'CMD_CREATEJOIN_ROOM', 'rqid': 13, 'name': 'TP 11vCOM',
                'max_players': 22, 'vs_com': 'YES', 'password': '1234',
                'game_rating_limit': 'NORMAL',
            }, client_ip=p_host_ip)['room_id']
            self.assertEqual(disp.pop_pending_pushes(p_fr_ip), [])
            tp_add_pushes = [
                m for m in disp.pop_pending_pushes(p_join_ip)
                if m['msgid'] == 'CMD_REQWATCHL_ROOMLIST' and m['list_type'] == 'ADD'
            ]
            self.assertEqual(len(tp_add_pushes), 1)
            tp_item = tp_add_pushes[0]['list_data'][0]
            self.assertEqual(tp_item['room_id'], tp_rid)
            self.assertEqual(tp_item['vs_com'], 'YES')
            self.assertEqual(tp_item['gamer'][0]['side'], 'HOME')
            self.assertEqual(tp_item['owner_pname']['name'], 'tp_host')

            # Initial ROOMLIST queries remain isolated
            fr_list = disp.handle_rpc({'msgid': 'CMD_REQWATCHL_ROOMLIST', 'rqid': 14}, client_ip=p_fr_ip)
            self.assertEqual([r['room_id'] for r in fr_list['list_data']], [fr_rid])
            tp_list = disp.handle_rpc({'msgid': 'CMD_REQWATCHL_ROOMLIST', 'rqid': 15}, client_ip=p_join_ip)
            self.assertEqual([r['room_id'] for r in tp_list['list_data']], [tp_rid])

            # 3. CMD_JOIN_ROOM_NTL password, rating limit, room_stat, and ROOMPLAYERLIST side
            r_bad_pw = disp.handle_rpc({
                'msgid': 'CMD_JOIN_ROOM_NTL', 'rqid': 20, 'room_id': tp_rid, 'password': 'wrong',
            }, client_ip=p_join_ip)
            self.assertEqual(r_bad_pw['result'], 'ERR_PASSWDINCORRECT')

            r_low_rating = disp.handle_rpc({
                'msgid': 'CMD_JOIN_ROOM_NTL', 'rqid': 21, 'room_id': tp_rid, 'password': '1234',
            }, client_ip=p_join_ip)
            self.assertEqual(r_low_rating['result'], 'ERR_RATING_NOTMET')

            # Raise ratings via CMD_SET_POSITION_RATING & CMD_SET_ROLE_RATING (Fase 2)
            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_SET_POSITION_RATING', 'rqid': 22, 'position': 'CF', 'rating': 650}, client_ip=p_join_ip)['result'], 'NOERR')
            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_SET_POSITION_RATING', 'rqid': 23, 'position': 'AMF', 'rating': 750}, client_ip=p_join_ip)['result'], 'NOERR')
            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_SET_ROLE_RATING', 'rqid': 24, 'role': 'FW', 'rating': 700}, client_ip=p_join_ip)['result'], 'NOERR')
            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_SET_POSITION_RATING', 'rqid': 25, 'position': 'CB', 'rating': 550}, client_ip=p_host_ip)['result'], 'NOERR')
            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_SET_ROLE_RATING', 'rqid': 26, 'role': 'DF', 'rating': 580}, client_ip=p_host_ip)['result'], 'NOERR')

            r_join_ok = disp.handle_rpc({
                'msgid': 'CMD_JOIN_ROOM_NTL', 'rqid': 27, 'room_id': tp_rid, 'password': '1234',
            }, client_ip=p_join_ip)
            self.assertEqual(r_join_ok['result'], 'NOERR')
            self.assertEqual(r_join_ok['room_stat'], 'WAITING')

            rpl = disp.handle_rpc({'msgid': 'CMD_REQWATCHL_ROOMPLAYERLIST_NTL', 'rqid': 28, 'room_id': tp_rid}, client_ip=p_join_ip)
            sides_by_pid = {p['pid']: p['side'] for p in rpl['list_data']}
            self.assertEqual(sides_by_pid[p_host], 'HOME')
            self.assertEqual(sides_by_pid[p_join], 'AWAY')

            # 4. CMD_SEND_TEXTCHAT -> CMD_WATCH_TEXTCHAT schema & selective list_flg/list_pid delivery
            disp.pop_pending_pushes(p_host_ip)
            disp.pop_pending_pushes(p_join_ip)
            chat_resp = disp.handle_rpc({
                'msgid': 'CMD_SEND_TEXTCHAT', 'rqid': 30,
                'channel': 'ROOM', 'statement': 'Halo 11v11!',
                'list_flg': 'YES', 'list_pid': [p_join],
            }, client_ip=p_host_ip)
            self.assertEqual(chat_resp['result'], 'NOERR')
            self.assertEqual(disp.pop_pending_pushes(p_host_ip), [])
            join_chats = [m for m in disp.pop_pending_pushes(p_join_ip) if m['msgid'] == 'CMD_WATCH_TEXTCHAT']
            self.assertEqual(len(join_chats), 1)
            self.assertEqual(join_chats[0]['channel'], 'ROOM')
            self.assertEqual(join_chats[0]['from_pid'], p_host)
            self.assertEqual(join_chats[0]['name'], 'tp_host')
            self.assertEqual(join_chats[0]['statement'], 'Halo 11v11!')
            self.assertTrue(codec.decode_frame(codec.encode_rpc_frames(join_chats[0], seq=1)[0])['md5_valid'])

            # 5. CMD_SET_GAMEMEMBERENV parses envlist sides & sideLeader
            disp.pop_pending_pushes(p_host_ip)
            disp.pop_pending_pushes(p_join_ip)
            gme_resp = disp.handle_rpc({
                'msgid': 'CMD_SET_GAMEMEMBERENV', 'rqid': 31,
                'envlist': [
                    {'pid': p_host, 'side': 'AWAY', 'sideLeader': 'YES'},
                    {'pid': p_join, 'side': 'HOME', 'sideLeader': 'YES'},
                ],
            }, client_ip=p_host_ip)
            self.assertEqual(gme_resp['result'], 'NOERR')
            self.assertEqual(disp.rooms[tp_rid]['side_leaders']['AWAY'], p_host)
            self.assertEqual(disp.rooms[tp_rid]['side_leaders']['HOME'], p_join)
            rpl2 = disp.handle_rpc({'msgid': 'CMD_REQWATCHL_ROOMPLAYERLIST_NTL', 'rqid': 32, 'room_id': tp_rid}, client_ip=p_host_ip)
            sides_after = {p['pid']: p['side'] for p in rpl2['list_data']}
            self.assertEqual(sides_after[p_host], 'AWAY')
            self.assertEqual(sides_after[p_join], 'HOME')

            # 6. Rating queries, PlayerInfo fields, and CMD_GET_ROOM_BESTPLAYER array format
            pr_j = disp.handle_rpc({'msgid': 'CMD_GET_POSITION_RATING', 'rqid': 33, 'pid': p_join}, client_ip=p_host_ip)
            self.assertEqual(pr_j['total_position_rating'], 700)
            self.assertEqual(pr_j['total_position_match_num'], 2)
            self.assertEqual({e['position']: e['rating'] for e in pr_j['pos_rating_list']}, {'AMF': 750, 'CF': 650})

            rr_j = disp.handle_rpc({'msgid': 'CMD_GET_ROLE_RATING', 'rqid': 34, 'pid': p_join}, client_ip=p_host_ip)
            self.assertEqual(rr_j['total_role_rating'], 700)
            self.assertEqual(rr_j['total_role_match_num'], 1)
            self.assertEqual(rr_j['role_rating'][0], {'role': 'FW', 'rating': 700, 'game_count': 1})

            pinfo_j = disp.handle_rpc({'msgid': 'CMD_GET_PLAYERINFO', 'rqid': 35, 'pid': p_join}, client_ip=p_host_ip)
            self.assertEqual(pinfo_j['total_position_rating'], 700)
            self.assertEqual(pinfo_j['total_position_match_num'], 2)
            self.assertEqual(pinfo_j['total_role_rating'], 700)
            self.assertEqual(pinfo_j['total_role_match_num'], 1)
            self.assertEqual(len(pinfo_j['position_rating']), 2)
            self.assertEqual(len(pinfo_j['role_rating']), 1)

            bp = disp.handle_rpc({'msgid': 'CMD_GET_ROOM_BESTPLAYER', 'rqid': 36, 'room_id': tp_rid}, client_ip=p_host_ip)
            self.assertIsInstance(bp['position_best_player'], list)
            self.assertIsInstance(bp['role_best_player'], list)
            self.assertEqual(bp['position_best_player'][0], {'pid': p_join, 'rating': 700, 'game_count': 2})
            self.assertEqual(bp['position_best_player'][1], {'pid': p_host, 'rating': 550, 'game_count': 1})
            self.assertEqual(bp['role_best_player'][0], {'pid': p_join, 'rating': 700, 'game_count': 1})
            self.assertEqual(bp['role_best_player'][1], {'pid': p_host, 'rating': 580, 'game_count': 1})
            self.assertTrue(codec.decode_frame(codec.encode_rpc_frames(bp, seq=2)[0])['md5_valid'])

            # 7. Record Team Play match result & verify SQLite persistence across restart
            self.assertEqual(disp.handle_rpc({
                'msgid': 'CMD_SEND_GAME_RESULT', 'rqid': 37,
                'home_score': 3, 'away_score': 1, 'gameend_reason': 'NORMAL_END',
            }, client_ip=p_host_ip)['result'], 'NOERR')

            reloaded = TeamPlayManager(db_path=db_path)
            self.assertEqual(reloaded.get_position_rating(p_join)['total_position_rating'], 700)
            self.assertEqual(reloaded.get_role_rating(p_join)['total_role_rating'], 700)
            conn = sqlite3.connect(db_path)
            try:
                cnt = conn.execute(
                    'SELECT COUNT(*) FROM tp_match_history WHERE room_id = ? AND pid = ? AND vs_com = ?',
                    (tp_rid, p_host, 'YES'),
                ).fetchone()[0]
                self.assertEqual(cnt, 1)
            finally:
                conn.close()

    def test_36_teamplay_fase3_kick_host_migration_and_fase4_gamerelay_22p(self):
        import tempfile
        from core.ncl_rpc_handlers import PES2018NCLDispatcher
        from core.server import PES2018ServerState
        from network.gamerelay_server import parse_channel_chunks_ex

        # 1. Fase 3: CMD_SEND_KICK_REQUEST, CMD_LEAVE_ROOM owner migration, evict_player_session cleanup
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            state = PES2018ServerState(
                db_path=os.path.join(tmpdir, 'pes_tp36.db'),
                log_dir=tmpdir,
                local_ip='192.168.1.10',
            )
            disp = PES2018NCLDispatcher(
                lan_ip='192.168.1.10', gate_port=12000, http_port=80,
                lobbies=state.lobbies, matches=state.matches,
                profiles=state.profiles, subscriptions=state.subscriptions,
                divisions=state.divisions, competitions=state.competitions,
                teamplay=state.teamplay,
            )
            ips = ['192.168.1.71', '192.168.1.68', '192.168.1.69', '192.168.1.70']
            for i, ip in enumerate(ips, start=1):
                disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': i, 'name': f'tp_p{i}', 'npid': {'opt': f'tp{i}\x00'.encode()}}, client_ip=ip)
                disp.handle_rpc({'msgid': 'CMD_JOIN_ONLINE_MODE', 'rqid': 10 + i, 'online_mode': 'MULTI'}, client_ip=ip)
            pids = [disp.ip_to_pid[ip] for ip in ips]

            rid = disp.handle_rpc({
                'msgid': 'CMD_CREATEJOIN_ROOM', 'rqid': 20, 'name': 'TP Kick & Migrate', 'max_players': 22,
            }, client_ip=ips[0])['room_id']
            for i in range(1, 4):
                disp.handle_rpc({'msgid': 'CMD_JOIN_ROOM_NTL', 'rqid': 20 + i, 'room_id': rid}, client_ip=ips[i])
                disp.handle_rpc({'msgid': 'CMD_REQWATCHL_ROOMPLAYERLIST_NTL', 'rqid': 30 + i, 'room_id': rid}, client_ip=ips[i])
            disp.handle_rpc({'msgid': 'CMD_REQWATCHL_ROOMPLAYERLIST_NTL', 'rqid': 30, 'room_id': rid}, client_ip=ips[0])
            for ip in ips:
                disp.pop_pending_pushes(ip)

            # Kick validations
            self.assertEqual(
                disp.handle_rpc({'msgid': 'CMD_SEND_KICK_REQUEST', 'rqid': 40, 'target_pid': pids[2]}, client_ip=ips[1])['result'],
                'ERR_SELECTROOMOWNER',
            )
            self.assertEqual(
                disp.handle_rpc({'msgid': 'CMD_SEND_KICK_REQUEST', 'rqid': 41, 'target_pid': pids[0]}, client_ip=ips[0])['result'],
                'ERR_SELECTOWN',
            )
            self.assertEqual(
                disp.handle_rpc({'msgid': 'CMD_SEND_KICK_REQUEST', 'rqid': 42, 'target_pid': 999999}, client_ip=ips[0])['result'],
                'ERR_DIFFROOMUSER',
            )
            disp.rooms[rid]['status'] = 'SETENV'
            self.assertEqual(
                disp.handle_rpc({'msgid': 'CMD_SEND_KICK_REQUEST', 'rqid': 43, 'target_pid': pids[3]}, client_ip=ips[0])['result'],
                'ERR_EXISTINGAMEUSER',
            )
            disp.rooms[rid]['status'] = 'WAITING'

            # Valid kick of player 4 (ips[3])
            r_kick = disp.handle_rpc({'msgid': 'CMD_SEND_KICK_REQUEST', 'rqid': 44, 'target_pid': pids[3]}, client_ip=ips[0])
            self.assertEqual(r_kick['result'], 'NOERR')
            self.assertNotIn(pids[3], disp.rooms[rid]['players'])
            self.assertEqual(disp.pid_info[pids[3]]['room_id'], 0)
            p4_pushes = disp.pop_pending_pushes(ips[3])
            self.assertTrue(any(m['msgid'] == 'CMD_WATCH_ROOMSTATE' and m['event'] == 'Kicked' for m in p4_pushes))
            for ip in ips[:3]:
                rem_pushes = disp.pop_pending_pushes(ip)
                self.assertTrue(any(
                    m['msgid'] == 'CMD_REQWATCHL_ROOMPLAYERLIST_NTL'
                    and m['list_type'] == 'DEL'
                    and m['list_data'][0]['pid'] == pids[3]
                    for m in rem_pushes
                ))
                self.assertTrue(any(m['msgid'] == 'CMD_WATCH_ENTRY_GAME' for m in rem_pushes))

            # Kicked player cannot rejoin
            self.assertEqual(
                disp.handle_rpc({'msgid': 'CMD_JOIN_ROOM_NTL', 'rqid': 45, 'room_id': rid}, client_ip=ips[3])['result'],
                'ERR_JOINKICKEDROOM',
            )

            # Host (p1) leaves via CMD_LEAVE_ROOM -> p2 becomes owner with UPDATE + OwnerChanged
            disp.handle_rpc({'msgid': 'CMD_LEAVE_ROOM', 'rqid': 50}, client_ip=ips[0])
            self.assertEqual(disp.rooms[rid]['owner_pid'], pids[1])
            for ip in (ips[1], ips[2]):
                pushes = disp.pop_pending_pushes(ip)
                self.assertTrue(any(
                    m['msgid'] == 'CMD_REQWATCHL_ROOMPLAYERLIST_NTL'
                    and m['list_type'] == 'DEL'
                    and m['list_data'][0]['pid'] == pids[0]
                    for m in pushes
                ))
                self.assertTrue(any(
                    m['msgid'] == 'CMD_REQWATCHL_ROOMPLAYERLIST_NTL'
                    and m['list_type'] == 'UPDATE'
                    and m['list_data'][0]['pid'] == pids[1]
                    and m['list_data'][0]['is_owner'] == 'YES'
                    for m in pushes
                ))
                self.assertTrue(any(
                    m['msgid'] == 'CMD_WATCH_ROOMSTATE'
                    and m['event'] == 'OwnerChanged'
                    and m['owner_pid'] == pids[1]
                    for m in pushes
                ))

            # New host (p2) disconnects abruptly -> evict_player_session migrates owner to p3
            disp.evict_player_session(ips[1])
            self.assertEqual(disp.rooms[rid]['owner_pid'], pids[2])
            p3_evict = disp.pop_pending_pushes(ips[2])
            self.assertTrue(any(
                m['msgid'] == 'CMD_REQWATCHL_ROOMPLAYERLIST_NTL'
                and m['list_type'] == 'DEL'
                and m['list_data'][0]['pid'] == pids[1]
                for m in p3_evict
            ))
            self.assertTrue(any(m['msgid'] == 'CMD_WATCH_ENTRY_GAME' for m in p3_evict))
            self.assertTrue(any(
                m['msgid'] == 'CMD_REQWATCHL_ROOMPLAYERLIST_NTL'
                and m['list_type'] == 'UPDATE'
                and m['list_data'][0]['pid'] == pids[2]
                and m['list_data'][0]['is_owner'] == 'YES'
                for m in p3_evict
            ))
            self.assertTrue(any(
                m['msgid'] == 'CMD_WATCH_ROOMSTATE'
                and m['event'] == 'OwnerChanged'
                and m['owner_pid'] == pids[2]
                for m in p3_evict
            ))

        # 2. Fase 4a: GameRelay NAT-safe retired-port cleanup
        room_by_ip = {'10.9.0.1': 900}
        gr_nat = GameRelayHandler(teamplay_room_lookup=room_by_ip.get, enable_tick_thread=False)
        try:
            sent_nat = {}
            send_nat = lambda b, a: sent_nat.setdefault(a, []).append(b)
            a_old = ('10.9.0.1', 40001)
            b_sib = ('10.9.0.1', 40002)
            a_new = ('10.9.0.1', 40003)

            def hs(addr):
                gr_nat.handle_packet(b'\x01\x02\x03\x04\x05\x06\x07', addr, send_nat)
                return decode_key_exchange_259b(sent_nat.pop(addr)[0])

            def c2s(addr, key, pseq, chunk_bytes):
                gr_nat.handle_packet(encode_state4_packet(encode_transport_body(pseq, chunk_bytes), key), addr, send_nat)

            ka = hs(a_old)
            kb = hs(b_sib)
            c2s(a_old, ka, 0, encode_channel_chunk(0x01, 0, reliable_segments=[(0, [b'\x80\x05'])]))
            c2s(b_sib, kb, 0, encode_channel_chunk(0x01, 0, reliable_segments=[(0, [b'\x80\x05'])]))
            self.assertFalse(gr_nat._sessions[a_old].ch05_closed)
            self.assertFalse(gr_nat._sessions[b_sib].ch05_closed)

            # Client A closes ch=0x05 then reconnects from a new UDP port -> old retired session pruned, sibling untouched
            c2s(a_old, ka, 1, encode_channel_chunk(0x01, 0, reliable_segments=[(1, [b'\x40\x05'])]))
            self.assertTrue(gr_nat._sessions[a_old].ch05_closed)
            hs(a_new)
            self.assertNotIn(a_old, gr_nat._sessions)
            self.assertIn(b_sib, gr_nat._sessions)
            self.assertIn(a_new, gr_nat._sessions)
        finally:
            gr_nat.stop()

        # 3. Fase 4b: GameRelay 22-player full Team Play room scaling
        room22 = {f'10.22.0.{i}': 2200 for i in range(1, 23)}
        gr22 = GameRelayHandler(teamplay_room_lookup=room22.get, enable_tick_thread=False)
        try:
            sent22 = {}
            send22 = lambda b, a: sent22.setdefault(a, []).append(b)
            addrs = [(f'10.22.0.{i}', 45000 + i) for i in range(1, 23)]
            keys = {}
            node_ids = {}
            for addr in addrs:
                gr22.handle_packet(b'\x01\x02\x03\x04\x05\x06\x07', addr, send22)
                keys[addr] = decode_key_exchange_259b(sent22.pop(addr)[0])
                node_ids[addr] = gr22._sessions[addr].node_id
            self.assertEqual(len(set(node_ids.values())), 22)
            self.assertTrue(all(2 <= nid <= 31 for nid in node_ids.values()))

            for addr in addrs:
                k = keys[addr]
                gr22.handle_packet(encode_state4_packet(encode_transport_body(0, encode_channel_chunk(0x00, 0, reliable_segments=[(0, [b'\x80'])])), k), addr, send22)
                gr22.handle_packet(encode_state4_packet(encode_transport_body(1, encode_channel_chunk(0x01, 0, reliable_segments=[(0, [b'\x80\x05', b'\x80\x09', b'\x80\x0e', b'\x80\x0f'])])), k), addr, send22)

            def drain_chunks(addr):
                out = []
                for pkt in sent22.pop(addr, []):
                    dec = decode_state4_packet(pkt, keys[addr])
                    self.assertIsNotNone(dec)
                    tp = parse_transport_body(dec[1])
                    self.assertIsNotNone(tp)
                    chunks, consumed = parse_channel_chunks_ex(tp[3])
                    self.assertEqual(consumed, len(tp[3]))
                    out.extend(chunks)
                return out

            # Every node's latest Ch 0x05 topology payload must be 23B (server + self + 21 peers)
            for addr in addrs:
                topo_items = [m for c in drain_chunks(addr) if c['ch'] == 0x05 for _, m in c['reliable']]
                self.assertTrue(topo_items)
                latest_topo = topo_items[-1]
                self.assertEqual(len(latest_topo), 23)
                self.assertEqual(latest_topo[0], 0x01)
                self.assertEqual(latest_topo[1], 0xC0 | node_ids[addr])

            # Ch 0x09 1-byte command 0xFB echoes to ALL 22 nodes (self + 21 peers)
            a_src = addrs[0]
            a_dst = addrs[-1]
            n_src = node_ids[a_src]
            n_dst = node_ids[a_dst]
            gr22.handle_packet(encode_state4_packet(encode_transport_body(2, encode_channel_chunk(0x09, 0, reliable_segments=[(0, [b'\xfb'])])), keys[a_src]), a_src, send22)
            expected_ch09 = bytes([(n_src & 0x1F) << 3]) + b'\xfb'
            for addr in addrs:
                ch09_items = [m for c in drain_chunks(addr) if c['ch'] == 0x09 for _, m in c['reliable']]
                self.assertIn(expected_ch09, ch09_items)

            # Ch 0x0e unicast from node 1 to node 22 delivers ONLY to node 22
            uni_hdr = struct.pack('!H', 0x8000 | ((n_dst & 0x1F) << 9))
            gr22.handle_packet(encode_state4_packet(encode_transport_body(3, encode_channel_chunk(0x0E, 0, reliable_segments=[(0, [uni_hdr + b'GOAL'])])), keys[a_src]), a_src, send22)
            expected_uni = struct.pack('!H', 0x4000 | ((n_src & 0x1F) << 4)) + b'GOAL'
            for addr in addrs:
                ch0e_items = [m for c in drain_chunks(addr) if c['ch'] == 0x0E for _, m in c['reliable']]
                if addr == a_dst:
                    self.assertIn(expected_uni, ch0e_items)
                else:
                    self.assertEqual(ch0e_items, [])
        finally:
            gr22.stop()

    def test_37_core_infra_gp_manner_follow_avatar_persistence(self):
        import base64
        import hashlib
        import json
        import tempfile
        import threading
        import urllib.parse
        from config.config import NCL_CONFIG
        from core.gate_server import PES2018GateServer
        from core.server import PES2018ServerState, create_server
        from game.core_account_manager import CoreAccountManager
        from network.ncl_codec import NCLCodec

        codec = NCLCodec(
            blowfish_key=bytes.fromhex(NCL_CONFIG['blowfish_key_hex']),
            endian=NCL_CONFIG['blowfish_endian'],
            md5_mode=NCL_CONFIG['md5_mode'],
        )

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            db_path = os.path.join(tmpdir, 'core_infra37.db')
            state = PES2018ServerState(db_path=db_path, log_dir=tmpdir, local_ip='192.168.1.10')
            gate = PES2018GateServer(port=0, log_dir=tmpdir, state=state)
            disp = gate.dispatcher

            p1_ip, p2_ip, p3_ip = '192.168.1.41', '192.168.1.42', '192.168.1.43'
            disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 1, 'name': 'core_p1', 'npid': {'opt': b'cp1id\x00'}}, client_ip=p1_ip)
            disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 2, 'name': 'core_p2', 'npid': {'opt': b'cp2id\x00'}}, client_ip=p2_ip)
            disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 3, 'name': 'core_p3', 'npid': {'opt': b'cp3id\x00'}}, client_ip=p3_ip)
            p1_pid = disp.ip_to_pid[p1_ip]
            p2_pid = disp.ip_to_pid[p2_ip]
            p3_pid = disp.ip_to_pid[p3_ip]

            # 1. GP & Achievements persistence + idempotency
            gp0 = disp.handle_rpc({'msgid': 'CMD_GET_GP_ACHIEVEMENT', 'rqid': 10, 'pid': p1_pid}, client_ip=p1_ip)
            self.assertEqual(gp0['result'], 'NOERR')
            self.assertEqual(gp0['all_gp'], 10000)
            self.assertEqual(gp0['pes_point'], 0)
            self.assertEqual(gp0['all_achievement_bit_array'], [0] * 16)

            bits = [0b101, 0b10] + [0] * 14
            gp1 = disp.handle_rpc({
                'msgid': 'CMD_SET_GP_ACHIEVEMENT', 'rqid': 11,
                'pid': p1_pid, 'new_achievement_bit_array': bits,
            }, client_ip=p1_ip)
            self.assertEqual(gp1['result'], 'NOERR')
            self.assertEqual(gp1['all_gp'], 11500)  # 3 newly set bits * 500 GP
            self.assertEqual(gp1['all_achievement_bit_array'], bits)

            # Repeating identical bits must NOT double-award GP
            gp2 = disp.handle_rpc({
                'msgid': 'CMD_SET_GP_ACHIEVEMENT', 'rqid': 12,
                'pid': p1_pid, 'new_achievement_bit_array': bits,
            }, client_ip=p1_ip)
            self.assertEqual(gp2['all_gp'], 11500)
            self.assertEqual(gp2['all_achievement_bit_array'], bits)

            # 2. Dynamic courtesy/manner grade, CMD_GET_MANNER_WARN transitions, and CMD_CHECK_CHEAT
            pinfo0 = disp.handle_rpc({'msgid': 'CMD_GET_PLAYERINFO', 'rqid': 20, 'pid': p1_pid}, client_ip=p1_ip)
            self.assertEqual(pinfo0['manner'], 'A')
            self.assertLess(len(codec.encode_rpc_frame(pinfo0, seq=1)), 512)
            self.assertEqual(
                disp.handle_rpc({'msgid': 'CMD_GET_MANNER_WARN', 'rqid': 21, 'pid': p1_pid}, client_ip=p1_ip)['warn_kind'],
                'NONE',
            )

            # 2 abnormal ends + 1 normal -> 1/3 completion (< 0.70, >= 0.50? 0.33 < 0.50 -> C).
            # Use 2 abnormal + 2 normal -> 2/4 = 0.50 -> B (triggers A_TO_B once, then NONE).
            disp.handle_rpc({'msgid': 'CMD_SEND_GAME_RESULT', 'rqid': 22, 'gameend_reason': 'NORMAL_END'}, client_ip=p1_ip)
            disp.handle_rpc({'msgid': 'CMD_SEND_GAME_RESULT', 'rqid': 23, 'gameend_reason': 'NORMAL_END'}, client_ip=p1_ip)
            self.assertEqual(
                disp.handle_rpc({'msgid': 'CMD_SEND_ABNORMALEND', 'rqid': 24, 'reason': 'DISCONN', 'rtt_mean': 45.2}, client_ip=p1_ip)['result'],
                'NOERR',
            )
            self.assertEqual(
                disp.handle_rpc({'msgid': 'CMD_SEND_ABNORMALEND', 'rqid': 25, 'reason': 'DISCONN', 'rx_packet_loss_rate_mean': 0.12}, client_ip=p1_ip)['result'],
                'NOERR',
            )
            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_GET_PLAYERINFO', 'rqid': 26, 'pid': p1_pid}, client_ip=p1_ip)['manner'], 'B')
            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_GET_MANNER_WARN', 'rqid': 27, 'pid': p1_pid}, client_ip=p1_ip)['warn_kind'], 'A_TO_B')
            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_GET_MANNER_WARN', 'rqid': 28, 'pid': p1_pid}, client_ip=p1_ip)['warn_kind'], 'NONE')

            # Cheat abnormal end -> drops to C, emits DOWN_C once, then STILL_C while at C
            disp.handle_rpc({'msgid': 'CMD_SEND_ABNORMALEND', 'rqid': 29, 'reason': 'DISCONN', 'is_cheat': 'YES'}, client_ip=p1_ip)
            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_GET_PLAYERINFO', 'rqid': 30, 'pid': p1_pid}, client_ip=p1_ip)['manner'], 'C')
            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_GET_MANNER_WARN', 'rqid': 31, 'pid': p1_pid}, client_ip=p1_ip)['warn_kind'], 'DOWN_C')
            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_GET_MANNER_WARN', 'rqid': 32, 'pid': p1_pid}, client_ip=p1_ip)['warn_kind'], 'STILL_C')

            # 10 consecutive normal matches push the cheat/abnormal markers out of the 10-match window -> AAA
            for i in range(10):
                disp.handle_rpc({'msgid': 'CMD_SEND_GAME_RESULT', 'rqid': 40 + i, 'gameend_reason': 'NORMAL_END'}, client_ip=p1_ip)
            pinfo_aaa = disp.handle_rpc({'msgid': 'CMD_GET_PLAYERINFO', 'rqid': 50, 'pid': p1_pid}, client_ip=p1_ip)
            self.assertEqual(pinfo_aaa['manner'], 'AAA')
            self.assertLess(len(codec.encode_rpc_frame(pinfo_aaa, seq=2)), 512)
            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_GET_MANNER_WARN', 'rqid': 51, 'pid': p1_pid}, client_ip=p1_ip)['warn_kind'], 'NONE')

            # CMD_CHECK_CHEAT: NOERR normally, ERR_CHEAT only when explicitly banned
            cc_req = {
                'msgid': 'CMD_CHECK_CHEAT', 'rqid': 52, 'pid': p1_pid,
                'dlc_version': '4.00', 'dlc_type': 'CPK',
                'param_check_sum': 'deadbeef', 'entry_check_sum': 'cafebabe',
            }
            self.assertEqual(disp.handle_rpc(cc_req, client_ip=p1_ip)['result'], 'NOERR')
            state.core_accounts.set_player_banned(p1_pid, True)
            self.assertEqual(disp.handle_rpc(cc_req, client_ip=p1_ip)['result'], 'ERR_CHEAT')
            state.core_accounts.set_player_banned(p1_pid, False)
            self.assertEqual(disp.handle_rpc(cc_req, client_ip=p1_ip)['result'], 'NOERR')

            # 3. Custom Avatar upload (CMD_SET_AVATAR) & download (CMD_GET_AVATAR + HTTP CMD_GET_AVATAR_HTTP)
            raw_avatar = b'\x89PNG\r\n\x1a\nPES2018_AVATAR_TEST'
            av_b64 = base64.b64encode(raw_avatar).decode('ascii')
            av_md5 = hashlib.md5(raw_avatar).hexdigest()
            self.assertEqual(disp.handle_rpc({
                'msgid': 'CMD_SET_AVATAR', 'rqid': 60, 'pid': p1_pid,
                'avatar_data_size': len(raw_avatar), 'avatar_data': av_b64, 'avatar_md5': av_md5,
            }, client_ip=p1_ip)['result'], 'NOERR')

            av_ncl = disp.handle_rpc({'msgid': 'CMD_GET_AVATAR', 'rqid': 61, 'pid': p1_pid}, client_ip=p2_ip)
            self.assertEqual(av_ncl['result'], 'NOERR')
            self.assertEqual(av_ncl['avatar_data_size'], len(raw_avatar))
            self.assertEqual(av_ncl['avatar_data'], av_b64)
            self.assertEqual(av_ncl['avatar_md5'], av_md5)

            http_srv, _ = create_server(host='127.0.0.1', port=0, state=state)
            http_thread = threading.Thread(target=http_srv.serve_forever, daemon=True)
            http_thread.start()
            try:
                import http.client
                port = http_srv.server_address[1]
                form = urllib.parse.urlencode({
                    'msgid': 'CMD_GET_AVATAR_HTTP',
                    'rqid': 99,
                    'urltype': 'AVATAR',
                    'client': 'NETCLIENT',
                    'pid': p1_pid,
                })
                conn = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
                try:
                    conn.request(
                        'POST',
                        '/VT088-U1/webapi/',
                        body=form,
                        headers={'Content-Type': 'application/x-www-form-urlencoded'},
                    )
                    resp = conn.getresponse()
                    self.assertEqual(resp.status, 200)
                    av_http = json.loads(resp.read().decode('utf-8'))
                finally:
                    conn.close()
                self.assertEqual(av_http['msgid'], 'CMD_GET_AVATAR_HTTP')
                self.assertEqual(av_http['rqid'], 99)
                self.assertEqual(av_http['result'], 'NOERR')
                self.assertEqual(av_http['avatar_data_size'], len(raw_avatar))
                self.assertEqual(av_http['avatar_data'], av_b64)
                self.assertEqual(av_http['avatar_md5'], av_md5)
            finally:
                http_srv.shutdown()
                http_srv.server_close()
                http_thread.join(timeout=2)

            # 4. Follow / Friend List & ERR_FOLLOW_USER_LOCKED
            self.assertEqual(disp.handle_rpc({
                'msgid': 'CMD_FOLLOW_USER', 'rqid': 70, 'follow_pid': p2_pid, 'is_follow': 'YES',
            }, client_ip=p1_ip)['result'], 'NOERR')
            fl1 = disp.handle_rpc({'msgid': 'CMD_GET_FOLLOW_LIST', 'rqid': 71}, client_ip=p1_ip)
            self.assertEqual(fl1['follow_list_num'], 1)
            self.assertEqual(fl1['follow_list'][0]['pid'], p2_pid)
            self.assertEqual(fl1['follow_list'][0]['pname'], 'core_p2')

            self.assertEqual(disp.handle_rpc({
                'msgid': 'CMD_LOCK_FOLLOW_USER', 'rqid': 72, 'is_lock': 'YES',
            }, client_ip=p2_ip)['result'], 'NOERR')
            self.assertEqual(disp.handle_rpc({
                'msgid': 'CMD_FOLLOW_USER', 'rqid': 73, 'follow_pid': p2_pid, 'is_follow': 'YES',
            }, client_ip=p3_ip)['result'], 'ERR_FOLLOW_USER_LOCKED')

            self.assertEqual(disp.handle_rpc({
                'msgid': 'CMD_FOLLOW_USER', 'rqid': 74, 'follow_pid': p2_pid, 'is_follow': 'NO',
            }, client_ip=p1_ip)['result'], 'NOERR')
            fl2 = disp.handle_rpc({'msgid': 'CMD_GET_FOLLOW_LIST', 'rqid': 75}, client_ip=p1_ip)
            self.assertEqual(fl2['follow_list_num'], 0)
            self.assertEqual(fl2['follow_list'], [])

            # Re-add p2 follow from p1 so we verify SQLite persistence across manager reload
            state.core_accounts.set_follow_lock(p2_pid, False)
            disp.handle_rpc({'msgid': 'CMD_FOLLOW_USER', 'rqid': 76, 'follow_pid': p2_pid, 'is_follow': 'YES'}, client_ip=p1_ip)

            # 5. Verify full persistence across a fresh CoreAccountManager instance
            reloaded = CoreAccountManager(db_path=db_path)
            self.assertEqual(reloaded.get_gp_achievement(p1_pid)['all_gp'], 11500)
            self.assertEqual(reloaded.get_gp_achievement(p1_pid)['all_achievement_bit_array'], bits)
            self.assertEqual(reloaded.get_manner_state(p1_pid)['manner_grade'], 'AAA')
            self.assertEqual(reloaded.get_avatar(p1_pid)['avatar_md5'], av_md5)
            self.assertEqual(reloaded.get_follow_list(p1_pid)[0]['pid'], p2_pid)

    def test_38_friendly_match_history_block_match_list_guest_and_random_selection(self):
        import sqlite3
        import tempfile
        from config.config import NCL_CONFIG
        from core.gate_server import PES2018GateServer
        from core.server import PES2018ServerState
        from game.friendly_manager import FriendlyMatchManager
        from network.ncl_codec import NCLCodec

        codec = NCLCodec(
            blowfish_key=bytes.fromhex(NCL_CONFIG['blowfish_key_hex']),
            endian=NCL_CONFIG['blowfish_endian'],
            md5_mode=NCL_CONFIG['md5_mode'],
        )

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            db_path = os.path.join(tmpdir, 'friendly38.db')
            state = PES2018ServerState(db_path=db_path, log_dir=tmpdir, local_ip='192.168.1.10')
            gate = PES2018GateServer(port=0, log_dir=tmpdir, state=state)
            disp = gate.dispatcher

            h_ip, a_ip, s_ip, tp_ip = '192.168.1.81', '192.168.1.82', '192.168.1.83', '192.168.1.84'
            disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 1, 'name': 'fr_home', 'npid': {'opt': b'frh81\x00'}}, client_ip=h_ip)
            disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 2, 'name': 'fr_away', 'npid': {'opt': b'fra82\x00'}}, client_ip=a_ip)
            disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 3, 'name': 'fr_spec', 'npid': {'opt': b'frs83\x00'}}, client_ip=s_ip)
            disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 4, 'name': 'tp_other', 'npid': {'opt': b'tpo84\x00'}}, client_ip=tp_ip)
            h_pid = disp.ip_to_pid[h_ip]
            a_pid = disp.ip_to_pid[a_ip]

            for ip in (h_ip, a_ip, s_ip):
                disp.handle_rpc({'msgid': 'CMD_JOIN_LOBBY', 'rqid': 5, 'lobby_id': 1}, client_ip=ip)
                disp.handle_rpc({'msgid': 'CMD_JOIN_BLOCK', 'rqid': 6, 'block_id': 1}, client_ip=ip)
            disp.handle_rpc({'msgid': 'CMD_JOIN_ONLINE_MODE', 'rqid': 7, 'online_mode': 'MULTI'}, client_ip=tp_ip)

            rid = disp.handle_rpc({
                'msgid': 'CMD_CREATEJOIN_ROOM', 'rqid': 10, 'name': 'Friendly Room 38', 'max_players': 2,
            }, client_ip=h_ip)['room_id']
            disp.handle_rpc({'msgid': 'CMD_JOIN_ROOM_NTL', 'rqid': 11, 'room_id': rid}, client_ip=a_ip)
            disp.handle_rpc({'msgid': 'CMD_REQWATCHL_ROOMPLAYERLIST_NTL', 'rqid': 12, 'room_id': rid}, client_ip=h_ip)
            rpl_no_guest = disp.handle_rpc({'msgid': 'CMD_REQWATCHL_ROOMPLAYERLIST_NTL', 'rqid': 13, 'room_id': rid}, client_ip=a_ip)
            self.assertEqual(rpl_no_guest['list_data'][0]['has_guest'], 'NO')
            self.assertNotIn('guest_info', rpl_no_guest['list_data'][0])
            self.assertLess(len(codec.encode_rpc_frame(rpl_no_guest, seq=13)), 700)

            for ip in (h_ip, a_ip, s_ip, tp_ip):
                disp.pop_pending_pushes(ip)

            # 1. Guest controller (CMD_SET_GUEST & CMD_LOST_GUEST)
            guest_payload = {
                'name': 'Guest_P2',
                'is_platform_guest': 'NO',
                'guest_xuid': 0,
                'guest_xuid_one': 'NotImplement',
                'guest_psn_user_id': {'account_id': 0, 'online_id': 'Guest_P2', 'is_valid_cache': 'NO'},
            }
            self.assertEqual(disp.handle_rpc({
                'msgid': 'CMD_SET_GUEST', 'rqid': 20, 'has_guestplayer': 'YES', 'guest_info': guest_payload,
            }, client_ip=h_ip)['result'], 'NOERR')
            away_guest_pushes = [m for m in disp.pop_pending_pushes(a_ip) if m['msgid'] == 'CMD_REQWATCHL_ROOMPLAYERLIST_NTL']
            self.assertTrue(away_guest_pushes)
            gp_item = away_guest_pushes[-1]['list_data'][0]
            self.assertEqual(gp_item['has_guest'], 'YES')
            self.assertEqual(gp_item['guest_info']['name'], 'Guest_P2')
            self.assertEqual(gp_item['guest_info']['guest_psn_user_id']['online_id'], 'Guest_P2')
            self.assertTrue(codec.decode_frame(codec.encode_rpc_frame(away_guest_pushes[-1], seq=20))['md5_valid'])

            # 2. Block live match list (CMD_REQWATCHL_BLOCK_MATCH_LIST & isolation from Team Play)
            bml0 = disp.handle_rpc({'msgid': 'CMD_REQWATCHL_BLOCK_MATCH_LIST', 'rqid': 30}, client_ip=s_ip)
            self.assertEqual(bml0['result'], 'NOERR')
            self.assertEqual(bml0['list_key_name'], 'room_id')
            self.assertEqual(bml0['list_num'], 0)

            disp.handle_rpc({'msgid': 'CMD_SET_GAMETEAM', 'rqid': 31, 'team_id': 109}, client_ip=h_ip)
            disp.handle_rpc({'msgid': 'CMD_SET_GAMETEAM', 'rqid': 32, 'team_id': 108}, client_ip=a_ip)
            disp.handle_rpc({'msgid': 'CMD_SET_GAMEMEMBER', 'rqid': 33}, client_ip=h_ip)
            spec_adds = [
                m for m in disp.pop_pending_pushes(s_ip)
                if m['msgid'] == 'CMD_REQWATCHL_BLOCK_MATCH_LIST' and m['list_type'] == 'ADD'
            ]
            self.assertEqual(len(spec_adds), 1)
            mitem = spec_adds[0]['list_data'][0]
            self.assertEqual(mitem['room_id'], rid)
            self.assertEqual(mitem['room_name'], 'Friendly Room 38')
            self.assertEqual(mitem['home']['pid'], h_pid)
            self.assertEqual(mitem['home']['team_id'], 109)
            self.assertEqual(mitem['away']['pid'], a_pid)
            self.assertEqual(mitem['away']['team_id'], 108)
            self.assertIn('score_1st', mitem['home']['score'])
            self.assertTrue(codec.decode_frame(codec.encode_rpc_frame(spec_adds[0], seq=33))['md5_valid'])

            disp.handle_rpc({'msgid': 'CMD_CHANGE_GAMEPHASE', 'rqid': 34, 'phase': 'PLAYING'}, client_ip=h_ip)
            spec_upd = [
                m for m in disp.pop_pending_pushes(s_ip)
                if m['msgid'] == 'CMD_REQWATCHL_BLOCK_MATCH_LIST' and m['list_type'] == 'UPDATE'
            ]
            self.assertTrue(spec_upd)
            self.assertEqual(spec_upd[-1]['list_data'][0]['game_phase'], 'PLAYING')

            # Team Play room starting must NOT leak into Friendly spectator's block match list
            tp_rid = disp.handle_rpc({
                'msgid': 'CMD_CREATEJOIN_ROOM', 'rqid': 35, 'name': 'TP Secret Room', 'max_players': 22,
            }, client_ip=tp_ip)['room_id']
            disp.handle_rpc({'msgid': 'CMD_SET_GAMEMEMBER', 'rqid': 36}, client_ip=tp_ip)
            self.assertGreater(tp_rid, 0)
            self.assertEqual(disp.pop_pending_pushes(s_ip), [])

            # 3. Friendly 1v1 match history persisted & deduplicated across both PS3s + block match DEL push
            disp.handle_rpc({
                'msgid': 'CMD_SEND_GAME_RESULT', 'rqid': 40,
                'home_score': 3, 'away_score': 1, 'home_score_1st': 2, 'home_score_2nd': 1,
                'away_score_1st': 0, 'away_score_2nd': 1, 'gameend_reason': 'NORMAL_END',
            }, client_ip=h_ip)
            disp.handle_rpc({
                'msgid': 'CMD_SEND_GAME_RESULT', 'rqid': 41,
                'home_score': 3, 'away_score': 1, 'home_score_1st': 2, 'home_score_2nd': 1,
                'away_score_1st': 0, 'away_score_2nd': 1, 'gameend_reason': 'NORMAL_END',
            }, client_ip=a_ip)
            spec_dels = [
                m for m in disp.pop_pending_pushes(s_ip)
                if m['msgid'] == 'CMD_REQWATCHL_BLOCK_MATCH_LIST' and m['list_type'] == 'DEL'
            ]
            self.assertEqual(len(spec_dels), 1)
            self.assertEqual(spec_dels[0]['list_data'][0]['room_id'], rid)

            # Stop watching block match list
            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_WATCHEND_LOBBY_MATCH_LIST', 'rqid': 42}, client_ip=s_ip)['result'], 'NOERR')
            disp.handle_rpc({'msgid': 'CMD_SET_GAMEMEMBER', 'rqid': 43}, client_ip=h_ip)
            self.assertEqual(disp.pop_pending_pushes(s_ip), [])

            # Verify exactly 1 deduplicated Friendly row in SQLite & persistence across reload
            conn = sqlite3.connect(db_path)
            try:
                cnt = conn.execute('SELECT COUNT(*) FROM friendly_match_history WHERE room_id = ?', (rid,)).fetchone()[0]
                self.assertEqual(cnt, 1)
            finally:
                conn.close()

            reloaded = FriendlyMatchManager(db_path=db_path)
            hist = reloaded.get_friendly_history(h_pid)
            self.assertEqual(len(hist), 1)
            self.assertEqual(hist[0]['home_score'], 3)
            self.assertEqual(hist[0]['away_score'], 1)
            self.assertEqual(hist[0]['has_guest_home'], 1)

            gs_h = disp.handle_rpc({'msgid': 'CMD_GET_GAME_SCORE', 'rqid': 44, 'pid': h_pid}, client_ip=h_ip)
            self.assertEqual(gs_h['team'], 109)
            self.assertEqual(gs_h['score']['score_1st'], 2)
            self.assertEqual(gs_h['score']['score_2nd'], 1)

            f_res = disp.handle_rpc({'msgid': 'CMD_GET_GAMERESULTS', 'rqid': 45, 'pid': h_pid, 'game_res_type': 'FRIENDLY'}, client_ip=h_ip)
            self.assertEqual(f_res['rlist_num'], 1)
            self.assertEqual(f_res['rlist'][0]['match_category'], 'FRIENDLY')
            self.assertEqual(f_res['rlist'][0]['team'], [109, 108])
            self.assertEqual(f_res['rlist'][0]['player'][0]['is_guest'], 'YES')
            self.assertTrue(codec.decode_frame(codec.encode_rpc_frame(f_res, seq=45))['md5_valid'])

            # Clear guest via CMD_LOST_GUEST
            disp.pop_pending_pushes(a_ip)
            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_LOST_GUEST', 'rqid': 46}, client_ip=h_ip)['result'], 'NOERR')
            away_lost = [m for m in disp.pop_pending_pushes(a_ip) if m['msgid'] == 'CMD_REQWATCHL_ROOMPLAYERLIST_NTL']
            self.assertTrue(away_lost)
            self.assertEqual(away_lost[-1]['list_data'][0]['has_guest'], 'NO')
            self.assertNotIn('guest_info', away_lost[-1]['list_data'][0])

            # 4. Random Selection Match Lottery (CMD_GET_RANDOMSELECTION_LOTTERY_LIST)
            lot1 = disp.handle_rpc({
                'msgid': 'CMD_GET_RANDOMSELECTION_LOTTERY_LIST', 'rqid': 50,
                'pid': h_pid, 'compe_id': 10, 'round_id': 1,
            }, client_ip=h_ip)
            self.assertEqual(lot1['result'], 'NOERR')
            self.assertEqual(lot1['gameplayer_list_num'], 23)
            self.assertEqual(len(lot1['gameplayer_list']), 23)
            self.assertEqual(len(set(lot1['gameplayer_list'])), 23)
            self.assertEqual(lot1['trade_num'], 4)
            self.assertTrue(all(isinstance(x, int) and x > 0 for x in lot1['gameplayer_list']))
            self.assertTrue(codec.decode_frame(codec.encode_rpc_frame(lot1, seq=50))['md5_valid'])

            lot2 = reloaded.get_random_selection_lottery(h_pid, compe_id=10, round_id=1)
            self.assertEqual(lot2['gameplayer_list'], lot1['gameplayer_list'])
            self.assertEqual(lot2['trade_num'], 4)

    def test_39_teamplay_guest_ch09_extra_flag_and_gamerelay_quality_check(self):
        import sqlite3
        import tempfile
        from config.config import NCL_CONFIG
        from core.gate_server import PES2018GateServer
        from core.server import PES2018ServerState
        from game.teamplay_manager import TeamPlayManager
        from network.gamerelay_server import parse_channel_chunks_ex
        from network.ncl_codec import NCLCodec

        codec = NCLCodec(
            blowfish_key=bytes.fromhex(NCL_CONFIG['blowfish_key_hex']),
            endian=NCL_CONFIG['blowfish_endian'],
            md5_mode=NCL_CONFIG['md5_mode'],
        )

        # 1. GameRelay Ch 0x09 Guest (extra_flag > 0) vs standard 1P (extra_flag == 0)
        room_map = {'10.39.0.1': 3900, '10.39.0.2': 3900}
        guest_map = {'10.39.0.1': True, '10.39.0.2': False}
        gr = GameRelayHandler(
            teamplay_room_lookup=room_map.get,
            guest_lookup=guest_map.get,
            enable_tick_thread=False,
        )
        try:
            sent = {}
            send_cb = lambda b, a: sent.setdefault(a, []).append(b)
            a1 = ('10.39.0.1', 46001)
            a2 = ('10.39.0.2', 46002)

            def hs(addr):
                gr.handle_packet(b'\x01\x02\x03\x04\x05\x06\x07', addr, send_cb)
                return decode_key_exchange_259b(sent.pop(addr)[0])

            def c2s(addr, key, pseq, chunk_bytes):
                gr.handle_packet(encode_state4_packet(encode_transport_body(pseq, chunk_bytes), key), addr, send_cb)

            def drain(addr, key):
                out = []
                for pkt in sent.pop(addr, []):
                    dec = decode_state4_packet(pkt, key)
                    self.assertIsNotNone(dec)
                    tp = parse_transport_body(dec[1])
                    self.assertIsNotNone(tp)
                    chunks, consumed = parse_channel_chunks_ex(tp[3])
                    self.assertEqual(consumed, len(tp[3]))
                    out.extend(chunks)
                return out

            k1, k2 = hs(a1), hs(a2)
            open_ch = encode_channel_chunk(0x01, 0, reliable_segments=[(0, [b'\x80\x05', b'\x80\x09'])])
            c2s(a1, k1, 0, open_ch)
            c2s(a2, k2, 0, open_ch)
            drain(a1, k1)
            drain(a2, k2)

            n1 = gr._sessions[a1].node_id
            n2 = gr._sessions[a2].node_id

            # Guest-enabled PS3 sends pre-prefixed byte0=(n1<<3)|1 (2nd controller slot 1) + 0xFB
            guest_pkt_slot1 = bytes([((n1 & 0x1F) << 3) | 1]) + b'\xfb'
            c2s(a1, k1, 1, encode_channel_chunk(0x09, 0, reliable_segments=[(0, [guest_pkt_slot1])]))
            for addr, key in ((a1, k1), (a2, k2)):
                got = [m for c in drain(addr, key) if c['ch'] == 0x09 for _, m in c['reliable']]
                self.assertEqual(got, [guest_pkt_slot1])

            # Guest-enabled PS3 sends slot 0: byte0=(n1<<3)|0 + 0xDF
            guest_pkt_slot0 = bytes([((n1 & 0x1F) << 3) | 0]) + b'\xdf'
            c2s(a1, k1, 2, encode_channel_chunk(0x09, 0, reliable_segments=[(1, [guest_pkt_slot0])]))
            for addr, key in ((a1, k1), (a2, k2)):
                got = [m for c in drain(addr, key) if c['ch'] == 0x09 for _, m in c['reliable']]
                self.assertEqual(got, [guest_pkt_slot0])

            # Standard 1-player PS3 sends raw 1-byte 0xFB -> server prepends (n2<<3)
            expected_1p = bytes([(n2 & 0x1F) << 3]) + b'\xfb'
            c2s(a2, k2, 1, encode_channel_chunk(0x09, 0, reliable_segments=[(0, [b'\xfb'])]))
            for addr, key in ((a1, k1), (a2, k2)):
                got = [m for c in drain(addr, key) if c['ch'] == 0x09 for _, m in c['reliable']]
                self.assertEqual(got, [expected_1p])
        finally:
            gr.stop()

        # 2. Dynamic GameRelay Quality Check + is_quality_bad + guest_lookup toggle
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            db_path = os.path.join(tmpdir, 'tp39.db')
            state = PES2018ServerState(db_path=db_path, log_dir=tmpdir, local_ip='192.168.1.10')
            gate = PES2018GateServer(port=0, log_dir=tmpdir, state=state)
            disp = gate.dispatcher

            p1_ip, p2_ip = '192.168.1.73', '192.168.1.74'
            disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 1, 'name': 'tp_q1', 'npid': {'opt': b'tq1id\x00'}}, client_ip=p1_ip)
            disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 2, 'name': 'tp_q2', 'npid': {'opt': b'tq2id\x00'}}, client_ip=p2_ip)
            disp.handle_rpc({'msgid': 'CMD_JOIN_ONLINE_MODE', 'rqid': 3, 'online_mode': 'MULTI'}, client_ip=p1_ip)
            disp.handle_rpc({'msgid': 'CMD_JOIN_ONLINE_MODE', 'rqid': 4, 'online_mode': 'MULTI'}, client_ip=p2_ip)
            p1_pid = disp.ip_to_pid[p1_ip]

            # Guest lookup toggles False -> True -> False
            self.assertFalse(disp.has_guest_for_ip(p1_ip))
            disp.handle_rpc({'msgid': 'CMD_SET_GUEST', 'rqid': 5, 'has_guestplayer': 'YES', 'guest_info': {'name': 'G2'}}, client_ip=p1_ip)
            self.assertTrue(disp.has_guest_for_ip(p1_ip))
            disp.handle_rpc({'msgid': 'CMD_LOST_GUEST', 'rqid': 6}, client_ip=p1_ip)
            self.assertFalse(disp.has_guest_for_ip(p1_ip))

            # Safe live-PS3 default keeps quality_check_data_list=[] (no unverified UDP 3479 probe)
            qc_safe = disp.handle_rpc({'msgid': 'CMD_GET_GAMERELAY_QUALITYCHECKLIST', 'rqid': 9}, client_ip=p1_ip)
            self.assertEqual(qc_safe['result'], 'NOERR')
            self.assertEqual(qc_safe['quality_check_data_num'], 0)
            self.assertEqual(qc_safe['quality_list_num'], 0)
            self.assertTrue(codec.decode_frame(codec.encode_rpc_frame(qc_safe, seq=9))['md5_valid'])

            # Opt-in probe mode advertises local GameRelay UDP 3479 with default cached entry
            disp.enable_gamerelay_quality_probe = True
            qc0 = disp.handle_rpc({'msgid': 'CMD_GET_GAMERELAY_QUALITYCHECKLIST', 'rqid': 10}, client_ip=p1_ip)
            self.assertEqual(qc0['result'], 'NOERR')
            self.assertEqual(qc0['quality_check_data_num'], 1)
            self.assertEqual(qc0['quality_check_data_list'][0]['port'], 3479)
            self.assertEqual(qc0['quality_check_data_list'][0]['grid'], 1)
            self.assertEqual(qc0['quality_threshold_1'], 150)
            self.assertEqual(qc0['quality_threshold_2'], 300)
            self.assertEqual(qc0['quality_list_num'], 1)
            self.assertTrue(codec.decode_frame(codec.encode_rpc_frame(qc0, seq=10))['md5_valid'])

            rid = disp.handle_rpc({
                'msgid': 'CMD_CREATEJOIN_ROOM', 'rqid': 11, 'name': 'TP Quality Room', 'max_players': 22,
            }, client_ip=p1_ip)['room_id']
            disp.handle_rpc({'msgid': 'CMD_JOIN_ROOM_NTL', 'rqid': 12, 'room_id': rid}, client_ip=p2_ip)

            # High latency (>300) persists and flips is_quality_bad='YES'
            self.assertEqual(disp.handle_rpc({
                'msgid': 'CMD_SET_GAMERELAY_QUALITY', 'rqid': 13,
                'quality_list': [{'gamerelay_index': 0, 'quality': 380, 'last_update': 1700000000}],
            }, client_ip=p1_ip)['result'], 'NOERR')

            qc1 = disp.handle_rpc({'msgid': 'CMD_GET_GAMERELAY_QUALITYCHECKLIST', 'rqid': 14}, client_ip=p1_ip)
            self.assertEqual(qc1['quality_list'][0]['quality'], 380)
            self.assertEqual(qc1['quality_list'][0]['last_update'], 1700000000)

            rpl_bad = disp.handle_rpc({'msgid': 'CMD_REQWATCHL_ROOMPLAYERLIST_NTL', 'rqid': 15, 'room_id': rid}, client_ip=p2_ip)
            by_pid = {p['pid']: p for p in rpl_bad['list_data']}
            self.assertEqual(by_pid[p1_pid]['is_quality_bad'], 'YES')

            # Low latency (<=300) restores is_quality_bad='NO'
            disp.handle_rpc({
                'msgid': 'CMD_SET_GAMERELAY_QUALITY', 'rqid': 16,
                'quality_list': [{'gamerelay_index': 0, 'quality': 35, 'last_update': 1700000100}],
            }, client_ip=p1_ip)
            rpl_ok = disp.handle_rpc({'msgid': 'CMD_REQWATCHL_ROOMPLAYERLIST_NTL', 'rqid': 17, 'room_id': rid}, client_ip=p2_ip)
            self.assertEqual({p['pid']: p for p in rpl_ok['list_data']}[p1_pid]['is_quality_bad'], 'NO')

            # CMD_SET_GAMERELAY_MATCH_QUALITY persists audit row
            self.assertEqual(disp.handle_rpc({
                'msgid': 'CMD_SET_GAMERELAY_MATCH_QUALITY', 'rqid': 18, 'match_quality': 42,
            }, client_ip=p1_ip)['result'], 'NOERR')

            reloaded = TeamPlayManager(db_path=db_path)
            self.assertEqual(reloaded.get_gamerelay_quality_list(p1_pid)[0]['quality'], 35)
            conn = sqlite3.connect(db_path)
            try:
                cnt = conn.execute(
                    'SELECT COUNT(*) FROM tp_gamerelay_match_quality WHERE pid = ? AND match_quality = ?',
                    (p1_pid, '42'),
                ).fetchone()[0]
                self.assertEqual(cnt, 1)
            finally:
                conn.close()

    def test_40_quickmatch_filters_condition_history_and_beginner_rating(self):
        import sqlite3
        import tempfile
        from core.gate_server import PES2018GateServer
        from core.server import PES2018ServerState
        from game.quickmatch_manager import QuickMatchManager

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            db_path = os.path.join(tmpdir, 'qm_full.db')
            state = PES2018ServerState(db_path=db_path, log_dir=tmpdir)
            gate = PES2018GateServer(port=0, log_dir=tmpdir, state=state)
            disp = gate.dispatcher
            codec = gate.ncl

            ip1, ip2, ip3 = '192.168.1.81', '192.168.1.82', '192.168.1.83'
            disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 1, 'name': 'qm_p1', 'npid': {'opt': b'q1id\x00'}}, client_ip=ip1)
            disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 2, 'name': 'qm_p2', 'npid': {'opt': b'q2id\x00'}}, client_ip=ip2)
            disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 3, 'name': 'qm_p3', 'npid': {'opt': b'q3id\x00'}}, client_ip=ip3)
            p1_pid, p2_pid, p3_pid = disp.ip_to_pid[ip1], disp.ip_to_pid[ip2], disp.ip_to_pid[ip3]

            # 1. Persistent CMD_SET_QUICKMATCHOPTION / CMD_GET_QUICKMATCHOPTION
            r_set = disp.handle_rpc({
                'msgid': 'CMD_SET_QUICKMATCHOPTION',
                'rqid': 10,
                'is_pass_level': 'YES',
                'rating_level': 'SIMILAR',
                'team_class': 'YES',
                'ping_level': 'PING_LEVEL_4',
                'is_team_power_lv': 'YES',
                'is_league': 'YES',
            }, client_ip=ip1)
            self.assertEqual(r_set['result'], 'NOERR')
            reloaded_qm = QuickMatchManager(db_path=db_path)
            opts_db = reloaded_qm.get_options(p1_pid)
            self.assertEqual(opts_db['is_pass_level'], 'YES')
            self.assertEqual(opts_db['rating_level'], 'SIMILAR')
            self.assertEqual(opts_db['ping_level'], 'PING_LEVEL_4')
            r_get = disp.handle_rpc({'msgid': 'CMD_GET_QUICKMATCHOPTION', 'rqid': 11}, client_ip=ip1)
            self.assertEqual(r_get['team_class'], 'YES')
            self.assertEqual(r_get['is_team_power_lv'], 'YES')
            self.assertEqual(r_get['is_league'], 'YES')
            self.assertTrue(codec.decode_frame(codec.encode_rpc_frame(r_get, seq=11))['md5_valid'])

            # Reset persisted options to NO so per-request filter tests stay isolated
            disp.handle_rpc({
                'msgid': 'CMD_SET_QUICKMATCHOPTION',
                'rqid': 12,
                'is_pass_level': 'NO',
                'rating_level': 'NO',
                'team_class': 'NO',
                'ping_level': 'NO',
                'is_team_power_lv': 'NO',
                'is_league': 'NO',
            }, client_ip=ip1)

            # 2. Pass level filter (strict on retry_num=0)
            disp.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 20, 'matching_type': 'OC_QUICK', 'is_pass_level': 'YES', 'pass_level': 'LV1', 'retry_num': 0}, client_ip=ip1)
            disp.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 21, 'matching_type': 'OC_QUICK', 'is_pass_level': 'YES', 'pass_level': 'LV3', 'retry_num': 0}, client_ip=ip2)
            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_WATCH_MATCHING', 'rqid': 22}, client_ip=ip1)['matching_state'], 'SEARCHING')
            disp.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 23, 'matching_type': 'OC_QUICK', 'is_pass_level': 'YES', 'pass_level': 'LV1', 'retry_num': 0}, client_ip=ip3)
            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_WATCH_MATCHING', 'rqid': 24}, client_ip=ip1)['matching_state'], 'FINISH')
            disp.handle_rpc({'msgid': 'CMD_CANCEL_MATCHING', 'rqid': 25}, client_ip=ip1)
            disp.handle_rpc({'msgid': 'CMD_CANCEL_MATCHING', 'rqid': 26}, client_ip=ip2)
            disp.handle_rpc({'msgid': 'CMD_CANCEL_MATCHING', 'rqid': 27}, client_ip=ip3)
            disp.pop_all_pending_pushes()

            # 3. Dynamic CMD_WATCH_MATCHING_CONDITION & rating_level progressive relaxation
            state.divisions.get_player_stats(p1_pid, 'qm_p1')
            state.divisions.get_player_stats(p2_pid, 'qm_p2')
            with state.divisions._connect() as conn:
                conn.execute('UPDATE division_seasons SET rating = 400 WHERE pid = ?', (p1_pid,))
                conn.execute('UPDATE division_seasons SET rating = 900 WHERE pid = ?', (p2_pid,))
                conn.commit()
            disp.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 30, 'matching_type': 'OC_QUICK', 'rating_level': 'SIMILAR', 'retry_num': 0}, client_ip=ip1)
            disp.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 31, 'matching_type': 'OC_QUICK', 'rating_level': 'NO', 'retry_num': 0}, client_ip=ip2)
            cond0 = disp.handle_rpc({'msgid': 'CMD_WATCH_MATCHING_CONDITION', 'rqid': 32}, client_ip=ip1)
            self.assertEqual((cond0['rating_min'], cond0['rating_max']), (250, 550))
            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_WATCH_MATCHING', 'rqid': 33}, client_ip=ip1)['matching_state'], 'SEARCHING')
            self.assertTrue(codec.decode_frame(codec.encode_rpc_frame(cond0, seq=32))['md5_valid'])

            disp.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 34, 'matching_type': 'OC_QUICK', 'rating_level': 'SIMILAR', 'retry_num': 1}, client_ip=ip1)
            cond1 = disp.handle_rpc({'msgid': 'CMD_WATCH_MATCHING_CONDITION', 'rqid': 35}, client_ip=ip1)
            self.assertEqual((cond1['rating_min'], cond1['rating_max']), (150, 650))
            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_WATCH_MATCHING', 'rqid': 36}, client_ip=ip1)['matching_state'], 'SEARCHING')

            disp.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 37, 'matching_type': 'OC_QUICK', 'rating_level': 'SIMILAR', 'retry_num': 3}, client_ip=ip1)
            cond3 = disp.handle_rpc({'msgid': 'CMD_WATCH_MATCHING_CONDITION', 'rqid': 38}, client_ip=ip1)
            self.assertEqual((cond3['rating_min'], cond3['rating_max']), (0, 9999))
            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_WATCH_MATCHING', 'rqid': 39}, client_ip=ip1)['matching_state'], 'FINISH')
            disp.handle_rpc({'msgid': 'CMD_CANCEL_MATCHING', 'rqid': 40}, client_ip=ip1)
            disp.handle_rpc({'msgid': 'CMD_CANCEL_MATCHING', 'rqid': 41}, client_ip=ip2)
            disp.pop_all_pending_pushes()

            # 3b. Real /EBOOT.ELF no-restriction default enums must match immediately on retry_num=0 (400 vs 900)
            disp.handle_rpc({
                'msgid': 'CMD_START_MATCHING', 'rqid': 390, 'matching_type': 'OC_QUICK',
                'rating_level': 'RATING_LEVEL_NONE', 'is_pass_level': 'PASS_LEVEL_NONE',
                'pass_level': 'PASS_LEVEL_ANY', 'ping_level': 'PING_LEVEL_NONE',
                'is_team_power_lv': 'TEAM_POWER_NONE', 'retry_num': 0,
            }, client_ip=ip1)
            cond_none = disp.handle_rpc({'msgid': 'CMD_WATCH_MATCHING_CONDITION', 'rqid': 391}, client_ip=ip1)
            self.assertEqual((cond_none['rating_min'], cond_none['rating_max']), (0, 9999))
            disp.handle_rpc({
                'msgid': 'CMD_START_MATCHING', 'rqid': 392, 'matching_type': 'OC_QUICK',
                'rating_level': 'RATING_LEVEL_NONE', 'is_pass_level': 'PASS_LEVEL_NONE',
                'pass_level': 'PASS_LEVEL_ANY', 'ping_level': 'PING_LEVEL_NONE',
                'is_team_power_lv': 'TEAM_POWER_NONE', 'retry_num': 0,
            }, client_ip=ip2)
            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_WATCH_MATCHING', 'rqid': 393}, client_ip=ip1)['matching_state'], 'FINISH')
            disp.handle_rpc({'msgid': 'CMD_CANCEL_MATCHING', 'rqid': 394}, client_ip=ip1)
            disp.handle_rpc({'msgid': 'CMD_CANCEL_MATCHING', 'rqid': 395}, client_ip=ip2)
            disp.pop_all_pending_pushes()

            # 4. Good reputation filter
            state.divisions.set_player_manner(p2_pid, 'C', name='qm_p2')
            state.divisions.set_player_manner(p3_pid, 'AAA', name='qm_p3')
            disp.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 42, 'matching_type': 'OC_QUICK', 'is_good_reputation': 'YES', 'retry_num': 0}, client_ip=ip1)
            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_WATCH_MATCHING_CONDITION', 'rqid': 43}, client_ip=ip1)['manner_min'], 'A')
            disp.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 44, 'matching_type': 'OC_QUICK', 'retry_num': 0}, client_ip=ip2)
            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_WATCH_MATCHING', 'rqid': 45}, client_ip=ip1)['matching_state'], 'SEARCHING')
            disp.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 46, 'matching_type': 'OC_QUICK', 'retry_num': 0}, client_ip=ip3)
            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_WATCH_MATCHING', 'rqid': 47}, client_ip=ip1)['matching_state'], 'FINISH')
            disp.handle_rpc({'msgid': 'CMD_CANCEL_MATCHING', 'rqid': 48}, client_ip=ip1)
            disp.handle_rpc({'msgid': 'CMD_CANCEL_MATCHING', 'rqid': 49}, client_ip=ip2)
            disp.handle_rpc({'msgid': 'CMD_CANCEL_MATCHING', 'rqid': 50}, client_ip=ip3)
            disp.pop_all_pending_pushes()

            # 5. Team power level & team class filters
            disp.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 51, 'matching_type': 'OC_QUICK', 'is_team_power_lv': 'YES', 'team_power_lv': 'TEAM_POWER_LV5', 'retry_num': 0}, client_ip=ip1)
            disp.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 52, 'matching_type': 'OC_QUICK', 'is_team_power_lv': 'YES', 'team_power_lv': 'TEAM_POWER_LV1', 'retry_num': 0}, client_ip=ip2)
            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_WATCH_MATCHING', 'rqid': 53}, client_ip=ip1)['matching_state'], 'SEARCHING')
            disp.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 54, 'matching_type': 'OC_QUICK', 'is_team_power_lv': 'YES', 'team_power_lv': 'TEAM_POWER_LV5', 'retry_num': 3}, client_ip=ip1)
            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_WATCH_MATCHING', 'rqid': 55}, client_ip=ip1)['matching_state'], 'SEARCHING')
            disp.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 56, 'matching_type': 'OC_QUICK', 'is_team_power_lv': 'YES', 'team_power_lv': 'TEAM_POWER_LV1', 'retry_num': 3}, client_ip=ip2)
            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_WATCH_MATCHING', 'rqid': 57}, client_ip=ip1)['matching_state'], 'FINISH')
            disp.handle_rpc({'msgid': 'CMD_CANCEL_MATCHING', 'rqid': 58}, client_ip=ip1)
            disp.handle_rpc({'msgid': 'CMD_CANCEL_MATCHING', 'rqid': 59}, client_ip=ip2)
            disp.pop_all_pending_pushes()

            disp.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 58, 'matching_type': 'OC_QUICK', 'use_team_class_type': 'YES', 'class_type': 'CLUB', 'retry_num': 0}, client_ip=ip1)
            disp.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 59, 'matching_type': 'OC_QUICK', 'use_team_class_type': 'YES', 'class_type': 'NATIONAL', 'retry_num': 0}, client_ip=ip2)
            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_WATCH_MATCHING', 'rqid': 60}, client_ip=ip1)['matching_state'], 'SEARCHING')
            disp.handle_rpc({'msgid': 'CMD_CANCEL_MATCHING', 'rqid': 61}, client_ip=ip1)
            disp.handle_rpc({'msgid': 'CMD_CANCEL_MATCHING', 'rqid': 62}, client_ip=ip2)
            disp.pop_all_pending_pushes()

            # 6. Ping level filter backed by measured GameRelay quality
            state.teamplay.set_gamerelay_quality(p2_pid, [{'gamerelay_index': 0, 'quality': 380, 'last_update': 1700000000}])
            disp.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 63, 'matching_type': 'OC_QUICK', 'ping_level': 'PING_LEVEL_5', 'retry_num': 0}, client_ip=ip1)
            disp.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 64, 'matching_type': 'OC_QUICK', 'ping_level': 'NO', 'retry_num': 0}, client_ip=ip2)
            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_WATCH_MATCHING', 'rqid': 65}, client_ip=ip1)['matching_state'], 'SEARCHING')
            state.teamplay.set_gamerelay_quality(p2_pid, [{'gamerelay_index': 0, 'quality': 25, 'last_update': 1700000100}])
            disp.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 66, 'matching_type': 'OC_QUICK', 'ping_level': 'PING_LEVEL_5', 'retry_num': 0}, client_ip=ip1)
            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_WATCH_MATCHING', 'rqid': 67}, client_ip=ip1)['matching_state'], 'FINISH')
            disp.pop_all_pending_pushes()

            # 7. OC_QUICK CMD_SEND_GAME_RESULT deduplication & isolation from division_match_history
            r_res1 = disp.handle_rpc({
                'msgid': 'CMD_SEND_GAME_RESULT', 'rqid': 70,
                'home_score': 3, 'away_score': 1,
                'home_team_id': 108, 'away_team_id': 101,
                'score': {'score_1st': [2, 0], 'score_2nd': [1, 1], 'score_ex1st': [0, 0], 'score_ex2nd': [0, 0], 'score_pk': [0, 0]},
                'gameend_reason': 'NORMAL_END',
            }, client_ip=ip1)
            r_res2 = disp.handle_rpc({
                'msgid': 'CMD_SEND_GAME_RESULT', 'rqid': 71,
                'home_score': 3, 'away_score': 1,
                'home_team_id': 108, 'away_team_id': 101,
                'gameend_reason': 'NORMAL_END',
            }, client_ip=ip2)
            self.assertEqual(r_res1['result'], 'NOERR')
            self.assertEqual(r_res2['result'], 'NOERR')

            hist_reloaded = reloaded_qm.get_quickmatch_history(p1_pid)
            self.assertEqual(len(hist_reloaded), 1)
            self.assertEqual(hist_reloaded[0]['home_score'], 3)
            self.assertEqual(hist_reloaded[0]['away_score'], 1)
            self.assertEqual(hist_reloaded[0]['home_score_1st'], 2)
            self.assertEqual(hist_reloaded[0]['home_score_2nd'], 1)

            r_gr = disp.handle_rpc({'msgid': 'CMD_GET_GAMERESULTS', 'rqid': 72, 'game_res_type': 'QUICKMATCH'}, client_ip=ip1)
            self.assertEqual(r_gr['rlist_num'], 1)
            self.assertEqual(r_gr['rlist'][0]['match_category'], 'QUICKMATCH')
            self.assertEqual(r_gr['rlist'][0]['score']['score_1st'], [2, 0])
            self.assertTrue(codec.decode_frame(codec.encode_rpc_frame(r_gr, seq=72))['md5_valid'])

            conn = sqlite3.connect(db_path)
            try:
                div_cnt = conn.execute('SELECT COUNT(*) FROM division_match_history WHERE pid IN (?, ?)', (p1_pid, p2_pid)).fetchone()[0]
                self.assertEqual(div_cnt, 0)
            finally:
                conn.close()

            # 8. CMD_GET_BEGINNERRATING forward-compatible handler
            r_br = disp.handle_rpc({'msgid': 'CMD_GET_BEGINNERRATING', 'rqid': 80}, client_ip=ip1)
            self.assertEqual(r_br['result'], 'NOERR')
            self.assertIsInstance(r_br['rating'], int)
            self.assertEqual(r_br['rating'], 400)
            self.assertEqual(r_br['is_beginner'], 'YES')
            self.assertTrue(codec.decode_frame(codec.encode_rpc_frame(r_br, seq=80))['md5_valid'])

    def test_41_online_divisions_often_used_herostats_and_trackrecord(self):
        import tempfile
        from core.gate_server import PES2018GateServer
        from core.server import PES2018ServerState
        from game.division_manager import OnlineDivisionManager

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            db_path = os.path.join(tmpdir, 'div_ext.db')
            state = PES2018ServerState(db_path=db_path, log_dir=tmpdir)
            gate = PES2018GateServer(port=0, log_dir=tmpdir, state=state)
            disp = gate.dispatcher
            codec = gate.ncl

            ip1, ip2 = '192.168.1.91', '192.168.1.92'
            disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 1, 'name': 'div_p1', 'npid': {'opt': b'd1id\x00'}}, client_ip=ip1)
            disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 2, 'name': 'div_p2', 'npid': {'opt': b'd2id\x00'}}, client_ip=ip2)
            p1_pid, p2_pid = disp.ip_to_pid[ip1], disp.ip_to_pid[ip2]

            # 3 Online Division matches: team 108 x2, team 109 x1 (last match 109 WIN)
            state.divisions.record_match_result(
                pid=p1_pid, player_name='div_p1', match_id=9001, opponent_pid=p2_pid, opponent_name='div_p2',
                my_side='HOME', home_score=1, away_score=2, my_team_id=108, enemy_team_id=101,
            )
            state.divisions.record_match_result(
                pid=p1_pid, player_name='div_p1', match_id=9002, opponent_pid=p2_pid, opponent_name='div_p2',
                my_side='HOME', home_score=1, away_score=1, my_team_id=108, enemy_team_id=101,
            )
            state.divisions.record_match_result(
                pid=p1_pid, player_name='div_p1', match_id=9003, opponent_pid=p2_pid, opponent_name='div_p2',
                my_side='HOME', home_score=3, away_score=0, my_team_id=109, enemy_team_id=101,
            )

            # 1 Quick Match WIN 2-0 (totals reflected in CMD_GET_HEROSTATS, isolated from often-used division teams)
            state.quickmatch.record_quickmatch_result(
                match_id=9101, matching_type='OC_QUICK',
                home_pid=p1_pid, home_name='div_p1', home_team_id=114,
                away_pid=p2_pid, away_name='div_p2', away_team_id=102,
                home_score=2, away_score=0,
            )

            # 1. CMD_GET_OFTEN_USED_TEAM_LIST
            r_often = disp.handle_rpc({'msgid': 'CMD_GET_OFTEN_USED_TEAM_LIST', 'rqid': 10}, client_ip=ip1)
            self.assertEqual(r_often['result'], 'NOERR')
            self.assertEqual(r_often['used_team_id_list'], [108, 109])
            self.assertEqual(r_often['used_team_id_list_num'], 2)
            self.assertEqual(r_often['last_used_team_id'], 109)
            self.assertTrue(codec.decode_frame(codec.encode_rpc_frame(r_often, seq=10))['md5_valid'])

            # 2. CMD_GET_HEROSTATS (exact 13 /EBOOT.ELF fields)
            r_hero = disp.handle_rpc({'msgid': 'CMD_GET_HEROSTATS', 'rqid': 11}, client_ip=ip1)
            self.assertEqual(r_hero['result'], 'NOERR')
            expected_keys = {
                'total_match_num', 'is_current_match_win', 'is_current_match_lose',
                'division_match_num', 'division_win_num',
                'myclub_division_match_num', 'myclub_division_win_num',
                'myclub_division_sim_match_num', 'myclub_division_sim_win_num',
                'total_win_num', 'total_lose_num', 'total_goal_num', 'total_lostgoal_num',
            }
            self.assertTrue(expected_keys.issubset(set(r_hero.keys())))
            self.assertEqual(r_hero['division_match_num'], 3)
            self.assertEqual(r_hero['division_win_num'], 1)
            self.assertEqual(r_hero['total_match_num'], 4)
            self.assertEqual(r_hero['total_win_num'], 2)
            self.assertEqual(r_hero['total_lose_num'], 1)
            self.assertEqual(r_hero['total_goal_num'], 7)
            self.assertEqual(r_hero['total_lostgoal_num'], 3)
            self.assertEqual(r_hero['is_current_match_win'], 'YES')
            self.assertEqual(r_hero['is_current_match_lose'], 'NO')
            self.assertTrue(codec.decode_frame(codec.encode_rpc_frame(r_hero, seq=11))['md5_valid'])

            # 3. CMD_SET_TRACKRECORD persistence across reload
            r_tr = disp.handle_rpc({'msgid': 'CMD_SET_TRACKRECORD', 'rqid': 12, 'best_streak': 7, 'tag': 'pro'}, client_ip=ip1)
            self.assertEqual(r_tr['result'], 'NOERR')
            self.assertTrue(codec.decode_frame(codec.encode_rpc_frame(r_tr, seq=12))['md5_valid'])
            reloaded_div = OnlineDivisionManager(db_path=db_path)
            tr_saved = reloaded_div.get_track_record(p1_pid)
            self.assertEqual(tr_saved['best_streak'], 7)
            self.assertEqual(tr_saved['tag'], 'pro')

    def test_42_online_competition_autoscheduler_admin_api_and_compev(self):
        import http.client
        import json
        import tempfile
        import threading
        import time
        from core.gate_server import PES2018GateServer
        from core.server import PES2018ServerState, create_server
        from game.competition_manager import OnlineCompetitionManager

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            db_path = os.path.join(tmpdir, 'comp_ext.db')
            state = PES2018ServerState(db_path=db_path, log_dir=tmpdir)
            gate = PES2018GateServer(port=0, log_dir=tmpdir, state=state)
            disp = gate.dispatcher
            codec = gate.ncl

            ip1, ip2 = '192.168.1.93', '192.168.1.94'
            disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 1, 'name': 'cp_p1', 'npid': {'opt': b'c1id\x00'}}, client_ip=ip1)
            disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 2, 'name': 'cp_p2', 'npid': {'opt': b'c2id\x00'}}, client_ip=ip2)
            p1_pid, p2_pid = disp.ip_to_pid[ip1], disp.ip_to_pid[ip2]

            # Join COMPLG compe_id=1 and record 1 Qualifying match
            disp.handle_rpc({'msgid': 'CMD_JOIN_COMPLG_MODE', 'rqid': 3}, client_ip=ip1)
            disp.handle_rpc({'msgid': 'CMD_JOIN_COMPLG_MODE', 'rqid': 4}, client_ip=ip2)
            disp.handle_rpc({'msgid': 'CMD_JOIN_COMPLG', 'rqid': 5, 'compe_id': 1}, client_ip=ip1)
            disp.handle_rpc({'msgid': 'CMD_JOIN_COMPLG', 'rqid': 6, 'compe_id': 1}, client_ip=ip2)
            state.competitions.record_match_result(
                compe_id=1, match_id=9501,
                home_pid=p1_pid, home_name='cp_p1', home_team_id=108, home_team_name='BARCELONA', home_rating=450,
                away_pid=p2_pid, away_name='cp_p2', away_team_id=109, away_team_name='REAL MADRID', away_rating=430,
                home_score=2, away_score=1,
            )
            disp.pop_all_pending_pushes()

            # Start Admin HTTP server on ephemeral port
            http_srv, _ = create_server(host='127.0.0.1', port=0, state=state)
            port = http_srv.server_address[1]
            t = threading.Thread(target=http_srv.serve_forever, daemon=True)
            t.start()
            try:
                def _http_json(method, path, body=None):
                    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
                    try:
                        payload = json.dumps(body).encode('utf-8') if body is not None else None
                        headers = {'Content-Type': 'application/json'} if body is not None else {}
                        conn.request(method, path, body=payload, headers=headers)
                        resp = conn.getresponse()
                        raw = resp.read().decode('utf-8')
                        return resp.status, json.loads(raw)
                    finally:
                        conn.close()

                # 1. GET /api/admin/competitions lists both complg & compev
                st_g, data_g = _http_json('GET', '/api/admin/competitions')
                self.assertEqual(st_g, 200)
                self.assertGreaterEqual(len(data_g['complg']), 1)
                self.assertGreaterEqual(len(data_g['compev']), 2)
                c1 = next(x for x in data_g['complg'] if x['compe_id'] == 1)
                self.assertEqual(c1['player_count'], 2)
                self.assertEqual(c1['match_count'], 1)

                # 2. update_schedule -> past match_end_time -> tick_scheduler auto-advances to Playoff
                past_ts = int(time.time()) - 10
                st_u, data_u = _http_json('POST', '/api/admin/competitions', {
                    'action': 'update_schedule', 'compe_id': 1, 'match_end_time': past_ts,
                })
                self.assertEqual(st_u, 200)
                self.assertEqual(data_u['competition']['match_end_time'], past_ts)

                st_t, data_t = _http_json('POST', '/api/admin/competitions', {
                    'action': 'tick_scheduler', 'max_qualifiers': 16,
                })
                self.assertEqual(st_t, 200)
                self.assertEqual(len(data_t['advanced']), 1)
                self.assertTrue(data_t['advanced'][0]['started'])
                pushes = disp.pop_all_pending_pushes()
                self.assertEqual(pushes[ip1][0]['msgid'], 'CMD_WATCH_COMPLG_END_PRE')
                self.assertEqual(pushes[ip1][0]['is_pre_end'], 'YES')
                self.assertEqual(pushes[ip2][0]['msgid'], 'CMD_WATCH_COMPLG_END_PRE')

                # 3. reset back to Qualifying, re-seed 2 players, and test direct advance_playoff
                st_r, data_r = _http_json('POST', '/api/admin/competitions', {'action': 'reset', 'compe_id': 1})
                self.assertEqual(st_r, 200)
                self.assertTrue(data_r['result']['reset'])
                self.assertEqual(state.competitions.get_is_pre_end(1), 'NO')

                disp.handle_rpc({'msgid': 'CMD_JOIN_COMPLG', 'rqid': 7, 'compe_id': 1}, client_ip=ip1)
                disp.handle_rpc({'msgid': 'CMD_JOIN_COMPLG', 'rqid': 8, 'compe_id': 1}, client_ip=ip2)
                st_a, data_a = _http_json('POST', '/api/admin/competitions', {'action': 'advance_playoff', 'compe_id': 1})
                self.assertEqual(st_a, 200)
                self.assertTrue(data_a['result']['started'])
            finally:
                http_srv.shutdown()
                http_srv.server_close()

            # 4. COMPEV (Event / Challenge Cup — all 10 RPCs + SQLite reload)
            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_JOIN_COMPEV_MODE', 'rqid': 20, 'compe_mode': 'ONLINE_CHALLENGE'}, client_ip=ip1)['result'], 'NOERR')
            r_list = disp.handle_rpc({'msgid': 'CMD_GET_COMPEV_LIST', 'rqid': 21, 'compe_mode': 'ONLINE_CHALLENGE'}, client_ip=ip1)
            self.assertEqual(r_list['result'], 'NOERR')
            self.assertGreaterEqual(r_list['compe_num'], 1)
            self.assertEqual(r_list['compe_list'][0]['compe_id'], 101)
            self.assertTrue(codec.decode_frame(codec.encode_rpc_frames(r_list, seq=21)[0])['md5_valid'])

            r_info = disp.handle_rpc({'msgid': 'CMD_GET_COMPEV_INFO', 'rqid': 22, 'compe_id': 101, 'compe_mode': 'ONLINE_CHALLENGE'}, client_ip=ip1)
            self.assertEqual(r_info['compe_data']['compe_info']['compe_id'], 101)
            self.assertEqual(r_info['compe_data']['clear_win_point'], 4)
            self.assertTrue(codec.decode_frame(codec.encode_rpc_frames(r_info, seq=22)[0])['md5_valid'])

            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_JOIN_COMPEV', 'rqid': 23, 'compe_id': 101, 'compe_mode': 'ONLINE_CHALLENGE'}, client_ip=ip1)['result'], 'NOERR')
            r_my = disp.handle_rpc({'msgid': 'CMD_GET_COMPEV_MYENTRY_COMPEID', 'rqid': 24, 'compe_mode': 'ONLINE_CHALLENGE'}, client_ip=ip1)
            self.assertEqual(r_my['compe_id'], 101)

            disp.handle_rpc({'msgid': 'CMD_SYNC_COMPEV_PROGRESS', 'rqid': 25, 'compe_mode': 'ONLINE_CHALLENGE', 'home_score': 2, 'away_score': 0, 'enemy_name': 'CPU1'}, client_ip=ip1)
            r_sync2 = disp.handle_rpc({'msgid': 'CMD_SYNC_COMPEV_PROGRESS', 'rqid': 26, 'compe_mode': 'ONLINE_CHALLENGE', 'home_score': 1, 'away_score': 0, 'enemy_name': 'CPU2'}, client_ip=ip1)
            self.assertEqual(r_sync2['compe_log']['status'], 'CLEARED')
            self.assertEqual(r_sync2['compe_log']['cleared_count'], 1)
            self.assertEqual(len(r_sync2['compe_log']['match_history']), 2)

            reloaded_comp = OnlineCompetitionManager(db_path=db_path)
            r_mm = disp.handle_rpc({'msgid': 'CMD_GET_COMPEV_MAINMENU_INFO', 'rqid': 27, 'compe_mode': 'ONLINE_CHALLENGE'}, client_ip=ip1)
            self.assertEqual(r_mm['compe_log']['status'], 'CLEARED')
            self.assertEqual(reloaded_comp.get_compev_mainmenu_info(p1_pid, 'ONLINE_CHALLENGE')['cleared_count'], 1)

            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_REENTRY_COMPEV', 'rqid': 28, 'compe_id': 101, 'compe_mode': 'ONLINE_CHALLENGE'}, client_ip=ip1)['result'], 'NOERR')
            r_mm2 = disp.handle_rpc({'msgid': 'CMD_GET_COMPEV_MAINMENU_INFO', 'rqid': 29, 'compe_mode': 'ONLINE_CHALLENGE'}, client_ip=ip1)
            self.assertEqual(r_mm2['compe_log']['status'], 'NOW_PLAY')
            self.assertEqual(r_mm2['compe_log']['match_history'], [])
            self.assertEqual(r_mm2['compe_log']['cleared_count'], 1)

            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_LEAVE_COMPEV', 'rqid': 30, 'compe_mode': 'ONLINE_CHALLENGE'}, client_ip=ip1)['result'], 'NOERR')
            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_GET_COMPEV_MYENTRY_COMPEID', 'rqid': 31, 'compe_mode': 'ONLINE_CHALLENGE'}, client_ip=ip1)['compe_id'], 0)
            self.assertEqual(disp.handle_rpc({'msgid': 'CMD_LEAVE_COMPEV_MODE', 'rqid': 32}, client_ip=ip1)['result'], 'NOERR')

    def test_43_psn_pid_binding_across_dynamic_ips_and_public_summary_api(self):
        import http.client
        import json
        import tempfile
        import threading
        from core.gate_server import PES2018GateServer
        from core.server import PES2018ServerState, create_server

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            db_path = os.path.join(tmpdir, 'vps_summary.db')
            state = PES2018ServerState(db_path=db_path, log_dir=tmpdir)
            gate = PES2018GateServer(port=0, log_dir=tmpdir, state=state)
            disp = gate.dispatcher

            # 1. Two distinct PSN IDs sharing the exact same public IP get distinct persistent PIDs
            ip_shared = '114.122.10.20'
            ip_new = '180.244.88.99'
            disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 1, 'name': 'vps_player_a', 'npid': {'opt': b'a1id\x00'}}, client_ip=ip_shared)
            pid_a1 = disp.ip_to_pid[ip_shared]
            self.assertEqual(pid_a1, 10020)

            disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 2, 'name': 'vps_player_b', 'npid': {'opt': b'b1id\x00'}}, client_ip=ip_shared)
            pid_b1 = disp.ip_to_pid[ip_shared]
            self.assertNotEqual(pid_a1, pid_b1)

            # 2. Same PSN ID reconnecting from a brand-new ISP IP keeps the EXACT same persistent PID
            disp.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 3, 'name': 'vps_player_a', 'npid': {'opt': b'a1id\x00'}}, client_ip=ip_new)
            pid_a2 = disp.ip_to_pid[ip_new]
            self.assertEqual(pid_a2, pid_a1)
            self.assertEqual(state.profiles.get_pid_by_psn('vps_player_a'), pid_a1)
            self.assertEqual(state.profiles.get_pid_by_psn('VPS_PLAYER_A'), pid_a1)

            # Seed activity across all 5 online modes
            state.divisions.record_match_result(
                pid=pid_a1, player_name='vps_player_a', match_id=7001,
                opponent_pid=pid_b1, opponent_name='vps_player_b',
                my_side='HOME', home_score=3, away_score=1, my_team_id=108, enemy_team_id=109,
            )
            state.quickmatch.record_quickmatch_result(
                match_id=7002, matching_type='OC_QUICK',
                home_pid=pid_a1, home_name='vps_player_a', home_team_id=108,
                away_pid=pid_b1, away_name='vps_player_b', away_team_id=109,
                home_score=2, away_score=0,
            )
            state.friendly.record_friendly_match(
                match_id=7003, room_id=101,
                home_pid=pid_a1, home_name='vps_player_a', home_team_id=108,
                away_pid=pid_b1, away_name='vps_player_b', away_team_id=109,
                home_score=1, away_score=1,
            )
            state.competitions.record_match_result(
                compe_id=1, match_id=7004,
                home_pid=pid_a1, home_name='vps_player_a', home_team_id=108, home_team_name='BARCELONA', home_rating=450,
                away_pid=pid_b1, away_name='vps_player_b', away_team_id=109, away_team_name='REAL MADRID', away_rating=420,
                home_score=4, away_score=2,
            )
            state.teamplay.set_position_rating(pid_a1, 'CF', 540)
            state.teamplay.set_role_rating(pid_a1, 'STRIKER', 515)
            state.teamplay.record_teamplay_match(
                room_id=202, match_id=7005, pid=pid_a1, player_name='vps_player_a',
                vs_com='NO', side='HOME', home_score=2, away_score=1,
            )

            # 3. Verify GET /api/public/summary returns all 5 modes & NEVER exposes client IPs
            http_srv, _ = create_server(host='127.0.0.1', port=0, state=state)
            port = http_srv.server_address[1]
            t = threading.Thread(target=http_srv.serve_forever, daemon=True)
            t.start()
            try:
                conn = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
                conn.request('GET', '/api/public/summary?q=vps_player_a&limit=10')
                resp = conn.getresponse()
                raw = resp.read().decode('utf-8')
                conn.close()

                self.assertEqual(resp.status, 200)
                self.assertNotIn(ip_shared, raw)
                self.assertNotIn(ip_new, raw)

                data = json.loads(raw)
                self.assertEqual(data['totals']['by_mode']['online_divisions'], 1)
                self.assertEqual(data['totals']['by_mode']['quick_match'], 1)
                self.assertEqual(data['totals']['by_mode']['friendly'], 1)
                self.assertEqual(data['totals']['by_mode']['online_competition'], 1)
                self.assertEqual(data['totals']['by_mode']['teamplay'], 1)
                self.assertEqual(data['totals']['total_matches'], 5)
                self.assertEqual(data['divisions_leaderboard'][0]['name'], 'vps_player_a')
                self.assertEqual(data['teamplay_leaderboard'][0]['best_position'], 'CF')
                self.assertEqual(data['teamplay_leaderboard'][0]['position_rating'], 540)
                self.assertEqual(len(data['recent_matches']), 5)
                self.assertIsNotNone(data['player_detail'])
                self.assertEqual(data['player_detail']['pid'], pid_a1)
                self.assertEqual(data['player_detail']['divisions']['wins'], 1)
                self.assertEqual(data['player_detail']['quickmatch']['wins'], 1)
                self.assertEqual(data['player_detail']['friendly']['draws'], 1)
                self.assertEqual(data['player_detail']['competition']['goals'], 4)
                self.assertEqual(data['player_detail']['teamplay']['matches'], 1)
            finally:
                http_srv.shutdown()
                http_srv.server_close()


if __name__ == '__main__':
    unittest.main(verbosity=2)
