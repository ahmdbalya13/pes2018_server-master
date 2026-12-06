"""
Inspect captured NCL gate frames and test candidate Blowfish keys.

Reads 'packet' events from logs/gate_12000_packets.jsonl, prints the NCL header, MD5 check
and 8-byte ECB blocks, compares blocks between packets, and tries each candidate key
(big- and little-endian), flagging plaintexts that look like NCL MessagePack. Useful to
confirm the key of another region's EBOOT (EU/JP).

    python tools/ncl_inspector.py --key-hex <HEX>
    python tools/ncl_inspector.py --key-str "<STRING>"
    python tools/ncl_inspector.py --keys-file keys.txt     # one key per line, 'hex:' prefix for hex
"""

import argparse
import hashlib
import json
import os
import sys
from typing import List

_ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT_DIR not in sys.path:
    sys.path.insert(0, _ROOT_DIR)

from network.ncl_codec import BlowfishCipher, NCLCodec, ncl_xor, try_extract_inner_msgpack


def probe_extra_md5_modes(wire: bytes, unxored: bytes) -> List[str]:
    """
    Try extra MD5 slice combinations when verify_ncl_md5 finds no match.

    Returns:
        Names of the combinations whose MD5 equals the header MD5.
    """
    expected = unxored[8:24]
    hits = []
    extra = {
        'unxored_header4_plus_cipher': unxored[:4] + unxored[24:],
        'unxored_seq4_plus_cipher': unxored[4:8] + unxored[24:],
        'wire_cipher_only': wire[24:],
        'wire_zeroed_md5': wire[:8] + (b'\x00' * 16) + wire[24:],
    }
    for name, buf in extra.items():
        if hashlib.md5(buf).digest() == expected:
            hits.append(name)
    return hits


def score_plaintext(pt: bytes) -> dict:
    """
    Score a decryption attempt.

    Returns:
        Dict with ASCII markers found (CMD_, msgid, ...), the decoded MessagePack (or None),
        the printable ratio, and 'promising' when any of these indicate a correct key.
    """
    markers = [b'CMD_', b'msgid', b'rqid', b'PES2018', b'SVRLIST', b'URLLIST', b'LOGIN']
    found_markers = [m.decode('ascii') for m in markers if m in pt]
    mp = try_extract_inner_msgpack(pt)
    printable_ratio = sum(1 for b in pt if 32 <= b <= 126 or b in (0, 9, 10, 13)) / max(len(pt), 1)
    return {
        'markers': found_markers,
        'msgpack': mp,
        'printable_ratio': round(printable_ratio, 3),
        'promising': bool(found_markers or mp or printable_ratio > 0.65),
    }


def load_packets(jsonl_path: str) -> List[dict]:
    """Return the 'packet' events (with full_hex) from a gate JSONL log; [] if the file is missing."""
    packets = []
    if not os.path.exists(jsonl_path):
        return packets
    with open(jsonl_path, 'r', encoding='utf-8') as f:
        for line in f:
            if not line.strip():
                continue
            rec = json.loads(line)
            if rec.get('event') == 'packet' and rec.get('full_hex'):
                packets.append(rec)
    return packets


