from datetime import datetime, timedelta, timezone
from ipaddress import ip_address
from pathlib import Path
import socket
import sys

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID


def main() -> None:
    addresses = sys.argv[1:] or []
    hostname = socket.gethostname()
    names = {"localhost", hostname}
    ips = {ip_address("127.0.0.1")}
    for value in addresses:
        try:
            ips.add(ip_address(value))
        except ValueError:
            names.add(value)

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, hostname)])
    certificate = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(datetime.now(timezone.utc) - timedelta(minutes=1))
        .not_valid_after(datetime.now(timezone.utc) + timedelta(days=825))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(name) for name in sorted(names)] + [x509.IPAddress(ip) for ip in sorted(ips, key=str)]), critical=False)
        .sign(key, hashes.SHA256())
    )

    output_dir = Path(__file__).resolve().parent / "certs"
    output_dir.mkdir(exist_ok=True)
    (output_dir / "notepad-key.pem").write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()))
    (output_dir / "notepad-cert.pem").write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    print(f"Created {output_dir / 'notepad-cert.pem'}")
    print(f"Created {output_dir / 'notepad-key.pem'}")
    print("Certificate names:", ", ".join(sorted(names | {str(ip) for ip in ips})))


if __name__ == "__main__":
    main()
