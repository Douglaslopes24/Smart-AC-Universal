"""Cada item que aparece no Home Assistant: o tópico, a descrição e o valor.

Aqui só há texto, sem banco nem rede. Um tópico traz só o valor, que qualquer programa entende. O que o explica vai
em ``<tópico>/details``, em JSON, e é publicado antes: uma automação que reage ao valor já encontra a explicação.
"""

import json
import re
import unicodedata
import uuid
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from backend import __version__
from backend.integrations import alerts
from backend.integrations.alerts import KINDS, Alert
from backend.notifications.message import Place

MAKER = "SmartGuard AI"
# Como o Home Assistant escreve "não sei". Vale para números e para ligado e desligado.
UNKNOWN = "None"
ONLINE, OFFLINE = "online", "offline"


@dataclass(frozen=True, slots=True)
class Naming:
    """Onde cada coisa é publicada."""

    # Único por instalação: dois SmartGuard podem usar o mesmo Home Assistant.
    node: str
    prefix: str = "smartguard"
    discovery: str = "homeassistant"
    photo: bool = True

    def topic(self, name: str) -> str:
        return f"{self.prefix}/{name}"

    @property
    def status(self) -> str:
        """Diz se este sistema está de pé. Os outros itens ficam indisponíveis quando não está."""
        return self.topic("system/status")

    @property
    def events(self) -> str:
        """Um aviso por alerta. Não fica guardado: quem se conecta depois não recebe os antigos."""
        return self.topic("events")

    @property
    def picture(self) -> str:
        return self.topic("alerts/last/photo")


@dataclass(frozen=True, slots=True)
class CameraNow:
    id: uuid.UUID
    name: str
    place: str | None = None
    maker: str | None = None
    model: str | None = None
    simulation: bool = False
    # "online", "offline", "disabled" (desligada de propósito) ou "unknown".
    status: str = "unknown"
    recording: bool | None = None
    # Nulo quando ninguém está olhando esta câmera.
    people: int | None = None


@dataclass(frozen=True, slots=True)
class Now:
    """Tudo o que é contado, em um instante."""

    place: Place
    at: datetime
    panel_url: str = ""
    cameras: tuple[CameraNow, ...] = ()
    alerts: tuple[Alert, ...] = ()
    score: int = 0
    risk: dict[str, Any] = field(default_factory=dict)
    problems: tuple[str, ...] = ()
    storage: dict[str, Any] | None = None
    cpu: int | None = None
    memory: int | None = None
    # Ausente em servidores sem placa de vídeo.
    gpu: int | None = None
    # Tipos dos sensores físicos cadastrados.
    sensors: frozenset[str] = frozenset()
    # O último alerta, como foi contado.
    last: dict[str, Any] | None = None

    @property
    def people(self) -> int | None:
        counts = [camera.people for camera in self.cameras if camera.people is not None]
        return sum(counts) if counts else None


@dataclass(frozen=True, slots=True)
class Item:
    component: str
    key: str
    name: str
    topic: str
    # Nulo no que não fica guardado: o aviso de cada alerta e a foto.
    value: str | None
    details: dict[str, Any] | None = None
    camera: CameraNow | None = None
    options: dict[str, Any] = field(default_factory=dict)


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def switch(value: bool | None) -> str:
    return UNKNOWN if value is None else "ON" if value else "OFF"


def number(value: int | None) -> str:
    return UNKNOWN if value is None else str(value)


def slugs(cameras: Iterable[CameraNow]) -> dict[uuid.UUID, str]:
    """ "Câmera 01" vira ``camera_01``. Com nomes iguais, a mais nova ganha um número."""
    found: dict[uuid.UUID, str] = {}
    for camera in sorted(cameras, key=lambda camera: camera.id):
        plain = unicodedata.normalize("NFKD", camera.name).encode("ascii", "ignore").decode().lower()
        base = re.sub(r"[^a-z0-9]+", "_", plain).strip("_") or "camera"
        name, extra = base, 2
        while name in found.values():
            name, extra = f"{base}_{extra}", extra + 1
        found[camera.id] = name
    return found