def inspect_packets(jsonl_path: str, candidate_keys: List[tuple]):
    """
    Print the frame analysis and key test results.

    Args:
        jsonl_path: Gate log to read.
        candidate_keys: [(label, key_bytes), ...] to try against the first packet.
    """
    packets = load_packets(jsonl_path)
    if not packets:
        print(f"[NCL] No packet entries found in {jsonl_path}")
        return

    print(f"=== Konami NCL Gate:12000 Frame Inspector ({len(packets)} packets) ===\n")
    codec = NCLCodec()
    decoded_frames = []

    for idx, pkt in enumerate(packets):
        wire = bytes.fromhex(pkt['full_hex'])
        unx = ncl_xor(wire)
        info = codec.decode_frame(wire)
        decoded_frames.append(info)

        md5_desc = f"VALID ({info['md5_mode']})" if info['md5_valid'] else "UNMATCHED (salted or custom slice)"
        if not info['md5_valid']:
            extra_hits = probe_extra_md5_modes(wire, unx)
            if extra_hits:
                md5_desc = f"VALID ({', '.join(extra_hits)})"

        print(f"Packet #{idx} [{pkt.get('timestamp')}] from {pkt.get('client_ip')}:{pkt.get('client_port')}")
        print(f"  Wire Size   : {len(wire)} bytes")
        print(f"  NCL Header  : flags={info['flags_hex']}  payload_len={info['payload_len']}B  seq={info['seq']}")
        print(f"  Header MD5  : {info['header_md5_hex']} -> {md5_desc}")
        print(f"  8B Blocks   : {len(info['blocks_8b'])} blocks (ECB)")
        for b_idx, blk in enumerate(info['blocks_8b']):
            print(f"    Block [{b_idx:02d}] (offset {b_idx*8:03d}..{b_idx*8+7:03d}): {blk}")
        print()

    # Block-by-block comparison across packets to prove ECB & pinpoint dynamic blocks
    if len(decoded_frames) >= 2:
        print("=== 8-Byte Block Stability Comparison (Packet #0 vs Packet #1) ===")
        b0 = decoded_frames[0]['blocks_8b']
        b1 = decoded_frames[1]['blocks_8b']
        for i in range(min(len(b0), len(b1))):
            status = "CONSTANT" if b0[i] == b1[i] else "DYNAMIC (changed!)"
            print(f"  Block [{i:02d}]: {status} ({b0[i]}" + ("" if b0[i] == b1[i] else f" vs {b1[i]}") + ")")
        print()

    # Test any candidate Blowfish keys provided by user
    if candidate_keys:
        print(f"=== Testing {len(candidate_keys)} Candidate Blowfish Key(s) ===")
        sample_ct = bytes.fromhex(decoded_frames[0]['ciphertext_hex'])
        for label, key_bytes in candidate_keys:
            for endian in ('big', 'little'):
                try:
                    bf = BlowfishCipher(key_bytes, endian=endian)
                    pt = bf.decrypt_ecb(sample_ct)
                    sc = score_plaintext(pt)
                    tag = "MATCH!" if sc['promising'] else "no-match"
                    print(
                        f"  [{tag}] key={label} ({len(key_bytes)}B) endian={endian} "
                        f"printable={sc['printable_ratio']} markers={sc['markers']}"
                    )
                    if sc['promising']:
                        print(f"    Plaintext HEX  : {pt.hex()}")
                        print(f"    Plaintext ASCII: {pt.decode('utf-8', errors='replace')}")
                        if sc['msgpack']:
                            print(f"    MessagePack @{sc['msgpack'][0]}: {json.dumps(sc['msgpack'][1], default=str)}")
                except Exception as e:
                    print(f"  [ERROR] key={label} endian={endian}: {e}")


def main():
    """Parse the command line and run inspect_packets."""
    parser = argparse.ArgumentParser(description="Inspect Konami NCL Gate:12000 packets and test Blowfish keys")
    parser.add_argument('--file', default='logs/gate_12000_packets.jsonl', help="Path to gate_12000_packets.jsonl")
    parser.add_argument('--key-hex', help="Test a candidate Blowfish key given in hex")
    parser.add_argument('--key-str', help="Test a candidate Blowfish key given as UTF-8 string")
    parser.add_argument('--keys-file', help="File with candidate keys (one per line; prefix hex: for hex keys)")
    args = parser.parse_args()

    keys = []
    if args.key_hex:
        keys.append((f"hex:{args.key_hex[:16]}...", bytes.fromhex(args.key_hex.strip())))
    if args.key_str:
        keys.append((f"str:{args.key_str}", args.key_str.encode('utf-8')))
    if args.keys_file and os.path.exists(args.keys_file):
        with open(args.keys_file, 'r', encoding='utf-8') as f:
            for raw_line in f:
                line = raw_line.strip()
                if not line or line.startswith('#'):
                    continue
                if line.lower().startswith('hex:'):
                    h = line[4:].strip()
                    keys.append((f"hex:{h[:16]}...", bytes.fromhex(h)))
                else:
                    keys.append((f"str:{line}", line.encode('utf-8')))

    inspect_packets(args.file, keys)


if __name__ == '__main__':
    main()
