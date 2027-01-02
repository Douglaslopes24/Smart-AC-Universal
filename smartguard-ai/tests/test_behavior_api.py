"""Acontecimentos no painel: lista, filtros, fotos, contagens e permissões."""

import asyncio
import uuid
from datetime import datetime, timedelta

import pytest

from backend.behavior import history
from backend.core.clock import utcnow
from backend.core.ids import uuid7
from backend.database.models import BehaviorEvent, Clip, ObjectTrack, ZoneVisit
from backend.recorder.files import AFTERWARDS, clip_folder
from backend.tracking.files import photo_path
from tests.test_recordings_api import add_camera, ago, iso

pytestmark = pytest.mark.integration
API = "/api/v1/behavior"
GARDEN = {"name": "Jardim", "kind": "protected", "points": [[0.2, 0.2], [0.8, 0.2], [0.8, 0.8]], "level": "suspect"}


def happened(camera_id: uuid.UUID | None, at: datetime, rule: str = "intrusion", **changes) -> BehaviorEvent:
    values = {
        "id": uuid7(), "camera_id": camera_id, "camera_name": "Portão", "zone_name": "Jardim",
        "zone_kind": "protected", "rule": rule, "stage": "confirmed", "level": "suspect", "notify": True,
        "kind": "person", "track_id": uuid7(), "started_at": at - timedelta(seconds=1), "occurred_at": at,
        "ended_at": at + timedelta(seconds=8), "active": False, "confirmed_at": at + timedelta(seconds=2),
        "box": [0.4, 0.2, 0.1, 0.4], "details": {"seconds": 9},
    }  # fmt: skip
    return BehaviorEvent(**{**values, **changes})


def passage(camera_id: uuid.UUID, at: datetime, **changes) -> ObjectTrack:
    values = {
        "id": uuid7(), "camera_id": camera_id, "number": 1, "kind": "person", "score": 0.9, "started_at": at,
        "ended_at": at + timedelta(seconds=20), "active": False, "still_ms": 0, "moved": 5.0, "distance": 6.0,
        "top_speed": 1.2, "heading": 90, "path": [], "photo": True, "engine": "native",
    }  # fmt: skip
    return ObjectTrack(**{**values, **changes})


async def store(app, *items) -> None:
    async with app.state.db.session() as session:
        session.add_all(items)


async def picture(settings, path, content: bytes) -> None:
    def write():
        (settings.data_dir / path).parent.mkdir(parents=True, exist_ok=True)
        (settings.data_dir / path).write_bytes(content)

    await asyncio.to_thread(write)


async def member(admin, new_browser, role: str):
    """Navegador de outra pessoa, já com a senha definitiva."""
    body = {"username": role, "full_name": role, "role": role, "password": "senha-provisoria-9"}
    assert (await admin.post("/api/v1/users", json=body)).status_code == 201
    browser = new_browser()
    await browser.login(role, body["password"])
    change = {"current_password": body["password"], "new_password": "outra-senha-boa-7"}
    assert (await browser.post("/api/v1/auth/password", json=change)).status_code in (200, 204)
    return browser


async def test_the_list_filters_and_pages(app, admin):
    gate, yard = await add_camera(admin), await add_camera(admin, "Quintal")
    zone_id = (await admin.post(f"/api/v1/cameras/{gate}/zones", json=GARDEN)).json()["id"]
    moment = ago(seconds=600)
    await store(
        app,
        happened(gate, moment, zone_id=uuid.UUID(zone_id)),
        happened(
            gate,
            moment,
            "pacing",
            level="attention",
            zone_name=None,
            details={"turns": 4, "limit": 4, "seconds": 20},
        ),
        happened(yard, ago(seconds=300), "vehicle", level="info", kind="car", active=True),
        happened(None, ago(days=40), camera_name="Câmera antiga", zone_name=None),
    )

    async def names(**filters) -> list[str]:
        response = await admin.get(f"{API}/events", params=filters)
        assert response.status_code == 200, response.text
        return [item["title"] for item in response.json()["items"]]

    everything = [
        "Aproximação de veículo: Jardim",
        "Vai e vem",
        "Entrada em área restrita: Jardim",
        "Entrada em área restrita",
    ]
    assert sorted(await names()) == sorted(everything)
    assert await names(level="suspect") == ["Entrada em área restrita: Jardim", "Entrada em área restrita"]
    assert await names(level="attention", camera_id=str(gate), rule="pacing") == ["Vai e vem"]
    assert await names(zone_id=zone_id) == ["Entrada em área restrita: Jardim"]
    assert await names(since=iso(ago(seconds=400))) == ["Aproximação de veículo: Jardim"]
    assert await names(until=iso(ago(days=1))) == ["Entrada em área restrita"]

    # Dois no mesmo instante não podem se perder na virada da página.
    found, cursor = [], None
    for _ in range(4):
        params = {"limit": 1, **({"cursor": cursor} if cursor else {})}
        page = (await admin.get(f"{API}/events", params=params)).json()
        found += [item["title"] for item in page["items"]]
        cursor = page["next"]
    assert sorted(found) == sorted(everything)
    assert cursor is None
    assert (await admin.get(f"{API}/events", params={"cursor": "x"})).status_code == 422


