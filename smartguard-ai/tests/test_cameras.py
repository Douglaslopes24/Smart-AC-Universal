"""Endereços, marcas, medição, busca na rede, ONVIF e vigilância das câmeras."""

import asyncio
import ipaddress
import json
from datetime import UTC, datetime, timedelta

import pytest

from backend.cameras import discovery, media, onvif, urls
from backend.cameras.brands import BRANDS, channel_url
from backend.cameras.go2rtc import CameraUnreachableError, StreamState, explain
from backend.cameras.history import measure
from backend.cameras.sources import Source
from backend.cameras.supervisor import IDLE_PROBE_SECONDS, STALL_SECONDS, WRONG_PASSWORD_SECONDS, Watched
from backend.core.hosts import InvalidAddressError
from backend.core.ids import uuid7
from tests.fakes.onvif_device import LIE, DiscoveryResponder, FakeRecorder

# ---------------------------------------------------------------- endereços


def test_credentials_are_separated_from_the_address():
    clean, user, password = urls.parse("RTSP://admin:s%40nha%2F1@192.168.1.50:554/cam?channel=1&subtype=0")
    assert clean == "rtsp://192.168.1.50:554/cam?channel=1&subtype=0"
    assert (user, password) == ("admin", "s@nha/1")
    assert urls.parse(urls.join(clean, user, password)) == (clean, user, password)


@pytest.mark.parametrize(
    "url",
    [
        "exec:cat /etc/passwd", "file:///etc/passwd", "rtsp://127.0.0.1/x", "http://localhost:8000/",
        "http://api:8000/x", "rtsp://redis:6379/", "http://169.254.169.254/latest/meta-data", "rtsp://[::1]/x",
        "rtsp://0.0.0.0/x", "rtsp://192.168.1.10/x#input=exec", "rtsp://192.168.1.10/a b", "rtsp:///sem-host",
        "rtsp://192.168.1/x", "192.168.1.5", "ffmpeg:rtsp://192.168.1.5/x", "rtsp://192.168.1.10:99999/x",
    ],
)  # fmt: skip
def test_addresses_that_are_not_a_camera_are_refused(url):
    with pytest.raises(InvalidAddressError):
        urls.parse(url)


def test_secrets_never_reach_the_screen():
    shown = urls.display(
        "rtsp://admin:segredo@10.0.0.9:554/user=admin&password=segredo&channel=1&stream=0.sdp?real_stream"
    )
    assert "segredo" not in shown
    assert shown == f"rtsp://10.0.0.9:554/user=admin&password={urls.MASK}&channel=1&stream=0.sdp?real_stream"
    assert "segredo" not in repr(Source("x", "rtsp://admin:segredo@10.0.0.9/"))


def test_each_brand_builds_its_own_address():
    def of(brand, channel, kind):
        return channel_url(BRANDS[brand], "10.0.0.9", 554, channel, kind, username="admin", password="a&b")

    assert of("intelbras", 3, "sub") == "rtsp://10.0.0.9:554/cam/realmonitor?channel=3&subtype=1"
    assert of("hikvision", 12, "main") == "rtsp://10.0.0.9:554/Streaming/Channels/1201"
    assert of("xmeye", 2, "main") == (
        "rtsp://10.0.0.9:554/user=admin&password=a%26b&channel=2&stream=0.sdp?real_stream"
    )
    assert of("reolink", 1, "main") == "rtsp://10.0.0.9:554/h264Preview_01_main"
    for brand in BRANDS.values():
        for kind in ("main", "sub"):
            urls.parse(channel_url(brand, "10.0.0.9", 554, 1, kind, username="u", password="p"))


# ---------------------------------------------------------------- medição


