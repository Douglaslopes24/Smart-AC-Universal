"""Padrões do local: horários, permanência, idas e vindas e o resumo de cada câmera."""

import uuid
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from backend.core.clock import utcnow
from backend.core.ids import uuid7
from backend.database.models import Camera, CameraStatusEvent, Incident, TrackHour
from tests.test_behavior_api import happened, member, passage, store
from tests.test_recordings_api import add_camera, ago, iso

pytestmark = pytest.mark.integration
API = "/api/v1/analysis"
HOME = ZoneInfo("America/Sao_Paulo")


def midnight(days_ago: int) -> datetime:
    """Meia-noite do local, tantos dias atrás."""
    today = utcnow().astimezone(HOME).date() - timedelta(days=days_ago)
    return datetime(today.year, today.month, today.day, tzinfo=HOME)


def hour(camera: uuid.UUID, day: datetime, clock: int, passages: int, kind: str = "person") -> TrackHour:
    at = day.replace(hour=clock).astimezone(UTC)
    return TrackHour(camera_id=camera, kind=kind, hour=at, passages=passages, peak=1, seconds=passages * 10)


async def test_the_busiest_hours_are_an_average_of_the_days_observed(app, admin):
    gate, yard = await add_camera(admin), await add_camera(admin, "Quintal")
    await store(
        app,
        hour(gate, midnight(7), 18, 4), hour(gate, midnight(14), 18, 2), hour(yard, midnight(14), 18, 3),
        hour(gate, midnight(7), 9, 1, "car"),
        # O dia de hoje ainda não terminou, e o de dois meses atrás não está no período.
        hour(gate, midnight(0), 0, 50), hour(gate, midnight(60), 18, 50),
    )  # fmt: skip
    found = (await admin.get(f"{API}/rhythm", params={"weeks": 4})).json()
    weekday = midnight(7).weekday()
    assert found["days"][weekday] == 2
    assert sum(found["days"]) == 2
    assert found["slots"] == [
        {"weekday": weekday, "hour": 9, "kind": "car", "passages": 1},
        {"weekday": weekday, "hour": 18, "kind": "person", "passages": 9},
    ]
    assert date.fromisoformat(found["last"]) == midnight(1).date()
    assert date.fromisoformat(found["first"]) == midnight(28).date()


async def test_days_before_a_camera_existed_do_not_lower_its_average(app, admin):
    gate, yard = await add_camera(admin), await add_camera(admin, "Quintal")
    await store(
        app, hour(gate, midnight(21), 18, 4), hour(gate, midnight(14), 18, 4), hour(gate, midnight(7), 18, 4),
        hour(yard, midnight(14), 18, 6),
    )  # fmt: skip
    found = (await admin.get(f"{API}/rhythm", params={"camera_id": yard})).json()
    # A câmera do quintal começou há duas semanas. Na última ela não viu ninguém, mas estava olhando.
    assert sum(found["days"]) == 2
    assert [slot["passages"] for slot in found["slots"]] == [6]
    nobody = (await admin.get(f"{API}/rhythm", params={"camera_id": await add_camera(admin, "Nova")})).json()
    assert nobody["days"] == [0] * 7
    assert nobody["slots"] == []


async def test_how_long_each_one_stays(app, admin):
    gate, yard = await add_camera(admin), await add_camera(admin, "Quintal")

    def stayed(camera: uuid.UUID, seconds: float, **changes):
        at = ago(seconds=3600)
        return passage(camera, at, ended_at=at + timedelta(seconds=seconds), **changes)

    await store(
        app, stayed(gate, 5), stayed(gate, 10), stayed(gate, 45), stayed(gate, 2400),
        stayed(yard, 100), stayed(gate, 3000, active=True), stayed(gate, 20, kind="car"),
        # Um carro estacionado não é uma passagem.
        stayed(gate, 3000, kind="car", moved=0.1),
    )  # fmt: skip
    window = {"from": iso(ago(seconds=7200)), "to": iso(utcnow())}
    found = (await admin.get(f"{API}/stays", params=window)).json()
    assert found["steps"] == [10, 30, 60, 180, 600, 1800]
    assert found["counts"] == [1, 1, 1, 1, 0, 0, 1]
    assert found["median"] == 45
    longest = [(row["camera_id"], row["ended_at"] > row["started_at"]) for row in found["longest"]]
    assert longest == [(str(camera), True) for camera in (gate, yard, gate, gate, gate)]
    one = (await admin.get(f"{API}/stays", params={**window, "camera_id": yard})).json()
    assert one["counts"] == [0, 0, 0, 1, 0, 0, 0]
    cars = (await admin.get(f"{API}/stays", params={**window, "group": "vehicle"})).json()
    assert cars["counts"] == [0, 1, 0, 0, 0, 0, 0]
    empty = (await admin.get(f"{API}/stays", params={**window, "group": "animal"})).json()
    assert empty == {"steps": found["steps"], "counts": [0] * 7, "median": 0, "longest": [], "kept_days": 30}


