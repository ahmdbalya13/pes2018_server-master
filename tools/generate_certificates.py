"""
Generate a self-signed TLS certificate for the optional `core/server.py --gate-tls` mode.

    python tools/generate_certificates.py      # writes certs/server.crt and certs/server.key

The key is created locally and must never be committed (certs/ is in .gitignore).
Requires pyOpenSSL.
"""

from pathlib import Path

from OpenSSL import crypto


def generate_certificates(cert_dir: Path):
    """
    Generate a self-signed RSA-2048 certificate (valid 3 years) with SANs for the Konami domains.

    Args:
        cert_dir: Output directory; server.crt and server.key are (over)written there.
    """
    key = crypto.PKey()
    key.generate_key(crypto.TYPE_RSA, 2048)

    cert = crypto.X509()
    cert.set_version(2)  # X509 v3 for SAN extension
    cert.get_subject().C = "ID"
    cert.get_subject().ST = "Local"
    cert.get_subject().L = "G442 Playstation"
    cert.get_subject().O = "G442 PES 2018 PS3 Server"
    cert.get_subject().OU = "Local LAN"
    cert.get_subject().CN = "pes18-ps3.konamionline.com"
    cert.set_serial_number(2018)
    cert.gmtime_adj_notBefore(0)
    cert.gmtime_adj_notAfter(365 * 24 * 60 * 60 * 3)
    cert.set_issuer(cert.get_subject())
    cert.set_pubkey(key)

    san_list = [
        b"DNS:pes18-ps3.konamionline.com",
        b"DNS:*.konamionline.com",
        b"DNS:*.cs.konami.net",
        b"DNS:*.service.konami.net",
        b"DNS:*.konami.net",
        b"DNS:localhost",
    ]
    cert.add_extensions([
        crypto.X509Extension(b"subjectAltName", False, b", ".join(san_list))
    ])
    cert.sign(key, 'sha256')

    cert_dir.mkdir(parents=True, exist_ok=True)
    cert_file = cert_dir / "server.crt"
    key_file = cert_dir / "server.key"

    with open(cert_file, "wb") as f:
        f.write(crypto.dump_certificate(crypto.FILETYPE_PEM, cert))
    with open(key_file, "wb") as f:
        f.write(crypto.dump_privatekey(crypto.FILETYPE_PEM, key))

    print(f"PES 2018 PS3 certificates generated at {cert_dir}")


if __name__ == "__main__":
    generate_certificates(Path("certs"))
