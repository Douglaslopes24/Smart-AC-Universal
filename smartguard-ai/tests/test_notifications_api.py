"""Alertas no painel: os canais, quem recebe, o registro do que foi enviado e quem pode ver tudo isso."""

import json
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from backend.api.errors import ApiError
from backend.api.routers.notifications import RecipientIn, _address
from backend.core.bus import dumps
from backend.core.clock import utcnow
from backend.core.crypto import decrypt
from backend.database.models import AuditLog, Integration, Notification, Recipient
from backend.notifications import state
from tests.fakes import telegram, whatsapp
from tests.test_behavior_api import happened, member, store
from tests.test_incidents import book, follow  # noqa: F401
from tests.test_notifier import service  # noqa: F401
from tests.test_recordings_api import add_camera, ago, iso

pytestmark = pytest.mark.integration
API = "/api/v1"
TELEGRAM, WHATSAPP = f"{API}/integrations/telegram", f"{API}/integrations/whatsapp"
PEOPLE, SENT = f"{API}/notifications/recipients", f"{API}/notifications"
ANA = {"name": "Ana", "channel": "telegram", "address": "777"}
META = {"phone_id": whatsapp.PHONE_ID, "account_id": whatsapp.ACCOUNT_ID}


async def status(app, channel: str, **values) -> None:
    """O que o serviço de alertas contaria."""
    now = {"state": "online", "detail": None, "since": utcnow(), "simulation": True, "info": {}, **values}
    await app.state.redis.set(state.status_key(channel), dumps(now), ex=60)


def problem(answer, field: str) -> str:
    assert answer.status_code in (409, 422), answer.text
    return answer.json()["error"]["fields"][field]


# ---------------------------------------------------------------- canais


async def test_a_token_goes_in_and_never_comes_out(app, admin):
    assert (await admin.get(TELEGRAM)).json()["status"]["state"] == "off"
    assert "Cole o token" in problem(await admin.put(TELEGRAM, json={}), "token")
    assert "Copie inteiro" in problem(await admin.put(TELEGRAM, json={"token": "abc"}), "token")
    answer = await admin.put(TELEGRAM, json={"token": f" {telegram.TOKEN} "})
    assert answer.status_code == 200
    assert telegram.TOKEN not in answer.text
    shown = answer.json()
    assert (shown["enabled"], shown["has_token"], shown["status"]["state"]) == (True, True, "unknown")
    await status(app, "telegram", info={"username": "casa_bot"})
    shown = (await admin.get(TELEGRAM)).json()
    assert (shown["status"]["state"], shown["status"]["simulation"]) == ("online", True)
    # Desligar não pede o token de novo.
    answer = await admin.put(TELEGRAM, json={"enabled": False})
    assert (answer.json()["has_token"], answer.json()["status"]["state"]) == (True, "off")
    async with app.state.db.session() as session:
        saved = await session.get(Integration, "telegram")
        logs = [*await session.scalars(select(AuditLog).where(AuditLog.action == "integration.updated"))]
    assert telegram.TOKEN not in (saved.secret_encrypted or "")
    assert decrypt(saved.secret_encrypted, "telegram") == telegram.TOKEN
    assert telegram.TOKEN not in json.dumps([log.details for log in logs])
    assert (await admin.delete(TELEGRAM)).status_code == 204
    assert (await admin.delete(TELEGRAM)).status_code == 204
    assert not (await admin.get(TELEGRAM)).json()["has_token"]