# ---------------------------------------------------------------- itens

_MEASURE = {"state_class": "measurement"}
_PERCENT = {"unit_of_measurement": "%", **_MEASURE}
_HIDDEN = {"entity_category": "diagnostic"}


def items(now: Now, names: Naming) -> list[Item]:
    return [*_house(now, names), *_cameras(now, names)]


def _house(now: Now, names: Naming) -> Iterator[Item]:
    topic = names.topic
    offline = [camera.name for camera in now.cameras if camera.status == OFFLINE]
    yield Item("binary_sensor", "server", "Servidor", names.status, None, options={
        "device_class": "connectivity", "payload_on": ONLINE, "payload_off": OFFLINE,
    })  # fmt: skip
    yield Item(
        "sensor", "risk", "Nota de risco", topic("risk/score"), number(now.score), now.risk,
        options={"icon": "mdi:shield-alert", **_MEASURE},
    )  # fmt: skip
    yield Item(
        "sensor", "people", "Pessoas", topic("stats/people"), number(now.people),
        options={"icon": "mdi:account-group", **_MEASURE},
    )  # fmt: skip
    for kind in KINDS.values():
        if kind.sensors and not now.sensors.intersection(kind.sensors):
            continue
        mine = max(
            (alert for alert in now.alerts if kind.key in alert.kinds),
            key=lambda alert: alert.incident.score, default=None,
        )  # fmt: skip
        look = {"icon": kind.icon} if kind.icon else {}
        yield Item(
            "binary_sensor", kind.key, kind.label, topic(f"alerts/{kind.key}"), switch(mine is not None),
            _about(mine, now), options={"device_class": kind.device_class, **look},
        )  # fmt: skip
    yield Item("event", "alert", "Alerta", names.events, None, options={
        "event_types": [*(kind.label for kind in KINDS.values()), alerts.TEST], "icon": "mdi:bell-ring",
    })  # fmt: skip
    last = {key: value for key, value in (now.last or {}).items() if key != "event_type"}
    yield Item(
        "sensor", "last_alert", "Último alerta", topic("alerts/last"), last.get("title", UNKNOWN), last,
        options={"icon": "mdi:bell-alert"},
    )  # fmt: skip
    if names.photo:
        yield Item("image", "photo", "Foto do último alerta", names.picture, None)
    yield Item(
        "sensor", "cameras_offline", "Câmeras sem conexão", topic("stats/cameras_offline"),
        number(len(offline)), {"cameras": offline}, options={"icon": "mdi:cctv-off", **_MEASURE},
    )  # fmt: skip
    storage = dict(now.storage or {})
    yield Item(
        "sensor", "storage", "Armazenamento", topic("system/storage"), number(storage.pop("percent", None)),
        storage, options={"icon": "mdi:harddisk", **_PERCENT},
    )  # fmt: skip
    yield Item(
        "binary_sensor", "problem", "Problema", topic("system/problem"), switch(bool(now.problems)),
        {"problems": [*now.problems]}, options={"device_class": "problem", **_HIDDEN},
    )  # fmt: skip
    for key, name, value, icon in (
        ("cpu", "Processador", now.cpu, "mdi:cpu-64-bit"), ("memory", "Memória", now.memory, "mdi:memory"),
    ):  # fmt: skip
        yield Item("sensor", key, name, topic(f"system/{key}"), number(value), options={
            "icon": icon, **_PERCENT, **_HIDDEN,
        })  # fmt: skip
    if now.gpu is not None:
        yield Item("sensor", "gpu", "Placa de vídeo", topic("system/gpu"), number(now.gpu), options={
            "icon": "mdi:expansion-card", **_PERCENT, **_HIDDEN,
        })  # fmt: skip


