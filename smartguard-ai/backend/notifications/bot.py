"""O robô do Telegram do outro lado: quem escreve para ele e quem toca nos botões de um alerta.

Só conversas cadastradas no painel recebem alertas, e só as autorizadas respondem. Um desconhecido que ache o robô
não fica sabendo nem de que lugar ele é.
"""

import json
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Any, cast
from zoneinfo import ZoneInfo

from redis.asyncio import Redis
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from backend.auth import audit
from backend.cameras import state as cameras_state
from backend.core.bus import EventBus, dumps
from backend.core.clock import utcnow
from backend.core.words import listed
from backend.database.models import Camera, Incident, Notification, Recipient
from backend.database.session import Database
from backend.notifications.delivery import DeliveryError
from backend.notifications.message import NAME, REVIEWS, Place, Text
from backend.notifications.state import CHANGED, CHATS_KEY, CHATS_SECONDS, invite_key
from backend.notifications.telegram import TelegramBot
from backend.recorder import state as recorder_state
from backend.risk_engine import history
from backend.risk_engine.levels import LABELS
from backend.risk_engine.review import Review, Reviewer, review
from backend.system import settings as system_settings

logger = logging.getLogger(__name__)

_CONCLUSIONS: dict[str, Review] = {"c": "confirmed", "h": "harmless", "m": "mistaken"}
# Um desconhecido que insiste recebe uma resposta por minuto.
_STRANGER_SECONDS = 60
_MOST_CHATS = 50
_MOST_FAILURES = 10
_GONE = ("kicked", "left")
_LEFT = {
    True: "O robô foi retirado deste grupo. Coloque de novo.",
    False: "Esta pessoa bloqueou o robô. Ela precisa desbloquear e tocar em Iniciar.",
}


