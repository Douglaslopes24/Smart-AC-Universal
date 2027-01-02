"""Guarda no banco o que o motor percebeu e encomenda o vídeo de cada acontecimento.

Cada registro tem um identificador calculado a partir do que ele é. Se o serviço cai e processa de novo os últimos
segundos, grava por cima do que já existe, em vez de criar outro.
"""

import logging
import uuid
from collections import OrderedDict
from collections.abc import AsyncIterator
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, and_, delete, exists, literal_column, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from backend.behavior.ledger import Change, News, Occurrence
from backend.behavior.policy import HourProfile
from backend.behavior.registry import OCCURRENCES
from backend.behavior.scene import Visit
from backend.behavior.text import title
from backend.core.clock import utcnow
from backend.core.ids import named_uuid7
from backend.database.models import BehaviorEvent, Camera, Clip, Incident, Sensor, Zone, ZoneVisit
from backend.database.session import Database
from backend.recorder import clips, policy
from backend.risk_engine.incidents import Entry, IncidentBook, IncidentNews
from backend.risk_engine.levels import Level, at_least
from backend.risk_engine.retention import is_kept

logger = logging.getLogger(__name__)

_BATCH = 200
_DELETE_BATCH = 2000
# Com o banco fora do ar, os registros esperam na memória até este limite. Depois os mais antigos são perdidos.
_MAX_PENDING = 20_000
# Um vídeo que ainda espera o fim cresce para mostrar também o que acontece em seguida, até passar isto das margens.
# É também o maior atraso para quem espera o vídeo. Sem limite, em um lugar movimentado ele nunca ficaria pronto.
_CLIP_GROWTH = timedelta(seconds=60)
_PROFILE_DAYS = 60
# O que muda em um acontecimento depois de criado.
_CHANGING = ("stage", "level", "notify", "ended_at", "active", "confirmed_at", "details", "person_id")

# Um dia só conta como observado se alguma câmera viu alguma coisa: com o computador desligado, ninguém foi visto.
_PROFILES = text("""
    WITH hours AS (
        SELECT camera_id, kind, timezone(:timezone, hour) AS at FROM track_hours
        WHERE hour >= now() - make_interval(days => :days)
    ), seen AS (
        SELECT camera_id, kind, date_trunc('day', at) AS day, extract(hour FROM at)::int AS hour FROM hours
        WHERE at < date_trunc('day', timezone(:timezone, now()))
    ), observed AS (
        SELECT f.camera_id, count(DISTINCT s.day) AS days
        FROM (SELECT camera_id, min(day) AS day FROM seen GROUP BY 1) AS f JOIN seen s ON s.day >= f.day
        GROUP BY 1
    )
    SELECT o.camera_id, o.days, s.hour, count(DISTINCT s.day) FILTER (WHERE s.kind = 'person') AS busy
    FROM observed o JOIN seen s USING (camera_id) GROUP BY 1, 2, 3
""")


def _when(seconds: float) -> datetime:
    return datetime.fromtimestamp(seconds, tz=UTC)


@dataclass(frozen=True, slots=True)
class EventRow:
    id: uuid.UUID
    # Um sensor pode não ter câmera por perto. Uma câmera nunca vem sem identificador.
    camera_id: uuid.UUID | None
    news: News
    occurrence: Occurrence
    sensor_id: uuid.UUID | None = None
    # A mesma pessoa em câmeras diferentes. Ver ``behavior.journey``.
    person: uuid.UUID | None = None


@dataclass(frozen=True, slots=True)
class VisitRow:
    id: uuid.UUID
    camera_id: uuid.UUID
    visit: Visit


@dataclass(frozen=True, slots=True)
class Saved:
    """O que mudou no banco e interessa a quem está olhando."""

    event: BehaviorEvent
    news: News
    # Vídeo que acabou de ser encomendado.
    clip: uuid.UUID | None = None


def event_row(
    camera_id: uuid.UUID | None, change: Change, *, sensor: uuid.UUID | None = None, person: str | None = None
) -> EventRow:
    """O começo da passagem é o que há de mais estável: não depende de onde a leitura recomeçou."""
    entry = change.occurrence
    source = entry.who.track or sensor or camera_id
    event_id = named_uuid7(entry.who.since, "event", change.key, source, entry.number)
    # A cópia congela os números. O motor continua mudando o original.
    who = uuid.UUID(person) if person else None
    return EventRow(event_id, camera_id, change.news, replace(entry), sensor, who)


