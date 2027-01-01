"""O serviço ``engine`` com banco e Redis de verdade: do que a análise escreve ao que o painel lê."""

import asyncio
import copy
import json
import time
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select, update

from backend.behavior.policy import HourProfile
from backend.behavior.store import EventStore, Saved, hour_profiles
from backend.behavior.worker import STATE_KEY, EngineWorker
from backend.core.bus import dumps
from backend.core.clock import utcnow
from backend.core.ids import uuid7
from backend.database.models import BehaviorEvent, Clip, TrackHour, ZoneVisit
from backend.detection.state import STREAM
from tests.test_recordings_api import add_camera, ago
from tests.walkers import Stage, Walker, area, square, walk

pytestmark = pytest.mark.integration
API = "/api/v1"

GARDEN = square("protected", 0, 10)
WALL = area("line", (-4, 7), (4, 7))
VISITOR = walk((-6, 10), (0, 10), 8.0, (6, 10))


@pytest.fixture
async def engine(app, settings):
    """Serviço de verdade, sem ligar as tarefas. Cada teste decide o que acontece e quando."""
    opened: list[EngineWorker] = []

    async def start() -> EngineWorker:
        worker = EngineWorker(settings)
        opened.append(worker)
        await worker._start()
        return worker

    yield start
    for worker in opened:
        await worker.redis.aclose()
        await worker.db.close()


async def draw(admin, camera_id, plan, name="Jardim", **options) -> str:
    body = {"name": name, "kind": plan.kind, "points": plan.points, "level": "suspect", **options}
    response = await admin.post(f"{API}/cameras/{camera_id}/zones", json=body)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def filmed(*walkers: Walker, ended: float = 0, tail: float = 6, fps: float = 5) -> list[dict]:
    """O que a análise escreveria com essas pessoas em cena. A cena termina ``ended`` segundos atrás."""
    stage = Stage()
    stage.play(*walkers, tail=tail, fps=fps)
    messages = copy.deepcopy(stage.messages)
    shift = round((time.time() - ended) * 1000) - messages[-1][0]["at"]
    for message, _ in messages:
        message["at"] += shift
        for track in message["tracks"]:
            track["since"] += shift
    return [{"d": message, **({"l": looks} if looks else {})} for message, looks in messages]


async def send(app, camera_id, scenes: list[dict]) -> None:
    async with app.state.redis.pipeline(transaction=False) as pipe:
        for scene in scenes:
            scene["d"]["camera"] = str(camera_id)
            pipe.xadd(STREAM, {"c": str(camera_id), **{key: dumps(value) for key, value in scene.items()}})
        await pipe.execute()


async def read_on(worker: EngineWorker, count: int | None = None) -> None:
    """Lê o que houver a partir de onde está, ou só as próximas ``count`` mensagens."""
    for message_id, fields in await worker.redis.xrange(STREAM, min=f"({worker.positions[STREAM]}", count=count):
        worker._hear(fields)
        worker.positions[STREAM] = message_id


async def rows(app, model=BehaviorEvent) -> list:
    async with app.state.db.session() as session:
        order = model.occurred_at if model is not ZoneVisit else ZoneVisit.entered_at
        return [*await session.scalars(select(model).order_by(order, model.id))]


def told(event: BehaviorEvent) -> tuple:
    """Tudo o que distingue um acontecimento, menos o que muda a cada execução."""
    return (
        event.id, event.rule, event.stage, event.level, event.active, event.started_at, event.occurred_at,
        event.ended_at, event.confirmed_at, event.details,
    )  # fmt: skip


