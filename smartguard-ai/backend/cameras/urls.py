"""Endereços de câmera: validação, separação de credenciais e exibição sem segredos."""

import re
from urllib.parse import quote, unquote, urlsplit, urlunsplit

from backend.core.hosts import InvalidAddressError, check_host

SCHEMES = ("rtsp", "rtsps", "http", "https")
MASK = "•••"

_SECRET_PARAM = re.compile(r"(?i)((?:^|[?&/;_])(?:password|passwd|pass|pwd|senha|token|key|auth)=)([^&/;?]*)")


def parse(url: str) -> tuple[str, str, str]:
    """Valida e separa: ``(endereço sem credenciais, usuário, senha)``."""
    url = url.strip()
    if any(ord(ch) < 33 for ch in url) or "#" in url:
        # "#" abre opções internas do go2rtc, que não devem vir de fora.
        raise InvalidAddressError("O endereço tem espaços ou caracteres não permitidos.")
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise InvalidAddressError("Endereço inválido. Confira o IP e a porta.") from exc
    if parts.scheme.lower() not in SCHEMES:
        raise InvalidAddressError("Use um endereço que comece com rtsp://, rtsps://, http:// ou https://.")
    if not parts.hostname:
        raise InvalidAddressError("Falta o IP ou o nome da câmera no endereço.")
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