async def test_an_event_explains_itself(app, admin):
    gate = await add_camera(admin)
    event = happened(gate, ago(seconds=60), active=True)
    await store(app, event)
    found = (await admin.get(f"{API}/events/{event.id}")).json()
    assert found["text"] == "Uma pessoa entrou em “Jardim” e está lá há 9 s."
    assert (found["stage"], found["level"], found["box"]) == ("confirmed", "suspect", [0.4, 0.2, 0.1, 0.4])
    assert (await admin.get(f"{API}/events/{uuid7()}")).json()["error"][
        "message"
    ] == "Acontecimento não encontrado."
    rules = {rule["key"]: rule for rule in (await admin.get(f"{API}/rules")).json()}
    assert rules["pacing"]["by_camera"]
    assert not rules["intrusion"]["by_camera"]
    assert rules["repeated"]["label"] == "Passagens repetidas"
    assert (rules["climbing"]["points"], rules["climbing"]["theme"]) == (40, "people")
    assert (rules["co_sensor"]["points"], rules["co_sensor"]["theme"]) == (85, "fire")


async def test_photos_of_who_was_there_and_of_each_pass(app, admin, settings):
    gate = await add_camera(admin)
    now, first, second = (passage(gate, ago(seconds=seconds)) for seconds in (30, 300, 600))
    second.photo = False
    passes = [[str(second.id), 0], [str(first.id), 0], [str(uuid7()), 0]]
    event = happened(
        gate, ago(seconds=20), "repeated", track_id=now.id,
        details={
            "count": 4, "limit": 3, "seconds": 580, "interval": 190, "way": "same", "in_sight": False,
            "passes": passes,
        },
    )  # fmt: skip
    await store(app, now, first, second, event)
    for track, content in ((now, b"agora"), (first, b"antes")):
        await picture(settings, photo_path(track.id, gate, track.started_at), content)

    async def photo(**params) -> bytes | int:
        response = await admin.get(f"{API}/events/{event.id}/photo.jpg", params=params)
        return response.content if response.status_code == 200 else response.status_code

    assert await photo() == b"agora"
    assert await photo(**{"pass": 1}) == b"antes"
    assert [await photo(**{"pass": number}) for number in (0, 2, 3)] == [404, 404, 404]


async def test_the_moment_remains_after_the_passage_expires(app, admin, settings):
    """As passagens vencem em 30 dias e os vídeos em 90: a lista não pode ficar sem imagem antes do vídeo."""
    gate, at = await add_camera(admin), ago(days=40)
    clip = Clip(
        id=uuid7(), camera_id=gate, camera_name="Portão", kind="event", status="ready", occurred_at=at,
        started_at=at - timedelta(seconds=15), ended_at=at + timedelta(seconds=45), details={},
    )  # fmt: skip
    event = happened(gate, at, clip_id=clip.id)
    await store(app, clip)
    await store(app, event)
    assert (await admin.get(f"{API}/events/{event.id}/photo.jpg")).status_code == 404
    await picture(settings, clip_folder(clip.id, clip.created_at) / "thumb.jpg", b"cena")
    assert (await admin.get(f"{API}/events/{event.id}/photo.jpg")).content == b"cena"
    period = {"camera_id": str(gate), "from": iso(at - timedelta(hours=1)), "to": iso(at + timedelta(hours=1))}
    marks = (await admin.get(f"{API}/events/marks", params=period)).json()
    assert [mark["clip_id"] for mark in marks] == [str(clip.id)]


