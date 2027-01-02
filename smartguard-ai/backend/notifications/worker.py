"""Serviço ``notifier``: leva os alertas ao Telegram e ao WhatsApp, e traz de volta o que as pessoas respondem.

Só ele usa os tokens salvos no painel. Sem internet, os alertas ficam na fila e saem quando ela volta. Se ele parar,
a vigilância continua, e na volta ele conta o que alguém ainda não soube.
"""

import asyncio
import json
import logging
import tempfile
import uuid
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import timedelta
from functools import partial
from pathlib import Path

import httpx
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from backend.core.clock import utcnow
from backend.core.config import Settings
from backend.database.models import Incident, Notification, Recipient
from backend.notifications import state
from backend.notifications.bot import Bot
from backend.notifications.catalog import Channel
from backend.notifications.composer import Composer, Withdrawn
from backend.notifications.delivery import DeliveryError
from backend.notifications.line import Line, TelegramLine, WhatsAppLine
from backend.notifications.media import MediaDesk
from backend.notifications.outbox import Outbox, set_problem
from backend.notifications.photographer import NotYet
from backend.notifications.planner import Planner
from backend.notifications.policy import AlertSettings
from backend.notifications.watch import Watch
from backend.notifications.whatsapp import TemplateRefusedError
from backend.recorder import moments
from backend.system import settings as system_settings
from backend.workers.base import Worker

logger = logging.getLogger(__name__)

_PLAN_SECONDS = 10
_FOLLOW_SECONDS = 30
# Uma mensagem nova acorda quem envia. Isto é para o caso de o aviso se perder.
_IDLE = 15.0
# Uma rajada de notícias vira uma volta só.
_BREATH = 0.3
_ALERTS_AT_ONCE, _VIDEOS_AT_ONCE = 4, 1
# O Telegram aceita uma mensagem por segundo em cada conversa, e vinte por minuto em um grupo.
_PACE, _GROUP_PACE = 1.1, 3.1
# Ao desligar, quem já começou a enviar termina.
_FINISH_SECONDS = 15
# Um alerta de dois dias atrás não precisa mais mudar de cara.
_EDIT_WITHIN = timedelta(hours=48)
_NEWS = {"incident.updated", "recording.clip", "settings.updated", "notification.recipient", state.QUEUED}


@dataclass(slots=True)
class _Lane:
    """Quantas mensagens vão ao mesmo tempo. Vídeos têm a sua, e não seguram os alertas."""

    videos: bool
    size: int
    running: int = 0
    # Quem está recebendo agora, ou acabou de receber: a próxima mensagem para eles espera.
    busy: set[uuid.UUID] = field(default_factory=set)