async def test_who_came_back_to_the_same_place(app, admin):
    gate = await add_camera(admin)
    await admin.put("/api/v1/system/settings/general", json={"site_name": "Casa", "timezone": "America/Sao_Paulo"})
    first, second = midnight(3) + timedelta(hours=10), midnight(2) + timedelta(hours=23)
    await store(
        app,
        happened(gate, first, "repeated", zone_name="Calçada", details={"count": 3, "interval": 100.0}),
        happened(gate, second, "repeated", zone_name="Calçada", details={"count": 7, "interval": 201.0}),
        happened(gate, second, "pacing", zone_name=None, details={"turns": 4}),
        happened(gate, second, "intrusion"),
    )  # fmt: skip
    window = {"from": iso(midnight(5)), "to": iso(utcnow())}
    found = (await admin.get(f"{API}/repeats", params=window)).json()
    assert [(datetime.fromisoformat(item["start"]), item["count"]) for item in found["times"]] == [
        (midnight(3), 1), (midnight(2), 2),
    ]  # fmt: skip
    walk, pace = found["places"]
    assert (walk["rule"], walk["zone_name"], walk["events"], walk["most"], walk["interval"]) == (
        "repeated", "Calçada", 2, 7, 150.5,
    )  # fmt: skip
    assert (pace["rule"], pace["zone_name"], pace["events"], pace["most"]) == ("pacing", None, 1, None)
    hours = (await admin.get(f"{API}/repeats", params={**window, "by": "hour"})).json()["times"]
    assert datetime.fromisoformat(hours[0]["start"]) == first


async def test_each_camera_in_a_line(app, admin):
    gate, yard = await add_camera(admin), await add_camera(admin, "Quintal")
    async with app.state.db.session() as session:
        for camera_id in (gate, yard):
            (await session.get(Camera, camera_id)).created_at = ago(seconds=90_000)
    await store(
        app, happened(gate, ago(seconds=500)), happened(gate, ago(seconds=400), level="critical"),
        *(
            Incident(
                id=uuid7(), theme="people", title="Entrada", started_at=ago(seconds=500), ended_at=ago(seconds=400),
                open=False, score=80, level="critical", stage="confirmed", reasons=[], notify=True, events=1,
                camera_ids=cameras, sources=["Portão"], is_simulation=False, review=review,
            )
            for cameras, review in (([gate, yard], "pending"), ([gate], "confirmed"), ([gate], "mistaken"))
        ),
        CameraStatusEvent(camera_id=gate, at=ago(seconds=80_000), status="online"),
        CameraStatusEvent(camera_id=gate, at=ago(seconds=3000), status="offline"),
        CameraStatusEvent(camera_id=gate, at=ago(seconds=2400), status="online"),
    )  # fmt: skip
    window = {"from": iso(ago(seconds=86_400)), "to": iso(utcnow() + timedelta(hours=3))}
    found = {uuid.UUID(row["camera_id"]): row for row in (await admin.get(f"{API}/cameras", params=window)).json()}
    assert found[gate]["levels"] == {"suspect": 1, "critical": 1}
    assert (found[gate]["incidents"], found[yard]["incidents"]) == (2, 1)
    assert found[gate]["offline"] == pytest.approx(600, abs=2)
    assert found[gate]["drops"] == 1
    assert found[gate]["watched"] == pytest.approx(86_400, abs=5)
    assert (found[yard]["levels"], found[yard]["offline"], found[yard]["drops"]) == ({}, 0, 0)


async def test_only_who_analyses_sees_the_patterns(admin, new_browser):
    viewer = await member(admin, new_browser, "viewer")
    window = {"from": iso(ago(seconds=3600)), "to": iso(utcnow())}
    for path in ("rhythm", "stays", "repeats", "cameras"):
        assert (await viewer.get(f"{API}/{path}", params=window)).status_code == 403
        assert (await admin.get(f"{API}/{path}", params=window)).status_code == 200
    wrong = {"from": iso(ago(days=500)), "to": iso(utcnow())}
    assert (await admin.get(f"{API}/stays", params=wrong)).status_code == 422
    assert (await admin.get(f"{API}/rhythm", params={"weeks": 0})).status_code == 422
