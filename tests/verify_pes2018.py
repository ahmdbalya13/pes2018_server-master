"""
Regression tests for the PES 2018 (PS3) local server.

Run from the repository root:
    python -m unittest tests.verify_pes2018 -v

The NCL tests replay real PS3 frames captured on the rental LAN and check that the
replies decode with valid MD5 and the field types the EBOOT.ELF parser expects.
"""

import json
import logging
import os
import socket
import struct
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zlib

from config.config import GAME_CONFIG, NCL_CONFIG
from core.server import create_server
from game.lobby_manager import LobbyManager
from game.match_manager import MatchManager
from game.profile_store import PlayerProfileStore
from network.dns_server import LocalDNS, parse_dns_question
from network.ncl_codec import (
    BlowfishCipher,
    NCLCodec,
    msgpack_decode_one,
    msgpack_encode,
    pack_ncl_inner_payload,
    unpack_ncl_inner_payload,
)
from network.packet_decoder import PESPacketDecoder
from network.stun_server import STUNServer
from pes_analyzer import PES2018Stage1Analyzer


def build_dns_query(domain: str, qtype: int = 1, tx_id: int = 0x1234) -> bytes:
    """Build a minimal DNS query packet for domain."""
    header = struct.pack('!HHHHHH', tx_id, 0x0100, 1, 0, 0, 0)
    qname = b''.join(bytes([len(part)]) + part.encode('ascii') for part in domain.split('.')) + b'\x00'
    return header + qname + struct.pack('!HH', qtype, 1)


