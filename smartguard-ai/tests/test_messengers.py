"""Telegram e WhatsApp, contra servidores de mentira que cobram os limites das APIs oficiais."""

import logging
import subprocess
from dataclasses import replace
from datetime import UTC, datetime

import httpx
import pytest

from backend.notifications.delivery import Button, DeliveryError, Outgoing, Video
from backend.notifications.message import Text
from backend.notifications.telegram import BUSY_ELSEWHERE, WEBHOOK_ELSEWHERE, ListenError, TelegramBot
from backend.notifications.whatsapp import TEMPLATES, Account, TemplateRefusedError, WhatsAppBusiness
from tests.fakes import telegram, whatsapp

CHAT = 777
PHONE = "5511999990000"
ALERT = Text(
    "🔴", "ALERTA SMARTGUARD AI", "Possível tentativa de invasão",
    (("Câmera", "Portão <1> & rua"), ("Horário", "02:34"), ("Evento", "Uma pessoa entrou."), ("Risco", "91/100")),
    ("Confira na imagem.",), ("02:30 Vai e vem",),
)  # fmt: skip
ANSWERS = (
    (Button("Aconteceu de verdade", data="r:1:c"),),
    (Button("Abrir no painel", url="https://192.168.1.20/x"),),
)


@pytest.fixture(scope="module")
def media(tmp_path_factory):
    """Uma foto e um vídeo pequenos, já no formato de envio."""
    folder = tmp_path_factory.mktemp("midia")
    common = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=320x180:r=10:d=2"]
    subprocess.run([*common, "-frames:v", "1", str(folder / "photo.jpg")], check=True)
    subprocess.run(
        [*common, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(folder / "video.mp4")],
        check=True,
    )
    return folder


@pytest.fixture
def video(media):
    return Video(media / "video.mp4", media / "photo.jpg", 2.0, 320, 180)


# ---------------------------------------------------------------- Telegram


@pytest.fixture
async def chat():
    """O servidor de mentira com uma pessoa que já abriu o robô, e o nosso lado da conversa."""
    fake = telegram.FakeTelegram()
    fake.write(CHAT, "/start")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=fake.app)) as http:
        yield fake, TelegramBot(fake.token, "http://telegram.teste", http)


async def test_a_bot_knows_its_own_name(chat):
    _, bot = chat
    assert (await bot.me())["username"] == "casa_de_teste_bot"


async def test_text_keeps_names_as_they_are_and_has_the_buttons(chat):
    fake, bot = chat
    sent = await bot.send(str(CHAT), Outgoing(ALERT, keyboard=ANSWERS))
    (message,) = fake.sent(CHAT)
    assert sent.external_id == f"{CHAT}:{message['message_id']}"
    assert sent.media is None
    assert "Câmera: Portão <1> & rua" in message["text"]
    assert not message["silent"]
    labels = [button["text"] for row in message["reply_markup"]["inline_keyboard"] for button in row]
    assert labels == ["Aconteceu de verdade", "Abrir no painel"]


@pytest.mark.media
async def test_the_second_person_does_not_wait_for_another_upload(chat, media):
    fake, bot = chat
    fake.write(-55, "/start", group="Família")
    out = Outgoing(ALERT, photo=media / "photo.jpg")
    for address in (CHAT, -55, CHAT):
        assert (await bot.send(str(address), out)).media == "photo"
    assert fake.uploads == 1
    assert len(fake.sent(CHAT)) == 2


@pytest.mark.media
async def test_a_photo_the_other_side_forgot_is_sent_again(chat, media):
    fake, bot = chat
    out = Outgoing(ALERT, photo=media / "photo.jpg")
    await bot.send(str(CHAT), out)
    fake.files.clear()
    assert (await bot.send(str(CHAT), out)).media == "photo"
    assert fake.uploads == 2


