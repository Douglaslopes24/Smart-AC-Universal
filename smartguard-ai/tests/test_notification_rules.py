"""Quem recebe o quê, quando, e o que a mensagem diz. Nada aqui usa banco nem rede."""

import uuid
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from backend.database.models import BehaviorEvent, Incident, Notification
from backend.notifications import message
from backend.notifications.decision import SETTLE, decide, hurries, shown
from backend.notifications.message import Place
from backend.notifications.policy import AlertSettings, Wants
from backend.risk_engine.levels import FLOORS
from backend.zones.schedule import Schedule

ZONE = ZoneInfo("America/Sao_Paulo")
# 02:34 em São Paulo, uma segunda-feira.
NIGHT = datetime(2027, 1, 4, 5, 34, tzinfo=UTC)
GATE, YARD = uuid.uuid4(), uuid.uuid4()
NAMES = {GATE: "Entrada principal", YARD: "Quintal"}
HOME = Place("SmartGuard AI", ZONE)


def happened(rule: str = "crossing", *, camera=GATE, at=NIGHT, **changes) -> BehaviorEvent:
    values = {
        "id": uuid.uuid4(), "rule": rule, "stage": "confirmed", "level": "suspect", "kind": "person",
        "camera_id": camera, "camera_name": NAMES.get(camera), "zone_name": "Muro", "zone_kind": "line",
        "occurred_at": at, "started_at": at, "ended_at": at, "active": False, "notify": True,
        "experimental": False, "details": {"side": "ab"}, "is_simulation": False,
    }  # fmt: skip
    return BehaviorEvent(**{**values, **changes})


def incident(*events: BehaviorEvent, level: str = "suspect", **changes) -> Incident:
    values = {
        "id": uuid.uuid4(), "theme": "people", "title": "Cruzamento de perímetro: Muro", "level": level,
        "score": FLOORS[level] + 16, "started_at": events[0].started_at, "created_at": events[0].occurred_at,
        "lead_id": events[0].id, "review": "pending", "is_simulation": False,
    }  # fmt: skip
    return Incident(**{**values, **changes})


def person(**changes) -> Wants:
    return Wants(**{"id": uuid.uuid4(), "name": "Ana", "channel": "telegram", "address": "1", **changes})


def sent(step, *, at: datetime, status: str = "sent") -> Notification:
    return Notification(
        id=uuid.uuid4(), key=step.key, level=step.level, status=status, attempts=0, created_at=at, sent_at=at,
        next_at=at,
    )  # fmt: skip


def ask(who, case, events, told=(), now=NIGHT, **settings):
    return decide(who, case, events, told, now, ZONE, AlertSettings(**settings))


# ---------------------------------------------------------------- quem recebe


def test_a_suspect_incident_waits_a_moment_to_settle_and_a_critical_one_does_not():
    event = happened()
    step = ask(person(), incident(event), [event])
    assert (step.reason, step.at, step.event_id) == ("first", NIGHT + SETTLE, event.id)
    assert ask(person(), incident(event, level="critical"), [event]).at == NIGHT
    later = NIGHT + timedelta(minutes=1)
    assert ask(person(), incident(event), [event], now=later).at == later


@pytest.mark.parametrize(
    ("chosen", "level", "told"),
    [("suspect", "attention", False), ("suspect", "suspect", True), ("critical", "suspect", False),
     ("info", "info", True)],
)  # fmt: skip
def test_only_from_the_level_each_one_chose(chosen, level, told):
    event = happened()
    assert bool(ask(person(min_level=chosen), incident(event, level=level), [event])) is told


def test_what_was_switched_off_in_the_zone_or_by_the_person_is_not_sent():
    quiet, vehicle = happened(notify=False), happened("vehicle", zone_name="Garagem")
    assert ask(person(), incident(quiet), [quiet]) is None
    assert ask(person(off=frozenset({"vehicle"})), incident(vehicle), [vehicle]) is None
    # No mesmo incidente há algo que interessa: ele é enviado, com a foto do que interessa.
    both = incident(vehicle, happened())
    other = happened()
    assert ask(person(off=frozenset({"vehicle"})), both, [vehicle, other]).event_id == other.id


def test_who_chose_cameras_sees_only_them():
    yard, gate = happened(camera=YARD), happened()
    both = incident(yard, gate)
    who = person(cameras=frozenset({GATE}))
    assert ask(who, incident(yard), [yard]) is None
    assert shown(who, both, [yard, gate]) is gate
    assert shown(person(), both, [yard, gate]) is yard  # o principal do incidente