async def test_the_outline_only_goes_on_a_photo_of_that_very_moment(app, admin, new_browser, settings):
    """Acontecimentos próximos dividem um vídeo, e a foto dele é de um só. A primeira pode ter vindo atrasada."""
    gate, at = await add_camera(admin), ago(minutes=5)
    clip = Clip(
        id=uuid7(), camera_id=gate, camera_name="Portão", kind="event", status="waiting", occurred_at=at,
        started_at=at - timedelta(seconds=15), ended_at=at + timedelta(seconds=45), details={},
    )  # fmt: skip
    person = happened(gate, at + timedelta(milliseconds=200), clip_id=clip.id)
    later = happened(gate, at + timedelta(seconds=9), clip_id=clip.id)
    fire = happened(gate, at, "fire", track_id=None, kind="fire", clip_id=clip.id, box=[0.1, 0.5, 0.2, 0.2])
    alone = happened(gate, at)
    await store(app, clip)
    await store(app, person, later, fire, alone)
    viewer = await member(admin, new_browser, "viewer")

    async def outlines():
        answers = [await viewer.get(f"{API}/events/{event.id}/scene") for event in (person, later, fire, alone)]
        return [answer.json()["box"] for answer in answers]

    assert await outlines() == [person.box, None, fire.box, None]
    # Tirada ao vivo, segundos depois: a pessoa já andou, e o fogo continua no mesmo lugar.
    mark = clip_folder(clip.id, clip.created_at) / AFTERWARDS
    await picture(settings, mark, b"")
    assert await outlines() == [None, None, fire.box, None]
    await asyncio.to_thread((settings.data_dir / mark).unlink)
    assert await outlines() == [person.box, None, fire.box, None]
    assert (await viewer.get(f"{API}/events/{uuid7()}/scene")).status_code == 404


async def test_marks_and_counts(app, admin):
    gate, yard = await add_camera(admin), await add_camera(admin, "Quintal")
    await admin.put("/api/v1/system/settings/general", json={"site_name": "Casa", "timezone": "UTC"})
    midnight = utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    await store(
        app,
        happened(gate, midnight + timedelta(seconds=1)),
        happened(gate, midnight + timedelta(seconds=2), "pacing", level="attention", zone_name=None),
        happened(yard, midnight + timedelta(seconds=3), "vehicle", level="info"),
        happened(gate, midnight - timedelta(seconds=1)),
    )
    today = (await admin.get(f"{API}/today")).json()
    assert (today["total"], today["levels"]) == (3, {"info": 1, "attention": 1, "suspect": 1, "critical": 0})
    assert today["rules"] == {"intrusion": 1, "pacing": 1, "vehicle": 1}
    assert today["cameras"] == {str(gate): 2, str(yard): 1}
    period = {
        "camera_id": str(gate),
        "from": iso(midnight - timedelta(hours=1)),
        "to": iso(midnight + timedelta(hours=1)),
    }
    marks = (await admin.get(f"{API}/events/marks", params=period)).json()
    assert [(mark["title"], mark["level"], mark["clip_id"]) for mark in marks] == [
        ("Entrada em área restrita: Jardim", "suspect", None),
        ("Entrada em área restrita: Jardim", "suspect", None),
        ("Vai e vem", "attention", None),
    ]
    too_long = {**period, "from": iso(midnight - timedelta(days=30))}
    assert (await admin.get(f"{API}/events/marks", params=too_long)).status_code == 422


async def test_a_day_with_too_many_events_shows_the_newest(app, admin, monkeypatch):
    monkeypatch.setattr(history, "_MAX_MARKS", 2)
    gate = await add_camera(admin)
    start = utcnow() - timedelta(minutes=10)
    events = [happened(gate, start + timedelta(minutes=minute)) for minute in range(4)]
    await store(app, *events)
    period = {"camera_id": str(gate), "from": iso(start - timedelta(hours=1)), "to": iso(utcnow())}
    marks = (await admin.get(f"{API}/events/marks", params=period)).json()
    assert [mark["id"] for mark in marks] == [str(event.id) for event in events[2:]]