class TestPES2018Server(unittest.TestCase):
    """End-to-end checks for config, DNS, STUN, HTTP, NCL codec and the RPC dispatcher."""

    def test_config_is_pes2018_ps3(self):
        """Config targets PES 2018 on PS3 with Friendly Match enabled."""
        self.assertEqual(GAME_CONFIG['version'], '2018')
        self.assertEqual(GAME_CONFIG['platform'], 'PS3')
        self.assertTrue(GAME_CONFIG['modes_enabled']['friendly_match'])

    def test_dns_intercepts_pes2018_domains(self):
        """Konami/PES domains resolve to the local server IP."""
        dns = LocalDNS(target_ip='192.168.1.50', research_mode=False)
        for domain in ('pes18-ps3.konamionline.com', 'ntleu.service.konami.net', 'pes18-ps3-gate.cs.konami.net'):
            query = build_dns_query(domain, qtype=1)
            resp = dns.handle_packet(query, '192.168.1.101')
            self.assertGreater(len(resp), len(query))
            # Last 4 bytes of A-record response are the IPv4 address
            self.assertEqual(socket.inet_ntoa(resp[-4:]), '192.168.1.50')

    def test_packet_decoder_tls_and_stun(self):
        """Decoder recognises a TLS 1.0 ClientHello and a STUN packet."""
        dec = PESPacketDecoder()
        tls_hello = bytes.fromhex('16030100220100001e0303') + b'\x00' * 24
        res = dec.analyze_bytes(tls_hello)
        self.assertEqual(res['tls_version'], 'TLS 1.0')
        self.assertIn('TLS ClientHello', res['type'])

        stun_req = b'\x00\x01\x00\x00\x21\x12\xa4\x42' + b'\x00' * 12
        self.assertEqual(dec.analyze_bytes(stun_req)['type'], 'STUN')

    def test_ps3_real_stun_binding_response(self):
        """A real PS3 STUN request gets a 0x0101 reply with both mapped-address attributes."""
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
        """A 1v1 lobby rejects a third player and a friendly match can start."""
        lm = LobbyManager()
        lobby = lm.create_lobby('room1', 'G442 Friendly', mode='friendly', max_players=2)
        self.assertTrue(lobby.add_player('ps3_unit_1'))
        self.assertTrue(lobby.add_player('ps3_unit_2'))
        self.assertFalse(lobby.add_player('ps3_unit_3'))

        mm = MatchManager()
        mid = mm.create_match([{'player_id': 'ps3_unit_1'}, {'player_id': 'ps3_unit_2'}], mode='friendly')
        self.assertTrue(mm.start_match(mid))

    def test_sqlite_profile_store(self):
        """Profiles are saved, counted and exported to a backup file."""
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, 'rental.db')
            store = PlayerProfileStore(db_path=db_path)
            saved = store.upsert_profile('andi_g442', preferred_team='Real Madrid', formation='4-3-3', lineup={'GK': 'Navas'})
            self.assertEqual(saved['preferred_team'], 'Real Madrid')
            self.assertEqual(store.count_profiles(), 1)
            backup_file = store.backup_profiles(os.path.join(tmp, 'backup.json'))
            self.assertTrue(os.path.exists(backup_file))

    def test_http_server_endpoints(self):
        """Admin API, legacy lobby API, NTL GateInfo.php and VT088 info endpoints."""
        from core.server import PES2018ServerState, make_handler
        import io

        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, 'http_test.db')
            state = PES2018ServerState(db_path=db_path, log_dir=tmp)
            handler_cls = make_handler(state)

            def call_handler(method: str, path: str, body_dict=None, raw_body: bytes = None, content_type='application/json'):
                """Run one request through the handler in-process; returns (status, json_or_text)."""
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
                    """In-memory socket: requests are read from data, responses collected in _wfile."""

                    def __init__(self, data):
                        """Wrap the raw request bytes."""
                        self._rfile = io.BytesIO(data)
                        self._wfile = io.BytesIO()
                    def makefile(self, mode, *args, **kwargs):
                        """Return the read or write buffer, like socket.makefile."""
                        return self._rfile if 'r' in mode else self._wfile
                    def sendall(self, data):
                        """Collect response bytes."""
                        self._wfile.write(data)
                    def close(self):
                        """Nothing to release."""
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
            self.assertIn('G442 Playstation', info_text)

    def test_analyzer_report_generation(self):
        """The Stage 1 analyzer writes a report even with empty logs."""
        with tempfile.TemporaryDirectory() as tmp:
            analyzer = PES2018Stage1Analyzer(log_dir=tmp)
            out = os.path.join(tmp, 'report.txt')
            report = analyzer.generate_report(output_file=out)
            self.assertIn('PES 2018 (PS3)', report)
            self.assertTrue(os.path.exists(out))

    def test_blowfish_schneier_vectors(self):
        """Blowfish matches Schneier's published test vectors."""
        bf0 = BlowfishCipher(bytes.fromhex('0000000000000000'))
        ct0 = bf0.encrypt_ecb(bytes.fromhex('0000000000000000'))
        self.assertEqual(ct0.hex(), '4ef997456198dd78')
        self.assertEqual(bf0.decrypt_ecb(ct0), bytes.fromhex('0000000000000000'))

        bf1 = BlowfishCipher(bytes.fromhex('ffffffffffffffff'))
        ct1 = bf1.encrypt_ecb(bytes.fromhex('ffffffffffffffff'))
        self.assertEqual(ct1.hex(), '51866fd5b85ecb8a')
        self.assertEqual(bf1.decrypt_ecb(ct1), bytes.fromhex('ffffffffffffffff'))

    def test_ncl_codec_and_real_ps3_gate_packet(self):
        """A real PS3 gate frame decrypts to CMD_GET_SVRLIST and replies round-trip."""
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
        self.assertIsInstance(roundtrip['msgpack']['svrlist'][0], str)
        self.assertIn('192.168.1.10', roundtrip['msgpack']['svrlist'][0])

    def test_real_ps3_captured_handshake_and_online_flow(self):
        """Replay real PS3 frames, then a two-console room/lobby flow and the HTTP WEB_API."""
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

        with tempfile.TemporaryDirectory() as tmp:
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
                    self.assertTrue(all(isinstance(s, str) for s in resp['svrlist']))
                    joined_svrs = ' '.join(resp['svrlist'])
                    for role in ('GATE', 'ACCOUNT', 'MENU'):
                        self.assertIn(role, joined_svrs)
                elif expected_cmd == 'CMD_GET_URLLIST':
                    self.assertGreater(resp['url_num'], 0)
                    self.assertLessEqual(resp['url_num'], 15)
                    self.assertLess(len(reply_wire), 1024)
                    self.assertEqual(resp['url_num'], len(resp['ulist']))
                    self.assertTrue(all(isinstance(u, str) for u in resp['ulist']))
                    joined_urls = ' '.join(resp['ulist'])
                    for utype in ('EULA_PES', 'EULA_MYCLUB', 'HTTP_TEST', 'FLOW', 'AVATAR'):
                        self.assertIn(utype, joined_urls)
                elif expected_cmd == 'CMD_GET_SVRVERSION':
                    for key in ('version', 'patch_version', 'dlc_version', 'livedata_version', 'eula_version', 'eula_myclub_version'):
                        self.assertIsInstance(resp[key], str)
                    self.assertEqual(resp['version'], '1.00')
                    self.assertEqual(resp['livedata_version'], '0')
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

            r_cur = gate.dispatcher.handle_rpc({'msgid': 'CMD_SET_CURRENTPLAYER', 'rqid': 22}, client_ip='192.168.1.106')
            self.assertEqual(r_cur['key_size'], 0)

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
            self.assertIsInstance(r_rplist['list_data'][0]['npid']['opt'], list)
            self.assertIsInstance(r_rplist['list_data'][0]['xnaddr']['ab_enet'], list)
            wire_1p = gate.ncl.encode_rpc_frame(r_rplist, seq=1)
            self.assertGreater(len(wire_1p), 700)
            self.assertLess(len(wire_1p), 820)
            gate.dispatcher.pop_all_pending_pushes()

            r_blist = gate.dispatcher.handle_rpc({'msgid': 'CMD_GET_BLOCKLIST', 'rqid': 230}, client_ip='192.168.1.107')
            self.assertEqual(r_blist['count'], 1)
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

            # 2-player CMD_REQWATCHL_ROOMPLAYERLIST_NTL & in-room CMD_GET_SERVER_ENV must auto-compress (< 700B / < 350B)
            r_rplist_2p = gate.dispatcher.handle_rpc(
                {'msgid': 'CMD_REQWATCHL_ROOMPLAYERLIST_NTL', 'rqid': 75, 'room_id': r_room['room_id']},
                client_ip='192.168.1.107',
            )
            wire_2p = gate.ncl.encode_rpc_frame(r_rplist_2p, seq=75)
            self.assertLess(len(wire_2p), 700)
            self.assertEqual(gate.ncl.decode_frame(wire_2p)['msgpack']['list_num'], 2)

            r_env_room = gate.dispatcher.handle_rpc({'msgid': 'CMD_GET_SERVER_ENV', 'rqid': 76}, client_ip='192.168.1.107')
            self.assertIn('KeyExchangeEncryptionKey', r_env_room['proto_opt'])
            wire_env_room = gate.ncl.encode_rpc_frame(r_env_room, seq=76)
            self.assertLess(len(wire_env_room), 350)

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
                self.assertEqual(flow_data['dlcfile_list_count'], 0)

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


    def test_unhandled_rpc_is_logged_with_error_code(self):
        """Unknown msgids still get NOERR but are logged as NCL-001; verified simple commands are not."""
        from core.ncl_rpc_handlers import PES2018NCLDispatcher

        with tempfile.TemporaryDirectory() as tmp:
            dispatcher = PES2018NCLDispatcher(profiles=PlayerProfileStore(os.path.join(tmp, 'p.db')))
            with self.assertLogs('PES2018_NCL', level='WARNING') as captured:
                resp = dispatcher.handle_rpc({'msgid': 'CMD_SOMETHING_NEW', 'rqid': 9}, client_ip='192.168.1.106')
                dispatcher.handle_rpc({'msgid': 'CMD_SEND_HEARTBEAT', 'rqid': 10}, client_ip='192.168.1.106')
            self.assertEqual(resp['result'], 'NOERR')
            self.assertEqual(len(captured.records), 1)
            record = captured.records[0]
            self.assertEqual(record.error_code, 'NCL-001')
            self.assertIn('CMD_SOMETHING_NEW', record.getMessage())
            self.assertTrue(record.pathname.endswith('ncl_rpc_handlers.py'))
            self.assertEqual(record.funcName, 'handle_rpc')

    def test_client_report_commands_ack_and_log_content(self):
        """CMD_SEND_LOG / CMD_CHECK_CHEAT / CMD_CHECK_STRING (seen from a real PS3) get NOERR, no NCL-001, content logged."""
        from core.ncl_rpc_handlers import PES2018NCLDispatcher

        requests = [
            {'msgid': 'CMD_SEND_LOG', 'rqid': 482, 'client': 'NETCLIENT', 'svrtype': 'MENU', 'pid': 10035,
             'title': 'NetErr', 'log': b'line1\nline2'},
            {'msgid': 'CMD_CHECK_CHEAT', 'rqid': 486, 'client': 'NETCLIENT', 'svrtype': 'MENU', 'pid': 10035,
             'dlc_type': 0, 'dlc_version': 5, 'entry_check_sum': 1234, 'param_check_sum': 5678},
            {'msgid': 'CMD_CHECK_STRING', 'rqid': 496, 'client': 'NETCLIENT', 'svrtype': 'MENU', 'str': 'Room G442'},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            dispatcher = PES2018NCLDispatcher(profiles=PlayerProfileStore(os.path.join(tmp, 'p.db')))
            with self.assertLogs('PES2018_NCL', level='INFO') as captured:
                replies = [dispatcher.handle_rpc(req, client_ip='192.168.1.35') for req in requests]

        for req, resp in zip(requests, replies):
            # The EBOOT reply parsers read only msgid, rqid and result.
            self.assertEqual(resp, {'msgid': req['msgid'], 'rqid': req['rqid'], 'client': 'NETCLIENT', 'result': 'NOERR'})
        self.assertFalse([r for r in captured.records if getattr(r, 'error_code', None) == 'NCL-001'])
        text = '\n'.join(r.getMessage() for r in captured.records)
        self.assertIn("title='NetErr' log='line1\\nline2'", text)
        self.assertIn('param_check_sum=5678 entry_check_sum=1234', text)
        self.assertIn("str='Room G442'", text)

    def test_leave_online_mode_acks_and_leaves_quickmatch_queue(self):
        """CMD_LEAVE_ONLINE_MODE (seen from a real PS3) gets NOERR, no NCL-001, and drops the PS3 from the Quick Match queue."""
        from core.ncl_rpc_handlers import PES2018NCLDispatcher

        req = {'msgid': 'CMD_LEAVE_ONLINE_MODE', 'rqid': 662, 'client': 'NETCLIENT', 'svrtype': 'MENU',
               'pid': 10035, 'online_mode': 'FREE'}
        with tempfile.TemporaryDirectory() as tmp:
            dispatcher = PES2018NCLDispatcher(profiles=PlayerProfileStore(os.path.join(tmp, 'p.db')))
            dispatcher.handle_rpc({'msgid': 'CMD_SEND_HEARTBEAT', 'rqid': 1}, client_ip='192.168.1.35')
            pid = dispatcher.ip_to_pid['192.168.1.35']
            self.assertEqual(pid, 10035)
            dispatcher.quickmatch_queue.append(pid)
            with self.assertLogs('PES2018_NCL', level='INFO') as captured:
                resp = dispatcher.handle_rpc(req, client_ip='192.168.1.35')

        # The EBOOT reply parser reads only msgid, rqid and result.
        self.assertEqual(resp, {'msgid': 'CMD_LEAVE_ONLINE_MODE', 'rqid': 662, 'client': 'NETCLIENT', 'result': 'NOERR'})
        self.assertNotIn(pid, dispatcher.quickmatch_queue)
        self.assertFalse([r for r in captured.records if getattr(r, 'error_code', None) == 'NCL-001'])
        self.assertIn('left online mode FREE', '\n'.join(r.getMessage() for r in captured.records))

    # Decrypted NCL plaintext of a real zlib-compressed CMD_SEND_IPANDPORT_NTL
    # (PS3 192.168.1.35, 2026-12-06 08:49:09, rqid 435): inner header 0x000000e3 (227) 0x00000168 (360) 01.
    REAL_COMPRESSED_PLAINTEXT = (
        '000000e30000016801789ceb5c9a5b9c9e99b2cdd9d7253ed8d5cf25de33c0d1cf25c03f2824de2fc46749516166ca59'
        'c6cdcb8bcb8a4a2a0b5297f8bafa852e4bcec94ccd2b59e9e71ae2ece3e9ea17b23223bfb8243e3125a5e816835ed33a'
        '1023b5b8383e2d313733a792717971627c4a6249e21627175f47475fe77cc760200d01b6eb8a52d372522b32cb52c9d3'
        'bfa6283527b1323505976e06b86e474c60bb26af24273e2fb1241ee4b77302060cc6cb2af22026f9b72ececc4b645805'
        '24e2f3f37232f352195617e41795c038cb1393e253f3524ba63180c14a20172273874184010b00003761808600000000'
    )

    def assert_ps3_can_read_compressed_reply(self, reply):
        """Encode reply like the gate does, then read it the way the PS3 does: body_len first, then uncompressed_len."""
        codec = NCLCodec(
            blowfish_key=bytes.fromhex(NCL_CONFIG['blowfish_key_hex']),
            endian=NCL_CONFIG['blowfish_endian'],
            md5_mode=NCL_CONFIG['md5_mode'],
        )
        plain = bytes.fromhex(codec.decode_frame(codec.encode_rpc_frame(reply, seq=1))['decrypted_hex'])
        body_len, uncomp_len, flag = struct.unpack_from('>IIB', plain, 0)
        self.assertEqual(flag, 1)
        self.assertLessEqual(9 + body_len, len(plain))  # the PS3 must not read past the frame
        mp = zlib.decompress(plain[9:9 + body_len])
        self.assertEqual(len(mp), uncomp_len)
        self.assertEqual(msgpack_decode_one(mp, 0)[0]['msgid'], reply['msgid'])

    def test_compressed_inner_header_matches_ps3_order(self):
        """
        The PS3 writes and reads the inner header as (body_len, uncompressed_len, flag): EBOOT frame
        writer va=0x012637f0 and all 206 compressed PS3 frames of 2026-12-06. With the old swapped order
        the PS3 dropped the compressed CMD_GET_SERVER_ENV (09:56:03) and stalled until it gave up.
        """
        real = unpack_ncl_inner_payload(bytes.fromhex(self.REAL_COMPRESSED_PLAINTEXT))
        self.assertIsNotNone(real)
        self.assertEqual((real['body_len'], real['uncompressed_len'], real['compressed']), (227, 360, True))
        self.assertEqual(real['msgpack']['msgid'], 'CMD_SEND_IPANDPORT_NTL')
        self.assertEqual(real['msgpack']['rqid'], 435)

        mp = msgpack_encode({'msgid': 'CMD_TEST', 'rqid': 1, 'blob': 'x' * 900})
        packed = pack_ncl_inner_payload(mp, compress=True)
        body_len, uncomp_len, flag = struct.unpack_from('>IIB', packed, 0)
        self.assertEqual((body_len, uncomp_len, flag), (len(packed) - 9, len(mp), 1))
        self.assertEqual(unpack_ncl_inner_payload(packed)['msgpack']['blob'], 'x' * 900)

        raw = pack_ncl_inner_payload(mp, compress=False)
        self.assertEqual(struct.unpack_from('>IIB', raw, 0), (len(mp), len(mp), 0))

    def test_server_env_carries_p2p_key_after_join_online_mode(self):
        """
        A real PS3 asks CMD_GET_SERVER_ENV only at menu login and right after CMD_JOIN_ONLINE_MODE
        (2026-12-06 logs, rqid 785 and 800), never inside a room. The P2P key must be in the second
        reply, as on the community server, and gone again after leaving online mode or a new login.
        """
        from core.ncl_rpc_handlers import PES2018NCLDispatcher

        ip = '192.168.1.35'

        def server_env(dispatcher, rqid):
            resp = dispatcher.handle_rpc({'msgid': 'CMD_GET_SERVER_ENV', 'rqid': rqid}, client_ip=ip)
            self.assertEqual(resp['result'], 'NOERR')
            profiles = json.loads(resp['proto_opt'])
            keys = {name: (p.get('Domain') or {}).get('KeyExchangeEncryptionKey') for name, p in profiles.items()}
            return resp, keys

        with tempfile.TemporaryDirectory() as tmp:
            dispatcher = PES2018NCLDispatcher(profiles=PlayerProfileStore(os.path.join(tmp, 'p.db')))
            dispatcher.handle_rpc({'msgid': 'CMD_LOGIN', 'rqid': 769, 'username': '2733'}, client_ip=ip)
            _, keys_login = server_env(dispatcher, 785)
            self.assertTrue(all(k is None for k in keys_login.values()), keys_login)

            join = dispatcher.handle_rpc(
                {'msgid': 'CMD_JOIN_ONLINE_MODE', 'rqid': 796, 'client': 'NETCLIENT', 'pid': 10035,
                 'online_mode': 'FREE', 'patch_version': '1.05.02', 'dlc_version': '0.00', 'livedata_version': '0'},
                client_ip=ip,
            )
            self.assertEqual(join, {'msgid': 'CMD_JOIN_ONLINE_MODE', 'rqid': 796, 'client': 'NETCLIENT', 'result': 'NOERR'})
            resp_online, keys_online = server_env(dispatcher, 800)
            self.assertEqual(len(keys_online), 8)
            self.assertTrue(all(k == list(b'PESSERVERKEY2018') for k in keys_online.values()), keys_online)
            # Same size class as the community server's 296B compressed reply.
            self.assertLess(len(NCLCodec().encode_rpc_frame(resp_online, seq=1)), 350)
            self.assert_ps3_can_read_compressed_reply(resp_online)

            dispatcher.handle_rpc({'msgid': 'CMD_LEAVE_ONLINE_MODE', 'rqid': 801, 'online_mode': 'FREE'}, client_ip=ip)
            _, keys_left = server_env(dispatcher, 802)
            self.assertTrue(all(k is None for k in keys_left.values()), keys_left)

            dispatcher.handle_rpc({'msgid': 'CMD_JOIN_ONLINE_MODE', 'rqid': 803, 'online_mode': 'FREE'}, client_ip=ip)
            dispatcher.handle_rpc({'msgid': 'CMD_LOGIN', 'rqid': 804, 'username': '2733'}, client_ip=ip)
            _, keys_relogin = server_env(dispatcher, 805)
            self.assertTrue(all(k is None for k in keys_relogin.values()), keys_relogin)

    # Decrypted NCL plaintext of a real CMD_SET_GAMEENV (PS3 192.168.1.48, 2026-12-06 09:24:04, rqid 527).
    REAL_SET_GAMEENV_PLAINTEXT = (
        '000000ae000000af01789c258c4d0a82401840a3766d5a7422d10f137484b4a095f833ca57339339a3e40182ce51e6'
        '0f049da40b749a8c760fdee35d1e5c6698bc74c7083cf003537300c8b6294e98bca78b4e5685aa73da3840366dcc90'
        '0a3510f075db02e2f759c8694045f599a4d73ece4b9b5694752b6d6d80f7b70a399db728f66551df77e00d51c858f0'
        '5b2e5b7a36c7e246dc2e3fb8c24dd3119fb28ca442552a3c8ad9c090a3f2c747eb588661c31731f646b900'
    )

    def test_nested_raw_struct_is_kept_and_decodable(self):
        """A nested blob (game_env) decodes to RawStr: same lossy text as before, original bytes kept."""
        from network.ncl_codec import RawStr, decode_nested_map

        rpc = unpack_ncl_inner_payload(bytes.fromhex(self.REAL_SET_GAMEENV_PLAINTEXT))['msgpack']
        game_env = rpc['game_env']
        self.assertIsInstance(game_env, RawStr)
        self.assertIn('�', game_env)  # text value unchanged for logs/JSON
        self.assertEqual(decode_nested_map(game_env), {
            'cpuLevel': 'HARDEST', 'gametime': 10, 'injury': 'YES', 'ball_type': 19,
            'exGame': 'NO', 'pkOnOff': 'NO', 'substitution': 3, 'limitTime': 'MIDDLE',
        })
        # Re-encoding a RawStr writes the PS3's original bytes back.
        self.assertEqual(msgpack_decode_one(msgpack_encode(game_env))[0].raw, game_env.raw)
        # Valid UTF-8 strings stay plain str.
        self.assertIs(type(rpc['msgid']), str)

    def test_room_creation_echoes_full_game_env_and_side(self):
        """Replay of the flow that ended in LEAVE_ROOM VZLN128: full game_env pushed, side sent, NCL-002 logged."""
        from core.ncl_rpc_handlers import PES2018NCLDispatcher
        from network.ncl_codec import decode_nested_map

        ip = '192.168.1.48'
        set_gameenv = unpack_ncl_inner_payload(bytes.fromhex(self.REAL_SET_GAMEENV_PLAINTEXT))['msgpack']
        expected_env = decode_nested_map(set_gameenv['game_env'])
        with tempfile.TemporaryDirectory() as tmp:
            dispatcher = PES2018NCLDispatcher(profiles=PlayerProfileStore(os.path.join(tmp, 'p.db')))
            room = dispatcher.handle_rpc({
                'msgid': 'CMD_CREATEJOIN_ROOM', 'rqid': 526, 'svrtype': 'MENU', 'client': 'NETCLIENT',
                'name': 'Room gaming442_', 'match_type': 'OC_FREE', 'lang': 'US', 'max_players': 2,
                'is_invite_limit': 'NO', 'password': '', 'enable_guest': 'YES', 'vs_com': 'PL_VS_PL',
                'use_original_player': 'NO', 'is_anyplayers': 'NO', 'is_select_gk': 'NO',
                'auto_start_num': 0, 'game_rating_limit': 'NONE',
            }, client_ip=ip)
            dispatcher.pending_pushes.clear()

            with self.assertLogs('PES2018_NCL', level='INFO') as set_logs:
                dispatcher.handle_rpc(set_gameenv, client_ip=ip)
                logging.getLogger('PES2018_NCL').info('marker')  # assertLogs needs >= 1 record
            self.assertFalse([r for r in set_logs.records if r.levelno >= logging.WARNING])
            decide = [p for p in dispatcher.pending_pushes[ip] if p['msgid'] == 'CMD_WATCH_DECIDE_GAMEENV']
            self.assertEqual(len(decide), 1)
            self.assertEqual(decide[0]['game_env'], expected_env)

            plist = dispatcher.handle_rpc({'msgid': 'CMD_REQWATCHL_ROOMPLAYERLIST_NTL', 'rqid': 528,
                                           'room_id': room['room_id']}, client_ip=ip)
            self.assertEqual(plist['list_data'][0]['side'], 'HOME')
            self.assertEqual(plist['list_data'][0]['is_owner'], 'YES')
            item = dispatcher._build_roomlist_item(dispatcher.rooms[room['room_id']])
            self.assertEqual(item['gameenv'], expected_env)
            self.assertEqual(item['gamer'][0]['side'], 'HOME')

            with self.assertLogs('PES2018_NCL', level='WARNING') as captured:
                dispatcher.handle_rpc({'msgid': 'CMD_LEAVE_ROOM', 'rqid': 529, 'error_code': 'VZLN128'}, client_ip=ip)
        self.assertEqual([r.error_code for r in captured.records], ['NCL-002'])
        self.assertIn('VZLN128', captured.records[0].getMessage())

    # Decrypted NCL plaintext of a real CMD_SET_CURRENTPLAYER (PS3 192.168.1.48, 2026-12-06 10:06:05, rqid 18).
    # Its npid.opt is 'a0idps3' + 0x00; the old fixed default sent 'a5idps3' + 0x00 (the value of 192.168.1.35).
    REAL_SET_CURRENTPLAYER_48_PLAINTEXT = (
        '00000176000001df01789c4d8e414e233110453d5760cb8a1b8c800b44490ba2096ed449349a55c9d8456361978ded8e'
        'c29a0b8c341b9623c6a413081a3688bbb0e02c748005b5f8fa557afabf5ed9f6ad8db5564ffda3018c8b09f4a75555f0'
        'c9f1a8f7aba872b8d06aab8db3902e3de6a3824f17d268a4b4e2c5a43f1a76643682ea9be97811b0d68e565571302c39'
        'f0dec2cbe851e6c3e1c16126afd50b1b5db5678294c1f0c276aeb21249dcd5c26aaaf7f77721270c96ddaac6dacb3f8c'
        'b17fcea76bf15d2b1ff7d83260c4304375fd8d7dcc03791052ba861268c5f2bce974b95170846beed2d07a83b6fb3693'
        'b0f8b5e9448bc8d611cd2990037926d20d2f1f9491a00cc4245213ef790983f2271f95bdc17f71422e586140e9e82475'
        'f063e7a423e84211ac53d84ef90fdef1adb40a3084bff79fc4b926b5eac2aaa2372ef932a404d4d8c8de9d45416cbd71'
        '3311b42089ac7dbf6bfa3462ce9e3f9208658226496848cf93b6c8d6cac3a9360846c7f4fbf1ebb6e9606ff56ebe3700'
    )

    def test_room_creator_gets_own_room_and_real_npid(self):
        """
        Uji 4 (2026-12-06 10:06): PS3 .48 still left its new room with VZLN128. The creator watches the
        room list right before CMD_CREATEJOIN_ROOM and must get its own room as an ADD push (a joiner
        gets the UPDATE for the room it joins), and the room player list must carry its real npid.
        """
        from core.ncl_rpc_handlers import PES2018NCLDispatcher
        from network.ncl_codec import decode_nested_map

        ip = '192.168.1.48'
        set_current = unpack_ncl_inner_payload(bytes.fromhex(self.REAL_SET_CURRENTPLAYER_48_PLAINTEXT))
        self.assertIsNotNone(set_current)
        with tempfile.TemporaryDirectory() as tmp:
            dispatcher = PES2018NCLDispatcher(profiles=PlayerProfileStore(os.path.join(tmp, 'p.db')))
            dispatcher.handle_rpc(set_current['msgpack'], client_ip=ip)
            dispatcher.handle_rpc({'msgid': 'CMD_REQWATCHL_ROOMLIST', 'rqid': 52}, client_ip=ip)
            dispatcher.pending_pushes.clear()
            room = dispatcher.handle_rpc({
                'msgid': 'CMD_CREATEJOIN_ROOM', 'rqid': 55, 'name': 'Room gaming442_', 'match_type': 'OC_FREE',
                'lang': 'US', 'max_players': 2, 'password': '', 'vs_com': 'PL_VS_PL',
            }, client_ip=ip)

            own = [p for p in dispatcher.pending_pushes.get(ip, []) if p['msgid'] == 'CMD_REQWATCHL_ROOMLIST']
            self.assertEqual(len(own), 1)
            self.assertEqual((own[0]['rqid'], own[0]['list_type'], own[0]['list_num']), (52, 'ADD', 1))
            self.assertEqual(own[0]['list_data'][0]['room_id'], room['room_id'])

            plist = dispatcher.handle_rpc({'msgid': 'CMD_REQWATCHL_ROOMPLAYERLIST_NTL', 'rqid': 57,
                                           'room_id': room['room_id']}, client_ip=ip)
        npid = plist['list_data'][0]['npid']
        self.assertEqual(npid['opt'], list(b'a0idps3\x00'))
        self.assertEqual(npid['handler'], {'data': 'gaming442_', 'term': 0, 'dummy': [0, 0, 0]})
        self.assertEqual(npid['reserved'], [1, 0, 0, 0, 0, 0, 0, 0])

        # On the wire npid is a nested blob; the PS3 must read back exactly its own value.
        codec = NCLCodec(
            blowfish_key=bytes.fromhex(NCL_CONFIG['blowfish_key_hex']),
            endian=NCL_CONFIG['blowfish_endian'],
            md5_mode=NCL_CONFIG['md5_mode'],
        )
        wire_item = codec.decode_frame(codec.encode_rpc_frame(plist, seq=57))['msgpack']['list_data'][0]
        wire_item = decode_nested_map(wire_item)  # each list item is itself a nested blob
        wire_npid = decode_nested_map(wire_item['npid'])
        self.assertEqual(wire_npid['opt'], list(b'a0idps3\x00'))
        self.assertEqual(decode_nested_map(wire_npid['handler'])['data'], 'gaming442_')

    def test_quick_match_pushes_found_to_both_ps3s(self):
        """CMD_WATCH_MATCHING is a push: both queued PS3s must be told, each with its own START_MATCHING rqid."""
        from core.ncl_rpc_handlers import PES2018NCLDispatcher

        with tempfile.TemporaryDirectory() as tmp:
            dispatcher = PES2018NCLDispatcher(profiles=PlayerProfileStore(os.path.join(tmp, 'p.db')))
            first = dispatcher.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 40, 'matching_type': 'FREE'},
                                          client_ip='192.168.1.48')
            self.assertEqual(first['result'], 'NOERR')
            self.assertEqual(dispatcher.pop_all_pending_pushes(), {})
            dispatcher.handle_rpc({'msgid': 'CMD_START_MATCHING', 'rqid': 77, 'matching_type': 'FREE'},
                                  client_ip='192.168.1.35')
            pushes = dispatcher.pop_all_pending_pushes()
            for ip, own_rqid in (('192.168.1.48', 40), ('192.168.1.35', 77)):
                (push,) = pushes[ip]
                self.assertEqual((push['msgid'], push['rqid'], push['player_num']), ('CMD_WATCH_MATCHING', own_rqid, 2))
                self.assertEqual([(m['pid'], m['is_owner'], m['side']) for m in push['member']],
                                 [(10048, 'YES', 'HOME'), (10035, 'NO', 'AWAY')])
                self.assert_ps3_can_read_compressed_reply(push)
            result = dispatcher.handle_rpc({'msgid': 'CMD_SEND_MATCHING_RESULT', 'rqid': 78, 'error_code': '',
                                            'vs_member': {'pid': 10048}}, client_ip='192.168.1.35')
            self.assertEqual(result['result'], 'NOERR')
            blocks = dispatcher.handle_rpc({'msgid': 'CMD_REQWATCHL_BLOCK_MATCH_LIST', 'rqid': 79},
                                           client_ip='192.168.1.35')
            self.assertEqual((blocks['list_num'], blocks['list_data']), (0, []))

    def test_player_list_of_deleted_room_is_empty(self):
        """Uji 5 (10:19:54): after room 101 was deleted, PS3 .35 polled it and was listed as its only member."""
        from core.ncl_rpc_handlers import PES2018NCLDispatcher

        with tempfile.TemporaryDirectory() as tmp:
            dispatcher = PES2018NCLDispatcher(profiles=PlayerProfileStore(os.path.join(tmp, 'p.db')))
            room = dispatcher.handle_rpc({'msgid': 'CMD_CREATEJOIN_ROOM', 'rqid': 156, 'name': 'Room gaming442_',
                                          'max_players': 2}, client_ip='192.168.1.48')
            dispatcher.handle_rpc({'msgid': 'CMD_LEAVE_ROOM', 'rqid': 166, 'error_code': ''}, client_ip='192.168.1.48')
            self.assertNotIn(room['room_id'], dispatcher.rooms)
            resp = dispatcher.handle_rpc({'msgid': 'CMD_REQWATCHL_ROOMPLAYERLIST_NTL', 'rqid': 107,
                                          'room_id': room['room_id']}, client_ip='192.168.1.35')
        self.assertEqual((resp['result'], resp['list_num'], resp['list_data']), ('NOERR', 0, []))

    def test_log_format_records_code_and_location(self):
        """setup_logging's filter adds the error code and 'file:line func()' location."""
        from config.logging_setup import LOG_FORMAT, _ContextFilter, log_error

        log = logging.getLogger('PES2018_TEST_FORMAT')
        with self.assertLogs(log, level='WARNING') as captured:
            log_error(log, 'DNS-001', "bad packet from %s", '1.2.3.4', level=logging.WARNING)
        record = captured.records[0]
        _ContextFilter().filter(record)
        line = logging.Formatter(LOG_FORMAT).format(record)
        self.assertIn('[DNS-001]', line)
        self.assertIn('tests/verify_pes2018.py:', line)
        self.assertIn('test_log_format_records_code_and_location()', line)


if __name__ == '__main__':
    unittest.main(verbosity=2)
