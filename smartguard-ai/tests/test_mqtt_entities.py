"""O que é contado ao Home Assistant: as regras, sem banco nem rede."""

import json
import uuid
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from backend.behavior.registry import OCCURRENCES
from backend.core.ids import uuid7
from backend.core.mqtt import MqttServer
from backend.database.models import BehaviorEvent, Incident
from backend.integrations import alerts, broker, entities
from backend.integrations.alerts import KINDS, alert_of, fresh, kinds_of
from backend.integrations.entities import CameraNow, Naming, Now, messages, slugs
from backend.integrations.panorama import _Counts
from backend.notifications.message import Place

NOON = datetime(2027, 1, 2, 15, 0, tzinfo=UTC)
PLACE = Place("Casa da praia", ZoneInfo("America/Sao_Paulo"))
NAMES = Naming("smartguard_ab12cd34ef")
GATE, YARD = uuid7(), uuid7()


def incident(*rules: str, score: int = 60, level: str = "suspect", at: datetime = NOON, **changes) -> Incident:
    values = {
        "id": uuid7(), "theme": "people", "title": "Entrada em área restrita", "started_at": at, "ended_at": at,
        "open": True, "score": score, "level": level, "stage": "confirmed", "notify": True, "events": len(rules),
        "reasons": [{"key": rule, "points": 30, "times": 1, "places": []} for rule in rules or ("intrusion",)],
        "lead_id": None, "camera_ids": [GATE], "environment_name": "Frente", "is_simulation": False,
        "sources": [{"kind": "camera", "id": str(GATE), "name": "Portão"}], "review": "pending", "created_at": at,
    }  # fmt: skip
    return Incident(**{**values, **changes})


def lead(rule: str = "intrusion", **changes) -> BehaviorEvent:
    values = {
        "id": uuid7(), "rule": rule, "kind": "person", "details": {"seconds": 9}, "zone_name": "Jardim",
        "occurred_at": NOON, "active": True, "is_simulation": False,
    }  # fmt: skip
    return BehaviorEvent(**{**values, **changes})


def now(*found: Incident, **changes) -> Now:
    shown = tuple(alert for item in found if (alert := alert_of(item, lead())))
    cameras = (
        CameraNow(GATE, "Portão", place="Frente", maker="Intelbras", model="VIP 1230", status="online",
                  recording=True, people=2),
        CameraNow(YARD, "Quintal", simulation=True, status="offline", recording=False),
    )  # fmt: skip
    values = {"place": PLACE, "at": NOON, "panel_url": "https://192.168.1.20", "cameras": cameras, "alerts": shown}
    return Now(**{**values, **changes})


# ---------------------------------------------------------------- servidor


def test_the_server_that_comes_with_the_system_needs_nothing(settings):
    config = broker.read({})
    server = broker.server_of(config, None, settings)
    assert (server.host, server.port, server.user) == (settings.mqtt_host, settings.mqtt_port, None)
    assert config.prefix == "smartguard" and config.discovery_prefix == "homeassistant"


def test_another_server_is_checked_before_it_is_used(settings):
    from backend.core.crypto import encrypt

    config = broker.MqttConfig(broker="other", host=" 192.168.1.10 ", port=8883, user=" casa ", tls=True)
    server = broker.server_of(config, encrypt("segredo", broker.PURPOSE), settings)
    assert server == MqttServer("192.168.1.10", 8883, "casa", "segredo", tls=True)
    assert "segredo" not in repr(server)
    for values, message in (
        ({"broker": "other"}, "Informe o endereço"),
        ({"broker": "other", "host": "redis"}, "é do próprio servidor"),
        ({"broker": "other", "host": "127.0.0.1"}, "não pode ser de um servidor MQTT"),
        ({"prefix": "Câmeras"}, "letras minúsculas"),
        ({"prefix": "a//b"}, "letras minúsculas"),
        ({"prefix": "casa/#"}, "letras minúsculas"),
        ({"prefix": "frigate"}, "já é usado"),
        ({"prefix": "homeassistant/smartguard"}, "já é usado"),
    ):
        with pytest.raises(ValidationError, match=message):
            broker.MqttConfig(**values)
    assert broker.MqttConfig(prefix=" casa/vigia/ ").prefix == "casa/vigia"


# ---------------------------------------------------------------- alertas


def test_every_rule_is_some_kind_of_alert():
    assert {rule for kind in KINDS.values() for rule in kind.rules} == OCCURRENCES.keys()
    assert sum(len(kind.rules) for kind in KINDS.values()) == len(OCCURRENCES)
    assert kinds_of([{"key": "standing"}, {"key": "period"}, {"key": "climbing"}]) == ("intrusion", "suspicious")
    assert kinds_of([{"key": "smoke"}, {"key": "fire"}]) == ("fire", "smoke")