def visit_row(camera_id: uuid.UUID, visit: Visit) -> VisitRow:
    visit_id = named_uuid7(visit.entered, "visit", visit.zone_id, visit.track, visit.side or "")
    return VisitRow(visit_id, camera_id, visit)


def _merged(older: EventRow, newer: EventRow) -> EventRow:
    """Os números são os mais novos. A notícia é a mais importante das duas."""
    return replace(newer, news=older.news) if older.news in ("new", "stage") else newer


@dataclass(slots=True)
class EventStore:
    db: Database
    clip_level: Level = "attention"
    book: IncidentBook = field(default_factory=IncidentBook)
    events: OrderedDict[uuid.UUID, EventRow] = field(default_factory=OrderedDict)
    visits: OrderedDict[uuid.UUID, VisitRow] = field(default_factory=OrderedDict)
    _warned: bool = False

    def put_visit(self, visit: VisitRow) -> None:
        self.visits[visit.id] = visit
        self._limit()

    def put_event(self, event: EventRow) -> None:
        """Só a versão mais nova de cada registro interessa."""
        older = self.events.get(event.id)
        self.events[event.id] = _merged(older, event) if older else event
        self._limit()

    def _limit(self) -> None:
        if len(self.events) + len(self.visits) > _MAX_PENDING:
            (self.visits or self.events).popitem(last=False)
            if not self._warned:
                self._warned = True
                logger.error("O banco está fora do ar há muito tempo e parte do histórico está sendo perdida")

    async def save(self) -> AsyncIterator[Saved | IncidentNews]:
        """Grava o que está esperando. Se falhar, nada se perde: a próxima chamada tenta de novo."""
        while self.events or self.visits:
            events = [self.events.popitem(last=False)[1] for _ in range(min(_BATCH, len(self.events)))]
            visits = [self.visits.popitem(last=False)[1] for _ in range(min(_BATCH, len(self.visits)))]
            try:
                async with self.db.session() as session:
                    saved = await self._save(session, events, visits)
            except BaseException:
                self._give_back(events, visits)
                raise
            for item in saved:
                yield item
        self._warned = False

    def _give_back(self, events: list[EventRow], visits: list[VisitRow]) -> None:
        """Devolve à fila o que não foi salvo, sem passar por cima de uma versão mais nova que tenha chegado."""
        for event in reversed(events):
            newer = self.events.get(event.id)
            self.events[event.id] = _merged(event, newer) if newer else event
            self.events.move_to_end(event.id, last=False)
        for visit in reversed(visits):
            self.visits.setdefault(visit.id, visit)
            self.visits.move_to_end(visit.id, last=False)

    async def _save(
        self, session: AsyncSession, events: list[EventRow], visits: list[VisitRow]
    ) -> list[Saved | IncidentNews]:
        # Uma câmera, um sensor ou uma zona apagada neste intervalo não pode derrubar o lote dos outros.
        wanted = {row.camera_id for row in (*events, *visits) if row.camera_id}
        found = select(Camera).where(Camera.id.in_(wanted)).with_for_update(key_share=True, of=Camera)
        cameras = {camera.id: camera for camera in await session.scalars(found)}
        wanted = {row.sensor_id for row in events if row.sensor_id}
        known_sensors = select(Sensor).where(Sensor.id.in_(wanted)).with_for_update(key_share=True, of=Sensor)
        sensors = {sensor.id: sensor for sensor in await session.scalars(known_sensors)} if wanted else {}
        named = {uuid.UUID(row.visit.zone_id) for row in visits}
        named |= {uuid.UUID(row.occurrence.zone_id) for row in events if row.occurrence.zone_id}
        zones = {*await session.scalars(select(Zone.id).where(Zone.id.in_(named)).with_for_update(key_share=True))}
        known = [row for row in visits if row.camera_id in cameras and uuid.UUID(row.visit.zone_id) in zones]
        if known:
            await _keep_visits(session, known)
        gone: list[uuid.UUID] = []
        saved: list[Saved | IncidentNews] = []
        entries: list[Entry] = []
        defaults = await policy.load_defaults(session) if events else policy.RecordingSettings()
        for row in events:
            camera = cameras.get(row.camera_id) if row.camera_id else None
            sensor = sensors.get(row.sensor_id) if row.sensor_id else None
            if (sensor if row.sensor_id else camera) is None:
                gone.append(row.id)
                continue
            event, created = await _keep_event(session, row, camera, sensor, zones)
            clip, grew = None, created or row.news == "stage"
            entries.append(Entry(event, created, changed=grew or row.news == "new"))
            serious = at_least(event.level, self.clip_level)  # type: ignore[arg-type]
            if camera is not None and grew and event.clip_id is None and serious:
                clip = await _evidence(session, event, camera, policy.effective(camera, defaults))
            # Processado de novo depois de uma queda, o que era novo já foi anunciado.
            news: News = "new" if created else "stage" if row.news == "new" else row.news
            if news in ("new", "stage", "end"):
                saved.append(Saved(event, news, clip))
        if gone:
            over = update(BehaviorEvent).where(BehaviorEvent.id.in_(gone)).values(active=False)
            await session.execute(over)
        # Por último: a nota olha o que acabou de ser gravado, e os vídeos já têm dono.
        return [*saved, *await self.book.follow(session, entries)]

    async def close_incidents(self) -> list[IncidentNews]:
        async with self.db.session() as session:
            return await self.book.close(session, utcnow())

    async def recover(self) -> None:
        """Ao ligar: nada está em andamento até que o motor diga o contrário."""
        async with self.db.session() as session:
            await session.execute(update(ZoneVisit).where(ZoneVisit.active).values(active=False))
            await session.execute(update(BehaviorEvent).where(BehaviorEvent.active).values(active=False))

    async def expire(self, event_days: int, visit_days: int) -> int:
        now, removed = utcnow(), 0
        oldest = now - timedelta(days=event_days)
        # Um incidente guardado por mais tempo leva junto os acontecimentos dele.
        kept = exists().where(Incident.id == BehaviorEvent.incident_id, is_kept())
        rules: tuple[tuple[Any, ColumnElement[bool]], ...] = (
            (ZoneVisit, ZoneVisit.left_at < now - timedelta(days=visit_days)),
            (BehaviorEvent, and_(BehaviorEvent.ended_at < oldest, ~kept)),
            (Incident, and_(Incident.ended_at < oldest, ~is_kept())),
        )
        for model, old in rules:
            while True:
                batch = select(model.id).where(old).limit(_DELETE_BATCH)
                async with self.db.session() as session:
                    result = await session.execute(delete(model).where(model.id.in_(batch)))
                removed += result.rowcount  # type: ignore[attr-defined]
                if result.rowcount < _DELETE_BATCH:  # type: ignore[attr-defined]
                    break
        return removed


