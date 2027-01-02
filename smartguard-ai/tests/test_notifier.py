"""O serviço de alertas inteiro, com banco e Redis de verdade e os dois aplicativos de mentira do outro lado."""

import asyncio
import inspect
import json
import subprocess
import uuid
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select, update

from backend.cameras import state as cameras_state
from backend.core.clock import utcnow
from backend.core.crypto import encrypt
from backend.core.ids import uuid7
from backend.database.models import AuditLog, Clip, Incident, Integration, Notification, Recipient
from backend.integrations.worker import IntegrationsWorker
from backend.notifications import decision, state, worker
from backend.notifications.worker import NotifierWorker
from backend.recorder.files import clip_folder
from backend.risk_engine.view import UPDATED, summary
from backend.tracking.files import photo_path
from tests.fakes import telegram, whatsapp
from tests.media import brightness, brightness_at, record, reopen
from tests.test_behavior_api import happened, passage, picture, store
from tests.test_incidents import book, follow  # noqa: F401
from tests.test_recordings_api import add_camera, ago

pytestmark = pytest.mark.integration
ANA, GROUP, RUI = 777, -55, "5511999990000"
SETTINGS = "/api/v1/system/settings/alerts"


class Network(httpx.AsyncBaseTransport):
    """A internet do servidor: leva aos aplicativos de mentira, pode cair e pode emperrar."""

    def __init__(self) -> None:
        self.telegram, self.whatsapp = telegram.FakeTelegram(), whatsapp.FakeWhatsApp()
        self.down = False
        self.gate: asyncio.Event | None = None

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("sem internet", request=request)
        if self.gate and ("/send" in request.url.path or request.url.path.endswith("/messages")):
            await self.gate.wait()
        fake = {"telegram.teste": self.telegram, "whatsapp.teste": self.whatsapp}[request.url.host]
        return await httpx.ASGITransport(app=fake.app).handle_async_request(request)


class Service:
    """O serviço ligado, e o que dá para fazer com ele de fora."""

    def __init__(self, app, settings) -> None:
        self.app, self.network = app, Network()
        urls = {"telegram_url": "http://telegram.teste", "whatsapp_url": "http://whatsapp.teste/v26.0"}
        self.settings = settings.model_copy(update=urls)
        self.telegram, self.whatsapp = self.network.telegram, self.network.whatsapp

    def start(self) -> None:
        self.worker = NotifierWorker(self.settings)
        for line in self.worker.lines.values():
            line.http = httpx.AsyncClient(transport=self.network)
        self.job = asyncio.create_task(self.worker.run())

    async def stop(self) -> None:
        """Como o sistema desliga um serviço: quem está enviando termina."""
        self.job.cancel()
        await asyncio.gather(self.job, return_exceptions=True)
        await self.worker.cleanup()
        await self._close()

    async def crash(self) -> None:
        """Como uma falta de luz: nada termina."""
        jobs = [self.job, *self.worker._sending]
        for job in jobs:
            job.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)
        await self.worker.telegram.stop()
        await self._close()

    async def _close(self) -> None:
        await self.worker.redis.aclose()
        await self.worker.db.close()

    async def until(self, check, seconds: float = 10):
        """Espera ``check`` dizer algo verdadeiro e devolve o que ele disse."""
        deadline = asyncio.get_running_loop().time() + seconds
        while True:
            found = check()
            found = await found if inspect.isawaitable(found) else found
            if found:
                return found
            assert not self.job.done(), self.job
            if asyncio.get_running_loop().time() > deadline:
                rows = [(r.recipient_name, r.kind, r.status, r.attempts, r.error) for r in await self.rows()]
                raise AssertionError(f"não aconteceu a tempo: {inspect.getsource(check)}\nfila: {rows}")
            await asyncio.sleep(0.02)

    async def rows(self) -> list[Notification]:
        async with self.app.state.db.session() as session:
            return [*await session.scalars(select(Notification).order_by(Notification.created_at, Notification.id))]

    async def settled(self) -> bool:
        """Não há mais nada na fila nem a caminho."""
        return all(row.status not in ("waiting", "sending") for row in await self.rows())

    async def status(self, channel: str) -> dict:
        return json.loads(await self.app.state.redis.get(state.status_key(channel)) or "{}")

    async def online(self, channel: str = "telegram") -> bool:
        return (await self.status(channel)).get("state") == "online"

    async def connect(self, channel: str = "telegram") -> None:
        """O que o painel grava quando alguém cola o token."""
        values = {"telegram": (telegram.TOKEN, {}), "whatsapp": (whatsapp.TOKEN, {"phone_id": whatsapp.PHONE_ID,
                  "account_id": whatsapp.ACCOUNT_ID})}[channel]  # fmt: skip
        await store(
            self.app,
            Integration(key=channel, enabled=True, config=values[1], secret_encrypted=encrypt(values[0], channel)),
        )
        await self.app.state.bus.publish("integration.changed", {"key": channel})

    async def person(self, name="Ana", address: str | int = ANA, channel="telegram", **changes) -> Recipient:
        values = {"can_answer": True, "since": ago(hours=2), "video": False, "photo": False, **changes}
        person = Recipient(name=name, channel=channel, address=str(address), **values)
        await store(self.app, person)
        if channel == "telegram":
            group = name if int(address) < 0 else ""
            self.telegram.chats[int(address)] = {
                "id": int(address), "type": "group" if group else "private", "first_name": name, "title": group,
            }  # fmt: skip
        return person

    async def happen(self, book, *events) -> Incident:  # noqa: F811
        """O que o motor faz quando percebe algo."""
        *_, news = await follow(self.app, book, *events)
        await self.tell(news.incident, news.news)
        return news.incident

    async def tell(self, incident: Incident, news: str = "update") -> None:
        await self.app.state.bus.publish(UPDATED, {"news": news, "incident": summary(incident, None)})


