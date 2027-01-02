"""A ligação por MQTT no painel, e o MQTT ligado dentro do Home Assistant por um botão."""

import os
import subprocess
import sys

import pytest
from pydantic import SecretStr
from sqlalchemy import select

from backend.core.crypto import decrypt
from backend.database.models import AuditLog, Integration
from backend.integrations import broker as choices
from backend.integrations import home_setup, homeassistant
from backend.integrations.home_setup import answer
from tests.broker import USERS
from tests.fakes.home_assistant import FORM, TOKEN, FakeHome, _problems
from tests.test_behavior_api import member
from tests.test_mqtt_publisher import URL, house  # noqa: F401
from tests.test_recordings_api import add_camera
from tests.test_sensors_api import connect_to

pytestmark = pytest.mark.integration
OTHER = {"broker": "other", "host": "192.168.1.10", "user": "casa"}


async def saved(app) -> Integration | None:
    async with app.state.db.session() as session:
        return await session.get(Integration, choices.KEY)


async def done(app, action: str) -> list[dict]:
    """Os detalhes de cada registro de auditoria."""
    async with app.state.db.session() as session:
        query = select(AuditLog.details).where(AuditLog.action == action).order_by(AuditLog.id)
        return [*await session.scalars(query)]


async def test_the_password_is_kept_and_never_shown(app, admin):
    first = (await admin.get(URL)).json()
    assert (first["enabled"], first["has_password"], first["status"]["state"]) == (False, False, "off")
    assert (first["config"]["broker"], first["own_port"], first["own_user"]) == ("own", 1883, "homeassistant")
    response = await admin.put(URL, json={**OTHER, "password": "segredo-da-casa"})
    assert response.status_code == 200 and response.json()["has_password"]
    assert "segredo-da-casa" not in response.text + (await admin.get(URL)).text
    row = await saved(app)
    assert row and decrypt(row.secret_encrypted, choices.PURPOSE) == "segredo-da-casa"
    # Mudar o resto não pede a senha de novo.
    assert (await admin.put(URL, json={**OTHER, "photo": False})).json()["has_password"]
    # Trocar só o endereço entregaria a senha a quem estivesse do outro lado.
    for change in ({"host": "192.168.1.66"}, {"port": 1884}):
        refused = await admin.put(URL, json={**OTHER, **change})
        assert refused.status_code == 422 and "senha" in refused.json()["error"]["fields"]["password"]
    # Com o servidor deste sistema ela não serve para nada, e não fica guardada.
    assert not (await admin.put(URL, json={})).json()["has_password"]
    told = await done(app, "integration.updated")
    assert [details["broker"] for details in told] == ["other", "other", "own"]
    assert "segredo-da-casa" not in str(told)


@pytest.mark.parametrize(
    ("values", "field"),
    [
        ({"broker": "other"}, "host"),
        ({"broker": "other", "host": "mqtt"}, "host"),
        ({"prefix": "Minha Casa"}, "prefix"),
        ({"prefix": "homeassistant"}, "prefix"),
        ({"discovery_prefix": "smartguard"}, "discovery_prefix"),
        ({"port": 0}, "port"),
    ],
)
async def test_each_refusal_points_to_its_field(admin, values, field):
    refused = await admin.put(URL, json=values)
    assert refused.status_code == 422 and [*refused.json()["error"]["fields"]] == [field]


async def test_only_who_manages_settings_has_access(admin, new_browser):
    other = await member(admin, new_browser, "operator")
    for call in (
        other.get(URL), other.put(URL, json={}), other.post(f"{URL}/test"), other.get(f"{URL}/house"),
        other.post(f"{URL}/house", json={"address": "192.168.1.5"}),
    ):  # fmt: skip
        assert (await call).status_code == 403


def test_the_password_for_the_home_is_shown_only_on_the_server(settings):
    command = [sys.executable, "-m", "backend.cli", "home-assistant"]
    shown = subprocess.run(command, capture_output=True, text=True, env=os.environ)
    assert shown.returncode == 1 and "MQTT_HA_PASSWORD" in shown.stderr
    env = {**os.environ, "SMARTGUARD_MQTT_HA_PASSWORD": "abc-123", "SMARTGUARD_MQTT_PUBLIC_PORT": "11883"}
    shown = subprocess.run(command, capture_output=True, text=True, env=env)
    assert shown.returncode == 0 and all(text in shown.stdout for text in ("abc-123", "11883", "homeassistant"))


# ---------------------------------------------------------------- dentro do Home Assistant


@pytest.fixture
async def home(app, settings):
    """O Home Assistant da casa, e a API com a senha que ele usa no servidor MQTT."""
    password = SecretStr(USERS["homeassistant"])
    app.state.settings = settings.model_copy(update={"mqtt_ha_password": password})
    fake = FakeHome()
    await fake.start()
    yield fake
    await fake.stop()
    app.state.settings = settings


