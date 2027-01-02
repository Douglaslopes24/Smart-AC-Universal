"""Conversa com o Home Assistant: endereço, sensores reconhecidos, mudanças e motivos de falha."""

import asyncio
import ssl
import subprocess
from dataclasses import replace

import pytest

from backend.core.hosts import InvalidAddressError
from backend.integrations import homeassistant
from backend.integrations.homeassistant import (
    Entity,
    HomeAssistant,
    HomeAssistantError,
    Link,
    TokenRefusedError,
    normalize,
    read,
)
from tests.fakes.home_assistant import TOKEN, FakeHome, item

SMOKE = item("binary_sensor.cozinha_fumaca", "off", "Fumaça da cozinha", device_class="smoke")


@pytest.fixture
async def home():
    fake = FakeHome()
    fake.put(SMOKE)
    await fake.start()
    yield fake
    await fake.stop()


def link(fake: FakeHome, **changes) -> Link:
    return replace(Link(fake.address, TOKEN), **changes)


# ---------------------------------------------------------------- endereço e sensores


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("192.168.1.10", "http://192.168.1.10:8123"),
        (" http://homeassistant.local:8123/lovelace/0 ", "http://homeassistant.local:8123"),
        ("HTTPS://casa.exemplo.com", "https://casa.exemplo.com:443"),
        ("https://192.168.1.10:8123/", "https://192.168.1.10:8123"),
        ("http://[fd00::5]:8123", "http://[fd00::5]:8123"),
    ],
)
def test_the_address_may_be_what_the_browser_shows(typed, expected):
    assert normalize(typed) == expected


@pytest.mark.parametrize(
    "typed",
    [
        "", "localhost:8123", "http://127.0.0.1:8123", "http://redis:6379", "ftp://192.168.1.10", "192.168.1",
        "http://dono:senha@192.168.1.10", "http://192.168.1.10:99999", "http://169.254.169.254/",
    ],
)  # fmt: skip
def test_addresses_that_cannot_be_a_home_are_refused(typed):
    with pytest.raises(InvalidAddressError) as refused:
        normalize(typed)
    assert "câmera" not in str(refused.value)


def test_which_items_may_be_safety_sensors():
    def kind(entity_id: str, device_class: str | None = None, state: str = "off") -> Entity | None:
        attributes = {"device_class": device_class} if device_class else {}
        return read(item(entity_id, state, **attributes))

    classes = ("smoke", "heat", "gas", "carbon_monoxide", "moisture")
    found = [kind("binary_sensor.x", name) for name in classes]
    assert [entity.kind for entity in found if entity] == ["smoke", "heat", "gas", "co", "leak"]
    # Um sensor caseiro pode não dizer de que tipo é: aparece, e a pessoa escolhe.
    assert kind("binary_sensor.caseiro").kind is None  # type: ignore[union-attr]
    for name, device_class in (
        ("binary_sensor.porta", "door"), ("sensor.umidade", "humidity"), ("light.sala", None), ("sensor.x", None),
    ):  # fmt: skip
        assert kind(name, device_class) is None


def test_what_each_sensor_says():
    assert read(SMOKE).state == "off"  # type: ignore[union-attr]
    for silent in ("unavailable", "unknown"):
        found = read({**SMOKE, "state": silent})
        assert found is not None and found.state == "" and not found.answering
    warm = item(
        "sensor.forno", "41.256", "Forno", device_class="temperature", unit_of_measurement="°C"
    )  # fmt: skip
    found = read(warm)
    assert found is not None
    assert (found.value, found.unit, found.numeric, found.answering) == (41.26, "°C", True, True)
    for silent in ("unavailable", "nan", "inf", ""):
        found = read({**warm, "state": silent})
        assert found is not None and found.value is None and not found.answering


# ---------------------------------------------------------------- conexão


async def test_first_the_list_and_then_each_change(home):
    home.put(item("light.sala", "on"), item("sensor.forno", "30", device_class="temperature"))
    home.between = item("binary_sensor.porao", "on", "Porão", device_class="moisture")
    async with HomeAssistant(link(home)) as conversation:
        assert conversation.version == "2026.12.3"
        news = conversation.follow()
        listed = await anext(news)
        assert [entity.external_id for entity in listed] == [SMOKE["entity_id"], "sensor.forno"]
        # O que mudou enquanto a lista era preparada não se perde.
        assert (await anext(news)).external_id == "binary_sensor.porao"
        await home.change(item("light.sala", "off"))  # não interessa
        await home.change({**SMOKE, "state": "on"})
        changed = await anext(news)
        assert (changed.external_id, changed.state, changed.name) == (SMOKE["entity_id"], "on", "Fumaça da cozinha")
        await home.change(None, "sensor.forno")
        assert await anext(news) == "sensor.forno"
        ended = asyncio.create_task(anext(news))
        await asyncio.sleep(0.05)
        await home.stop()
        with pytest.raises(HomeAssistantError, match="encerrou a conexão"):
            await ended


async def test_a_frozen_home_is_noticed(home, monkeypatch):
    """A conexão continua aberta, e por isso ninguém avisa. Sem notar, um sensor de fumaça mudo pareceria normal."""
    monkeypatch.setattr(homeassistant, "_PULSE_SECONDS", 0.2)
    monkeypatch.setattr(homeassistant, "_FAREWELL_SECONDS", 0.2)
    async with HomeAssistant(link(home)) as conversation:
        news = conversation.follow()
        await anext(news)
        home.freeze()
        with pytest.raises(HomeAssistantError):
            await asyncio.wait_for(anext(news), 3)


async def test_a_refused_token_is_told_apart(home):
    with pytest.raises(TokenRefusedError, match="recusou o token"):
        async with HomeAssistant(link(home, token="errado")):
            pass


async def refused(where: Link) -> str:
    with pytest.raises(HomeAssistantError) as error:
        async with HomeAssistant(where):
            pass
    return str(error.value)


async def test_the_reason_is_told_in_plain_words(home):
    closed = home.address
    await home.stop()
    assert "não há Home Assistant nesta porta" in await refused(Link(closed, TOKEN))

    async def website(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.read(2048)
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\noi")
        await writer.drain()
        writer.close()

    other = await asyncio.start_server(website, "127.0.0.1", 0)
    port = other.sockets[0].getsockname()[1]
    assert "não parece ser um Home Assistant" in await refused(Link(f"http://127.0.0.1:{port}", TOKEN))
    assert "não aceita conexão segura" in await refused(Link(f"https://127.0.0.1:{port}", TOKEN))
    other.close()


async def test_a_certificate_of_ones_own_needs_to_be_accepted(tmp_path):
    subprocess.run(
        [
            "openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
            "-days", "2", "-subj", "/CN=casa", "-keyout", "k.pem", "-out", "c.pem",
        ],
        cwd=tmp_path, check=True, capture_output=True,
    )  # fmt: skip
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(tmp_path / "c.pem", tmp_path / "k.pem")
    fake = FakeHome()
    fake.put(SMOKE)
    await fake.start(tls=context)
    secure = Link(fake.address.replace("http:", "https:"), TOKEN)
    assert "aceitar certificado próprio" in await refused(secure)
    async with HomeAssistant(replace(secure, verify_tls=False)) as conversation:
        assert len(await anext(conversation.follow())) == 1
    await fake.stop()