@pytest.fixture
async def service(app, settings, monkeypatch):
    for name, value in {"_BREATH": 0.02, "_PACE": 0.03, "_GROUP_PACE": 0.03}.items():
        monkeypatch.setattr(worker, name, value)
    monkeypatch.setattr(decision, "SETTLE", timedelta(0))
    running = Service(app, settings)
    running.start()
    yield running
    await running.stop()


def told(message: dict) -> str:
    return message.get("caption") or message.get("text") or ""


def labels(message: dict) -> list[str]:
    return [button["text"] for row in message.get("reply_markup", {}).get("inline_keyboard", []) for button in row]


@pytest.fixture(scope="module")
def filmed(tmp_path_factory):
    """Um vídeo de evento como o gravador deixa: com áudio, foto e capa."""
    folder = tmp_path_factory.mktemp("evento")
    video = str(folder / "video.mp4")
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=1280x720:r=10:d=12",
         "-f", "lavfi", "-i", "sine=d=12", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-shortest", video],
        check=True,
    )  # fmt: skip
    for name, size in (("photo.jpg", "1280:720"), ("thumb.jpg", "480:270")):
        cut = ["-ss", "5", "-i", video, "-frames:v", "1", "-vf", f"scale={size}", str(folder / name)]
        subprocess.run(["ffmpeg", "-v", "error", "-y", *cut], check=True)
    return folder


async def with_video(app, settings, filmed, camera_id, at) -> Clip:
    clip = Clip(
        id=uuid7(), camera_id=camera_id, camera_name="Portão", kind="event", status="ready", occurred_at=at,
        started_at=at - timedelta(seconds=5), ended_at=at + timedelta(seconds=7), duration_ms=12_000,
        created_at=at,
    )  # fmt: skip
    folder = settings.data_dir / clip_folder(clip.id, clip.created_at)
    await asyncio.to_thread(folder.parent.mkdir, parents=True, exist_ok=True)
    await asyncio.to_thread(subprocess.run, ["cp", "-r", str(filmed), str(folder)], check=True)
    await store(app, clip)
    return clip


# ---------------------------------------------------------------- o caminho de um alerta


