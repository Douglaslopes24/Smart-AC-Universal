"""O que cada mensagem diz, e como fica em cada aplicativo.

O conteúdo é montado uma vez, em partes, e só no fim vira o texto do Telegram, do WhatsApp ou do registro.
"""

import uuid
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from html import escape
from textwrap import shorten
from typing import Any, cast
from zoneinfo import ZoneInfo

from backend.behavior.catalog import STAGES, Stage
from backend.behavior.registry import OCCURRENCES
from backend.behavior.text import describe, title
from backend.core.words import duration, listed
from backend.database.models import BehaviorEvent, Incident
from backend.notifications.policy import Reason
from backend.risk_engine.levels import LABELS, Level
from backend.system.settings import GeneralSettings

NAME = "SMARTGUARD AI"
# A cor do nível aparece até no aviso que o celular mostra com a tela bloqueada.
_MARKS: dict[Level, str] = {"critical": "🔴", "suspect": "🟠", "attention": "🟡", "info": "🔵"}
_GOOD = "🟢"
# Passado isto, a mensagem avisa que chegou atrasada.
LATE = timedelta(minutes=10)
_MOST_STORY = 4
_LONGEST_VALUE = 300
# Um modelo preenchido tem até 1024 letras, contando o texto fixo.
_TWO_PARTS, _FIVE_PARTS = (160, 600), (160, 150, 40, 380, 40)

REVIEWS = {
    "confirmed": "aconteceu de verdade",
    "harmless": "era algo normal",
    "mistaken": "o sistema se enganou",
}
_EMERGENCY = "Se houver fogo, fumaça ou gás, saia do local e ligue 193, o número dos bombeiros."


@dataclass(frozen=True, slots=True)
class Text:
    """Uma mensagem em partes. A ordem é a da leitura."""

    mark: str
    head: str
    title: str
    fields: tuple[tuple[str, str], ...] = ()
    # Avisos que não podem faltar.
    notes: tuple[str, ...] = ()
    # O que veio antes. É a primeira parte cortada quando não cabe.
    story: tuple[str, ...] = ()
    # Acrescentado depois, quando alguém confere.
    answer: str = ""


@dataclass(frozen=True, slots=True)
class Place:
    """De onde falam as mensagens: o nome do local e o relógio dele."""

    name: str
    zone: ZoneInfo

    @classmethod
    def of(cls, general: GeneralSettings) -> "Place":
        return cls(general.site_name, ZoneInfo(general.timezone))

    @property
    def head(self) -> str:
        """Quem cuida de mais de um lugar precisa saber de qual deles é a mensagem."""
        known = GeneralSettings.model_fields["site_name"].default
        return "" if self.name == known else f" · {shorten(self.name, 60, placeholder='…')}"

    def clock(self, moment: datetime, now: datetime) -> str:
        """``02:34``, ou ``31/12 às 02:34`` quando não foi hoje."""
        local, today = moment.astimezone(self.zone), now.astimezone(self.zone)
        return f"{local:%H:%M}" if local.date() == today.date() else f"{local:%d/%m} às {local:%H:%M}"


# ---------------------------------------------------------------- incidentes


def _sources(lead: BehaviorEvent, events: Sequence[BehaviorEvent]) -> Iterable[tuple[str, str]]:
    """As câmeras e os sensores que perceberam, começando por quem percebeu o principal."""
    cameras, sensors = {}, {}
    for event in (lead, *events):
        if event.camera_name:
            cameras[event.camera_name] = None
        if event.sensor_name:
            sensors[event.sensor_name] = None
    for names, one, many in ((cameras, "Câmera", "Câmeras"), (sensors, "Sensor", "Sensores")):
        if names:
            yield (many if len(names) > 1 else one, listed([*names]))
    if lead.environment_name:
        yield "Ambiente", lead.environment_name


def _situation(event: BehaviorEvent) -> str:
    """Diz se foi só visto, se é uma suspeita ou se está confirmado, e por quem."""
    known = OCCURRENCES.get(event.rule)
    if known and known.family == "environment" and not event.rule.endswith("_sensor"):
        confirmed = event.stage == "confirmed"
        return "Confirmado por um sensor" if confirmed else "Não confirmado. Só a câmera viu"
    return STAGES.get(cast(Stage, event.stage), event.stage)


def _told(event: BehaviorEvent) -> str:
    return describe(event.rule, event.kind, event.details, event.zone_name, active=event.active)