@pytest.mark.media
async def test_a_video_answers_the_alert_without_ringing(chat, video):
    fake, bot = chat
    first = await bot.send(str(CHAT), Outgoing(ALERT))
    sent = await bot.send(str(CHAT), Outgoing(ALERT, video=video, reply_to=first.external_id, silent=True))
    message = fake.messages[int(sent.external_id.split(":")[1])]
    assert sent.media == "video"
    assert message["silent"]
    assert message["reply_to_message"]["message_id"] == int(first.external_id.split(":")[1])
    assert message["video"]["duration"] == 2
    # A mensagem original foi apagada no celular: o vídeo vai assim mesmo.
    await bot.send(str(CHAT), Outgoing(ALERT, video=video, reply_to=f"{CHAT}:9999"))


@pytest.mark.media
async def test_what_telegram_does_not_accept_is_left_out(chat, media):
    fake, bot = chat
    local = (ANSWERS[0], (Button("Abrir no painel", url="http://localhost/x"),))
    await bot.send(str(CHAT), Outgoing(ALERT, keyboard=local))
    assert [[b["text"] for b in row] for row in fake.sent(CHAT)[-1]["reply_markup"]["inline_keyboard"]] == [
        ["Aconteceu de verdade"]
    ]
    broken = media / "quebrada.jpg"
    broken.write_bytes(b"isto nao e uma foto")
    sent = await bot.send(str(CHAT), Outgoing(ALERT, photo=broken))
    assert sent.media is None
    assert fake.sent(CHAT)[-1]["text"]


async def test_a_long_alert_fits(chat):
    fake, bot = chat
    story = tuple(f"02:{n:02d} " + "palavra " * 30 for n in range(60))
    await bot.send(str(CHAT), Outgoing(replace(ALERT, story=story)))
    text = fake.sent(CHAT)[-1]["text"]
    assert "02:59" in text
    assert "02:00" not in text


@pytest.mark.parametrize(
    ("prepare", "about", "retry", "says"),
    [
        (lambda fake: fake.block(CHAT), "recipient", False, "bloqueou"),
        (lambda fake: fake.chats.clear(), "recipient", False, "Iniciar"),
        (lambda fake: setattr(fake, "token", "1:" + "x" * 35), "channel", False, "recusou o token"),
        (lambda fake: fake.fail("sendMessage", 500, "Internal Server Error"), "channel", True, "problemas"),
        (lambda fake: fake.fail("sendMessage", 429, "Too Many Requests: retry after 7", retry_after=7),
         "recipient", True, "esperar"),
        (lambda fake: fake.fail("sendMessage", 400, "Bad Request: alguma novidade"), "message", False, "novidade"),
    ],
)  # fmt: skip
async def test_every_refusal_says_whose_problem_it_is(chat, prepare, about, retry, says):
    fake, bot = chat
    prepare(fake)
    with pytest.raises(DeliveryError, match=says) as caught:
        await bot.send(str(CHAT), Outgoing(ALERT))
    assert (caught.value.about, caught.value.retry) == (about, retry)
    assert caught.value.after == (7 if "esperar" in says else None)


async def test_a_group_that_changed_its_number(chat):
    fake, bot = chat
    fake.write(-55, "/start", group="Família")
    fake.upgrade(-55, -10055)
    with pytest.raises(DeliveryError) as caught:
        await bot.send("-55", Outgoing(ALERT))
    assert (caught.value.moved_to, caught.value.retry) == ("-10055", True)


async def test_no_contact_never_tells_the_token(caplog):
    caplog.set_level(logging.DEBUG)

    def down(request):
        raise httpx.ConnectError(f"sem rota para {request.url}")

    async with httpx.AsyncClient(transport=httpx.MockTransport(down)) as http:
        bot = TelegramBot(telegram.TOKEN, "http://telegram.teste", http)
        with pytest.raises(DeliveryError, match="Sem contato") as caught:
            await bot.send(str(CHAT), Outgoing(ALERT))
    assert (caught.value.about, caught.value.retry) == ("channel", True)
    assert telegram.TOKEN not in caplog.text + str(caught.value) + repr(caught.value.__cause__)


async def test_a_page_in_the_middle_is_not_an_answer(caplog):
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, text="<html>entre com sua senha</html>"))
    ) as http:
        with pytest.raises(DeliveryError) as caught:
            await TelegramBot(telegram.TOKEN, "http://telegram.teste", http).me()
    assert caught.value.retry