def test_a_deleted_camera_is_not_everyones_business():
    """O acontecimento perde a câmera quando ela é apagada, mas continua tendo sido nela."""
    gone = happened(camera=None, camera_name="Fundos")
    case = incident(gone)
    assert ask(person(), case, [gone])
    assert not ask(person(cameras=frozenset({GATE})), case, [gone])


def test_a_sensor_without_a_camera_tells_everyone():
    alarm = happened(
        "smoke_sensor", camera=None, sensor_name="Fumaça da cozinha", zone_name=None,
        details={"sensor": "Fumaça da cozinha", "seconds": 1},
    )  # fmt: skip
    case = incident(alarm, level="critical", theme="fire")
    assert ask(person(cameras=frozenset({GATE})), case, [alarm])


def test_hours_of_rest_hold_everything_but_the_critical_and_the_fire():
    day = (Schedule(start="08:00", end="18:00"),)
    event = happened()
    assert ask(person(schedules=day), incident(event), [event]) is None
    assert ask(person(schedules=day), incident(event, level="critical"), [event])
    assert ask(person(schedules=day, always_critical=False), incident(event, level="critical"), [event]) is None
    smoke = happened("smoke", zone_name=None)
    case = incident(smoke, theme="fire")
    assert ask(person(schedules=day, always_critical=False), case, [smoke])


def test_a_pause_holds_people_but_never_fire_and_ends_by_itself():
    event = happened()
    who = person(paused_until=NIGHT + timedelta(hours=1))
    assert ask(who, incident(event, level="critical"), [event]) is None
    # O que acabou durante o silêncio não chega depois dele.
    assert ask(who, incident(event, level="critical"), [event], now=NIGHT + timedelta(hours=2)) is None
    # O que continua, chega.
    going = happened(active=True)
    assert ask(who, incident(going), [going], now=NIGHT + timedelta(minutes=61))
    fire = happened("fire", zone_name=None)
    assert ask(who, incident(fire, theme="fire", level="critical"), [fire])


def test_choices_made_now_do_not_bring_back_what_was_over():
    event = happened()
    assert ask(person(since=NIGHT + timedelta(minutes=5)), incident(event), [event]) is None
    assert ask(person(since=NIGHT - timedelta(minutes=5)), incident(event), [event])


def test_a_dismissed_incident_says_nothing_more():
    event = happened()
    for review in ("harmless", "mistaken"):
        assert ask(person(), incident(event, review=review), [event]) is None


# ---------------------------------------------------------------- sem repetir


def test_the_same_level_is_told_once_and_a_higher_one_again():
    event = happened()
    case, who = incident(event), person()
    first = ask(who, case, [event])
    told = [sent(first, at=NIGHT + SETTLE)]
    assert ask(who, case, [event], told, now=NIGHT + timedelta(seconds=30)) is None
    case.level = "critical"
    raised = ask(who, case, [event], told, now=NIGHT + timedelta(seconds=30))
    assert raised.reason == "raised"
    assert raised.key != first.key
    told.append(sent(raised, at=NIGHT + timedelta(seconds=31)))
    assert ask(who, case, [event], told, now=NIGHT + timedelta(seconds=40)) is None


def test_a_message_still_in_the_queue_will_tell_the_latest_news():
    event = happened()
    case, who = incident(event), person()
    first = ask(who, case, [event])
    waiting = sent(first, at=NIGHT, status="waiting")
    waiting.next_at = first.at
    assert not hurries(case, waiting, NIGHT)
    case.level = "critical"
    assert ask(who, case, [event], [waiting]) is None
    assert hurries(case, waiting, NIGHT)
    assert not hurries(case, waiting, first.at)


def test_what_goes_on_is_told_again_with_growing_waits():
    going = happened(active=True)
    case, who = incident(going), person()
    told, minutes = [sent(ask(who, case, [going]), at=NIGHT)], []
    for minute in range(1, 200):
        now = NIGHT + timedelta(minutes=minute)
        if step := ask(who, case, [going], told, now=now):
            assert step.reason == "again"
            told.append(sent(step, at=now))
            minutes.append(minute)
    assert minutes == [10, 30, 70, 150]
    assert len({message.key for message in told}) == len(told)
    # Alguém disse que é verdade: não precisa mais ser lembrado.
    case.review = "confirmed"
    assert ask(who, case, [going], told, now=NIGHT + timedelta(days=1)) is None