def about_incident(
    incident: Incident,
    lead: BehaviorEvent,
    events: Sequence[BehaviorEvent],
    *,
    reason: Reason,
    now: datetime,
    place: Place,
) -> Text:
    """``events`` são os que este destinatário pode ver. ``lead`` é o que vai na foto."""
    level = cast(Level, incident.level)
    notes = []
    if reason == "raised":
        notes.append("O risco aumentou desde o último aviso.")
    elif reason == "again":
        notes.append(f"Continua acontecendo. Começou às {place.clock(incident.started_at, now)}.")
    elif (late := now - lead.occurred_at) > LATE:
        notes.append(f"Esta mensagem atrasou {duration(late.total_seconds())}. O horário acima é o certo.")
    if incident.theme == "fire":
        notes.append(_EMERGENCY)
        if lead.rule in ("fire", "smoke"):
            notes.append("A câmera não substitui um detector certificado.")
    if lead.experimental:
        notes.append("Este reconhecimento é experimental. Confira na imagem.")
    earlier = [event for event in events if event.id != lead.id and event.occurred_at <= lead.occurred_at]
    shown = sorted(earlier, key=lambda event: event.occurred_at)[-_MOST_STORY:]
    test = "TESTE COM CÂMERA SIMULADA · " if incident.is_simulation else ""
    return Text(
        mark=_MARKS[level],
        head=f"{test}ALERTA {NAME}{place.head}",
        title=incident.title,
        fields=(
            *_sources(lead, events),
            ("Horário", place.clock(lead.occurred_at, now)),
            ("Evento", _told(lead)),
            ("Situação", _situation(lead)),
            ("Risco", f"{incident.score}/100, {LABELS[level].lower()}"),
        ),
        notes=tuple(notes),
        story=tuple(
            f"{place.clock(event.occurred_at, now)} {title(event.rule, event.zone_name, event.stage)}"
            for event in shown
        ),
    )


def about_video(event: BehaviorEvent, *, seconds: float, now: datetime, place: Place) -> Text:
    """Vai com o vídeo, em resposta ao alerta."""
    source = event.camera_name or event.sensor_name or ""
    test = "TESTE COM CÂMERA SIMULADA · " if event.is_simulation else ""
    return Text(
        mark="🎬",
        head=f"{test}VÍDEO DO ALERTA{place.head}",
        title=title(event.rule, event.zone_name, event.stage),
        fields=(
            ("Câmera", source),
            ("Horário", place.clock(event.occurred_at, now)),
            ("Duração", duration(seconds)),
        ),
    )


def reviewed(text: Text, incident: Incident, *, now: datetime, place: Place) -> Text:
    """O mesmo alerta, com o que alguém concluiu depois."""
    if incident.review not in REVIEWS:
        return replace(text, answer="")
    who = f" por {incident.reviewer}" if incident.reviewer else ""
    when = f" às {place.clock(incident.reviewed_at, now)}" if incident.reviewed_at else ""
    return replace(text, answer=f"Conferido{who}{when}: {REVIEWS[incident.review]}.")


# ---------------------------------------------------------------- avisos do sistema


def _named(items: Sequence[dict[str, Any]]) -> str:
    return listed([item["name"] for item in items])


def _cameras_off(d: dict[str, Any], place: Place, now: datetime) -> Text:
    items, many = d["items"], len(d["items"]) > 1
    since = min(datetime.fromisoformat(item["since"]) for item in items)
    reasons = {item["reason"] for item in items if item.get("reason")}
    fields = [("Câmeras" if many else "Câmera", _named(items)), ("Desde", place.clock(since, now))]
    if len(reasons) == 1:
        fields.append(("Motivo", reasons.pop()))
    return Text(
        _MARKS["suspect"], f"AVISO {NAME}{place.head}",
        f"{len(items)} câmeras estão sem imagem" if many else "Uma câmera está sem imagem",
        tuple(fields), ("Enquanto isso, nada é gravado nem analisado nela" + ("s." if many else "."),),
    )  # fmt: skip


def _cameras_on(d: dict[str, Any], place: Place, _: datetime) -> Text:
    items, many = d["items"], len(d["items"]) > 1
    longest = max(item["seconds"] for item in items)
    return Text(
        _GOOD, f"AVISO {NAME}{place.head}",
        f"{len(items)} câmeras voltaram" if many else "A câmera voltou",
        (("Câmeras" if many else "Câmera", _named(items)), ("Tempo sem imagem", duration(longest))),
    )  # fmt: skip


