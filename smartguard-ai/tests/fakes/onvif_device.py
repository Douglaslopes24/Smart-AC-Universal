"""Gravador ONVIF de mentira, usado só nos testes.

Confere a senha como um equipamento de verdade (WS-UsernameToken com o relógio dele), mente sobre o próprio IP
como muitos modelos fazem e responde à busca por multicast. Também roda sozinho, para o teste de ponta a ponta:

    python -m tests.fakes.onvif_device --port 8000 --forward simulador:8554
"""

import argparse
import asyncio
import base64
import contextlib
import hashlib
import re
import socket
import struct
from datetime import UTC, datetime, timedelta

ENVELOPE = (
    '<?xml version="1.0" encoding="UTF-8"?><s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" '
    'xmlns:tds="http://www.onvif.org/ver10/device/wsdl" xmlns:trt="http://www.onvif.org/ver10/media/wsdl" '
    'xmlns:tt="http://www.onvif.org/ver10/schema"><s:Body>{}</s:Body></s:Envelope>'
)
FAULT = ENVELOPE.format(
    '<s:Fault><s:Code><s:Value>s:Sender</s:Value><s:Subcode><s:Value xmlns:ter="x">ter:NotAuthorized</s:Value>'
    "</s:Subcode></s:Code><s:Reason><s:Text>Sender not Authorized</s:Text></s:Reason></s:Fault>"
)
# Endereço errado que o equipamento informa de si mesmo.
LIE = "10.99.99.99"


class FakeRecorder:
    def __init__(
        self, *, username="admin", password="senha-do-gravador", clock_skew=timedelta(), rtsp_port=554,
        channels=(("Portão", "pessoas", "curto"), ("Garagem", "curto", None)),
    ) -> None:  # fmt: skip
        self.username, self.password, self.skew, self.rtsp_port = username, password, clock_skew, rtsp_port
        self.channels = channels
        self.port = 0
        self.calls: list[str] = []
        self.raw_answer: str | None = None

    @property
    def now(self) -> datetime:
        return datetime.now(UTC) + self.skew

    def _authorized(self, body: str) -> bool:
        def pick(tag: str) -> str:
            found = re.search(rf"<{tag}[^>]*>([^<]*)</{tag}>", body)
            return found.group(1) if found else ""

        created = pick("Created")
        if pick("Username") != self.username or not created:
            return False
        sent = datetime.strptime(created, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=UTC)
        if abs(sent - self.now) > timedelta(seconds=30):
            return False
        raw = base64.b64decode(pick("Nonce")) + created.encode() + self.password.encode()
        return pick("Password") == base64.b64encode(hashlib.sha1(raw).digest()).decode()

    def answer(self, body: str) -> tuple[int, str]:
        action = re.search(r"<s:Body>\s*<(?:\w+:)?(\w+)", body).group(1)
        self.calls.append(action)
        if self.raw_answer is not None:
            return 200, self.raw_answer
        if action == "GetSystemDateAndTime":
            n = self.now
            return 200, ENVELOPE.format(
                "<tds:GetSystemDateAndTimeResponse><tds:SystemDateAndTime><tt:UTCDateTime>"
                f"<tt:Time><tt:Hour>{n.hour}</tt:Hour><tt:Minute>{n.minute}</tt:Minute>"
                f"<tt:Second>{n.second}</tt:Second></tt:Time><tt:Date><tt:Year>{n.year}</tt:Year>"
                f"<tt:Month>{n.month}</tt:Month><tt:Day>{n.day}</tt:Day></tt:Date></tt:UTCDateTime>"
                "</tds:SystemDateAndTime></tds:GetSystemDateAndTimeResponse>"
            )
        if not self._authorized(body):
            return 400, FAULT
        if action == "GetCapabilities":
            return 200, ENVELOPE.format(
                "<tds:GetCapabilitiesResponse><tds:Capabilities><tt:Media>"
                f"<tt:XAddr>http://{LIE}:{self.port}/onvif/media</tt:XAddr></tt:Media></tds:Capabilities>"
                "</tds:GetCapabilitiesResponse>"
            )
        if action == "GetDeviceInformation":
            return 200, ENVELOPE.format(
                "<tds:GetDeviceInformationResponse><tds:Manufacturer>Simulador</tds:Manufacturer>"
                "<tds:Model>Gravador de testes</tds:Model><tds:FirmwareVersion>1.0</tds:FirmwareVersion>"
                "</tds:GetDeviceInformationResponse>"
            )
        if action == "GetProfiles":
            nodes = []
            for index, (name, _, sub) in enumerate(self.channels):
                nodes.append(self._profile(f"p{index}m", name, index, 1920, 1080, 15))
                if sub:
                    nodes.append(self._profile(f"p{index}s", f"{name} sub", index, 640, 360, 10))
            return 200, ENVELOPE.format(f"<trt:GetProfilesResponse>{''.join(nodes)}</trt:GetProfilesResponse>")
        if action == "GetStreamUri":
            token = re.search(r"<trt:ProfileToken>p(\d+)([ms])</trt:ProfileToken>", body)
            _, main, sub = self.channels[int(token.group(1))]
            path = main if token.group(2) == "m" else sub
            return 200, ENVELOPE.format(
                f"<trt:GetStreamUriResponse><trt:MediaUri><tt:Uri>rtsp://{LIE}:{self.rtsp_port}/{path}</tt:Uri>"
                "</trt:MediaUri></trt:GetStreamUriResponse>"
            )
        return 400, FAULT

    @staticmethod
    def _profile(token: str, name: str, source: int, width: int, height: int, fps: int) -> str:
        return (
            f'<trt:Profiles token="{token}"><tt:Name>{name}</tt:Name><tt:VideoSourceConfiguration>'
            f"<tt:SourceToken>v{source}</tt:SourceToken></tt:VideoSourceConfiguration>"
            f"<tt:VideoEncoderConfiguration><tt:Encoding>H264</tt:Encoding><tt:Resolution><tt:Width>{width}"
            f"</tt:Width><tt:Height>{height}</tt:Height></tt:Resolution><tt:RateControl><tt:FrameRateLimit>{fps}"
            "</tt:FrameRateLimit></tt:RateControl></tt:VideoEncoderConfiguration></trt:Profiles>"
        )

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        with contextlib.suppress(OSError, asyncio.IncompleteReadError):
            head = (await reader.readuntil(b"\r\n\r\n")).decode()
            length = re.search(r"(?i)content-length: (\d+)", head)
            body = (await reader.readexactly(int(length.group(1)))).decode() if length else ""
            status, text = self.answer(body)
            data = text.encode()
            writer.write(
                f"HTTP/1.1 {status} X\r\nContent-Type: application/soap+xml\r\nContent-Length: {len(data)}\r\n"
                "Connection: close\r\n\r\n".encode()
                + data
            )
            await writer.drain()
        writer.close()

    @contextlib.asynccontextmanager
    async def serve(self, host: str = "127.0.0.1", port: int = 0):
        server = await asyncio.start_server(self._handle, host, port)
        self.port = server.sockets[0].getsockname()[1]
        async with server:
            yield self


