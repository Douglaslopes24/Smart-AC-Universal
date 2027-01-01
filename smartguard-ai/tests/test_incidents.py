"""Incidentes com banco de verdade: o que se junta, o que se separa, a nota, a revisão e os prazos."""

import asyncio
import json
import time
import uuid
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select, update

from backend.behavior.worker import STATE_KEY
from backend.core.clock import utcnow
from backend.core.ids import uuid7
from backend.database.models import BehaviorEvent, Clip, Incident, RiskChange
from backend.risk_engine.incidents import Entry, IncidentBook, IncidentNews
from backend.risk_engine.policy import RiskPlan, RiskSettings
from tests.test_behavior_api import happened, member, store
from tests.test_engine import GARDEN, VISITOR, WALL, draw, engine, filmed, read_on, rows, send  # noqa: F401
from tests.test_engine_environment import feel, place, read_around, see, smoke_sensor
from tests.test_recordings_api import add_camera, ago, iso
from tests.walkers import square, walk

pytestmark = pytest.mark.integration
API = "/api/v1/incidents"
# Sem faixas de horário: a hora em que o teste roda não pode mudar a nota.
ANY_HOUR = {"periods": []}


@pytest.fixture
async def book(app, admin) -> IncidentBook:
    assert (await admin.put("/api/v1/system/settings/risk", json=ANY_HOUR)).status_code == 200
    return IncidentBook(RiskPlan(RiskSettings(**ANY_HOUR)))


async def follow(app, book: IncidentBook, *events: BehaviorEvent) -> list[IncidentNews]:
    """Grava os acontecimentos como o motor faria e os entrega ao livro de incidentes."""
    async with app.state.db.session() as session:
        session.add_all(events)
        await session.flush()
        return await book.follow(session, [Entry(event, created=True, changed=True) for event in events])


async def incidents(app) -> list[Incident]:
    async with app.state.db.session() as session:
        return [*await session.scalars(select(Incident).order_by(Incident.started_at, Incident.id))]


async def points(admin, incident_id) -> dict[str, int]:
    shown = (await admin.get(f"{API}/{incident_id}")).json()
    assert sum(reason["points"] for reason in shown["reasons"]) == shown["score"]
    return {reason["key"]: reason["points"] for reason in shown["reasons"]}


async def test_what_happens_in_one_place_at_one_time_is_one_incident(app, admin, book):
    gate = await add_camera(admin)
    start, who = ago(seconds=900), uuid7()
    first = happened(gate, start, track_id=who)
    (news,) = await follow(app, book, first)
    assert (news.news, news.incident.score, news.incident.level) == ("new", 50, "suspect")
    assert news.incident.title == "Entrada em área restrita: Jardim"
    # A mesma coisa de novo não soma. Algo diferente, sim.
    (news,) = await follow(app, book, happened(gate, start + timedelta(seconds=30), track_id=who))
    assert (news.news, news.incident.score) == ("update", 50)
    late = happened(gate, start + timedelta(seconds=90), "running", track_id=uuid7())
    (news,) = await follow(app, book, late)
    assert (news.news, news.incident.score) == ("score", 70)
    (incident,) = await incidents(app)
    assert (incident.events, incident.open, incident.lead_id) == (3, True, first.id)
    assert (incident.started_at, incident.ended_at) == (first.started_at, late.ended_at)
    assert await points(admin, incident.id) == {"intrusion": 35, "level": 15, "running": 20}
    history = (await admin.get(f"{API}/{incident.id}")).json()["history"]
    assert [(item["score"], item["text"]) for item in history] == [
        (50, "Entrada em área restrita"),
        (70, "Corrida em área restrita"),
    ]