_STORAGE = {
    "stopped": (
        "critical", "A gravação parou: o disco está cheio",
        "Libere espaço no servidor. A gravação volta sozinha quando houver folga.",
    ),
    "full": (
        "suspect", "O disco está cheio",
        "Não há gravação antiga que possa ser apagada. Libere trechos protegidos ou apague outros arquivos.",
    ),
    "recycling": (
        "attention", "O disco chegou ao limite",
        "As gravações mais antigas são apagadas antes do prazo. Diminua o prazo ou use um disco maior.",
    ),
}  # fmt: skip


def _storage(d: dict[str, Any], place: Place, now: datetime) -> Text:
    if d["code"] == "ok":
        return Text(_GOOD, f"AVISO {NAME}{place.head}", "O disco voltou a ter espaço e a gravação continua")
    level, name, advice = _STORAGE[d["code"]]
    fields = (("Horário", place.clock(datetime.fromisoformat(d["since"]), now)),)
    if d.get("percent"):
        fields = (*fields, ("Ocupado", f"{round(d['percent'])} %"))
    return Text(_MARKS[cast(Level, level)], f"AVISO {NAME}{place.head}", name, fields, (advice,))


# O que deixa de acontecer quando cada serviço para.
_MISSED = {
    "recorder": "Nenhuma câmera está sendo gravada.",
    "vision": "As câmeras continuam gravando, mas ninguém está analisando as imagens.",
    "engine": "As câmeras continuam gravando, mas nenhum acontecimento novo é registrado.",
    "go2rtc": "Nenhuma câmera tem imagem, nem ao vivo nem na gravação.",
    "cameras": "As quedas das câmeras não são percebidas.",
    "integrations": "Os sensores físicos não são lidos.",
    "home_assistant": "Os sensores físicos não são lidos. Os de fumaça e de gás não avisam por aqui.",
    "api": "O painel não abre.",
}


def _service_off(d: dict[str, Any], place: Place, now: datetime) -> Text:
    items, many = d["items"], len(d["items"]) > 1
    missed = [_MISSED[item["service"]] for item in items if item["service"] in _MISSED]
    since = min(datetime.fromisoformat(item["since"]) for item in items)
    return Text(
        _MARKS["critical"] if missed else _MARKS["suspect"], f"AVISO {NAME}{place.head}",
        "Partes do sistema pararam" if many else "Uma parte do sistema parou",
        (("Partes" if many else "Parte", _named(items)), ("Desde", place.clock(since, now))),
        (*missed, "O sistema tenta religar sozinho. Se continuar parado, reinicie o servidor."),
    )  # fmt: skip


def _service_on(d: dict[str, Any], place: Place, _: datetime) -> Text:
    items, many = d["items"], len(d["items"]) > 1
    return Text(
        _GOOD, f"AVISO {NAME}{place.head}",
        "O sistema voltou a funcionar por inteiro" if d.get("all") else "Uma parte do sistema voltou",
        (("Partes" if many else "Parte", _named(items)),
         ("Tempo parado", duration(max(item["seconds"] for item in items)))),
    )  # fmt: skip


def _server_back(d: dict[str, Any], place: Place, now: datetime) -> Text:
    start, end = datetime.fromisoformat(d["since"]), datetime.fromisoformat(d["until"])
    return Text(
        _MARKS["suspect"], f"AVISO {NAME}{place.head}", "O sistema ficou parado e voltou",
        (("Parou", place.clock(start, now)), ("Voltou", place.clock(end, now)),
         ("Tempo parado", duration((end - start).total_seconds()))),
        ("Nesse tempo, nada foi gravado nem analisado. Falta de energia e reinício do servidor causam isto.",),
    )  # fmt: skip


def _flood(d: dict[str, Any], place: Place, _: datetime) -> Text:
    return Text(
        _MARKS["attention"], f"AVISO {NAME}{place.head}", "Muitos alertas em pouco tempo", (),
        (f"Você já recebeu {d['count']} na última hora. Até isso passar, só os críticos continuam chegando. "
         "Os outros ficam no painel.",),
    )  # fmt: skip


def _late(d: dict[str, Any], place: Place, now: datetime) -> Text:
    """Depois de horas sem internet, um resumo no lugar de dezenas de mensagens."""
    items = d["items"]
    first, last = (datetime.fromisoformat(items[index]["at"]) for index in (0, -1))
    worst = sorted(items, key=lambda item: -item["score"])[:5]
    return Text(
        _MARKS["suspect"], f"ALERTAS ATRASADOS {NAME}{place.head}",
        f"{len(items)} incidentes não puderam ser avisados na hora",
        (("Entre", f"{place.clock(first, now)} e {place.clock(last, now)}"),),
        ("O servidor estava sem contato com o aplicativo de mensagens. Veja todos no painel.",),
        tuple(
            f"{place.clock(datetime.fromisoformat(item['at']), now)} {item['title']} ({item['score']}/100)"
            for item in worst
        ),
    )  # fmt: skip