class Bot:
    def __init__(self, db: Database, redis: Redis, bus: EventBus, heard: Callable[[], Awaitable[None]]) -> None:
        self.db = db
        self.redis = redis
        self.bus = bus
        # Chamado a cada resposta do Telegram: o robô está ouvindo.
        self.heard = heard
        self._bot: TelegramBot | None = None
        self._answered: dict[int, float] = {}
        # A partir de que novidade ler, e quantas vezes ela já falhou.
        self._next: int | None = None
        self._failures = 0

    async def listen(self, bot: TelegramBot) -> None:
        """Recebe até ser cancelado. Cada novidade é confirmada só depois de tratada."""
        if bot is not self._bot:
            self._bot, self._next, self._failures = bot, None, 0
        seconds = 0  # a primeira pergunta volta na hora, e mostra se o robô é só nosso
        while True:
            updates = await bot.updates(self._next, seconds=seconds)
            await self.heard()
            seconds = 50
            for item in updates:
                try:
                    await self.handle(bot, item)
                except DeliveryError as exc:
                    # Um toque antigo não pode mais ser respondido. O que ele pedia já foi feito.
                    logger.info("O robô não conseguiu responder: %s", exc)
                except Exception:
                    # O banco pode ter caído. Quem chama espera e volta para esta mesma novidade.
                    self._failures += 1
                    if self._failures < _MOST_FAILURES:
                        raise
                    logger.exception("Uma resposta do Telegram foi deixada de lado")
                self._next, self._failures = item["update_id"] + 1, 0

    async def handle(self, bot: TelegramBot, item: dict[str, Any]) -> None:
        if message := item.get("message"):
            await self._message(bot, message)
        elif query := item.get("callback_query"):
            await self._button(bot, query)
        elif member := item.get("my_chat_member"):
            await self._membership(member)

    # ------------------------------------------------------------ conversas

    async def _message(self, bot: TelegramBot, message: dict[str, Any]) -> None:
        chat, words = message["chat"], str(message.get("text") or "").split()
        if chat.get("type") not in ("private", "group", "supergroup"):
            return
        if moved := message.get("migrate_to_chat_id"):
            await self._moved(str(chat["id"]), str(moved))
            return
        command = words[0].split("@")[0].lower() if words and words[0].startswith("/") else ""
        code = words[1] if command == "/start" and len(words) > 1 else ""
        invited = bool(code) and bool(await self.redis.exists(invite_key(code)))
        recipient = await self._recipient(chat["id"])
        await self._remember(chat, message.get("from") or {}, invited=invited)
        if recipient is not None:
            await self._know(recipient)
            if command in ("/start", "/ajuda", "/help", "/situacao"):
                await bot.say(str(chat["id"]), await self._about(recipient))
            return
        if chat["type"] != "private" and not command:
            return  # conversa do grupo, que não é com o robô
        now = time.monotonic()
        if now - self._answered.get(chat["id"], -_STRANGER_SECONDS) < _STRANGER_SECONDS:
            return
        self._answered = {**dict([*self._answered.items()][-1000:]), chat["id"]: now}
        await bot.say(str(chat["id"]), _welcome(chat["id"], invited=invited))

    async def _recipient(self, chat_id: int, session: AsyncSession | None = None) -> Recipient | None:
        query = select(Recipient).where(Recipient.channel == "telegram", Recipient.address == str(chat_id))
        if session is not None:
            return await session.scalar(query)
        async with self.db.session() as own:
            return await own.scalar(query)

    async def _remember(self, chat: dict[str, Any], person: dict[str, Any], *, invited: bool) -> None:
        """Mostra a conversa no painel, para ser escolhida."""
        known = json.loads(await self.redis.hget(CHATS_KEY, str(chat["id"])) or "{}")  # type: ignore[misc]
        now = utcnow()
        entry = {
            "id": str(chat["id"]), "name": _name(chat), "group": chat["type"] != "private",
            "username": person.get("username") if chat["type"] == "private" else None,
            "invited_at": now if invited else known.get("invited_at"), "at": now,
        }  # fmt: skip
        await self.redis.hset(CHATS_KEY, str(chat["id"]), dumps(entry))  # type: ignore[misc]
        await self.redis.expire(CHATS_KEY, CHATS_SECONDS)
        others = await self.redis.hgetall(CHATS_KEY)  # type: ignore[misc]
        if len(others) > _MOST_CHATS:
            oldest = sorted(others, key=lambda key: json.loads(others[key])["at"])[:-_MOST_CHATS]
            await self.redis.hdel(CHATS_KEY, *oldest)  # type: ignore[misc]
        await self.bus.publish("notification.chat", {"id": entry["id"]})

    async def _know(self, recipient: Recipient, problem: str | None = None) -> None:
        """Quem escreve para o robô já pode receber de novo."""
        if recipient.problem == problem:
            return
        async with self.db.session() as session:
            change = update(Recipient).where(Recipient.id == recipient.id).values(problem=problem)
            await session.execute(change)
        await self.bus.publish("notification.recipient", {"id": recipient.id})

    async def _membership(self, member: dict[str, Any]) -> None:
        """Alguém bloqueou ou desbloqueou o robô, ou o pôs em um grupo, ou o tirou de lá."""
        chat, status = member["chat"], member["new_chat_member"]["status"]
        recipient = await self._recipient(chat["id"])
        group = chat.get("type") != "private"
        if status in _GONE:
            await self.redis.hdel(CHATS_KEY, str(chat["id"]))  # type: ignore[misc]
            if recipient is not None:
                await self._know(recipient, _LEFT[group])
            return
        if group:
            await self._remember(chat, {}, invited=False)
        if recipient is not None:
            await self._know(recipient)

    async def _moved(self, old: str, new: str) -> None:
        """Um grupo que cresce ganha outro número."""
        async with self.db.session() as session:
            taken = select(Recipient.id).where(Recipient.channel == "telegram", Recipient.address == new)
            if await session.scalar(taken) is None:
                await session.execute(
                    update(Recipient)
                    .where(Recipient.channel == "telegram", Recipient.address == old)
                    .values(address=new)
                )
        await self.redis.hdel(CHATS_KEY, old)  # type: ignore[misc]

    async def _about(self, recipient: Recipient) -> Text:
        """Como o sistema está agora, para quem já recebe alertas."""
        now = utcnow()
        statuses = await cameras_state.board.read_all(self.redis)
        recording = await recorder_state.board.read_all(self.redis)
        async with self.db.session() as session:
            place = Place.of(await system_settings.load_general(session))
            query = select(Camera.id, Camera.name).where(Camera.enabled).order_by(Camera.name)
            if recipient.camera_ids:
                query = query.where(Camera.id.in_(recipient.camera_ids))
            cameras = [*await session.execute(query)]
            risk = await history.now(session, _midnight(now, place.zone))
        down = [name for number, name in cameras if statuses.get(str(number), {}).get("status") != "online"]
        fields = [("Câmeras", f"{len(cameras) - len(down)} de {len(cameras)} no ar" if cameras else "nenhuma")]
        if down:
            fields.append(("Sem imagem", listed(down)))
        states = [recording.get(str(number), {}).get("state") for number, _ in cameras]
        working = f"{states.count('recording')} de {len(cameras)} câmeras"
        fields.append(("Gravação", "parada, o disco está cheio" if "full" in states else working))
        level = LABELS[risk.level].lower()
        fields.append(("Risco agora", f"{risk.score}/100, {level}" if risk.open else "nenhum incidente aberto"))
        notes = []
        if recipient.paused_until and recipient.paused_until > now:
            notes.append(f"Esta conversa está silenciada até {place.clock(recipient.paused_until, now)}.")
        return Text("🛡️", f"{NAME}{place.head}", "Os alertas chegam nesta conversa", tuple(fields), tuple(notes))

    # ------------------------------------------------------------ botões

    async def _button(self, bot: TelegramBot, query: dict[str, Any]) -> None:
        action, _, rest = str(query.get("data") or "").partition(":")
        chat = (query.get("message") or {}).get("chat") or {}
        person = _name(query["from"])
        async with self.db.session() as session:
            recipient = await self._recipient(chat.get("id", 0), session)
            if recipient is None or not recipient.enabled or not recipient.can_answer:
                text = "Esta conversa não pode responder. Quem administra o sistema pode permitir, no painel."
            elif action == "s":
                text = await self._pause(session, recipient, person, int(rest))
            elif action == "r":
                text = await self._review(session, recipient, person, rest)
            else:
                text = "Este botão não vale mais."
        await bot.answer(query["id"], text, alert=recipient is None or not recipient.can_answer)

    async def _pause(self, session: AsyncSession, recipient: Recipient, person: str, minutes: int) -> str:
        place = Place.of(await system_settings.load_general(session))
        now = utcnow()
        recipient.paused_until = now + timedelta(minutes=min(max(minutes, 1), 24 * 60))
        audit.record(
            session, "recipient.paused", username=f"{person} (Telegram)", entity="recipient",
            entity_id=recipient.id, details={"name": recipient.name, "until": recipient.paused_until.isoformat()},
        )  # fmt: skip
        number, clock = recipient.id, place.clock(recipient.paused_until, now)
        await session.commit()
        await self.bus.publish("notification.recipient", {"id": number})
        return f"Sem alertas nesta conversa até {clock}. Fogo, fumaça e gás continuam avisando."

    async def _review(self, session: AsyncSession, recipient: Recipient, person: str, rest: str) -> str:
        number, _, letter = rest.partition(":")
        conclusion = _CONCLUSIONS.get(letter)
        try:
            incident_id = uuid.UUID(number)
        except ValueError:
            conclusion = None
        if conclusion is None:
            return "Este botão não vale mais."
        # Um botão pode ser forjado por quem mexe no aplicativo: só vale para o que foi enviado a esta conversa.
        mine = select(Notification.id).where(
            Notification.recipient_id == recipient.id, Notification.incident_id == incident_id
        )
        if await session.scalar(mine.limit(1)) is None:
            return "Este incidente não foi enviado a esta conversa."
        incident = await session.get(Incident, incident_id, with_for_update=True)
        if incident is None:
            return "Este incidente já foi apagado."
        if incident.review == conclusion:
            return "Já estava anotado. Obrigado."
        if incident.review != "pending":
            who = incident.reviewer or "Alguém"
            return f"{who} já conferiu: {REVIEWS[cast(str, incident.review)]}. Para mudar, abra o painel."
        name = f"{person} (Telegram)"
        recipient_id = recipient.id
        await review(session, self.bus, incident, conclusion, None, Reviewer(name))
        await self.bus.publish(CHANGED, {"recipient_id": recipient_id, "incident_id": incident_id})
        return f"Anotado: {REVIEWS[conclusion]}. Obrigado."


def _name(chat: dict[str, Any]) -> str:
    """Como a pessoa ou o grupo aparece no Telegram."""
    full = " ".join(filter(None, (chat.get("first_name"), chat.get("last_name"))))
    return str(chat.get("title") or full or chat.get("username") or "Sem nome")[:80]


def _welcome(chat_id: int, *, invited: bool) -> Text:
    if invited:
        return Text(
            "🟢", NAME, "Conversa encontrada", (),
            ("Agora volte ao painel e escolha esta conversa para começar a receber os alertas.",),
        )  # fmt: skip
    return Text(
        "🔵", NAME, "Este robô envia alertas de segurança", (("Número desta conversa", str(chat_id)),),
        ("Para receber, peça a quem administra o sistema que cadastre este número no painel.",),
    )  # fmt: skip


def _midnight(now: Any, zone: ZoneInfo) -> Any:
    return now.astimezone(zone).replace(hour=0, minute=0, second=0, microsecond=0)