async def test_the_whatsapp_account_and_its_templates(app, admin):
    wrong = await admin.put(WHATSAPP, json={"phone_id": "1", "account_id": "x", "token": "y"})
    assert {"phone_id", "account_id"} <= wrong.json()["error"]["fields"].keys()
    same = {**META, "account_id": whatsapp.PHONE_ID, "token": whatsapp.TOKEN}
    assert "O da conta é outro" in problem(await admin.put(WHATSAPP, json=same), "account_id")
    answer = await admin.put(WHATSAPP, json={**META, "token": whatsapp.TOKEN})
    assert answer.status_code == 200
    assert whatsapp.TOKEN not in answer.text
    assert (answer.json()["phone_id"], answer.json()["account_id"]) == (whatsapp.PHONE_ID, whatsapp.ACCOUNT_ID)
    # Sem conexão, não há a quem pedir os modelos. Mas dá para copiá-los à mão.
    assert (await admin.post(f"{WHATSAPP}/templates")).status_code == 409
    shown = (await admin.get(f"{WHATSAPP}/templates")).json()
    assert [(item["kind"], item["header"], item["status"]) for item in shown] == [
        ("photo", "IMAGE", None), ("video", "VIDEO", None), ("text", None, None),
    ]  # fmt: skip
    assert "{{1}}" in shown[0]["body"]
    await status(app, "whatsapp", info={"templates": {"photo": {"status": "REJECTED", "reason": "TAG"}}})
    assert (await admin.get(f"{WHATSAPP}/templates")).json()[0]["reason"] == "TAG"
    assert (await admin.post(f"{WHATSAPP}/templates")).status_code == 202
    assert await app.state.redis.get(state.TEMPLATES_KEY)
    both = (await admin.get(f"{SENT}/channels")).json()
    assert [(item["channel"], item["has_token"]) for item in both] == [("telegram", False), ("whatsapp", True)]


async def test_the_address_of_the_bot_and_who_opened_it(app, admin):
    assert (await admin.post(f"{TELEGRAM}/invite")).status_code == 409
    await admin.put(TELEGRAM, json={"token": telegram.TOKEN})
    await status(app, "telegram", info={"username": "casa_bot"})
    links = (await admin.post(f"{TELEGRAM}/invite")).json()
    code = links["person"].removeprefix("https://t.me/casa_bot?start=")
    assert links["group"] == f"https://t.me/casa_bot?startgroup={code}"
    assert 0 < await app.state.redis.ttl(state.invite_key(code)) <= 3600
    for number, name, minutes in ((777, "Ana", 5), (-55, "Família", 1)):
        chat = {
            "id": str(number), "name": name, "group": number < 0, "username": None, "invited_at": None,
            "at": ago(minutes=minutes),
        }  # fmt: skip
        await app.state.redis.hset(state.CHATS_KEY, str(number), dumps(chat))
    ana = (await admin.post(PEOPLE, json=ANA)).json()
    chats = (await admin.get(f"{TELEGRAM}/chats")).json()
    assert [(chat["name"], chat["group"], chat["recipient_id"]) for chat in chats] == [
        ("Família", True, None), ("Ana", False, ana["id"]),
    ]  # fmt: skip


# ---------------------------------------------------------------- quem recebe


@pytest.mark.parametrize(
    ("typed", "saved"),
    [
        ("+55 (11) 99999-0000", "5511999990000"), ("5511999990000", "5511999990000"),
        ("0055 11 99999 0000", "5511999990000"), ("+1 555 010 9999", "15550109999"),
        ("001 555 010 9999", "15550109999"), ("11 99999-0000", "código do país"), ("99999-0000", "código do país"),
        ("011 99999-0000", "código do país"),
        ("+55 11", "incompleto"), ("meu número", "só números"), ("٥٥١١٩٩٩٩٩٠٠٠٠", "só números"),
    ],
)  # fmt: skip
def test_phone_numbers_as_people_type_them(typed, saved):
    person = RecipientIn(name="Rui", channel="whatsapp", address=typed)
    if saved.isdecimal():
        assert _address(person) == saved
        return
    with pytest.raises(ApiError, match=saved):
        _address(person)


@pytest.mark.parametrize("typed", ["@ana", "0", "12 34", "--5", "1" * 21])
def test_a_chat_number_is_only_digits(typed):
    with pytest.raises(ApiError, match="só tem algarismos"):
        _address(RecipientIn(name="Ana", channel="telegram", address=typed))


