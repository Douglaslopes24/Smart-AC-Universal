"""Endereços de câmera: validação, separação de credenciais e exibição sem segredos."""

import ipaddress
import re
from urllib.parse import quote, unquote, urlsplit, urlunsplit

SCHEMES = ("rtsp", "rtsps", "http", "https")
MASK = "•••"

# Nomes internos do SmartGuard. Uma "câmera" apontando para eles seria um caminho para dentro do sistema.
_INTERNAL_HOSTS = {
    "localhost", "api", "web", "postgres", "redis", "go2rtc", "mqtt", "monitor", "cameras", "recorder",
    "vision", "engine", "notifier", "integrations", "discovery", "init", "host.docker.internal",
}  # fmt: skip
_SECRET_PARAM = re.compile(r"(?i)((?:^|[?&/;_])(?:password|passwd|pass|pwd|senha|token|key|auth)=)([^&/;?]*)")


class InvalidUrlError(ValueError):
    pass


def check_host(host: str) -> str:
    """Valida um endereço de rede e recusa destinos que não podem ser uma câmera."""
    host = host.strip().strip("[]").lower()
    if not host or len(host) > 253 or re.search(r"[\s/@?#\\]", host):
        raise InvalidUrlError("Informe o IP ou o nome do equipamento.")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if host in _INTERNAL_HOSTS or host.endswith(".localhost"):
            raise InvalidUrlError("Este endereço é do próprio servidor, e não de uma câmera.") from None
        if re.fullmatch(r"[\d.]+", host):
            raise InvalidUrlError("Endereço IP incompleto ou inválido.") from None
        if not re.fullmatch(r"[a-z0-9]([a-z0-9._-]*[a-z0-9])?", host):
            raise InvalidUrlError("Nome de equipamento inválido.") from None
        return host
    if address.is_loopback or address.is_unspecified or address.is_link_local or address.is_multicast:
        raise InvalidUrlError("Este endereço não pode ser de uma câmera.")
    return str(address)


def parse(url: str) -> tuple[str, str, str]:
    """Valida e separa: ``(endereço sem credenciais, usuário, senha)``."""
    url = url.strip()
    if any(ord(ch) < 33 for ch in url) or "#" in url:
        # "#" abre opções internas do go2rtc, que não devem vir de fora.
        raise InvalidUrlError("O endereço tem espaços ou caracteres não permitidos.")
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise InvalidUrlError("Endereço inválido. Confira o IP e a porta.") from exc
    if parts.scheme.lower() not in SCHEMES:
        raise InvalidUrlError("Use um endereço que comece com rtsp://, rtsps://, http:// ou https://.")
    if not parts.hostname:
        raise InvalidUrlError("Falta o IP ou o nome da câmera no endereço.")
    host = check_host(parts.hostname)
    netloc = f"[{host}]" if ":" in host else host
    if port:
        netloc += f":{port}"
    clean = urlunsplit((parts.scheme.lower(), netloc, parts.path, parts.query, ""))
    return clean, unquote(parts.username or ""), unquote(parts.password or "")


def join(url: str, username: str = "", password: str = "") -> str:
    """Endereço completo, para uso interno. Nunca deve ir para a tela nem para o log."""
    if not username and not password:
        return url
    parts = urlsplit(url)
    credentials = quote(username, safe="") + (f":{quote(password, safe='')}" if password else "")
    return urlunsplit((parts.scheme, f"{credentials}@{parts.netloc}", parts.path, parts.query, ""))


def display(url: str) -> str:
    """Endereço para mostrar na tela, com segredos escondidos."""
    parts = urlsplit(url)
    netloc = parts.netloc.rsplit("@", 1)[-1]
    text = urlunsplit((parts.scheme, netloc, parts.path, parts.query, ""))
    return _SECRET_PARAM.sub(lambda m: m.group(1) + (MASK if m.group(2) else ""), text)


def host_of(url: str) -> str:
    return urlsplit(url).hostname or ""
