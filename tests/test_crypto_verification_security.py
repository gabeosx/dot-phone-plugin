"""IP certificate identities cannot be interpreted as wildcard DNS names."""

from datetime import UTC, datetime, timedelta
from ipaddress import ip_address

import pytest
from cryptography import x509
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.x509.verification import PolicyBuilder, Store


def test_ip_verification_requires_an_ip_identity():
    key = Ed25519PrivateKey.generate()
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "Synthetic trust root")])
    now = datetime.now(UTC)
    root = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(1)
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, None)
    )
    policy = PolicyBuilder().store(Store([root]))
    assert policy.build_server_verifier(x509.DNSName("fixture.example"))
    assert policy.build_server_verifier(x509.IPAddress(ip_address("192.0.2.1")))
    with pytest.raises(ValueError):
        policy.build_server_verifier(x509.DNSName("192.0.2.1"))