def _test(d: dict[str, Any], place: Place, _: datetime) -> Text:
    about = f"Os alertas de “{place.name}” chegam aqui."
    photo = f" A foto é da câmera “{d['camera']}”, agora." if d.get("camera") else ""
    return Text(_GOOD, f"TESTE {NAME}", "Funcionou", (), (about + photo,))


_NOTICES: dict[str, Callable[[dict[str, Any], Place, datetime], Text]] = {
    "cameras_off": _cameras_off, "cameras_on": _cameras_on, "storage": _storage, "service_off": _service_off,
    "service_on": _service_on, "server_back": _server_back, "flood": _flood, "late": _late, "test": _test,
}  # fmt: skip


def about_system(details: dict[str, Any], *, now: datetime, place: Place) -> Text:
    """``details["about"]`` diz do que se trata."""
    return _NOTICES[details["about"]](details, place, now)


# ---------------------------------------------------------------- formatos


def length(text: str) -> int:
    """Como o Telegram conta: em unidades de UTF-16. Um desenho vale dois."""
    return len(text.encode("utf-16-le")) // 2


def _write(text: Text, strong: Callable[[str], str], safe: Callable[[str], str], link: str) -> str:
    lines = [f"{text.mark} {strong(text.head)}", "", strong(text.title)]
    if text.fields:
        lines += ["", *(f"{strong(f'{name}:')} {safe(_short(value))}" for name, value in text.fields if value)]
    if text.notes:
        lines += ["", *map(safe, text.notes)]
    if text.story:
        lines += ["", strong("Antes disso" if text.mark != _GOOD else "Mais"), *map(safe, text.story)]
    if text.answer:
        lines += ["", strong(text.answer)]
    if link:
        lines += ["", link]
    return "\n".join(lines)


def _short(value: str) -> str:
    return shorten(value, _LONGEST_VALUE, placeholder="…")


def _fitted(text: Text, limit: int, write: Callable[[Text], str], plain: Callable[[Text], str]) -> str:
    """Corta o que veio antes, do mais antigo para o mais novo, até caber."""
    while length(plain(text)) > limit and text.story:
        text = replace(text, story=text.story[1:])
    while length(plain(text)) > limit and text.notes:
        text = replace(text, notes=text.notes[:-1])
    return write(text)


def plain(text: Text, link: str = "") -> str:
    """Sem formatação: é o que fica no registro."""
    return _write(text, str, str, link)


def telegram(text: Text, limit: int = 4096) -> str:
    def write(value: Text) -> str:
        return _write(
            value, lambda part: f"<b>{escape(part, quote=False)}</b>", lambda p: escape(p, quote=False), ""
        )

    return _fitted(text, limit, write, plain)


def whatsapp(text: Text, limit: int = 4096, link: str = "") -> str:
    def write(value: Text) -> str:
        return _write(value, lambda part: f"*{part.replace('*', '')}*", str, link)

    return _fitted(text, limit, write, write)


def parameters(text: Text, count: int) -> list[str]:
    """Os pedaços que entram em um modelo aprovado do WhatsApp, que não aceita quebra de linha nem espaço sobrando.

    Com cinco: título, onde, quando, o que houve e o risco. Com três, só os primeiros. Com dois, o título e o resto.
    """
    found = dict(text.fields)
    notes = " ".join(text.notes)
    if count == 2:
        rest = " ".join(f"{name}: {value.rstrip('.')}." for name, value in text.fields if value)
        values, sizes = [text.title, f"{rest} {notes}"], _TWO_PARTS
    else:
        where = next((value for name, value in text.fields if name.startswith(("Câmera", "Sensor"))), "")
        event = f"{found.get('Evento', '')} {notes}"
        values, sizes = [text.title, where, found.get("Horário", ""), event, found.get("Risco", "")], _FIVE_PARTS
    return [
        shorten(value, size, placeholder="…") or "não informado"
        for value, size in zip(values[:count], sizes, strict=False)
    ]


def link_to(panel_url: str, incident_id: uuid.UUID | None) -> str:
    if not panel_url:
        return ""
    return f"{panel_url}/incidentes/{incident_id}" if incident_id else panel_url