async def _keep_visits(session: AsyncSession, rows: list[VisitRow]) -> None:
    statement = insert(ZoneVisit).values(
        [
            {
                "id": row.id, "zone_id": uuid.UUID(row.visit.zone_id), "camera_id": row.camera_id,
                "track_id": uuid.UUID(row.visit.track), "kind": row.visit.kind,
                "entered_at": _when(row.visit.entered), "left_at": _when(max(row.visit.left, row.visit.entered)),
                "active": row.visit.active, "side": row.visit.side,
            }
            for row in rows
        ]
    )  # fmt: skip
    changed = {"left_at": statement.excluded.left_at, "active": statement.excluded.active}
    await session.execute(statement.on_conflict_do_update(index_elements=[ZoneVisit.id], set_=changed))


async def _keep_event(
    session: AsyncSession, row: EventRow, camera: Camera | None, sensor: Sensor | None, zones: set[uuid.UUID]
) -> tuple[BehaviorEvent, bool]:
    """Devolve o registro e se ele acabou de nascer."""
    entry = row.occurrence
    zone_id = uuid.UUID(entry.zone_id) if entry.zone_id else None
    source = sensor or camera
    place = source.environment if source else None
    statement = insert(BehaviorEvent).values(
        id=row.id, camera_id=camera.id if camera else None, camera_name=camera.name if camera else None,
        sensor_id=sensor.id if sensor else None, sensor_name=sensor.name if sensor else None,
        environment_id=place.id if place else None, environment_name=place.name if place else None,
        # Um sensor de verdade não vira simulação por ter uma câmera de teste por perto.
        is_simulation=camera is not None and sensor is None and camera.is_simulation,
        zone_id=zone_id if zone_id in zones else None, zone_name=entry.zone_name, zone_kind=entry.zone_kind,
        rule=entry.rule, stage=entry.stage, level=entry.level, experimental=OCCURRENCES[entry.rule].experimental,
        notify=entry.notify, kind=entry.who.kind,
        track_id=uuid.UUID(entry.who.track) if entry.who.track else None, person_id=row.person,
        started_at=_when(entry.started), occurred_at=_when(entry.occurred),
        ended_at=_when(max(entry.seen, entry.started)), active=entry.active,
        confirmed_at=_when(entry.confirmed) if entry.confirmed else None, box=entry.who.box, details=entry.details,
    )  # fmt: skip
    changed = {name: statement.excluded[name] for name in _CHANGING}
    # ``xmax`` é zero em uma linha que acabou de ser criada.
    result = await session.execute(
        statement.on_conflict_do_update(index_elements=[BehaviorEvent.id], set_=changed).returning(
            BehaviorEvent, literal_column("xmax = 0")
        ),
        execution_options={"populate_existing": True},
    )
    event, created = result.one()
    return event, created