async def look(admin) -> dict:
    return (await admin.get(f"{URL}/house")).json()


@pytest.mark.parametrize("supervised", [False, True])
async def test_one_button_connects_the_home_and_the_items_appear(app, admin, home, house, broker, supervised):  # noqa: F811
    await add_camera(admin)
    address = broker.inner_address
    assert (await look(admin))["state"] == "missing"
    assert (await admin.post(f"{URL}/house", json={"address": address})).status_code == 409
    await connect_to(app, home)
    refused = await admin.post(f"{URL}/house", json={"address": address})
    assert refused.status_code == 409 and "Ligue primeiro" in refused.json()["error"]["message"]
    await house.connect()
    found = await look(admin)
    assert (found["state"], found["admin"], found["mqtt"], found["items"]) == ("ready", True, False, 0)

    home.supervised = supervised
    answered = await admin.post(f"{URL}/house", json={"address": address})
    assert answered.status_code == 200 and answered.json()["mqtt"]
    published = (await house.status())["entities"]

    async def arrived() -> dict | None:
        found = await look(admin)
        return found if found["items"] == published else None

    found = await house.until(arrived)
    assert found["page"] == f"{home.address}/config/devices/device/smartguard_ai"
    assert await done(app, "integration.installed") == [{"address": address}]
    # Uma segunda vez não cabe.
    again = await admin.post(f"{URL}/house", json={"address": address})
    assert again.status_code == 409 and "já tem uma ligação MQTT" in again.json()["error"]["message"]
    await house.save(enabled=False)
    await house.until(lambda: not home.created)


async def test_a_common_account_reads_but_cannot_install(app, admin, home, house, broker):  # noqa: F811
    await house.connect()
    await connect_to(app, home)
    home.admin = False
    assert (await look(admin))["admin"] is False
    refused = await admin.post(f"{URL}/house", json={"address": broker.inner_address})
    assert refused.status_code == 422 and "token" in refused.json()["error"]["fields"]
    # Um token de administrador, usado só agora.
    home.admin, home.token = True, "token-da-pessoa"
    body = {"address": broker.inner_address, "token": "token-da-pessoa"}
    assert (await admin.post(f"{URL}/house", json=body)).status_code == 200 and home.entries
    async with app.state.db.session() as session:
        row = await session.get(Integration, homeassistant.KEY)
    assert decrypt(row.secret_encrypted, homeassistant.PURPOSE) == TOKEN


async def test_an_address_the_home_cannot_reach_leaves_nothing_behind(app, admin, home, house):  # noqa: F811
    await house.connect()
    await connect_to(app, home)
    refused = await admin.post(f"{URL}/house", json={"address": "127.0.0.1"})
    assert refused.status_code == 422 and "address" in refused.json()["error"]["fields"]
    # Um endereço reservado para documentação: não existe em rede nenhuma.
    refused = await admin.post(f"{URL}/house", json={"address": "192.0.2.1"})
    assert refused.status_code == 409 and "192.0.2.1, porta 1883" in refused.json()["error"]["message"]
    assert not home.flows and not home.entries


async def test_the_home_out_of_reach_is_told(app, admin, home):
    await connect_to(app, home)
    await home.stop()
    found = await look(admin)
    assert found["state"] == "error" and "não há Home Assistant nesta porta" in found["detail"]
    with pytest.raises(homeassistant.HomeAssistantError, match="não há Home Assistant nesta porta"):
        await home_setup.configure(
            homeassistant.Link(home.address, TOKEN), host="a", port=1, user="b", password="c"
        )  # fmt: skip


def test_the_form_is_answered_even_if_it_changes():
    values = {"broker": "192.168.1.5", "port": 11883, "username": "homeassistant", "password": "x"}
    given = answer(FORM, values)
    assert not _problems(FORM, given)
    assert given["protocol"] == "5" and given["port"] == 11883
    assert given["other_settings"] == {"set_client_cert": False, "set_ca_cert": "off", "transport": "tcp"}
    # Como era em 2024: outros campos, e sem a parte recolhida.
    old = [
        {"name": "broker", "required": True, "selector": {"text": {}}},
        {"name": "port", "required": True, "default": 1883, "selector": {"number": {"min": 1}}},
        {"name": "username", "optional": True, "selector": {"text": {}}},
        {"name": "advanced_options", "required": False, "type": "boolean"},
        {"name": "novidade", "required": True, "selector": {"number": {"min": 15}}},
        {"name": "modo", "required": True, "selector": {"select": {"options": [{"value": "a", "label": "A"}]}}},
    ]
    assert answer(old, values) == {
        "broker": "192.168.1.5", "port": 11883, "username": "homeassistant", "novidade": 15, "modo": "a",
    }  # fmt: skip