@pytest.mark.media
async def test_an_alert_arrives_with_the_photo_and_then_the_video(app, admin, service, book, settings, filmed):  # noqa: F811
    gate, at = await add_camera(admin), ago(seconds=30)
    assert (await admin.put(SETTINGS, json={"panel_url": "https://casa.exemplo.com"})).status_code == 200
    clip = await with_video(app, settings, filmed, gate, at)
    await service.connect("telegram")
    await service.connect("whatsapp")
    await service.person(photo=True, video=True)
    await service.person("Rui", RUI, "whatsapp", photo=True, video=True)
    incident = await service.happen(book, happened(gate, at, level="critical", clip_id=clip.id))

    alert, video = await service.until(lambda: len(found := service.telegram.sent(ANA)) == 2 and found)
    for line in (
        "🔴 ALERTA SMARTGUARD AI · Casa de Teste", "Possível tentativa de invasão", "Câmera: Portão",
        "Evento: Uma pessoa entrou em “Jardim”", "Situação: Confirmado", "Risco: 75/100, crítico",
    ):  # fmt: skip
        assert line in told(alert), told(alert)
    assert alert["photo"][-1]["width"] == 1280
    assert not alert["silent"]
    assert labels(alert) == [
        "Aconteceu de verdade", "Era algo normal", "Foi engano", "Silenciar por 1 hora", "Abrir no painel",
    ]  # fmt: skip
    shortcut = alert["reply_markup"]["inline_keyboard"][-1][-1]
    assert shortcut["url"] == f"https://casa.exemplo.com/incidentes/{incident.id}"
    assert video["reply_to_message"]["message_id"] == alert["message_id"]
    assert (video["video"]["width"], video["video"]["height"], video["video"]["duration"]) == (1280, 720, 12)
    assert video["silent"]

    # Sem modelos aprovados, o WhatsApp recebe mensagens livres, com o endereço no texto.
    image, film = await service.until(lambda: len(found := service.whatsapp.messages) == 2 and found)
    assert (image["type"], film["type"]) == ("image", "video")
    assert f"https://casa.exemplo.com/incidentes/{incident.id}" in image["image"]["caption"]
    assert film["context"]["message_id"] == image["id"]

    await service.until(service.settled)
    rows = await service.rows()
    assert sorted((r.channel, r.kind, r.status, r.media, r.attempts, r.is_simulation) for r in rows) == [
        ("telegram", "incident", "sent", "photo", 1, True), ("telegram", "video", "sent", "video", 1, True),
        ("whatsapp", "incident", "sent", "photo", 1, True), ("whatsapp", "video", "sent", "video", 1, True),
    ]  # fmt: skip
    assert all(row.body and row.sent_at and row.incident_id == incident.id for row in rows)
    # Mais notícias do mesmo incidente não são outra mensagem.
    await service.tell(incident)
    await asyncio.sleep(0.3)
    assert len(await service.rows()) == 4


@pytest.mark.media
async def test_the_alert_waits_for_the_scene(app, admin, service, book, settings, tmp_path):  # noqa: F811
    """A foto só da pessoa, pequena, sai antes de tudo. O vídeo é dividido com outro acontecimento, e demora."""
    gate, at = uuid.UUID(str(await add_camera(admin))), ago(seconds=3)
    start = at - timedelta(seconds=6)
    (segment,) = record(settings.data_dir, gate, start, 12, each=12)
    opened = reopen(settings.data_dir, segment)
    opened.rename(hidden := tmp_path / "escondido.ts")
    someone = passage(gate, at)
    await picture(settings, photo_path(someone.id, gate, at), b"so a pessoa")
    clip = Clip(
        id=uuid7(), camera_id=gate, camera_name="Portão", kind="event", status="waiting", created_at=at,
        occurred_at=at - timedelta(seconds=4), started_at=at - timedelta(seconds=19),
        ended_at=at + timedelta(seconds=45),
    )  # fmt: skip
    await store(app, someone, clip)
    await service.connect()
    await service.person(photo=True)
    event = happened(gate, at, level="critical", clip_id=clip.id, track_id=someone.id, box=None)
    await service.happen(book, event)

    await service.until(lambda: _waiting(service))
    assert not service.telegram.sent(ANA)
    # A imagem chega ao disco.
    hidden.rename(opened)
    (alert,) = await service.until(lambda: service.telegram.sent(ANA))
    assert alert["photo"][-1]["width"] == 160
    (made,) = service.worker.desk.work.glob(f"{event.id}-scene.jpg")
    assert abs(brightness(made) - brightness_at(6)) <= 2.5


async def _waiting(service) -> bool:
    """A mensagem já foi preparada uma vez, e voltou para a fila à espera da foto."""
    return any(row.status == "waiting" and row.next_at > row.created_at for row in await service.rows())


async def test_the_risk_going_up_is_told_again_and_the_rest_is_not(admin, service, book):  # noqa: F811
    gate, at = await add_camera(admin), ago(seconds=60)
    await service.connect()
    await service.person()
    await service.happen(book, happened(gate, at))
    await service.until(lambda: len(service.telegram.sent(ANA)) == 1)
    await service.happen(book, happened(gate, at + timedelta(seconds=10)))
    await service.happen(book, happened(gate, at + timedelta(seconds=20), "climbing", experimental=True))
    first, second = await service.until(lambda: len(found := service.telegram.sent(ANA)) == 2 and found)
    assert "Risco: 50/100, suspeito" in told(first)
    assert "O risco aumentou desde o último aviso." in told(second)
    assert "experimental" in told(second)


