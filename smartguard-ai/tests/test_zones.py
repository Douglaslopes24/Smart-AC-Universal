"""Zonas: contas com as formas, horários, cadastro pelo painel e permissões."""

import json
import math
import random
from datetime import datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from backend.api.routers.zones import ZoneIn
from backend.zones.geometry import area, crossed, foot, inside, length, nearest, tangled
from backend.zones.ignored import Area, Ignored
from backend.zones.schedule import Schedule, covered
from tests.test_recordings_api import add_camera

API = "/api/v1"
SQUARE = ((0.2, 0.2), (0.8, 0.2), (0.8, 0.8), (0.2, 0.8))
# Em forma de U: a abertura, em cima, não faz parte.
HORSESHOE = ((0.1, 0.1), (0.3, 0.1), (0.3, 0.7), (0.7, 0.7), (0.7, 0.1), (0.9, 0.1), (0.9, 0.9), (0.1, 0.9))


# As mesmas formas que o editor do painel julga nos testes dele.
SHARED = json.loads(Path(__file__).parents[1].joinpath("frontend/src/tests/formas.json").read_text())


# ---------------------------------------------------------------- formas


@pytest.mark.parametrize("case", SHARED["formas"], ids=lambda case: case["nome"])
def test_the_server_and_the_editor_judge_alike(case):
    """O painel avisa enquanto a pessoa desenha. Uma regra diferente aqui recusaria o que ele disse estar certo."""
    reason = None
    try:
        ZoneIn(name="Teste", kind=case["tipo"], points=case["pontos"])
    except ValidationError as error:
        (found,) = error.errors()
        reason = str(found["ctx"]["error"])
    assert reason == case["erro"]


@pytest.mark.parametrize("case", SHARED["lados"], ids=lambda case: case["nome"])
def test_the_letters_on_the_line_match_what_is_counted(case):
    line = [tuple(point) for point in case["pontos"]]
    assert crossed(tuple(case["A"]), tuple(case["B"]), line) == 1
    assert crossed(tuple(case["B"]), tuple(case["A"]), line) == -1


@pytest.mark.parametrize(
    ("shape", "point", "expected"),
    [
        (SQUARE, (0.5, 0.5), True), (SQUARE, (0.1, 0.5), False), (SQUARE, (0.5, 0.9), False),
        (SQUARE[::-1], (0.5, 0.5), True),
        (HORSESHOE, (0.5, 0.4), False), (HORSESHOE, (0.2, 0.4), True), (HORSESHOE, (0.5, 0.8), True),
    ],
)  # fmt: skip
def test_who_is_inside_a_shape(shape, point, expected):
    assert inside(point, shape) is expected


def test_areas_that_share_a_side_share_nobody():
    """Duas zonas lado a lado: quem pisa na divisa está em uma só, nunca em duas nem em nenhuma."""
    left, right = ((0.0, 0.0), (0.5, 0.0), (0.5, 1.0), (0.0, 1.0)), ((0.5, 0.0), (1.0, 0.0), (1.0, 1.0), (0.5, 1.0))
    source = random.Random(5)
    for _ in range(500):
        point = (source.choice([0.5, source.random()]), source.uniform(0, 0.999))
        assert inside(point, left) is not inside(point, right)


def test_feet_out_of_the_picture_count_at_its_border():
    whole = ((0.0, 0.5), (1.0, 0.5), (1.0, 1.0), (0.0, 1.0))
    assert foot((0.4, 0.2, 0.1, 0.5)) == pytest.approx((0.45, 0.7))
    assert inside(foot((0.4, 0.3, 0.2, 0.7)), whole)
    assert inside(foot((0.9, 0.3, 0.2, 0.9)), whole)


def test_the_side_of_a_line_follows_the_drawing():
    wall = ((0.1, 0.5), (0.9, 0.5))  # desenhada da esquerda para a direita: o lado A é o de cima
    above, below = (0.5, 0.4), (0.5, 0.6)
    assert crossed(above, below, wall) == 1
    assert crossed(below, above, wall) == -1
    assert crossed(above, below, wall[::-1]) == -1
    assert crossed(above, (0.6, 0.45), wall) == 0
    # Passou ao lado do fim da linha, e não por ela.
    assert crossed((0.95, 0.4), (0.95, 0.6), wall) == 0


def test_a_bent_line_is_one_line():
    """O muro faz uma curva. Passar perto do canto não pode contar duas vezes nem nenhuma."""
    corner = ((0.1, 0.5), (0.5, 0.5), (0.5, 0.9))
    source = random.Random(1)
    for _ in range(500):
        inner = (source.uniform(0.15, 0.48), source.uniform(0.52, 0.85))
        outer = (source.uniform(0.52, 0.9), source.uniform(0.1, 0.48))
        assert (crossed(outer, inner, corner), crossed(inner, outer, corner)) == (1, -1)