def test_frame_rate_is_counted_and_not_trusted():
    """A câmera diz 25 quadros por segundo, mas entrega 10."""
    raw = json.dumps(
        {
            "streams": [
                {"index": 0, "codec_type": "video", "codec_name": "h264", "width": 1920, "height": 1080,
                 "avg_frame_rate": "25/1", "r_frame_rate": "25/1", "has_b_frames": 2},
                {"index": 1, "codec_type": "audio", "codec_name": "aac"},
            ],
            "packets": [{"stream_index": 0, "pts_time": f"{i / 10}", "size": "1250"} for i in range(31)]
            + [{"stream_index": 1, "pts_time": "0.5", "size": "99999"}],
        }
    ).encode()  # fmt: skip
    info = media.parse_measurement(raw)
    assert (info.codec, info.width, info.height, info.fps, info.audio) == ("h264", 1920, 1080, 10.0, "aac")
    assert info.reorder == 2
    assert 95 <= info.kbps <= 110
    assert media.parse_measurement(b'{"streams": []}') is None


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("streams: wrong user/pass", "credentials"),
        ("streams: wrong response on DESCRIBE", "path"),
        ("dial tcp 10.0.0.1:554: connect: connection refused", "refused"),
        ("dial tcp 10.0.0.1:554: connect: no route to host", "route"),
        ("dial tcp 10.0.0.1:554: i/o timeout", "timeout"),
        ("lookup camera: no such host", "host"),
        ("algo novo", "unknown"),
    ],
)
def test_reasons_are_explained_in_plain_language(text, code):
    error = explain(text)
    assert error.code == code
    assert error.message.endswith(".") and "rtsp" not in error.message.split()[0].lower()


# ---------------------------------------------------------------- vigilância


def _watched() -> Watched:
    return Watched(uuid7(), "Portão", {"main": Source("m", "rtsp://x"), "sub": Source("s", "rtsp://y")})


def _flowing(size: int, producer: int = 1) -> dict[str, StreamState]:
    return {"m": StreamState(True, size, producer), "s": StreamState(False)}


def test_one_failure_does_not_take_the_camera_down():
    item, error = _watched(), CameraUnreachableError("timeout", "Sem resposta.")
    assert item.success(0) == "status" and item.status == "online"
    assert item.failure(error, 10) is None and item.status == "online"
    assert item.next_probe == 15  # confirma logo, em vez de esperar o intervalo normal
    assert item.failure(error, 15) == "status" and (item.status, item.reason) == ("offline", "Sem resposta.")
    since = item.since
    assert item.failure(error, 40) is None and item.since == since  # continua fora: não é uma nova queda
    assert item.failure(CameraUnreachableError("refused", "Recusou."), 60) == "reason" and item.since == since
    assert item.success(80) == "status" and item.reason is None
    assert item.next_probe == 80 + IDLE_PROBE_SECONDS


def test_wrong_password_is_not_insisted_on():
    item = _watched()
    item.success(0)
    assert item.failure(CameraUnreachableError("credentials", "Senha."), 10) == "status"
    assert item.next_probe == 10 + WRONG_PASSWORD_SECONDS


def test_a_connected_camera_that_stops_sending_is_noticed():
    item = _watched()
    assert item.observe(_flowing(1000), 100, 5) is True
    assert item.observe(_flowing(6000), 105, 5) is True
    assert item.kbps == 8
    assert item.observe(_flowing(6000), 110, 5) is True  # uma pausa curta é normal
    assert item.observe(_flowing(6000), 106 + STALL_SECONDS, 5) is False
    assert item.kbps is None


def test_reconnection_restarts_the_byte_count():
    item = _watched()
    item.observe(_flowing(900_000), 100, 5)
    # Nova conexão: o contador volta para perto de zero e isso não pode parecer câmera parada.
    assert item.observe(_flowing(2000, producer=2), 105, 5) is True
    assert item.last_growth == 105
    assert item.observe({}, 110, 5) is None  # ninguém usando: é preciso testar


# ---------------------------------------------------------------- busca na rede


def test_only_reasonable_private_ranges():
    assert str(discovery.parse_range("192.168.1.77/24")) == "192.168.1.0/24"
    for bad in ("8.8.8.0/24", "10.0.0.0/8", "127.0.0.0/24", "169.254.0.0/24", "abc", "192.168.0.0/33"):
        with pytest.raises(discovery.InvalidRangeError):
            discovery.parse_range(bad)


def test_brand_guess():
    assert discovery.guess_brand([554, 37777]) == "intelbras"
    assert discovery.guess_brand([554], "", "DS-7616NI") == "hikvision"
    assert discovery.guess_brand([554, 34567]) == "xmeye"
    assert discovery.guess_brand([554]) == ""


def test_malicious_discovery_answers_are_ignored():
    bomb = b'<?xml version="1.0"?><!DOCTYPE a [<!ENTITY b "bbbb"><!ENTITY c "&b;&b;">]><a>&c;</a>'
    assert discovery.parse_match(bomb, "10.0.0.5") is None
    assert discovery.parse_match(b"\x00\xff", "10.0.0.5") is None