async def test_each_person_hears_only_what_they_chose(admin, service, book):  # noqa: F811
    gate, yard, at = await add_camera(admin), await add_camera(admin, "Quintal"), ago(seconds=20)
    await service.connect()
    await service.person()
    await service.person("Só o quintal", 1, camera_ids=[yard])
    await service.person("Só o crítico", 2, min_level="critical")
    await service.person("Sem corridas", 3, off=["running"])
    await service.person("Desligado", 4, enabled=False)
    await service.happen(book, happened(gate, at))
    await service.happen(book, happened(yard, at, "running", camera_name="Quintal"))
    await service.until(lambda: sum(len(service.telegram.sent(chat)) for chat in (ANA, 1, 3)) == 4)
    await service.until(service.settled)
    heard = {chat: [told(m).split("\n")[2] for m in service.telegram.sent(chat)] for chat in (ANA, 1, 2, 3, 4)}
    assert [len(heard[chat]) for chat in (ANA, 1, 2, 3, 4)] == [2, 1, 0, 1, 0]
    assert heard[1] == ["Corrida em área restrita: Jardim"]
    assert heard[3] == ["Entrada em área restrita: Jardim"]


# ---------------------------------------------------------------- respostas


async def test_a_tap_reviews_the_incident_and_every_chat_shows_it(app, admin, service, book):  # noqa: F811
    gate = await add_camera(admin)
    await service.connect()
    await service.person()
    await service.person("Família", GROUP)
    incident = await service.happen(book, happened(gate, ago(seconds=20), level="critical"))
    await service.until(lambda: service.telegram.sent(ANA) and service.telegram.sent(GROUP))
    (mine,), (ours,) = service.telegram.sent(ANA), service.telegram.sent(GROUP)
    await service.until(service.settled)
    service.telegram.press(mine["message_id"], "normal", "Ana")
    await service.until(lambda: service.telegram.answers)
    assert service.telegram.answers[-1]["text"] == "Anotado: era algo normal. Obrigado."
    async with app.state.db.session() as session:
        saved = await session.get(Incident, incident.id)
        logged = await session.scalar(select(AuditLog).where(AuditLog.action == "incident.reviewed"))
    assert (saved.review, saved.reviewer, saved.reviewed_by) == ("harmless", "Ana (Telegram)", None)
    assert logged.username == "Ana (Telegram)"
    for message in (mine, ours):
        await service.until(lambda message=message: "Conferido por Ana (Telegram)" in told(message))
        assert labels(message) == []
    # Outra pessoa ainda tinha o botão na tela.
    message = {**ours, "reply_markup": None}
    service.telegram.messages[ours["message_id"]] = message
    service.telegram.press_data(ours["message_id"], f"r:{incident.id.hex}:c", "Rui")
    await service.until(lambda: len(service.telegram.answers) == 2)
    assert "Ana (Telegram) já conferiu: era algo normal" in service.telegram.answers[-1]["text"]


async def test_a_review_in_the_panel_reaches_the_phone(admin, service, book):  # noqa: F811
    gate = await add_camera(admin)
    await service.connect()
    await service.person()
    incident = await service.happen(book, happened(gate, ago(seconds=20)))
    (alert,) = await service.until(lambda: service.telegram.sent(ANA))
    await service.until(service.settled)
    answer = await admin.put(f"/api/v1/incidents/{incident.id}/review", json={"review": "confirmed"})
    assert answer.status_code == 200
    await service.until(lambda: "Conferido por Pessoa Responsável" in told(alert))
    assert "aconteceu de verdade" in told(alert)


async def test_a_button_can_not_be_forged(app, admin, service, book):  # noqa: F811
    gate = await add_camera(admin)
    await service.connect()
    await service.person(can_answer=False)
    await service.person("Vizinho", 2, min_level="critical")
    incident = await service.happen(book, happened(gate, ago(seconds=20)))
    (alert,) = await service.until(lambda: service.telegram.sent(ANA))
    assert labels(alert) == []  # quem não pode responder nem vê os botões
    await service.until(service.settled)

    async def tap(chat: int, data: str) -> str:
        before = len(service.telegram.answers)
        message = {"message_id": 1, "chat": {"id": chat, "type": "private"}}
        service.telegram.messages[1] = message
        service.telegram.press_data(1, data, "Alguém")
        await service.until(lambda: len(service.telegram.answers) > before)
        return service.telegram.answers[-1]["text"]

    yes = f"r:{incident.id.hex}:c"
    assert "não pode responder" in await tap(ANA, yes)
    assert "não pode responder" in await tap(999, yes)
    assert "não pode responder" in await tap(999, "s:60")
    assert "não foi enviado a esta conversa" in await tap(2, yes)
    assert "não vale mais" in await tap(2, "r:lixo:c")
    assert "não vale mais" in await tap(2, "")
    async with app.state.db.session() as session:
        assert (await session.get(Incident, incident.id)).review == "pending"


