"""Formatos de endereço RTSP por marca. ``{ch}`` é o canal; ``{ch2}``, o canal com dois dígitos."""

from dataclasses import dataclass
from urllib.parse import quote


@dataclass(frozen=True, slots=True)
class Brand:
    key: str
    label: str
    main: str
    sub: str
    # O usuário e a senha fazem parte do caminho, em vez do formato padrão.
    credentials_in_path: bool = False
    hint: str = ""


BRANDS: dict[str, Brand] = {
    brand.key: brand
    for brand in (
        Brand(
            "intelbras",
            "Intelbras ou Dahua",
            "/cam/realmonitor?channel={ch}&subtype=0",
            "/cam/realmonitor?channel={ch}&subtype=1",
        ),
        Brand(
            "hikvision",
            "Hikvision ou HiLook",
            "/Streaming/Channels/{ch}01",
            "/Streaming/Channels/{ch}02",
            hint="Em alguns modelos é preciso ligar o RTSP em Rede, Avançado, Protocolo de integração.",
        ),
        Brand(
            "xmeye",
            "XMEye, Tecvoz, Giga e genéricos",
            "/user={user}&password={password}&channel={ch}&stream=0.sdp?real_stream",
            "/user={user}&password={password}&channel={ch}&stream=1.sdp?real_stream",
            credentials_in_path=True,
        ),
        Brand("uniview", "Uniview", "/unicast/c{ch}/s0/live", "/unicast/c{ch}/s1/live"),
        Brand("reolink", "Reolink", "/h264Preview_{ch2}_main", "/h264Preview_{ch2}_sub"),
        Brand(
            "axis",
            "Axis",
            "/axis-media/media.amp?camera={ch}",
            "/axis-media/media.amp?camera={ch}&resolution=640x360",
        ),
    )
}


def channel_url(
    brand: Brand, host: str, port: int, channel: int, kind: str, *, username: str = "", password: str = ""
) -> str:
    """Endereço de um canal, sem usuário e senha na frente (exceto nas marcas que os levam no caminho)."""
    path = (brand.main if kind == "main" else brand.sub).format(
        ch=channel, ch2=f"{channel:02d}", user=quote(username, safe=""), password=quote(password, safe="")
    )
    netloc = f"[{host}]" if ":" in host else host
    return f"rtsp://{netloc}:{port}{path}"