@pytest.mark.parametrize(
    "changes",
    [
        {"notify": False},
        {"level": "info", "score": 10},
        {"review": "harmless"},
        {"review": "mistaken"},
        {"reasons": []},
    ],
)
def test_what_is_not_an_alert(changes):
    assert alert_of(incident(**changes), None) is None
    assert alert_of(incident(review="confirmed"), None)


def test_an_alert_is_told_once_and_again_only_when_it_gets_worse():
    def found(*items, told=None, at=NOON):
        shown = [alert for item in items if (alert := alert_of(item, None))]
        alerts_, wait = fresh(shown, told or {}, at)
        return [alert.incident.id for alert in alerts_], wait and wait.total_seconds()

    calm, serious = incident("dwell", score=30, level="attention"), incident("fire", score=80, level="critical")
    # Nos primeiros segundos ainda pode mudar de nome e de nota. O que é crítico não espera.
    assert found(calm) == ([], 6)
    assert found(calm, serious) == ([serious.id], 6)
    later = NOON + timedelta(seconds=7)
    assert found(calm, at=later) == ([calm.id], None)
    told = {str(calm.id): ("suspicious", "attention")}
    assert found(calm, told=told, at=later) == ([], None)
    calm.level, calm.score = "suspect", 55
    assert found(calm, told=told, at=later) == ([calm.id], None)
    told = {str(calm.id): ("suspicious", "suspect")}
    assert found(calm, told=told, at=later) == ([], None)
    calm.reasons = [*calm.reasons, {"key": "crossing", "points": 5}]
    assert found(calm, told=told, at=later) == ([calm.id], None)
    # Melhorar não é novidade.
    told = {str(calm.id): ("fire", "critical")}
    assert found(calm, told=told, at=later) == ([], None)


def test_the_alert_can_be_read_aloud():
    alert = alert_of(incident("crossing", score=91, level="critical"), lead("crossing", details={}))
    text = alerts.sentence(alert, now=NOON, place=PLACE)
    assert text.startswith("Portão, 12:00. ") and text.endswith(". Risco 91 de 100.")
    assert ".." not in text
    alert = alert_of(incident(is_simulation=True, sources=[], camera_ids=[]), None)
    assert alerts.sentence(alert, now=NOON, place=PLACE) == "Teste com câmera simulada. 12:00. Risco 60 de 100."


# ---------------------------------------------------------------- tópicos


def test_topics_follow_the_names_of_the_cameras():
    old, new, strange, taken = uuid7(), uuid7(), uuid7(), uuid7()
    cameras = [
        CameraNow(new, "camera 01"), CameraNow(strange, "🏠"), CameraNow(old, "Câmera 01"),
        CameraNow(taken, "Câmera 01 2"),
    ]  # fmt: skip
    assert slugs(cameras) == {old: "camera_01", new: "camera_01_2", strange: "camera", taken: "camera_01_2_2"}


def test_each_value_has_its_own_topic():
    said = messages(now(incident("crossing", score=91, level="critical"), score=91), NAMES)
    values = {
        topic.removeprefix("smartguard/"): text for topic, text in said.items() if topic.startswith("smartguard")
    }
    assert values["cameras/portao/status"] == "online" and values["cameras/quintal/status"] == "offline"
    assert values["cameras/portao/people"] == "2" and values["cameras/quintal/people"] == "None"
    assert values["cameras/portao/recording"] == "ON" and values["cameras/quintal/recording"] == "OFF"
    assert values["cameras/portao/alert"] == "ON" and values["cameras/quintal/alert"] == "OFF"
    assert values["stats/people"] == "2" and values["stats/cameras_offline"] == "1"
    assert json.loads(values["stats/cameras_offline/details"]) == {"cameras": ["Quintal"]}
    assert values["risk/score"] == "91"
    on = {key for key in KINDS if values.get(f"alerts/{key}") == "ON"}
    assert on == {"intrusion"}
    assert values["alerts/fire"] == values["alerts/smoke"] == values["alerts/water"] == "OFF"
    about = json.loads(values["alerts/intrusion/details"])
    assert about["score"] == 91 and about["level_name"] == "Crítico" and about["cameras"] == ["Portão"]
    assert about["since"] == "2027-01-02T12:00:00-03:00" and about["place"] == "Frente"
    assert about["url"].startswith("https://192.168.1.20/incidentes/")
    assert values["alerts/fire/details"] == "{}"
    assert values["system/problem"] == "OFF"
    # A situação do sistema só é contada depois de todo o resto, por quem publica.
    assert "system/status" not in values
    # A explicação sai antes do valor: uma automação que reage ao valor já encontra a certa.
    order = list(said)
    assert all(order.index(t.removesuffix("/details")) > order.index(t) for t in order if t.endswith("/details"))


def described(said: dict[str, str]) -> dict[str, dict]:
    return {
        t.removeprefix("homeassistant/"): json.loads(v) for t, v in said.items() if t.startswith("homeassistant")
    }