async def test_silence_for_an_hour_does_not_hold_back_a_fire(app, admin, service, book):  # noqa: F811
    gate = await add_camera(admin)
    await service.connect()
    ana = await service.person()
    await service.happen(book, happened(gate, ago(seconds=20), level="critical"))
    (alert,) = await service.until(lambda: service.telegram.sent(ANA))
    await service.until(service.settled)
    service.telegram.press(alert["message_id"], "Silenciar")
    await service.until(lambda: service.telegram.answers)
    assert "Fogo, fumaça e gás continuam avisando" in service.telegram.answers[-1]["text"]
    async with app.state.db.session() as session:
        left = (await session.get(Recipient, ana.id)).paused_until - utcnow()
    assert timedelta(minutes=59) < left <= timedelta(minutes=60)
    yard = await add_camera(admin, "Quintal")
    await service.happen(book, happened(yard, utcnow(), level="critical", camera_name="Quintal"))
    fire = {"zone_kind": None, "zone_name": None, "track_id": None, "kind": "fire", "stage": "suspicion"}
    await service.happen(book, happened(yard, utcnow(), "fire", level="critical", camera_name="Quintal", **fire))
    _, second = await service.until(lambda: len(found := service.telegram.sent(ANA)) == 2 and found)
    assert "ligue 193" in told(second)
    assert "não substitui um detector certificado" in told(second)


async def test_who_writes_to_the_bot_appears_in_the_panel(app, admin, service):
    gate = await add_camera(admin)
    await add_camera(admin, "Quintal")
    await cameras_state.board.write(app.state.redis, {gate: {"status": "online"}})
    await service.connect()
    await service.until(service.online)
    chats = lambda: app.state.redis.hgetall(state.CHATS_KEY)  # noqa: E731
    service.telegram.write(321, "/start", "Bia", username="bia")
    await service.until(lambda: service.telegram.sent(321))
    answer = told(service.telegram.sent(321)[0])
    assert "321" in answer
    assert "Casa de Teste" not in answer  # um desconhecido não sabe de que lugar é o robô
    found = json.loads((await chats())["321"])
    assert (found["name"], found["group"], found["username"], found["invited_at"]) == ("Bia", False, "bia", None)
    # Quem insiste não recebe uma resposta a cada mensagem.
    for _ in range(3):
        service.telegram.write(321, "alô?", "Bia")
    # Quem abriu pelo endereço do painel é reconhecido.
    await app.state.redis.set(state.invite_key("abc123"), "1", ex=60)
    service.telegram.write(654, "/start abc123", "Caio")
    await service.until(lambda: service.telegram.sent(654))
    assert "volte ao painel" in told(service.telegram.sent(654)[0])
    invited_at = json.loads((await chats())["654"])["invited_at"]
    assert invited_at
    assert len(service.telegram.sent(321)) == 1
    # Já cadastrado, recebe a situação do sistema.
    await service.person("Caio", 654)
    service.telegram.write(654, "/situacao", "Caio")
    await service.until(lambda: len(service.telegram.sent(654)) == 2)
    # Escrever de novo não é ler o código de novo: o formulário aberto para outra pessoa não troca de conversa.
    again = json.loads((await chats())["654"])
    assert again["invited_at"] == invited_at < again["at"]
    text = told(service.telegram.sent(654)[1])
    assert "SMARTGUARD AI · Casa de Teste" in text
    # Sem notícia de uma câmera, não dá para dizer que ela está bem.
    assert "Câmeras: 1 de 2 no ar" in text
    assert "Sem imagem: Quintal" in text
    assert "Risco agora: nenhum incidente aberto" in text
    # Conversa de grupo que não é com o robô.
    service.telegram.write(GROUP, "bom dia", group="Família")
    await service.until(lambda: app.state.redis.hexists(state.CHATS_KEY, str(GROUP)))
    assert service.telegram.sent(GROUP) == []


# ---------------------------------------------------------------- o que dá errado


async def test_without_internet_the_alert_waits_and_arrives_once(admin, service, book, monkeypatch):  # noqa: F811
    from backend.notifications import line

    monkeypatch.setattr(line, "_FIRST_WAIT", 0.1)
    monkeypatch.setattr(line, "_LONGEST_WAIT", 0.1)
    gate = await add_camera(admin)
    await service.connect()
    await service.person()
    await service.until(service.online)
    service.network.down = True
    await service.happen(book, happened(gate, ago(seconds=20)))
    await service.until(lambda: service.rows())
    await asyncio.sleep(0.5)
    (row,) = await service.rows()
    assert row.status in ("waiting", "sending")
    status = await service.status("telegram")
    assert (status["state"], status["simulation"]) == ("error", True)
    assert "internet" in status["detail"]
    assert telegram.TOKEN not in str(status)
    service.network.down = False
    await service.until(service.settled)
    (row,) = await service.rows()
    # A espera pela internet não conta como tentativa da mensagem.
    assert (row.status, row.attempts) == ("sent", 1)
    assert len(service.telegram.sent(ANA)) == 1
    assert await service.online()