def _cameras(now: Now, names: Naming) -> Iterator[Item]:
    alerting, folders = alerts.camera_ids(now.alerts), slugs(now.cameras)
    for camera in now.cameras:
        topic = names.topic(f"cameras/{folders[camera.id]}")
        alert = alerting.get(camera.id)
        yield Item(
            "sensor", "people", "Pessoas", f"{topic}/people", number(camera.people), camera=camera,
            options={"icon": "mdi:account-group", **_MEASURE},
        )  # fmt: skip
        yield Item(
            "binary_sensor", "alert", "Alerta", f"{topic}/alert", switch(alert is not None), _about(alert, now),
            camera=camera, options={"device_class": "safety", "icon": "mdi:bell-alert"},
        )  # fmt: skip
        # Desligada de propósito não é uma queda: fica sem valor, e não dispara o aviso de câmera caída.
        yield Item(
            "binary_sensor", "connection", "Conexão", f"{topic}/status", camera.status, camera=camera,
            options={
                "device_class": "connectivity", "payload_on": ONLINE, "payload_off": OFFLINE,
                "value_template": "{{ value if value in ('online', 'offline') else 'None' }}", **_HIDDEN,
            },
        )  # fmt: skip
        yield Item(
            "binary_sensor", "recording", "Gravação", f"{topic}/recording", switch(camera.recording),
            camera=camera, options={"device_class": "running", **_HIDDEN},
        )  # fmt: skip


def _about(alert: Alert | None, now: Now) -> dict[str, Any]:
    return alerts.details(alert, now=now.at, place=now.place, panel_url=now.panel_url) if alert else {}


# ---------------------------------------------------------------- mensagens


def messages(now: Now, names: Naming) -> dict[str, str]:
    """Tudo o que fica guardado no servidor MQTT, na ordem em que deve sair: primeiro as descrições."""
    found = items(now, names)
    result = {discovery_topic(item, names): dumps(_describe(item, now, names)) for item in found}
    for item in found:
        if item.details is not None:
            result[f"{item.topic}/details"] = dumps(item.details)
        if item.value is not None:
            result[item.topic] = item.value
    return result


def discovery_topic(item: Item, names: Naming) -> str:
    owner = f"{item.camera.id.hex}_" if item.camera else ""
    return f"{names.discovery}/{item.component}/{names.node}/{owner}{item.key}/config"


def _describe(item: Item, now: Now, names: Naming) -> dict[str, Any]:
    """A descrição que faz o Home Assistant criar o item sozinho."""
    owner = f"{names.node}_{item.camera.id.hex}" if item.camera else names.node
    source = "image_topic" if item.component == "image" else "state_topic"
    about = {
        "name": item.name, "unique_id": f"{owner}_{item.key}", source: item.topic,
        "device": _camera_device(item.camera, now, names) if item.camera else _house_device(now, names),
        "origin": {"name": MAKER, "sw_version": __version__},
        **item.options,
    }  # fmt: skip
    if item.component == "image":
        about["content_type"] = "image/jpeg"
    if item.details is not None:
        about["json_attributes_topic"] = f"{item.topic}/details"
    if item.topic != names.status:
        about["availability_topic"] = names.status
    return about


def _house_device(now: Now, names: Naming) -> dict[str, Any]:
    address = {"configuration_url": now.panel_url} if now.panel_url else {}
    return {
        "identifiers": [names.node], "name": MAKER, "manufacturer": MAKER, "model": "Central de vigilância",
        "sw_version": __version__, **address,
    }  # fmt: skip


def _camera_device(camera: CameraNow, now: Now, names: Naming) -> dict[str, Any]:
    about = {
        "identifiers": [f"{names.node}_{camera.id.hex}"], "name": camera.name, "via_device": names.node,
        "manufacturer": camera.maker or MAKER,
        "model": "Câmera simulada, para testes" if camera.simulation else camera.model or "Câmera",
    }  # fmt: skip
    if camera.place:
        about["suggested_area"] = camera.place
    if now.panel_url:
        about["configuration_url"] = f"{now.panel_url}/cameras/{camera.id}"
    return about


def optional(names: Naming) -> list[str]:
    """Tópicos que existem ou não conforme o que há na instalação."""
    found = [names.topic(f"alerts/{kind.key}") for kind in KINDS.values() if kind.sensors]
    found += [names.topic("system/gpu")]
    photo = [] if names.photo else [names.picture]
    return [*found, *(f"{topic}/details" for topic in found), *photo]