def test_home_assistant_gets_what_it_needs_to_create_each_item():
    found = described(messages(now(), NAMES))
    asked = {
        "sensor/people": "Pessoas", "binary_sensor/intrusion": "Invasão",
        "binary_sensor/suspicious": "Comportamento suspeito", "binary_sensor/fire": "Fogo",
        "binary_sensor/smoke": "Fumaça", "binary_sensor/water": "Água", "binary_sensor/server": "Servidor",
        "sensor/cameras_offline": "Câmeras sem conexão", "sensor/storage": "Armazenamento",
        "sensor/risk": "Nota de risco",
    }  # fmt: skip
    for key, name in asked.items():
        component, item = key.split("/")
        about = found[f"{component}/{NAMES.node}/{item}/config"]
        assert about["name"] == name and about["device"]["name"] == "SmartGuard AI"
        # O que foi pedido aparece na tela principal do equipamento, e não entre os diagnósticos.
        assert "entity_category" not in about
    ids = [about["unique_id"] for about in found.values()]
    assert len(set(ids)) == len(ids)
    for topic, about in found.items():
        assert about["origin"]["name"] == "SmartGuard AI"
        # Só o item que mostra se o servidor está de pé continua valendo com ele parado.
        assert ("availability_topic" in about) != topic.endswith("/server/config")
        assert about.get("state_topic") or about["image_topic"]
    camera = found[f"sensor/{NAMES.node}/{GATE.hex}_people/config"]["device"]
    assert (
        camera["name"] == "Portão" and camera["suggested_area"] == "Frente" and camera["via_device"] == NAMES.node
    )
    assert (camera["manufacturer"], camera["model"]) == ("Intelbras", "VIP 1230")
    other = found[f"sensor/{NAMES.node}/{YARD.hex}_people/config"]["device"]
    assert other["model"] == "Câmera simulada, para testes" and "suggested_area" not in other


def test_items_exist_only_when_there_is_something_to_show():
    keys = {item.key for item in entities.items(now(), NAMES)}
    assert not keys & {"gpu", "gas", "heat"}
    full = now(gpu=40, sensors=frozenset({"co", "temperature"}), panel_url="")
    found = described(messages(full, NAMES))
    assert {f"{kind}/{NAMES.node}/{key}/config" for kind, key in (
        ("sensor", "gpu"), ("binary_sensor", "gas"), ("binary_sensor", "heat"),
    )} <= found.keys()  # fmt: skip
    assert all("configuration_url" not in about["device"] for about in found.values())
    # Sem a foto, o item dela some e o que estava guardado é apagado.
    private = Naming(NAMES.node, photo=False)
    assert not [topic for topic in messages(now(), private) if "/image/" in topic]
    assert private.picture in entities.optional(private) and NAMES.picture not in entities.optional(NAMES)


def test_a_camera_turned_off_is_not_a_camera_down():
    cameras = (CameraNow(GATE, "Portão", status="disabled", recording=False),)
    said = messages(now(cameras=cameras), NAMES)
    assert said["smartguard/cameras/portao/status"] == "disabled"
    assert said["smartguard/stats/cameras_offline"] == "0" and said["smartguard/stats/people"] == "None"
    about = described(said)[f"binary_sensor/{NAMES.node}/{GATE.hex}_connection/config"]
    assert "else 'None'" in about["value_template"]


def test_the_worst_incident_speaks_for_its_kind_and_its_camera():
    mild = incident("intrusion", score=40, level="attention", title="Leve")
    bad = incident("crossing", "standing", score=80, level="critical", title="Grave", camera_ids=[GATE, YARD])
    said = messages(now(mild, bad), NAMES)
    for topic in ("alerts/intrusion", "alerts/suspicious", "cameras/portao/alert", "cameras/quintal/alert"):
        assert said[f"smartguard/{topic}"] == "ON"
        assert json.loads(said[f"smartguard/{topic}/details"])["title"] == "Grave"


# ---------------------------------------------------------------- pessoas


def test_the_count_rises_at_once_and_falls_only_if_it_lasts():
    counts, gate = _Counts(), uuid.uuid4()

    def at(seconds: float, count: int | None) -> int | None:
        return counts.steady(gate, count, NOON + timedelta(seconds=seconds))

    assert [at(0, 1), at(0.5, 3), at(1, 2), at(3, 3)] == [1, 3, 3, 3]
    assert at(10, 1) == 3 and counts.next_in(NOON + timedelta(seconds=11)) == 2
    assert at(12, 0) == 3
    assert at(13.1, 0) == 0 and counts.next_in(NOON) is None
    # Sem ninguém olhando, não se sabe. E isso não espera.
    assert [at(14, 2), at(14.1, None), at(14.2, 1)] == [2, None, 1]
    at(20, 0)
    counts.keep_only(set())
    assert counts.next_in(NOON) is None
