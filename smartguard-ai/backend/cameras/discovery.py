"""Procura câmeras e gravadores na rede local.

Três métodos combinados: WS-Discovery (ONVIF), varredura de portas típicas e leitura do cabeçalho RTSP.
O multicast não atravessa a rede interna do Docker, por isso este módulo roda na rede do host.
"""

import asyncio
import ipaddress
import logging
import re
import socket
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from urllib.parse import unquote, urlsplit
from uuid import uuid4
from xml.etree.ElementTree import ParseError

import psutil
from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring

logger = logging.getLogger(__name__)

MULTICAST = ("239.255.255.250", 3702)
# Porta e o que ela costuma indicar.
PORTS: dict[int, str] = {
    554: "", 8554: "", 80: "", 8899: "", 2020: "", 8000: "hikvision", 37777: "intelbras", 34567: "xmeye",
}  # fmt: skip
RTSP_PORTS = (554, 8554)
MAX_HOSTS = 1024
_PARALLEL = 256
_VIRTUAL = re.compile(r"^(lo|docker|br-|veth|virbr|cni|flannel|tailscale|wg|tun|zt)")
_PROBE = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<e:Envelope xmlns:e="http://www.w3.org/2003/05/soap-envelope" '
    'xmlns:w="http://schemas.xmlsoap.org/ws/2004/08/addressing" '
    'xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery" '
    'xmlns:dn="http://www.onvif.org/ver10/network/wsdl">'
    "<e:Header><w:MessageID>uuid:{id}</w:MessageID>"
    "<w:To>urn:schemas-xmlsoap-org:ws:2005:04:discovery</w:To>"
    "<w:Action>http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</w:Action></e:Header>"
    "<e:Body><d:Probe><d:Types>dn:NetworkVideoTransmitter</d:Types></d:Probe></e:Body></e:Envelope>"
)


class InvalidRangeError(ValueError):
    pass


@dataclass(slots=True)
class Found:
    host: str
    name: str = ""
    model: str = ""
    onvif_port: int | None = None
    onvif_path: str = ""
    ports: list[int] = field(default_factory=list)
    brand: str = ""

    @property
    def rtsp_port(self) -> int | None:
        return next((p for p in RTSP_PORTS if p in self.ports), None)


def local_networks() -> list[ipaddress.IPv4Interface]:
    """Redes privadas das placas físicas. As redes internas do Docker e de VPN ficam de fora."""
    networks = []
    for name, addresses in psutil.net_if_addrs().items():
        if _VIRTUAL.match(name):
            continue
        for item in addresses:
            if item.family == socket.AF_INET and item.netmask:
                interface = ipaddress.IPv4Interface(f"{item.address}/{item.netmask}")
                if interface.is_private and not interface.is_loopback and not interface.is_link_local:
                    networks.append(interface)
    return networks


def parse_range(text: str) -> ipaddress.IPv4Network:
    """Faixa digitada pela pessoa. Só redes privadas e de tamanho razoável."""
    try:
        network = ipaddress.IPv4Network(text.strip(), strict=False)
    except ValueError as exc:
        raise InvalidRangeError("Use o formato 192.168.1.0/24.") from exc
    if not network.is_private or network.is_loopback or network.is_link_local:
        raise InvalidRangeError("Só é possível procurar em redes locais.")
    if network.num_addresses > MAX_HOSTS:
        raise InvalidRangeError(f"Faixa grande demais. O máximo é {MAX_HOSTS} endereços, como 192.168.0.0/22.")
    return network


def parse_match(raw: bytes, sender: str) -> Found | None:
    """Interpreta uma resposta WS-Discovery."""
    try:
        root = fromstring(raw)
    except (ParseError, DefusedXmlException, ValueError):
        return None
    texts = {node.tag.rsplit("}", 1)[-1]: (node.text or "").strip() for node in root.iter()}
    addresses = [urlsplit(a) for a in texts.get("XAddrs", "").split() if a.startswith("http")]
    if not addresses:
        return None
    # Entre vários endereços, vale o que bate com quem respondeu.
    chosen = next((a for a in addresses if a.hostname == sender), addresses[0])
    found = Found(sender, onvif_path=chosen.path)
    try:
        found.onvif_port = chosen.port or 80
    except ValueError:
        return None
    for scope in texts.get("Scopes", "").split():
        _, _, value = scope.partition("onvif.org/")
        kind, _, text = value.partition("/")
        text = unquote(text).strip()[:80]
        if kind == "name":
            found.name = text
        elif kind == "hardware":
            found.model = text
    return found


class _Collector(asyncio.DatagramProtocol):
    def __init__(self, sink: dict[str, Found]) -> None:
        self.sink = sink

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        if len(self.sink) < MAX_HOSTS and (found := parse_match(data[:65535], addr[0])):
            self.sink.setdefault(addr[0], found)

    def error_received(self, exc: Exception) -> None:
        logger.debug("WS-Discovery: %s", exc)