async def test_people_are_added_changed_and_removed(app, admin):
    gate = await add_camera(admin)
    body = {
        **ANA, "min_level": "critical", "off": ["vehicle", "vehicle"], "camera_ids": [str(gate)],
        "schedules": [{"days": [5, 6], "start": "22:00", "end": "06:00"}],
        "system": ["storage"], "can_answer": True,
    }  # fmt: skip
    ana = (await admin.post(PEOPLE, json=body)).json()
    assert (ana["off"], ana["camera_ids"], ana["system"]) == (["vehicle"], [str(gate)], ["storage"])
    assert ana["schedules"] == [{"days": [5, 6], "start": "22:00", "end": "06:00"}]
    assert "Ana" in problem(await admin.post(PEOPLE, json={**ANA, "name": "Outra"}), "address")
    assert "não existe mais" in problem(
        await admin.post(PEOPLE, json={**ANA, "camera_ids": [str(uuid.uuid4())]}), "camera_ids"
    )
    assert "voo" in problem(await admin.post(PEOPLE, json={**ANA, "off": ["voo"]}), "off")
    # A resposta pelo WhatsApp precisaria de um servidor aberto na internet.
    rui = {"name": "Rui", "channel": "whatsapp", "address": "+55 11 99999-0000", "can_answer": True}
    rui = (await admin.post(PEOPLE, json=rui)).json()
    assert (rui["address"], rui["can_answer"]) == ("5511999990000", False)
    assert [person["name"] for person in (await admin.get(PEOPLE)).json()] == ["Ana", "Rui"]

    async def since():
        async with app.state.db.session() as session:
            return (await session.get(Recipient, uuid.UUID(ana["id"]))).since

    async with app.state.db.session() as session:
        await session.execute(update(Recipient).values(problem="Bloqueou o robô."))
    first = await since()
    url = f"{PEOPLE}/{ana['id']}"
    renamed = (await admin.put(url, json={**body, "name": "Ana Maria"})).json()
    assert (renamed["name"], renamed["problem"], await since()) == ("Ana Maria", "Bloqueou o robô.", first)
    moved = (await admin.put(url, json={**body, "address": "778"})).json()
    assert moved["problem"] is None
    assert await since() > first
    assert "Rui" not in problem(await admin.post(PEOPLE, json={**ANA, "address": "778"}), "address")

    paused = (await admin.put(f"{url}/pause", json={"minutes": 60})).json()
    assert paused["paused_until"] > iso(utcnow() + timedelta(minutes=59))
    assert (await admin.put(f"{url}/pause", json={"minutes": 0})).json()["paused_until"] is None

    waiting = (await admin.post(f"{url}/test")).json()
    assert (waiting["status"], waiting["kind"]) == ("waiting", "test")
    assert (await admin.delete(url)).status_code == 204
    assert (await admin.delete(url)).status_code == 404
    (left,) = (await admin.get(SENT)).json()["items"]
    assert (left["status"], left["error"]) == ("canceled", "O destinatário foi excluído.")
    assert (left["recipient_id"], left["recipient_name"]) == (None, "Ana")
    async with app.state.db.session() as session:
        actions = [*await session.scalars(select(AuditLog.action).where(AuditLog.entity == "recipient"))]
    assert {"recipient.created", "recipient.updated", "recipient.tested", "recipient.deleted"} <= {*actions}


# ---------------------------------------------------------------- registro


async def test_the_record_filters_pages_and_tries_again(app, admin):
    ana = (await admin.post(PEOPLE, json=ANA)).json()
    moment = ago(hours=30)

    def message(number: int, **changes) -> Notification:
        values = {
            "recipient_id": uuid.UUID(ana["id"]), "recipient_name": "Ana", "channel": "telegram",
            "kind": "incident", "key": str(number), "title": f"Mensagem {number}", "happened_at": moment,
            "status": "sent", "created_at": moment, "sent_at": moment,
        }  # fmt: skip
        return Notification(**{**values, **changes})

    await store(
        app, *(message(number) for number in range(3)),
        message(3, status="failed", error="Não deu.", attempts=20, sent_at=None),
        message(4, channel="whatsapp", status="canceled", recipient_id=None, sent_at=None),
    )  # fmt: skip

    async def titles(**params) -> list[str]:
        found, cursor = [], None
        while True:
            page = await admin.get(SENT, params={**params, "limit": 2, **({"cursor": cursor} if cursor else {})})
            assert page.status_code == 200, page.text
            found += [item["title"] for item in page.json()["items"]]
            cursor = page.json()["next"]
            if cursor is None:
                return sorted(found)

    assert await titles() == [f"Mensagem {number}" for number in range(5)]
    assert await titles(status=["failed", "canceled"]) == ["Mensagem 3", "Mensagem 4"]
    assert await titles(channel="whatsapp") == ["Mensagem 4"]
    assert len(await titles(recipient_id=ana["id"])) == 4
    assert await titles(incident_id=str(uuid.uuid4())) == []
    assert (await admin.get(PEOPLE)).json()[0]["last_sent_at"] is not None

    rows = {item["title"]: item["id"] for item in (await admin.get(SENT)).json()["items"]}
    again = (await admin.post(f"{SENT}/{rows['Mensagem 3']}/retry")).json()
    assert (again["status"], again["attempts"], again["error"]) == ("waiting", 0, None)
    assert again["created_at"] > iso(ago(seconds=30))  # ou sairia da fila por estar velha
    assert (await admin.post(f"{SENT}/{rows['Mensagem 3']}/retry")).status_code == 409
    assert (await admin.post(f"{SENT}/{uuid.uuid4()}/retry")).status_code == 404