async def test_an_alert_can_be_changed_after_it_was_sent(chat):
    fake, bot = chat
    sent = await bot.send(str(CHAT), Outgoing(ALERT, keyboard=ANSWERS))
    answered = replace(ALERT, answer="Conferido por Rui às 02:40: era algo normal.")
    for _ in range(2):  # repetir a mesma mudança não é um erro
        await bot.edit(sent.external_id, answered, (), media=False)
    (message,) = fake.sent(CHAT)
    assert message["text"].endswith("era algo normal.")
    assert "reply_markup" not in message
    with pytest.raises(DeliveryError):
        await bot.edit(f"{CHAT}:1", answered, (), media=False)


async def test_news_come_through_an_open_question_and_are_confirmed(chat):
    _, bot = chat
    (first,) = await bot.updates(None, seconds=0)
    assert first["message"]["text"] == "/start"
    assert await bot.updates(first["update_id"] + 1, seconds=0) == []
    assert await bot.updates(None, seconds=0) == []


async def test_a_bot_used_elsewhere_still_sends(chat):
    fake, bot = chat
    fake.webhook = "https://outro.exemplo/robo"
    with pytest.raises(ListenError, match=WEBHOOK_ELSEWHERE[:40]):
        await bot.updates(None, seconds=0)
    fake.webhook = ""
    fake.fail("getUpdates", 409, "Conflict: terminated by other getUpdates request")
    with pytest.raises(ListenError, match=BUSY_ELSEWHERE[:40]):
        await bot.updates(None, seconds=0)
    assert await bot.send(str(CHAT), Outgoing(ALERT))


# ---------------------------------------------------------------- WhatsApp


@pytest.fixture
async def business():
    fake = whatsapp.FakeWhatsApp()
    account = Account(whatsapp.PHONE_ID, whatsapp.ACCOUNT_ID, fake.token)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=fake.app)) as http:
        yield fake, WhatsAppBusiness(account, "http://whatsapp.teste/v26.0", http)


async def test_the_number_and_the_token(business):
    fake, app = business
    assert await app.number() == {"phone": "+55 11 5555-0100", "name": "Casa de Teste", "quality": "GREEN"}
    assert await app.about_token() == (whatsapp.APP_ID, None)
    fake.expires_at = 1_800_000_000
    assert (await app.about_token())[1] == datetime.fromtimestamp(1_800_000_000, UTC)
    fake.fail("debug_token", 400, 100)
    assert await app.about_token() == (None, None)


@pytest.mark.media
async def test_free_messages_carry_everything_in_the_caption(business, media, video):
    fake, app = business
    first = await app.send(PHONE, Outgoing(ALERT, photo=media / "photo.jpg", link="https://casa/incidentes/1"))
    assert first.media == "photo"
    caption = fake.messages[0]["image"]["caption"]
    assert "*Possível tentativa de invasão*" in caption
    assert caption.endswith("https://casa/incidentes/1")
    await app.send(PHONE, Outgoing(ALERT, photo=media / "photo.jpg"))
    assert len(fake.media) == 1  # a mesma foto, enviada uma vez
    sent = await app.send(PHONE, Outgoing(ALERT, video=video, reply_to=first.external_id))
    assert sent.media == "video"
    assert fake.messages[-1]["context"] == {"message_id": first.external_id}
    assert (await app.send(PHONE, Outgoing(ALERT))).media is None


@pytest.mark.media
async def test_the_templates_are_accepted_and_used_once_approved(business, media, video):
    fake, app = business
    assert await app.templates() == {}
    samples = {"photo": media / "photo.jpg", "video": media / "video.mp4", "text": None}
    for kind, sample in samples.items():
        assert await app.create(kind, whatsapp.APP_ID, sample) == "PENDING"
    found = await app.templates()
    assert {item["status"] for item in found.values()} == {"PENDING"}
    assert len(found) == 3
    assert not app.approved
    # Ainda sem aprovação, sai como mensagem livre.
    await app.send(PHONE, Outgoing(ALERT))
    assert fake.messages[-1]["type"] == "text"

    fake.approve()
    await app.templates()
    assert app.approved == {template.name for template in TEMPLATES.values()}
    for out, media_kind in (
        (Outgoing(ALERT, photo=media / "photo.jpg"), "photo"),
        (Outgoing(ALERT, video=video), "video"),
        (Outgoing(ALERT), None),
    ):
        assert (await app.send(PHONE, out)).media == media_kind
        assert fake.messages[-1]["type"] == "template"
    # Ninguém escreveu para o número, e mesmo assim estas três chegam.
    assert len(fake.delivered) == 3