def test_measures_of_a_shape():
    assert area(SQUARE) == pytest.approx(0.36)
    assert area(SQUARE[::-1]) == pytest.approx(0.36)
    assert length(((0, 0), (0.3, 0.4), (0.3, 0.9))) == pytest.approx(1.0)
    assert nearest((0.5, 0.1), SQUARE) == pytest.approx((0.5, 0.2))
    assert nearest((0.0, 0.0), SQUARE) == pytest.approx((0.2, 0.2))
    # Em uma imagem larga, a horizontal vale mais: o ponto mais próximo muda.
    slope = ((0.0, 0.0), (1.0, 1.0))
    assert nearest((1.0, 0.0), slope) == pytest.approx((0.5, 0.5))
    assert nearest((1.0, 0.0), slope, 16 / 9) == pytest.approx((0.7597, 0.7597), abs=1e-3)


def test_sides_that_cross_are_noticed():
    bow_tie = ((0.2, 0.2), (0.8, 0.8), (0.8, 0.2), (0.2, 0.8))
    assert tangled(bow_tie)
    assert not tangled(SQUARE)
    assert not tangled(HORSESHOE)
    circle = tuple((0.5 + 0.3 * math.cos(i / 4), 0.5 + 0.3 * math.sin(i / 4)) for i in range(25))
    assert not tangled(circle)


# ---------------------------------------------------------------- horários


@pytest.mark.parametrize(
    ("moment", "expected"),
    [
        ("2027-01-01 21:59", False), ("2027-01-01 22:00", True), ("2027-01-02 05:59", True),
        ("2027-01-02 06:00", False),
        # A madrugada de sábado pertence à noite de sexta, e a de domingo não pertence a nenhuma.
        ("2027-01-03 03:00", False),
    ],
)  # fmt: skip
def test_a_night_belongs_to_the_day_it_starts(moment, expected):
    friday_night = Schedule(days=(4,), start="22:00", end="06:00")
    assert friday_night.covers(datetime.fromisoformat(moment)) is expected


def test_schedules_in_general():
    business = Schedule(days=(0, 1, 2, 3, 4), start="08:00", end="18:00")
    assert business.covers(datetime(2027, 1, 1, 8))
    assert not business.covers(datetime(2027, 1, 1, 18))
    assert not business.covers(datetime(2027, 1, 2, 12))
    assert Schedule(start="00:00", end="00:00").covers(datetime(2027, 1, 1, 12))
    assert covered((), datetime(2027, 1, 1))
    assert Schedule(days=(3, 1, 3), start="01:00", end="02:00").days == (1, 3)
    for broken in (
        {"start": "24:00", "end": "10:00"},
        {"days": [], "start": "01:00", "end": "02:00"},
        {"days": [7], "start": "01:00", "end": "02:00"},
    ):
        with pytest.raises(ValidationError):
            Schedule(**broken)


def test_ignored_areas_respect_kinds_and_schedules():
    at = datetime(2027, 1, 1, 12).timestamp()
    street = Area(SQUARE, frozenset({"car"}))
    night = Area(SQUARE, frozenset({"person"}), (Schedule(start="22:00", end="06:00"),))
    ignored = Ignored((street, night), datetime.fromtimestamp)
    assert ignored.covers("car", (0.5, 0.5), at)
    assert not ignored.covers("car", (0.9, 0.5), at)
    assert not ignored.covers("person", (0.5, 0.5), at)
    assert ignored.covers("person", (0.5, 0.5), at + 11 * 3600)
    assert not Ignored().covers("car", (0.5, 0.5), at)


# ---------------------------------------------------------------- cadastro

GARDEN = {"name": "Jardim", "kind": "protected", "points": [[0.2, 0.2], [0.8, 0.2], [0.8, 0.8]], "level": "suspect"}