async def test_only_who_manages_alerts_sees_phones_and_messages(admin, new_browser):
    for role in ("operator", "viewer"):
        browser = await member(admin, new_browser, role)
        for url in (PEOPLE, SENT, f"{SENT}/channels", TELEGRAM, WHATSAPP, f"{TELEGRAM}/chats"):
            assert (await browser.get(url)).status_code == 403, url
        assert (await browser.post(PEOPLE, json=ANA)).status_code == 403
        assert (await browser.put(TELEGRAM, json={"token": telegram.TOKEN})).status_code == 403


@pytest.mark.parametrize(
    ("typed", "saved"),
    [
        (" https://192.168.1.20/ ", "https://192.168.1.20"), ("", ""), ("https://casa.exemplo.com:8443", None),
        ("192.168.1.20", "navegador"), ("javascript:alert(1)", "navegador"), ("https://a b", "navegador"),
        ("https://eu:senha@casa.com", "navegador"),
    ],
)  # fmt: skip
async def test_the_address_of_the_panel(admin, typed, saved):
    answer = await admin.put(f"{API}/system/settings/alerts", json={"panel_url": typed})
    if saved == "navegador":
        assert "navegador" in problem(answer, "panel_url")
        return
    assert answer.status_code == 200, answer.text
    assert answer.json()["panel_url"] == (typed if saved is None else saved)


# ---------------------------------------------------------------- do painel ao celular


async def test_everything_done_in_the_panel_reaches_the_phone(admin, service, book):  # noqa: F811
    """Do token colado na tela ao alerta no celular, sem escrever nada direto no banco."""
    gate = await add_camera(admin)
    await admin.put(TELEGRAM, json={"token": telegram.TOKEN})

    async def connected():
        return (await admin.get(TELEGRAM)).json()["status"]["state"] == "online"

    await service.until(connected)
    link = (await admin.post(f"{TELEGRAM}/invite")).json()["person"]
    service.telegram.write(777, f"/start {link.partition('=')[2]}", "Ana")

    async def chats():
        return (await admin.get(f"{TELEGRAM}/chats")).json()

    (chat,) = await service.until(chats)
    assert chat["invited_at"]
    body = {"name": chat["name"], "channel": "telegram", "address": chat["id"], "can_answer": True, "video": False}
    ana = (await admin.post(PEOPLE, json=body)).json()
    test = (await admin.post(f"{PEOPLE}/{ana['id']}/test")).json()

    async def arrived():
        found = (await admin.get(SENT, params={"recipient_id": ana["id"]})).json()["items"]
        return next((item for item in found if item["id"] == test["id"] and item["status"] == "sent"), None)

    sent = await service.until(arrived)
    assert sent["is_simulation"]
    assert "Funcionou" in sent["body"]
    incident = await service.happen(book, happened(gate, utcnow()))

    async def told():
        found = (await admin.get(SENT, params={"incident_id": str(incident.id)})).json()["items"]
        return found if found and found[0]["status"] == "sent" else None

    (alert,) = await service.until(told)
    assert (alert["title"], alert["level"]) == ("Entrada em área restrita: Jardim", "suspect")
    assert "Câmera: Portão" in alert["body"]