@pytest.mark.media
async def test_a_very_long_alert_still_fits_a_template(business, media):
    fake, app = business
    for kind, sample in (("photo", media / "photo.jpg"), ("text", None)):
        await app.create(kind, whatsapp.APP_ID, sample)
    fake.approve()
    await app.templates()
    long = replace(
        ALERT, title="T" * 160, notes=("nota " * 80,),
        fields=tuple((name, "palavra " * 100) for name in ("Câmera", "Horário", "Evento", "Risco")),
    )  # fmt: skip
    await app.send(PHONE, Outgoing(long, photo=media / "photo.jpg"))
    await app.send(PHONE, Outgoing(long))


@pytest.mark.media
async def test_only_what_was_approved_is_used(business, media, video):
    fake, app = business
    for kind, sample in (("photo", media / "photo.jpg"), ("text", None)):
        await app.create(kind, whatsapp.APP_ID, sample)
    fake.approve(TEMPLATES["text"].name)
    await app.templates()
    assert (await app.send(PHONE, Outgoing(ALERT, photo=media / "photo.jpg"))).media is None
    with pytest.raises(DeliveryError, match="ainda não foi aprovado"):
        await app.send(PHONE, Outgoing(ALERT, video=video))
    # A Meta pausou o modelo depois: a lista precisa ser conferida de novo.
    fake.templates[TEMPLATES["text"].name]["status"] = "PAUSED"
    with pytest.raises(TemplateRefusedError) as caught:
        await app.send(PHONE, Outgoing(ALERT))
    assert caught.value.retry


async def test_creating_by_hand_when_the_app_is_unknown(business, media):
    _, app = business
    with pytest.raises(DeliveryError, match="à mão"):
        await app.create("photo", None, media / "photo.jpg")
    assert await app.create("text", None, None) == "PENDING"
    with pytest.raises(DeliveryError, match="already exists"):
        await app.create("text", None, None)


@pytest.mark.media
async def test_a_photo_the_other_side_refuses_does_not_stop_the_alert(business, media):
    fake, app = business
    fake.fail("media", 400, 131053)
    assert (await app.send(PHONE, Outgoing(ALERT, photo=media / "photo.jpg"))).media is None
    assert fake.messages[-1]["type"] == "text"


@pytest.mark.parametrize(
    ("status", "code", "about", "retry", "says"),
    [
        (401, 190, "channel", False, "recusou o token"),
        (403, 200, "channel", False, "recusou o token"),
        (400, 131042, "channel", False, "pagamento"),
        (400, 133010, "channel", False, "registrado"),
        (400, 131030, "recipient", False, "testes"),
        (400, 131047, "recipient", False, "24 horas"),
        (400, 131056, "recipient", True, "esperar"),
        (429, 130429, "channel", True, "esperar"),
        (500, 0, "channel", True, "problemas"),
        (400, 100, "message", False, "recusou a mensagem"),
    ],
)
async def test_every_whatsapp_refusal_says_whose_problem_it_is(business, status, code, about, retry, says):
    fake, app = business
    fake.fail("messages", status, code)
    with pytest.raises(DeliveryError, match=says) as caught:
        await app.send(PHONE, Outgoing(ALERT))
    assert (caught.value.about, caught.value.retry) == (about, retry)


async def test_a_number_that_is_not_ours(business):
    fake, _ = business
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=fake.app)) as http:
        app = WhatsAppBusiness(Account("1", "2", fake.token), "http://whatsapp.teste/v26.0", http)
        with pytest.raises(DeliveryError, match="não encontra"):
            await app.number()