def test_what_ended_is_not_told_again_unless_something_new_happens():
    event = happened()
    case, who = incident(event), person()
    told = [sent(ask(who, case, [event]), at=NIGHT + timedelta(seconds=6))]
    later = NIGHT + timedelta(minutes=12)
    assert ask(who, case, [event], told, now=later) is None
    news = happened(at=later - timedelta(seconds=5))
    step = ask(who, case, [event, news], told, now=later)
    assert (step.reason, step.event_id) == ("again", news.id)
    assert ask(who, case, [event, news], told, now=later, repeat_minutes=0) is None


# ---------------------------------------------------------------- ajustes


@pytest.mark.parametrize(
    ("typed", "kept"),
    [("https://192.168.1.20/", "https://192.168.1.20"), (" http://casa.local:8443 ", "http://casa.local:8443"),
     ("", "")],
)  # fmt: skip
def test_the_panel_address(typed, kept):
    assert AlertSettings(panel_url=typed).panel_url == kept


@pytest.mark.parametrize(
    "typed",
    ["casa.local", "ftp://casa", "https://", "https://a b", "https://u:p@casa", "https://casa/?x=1",
     "https://casa:99999", "javascript:alert(1)"],
)  # fmt: skip
def test_a_panel_address_that_would_not_open(typed):
    with pytest.raises(ValidationError):
        AlertSettings(panel_url=typed)


# ---------------------------------------------------------------- texto


def told(case, lead, *events, reason="first", now=NIGHT, place=HOME):
    return message.about_incident(case, lead, [lead, *events], reason=reason, now=now, place=place)


def test_the_message_says_what_where_when_and_how_grave():
    event = happened()
    case = incident(event, level="critical", score=91, title="Possível tentativa de invasão")
    assert message.plain(told(case, event)) == "\n".join([
        "🔴 ALERTA SMARTGUARD AI", "", "Possível tentativa de invasão", "",
        "Câmera: Entrada principal", "Horário: 02:34",
        "Evento: Uma pessoa passou por “Muro” do lado A para o lado B.",
        "Situação: Confirmado", "Risco: 91/100, crítico",
    ])  # fmt: skip


def test_what_came_before_is_told_in_order_and_cut_first_when_it_does_not_fit():
    earlier = [
        happened("dwell", at=NIGHT - timedelta(minutes=n), zone_name=f"Calçada {n}") for n in (9, 7, 5, 3, 1)
    ]
    event = happened()
    text = told(incident(event), event, *earlier)
    assert text.story == tuple(f"02:{34 - n} Permanência acima do limite: Calçada {n}" for n in (7, 5, 3, 1))
    whole = message.telegram(text)
    short = message.telegram(text, limit=message.length(message.plain(text)) - 10)
    assert "Calçada 7" in whole
    assert "Calçada 7" not in short
    assert "Calçada 5" in short


def test_names_typed_by_people_do_not_become_markup():
    event = happened(camera_name="<b>Rua</b> & *casa*", zone_name="a_b<i>")
    text = told(incident(event, title="Cruzamento: a_b<i>"), event)
    html = message.telegram(text)
    assert "&lt;b&gt;Rua&lt;/b&gt; &amp; *casa*" in html
    assert "<b>Cruzamento: a_b&lt;i&gt;</b>" in html
    assert "*Cruzamento: a_b<i>*" in message.whatsapp(text)


def test_what_the_camera_alone_saw_is_never_said_to_be_certain():
    fire = happened(
        "fire", stage="suspicion", zone_name=None, kind="fire", details={"seconds": 9, "area": 0.03}, active=True
    )
    body = message.plain(told(incident(fire, level="critical", theme="fire", title="Possível fogo"), fire))
    assert "Situação: Não confirmado. Só a câmera viu" in body
    assert "193" in body
    assert "não substitui um detector certificado" in body
    alarm = happened(
        "smoke_sensor",
        camera=None,
        sensor_name="Cozinha",
        zone_name=None,
        details={"sensor": "Cozinha", "seconds": 0},
    )
    body = message.plain(told(incident(alarm, level="critical", theme="fire"), alarm))
    assert "Sensor: Cozinha" in body
    assert "193" in body
    assert "certificado" not in body


def test_tests_and_experiments_say_what_they_are():
    event = happened("climbing", is_simulation=True, experimental=True, details={"way": "over", "meters": 2})
    body = message.plain(told(incident(event, is_simulation=True), event))
    assert body.startswith("🟠 TESTE COM CÂMERA SIMULADA · ALERTA SMARTGUARD AI")
    assert "experimental" in body


