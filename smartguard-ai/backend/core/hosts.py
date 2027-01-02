"""Endereços de rede digitados por quem configura o sistema."""

import ipaddress
import re

# Nomes internos do SmartGuard. Um equipamento apontando para eles seria um caminho para dentro do sistema.
_INTERNAL = {
    "localhost", "api", "web", "postgres", "redis", "go2rtc", "mqtt", "monitor", "cameras", "recorder",
    "vision", "engine", "notifier", "integrations", "discovery", "init", "host.docker.internal",
}  # fmt: skip


class InvalidAddressError(ValueError):
    """O motivo, em palavras para quem digitou."""


def check_host(host: str, what: str = "uma câmera") -> str:
    """Valida o IP ou o nome de um equipamento e recusa destinos que não podem ser ``what``."""
    host = host.strip().strip("[]").lower()
    if not host or len(host) > 253 or re.search(r"[\s/@?#\\]", host):
        raise InvalidAddressError("Informe o IP ou o nome do equipamento.")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if host in _INTERNAL or host.endswith(".localhost"):
            raise InvalidAddressError(f"Este endereço é do próprio servidor, e não de {what}.") from None
        if re.fullmatch(r"[\d.]+", host):
            raise InvalidAddressError("Endereço IP incompleto ou inválido.") from None
        if not re.fullmatch(r"[a-z0-9]([a-z0-9._-]*[a-z0-9])?", host):
            raise InvalidAddressError("Nome de equipamento inválido.") from None
        return host
    if address.is_loopback or address.is_unspecified or address.is_link_local or address.is_multicast:
        raise InvalidAddressError(f"Este endereço não pode ser de {what}.")
    return str(address)