async def ws_discovery(sources: Iterable[str], targets: Iterable[str], seconds: float) -> dict[str, Found]:
    """Pergunta por multicast em cada placa de rede e diretamente a cada endereço indicado."""
    loop, found, transports = asyncio.get_running_loop(), {}, []
    targets = list(targets)
    for address in sources:
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setblocking(False)
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(address))
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
            sock.bind((address, 0))
            transport, _ = await loop.create_datagram_endpoint(lambda: _Collector(found), sock=sock)
        except OSError as exc:
            logger.info("Sem WS-Discovery em %s: %s", address, exc)
            continue
        transports.append(transport)
    try:
        for _ in range(2):  # UDP se perde: pergunta duas vezes
            for transport in transports:
                transport.sendto(_PROBE.format(id=uuid4()).encode(), MULTICAST)
                for target in targets:
                    transport.sendto(_PROBE.format(id=uuid4()).encode(), (target, 3702))
            await asyncio.sleep(seconds / 2)
    finally:
        for transport in transports:
            transport.close()
    return found


async def _open(host: str, port: int, slots: asyncio.Semaphore, seconds: float) -> bool:
    async with slots:
        try:
            async with asyncio.timeout(seconds):
                _, writer = await asyncio.open_connection(host, port)
        except (OSError, TimeoutError):
            return False
        writer.close()
        return True


async def sweep(network: ipaddress.IPv4Network, skip: set[str], seconds: float = 0.8) -> dict[str, list[int]]:
    """Endereços com alguma porta típica de câmera aberta."""
    slots = asyncio.Semaphore(_PARALLEL)
    hosts = [str(h) for h in network.hosts() if str(h) not in skip] or [str(network.network_address)]
    pairs = [(host, port) for host in hosts for port in PORTS]
    results = await asyncio.gather(*(_open(host, port, slots, seconds) for host, port in pairs))
    opened: dict[str, list[int]] = {}
    for (host, port), is_open in zip(pairs, results, strict=True):
        if is_open:
            opened.setdefault(host, []).append(port)
    return opened


async def rtsp_banner(host: str, port: int) -> str | None:
    """Confirma que há RTSP e devolve o que o equipamento diz de si (``Server`` e ``realm``)."""
    request = f"DESCRIBE rtsp://{host}:{port}/ RTSP/1.0\r\nCSeq: 1\r\nAccept: application/sdp\r\n\r\n"
    writer = None
    try:
        async with asyncio.timeout(2.5):
            reader, writer = await asyncio.open_connection(host, port)
            writer.write(request.encode())
            await writer.drain()
            head = (await reader.read(2048)).decode(errors="replace")
    except (OSError, TimeoutError):
        return None
    finally:
        if writer:
            writer.close()
    if not head.startswith("RTSP/"):
        return None
    server = re.search(r"(?im)^server:\s*(.+?)\s*$", head)
    realm = re.search(r'(?i)realm="([^"]*)"', head)
    return " ".join(m.group(1) for m in (server, realm) if m)


def guess_brand(ports: Iterable[int], *texts: str) -> str:
    """Palpite de marca, só para preencher o formulário. A pessoa pode trocar."""
    text = " ".join(texts).lower()
    for brand, words in (
        ("intelbras", ("intelbras", "dahua", "login to", "vip-", "mhdx", "nvd", "dh-", "ipc-")),
        ("hikvision", ("hikvision", "hilook", "ds-", "ip camera(", "embedded net dvr")),
        ("uniview", ("uniview", "unv")),
        ("reolink", ("reolink",)),
        ("axis", ("axis",)),
        ("xmeye", ("xmeye", "xiongmai", "h264dvr", "giga", "tecvoz")),
    ):
        if any(word in text for word in words):
            return brand
    return next((PORTS[p] for p in ports if PORTS.get(p)), "")


async def scan(range_text: str | None = None) -> dict[str, object]:
    started = time.monotonic()
    interfaces = local_networks()
    own = {str(i.ip) for i in interfaces}
    if range_text:
        networks = [parse_range(range_text)]
    else:
        # Uma rede muito grande é reduzida ao trecho de 256 endereços em que o servidor está.
        networks = [
            i.network if i.network.num_addresses <= MAX_HOSTS else ipaddress.ip_network(f"{i.ip}/24", strict=False)
            for i in interfaces
        ]
    found = await ws_discovery(own or {"0.0.0.0"}, [], 2.4)  # noqa: S104
    opened: dict[str, list[int]] = {}
    for network in dict.fromkeys(networks):
        opened.update(await sweep(network, own))
    # Quem tem RTSP e não respondeu ao multicast é perguntado diretamente.
    silent = [h for h, ports in opened.items() if h not in found and any(p in ports for p in RTSP_PORTS)]
    if silent:
        found.update(await ws_discovery(own or {"0.0.0.0"}, silent, 1.2))  # noqa: S104
    candidates = [h for h in opened if h in found or any(p in opened[h] for p in RTSP_PORTS)]
    banners = await asyncio.gather(
        *(rtsp_banner(h, next((p for p in RTSP_PORTS if p in opened[h]), 554)) for h in candidates)
    )
    devices: dict[str, Found] = dict(found)
    texts = dict(zip(candidates, banners, strict=True))
    for host in candidates:
        if texts[host] is None and host not in found:
            continue  # porta aberta, mas não é RTSP
        devices.setdefault(host, Found(host))
    for host, device in devices.items():
        device.ports = sorted(opened.get(host, []))
        device.brand = guess_brand(device.ports, device.name, device.model, texts.get(host) or "")
    return {
        "networks": [str(n) for n in dict.fromkeys(networks)],
        "seconds": round(time.monotonic() - started, 1),
        "devices": sorted(devices.values(), key=lambda d: ipaddress.ip_address(d.host)),
    }