def test_late_raised_and_repeated_messages_say_so():
    event = happened()
    case = incident(event)
    late = NIGHT + timedelta(hours=1, minutes=20)
    assert "atrasou 1 h 20 min" in message.plain(told(case, event, now=late))
    assert "O risco aumentou" in message.plain(told(case, event, reason="raised"))
    again = message.plain(told(case, event, reason="again", now=late))
    assert "Continua acontecendo. Começou às 02:34." in again
    assert "atrasou" not in again
    assert "04/01 às 02:34" in message.plain(told(case, event, now=NIGHT + timedelta(days=1)))


def test_the_place_is_named_when_it_has_a_name():
    event = happened()
    assert "ALERTA SMARTGUARD AI · Casa de praia" in message.plain(
        told(incident(event), event, place=Place("Casa de praia", ZONE))
    )


def test_the_conclusion_is_added_to_the_message():
    event = happened()
    case = incident(event, review="harmless", reviewer="Rui", reviewed_at=NIGHT + timedelta(minutes=2))
    text = message.reviewed(told(case, event), case, now=NIGHT, place=HOME)
    assert "<b>Conferido por Rui às 02:36: era algo normal.</b>" in message.telegram(text)
    case.review = "pending"
    assert "Conferido" not in message.telegram(message.reviewed(text, case, now=NIGHT, place=HOME))


def test_the_parts_of_an_approved_template_have_no_line_breaks():
    event = happened(camera_name="Portão\n  dos\tfundos", zone_name=None, details={})
    text = told(incident(event), event, reason="raised")
    values = message.parameters(text, 5)
    assert values[:3] == ["Cruzamento de perímetro: Muro", "Portão dos fundos", "02:34"]
    assert message.parameters(text, 3) == values[:3]
    short = message.parameters(text, 2)
    assert "Câmera: Portão dos fundos. Horário: 02:34." in short[1]
    for value in (*values, *short):
        assert value
        assert not {"\n", "\t"} & set(value)
        assert "  " not in value
    # Um aviso sem detalhes também preenche o modelo inteiro.
    assert message.parameters(message.about_system({"about": "storage", "code": "ok"}, now=NIGHT, place=HOME), 2)[1]


def test_length_counts_like_telegram():
    assert message.length("ação") == 4
    assert message.length("🔴") == 2


AT = NIGHT.isoformat()


@pytest.mark.parametrize(
    ("details", "expected"),
    [
        ({"about": "cameras_off", "items": [{"name": "Rua", "since": AT, "reason": "Sem resposta"}]},
         ["Uma câmera está sem imagem", "Câmera: Rua", "Desde: 02:34", "Motivo: Sem resposta"]),
        ({"about": "cameras_off", "items": [{"name": "Rua", "since": AT}, {"name": "Sala", "since": AT}]},
         ["2 câmeras estão sem imagem", "Câmeras: Rua e Sala"]),
        ({"about": "cameras_on", "items": [{"name": "Rua", "seconds": 130}]},
         ["A câmera voltou", "Tempo sem imagem: 2 min 10 s"]),
        ({"about": "storage", "code": "stopped", "since": AT, "percent": 99.2}, ["A gravação parou", "99 %"]),
        ({"about": "storage", "code": "ok"}, ["voltou a ter espaço"]),
        ({"about": "service_off", "items": [{"service": "recorder", "name": "Gravador", "since": AT}]},
         ["Uma parte do sistema parou", "Parte: Gravador", "Nenhuma câmera está sendo gravada."]),
        ({"about": "service_on", "all": True,
          "items": [{"service": "recorder", "name": "Gravador", "seconds": 61}]},
         ["voltou a funcionar por inteiro", "Tempo parado: 1 min 1 s"]),
        ({"about": "server_back", "since": AT, "until": (NIGHT + timedelta(hours=1)).isoformat()},
         ["ficou parado e voltou", "Parou: 02:34", "Voltou: 03:34", "1 h"]),
        ({"about": "flood", "count": 30}, ["Muitos alertas", "30 na última hora"]),
        ({"about": "late", "items": [{"at": AT, "title": "Vai e vem", "score": 30},
                                     {"at": AT, "title": "Muro", "score": 80}]},
         ["2 incidentes não puderam ser avisados", "Muro (80/100)"]),
        ({"about": "test", "camera": "Rua"}, ["Funcionou", "“SmartGuard AI”", "câmera “Rua”"]),
    ],
)  # fmt: skip
def test_notices_about_the_system_itself(details, expected):
    body = message.plain(message.about_system(details, now=NIGHT, place=HOME))
    for part in expected:
        assert part in body


def test_the_link_to_the_incident():
    case = uuid.uuid4()
    assert message.link_to("https://casa", case) == f"https://casa/incidentes/{case}"
    assert message.link_to("https://casa", None) == "https://casa"
    assert message.link_to("", case) == ""