class DiscoveryResponder(asyncio.DatagramProtocol):
    """Responde ao "quem é câmera aí?" do WS-Discovery."""

    def __init__(self, port: int, name: str = "Gravador%20de%20testes", hardware: str = "SG-SIM-4") -> None:
        self.port, self.name, self.hardware = port, name, hardware
        self.questions = 0

    def connection_made(self, transport) -> None:
        self.transport = transport

    def datagram_received(self, data: bytes, addr) -> None:
        if b"NetworkVideoTransmitter" not in data:
            return
        self.questions += 1
        text = (
            '<e:Envelope xmlns:e="http://www.w3.org/2003/05/soap-envelope" '
            'xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery"><e:Body><d:ProbeMatches><d:ProbeMatch>'
            f"<d:Scopes>onvif://www.onvif.org/name/{self.name} onvif://www.onvif.org/hardware/{self.hardware}"
            f"</d:Scopes><d:XAddrs>http://{LIE}:{self.port}/onvif/device_service</d:XAddrs>"
            "</d:ProbeMatch></d:ProbeMatches></e:Body></e:Envelope>"
        )
        self.transport.sendto(text.encode(), addr)


def multicast_socket(address: str = "0.0.0.0", port: int = 3702) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("", port))
    group = struct.pack("4s4s", socket.inet_aton("239.255.255.250"), socket.inet_aton(address))
    sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, group)
    sock.setblocking(False)
    return sock


async def _forward(target: str, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    host, _, port = target.partition(":")
    out_reader, out_writer = await asyncio.open_connection(host, int(port))

    async def pump(source, sink) -> None:
        with contextlib.suppress(OSError):
            while chunk := await source.read(65536):
                sink.write(chunk)
                await sink.drain()
        sink.close()

    await asyncio.gather(pump(reader, out_writer), pump(out_reader, writer))


async def _main(args: argparse.Namespace) -> None:
    device = FakeRecorder(
        username=args.username, password=args.password, rtsp_port=8554,
        channels=(
            ("Portão", "video/pessoas.mp4", "video/curto.mp4"),
            ("Garagem", "video/curto.mp4", None),
        ),
    )  # fmt: skip
    await asyncio.get_running_loop().create_datagram_endpoint(
        lambda: DiscoveryResponder(args.port), sock=multicast_socket()
    )
    forward = await asyncio.start_server(lambda r, w: _forward(args.forward, r, w), "0.0.0.0", 8554)
    async with device.serve("0.0.0.0", args.port), forward:
        await asyncio.Event().wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--forward", required=True)
    parser.add_argument("--username", default="simulador")
    parser.add_argument("--password", default="")
    asyncio.run(_main(parser.parse_args()))