async def test_time_place_and_subject_tell_incidents_apart(app, admin, book):
    gate, yard = await add_camera(admin), await add_camera(admin, "Quintal")
    start = ago(seconds=3000)
    await follow(app, book, happened(gate, start))
    # Passado o intervalo sem nada novo, é outra história.
    await follow(app, book, happened(gate, start + timedelta(minutes=6)))
    # Ao mesmo tempo, mas em uma câmera que não tem nada a ver.
    await follow(app, book, happened(yard, start + timedelta(minutes=6)))
    # Água no mesmo lugar e na mesma hora também é outra história.
    wet = {"zone_kind": None, "zone_name": None, "track_id": None, "kind": "water", "stage": "suspicion"}
    await follow(app, book, happened(gate, start + timedelta(minutes=6), "water", level="attention", **wet))
    found = await incidents(app)
    assert sorted((item.theme, item.events) for item in found) == [("people", 1)] * 3 + [("water", 1)]


async def test_a_late_event_finds_its_incident_even_after_it_was_closed(app, admin, book):
    gate, start = await add_camera(admin), ago(seconds=3000)
    await follow(app, book, happened(gate, start))
    async with app.state.db.session() as session:
        (news,) = await book.close(session, utcnow())
    assert (news.news, news.incident.open) == ("end", False)
    (news,) = await follow(app, book, happened(gate, start + timedelta(minutes=2), "running"))
    assert (news.news, news.incident.open, news.incident.events) == ("score", True, 2)


async def test_cameras_of_the_same_place_share_only_what_nobody_should_be_doing(app, admin, book):
    gate, yard, street = [await add_camera(admin, name) for name in ("Portão", "Quintal", "Rua")]
    home = uuid.UUID(await place(admin, "Casa", gate, yard, street))
    start, here = ago(seconds=900), {"environment_id": home, "environment_name": "Casa"}
    await follow(app, book, happened(gate, start, **here))
    again = happened(yard, start + timedelta(seconds=40), "running", camera_name="Quintal", **here)
    (news,) = await follow(app, book, again)
    assert news.incident.events == 2
    assert [source["name"] for source in news.incident.sources] == ["Portão", "Quintal"]
    assert await points(admin, news.incident.id) == {"intrusion": 35, "level": 15, "running": 20, "cameras": 10}
    # Alguém parado na calçada, na mesma hora, não tem por que ser a mesma história.
    calm = {"zone_kind": "watch", "zone_name": "Calçada", "level": "attention", **here}
    (news,) = await follow(app, book, happened(street, start + timedelta(seconds=50), "dwell", **calm))
    assert news.news == "new"


async def test_the_same_person_is_followed_to_an_open_place_in_another_camera(app, admin, book):
    gate, street = await add_camera(admin), await add_camera(admin, "Rua")
    start, who = ago(seconds=900), uuid7()
    await follow(app, book, happened(gate, start, track_id=who, person_id=who))
    open_place = {"zone_kind": "watch", "zone_name": "Calçada", "level": "attention", "camera_name": "Rua"}
    stranger = happened(street, start + timedelta(seconds=30), "dwell", **open_place)
    same = happened(street, start + timedelta(seconds=60), "dwell", person_id=who, **open_place)
    assert [item.news for item in await follow(app, book, stranger)] == ["new"]
    (news,) = await follow(app, book, same)
    assert (news.news, news.incident.events, news.incident.score) == ("score", 2, 75)
    assert news.incident.title == "Possível tentativa de invasão"


async def test_a_busy_place_starts_over_after_an_hour_but_a_person_does_not(app, admin, book):
    shop, start = await add_camera(admin), ago(seconds=3 * 3600)
    calm = {"zone_kind": "watch", "level": "attention"}
    clerk = uuid7()
    for minute in range(0, 75, 4):
        await follow(app, book, happened(shop, start + timedelta(minutes=minute), "dwell", **calm))
    first, second = await incidents(app)
    assert (first.events, second.events) == (15, 4)
    await follow(app, book, happened(shop, start + timedelta(minutes=76), "standing", track_id=clerk, **calm))
    for minute in range(80, 160, 4):
        moment = start + timedelta(minutes=minute)
        await follow(app, book, happened(shop, moment, "standing", track_id=clerk, **calm))
    assert len(await incidents(app)) == 2


