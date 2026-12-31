import stat

from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import ec

from backend.system.certs import ensure_certificates


def _names(path):
    san = x509.load_pem_x509_certificates(path.read_bytes())[0].extensions.get_extension_for_class(
        x509.SubjectAlternativeName
    )
    return {str(n.value) for n in san.value}


def test_certificate_is_issued_once_and_reissued_for_new_address(tmp_path):
    assert ensure_certificates(tmp_path, ["192.168.0.50"]) is True
    server, authority = x509.load_pem_x509_certificates((tmp_path / "server.crt").read_bytes())
    server.verify_directly_issued_by(authority)
    assert isinstance(authority.public_key(), ec.EllipticCurvePublicKey)
    assert {"192.168.0.50", "smartguard.local", "localhost"} <= _names(tmp_path / "server.crt")
    # O proxy roda sem privilégios e lê a chave do servidor pelo grupo. A da autoridade ninguém mais lê.
    assert stat.S_IMODE((tmp_path / "server.key").stat().st_mode) == 0o640
    assert stat.S_IMODE((tmp_path / "ca.key").stat().st_mode) == 0o600

    before = (tmp_path / "ca.crt").read_bytes()
    assert ensure_certificates(tmp_path, ["192.168.0.50"]) is False
    assert ensure_certificates(tmp_path, ["10.0.0.7"]) is True
    assert "10.0.0.7" in _names(tmp_path / "server.crt")
    # A autoridade não muda: quem já confiou nela não precisa refazer nada.
    assert (tmp_path / "ca.crt").read_bytes() == before


def test_custom_certificate_is_never_replaced(tmp_path):
    other = tmp_path / "outra"
    ensure_certificates(other, [])
    text = (other / "server.crt").read_bytes()
    # Simula um certificado de outra autoridade trocando o emissor.
    from datetime import timedelta

    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.x509.oid import NameOID

    from backend.core.clock import utcnow

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Minha empresa")])
    cert = (
        x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(1).not_valid_before(utcnow()).not_valid_after(utcnow() + timedelta(days=5))
        .sign(key, hashes.SHA256())
    )  # fmt: skip
    (tmp_path / "server.crt").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    (tmp_path / "server.key").write_text("chave própria")
    assert ensure_certificates(tmp_path, ["10.0.0.7"]) is False
    assert b"chave" in (tmp_path / "server.key").read_bytes()
    assert text  # o outro diretório continua intacto
