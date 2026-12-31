"""De onde vem o vídeo de cada câmera e com qual nome ele existe dentro do go2rtc."""

import uuid
from dataclasses import dataclass, field
from typing import Literal

from backend.cameras import urls
from backend.cameras.brands import BRANDS, channel_url
from backend.core.crypto import decrypt, sign
from backend.database.models import Camera, Device

Kind = Literal["main", "sub"]
KINDS: tuple[Kind, ...] = ("main", "sub")


@dataclass(frozen=True, slots=True)
class Source:
    name: str
    # Contém a senha da câmera: fora da representação textual para nunca parar em um log.
    url: str = field(repr=False)


def _open(value: str | None) -> str:
    return decrypt(value, "camera") if value else ""


def device_url(device: Device, channel: int, kind: Kind) -> str:
    brand = BRANDS[device.brand]
    password = _open(device.password_encrypted)
    url = channel_url(
        brand, device.host, device.rtsp_port, channel, kind, username=device.username, password=password
    )
    return url if brand.credentials_in_path else urls.join(url, device.username, password)


def camera_url(camera: Camera, kind: Kind) -> str | None:
    """Endereço completo do stream pedido, ou ``None`` quando a câmera não tem stream secundário."""
    if camera.device is not None and camera.channel is not None:
        return device_url(camera.device, camera.channel, kind)
    stored = camera.main_url_encrypted if kind == "main" else camera.sub_url_encrypted
    if not stored:
        return None
    return urls.join(_open(stored), camera.username, _open(camera.password_encrypted))


def stream_name(camera_id: uuid.UUID, kind: Kind, url: str) -> str:
    """O nome muda junto com o endereço. Assim, quem estava usando o endereço antigo é forçado a trocar."""
    return f"{camera_id}_{kind}_{sign(url, 'stream')[:10]}"


def camera_sources(camera: Camera) -> dict[Kind, Source]:
    found: dict[Kind, Source] = {}
    for kind in KINDS:
        if url := camera_url(camera, kind):
            found[kind] = Source(stream_name(camera.id, kind, url), url)
    return found


def best_source(sources: dict[Kind, Source], wanted: Kind) -> Source:
    """Sem stream secundário, o principal atende os dois papéis."""
    return sources.get(wanted) or sources["main"]
