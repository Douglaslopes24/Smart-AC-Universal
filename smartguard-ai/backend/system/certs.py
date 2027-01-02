"""Certificados HTTPS da instalação.

Na primeira execução é criada uma autoridade certificadora própria e um certificado para o servidor. Quem
instalar ``ca.crt`` no celular ou computador deixa de ver o aviso do navegador. Certificados próprios podem
substituir ``server.crt`` e ``server.key``: arquivos que não foram gerados aqui nunca são alterados.
"""

import ipaddress
import logging
import os
from datetime import timedelta
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from backend.core.clock import utcnow

logger = logging.getLogger(__name__)

_CA_NAME = "SmartGuard AI - autoridade local"
_CA_DAYS = 3650
# Celulares da Apple recusam certificados com mais de 825 dias.
_SERVER_DAYS = 800
_RENEW_BEFORE = timedelta(days=60)
DEFAULT_HOSTS = ("localhost", "smartguard", "smartguard.local", "127.0.0.1")


def _write(path: Path, data: bytes, mode: int) -> None:
    """Grava por troca de arquivo: uma queda de energia nunca deixa um certificado pela metade."""
    temporary = path.with_suffix(path.suffix + ".tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(descriptor, "wb") as file:
        file.write(data)
        file.flush()
        os.fsync(file.fileno())
    temporary.replace(path)


def _private_bytes(key: ec.EllipticCurvePrivateKey) -> bytes:
    return key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )


def _alt_names(hosts: list[str]) -> list[x509.GeneralName]:
    names: list[x509.GeneralName] = []
    for host in hosts:
        try:
            names.append(x509.IPAddress(ipaddress.ip_address(host)))
        except ValueError:
            names.append(x509.DNSName(host))
    return names


def _load_or_create_ca(directory: Path) -> tuple[x509.Certificate, ec.EllipticCurvePrivateKey]:
    cert_path, key_path = directory / "ca.crt", directory / "ca.key"
    if cert_path.exists() and key_path.exists():
        key = serialization.load_pem_private_key(key_path.read_bytes(), None)
        assert isinstance(key, ec.EllipticCurvePrivateKey)
        return x509.load_pem_x509_certificate(cert_path.read_bytes()), key
    key, now = ec.generate_private_key(ec.SECP256R1()), utcnow()
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, _CA_NAME)])
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=_CA_DAYS))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=False, content_commitment=False, key_encipherment=False,
                data_encipherment=False, key_agreement=False, key_cert_sign=True, crl_sign=True,
                encipher_only=False, decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .sign(key, hashes.SHA256())
    )  # fmt: skip
    _write(key_path, _private_bytes(key), 0o600)
    _write(cert_path, certificate.public_bytes(serialization.Encoding.PEM), 0o644)
    return certificate, key


def _still_good(certificate: x509.Certificate, hosts: list[str]) -> bool:
    if certificate.not_valid_after_utc - utcnow() < _RENEW_BEFORE:
        return False
    current = certificate.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    return set(_alt_names(hosts)) <= set(current)


def _share_with_proxy(key_path: Path) -> None:
    """O proxy roda sem privilégios e lê a chave pelo grupo."""
    if key_path.stat().st_mode & 0o040:
        return
    try:
        key_path.chmod(0o640)
    except PermissionError:
        logger.error("O proxy não consegue ler %s. Execute: chown 10001:10001 nesse arquivo", key_path)


def ensure_certificates(directory: Path, extra_hosts: list[str]) -> bool:
    """Garante um certificado válido. Devolve ``True`` quando um novo foi emitido."""
    directory.mkdir(parents=True, exist_ok=True)
    hosts = list(dict.fromkeys([*DEFAULT_HOSTS, *(h.strip() for h in extra_hosts if h.strip())]))
    cert_path, key_path = directory / "server.crt", directory / "server.key"
    if cert_path.exists() and key_path.exists():
        _share_with_proxy(key_path)
        current = x509.load_pem_x509_certificates(cert_path.read_bytes())[0]
        issued_here = current.issuer.rfc4514_string() == f"CN={_CA_NAME}"
        if not issued_here:
            if current.not_valid_after_utc - utcnow() < _RENEW_BEFORE:
                logger.warning("O certificado HTTPS próprio vence em %s", current.not_valid_after_utc.date())
            return False
        if _still_good(current, hosts):
            return False

    authority, authority_key = _load_or_create_ca(directory)
    key, now = ec.generate_private_key(ec.SECP256R1()), utcnow()
    certificate = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "SmartGuard AI")]))
        .issuer_name(authority.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=_SERVER_DAYS))
        .add_extension(x509.SubjectAlternativeName(_alt_names(hosts)), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(authority_key.public_key()), critical=False
        )
        .sign(authority_key, hashes.SHA256())
    )
    pem = serialization.Encoding.PEM
    _write(key_path, _private_bytes(key), 0o640)
    _write(cert_path, certificate.public_bytes(pem) + authority.public_bytes(pem), 0o644)
    logger.info("Certificado HTTPS emitido para: %s", ", ".join(hosts))
    return True
