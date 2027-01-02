"""O que a pessoa lê sobre cada acontecimento, no painel e nas mensagens."""

import pytest

from backend.behavior.catalog import BEHAVIORS
from backend.behavior.text import describe, duration, title
from tests.test_behavior import PLAYS

PASSES = {"count": 3, "limit": 3, "seconds": 240, "interval": 120, "way": "same", "in_sight": False, "passes": []}


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [(0, "0 s"), (9.6, "10 s"), (60, "1 min"), (79, "1 min 19 s"), (3600, "1 h"), (7530, "2 h 5 min")],
)
def test_durations_are_short(seconds, expected):
    assert duration(seconds) == expected


@pytest.mark.parametrize(
    ("rule", "kind", "details", "zone", "active", "expected"),
    [
        ("intrusion", "person", {"seconds": 2}, "Jardim", True, "Uma pessoa entrou em “Jardim”."),
        ("intrusion", "person", {"seconds": 90}, "Jardim", True,
         "Uma pessoa entrou em “Jardim” e está lá há 1 min 30 s."),
        ("intrusion", "person", {"seconds": 90}, "Jardim", False,
         "Uma pessoa entrou em “Jardim” e ficou 1 min 30 s."),
        ("intrusion", "person", {"seconds": 2, "entry": "Portão"}, "Jardim", True,
         "Uma pessoa entrou em “Jardim”. Veio por “Portão”."),
        ("intrusion", "person", {"seconds": 2, "entry": None}, "Jardim", True,
         "Uma pessoa entrou em “Jardim”. Não passou por uma zona de entrada."),
        ("crossing", "person", {"side": "ba", "seconds": 3}, "Muro", False,
         "Uma pessoa passou por “Muro” do lado B para o lado A."),
        ("running", "person", {"speed": 3.9, "limit": 2.8, "seconds": 3.2}, "Jardim", False,
         "Uma pessoa correu em “Jardim” por 3 s, a cerca de 14 km/h."),
        ("standing", "person", {"seconds": 150, "limit": 120}, None, True,
         "Uma pessoa está há 2 min 30 s no mesmo lugar. O limite é 2 min."),
        ("repeated", "person", PASSES, "Calçada", False,
         "Alguém com roupa parecida passou 3 vezes por “Calçada” em 4 min, sempre para o mesmo lado. "
         "Intervalo médio: 2 min. Pode não ser a mesma pessoa."),
        ("repeated", "person", {**PASSES, "way": "back", "in_sight": True}, "Calçada", False,
         "Uma pessoa passou 3 vezes por “Calçada” em 4 min, indo e voltando, sem sair de vista. "
         "Intervalo médio: 2 min."),
        ("vehicle", "motorcycle", {"seconds": 4}, "Garagem", True, "Uma moto chegou e parou em “Garagem”."),
        ("climbing", "person", {"meters": 2.1, "way": "over"}, None, False,
         "Uma pessoa subiu e desceu cerca de 2,1 m no mesmo lugar."),
        ("unusual", "person", {"hour": 23, "busy": 0, "days": 30}, None, True,
         "Uma pessoa apareceu entre 23h e 0h. Em 30 dias observados, nenhum teve gente nesse horário."),
        ("unusual", "person", {"hour": 3, "busy": 2, "days": 30}, None, True,
         "Uma pessoa apareceu entre 3h e 4h. Em 30 dias observados, só 2 tiveram gente nesse horário."),
    ],
)  # fmt: skip
def test_each_sentence_says_what_was_measured(rule, kind, details, zone, active, expected):
    assert describe(rule, kind, details, zone, active=active) == expected


def test_every_rule_has_its_own_sentence():
    """Um número com outro nome nos detalhes faria o texto cair na descrição genérica sem ninguém notar."""
    told = {}
    for play in PLAYS:
        for change in play.stage().play(*play.people).changes:
            entry = change.occurrence
            for active in (True, False):
                text = describe(entry.rule, entry.who.kind, entry.details, entry.zone_name, active=active)
                assert text != BEHAVIORS[entry.rule].description, (play.name, entry.rule)
                assert text.endswith(".")
                told[entry.rule] = text
    # Os outros dois dependem do movimento de outros dias e de mais de uma câmera, e têm testes próprios.
    assert set(told) == set(BEHAVIORS) - {"unusual", "touring"}


def test_records_from_other_versions_still_have_a_text():
    assert describe("intrusion", "person", {"outro": 1}, "Jardim") == BEHAVIORS["intrusion"].description
    assert "outra versão" in describe("futuro", "person", {}, None)
    assert describe("crossing", "person", {"side": "ab"}, None) == (
        "Uma pessoa passou por uma zona apagada do lado A para o lado B."
    )
    assert (title("crossing", "Muro"), title("pacing", None)) == ("Cruzamento de perímetro: Muro", "Vai e vem")
    assert title("futuro", None) == "Acontecimento"