async def test_an_event_without_points_opens_nothing_but_is_part_of_the_story(app, admin):
    book = IncidentBook(RiskPlan(RiskSettings(weights={"vehicle": 0}, **ANY_HOUR)))
    gate, start = await add_camera(admin), ago(seconds=900)
    car = {"kind": "car", "zone_kind": "access", "level": "info", "stage": "detection"}
    assert await follow(app, book, happened(gate, start, "vehicle", **car)) == []
    await follow(app, book, happened(gate, start + timedelta(seconds=20)))
    (news,) = await follow(app, book, happened(gate, start + timedelta(seconds=40), "vehicle", **car))
    assert (news.news, news.incident.score, news.incident.events) == ("update", 50, 2)


async def test_camera_and_sensor_of_the_same_place_tell_one_story(app, admin, engine):  # noqa: F811
    await admin.put("/api/v1/system/settings/risk", json=ANY_HOUR)
    camera_id = await add_camera(admin, "Cozinha")
    here = await place(admin, "Cozinha", camera_id)
    sensor_id = await smoke_sensor(admin, environment_id=here)
    worker = await engine()
    at = await see(app, camera_id, time.time() - 200, 30, hazard="smoke")
    await read_around(worker)
    (incident,) = await incidents(app)
    assert (incident.theme, incident.score, incident.title) == ("fire", 50, "Possível fumaça")
    await feel(app, sensor_id, at + 100)
    await read_around(worker)
    (incident,) = await incidents(app)
    assert (incident.events, incident.score, incident.level, incident.stage) == (2, 100, "critical", "confirmed")
    assert incident.title == "Sensor de fumaça acionado"
    assert {source["kind"] for source in incident.sources} == {"camera", "sensor"}


async def test_the_engine_tells_the_story_as_it_happens(app, admin, engine):  # noqa: F811
    await admin.put("/api/v1/system/settings/risk", json=ANY_HOUR)
    camera_id = await add_camera(admin)
    await draw(admin, camera_id, GARDEN)
    worker, heard = await engine(), []

    async def listen():
        async for raw in app.state.bus.listen():
            message = json.loads(raw)
            if message["type"] == "incident.updated":
                heard.append(message["data"])

    listening = asyncio.create_task(listen())
    await asyncio.sleep(0.1)
    await send(app, camera_id, filmed(VISITOR, ended=400))
    for count in (24, 20, None):
        await read_on(worker, count)
        await worker.save()
    worker.up_to_date = True
    worker._closed_at = float("-inf")
    await worker.save()
    await asyncio.sleep(0.2)
    listening.cancel()
    # A confirmação muda os pontos, mas não a nota: o nível da zona já era o mínimo.
    assert [item["news"] for item in heard] == ["new", "score", "end"]
    assert [item["incident"]["score"] for item in heard] == [50, 50, 50]
    assert [item["incident"]["stage"] for item in heard] == ["detection", "confirmed", "confirmed"]
    last = heard[-1]["incident"]
    assert (last["open"], last["lead"]["rule"], last["events"]) == (False, "intrusion", 1)
    assert {reason["text"] for reason in last["reasons"]} == {
        "Entrada em área restrita em “Jardim”",
        "Completa o mínimo do nível Suspeito, escolhido para “Jardim”",
    }
    (event,) = await rows(app)
    assert str(event.incident_id) == last["id"]
    assert (await admin.get(f"/api/v1/behavior/events/{event.id}")).json()["incident_id"] == last["id"]