async def test_the_movement_of_each_zone_and_of_each_person(app, admin):
    gate = await add_camera(admin)
    garden = (await admin.post(f"/api/v1/cameras/{gate}/zones", json=GARDEN)).json()["id"]
    wall = {"name": "Muro", "kind": "line", "points": [[0.1, 0.5], [0.9, 0.5]]}
    wall = (await admin.post(f"/api/v1/cameras/{gate}/zones", json=wall)).json()["id"]
    begin = ago(seconds=3600)
    someone = passage(gate, begin)

    def visit(zone: str, after: float, seconds: float = 0, side: str | None = None, track=None) -> ZoneVisit:
        entered = begin + timedelta(seconds=after)
        return ZoneVisit(
            id=uuid7(), zone_id=uuid.UUID(zone), camera_id=gate, track_id=track or uuid7(), kind="person",
            entered_at=entered, left_at=entered + timedelta(seconds=seconds), active=False, side=side,
        )  # fmt: skip

    await store(
        app, someone, visit(wall, 1, side="ab", track=someone.id), visit(garden, 3, 10, track=someone.id),
        visit(wall, 15, side="ba", track=someone.id), visit(garden, 100, 30), visit(wall, 90, side="ab"),
        happened(gate, begin, track_id=someone.id), happened(gate, begin),
    )  # fmt: skip
    period = {"from": iso(begin), "to": iso(utcnow())}
    totals = {item["zone_id"]: item for item in (await admin.get(f"{API}/zones", params=period)).json()}
    assert (totals[garden]["visits"], totals[garden]["average"], totals[garden]["longest"]) == (2, 20, 30)
    assert (totals[wall]["visits"], totals[wall]["ab"], totals[wall]["ba"]) == (3, 2, 1)
    assert (await admin.get(f"{API}/zones", params={**period, "camera_id": str(uuid7())})).json() == []
    found = (await admin.get(f"/api/v1/tracks/{someone.id}")).json()
    assert [(item["name"], item["side"]) for item in found["zones"]] == [
        ("Muro", "ab"),
        ("Jardim", None),
        ("Muro", "ba"),
    ]
    assert [item["rule"] for item in found["events"]] == ["intrusion"]


async def test_each_role_sees_only_what_it_may(app, admin, new_browser):
    gate = await add_camera(admin)
    event = happened(gate, ago(seconds=60))
    await store(app, event)
    period = {"from": iso(ago(days=1)), "to": iso(utcnow())}
    viewer = await member(admin, new_browser, "viewer")
    assert (await viewer.get(f"{API}/events")).status_code == 200
    assert (await viewer.get(f"{API}/events/{event.id}")).status_code == 200
    assert (await viewer.get(f"{API}/zones", params=period)).status_code == 403
    operator = await member(admin, new_browser, "operator")
    assert (await operator.get(f"{API}/zones", params=period)).status_code == 200
    for path in ("rules", "events", "today", f"events/{event.id}", f"events/{event.id}/photo.jpg"):
        assert (await new_browser().get(f"{API}/{path}")).status_code == 401, path


async def test_settings_of_the_system_and_of_each_camera(app, admin):
    gate = await add_camera(admin)
    defaults = (await admin.get("/api/v1/system/settings/behavior")).json()
    assert (defaults["standing_seconds"], defaults["repeated_minutes"], defaults["clip_level"]) == (
        120,
        30,
        "attention",
    )
    wrong = await admin.put("/api/v1/system/settings/behavior", json={**defaults, "repeated_minutes": 999})
    assert "repeated_minutes" in wrong.json()["error"]["fields"]
    path = f"/api/v1/cameras/{gate}/options/behavior"
    change = {"off": ["unusual", "standing"], "schedules": [{"start": "22:00", "end": "06:00"}], "level": "suspect"}
    assert (await admin.put(path, json=change)).status_code == 200
    found = (await admin.get(path)).json()
    assert (found["off"], found["level"], found["standing_seconds"]) == (["standing", "unusual"], "suspect", None)
    assert found["schedules"] == [{"days": [0, 1, 2, 3, 4, 5, 6], "start": "22:00", "end": "06:00"}]
    wrong = await admin.put(path, json={"off": ["intrusion"]})
    assert "desconhecido" in wrong.json()["error"]["fields"]["off"]
    log = (await admin.get("/api/v1/system/audit")).json()["items"]
    assert "camera.behavior_updated" in {item["action"] for item in log}