async def test_an_intrusion_becomes_an_event_with_video_and_history(app, admin, engine):
    camera_id = await add_camera(admin)
    zone_id = await draw(admin, camera_id, GARDEN)
    worker = await engine()
    heard: list[dict] = []

    async def listen():
        async for raw in app.state.bus.listen():
            heard.append(json.loads(raw))

    listening = asyncio.create_task(listen())
    await asyncio.sleep(0.1)
    await send(app, camera_id, filmed(VISITOR))
    for count in (24, 20, None):
        await read_on(worker, count)
        await worker.save()
    async with asyncio.timeout(5):
        while sum(item["type"] == "behavior.event" for item in heard) < 3:
            await asyncio.sleep(0.02)
    listening.cancel()

    (event,) = await rows(app)
    assert (event.rule, event.stage, event.level, event.active) == ("intrusion", "confirmed", "suspect", False)
    assert (event.camera_name, event.zone_name, str(event.zone_id)) == ("Portão", "Jardim", zone_id)
    assert event.started_at < event.occurred_at < event.confirmed_at < event.ended_at
    assert all(0 <= value <= 1 for value in event.box)
    (visit,) = await rows(app, ZoneVisit)
    assert (str(visit.zone_id), visit.track_id, visit.active) == (zone_id, event.track_id, False)
    assert (visit.left_at - visit.entered_at).total_seconds() == pytest.approx(event.details["seconds"], abs=1)
    # 15 segundos antes e 45 depois, como pede o padrão da gravação.
    (clip,) = await rows(app, Clip)
    assert clip.id == event.clip_id
    assert (clip.status, clip.title, clip.kind) == ("waiting", "Entrada em área restrita: Jardim", "event")
    assert clip.started_at == event.occurred_at - timedelta(seconds=15)
    assert clip.ended_at == event.occurred_at + timedelta(seconds=45)

    news = [item["data"] for item in heard if item["type"] == "behavior.event"]
    assert [item["news"] for item in news] == ["new", "stage", "end"]
    assert news[0]["event"]["text"].startswith("Uma pessoa entrou em “Jardim”")
    assert news[2]["event"]["text"] == f"Uma pessoa entrou em “Jardim” e ficou {event.details['seconds']} s."
    asked = [item["data"] for item in heard if item["type"] == "clip.requested"]
    assert asked == [{"id": str(clip.id)}]