async def _evidence(
    session: AsyncSession, event: BehaviorEvent, camera: Camera, rules: policy.Policy
) -> uuid.UUID | None:
    """Liga o acontecimento a um vídeo com as margens inteiras em volta dele, o de um vizinho ou um novo.

    Devolve o identificador quando o gravador precisa saber: um vídeo novo, ou um que passou a ser deste instante.
    """
    if rules.mode == "off":
        return None
    start, end = event.occurred_at - rules.pre, event.occurred_at + rules.post
    name = title(event.rule, event.zone_name, event.stage)[:160]
    details = {"rule": event.rule, "event": str(event.id), "level": event.level}
    # Um vídeo que o gravador está pegando neste instante fica de fora.
    near = (
        select(Clip)
        .where(
            Clip.camera_id == camera.id, Clip.kind == "event", Clip.status != "failed",
            Clip.started_at <= end, Clip.ended_at >= start,
        )
        .order_by(Clip.ended_at.desc()).with_for_update(skip_locked=True)
    )  # fmt: skip
    for clip in await session.scalars(near):
        begins, ends = min(clip.started_at, start), max(clip.ended_at, end)
        waiting = clip.status == "waiting"
        covers = (begins, ends) == (clip.started_at, clip.ended_at)
        if not covers and not (waiting and ends - begins <= rules.pre + rules.post + _CLIP_GROWTH):
            continue
        clip.started_at, clip.ended_at = begins, ends
        if waiting and not at_least(clip.details.get("level", "info"), event.level):
            # O nome e a foto de capa são do mais grave.
            clip.occurred_at, clip.title, clip.details = event.occurred_at, name, details
            event.clip_id = clip.id
            return clip.id
        event.clip_id = clip.id
        return None
    clip = clips.request(
        session, camera, kind="event", occurred_at=event.occurred_at, started_at=start, ended_at=end,
        title=name, expires_at=utcnow() + rules.keep_clips, details=details,
    )  # fmt: skip
    await session.flush()
    event.clip_id = clip.id
    return clip.id


async def hour_profiles(session: AsyncSession, timezone: str) -> dict[str, HourProfile]:
    """Por câmera: dias observados e em quantos deles houve gente em cada hora do relógio do local."""
    found: dict[str, tuple[int, list[int]]] = {}
    for camera_id, days, hour, busy in await session.execute(
        _PROFILES, {"timezone": timezone, "days": _PROFILE_DAYS}
    ):
        found.setdefault(str(camera_id), (days, [0] * 24))[1][hour] = busy
    return {camera: HourProfile(days, tuple(hours)) for camera, (days, hours) in found.items()}
