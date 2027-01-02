"""Leitura de formulários com arquivos, para os servidores de mentira."""

from email.parser import BytesParser
from email.policy import HTTP
from typing import Any


def read_form(content_type: str, body: bytes) -> tuple[dict[str, str], dict[str, tuple[str, str, bytes]]]:
    """Campos e arquivos de um ``multipart/form-data``. Cada arquivo vem com nome, tipo e conteúdo."""
    message: Any = BytesParser(policy=HTTP).parsebytes(
        b"Content-Type: " + content_type.encode() + b"\r\n\r\n" + body
    )
    assert message.is_multipart(), content_type
    fields, files = {}, {}
    for part in message.iter_parts():
        name, filename = part.get_param("name", header="content-disposition"), part.get_filename()
        content = part.get_payload(decode=True)
        if filename is None:
            fields[name] = content.decode()
        else:
            files[name] = (filename, part.get_content_type(), content)
    return fields, files


def jpeg_size(content: bytes) -> tuple[int, int] | None:
    """Largura e altura de um JPEG, ou nada se não for um."""
    if content[:3] != b"\xff\xd8\xff":
        return None
    at = 2
    while at + 9 < len(content) and content[at] == 0xFF:
        marker, length = content[at + 1], int.from_bytes(content[at + 2 : at + 4], "big")
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            return int.from_bytes(content[at + 7 : at + 9], "big"), int.from_bytes(content[at + 5 : at + 7], "big")
        at += 2 + length
    return None


def mp4_boxes(content: bytes) -> list[str]:
    """As partes de um MP4, na ordem em que aparecem no arquivo."""
    found, at = [], 0
    while at + 8 <= len(content):
        size, name = int.from_bytes(content[at : at + 4], "big"), content[at + 4 : at + 8].decode("latin-1")
        found.append(name)
        if size < 8:
            break
        at += size
    return found