class NotifierWorker(Worker):
    name = "notifier"

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)
        self.http = httpx.AsyncClient(limits=httpx.Limits(max_connections=20))
        self.outbox = Outbox(self.db, self.bus)
        self.planner = Planner(self.db, self.redis)
        self.desk = MediaDesk(
            settings.data_dir, Path(tempfile.gettempdir()) / f"alertas-{uuid.uuid4().hex[:8]}",
            partial(moments.find, self.db, settings.data_dir),
        )  # fmt: skip
        self.composer = Composer(self.db, self.redis, self.desk, settings.go2rtc_rtsp_url)
        self.watch = Watch(self.db, self.redis)
        common = (settings, self.db, self.redis, self.bus, self.http)
        self.telegram = TelegramLine(*common, listener=self._hear)
        self.whatsapp = WhatsAppLine(*common)
        self.lines: dict[Channel, Line] = {"telegram": self.telegram, "whatsapp": self.whatsapp}
        self.bot = Bot(self.db, self.redis, self.bus, self.telegram.heard)
        self.news = asyncio.Event()
        self.reviewed = asyncio.Event()
        self.changed = asyncio.Event()
        # Canais salvos de novo: pedem uma tentativa já, mesmo sem nada ter mudado.
        self._again: set[str] = set()
        self._sending: set[asyncio.Task[None]] = set()

    async def run(self) -> None:
        await self._first()
        async with asyncio.TaskGroup() as group:
            group.create_task(self._listen())
            group.create_task(self.every(_FOLLOW_SECONDS, self.follow, wake=self.changed, slowest=30))
            group.create_task(self.every(_PLAN_SECONDS, self.plan, wake=self.news, slowest=10))
            group.create_task(self.every(30, self.show_reviews, wake=self.reviewed))
            group.create_task(self.every(5, self.look, slowest=30))
            group.create_task(self.every(10, self.watch.alive))
            group.create_task(self.every(3600, self.expire, jitter=60))
            for line in self.lines.values():
                group.create_task(self.deliver(line))

    async def _first(self) -> None:
        """Antes de tudo: saber que canais existem. Sem isso, a fila pareceria ser de canais desligados."""
        while True:
            try:
                await self.outbox.recover()
                await self.follow()
                await self.watch.wake_up(self.configured)
                return
            except Exception as exc:
                logger.warning("O serviço de alertas ainda não pode começar: %s", exc)
                await asyncio.sleep(3)

    async def cleanup(self) -> None:
        if self._sending:
            _, left = await asyncio.wait(self._sending, timeout=_FINISH_SECONDS)
            for task in left:
                task.cancel()
            await asyncio.gather(*left, return_exceptions=True)
        await self.telegram.stop()
        await self.http.aclose()
        self.desk.clear()

    async def _listen(self) -> None:
        async for raw in self.bus.listen():
            message = json.loads(raw)
            kind, data = message.get("type"), message.get("data") or {}
            if kind in _NEWS:
                self.news.set()
            if kind == "incident.updated" and data.get("news") == "review":
                self.reviewed.set()
            elif kind == state.QUEUED:
                for line in self.lines.values():
                    line.wake.set()
            elif kind == state.TEMPLATES_WANTED:
                self.changed.set()
            elif kind == "integration.changed" and data.get("key") in self.lines:
                self._again.add(data["key"])
                self.changed.set()

    def _spawn(self, work: object) -> None:
        task = asyncio.ensure_future(work)  # type: ignore[call-overload]
        self._sending.add(task)
        task.add_done_callback(self._done)

    def _done(self, task: asyncio.Task[None]) -> None:
        self._sending.discard(task)
        if not task.cancelled() and (error := task.exception()):
            logger.error("Falha em um envio", exc_info=error)

    async def _hear(self, bot: object) -> None:
        await self.bot.listen(bot)  # type: ignore[arg-type]

    # ------------------------------------------------------------ o que dizer

    @property
    def configured(self) -> set[Channel]:
        """Canais ligados no painel, mesmo que estejam com problema agora."""
        return {channel for channel, line in self.lines.items() if line.enabled}

    async def follow(self) -> None:
        for channel, line in self.lines.items():
            again = channel in self._again
            self._again.discard(channel)
            await line.follow(again=again)
        if self.whatsapp.online and await self.redis.getdel(state.TEMPLATES_KEY):
            self._spawn(self.whatsapp.create_templates())

    async def plan(self) -> None:
        await self.outbox.give_up(self.configured)
        created = await self.planner.plan(self.configured)
        able = {channel for channel in self.configured if self.lines[channel].can_send("video")}
        created += await self.planner.videos(able)
        if created:
            for line in self.lines.values():
                line.wake.set()
        await asyncio.sleep(_BREATH)

    async def look(self) -> None:
        if await self.watch.look(self.configured):
            for line in self.lines.values():
                line.wake.set()

    async def expire(self) -> None:
        async with self.db.session() as session:
            settings = await system_settings.load(session, "alerts", AlertSettings)
        if removed := await self.outbox.expire(settings.history_days):
            logger.info("%d mensagens antigas apagadas do registro", removed)
        self.desk.tidy()

    # ------------------------------------------------------------ enviar

    async def deliver(self, line: Line) -> None:
        """Tira da fila e envia, enquanto o canal estiver de pé."""
        lanes = (_Lane(videos=False, size=_ALERTS_AT_ONCE), _Lane(videos=True, size=_VIDEOS_AT_ONCE))
        while True:
            line.wake.clear()
            try:
                wait = await self._dispatch(line, lanes)
            except Exception as exc:
                logger.warning("Os alertas esperam pelo banco de dados: %s", exc)
                wait = 5
            with suppress(TimeoutError):
                async with asyncio.timeout(wait):
                    await line.wake.wait()

    async def _dispatch(self, line: Line, lanes: tuple[_Lane, ...]) -> float:
        """Devolve por quantos segundos não há nada para fazer."""
        if not line.usable:
            return _IDLE
        if wait := line.waits():
            return wait
        if not line.online:
            await line.check()
            if not line.online:
                return line.waits() or 1
        if line.reopened:
            # Ficou sem contato: o que atrasou demais sai resumido.
            await self.planner.digest(line.channel)
            line.reopened = False
        for lane in lanes:
            free = lane.size - lane.running
            if free <= 0:
                continue
            for row in await self.outbox.take(line.channel, videos=lane.videos, most=free, busy=lane.busy):
                assert row.recipient_id is not None
                lane.busy.add(row.recipient_id)
                lane.running += 1
                self._spawn(self._serve(line, lane, row, row.recipient_id))
        due = await self.outbox.next_due(line.channel)
        # Quem termina de enviar acorda este laço. Antes disso, olhar de novo não adianta.
        soonest = 1.0 if any(lane.busy for lane in lanes) else 0.05
        return _IDLE if due is None else min(max((due - utcnow()).total_seconds(), soonest), _IDLE)

    async def _serve(self, line: Line, lane: _Lane, row: Notification, recipient_id: uuid.UUID) -> None:
        rest = 0.0
        try:
            rest = await self._send(line, row)
        except Exception:
            logger.exception("Falha ao enviar um alerta")
            await self.outbox.retry(row, "Erro interno ao preparar a mensagem.")
        finally:
            lane.running -= 1

            def release() -> None:
                lane.busy.discard(recipient_id)
                line.wake.set()

            asyncio.get_running_loop().call_later(rest, release)
            line.wake.set()

    async def _send(self, line: Line, row: Notification) -> float:
        """Devolve por quantos segundos esta pessoa não pode receber outra."""
        try:
            ready = await self.composer.prepare(row)
        except Withdrawn as exc:
            await self.outbox.cancel(row, str(exc))
            return 0
        except NotYet:
            await self.outbox.back(row, seconds=1)
            return 0
        messenger = line.messenger
        if messenger is None:  # desligado enquanto a mensagem era preparada
            await self.outbox.back(row)
            return 0
        try:
            sent = await messenger.send(ready.address, ready.out)
        except DeliveryError as exc:
            await self._failed(line, row, exc)
            return exc.after or 0
        await self.outbox.change(
            row, status="sent", sent_at=utcnow(), external_id=sent.external_id, media=sent.media, error=None,
            is_simulation=line.simulation, **ready.values,
        )  # fmt: skip
        await line.worked()
        if await set_problem(self.db, row.recipient_id, None):
            await self.bus.publish("notification.recipient", {"id": row.recipient_id})
        if row.kind == "incident":
            self.news.set()  # o vídeo pode já estar pronto
        return _GROUP_PACE if ready.address.startswith("-") else _PACE

    async def _failed(self, line: Line, row: Notification, error: DeliveryError) -> None:
        if error.about == "channel":
            await line.trouble(error)
            await self.outbox.back(row)
        elif error.about == "recipient" and error.retry:
            if error.moved_to:
                await self._move(row, error.moved_to)
            await self.outbox.back(row, seconds=error.after or 0)
        elif error.retry:
            if isinstance(error, TemplateRefusedError):
                await self.whatsapp.refresh()
            await self.outbox.retry(row, str(error), after=error.after)
        else:
            logger.warning("Alerta não entregue a %s: %s", row.recipient_name, error)
            await self.outbox.fail(row, str(error))
            if error.about == "recipient" and await set_problem(self.db, row.recipient_id, str(error)):
                await self.bus.publish("notification.recipient", {"id": row.recipient_id})

    async def _move(self, row: Notification, address: str) -> None:
        """Um grupo do Telegram que cresce ganha outro número."""
        with suppress(IntegrityError):
            async with self.db.session() as session:
                change = update(Recipient).where(Recipient.id == row.recipient_id).values(address=address)
                await session.execute(change)

    # ------------------------------------------------------------ depois de conferido

    async def show_reviews(self) -> None:
        """Alguém conferiu, no painel ou em outra conversa: os alertas já enviados passam a dizer isso."""
        bot = self.telegram.bot
        if bot is None or not self.telegram.online:
            return
        query = (
            select(Notification)
            .join(Incident, Incident.id == Notification.incident_id)
            .where(
                Notification.channel == "telegram", Notification.kind == "incident", Notification.status == "sent",
                Notification.sent_at > utcnow() - _EDIT_WITHIN, Notification.external_id.is_not(None),
                Notification.review.is_distinct_from(Incident.review),
            )
            .order_by(Notification.sent_at.desc()).limit(50)
        )  # fmt: skip
        async with self.db.session() as session:
            rows = [*await session.scalars(query)]
        for row in rows:
            found = await self.composer.refreshed(row)
            review = found[2] if found else "pending"
            if found and row.external_id:
                try:
                    await bot.edit(row.external_id, found[0], found[1], media=row.media is not None)
                except DeliveryError as exc:
                    if exc.about == "channel":
                        return  # tenta de novo na próxima volta
                    logger.info("Um alerta antigo não pôde ser atualizado: %s", exc)
            async with self.db.session() as session:
                change = update(Notification).where(Notification.id == row.id).values(review=review)
                await session.execute(change)
            await asyncio.sleep(0.1)