@pytest.mark.integration
async def test_zones_are_created_changed_and_deleted(app, admin):
    camera_id = await add_camera(admin)
    body = {
        **GARDEN, "max_seconds": 60, "heading": 90, "side": "ab", "objects": ["vehicle", "person", "person"],
        "schedules": [{"days": [5, 6], "start": "22:00", "end": "06:00"}],
    }  # fmt: skip
    response = await admin.post(f"{API}/cameras/{camera_id}/zones", json=body)
    assert response.status_code == 201, response.text
    zone = response.json()
    assert (zone["objects"], zone["max_seconds"], zone["heading"]) == (["person", "vehicle"], 60, 90)
    assert zone["side"] is None  # só existe em linha
    assert (await admin.get(f"{API}/zones", params={"camera_id": str(camera_id)})).json() == [zone]

    # Virou linha: o que só vale para área não fica escondido no banco.
    line = {**body, "kind": "line", "points": [[0.1, 0.5], [0.9, 0.5]], "name": "  Muro  "}
    changed = (await admin.put(f"{API}/zones/{zone['id']}", json=line)).json()
    assert (changed["name"], changed["side"], changed["max_seconds"], changed["heading"]) == (
        "Muro",
        "ab",
        None,
        None,
    )
    ignored = (await admin.put(f"{API}/zones/{zone['id']}", json={**body, "kind": "ignore"})).json()
    assert (ignored["level"], ignored["notify"], ignored["max_seconds"]) == ("info", False, None)

    assert (await admin.delete(f"{API}/zones/{zone['id']}")).status_code == 204
    assert (await admin.get(f"{API}/zones")).json() == []
    assert (await admin.delete(f"{API}/zones/{zone['id']}")).json()["error"]["message"] == "Zona não encontrada."
    log = (await admin.get(f"{API}/system/audit")).json()["items"]
    actions = sorted((item["action"], item["details"].get("name")) for item in log if item["entity"] == "zone")
    assert actions == [
        ("zone.created", "Jardim"), ("zone.deleted", "Jardim"),
        ("zone.updated", "Jardim"), ("zone.updated", "Muro"),
    ]  # fmt: skip


@pytest.mark.integration
@pytest.mark.parametrize(
    ("change", "field", "reason"),
    [
        ({"points": [[0.1, 0.1], [0.2, 0.2]]}, "points", "pelo menos três pontos"),
        ({"points": [[0.5, 0.5], [0.505, 0.5], [0.5, 0.505]]}, "points", "pequena demais"),
        ({"points": [[0.2, 0.2], [0.8, 0.8], [0.8, 0.2], [0.2, 0.8]]}, "points", "se cruzam"),
        ({"kind": "line", "points": [[0.5, 0.5]]}, "points", "pelo menos dois pontos"),
        ({"kind": "line", "points": [[0.5, 0.5], [0.51, 0.5]]}, "points", "curta demais"),
        ({"points": [[0.1, 0.1], [1.2, 0.2], [0.5, 0.5]]}, "points", ""),
        ({"name": "   "}, "name", ""),
        ({"objects": []}, "objects", ""),
        ({"max_seconds": 1}, "max_seconds", ""),
        ({"kind": "castelo"}, "kind", ""),
    ],
)
async def test_bad_drawings_are_explained(app, admin, change, field, reason):
    camera_id = await add_camera(admin)
    response = await admin.post(f"{API}/cameras/{camera_id}/zones", json={**GARDEN, **change})
    assert response.status_code == 422
    fields = response.json()["error"]["fields"]
    found = next(text for name, text in fields.items() if name.split(".")[0] == field)
    assert reason in found


@pytest.mark.integration
async def test_there_is_a_limit_and_the_camera_must_exist(app, admin, monkeypatch):
    monkeypatch.setattr("backend.api.routers.zones._PER_CAMERA", 2)
    camera_id = await add_camera(admin)
    answers = [(await admin.post(f"{API}/cameras/{camera_id}/zones", json=GARDEN)).status_code for _ in range(3)]
    assert answers == [201, 201, 409]
    missing = "00000000-0000-7000-8000-000000000009"
    assert (await admin.post(f"{API}/cameras/{missing}/zones", json=GARDEN)).status_code == 404
    # A câmera leva as zonas dela.
    assert (await admin.delete(f"{API}/cameras/{camera_id}")).status_code == 204
    assert (await admin.get(f"{API}/zones")).json() == []


@pytest.mark.integration
async def test_who_may_draw(app, admin, new_browser):
    camera_id = await add_camera(admin)
    zone = (await admin.post(f"{API}/cameras/{camera_id}/zones", json=GARDEN)).json()
    for role, allowed in (("operator", True), ("viewer", False)):
        body = {"username": role, "full_name": role, "role": role, "password": "senha-provisoria-9"}
        assert (await admin.post(f"{API}/users", json=body)).status_code == 201
        browser = new_browser()
        await browser.login(role, body["password"])
        change = {"current_password": body["password"], "new_password": "outra-senha-boa-7"}
        assert (await browser.post(f"{API}/auth/password", json=change)).status_code in (200, 204)
        assert (await browser.get(f"{API}/zones")).status_code == 200
        answer = await browser.put(f"{API}/zones/{zone['id']}", json={**GARDEN, "name": role})
        assert answer.status_code == (200 if allowed else 403)
    assert (await new_browser().get(f"{API}/zones")).status_code == 401