@pytest.mark.parametrize("cut", [30, 55, 90])
async def test_a_crash_does_not_add_the_same_points_twice(app, admin, engine, cut):  # noqa: F811
    await admin.put("/api/v1/system/settings/risk", json=ANY_HOUR)
    camera_id = await add_camera(admin)
    await draw(admin, camera_id, GARDEN)
    await draw(admin, camera_id, WALL, "Muro")
    scenes = filmed(walk((-6, 10), (0, 10), 5.0, (0, 5.5), (0, 10), (6, 10)), walk((6, 12), (-6, 12), start=3))
    await send(app, camera_id, scenes)

    def story(incident: Incident) -> tuple:
        lines = [(reason["key"], reason["points"]) for reason in incident.reasons]
        return incident.score, incident.title, incident.events, incident.started_at, incident.ended_at, lines

    async def history() -> list[int]:
        async with app.state.db.session() as session:
            return [*await session.scalars(select(RiskChange.score).order_by(RiskChange.at, RiskChange.id))]

    calm = await engine()
    for _ in range(len(scenes) // 15 + 1):
        await read_on(calm, 15)
        await calm.save()
    expected, before = [story(item) for item in await incidents(app)], await history()
    assert len(expected) == 1
    assert expected[0][0] >= 75
    async with app.state.db.session() as session:
        for model in (Incident, BehaviorEvent):
            await session.execute(model.__table__.delete())
    await app.state.redis.delete(STATE_KEY)
    first = await engine()
    await read_on(first, cut - 7)
    await first.save()
    first._snapshot_at = time.monotonic()
    await read_on(first, 7)
    # Morre depois de gravar no banco e antes de guardar o ponto de onde continuar.
    await first.save()
    second = await engine()
    for _ in range(len(scenes) // 15 + 1):
        await read_on(second, 15)
        await second.save()
    assert [story(item) for item in await incidents(app)] == expected
    assert (await history())[-1] == before[-1]
    assert sorted(set(await history())) == sorted(set(before))


async def test_walking_alone_from_camera_to_camera_is_one_incident(app, admin, engine):  # noqa: F811
    """Do portão ao quintal e de volta, sozinho: o motor liga as passagens sem ver rosto nem roupa."""
    await admin.put("/api/v1/system/settings/risk", json=ANY_HOUR)
    cameras = [await add_camera(admin, name) for name in ("Portão", "Garagem", "Quintal")]
    for camera_id in cameras:
        await draw(admin, camera_id, GARDEN)
    worker = await engine()
    # Cada passagem dura uns 15 segundos, com 10 entre uma câmera e a seguinte.
    for number, camera_id in enumerate([*cameras, cameras[0]]):
        await send(app, camera_id, filmed(VISITOR, ended=300 - number * 30, tail=4))
        await read_on(worker)
        await worker.save()
    found = await rows(app)
    assert [event.rule for event in found].count("intrusion") == 4
    (touring,) = [event for event in found if event.rule == "touring"]
    assert touring.camera_id == cameras[0]
    assert touring.details["cameras"] == ["Portão", "Garagem", "Quintal"]
    assert len({event.person_id for event in found}) == 1
    (incident,) = await incidents(app)
    assert (incident.events, incident.level, incident.title) == (5, "critical", "Possível tentativa de invasão")
    assert await points(admin, incident.id) == {"intrusion": 35, "level": 15, "touring": 20, "cameras": 10}
    shown = (await admin.get(f"{API}/{incident.id}")).json()
    text = next(event["text"] for event in shown["timeline"] if event["rule"] == "touring")
    assert text.startswith("Uma pessoa andou por 3 câmeras em ")


async def test_the_list_filters_and_pages(app, admin, book):
    gate, yard = await add_camera(admin), await add_camera(admin, "Quintal")
    start = ago(seconds=7200)
    await follow(app, book, happened(gate, start))
    await follow(
        app, book, happened(yard, start + timedelta(minutes=10), "pacing", level="info", zone_kind="watch")
    )
    await follow(app, book, happened(gate, start + timedelta(minutes=20), "fire", kind="fire", track_id=None))

    async def listed(**params) -> list[str]:
        answer = await admin.get(API, params=params)
        assert answer.status_code == 200, answer.text
        return [item["lead"]["rule"] for item in answer.json()["items"]]

    assert await listed() == ["fire", "pacing", "intrusion"]
    assert await listed(camera_id=str(gate)) == ["fire", "intrusion"]
    assert await listed(theme="people") == ["pacing", "intrusion"]
    assert await listed(level="suspect") == ["fire", "intrusion"]
    assert await listed(rule="pacing") == ["pacing"]
    assert await listed(review="confirmed") == []
    assert await listed(open=True) == ["fire", "pacing", "intrusion"]
    assert await listed(since=iso(start + timedelta(minutes=5)), until=iso(start + timedelta(minutes=15))) == [
        "pacing"
    ]
    page = (await admin.get(API, params={"limit": 2})).json()
    rest = (await admin.get(API, params={"limit": 2, "cursor": page["next"]})).json()
    assert [item["lead"]["rule"] for item in (*page["items"], *rest["items"])] == ["fire", "pacing", "intrusion"]
    assert rest["next"] is None
    assert (await admin.get(API, params={"cursor": "nada"})).status_code == 422
    assert (await admin.get(f"{API}/{uuid7()}")).status_code == 404


async def test_the_risk_of_the_moment(app, admin, book):
    calm = (await admin.get(f"{API}/now")).json()
    assert calm == {
        "score": 0, "level": "info", "incident_id": None, "open": 0, "critical_today": 0, "pending": 0,
    }  # fmt: skip
    gate, yard = await add_camera(admin), await add_camera(admin, "Quintal")
    (worst,) = await follow(app, book, happened(gate, utcnow(), level="critical"))
    await follow(app, book, happened(yard, utcnow(), "pacing", level="info", zone_kind="watch"))
    now = (await admin.get(f"{API}/now")).json()
    assert now == {
        "score": 75, "level": "critical", "incident_id": str(worst.incident.id), "open": 2, "critical_today": 1,
        "pending": 1,
    }  # fmt: skip
    answer = await admin.put(f"{API}/{worst.incident.id}/review", json={"review": "mistaken"})
    assert answer.status_code == 200
    now = (await admin.get(f"{API}/now")).json()
    assert (now["score"], now["open"], now["critical_today"], now["pending"]) == (15, 1, 0, 0)


async def video(app, camera_id, moment: datetime, **changes) -> Clip:
    values = {
        "id": uuid7(), "camera_id": camera_id, "camera_name": "Portão", "kind": "event", "status": "ready",
        "occurred_at": moment, "started_at": moment, "ended_at": moment + timedelta(minutes=1),
        "expires_at": utcnow() + timedelta(days=90),
    }  # fmt: skip
    clip = Clip(**{**values, **changes})
    await store(app, clip)
    return clip


async def days_left(app) -> dict[uuid.UUID, int | None]:
    async with app.state.db.session() as session:
        found = [*await session.scalars(select(Clip))]
    return {
        clip.id: round((clip.expires_at - utcnow()).total_seconds() / 86_400) for clip in found if clip.expires_at
    }


async def test_serious_incidents_keep_their_videos_longer(app, admin, book):
    gate, start = await add_camera(admin), ago(seconds=900)
    first, second = await video(app, gate, start), await video(app, gate, start + timedelta(seconds=60))
    await follow(app, book, happened(gate, start, clip_id=first.id))
    assert await days_left(app) == {first.id: 90, second.id: 90}
    again = happened(gate, start + timedelta(seconds=60), "running", level="critical", clip_id=second.id)
    (news,) = await follow(app, book, again)
    assert news.incident.level == "critical"
    assert await days_left(app) == {first.id: 365, second.id: 365}
    # Alguém olhou e não era nada: voltam ao prazo de qualquer vídeo.
    path = f"{API}/{news.incident.id}/review"
    answer = await admin.put(path, json={"review": "harmless", "note": "  Era o jardineiro.  "})
    shown = answer.json()
    assert (shown["review"], shown["note"], shown["keep_until"]) == ("harmless", "Era o jardineiro.", None)
    assert shown["reviewer"]
    assert await days_left(app) == {first.id: 90, second.id: 90}
    # Mudou de ideia.
    await admin.put(path, json={"review": "pending"})
    assert await days_left(app) == {first.id: 365, second.id: 365}


async def test_a_video_shared_with_another_serious_incident_stays(app, admin, book):
    gate, start = await add_camera(admin), ago(seconds=900)
    shared = await video(app, gate, start)
    (one,) = await follow(app, book, happened(gate, start, level="critical", clip_id=shared.id))
    fire = {"kind": "fire", "track_id": None, "zone_kind": None}
    await follow(app, book, happened(gate, start, "fire", clip_id=shared.id, **fire))
    await admin.put(f"{API}/{one.incident.id}/review", json={"review": "mistaken"})
    assert await days_left(app) == {shared.id: 365}


async def test_confirming_keeps_even_a_minor_incident_and_protection_is_respected(app, admin, book):
    gate, start = await add_camera(admin), ago(seconds=900)
    kept = await video(app, gate, start, protected=True, expires_at=None)
    usual = await video(app, gate, start)
    minor = {"level": "attention", "zone_kind": "watch"}
    (news,) = await follow(
        app, book, happened(gate, start, "dwell", clip_id=usual.id, **minor),
        happened(gate, start, "pacing", clip_id=kept.id, **minor),
    )  # fmt: skip
    await admin.put(f"{API}/{news.incident.id}/review", json={"review": "confirmed"})
    assert await days_left(app) == {usual.id: 365}
    async with app.state.db.session() as session:
        assert (await session.get(Clip, kept.id)).protected


async def test_a_dismissed_incident_comes_back_if_it_gets_worse(app, admin, book):
    gate, start, who = await add_camera(admin), ago(seconds=900), uuid7()
    calm = {"zone_kind": "watch", "level": "attention", "track_id": who}
    (news,) = await follow(app, book, happened(gate, start, "dwell", **calm))
    await admin.put(f"{API}/{news.incident.id}/review", json={"review": "harmless", "note": "Entregador"})
    # A mesma pessoa, sem nada mais grave, continua sendo o que já foi explicado.
    (news,) = await follow(app, book, happened(gate, start + timedelta(seconds=30), "pacing", **calm))
    assert (news.incident.review, news.incident.events) == ("harmless", 2)
    # Outra pessoa no mesmo lugar é outra história.
    other = happened(gate, start + timedelta(seconds=40), "dwell", **{**calm, "track_id": uuid7()})
    assert [item.news for item in await follow(app, book, other)] == ["new"]
    # Se ela passar de onde não podia, alguém precisa olhar de novo.
    (news,) = await follow(app, book, happened(gate, start + timedelta(seconds=60), track_id=who))
    assert (news.incident.review, news.incident.level, news.incident.note) == ("pending", "critical", "Entregador")


async def test_who_can_see_and_who_can_review(app, admin, new_browser, book):
    gate = await add_camera(admin)
    (news,) = await follow(app, book, happened(gate, ago(seconds=60)))
    viewer, operator = await member(admin, new_browser, "viewer"), await member(admin, new_browser, "operator")
    path = f"{API}/{news.incident.id}"
    assert (await viewer.get(path)).status_code == 200
    assert (await viewer.put(f"{path}/review", json={"review": "confirmed"})).status_code == 403
    answer = await operator.put(f"{path}/review", json={"review": "confirmed", "note": "Chamei a polícia."})
    assert (answer.json()["review"], answer.json()["reviewer"]) == ("confirmed", "operator")
    assert (await operator.put(f"{path}/review", json={"review": "talvez"})).status_code == 422
    assert (
        await operator.put(f"{path}/review", json={"review": "confirmed", "note": "a" * 1001})
    ).status_code == 422
    assert (await operator.put(f"{API}/{uuid7()}/review", json={"review": "confirmed"})).status_code == 404
    assert (await new_browser().get(path)).status_code == 401
    log = (await admin.get("/api/v1/system/audit")).json()["items"]
    (entry,) = [item for item in log if item["action"] == "incident.reviewed"]
    assert entry["details"]["review"] == "confirmed"
    assert "polícia" not in json.dumps(entry, ensure_ascii=False)


async def test_old_incidents_go_with_their_events_unless_kept(app, admin, book, engine):  # noqa: F811
    gate, start = await add_camera(admin), ago(seconds=900)
    await follow(app, book, happened(gate, start, "dwell", level="attention", zone_kind="watch"))
    await follow(app, book, happened(gate, start + timedelta(minutes=10), level="critical"))
    async with app.state.db.session() as session:
        for model in (Incident, BehaviorEvent):
            await session.execute(
                update(model).values(
                    started_at=model.started_at - timedelta(days=200), ended_at=model.ended_at - timedelta(days=200)
                )
            )
    worker = await engine()
    assert await worker.store.expire(180, 30) == 2
    (kept,), (event,) = await incidents(app), await rows(app)
    assert (kept.level, event.incident_id) == ("critical", kept.id)
    async with app.state.db.session() as session:
        await session.execute(update(Incident).values(keep_until=utcnow() - timedelta(days=1)))
    assert await worker.store.expire(180, 30) == 2
    async with app.state.db.session() as session:
        assert [*await session.scalars(select(RiskChange))] == []


async def test_settings_change_what_comes_next(app, admin, engine):  # noqa: F811
    camera_id = await add_camera(admin)
    await draw(admin, camera_id, GARDEN, level="info")
    weights = {"weights": {"intrusion": 60, "dwell": 15}, **ANY_HOUR}
    saved = (await admin.put("/api/v1/system/settings/risk", json=weights)).json()
    # O que não mudou não é guardado: se o padrão mudar um dia, acompanha.
    assert saved["weights"] == {"intrusion": 60}
    path = f"/api/v1/cameras/{camera_id}/options/risk"
    assert (await admin.put(path, json={"points": 20})).status_code == 200
    assert (await admin.put(path, json={"points": 51})).status_code == 422
    worker = await engine()
    await send(app, camera_id, filmed(VISITOR))
    await read_on(worker)
    await worker.save()
    (incident,) = await incidents(app)
    assert incident.score == 80
    assert await points(admin, incident.id) == {"intrusion": 60, "camera": 20}
    for wrong in (
        {"weights": {"intrusion": 101}}, {"gap_minutes": 0}, {"keep_days": 5},
        {"periods": [{"name": "Noite", "start": "22:00", "end": "23:00", "points": 51}]},
        {"periods": [{"name": "", "start": "22:00", "end": "23:00", "points": 10}]},
    ):  # fmt: skip
        assert (await admin.put("/api/v1/system/settings/risk", json=wrong)).status_code == 422, wrong


async def test_reviewing_never_waits_forever_for_the_engine(app, admin, book):
    """O motor grava acontecimentos do mesmo incidente enquanto alguém o revisa, muitas vezes seguidas."""
    gate, start, who = await add_camera(admin), ago(seconds=900), uuid7()
    clips = [await video(app, gate, start + timedelta(seconds=number)) for number in range(4)]
    first = happened(gate, start, level="critical", track_id=who, clip_id=clips[0].id)
    (news,) = await follow(app, book, first)

    async def keep_happening():
        for number in range(24):
            moment = start + timedelta(seconds=number)
            await follow(app, book, happened(gate, moment, "running", track_id=who, clip_id=clips[number % 4].id))

    async def keep_reviewing():
        for number in range(24):
            review = ("harmless", "pending", "confirmed")[number % 3]
            answer = await admin.put(f"{API}/{news.incident.id}/review", json={"review": review})
            assert answer.status_code == 200, answer.text

    async with asyncio.timeout(30):
        await asyncio.gather(keep_happening(), keep_reviewing())
    (incident,) = await incidents(app)
    assert (incident.events, incident.review) == (25, "confirmed")
    assert set((await days_left(app)).values()) == {365}


async def test_a_zone_nobody_should_enter_and_another_level(app, admin, engine):  # noqa: F811
    """A nota acompanha a câmera e a zona em que tudo aconteceu, e o nome é o do mais grave."""
    await admin.put("/api/v1/system/settings/risk", json=ANY_HOUR)
    camera_id = await add_camera(admin)
    await draw(admin, camera_id, square("watch", -3, 10), "Calçada", level="attention", max_seconds=5)
    await draw(admin, camera_id, GARDEN, level="critical")
    worker = await engine()
    await send(app, camera_id, filmed(walk((-9, 10), (-3, 10), 12.0, (0, 10), 5.0, (6, 10))))
    await read_on(worker)
    await worker.save()
    (incident,) = await incidents(app)
    assert incident.level == "critical"
    assert incident.score >= 75
    (lead,) = [event for event in await rows(app) if event.id == incident.lead_id]
    assert (lead.rule, lead.zone_name) == ("intrusion", "Jardim")
