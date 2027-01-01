"""Os celulares de mentira mostram o que chegou e respondem como uma pessoa responderia."""

import httpx
import pytest

from tests.fakes import telegram, whatsapp
from tests.fakes.phones import Phones

ANA = 700


@pytest.fixture
async def phones():
    everything = Phones()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=everything.app), base_url="http://celulares"
    ) as http:
        yield everything, http


async def _shown(http: httpx.AsyncClient) -> dict:
    return (await http.get("/state")).json()


async def test_a_conversation_from_start_to_button(phones):
    everything, http = phones
    api = f"/telegram/bot{telegram.TOKEN}"
    await http.post("/do/write", json={"chat": ANA, "text": "/start abc", "name": "Ana"})
    (update,) = (await http.get(f"{api}/getUpdates")).json()["result"]
    assert update["message"]["text"] == "/start abc"

    keyboard = {"inline_keyboard": [[{"text": "Foi engano", "callback_data": "r:1:m"}]]}
    await http.post(f"{api}/sendMessage", json={"chat_id": ANA, "text": "Alerta", "reply_markup": keyboard})
    (chat,) = (await _shown(http))["telegram"]["chats"]
    (message,) = chat["messages"]
    assert (chat["name"], message["text"], message["media"]) == ("Ana", "Alerta", None)
    await http.post("/do/press", json={"message": message["number"], "button": "Foi engano"})
    assert everything.telegram._updates[-1]["callback_query"]["data"] == "r:1:m"

    await http.post("/do/block", json={"chat": ANA})
    refused = await http.post(f"{api}/sendMessage", json={"chat_id": ANA, "text": "Outro"})
    assert refused.status_code == 403
    assert (await _shown(http))["telegram"]["chats"][0]["blocked"]
    # Recomeçar limpa as conversas, mas não volta a numeração, que o sistema já leu.
    number = everything.telegram._update
    await http.post("/do/reset")
    assert (await _shown(http))["telegram"]["chats"] == []
    assert everything.telegram._update == number


async def test_whatsapp_shows_the_template_already_filled_in(phones):
    _, http = phones
    headers = {"authorization": f"Bearer {whatsapp.TOKEN}"}
    body = {
        "name": "aviso", "language": "pt_BR", "category": "UTILITY",
        "components": [{"type": "BODY", "text": "Aviso do sistema: {{1}}. Confira no painel.",
                        "example": {"body_text": [["a câmera voltou"]]}}],
    }  # fmt: skip
    made = await http.post(f"/whatsapp/v26.0/{whatsapp.ACCOUNT_ID}/message_templates", json=body, headers=headers)
    assert made.json()["status"] == "PENDING", made.text
    await http.post("/do/approve")
    content = {
        "messaging_product": "whatsapp", "recipient_type": "individual", "to": "5511999990000", "type": "template",
        "template": {"name": "aviso", "language": {"code": "pt_BR"},
                     "components": [{"type": "body", "parameters": [{"type": "text", "text": "o portão abriu"}]}]},
    }  # fmt: skip
    sent = await http.post(f"/whatsapp/v26.0/{whatsapp.PHONE_ID}/messages", json=content, headers=headers)
    assert sent.status_code == 200, sent.text
    (message,) = (await _shown(http))["whatsapp"]["messages"]
    assert message["text"] == "Aviso do sistema: o portão abriu. Confira no painel."
    assert (message["template"], message["delivered"]) == ("aviso", True)


async def test_the_page_says_it_is_not_real_and_an_unknown_order_is_refused(phones):
    _, http = phones
    page = await http.get("/")
    assert "só para testes" in page.text
    assert (await http.post("/do/explodir")).status_code == 404
    assert (await http.get("/files/telegram/nada")).status_code == 404