async def test_a_power_cut_in_the_middle_of_a_delivery_loses_nothing(admin, service, book):  # noqa: F811
    gate = await add_camera(admin)
    await service.connect()
    await service.person()
    await service.until(service.online)
    service.network.gate = asyncio.Event()
    await service.happen(book, happened(gate, ago(seconds=20)))
    await service.until(lambda: bool(service.worker._sending))
    await service.crash()
    (row,) = await service.rows()
    assert row.status == "sending"
    # Enquanto estava desligado, outra coisa aconteceu, e ninguém contou a este serviço.
    await follow(service.app, book, happened(await add_camera(admin, "Quintal"), utcnow(), camera_name="Quintal"))
    service.network.gate = None
    service.start()
    await service.until(lambda: len(service.telegram.sent(ANA)) == 2)
    await service.until(service.settled)
    assert sorted("Quintal" in told(message) for message in service.telegram.sent(ANA)) == [False, True]


async def test_turning_the_service_off_finishes_what_it_started(admin, service, book):  # noqa: F811
    gate = await add_camera(admin)
    await service.connect()
    await service.person()
    await service.until(service.online)
    service.network.gate = asyncio.Event()
    await service.happen(book, happened(gate, ago(seconds=20)))
    await service.until(lambda: bool(service.worker._sending))
    asyncio.get_running_loop().call_later(0.3, service.network.gate.set)
    await service.stop()
    (row,) = await service.rows()
    assert row.status == "sent"
    service.start()


async def test_a_person_who_blocked_the_bot_does_not_hold_back_the_others(app, admin, service, book):  # noqa: F811
    gate, yard = await add_camera(admin), await add_camera(admin, "Quintal")
    await service.connect()
    ana = await service.person()
    await service.person("Rui", 2)
    await service.until(service.online)
    service.telegram.blocked.add(ANA)

    async def problem() -> str | None:
        async with app.state.db.session() as session:
            return (await session.get(Recipient, ana.id)).problem

    await service.happen(book, happened(gate, ago(seconds=20)))
    await service.until(lambda: service.telegram.sent(2))
    await service.until(service.settled)
    assert {row.recipient_name: row.status for row in await service.rows()} == {"Ana": "failed", "Rui": "sent"}
    assert "bloqueou o robô" in await problem()
    # Desbloqueou: o Telegram conta na hora, e a próxima mensagem chega.
    service.telegram.block(ANA, unblock=True)
    await service.until(lambda: _is_none(problem()))
    await service.happen(book, happened(yard, utcnow(), camera_name="Quintal"))
    await service.until(lambda: service.telegram.sent(ANA))


async def _is_none(value) -> bool:
    return await value is None


async def test_a_group_that_grows_keeps_receiving(app, admin, service, book):  # noqa: F811
    gate = await add_camera(admin)
    await service.connect()
    family = await service.person("Família", GROUP)
    await service.until(service.online)
    service.telegram.upgrade(GROUP, -10055)
    await service.happen(book, happened(gate, ago(seconds=20)))
    await service.until(lambda: service.telegram.sent(-10055))
    async with app.state.db.session() as session:
        assert (await session.get(Recipient, family.id)).address == "-10055"


async def test_a_busy_chat_waits_without_holding_back_the_others(admin, service, book):  # noqa: F811
    gate = await add_camera(admin)
    await service.connect()
    await service.until(service.online)
    service.telegram.fail("sendMessage", 429, "Too Many Requests: retry after 1", retry_after=1)
    await service.person()
    await service.happen(book, happened(gate, ago(seconds=20)))
    await service.until(lambda: any(call == "sendMessage" for call, _ in service.telegram.calls))
    await service.person("Rui", 2)
    await service.tell(await _first(service))
    await service.until(lambda: service.telegram.sent(2), seconds=0.9)
    assert service.telegram.sent(ANA) == []
    await service.until(lambda: service.telegram.sent(ANA))
    assert await service.online()


async def _first(service) -> Incident:
    async with service.app.state.db.session() as session:
        return await session.scalar(select(Incident))