async def test_ws_discovery_finds_a_device(monkeypatch):
    loop = asyncio.get_running_loop()
    transport, responder = await loop.create_datagram_endpoint(
        lambda: DiscoveryResponder(8899), local_addr=("127.0.0.1", 0)
    )
    monkeypatch.setattr(discovery, "MULTICAST", transport.get_extra_info("sockname"))
    try:
        found = await discovery.ws_discovery(["127.0.0.1"], [], 0.4)
    finally:
        transport.close()
    assert responder.questions == 2
    device = found["127.0.0.1"]  # quem respondeu, e não o endereço errado que o equipamento informou
    assert (device.name, device.model, device.onvif_port) == ("Gravador de testes", "SG-SIM-4", 8899)


async def test_sweep_and_rtsp_banner():
    async def rtsp(reader, writer):
        await reader.readuntil(b"\r\n\r\n")
        writer.write(
            b'RTSP/1.0 401 Unauthorized\r\nCSeq: 1\r\nWWW-Authenticate: Digest realm="Login to 9A"\r\n\r\n'
        )
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(rtsp, "127.0.0.9", 8554)
    async with server:
        opened = await discovery.sweep(ipaddress.IPv4Network("127.0.0.8/30"), set())
        assert opened == {"127.0.0.9": [8554]}
        assert await discovery.rtsp_banner("127.0.0.9", 8554) == "Login to 9A"
    assert discovery.guess_brand([8554], "Login to 9A") == "intelbras"


# ---------------------------------------------------------------- ONVIF


@pytest.mark.parametrize("skew", [timedelta(), timedelta(hours=-3, minutes=-7)])
async def test_onvif_lists_channels_even_with_a_wrong_clock(skew):
    async with FakeRecorder(clock_skew=skew).serve() as device:
        found = await onvif.inspect("127.0.0.1", [device.port], "admin", "senha-do-gravador")
    assert (found["manufacturer"], found["model"], found["port"]) == (
        "Simulador",
        "Gravador de testes",
        device.port,
    )
    first, second = found["channels"]
    assert (first.name, first.main_url, first.sub_url) == (
        "Portão", "rtsp://127.0.0.1:554/pessoas", "rtsp://127.0.0.1:554/curto",
    )  # fmt: skip
    assert first.main == {"codec": "h264", "width": 1920, "height": 1080, "fps": 15}
    assert (second.name, second.sub_url, second.sub) == ("Garagem", None, None)
    assert LIE not in first.main_url  # o IP errado informado pelo equipamento foi trocado


async def test_onvif_wrong_password_stops_at_the_first_port():
    async with FakeRecorder().serve() as device:
        with pytest.raises(onvif.OnvifError) as caught:
            await onvif.inspect("127.0.0.1", [device.port, device.port], "admin", "errada")
        assert caught.value.code == "credentials"
        # Uma só tentativa com senha: insistir bloquearia o equipamento.
        assert device.calls.count("GetCapabilities") == 1


async def test_onvif_garbage_and_silence():
    async with FakeRecorder().serve() as device:
        for garbage in ("<html>login</html>", "não é xml", '<!DOCTYPE a [<!ENTITY b "x">]><a>&b;</a>'):
            device.raw_answer = garbage
            with pytest.raises(onvif.OnvifError) as caught:
                await onvif.inspect("127.0.0.1", [device.port], "admin", "x")
            assert caught.value.code == "protocol"
    with pytest.raises(onvif.OnvifError) as caught:
        await onvif.inspect("127.0.0.1", [device.port], "admin", "x")
    assert caught.value.code == "refused"


# ---------------------------------------------------------------- tempo sem imagem


@pytest.mark.parametrize(
    ("told", "following", "expected"),
    [
        ([], True, (0, 0)),
        ([(0, "online")], True, (0, 0)),
        # Caiu e voltou duas vezes.
        ([(10, "offline"), (15, "online"), (40, "offline"), (42, "online")], True, (7 * 60, 2)),
        # Já estava fora do ar quando o período começou: conta o tempo, mas a queda foi antes.
        ([(-30, "offline"), (20, "online")], True, (20 * 60, 0)),
        ([(-30, "offline"), (-20, "online")], True, (0, 0)),
        # Ainda não voltou.
        ([(50, "offline")], True, (10 * 60, 1)),
        # Foi desativada depois da queda: ninguém sabe se voltou.
        ([(50, "offline")], False, (0, 1)),
    ],
)  # fmt: skip
def test_time_without_image(told, following, expected):
    start = datetime(2027, 1, 1, tzinfo=UTC)
    events = [(start + timedelta(minutes=minute), status) for minute, status in told]
    assert measure(events, start, start + timedelta(hours=1), following=following) == expected