@pytest.mark.parametrize("cut", [20, 38, 47, 60, 80, 105])
async def test_a_crash_at_any_moment_loses_and_repeats_nothing(app, admin, engine, cut):
    """O serviço morre sem aviso, com parte do que viu só na memória, e outro continua do ponto guardado."""
    camera_id = await add_camera(admin)
    await draw(admin, camera_id, GARDEN)
    await draw(admin, camera_id, WALL, "Muro")
    scenes = filmed(walk((-6, 10), (0, 10), 5.0, (0, 5.5), (0, 10), (6, 10)), walk((6, 12), (-6, 12), start=3))
    await send(app, camera_id, scenes)
    calm = await engine()
    for _ in range(len(scenes) // 15 + 1):
        await read_on(calm, 15)
        await calm.save()
    expected, visits = [told(event) for event in await rows(app)], len(await rows(app, ZoneVisit))
    assert {"intrusion", "crossing"} <= {item[1] for item in expected}
    assert not any(item[4] for item in expected)

    async with app.state.db.session() as session:
        for model in (BehaviorEvent, ZoneVisit, Clip):
            await session.execute(model.__table__.delete())
    await app.state.redis.delete(STATE_KEY)
    first = await engine()
    await read_on(first, cut - 7)
    await first.save()
    await read_on(first, 7)
    second = await engine()
    for _ in range(len(scenes) // 15 + 1):
        await read_on(second, 15)
        await second.save()
    assert [told(event) for event in await rows(app)] == expected
    assert len(await rows(app, ZoneVisit)) == visits
    assert len({event.clip_id for event in await rows(app)}) == len(await rows(app, Clip))


async def test_nothing_is_lost_while_the_database_is_down(app, admin, engine, monkeypatch):
    camera_id = await add_camera(admin)
    await draw(admin, camera_id, GARDEN)
    worker = await engine()
    await send(app, camera_id, filmed(VISITOR))
    real = worker.db.session

    def broken():
        raise ConnectionError("banco fora do ar")

    await read_on(worker, 24)
    monkeypatch.setattr(worker.db, "session", broken)
    for _ in range(4):
        await read_on(worker, 15)
        with pytest.raises(ConnectionError):
            await worker.save()
    # Sem gravar, também não avança o ponto de onde continuaria.
    assert not await app.state.redis.exists(STATE_KEY)
    monkeypatch.setattr(worker.db, "session", real)
    await read_on(worker)
    await worker.save()
    (event,) = await rows(app)
    assert (event.rule, event.stage, event.active) == ("intrusion", "confirmed", False)
    assert await app.state.redis.hget(STATE_KEY, "position") == worker.positions[STREAM]


async def test_what_was_open_is_closed_or_continues(app, admin, engine):
    camera_id = await add_camera(admin)
    await draw(admin, camera_id, GARDEN)
    await send(app, camera_id, filmed(VISITOR))
    first = await engine()
    await read_on(first, 60)
    await first.save()
    assert [event.active for event in await rows(app)] == [True]
    # De volta com a memória, sabe que a pessoa continua lá.
    second = await engine()
    await second.save()
    assert [event.active for event in await rows(app)] == [True]
    assert [visit.active for visit in await rows(app, ZoneVisit)] == [True]
    # Sem memória nenhuma, não finge saber.
    await app.state.redis.delete(STATE_KEY, STREAM)
    third = await engine()
    await third.save()
    assert [event.active for event in await rows(app)] == [False]
    assert [visit.active for visit in await rows(app, ZoneVisit)] == [False]


async def test_a_memory_from_another_version_is_discarded(app, admin, engine, caplog):
    """Depois de uma atualização, quem está em cena é visto de novo, mas o acontecimento não se repete."""
    camera_id = await add_camera(admin)
    await draw(admin, camera_id, GARDEN)
    await send(app, camera_id, filmed(VISITOR))
    first = await engine()
    await read_on(first, 60)
    await first.save()
    positions = first.positions
    await app.state.redis.hset(STATE_KEY, str(camera_id), '{"subjects": {"x": {"de": "outra versão"}}}')
    second = await engine()
    assert second.positions == positions
    assert "foi descartada" in caplog.text
    await read_on(second)
    await second.save()
    (event,) = await rows(app)
    assert (event.rule, event.active) == ("intrusion", False)
    assert len(await rows(app, Clip)) == 1
    await app.state.redis.hset(STATE_KEY, "version", "antiga")
    third = await engine()
    assert third.positions == second.positions
    assert not third.scenes[str(camera_id)].memory.heard


async def test_cameras_and_zones_may_disappear_at_any_time(app, admin, engine):
    gate, yard = await add_camera(admin), await add_camera(admin, "Quintal")
    zone_id = await draw(admin, gate, GARDEN)
    await draw(admin, yard, GARDEN)
    worker, scenes = await engine(), filmed(VISITOR)
    for camera_id in (gate, yard):
        await send(app, camera_id, scenes[:60])
    await read_on(worker)
    await worker.save()
    assert [event.active for event in await rows(app)] == [True, True]
    assert (await admin.delete(f"{API}/zones/{zone_id}")).status_code == 204
    assert (await admin.delete(f"{API}/cameras/{yard}")).status_code == 204
    # A notícia da exclusão pode chegar depois de mais algumas posições.
    for camera_id in (gate, yard):
        await send(app, camera_id, scenes[60:])
    await read_on(worker, 10)
    await worker.save()
    await worker.load()
    await read_on(worker)
    await worker.save()
    found = {event.camera_name: event for event in await rows(app)}
    assert {name: event.active for name, event in found.items()} == {"Portão": False, "Quintal": False}
    assert (found["Portão"].zone_id, found["Portão"].zone_name) == (None, "Jardim")
    assert found["Quintal"].camera_id is None
    assert not await rows(app, ZoneVisit)
    worker._snapshot_at = float("-inf")
    await worker.save()
    assert set(await app.state.redis.hkeys(STATE_KEY)) == {"position", "around", "version", "journeys", str(gate)}


async def test_a_zone_drawn_now_is_watched_without_a_restart(app, admin, engine):
    camera_id = await add_camera(admin)
    worker = await engine()
    running = asyncio.create_task(worker.run())
    try:
        await asyncio.sleep(0.3)
        await draw(admin, camera_id, GARDEN)
        async with asyncio.timeout(5):
            while not worker.scenes[str(camera_id)].plan.zones:
                await asyncio.sleep(0.02)
        await send(app, camera_id, filmed(VISITOR))
        async with asyncio.timeout(5):
            while not [event for event in await rows(app) if not event.active]:
                await asyncio.sleep(0.05)
    finally:
        running.cancel()
        await asyncio.gather(running, return_exceptions=True)
    assert [event.rule for event in await rows(app)] == ["intrusion"]


async def test_a_broken_message_does_not_stop_the_others(app, admin, engine, caplog):
    camera_id = await add_camera(admin)
    await draw(admin, camera_id, GARDEN)
    worker = await engine()
    scenes = filmed(VISITOR)
    await send(app, camera_id, scenes[:50])
    for broken in ({"c": str(camera_id), "d": "{"}, {"c": str(camera_id), "d": '{"at": 1}'}, {"x": "y"}):
        await app.state.redis.xadd(STREAM, broken)
    await app.state.redis.xadd(STREAM, {"c": str(uuid7()), "d": "{}"})
    await send(app, camera_id, scenes[50:])
    await read_on(worker)
    await worker.save()
    assert [(event.rule, event.active) for event in await rows(app)] == [("intrusion", False)]
    assert caplog.text.count("não puderam ser analisadas") == 1


async def test_a_camera_that_goes_silent_leaves_nobody_behind(app, admin, engine):
    camera_id = await add_camera(admin)
    await draw(admin, camera_id, GARDEN)
    worker = await engine()
    await send(app, camera_id, filmed(VISITOR, ended=25)[:60])
    await read_on(worker)
    await worker.save()
    # Enquanto ainda lê o que ficou para trás, o atraso das mensagens não quer dizer nada.
    await worker.notice_silence()
    await worker.save()
    assert [event.active for event in await rows(app)] == [True]
    worker.up_to_date = True
    await worker.notice_silence()
    await worker.save()
    (event,) = await rows(app)
    assert not event.active
    assert event.ended_at < ago(seconds=20)


async def test_clothes_do_not_outlive_their_time(app, admin, engine):
    """Nem na memória do serviço, nem na cópia guardada no Redis, com a câmera vazia."""
    camera_id = await add_camera(admin)
    await admin.put(f"{API}/system/settings/behavior", json={"repeated_minutes": 2})
    await draw(admin, camera_id, square("watch", 0, 10), "Calçada")
    worker = await engine()
    dressed = walk((-6, 10), (6, 10), wears="vermelho e jeans")
    await send(app, camera_id, filmed(dressed, ended=90))
    await read_on(worker)
    worker.up_to_date = True
    await worker.save()

    async def remembered() -> str:
        worker._snapshot_at = float("-inf")
        await worker.save()
        return await app.state.redis.hget(STATE_KEY, str(camera_id))

    (passage,) = worker.scenes[str(camera_id)].memory.passages[str(worker.scenes[str(camera_id)].plan.zones[0].id)]
    assert passage.look in await remembered()
    await worker.forget()
    # Quem acabou de sair ainda pode voltar, e a passagem ainda está no prazo.
    assert passage.look in await remembered()
    for item in worker.scenes[str(camera_id)].memory.passages.values():
        item[0].left -= 60
    await worker.forget()
    assert passage.look not in await remembered()
    assert 7000 < await app.state.redis.ttl(STATE_KEY) <= 7200


@pytest.mark.parametrize(
    ("recording", "behavior", "level", "clips"),
    [
        ({}, {}, "suspect", 1),
        ({"mode": "events", "pre_seconds": 5, "post_seconds": 20}, {}, "suspect", 1),
        ({"mode": "off"}, {}, "suspect", 0),
        ({}, {"clip_level": "critical"}, "suspect", 0),
        ({}, {}, "info", 0),
    ],
)
async def test_video_follows_the_recording_settings(app, admin, engine, recording, behavior, level, clips):
    camera_id = await add_camera(admin, **recording)
    if behavior:
        assert (await admin.put(f"{API}/system/settings/behavior", json=behavior)).status_code == 200
    await draw(admin, camera_id, GARDEN, level=level)
    await send(app, camera_id, filmed(VISITOR))
    worker = await engine()
    await read_on(worker)
    await worker.save()
    (event,) = await rows(app)
    found = await rows(app, Clip)
    assert len(found) == clips
    assert (event.clip_id is not None) is bool(clips)
    if "pre_seconds" in recording:
        assert (found[0].ended_at - found[0].started_at).total_seconds() == 25


async def test_events_close_together_share_the_video(app, admin, engine):
    """Uma entrada atrás da outra fica em um vídeo só, com as margens inteiras em volta de cada uma."""
    camera_id = await add_camera(admin)
    await draw(admin, camera_id, GARDEN)
    people = [walk((-6, 9 + i), (0, 9 + i), 4.0, (6, 9 + i), start=i * 50) for i in range(4)]
    await send(app, camera_id, filmed(*people))
    worker = await engine()
    await read_on(worker)
    await worker.save()
    found = await rows(app)
    assert len(found) == 4
    first, second = sorted(await rows(app, Clip), key=lambda clip: clip.started_at)
    # Com a terceira, o primeiro vídeo passaria do tamanho máximo. Ela começa outro.
    assert [event.clip_id for event in found] == [first.id, first.id, second.id, second.id]
    for event in found:
        clip = first if event.clip_id == first.id else second
        assert clip.started_at <= event.occurred_at - timedelta(seconds=15)
        assert clip.ended_at >= event.occurred_at + timedelta(seconds=45)
    assert first.ended_at == found[1].occurred_at + timedelta(seconds=45)


async def test_a_shared_video_is_named_after_the_worst_and_is_not_changed_once_ready(app, admin, engine):
    camera_id = await add_camera(admin)
    await draw(admin, camera_id, GARDEN, level="attention")
    await draw(admin, camera_id, square("protected", 4, 10), "Cofre", level="critical")
    worker = await engine()
    await send(app, camera_id, filmed(walk((-6, 10), (1, 10), 4.0, (5, 10), 20.0)))
    await read_on(worker)
    await worker.save()
    garden, vault = await rows(app)
    (clip,) = await rows(app, Clip)
    assert (garden.clip_id, vault.clip_id) == (clip.id, clip.id)
    assert (clip.title, clip.occurred_at) == ("Entrada em área restrita: Cofre", vault.occurred_at)
    assert clip.details == {"rule": "intrusion", "event": str(vault.id), "level": "critical"}

    async with app.state.db.session() as session:
        await session.execute(update(Clip).values(status="ready"))
    late = walk((-6, 8), (1, 8), 2.0, (-6, 8), start=40)
    await send(app, camera_id, filmed(late))
    await read_on(worker)
    await worker.save()
    other = (await rows(app))[-1]
    assert other.clip_id not in (None, clip.id)
    assert (await rows(app, Clip))[0].ended_at == clip.ended_at


async def test_old_records_are_deleted_in_their_own_time(app, admin, engine):
    camera_id = await add_camera(admin)
    await draw(admin, camera_id, GARDEN)
    worker = await engine()
    await send(app, camera_id, filmed(VISITOR))
    await read_on(worker)
    await worker.save()
    assert await worker.store.expire(180, 30) == 0
    async with app.state.db.session() as session:
        for model, moments in ((BehaviorEvent, ("started_at", "ended_at")), (ZoneVisit, ("entered_at", "left_at"))):
            for row in await session.scalars(select(model)):
                for name in moments:
                    setattr(row, name, getattr(row, name) - timedelta(days=40))
    assert await worker.store.expire(180, 30) == 1
    assert (len(await rows(app)), len(await rows(app, ZoneVisit))) == (1, 0)
    assert await worker.store.expire(39, 30) == 1


async def test_memory_has_a_limit_when_the_database_never_returns(app, admin, engine, monkeypatch, caplog):
    monkeypatch.setattr("backend.behavior.store._MAX_PENDING", 3)
    camera_id = await add_camera(admin)
    await draw(admin, camera_id, GARDEN)
    worker = await engine()
    people = [walk((-6, 9 + i * 0.5), (0, 9 + i * 0.5), 4.0, (6, 9 + i * 0.5), start=i * 4) for i in range(4)]
    await send(app, camera_id, filmed(*people))
    await read_on(worker)
    # O histórico das zonas é o primeiro a ser sacrificado.
    assert (len(worker.store.events), len(worker.store.visits)) == (3, 0)
    assert caplog.text.count("parte do histórico está sendo perdida") == 1


async def test_usual_hours_come_from_the_days_the_system_was_watching(app, admin):
    quiet, busy = await add_camera(admin), await add_camera(admin, "Rua")
    local = datetime.now(ZoneInfo("America/Sao_Paulo"))
    midnight = local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)

    def seen(camera_id, day: int, hour: int, kind: str = "person") -> TrackHour:
        moment = midnight - timedelta(days=day) + timedelta(hours=hour)
        return TrackHour(camera_id=camera_id, kind=kind, hour=moment, passages=1, peak=1, seconds=5)

    async with app.state.db.session() as session:
        for day in range(1, 21):
            if day in (7, 8):
                continue  # o computador ficou desligado
            session.add(seen(busy, day, 9))
            if day <= 15:
                session.add(seen(quiet, day, 23, "person" if day in (2, 15) else "cat"))
        # Hoje ainda não acabou e não entra na conta.
        session.add(seen(quiet, 0, 0))
    async with app.state.db.session() as session:
        found = await hour_profiles(session, "America/Sao_Paulo")
    assert (found[str(busy)].days, found[str(busy)].active[9]) == (18, 18)
    assert (found[str(quiet)].days, found[str(quiet)].active[23]) == (13, 2)
    assert sum(found[str(quiet)].active) == 2
    assert HourProfile().rare(utcnow()) is None


async def test_the_store_keeps_the_most_important_news(app, admin, engine):
    """Novo e encerrado antes de ser gravado continua sendo novo: o aviso e o vídeo não se perdem."""
    camera_id = await add_camera(admin)
    await draw(admin, camera_id, GARDEN)
    await send(app, camera_id, filmed(VISITOR))
    worker = await engine()
    await read_on(worker)
    saved = [item async for item in worker.store.save() if isinstance(item, Saved)]
    assert [(item.news, item.event.active, item.clip is not None) for item in saved] == [("new", False, True)]
    # Lido de novo desde o começo, não é mais novidade.
    again = EventStore(app.state.db)
    worker.store, worker.positions[STREAM] = again, "0"
    worker.scenes.clear()
    await worker.load()
    await read_on(worker)
    saved = [item async for item in again.save() if isinstance(item, Saved)]
    assert [(item.news, item.clip) for item in saved] == [("stage", None)]
    assert len(await rows(app, Clip)) == 1


async def test_counting_zones_in_the_database(app, admin, engine):
    camera_id = await add_camera(admin)
    zone_id = await draw(admin, camera_id, WALL, "Muro", side="ab")
    await send(app, camera_id, filmed(walk((0, 10), (0, 5), (0, 10), (6, 10))))
    worker = await engine()
    await read_on(worker)
    await worker.save()
    visits = await rows(app, ZoneVisit)
    assert sorted(visit.side for visit in visits) == ["ab", "ba"]
    assert all(visit.entered_at == visit.left_at and str(visit.zone_id) == zone_id for visit in visits)
    # Só o lado que não é o permitido vira acontecimento.
    assert [(event.rule, event.details["side"]) for event in await rows(app)] == [("crossing", "ba")]