async def test_a_wrong_token_is_explained_and_not_insisted_on(app, admin, service):
    service.telegram.token = "1:" + "x" * 35
    await service.connect()
    status = await service.until(lambda: _in_state(service, "error"))
    assert "recusou o token" in status["detail"]
    calls = len(service.telegram.calls)
    await asyncio.sleep(0.4)
    assert len(service.telegram.calls) == calls
    # Um token novo é tentado na hora.
    service.telegram.token = telegram.TOKEN
    await app.state.bus.publish("integration.changed", {"key": "telegram"})
    await service.until(service.online)
    assert (await service.status("telegram"))["info"] == {"name": "Casa de Teste", "username": "casa_de_teste_bot"}


async def _in_state(service, wanted: str, channel: str = "telegram") -> dict | None:
    status = await service.status(channel)
    return status if status.get("state") == wanted else None


async def test_another_program_using_the_same_bot_is_noticed(admin, service, book):  # noqa: F811
    service.telegram.webhook = "https://outro.exemplo.com"
    gate = await add_camera(admin)
    await service.connect()
    await service.person()
    status = await service.until(lambda: _with_detail(service))
    assert status["state"] == "online"
    assert "os botões não respondem" in status["detail"]
    await service.happen(book, happened(gate, ago(seconds=20)))
    await service.until(lambda: service.telegram.sent(ANA))  # o envio não depende disso


async def _with_detail(service) -> dict | None:
    status = await service.status("telegram")
    return status if status.get("detail") else None


async def test_turning_a_channel_off_empties_its_queue(app, admin, service, book):  # noqa: F811
    gate = await add_camera(admin)
    await service.connect()
    await service.person()
    await service.until(service.online)
    service.network.gate = asyncio.Event()
    await service.happen(book, happened(gate, ago(seconds=20)))
    await service.until(lambda: bool(service.worker._sending))
    async with app.state.db.session() as session:
        await session.execute(update(Integration).values(enabled=False))
    await app.state.bus.publish("integration.changed", {"key": "telegram"})
    await service.until(lambda: _in_state(service, "off"))
    service.network.gate.set()
    await service.until(service.settled)
    await service.happen(book, happened(await add_camera(admin, "Quintal"), utcnow(), camera_name="Quintal"))
    await asyncio.sleep(0.3)
    assert len(await service.rows()) == 1


async def test_hours_without_internet_become_one_summary(admin, service, book, monkeypatch):  # noqa: F811
    from backend.notifications import planner

    monkeypatch.setattr(planner, "_LATE", timedelta(0))
    service.network.down = True
    gates = [await add_camera(admin, f"Câmera {number}") for number in range(5)]
    await service.connect()
    await service.person()
    for number, gate in enumerate(gates):
        await service.happen(book, happened(gate, ago(seconds=300 - number), camera_name=f"Câmera {number}"))
    await service.until(lambda: _count(service, 5))
    service.network.down = False
    await service.app.state.bus.publish("integration.changed", {"key": "telegram"})
    (message,) = await service.until(lambda: service.telegram.sent(ANA))
    assert "5 incidentes não puderam ser avisados na hora" in told(message)
    assert told(message).count("Entrada em área restrita: Jardim (50/100)") == 5
    await service.until(service.settled)
    assert sorted(row.status for row in await service.rows()) == ["canceled"] * 5 + ["sent"]


async def _count(service, wanted: int) -> bool:
    return len(await service.rows()) == wanted


async def test_too_many_alerts_become_one_warning(admin, service, book):  # noqa: F811
    assert (await admin.put(SETTINGS, json={"most_per_hour": 2})).status_code == 200
    await service.connect()
    await service.person()
    for number in range(4):
        gate = await add_camera(admin, f"Câmera {number}")
        await service.happen(book, happened(gate, ago(seconds=20), camera_name=f"Câmera {number}"))
        await service.until(service.settled)
    gate = await add_camera(admin, "Cofre")
    await service.happen(book, happened(gate, ago(seconds=20), level="critical", camera_name="Cofre"))
    await service.until(lambda: any("Cofre" in told(message) for message in service.telegram.sent(ANA)))
    texts = [told(message) for message in service.telegram.sent(ANA)]
    assert [("Muitos alertas" in text, "Cofre" in text) for text in texts] == [
        (False, False), (False, False), (True, False), (False, True),
    ]  # fmt: skip


# ---------------------------------------------------------------- WhatsApp


@pytest.mark.media
async def test_whatsapp_templates_are_created_and_then_used(
    app, admin, service, book, settings, filmed, monkeypatch  # noqa: F811
):  # fmt: skip
    from backend.notifications import line

    await service.connect("whatsapp")
    await service.person("Rui", RUI, "whatsapp", photo=True, video=True)
    status = await service.until(lambda: _in_state(service, "online", "whatsapp"))
    assert (status["info"]["phone"], status["info"]["app_id"]) == ("+55 11 5555-0100", whatsapp.APP_ID)
    assert {item["status"] for item in status["info"]["templates"].values()} == {None}
    await app.state.redis.set(state.TEMPLATES_KEY, "1", ex=600)
    await app.state.bus.publish(state.TEMPLATES_WANTED, {})

    async def situation() -> set[str | None]:
        return {item["status"] for item in (await service.status("whatsapp"))["info"]["templates"].values()}

    async def is_now(wanted: str) -> bool:
        return await situation() == {wanted}

    await service.until(lambda: is_now("PENDING"))
    service.whatsapp.approve()
    # Ninguém avisa da aprovação: enquanto ela não vem, a conta é consultada a cada minuto, e não a cada dez.
    service.worker.changed.set()
    await asyncio.sleep(0.2)
    assert await is_now("PENDING")
    monkeypatch.setattr(line, "_APPROVAL_SECONDS", 0)
    service.worker.changed.set()
    await service.until(lambda: is_now("APPROVED"))
    asked = len(service.whatsapp.calls)
    service.worker.changed.set()
    await asyncio.sleep(0.2)
    assert len(service.whatsapp.calls) == asked

    gate, at = await add_camera(admin), ago(seconds=30)
    clip = await with_video(app, settings, filmed, gate, at)
    await service.happen(book, happened(gate, at, level="critical", clip_id=clip.id))
    alert, video = await service.until(lambda: len(found := service.whatsapp.messages) == 2 and found)
    assert (alert["type"], alert["template"]["name"]) == ("template", "smartguard_alerta_foto_v1")
    header, body = alert["template"]["components"]
    assert header["parameters"][0]["type"] == "image"
    values = [item["text"] for item in body["parameters"]]
    assert values[:2] == ["Possível tentativa de invasão", "Portão"]
    assert values[4] == "75/100, crítico"
    assert video["template"]["name"] == "smartguard_alerta_video_v1"
    assert len(service.whatsapp.delivered) == 2


async def test_a_paused_template_is_tried_another_way(app, admin, service, book):  # noqa: F811
    from backend.notifications.whatsapp import LANGUAGE, TEMPLATES

    body = {"type": "BODY", "text": TEMPLATES["text"].body}
    service.whatsapp.templates[TEMPLATES["text"].name] = {
        "id": "1", "name": TEMPLATES["text"].name, "language": LANGUAGE, "status": "APPROVED", "components": [body],
    }  # fmt: skip
    await service.connect("whatsapp")
    await service.person("Rui", RUI, "whatsapp")
    await service.until(lambda: service.online("whatsapp"))
    service.whatsapp.templates[TEMPLATES["text"].name]["status"] = "PAUSED"
    gate = await add_camera(admin)
    await service.happen(book, happened(gate, ago(seconds=20)))
    (message,) = await service.until(lambda: service.whatsapp.messages, seconds=12)
    assert message["type"] == "text"
    await service.until(service.settled)
    (row,) = await service.rows()
    assert (row.status, row.attempts, row.error) == ("sent", 2, None)


# ---------------------------------------------------------------- outros


async def test_a_test_from_the_panel(app, admin, service):
    await service.connect()
    ana = await service.person(enabled=False)
    await service.until(service.online)
    test = Notification(
        recipient_id=ana.id, recipient_name="Ana", channel="telegram", kind="test", key=f"test:{uuid.uuid4()}",
        title="Teste", happened_at=utcnow(), level="suspect",
    )  # fmt: skip
    await store(app, test)
    await app.state.bus.publish(state.QUEUED, {})
    (message,) = await service.until(lambda: service.telegram.sent(ANA), seconds=3)
    assert "Funcionou" in told(message)
    assert "Os alertas de “Casa de Teste” chegam aqui." in told(message)


async def test_the_home_assistant_service_ignores_the_other_channels(app, settings):
    running = IntegrationsWorker(settings)
    listening = asyncio.create_task(running._listen())
    try:
        while (
            not await app.state.redis.pubsub_numsub("sg:events")
            or not ((await app.state.redis.pubsub_numsub("sg:events"))[0][1])
        ):
            await asyncio.sleep(0.02)
        running.wake.clear()
        await app.state.bus.publish("integration.changed", {"key": "telegram"})
        await asyncio.sleep(0.2)
        assert not running.wake.is_set()
        await app.state.bus.publish("integration.changed", {"key": "home_assistant"})
        async with asyncio.timeout(2):
            await running.wake.wait()
    finally:
        listening.cancel()
        await asyncio.gather(listening, return_exceptions=True)
        await running.redis.aclose()
        await running.db.close()
