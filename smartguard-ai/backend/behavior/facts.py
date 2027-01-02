"""O que se sabe de cada um em cena: onde pisa, em que zonas está e desde quando, se corre, se vai e volta.

Aqui só há medidas. Quem decide se uma medida interessa são as regras (``rules``). Tudo é guardado em formato
simples, para que o serviço continue de onde estava depois de uma parada.
"""

from dataclasses import dataclass, field
from statistics import median

from backend.behavior.climb import Climb
from backend.behavior.ledger import Ledger, Who
from backend.behavior.measure import Measure, Spot
from backend.behavior.policy import ZonePlan
from backend.zones.catalog import Side
from backend.zones.geometry import crossed, inside, nearest

# Quem não se afasta mais do que isto do lugar, em alturas do próprio corpo, está parado.
_STILL_RADIUS = 0.5
# Trecho mínimo de uma ida ou de uma volta, em metros e em alturas do corpo. O segundo descarta o tremor de quem
# está longe, em que poucos pontos da imagem já são metros.
_LEG_METERS = 2.0
_LEG_BODIES = 0.6
# Saiu de verdade: ficou fora por este tempo e se afastou, ou só ficou fora por muito tempo.
_LEFT_SECONDS = 4.0
LEFT_METERS = 1.5
_LEFT_ANYWAY = 15.0
_MAX_TIMES = 30
# Trecho mínimo para falar em direção, em alturas do corpo.
DIRECTION_BODIES = 0.7
# Quem fica este tempo do outro lado da linha passou por ela, mesmo sem se afastar.
_BEYOND_SECONDS = 2.0
_RECENT_SECONDS = 5.0


@dataclass(slots=True)
class Presence:
    """Alguém e uma área."""

    # Primeira vez seguida dentro. Vira entrada depois do tempo mínimo.
    first: float
    seen: float
    origin: Spot
    version: str
    entered: float | None = None
    # Passagem em que estava quando entrou. O rastreador pode ter perdido a pessoa e dado outra a ela.
    track: str = ""
    # Maior distância da zona desde a última vez dentro, em metros.
    away: float = 0.0
    # Começo de cada estada, contando a atual.
    visits: list[float] = field(default_factory=list)


@dataclass(slots=True)
class Passage:
    """Alguém que esteve em uma zona e saiu. Lembrada por alguns minutos, para contar quem volta."""

    subject: str
    entered: float
    left: float
    look: str | None
    # Para onde foi, em graus na imagem. Vazio se quase não saiu do lugar.
    way: float | None


@dataclass(slots=True)
class Crossing:
    at: float
    side: Side


@dataclass(slots=True)
class LineState:
    version: str
    # Saldo de passagens ainda não confirmadas pela distância da linha.
    net: int = 0
    crossed_at: float = 0.0
    last: Crossing | None = None


@dataclass(slots=True)
class Legs:
    """Idas e vindas. ``start`` é de onde saiu e ``far`` o ponto mais longe a que chegou desde então."""

    start: Spot
    far: Spot
    turns: list[float] = field(default_factory=list)


@dataclass(slots=True)
class Subject:
    """Alguém ou algo em cena. Um número temporário: não diz quem é, e acaba quando sai de vista."""

    # Identificador da passagem em que apareceu. Continua o mesmo se o rastreador o perde por instantes.
    id: str
    track: str
    number: int
    kind: str
    group: str
    since: float
    # Onde apareceu e onde está agora.
    start: Spot
    spot: Spot
    box: list[float]
    # Última mensagem em que constava em cena, visível ou não.
    seen: float
    anchor: Spot
    legs: Legs
    # Últimos segundos: (velocidade em metros por segundo, lugar).
    recent: list[tuple[float, Spot]] = field(default_factory=list)
    moved: bool = False
    zones: dict[str, Presence] = field(default_factory=dict)
    lines: dict[str, LineState] = field(default_factory=dict)
    # Zona de entrada usada, se usou uma.
    came_by: str | None = None
    # Cores da roupa, quando foi bem visto. Ver ``likeness``.
    look: str | None = None
    climb: Climb = field(default_factory=Climb)
    ledger: Ledger = field(default_factory=Ledger)

    @classmethod
    def arrive(cls, track: dict, group: str, at: float) -> "Subject":
        spot = Spot.of(at, track)
        return cls(
            id=track["id"], track=track["id"], number=track["n"], kind=track["kind"], group=group,
            since=track["since"] / 1000, start=spot, spot=spot, box=track["box"], seen=at, anchor=spot,
            legs=Legs(spot, spot),
        )  # fmt: skip

    @property
    def who(self) -> Who:
        return Who(self.id, self.kind, self.since, self.box)

    @property
    def still(self) -> float:
        """Há quantos segundos está no mesmo lugar."""
        return self.spot.at - self.anchor.at

    def present(self, zone: ZonePlan) -> Presence | None:
        """A estada atual em uma área, se já passou do tempo mínimo."""
        presence = self.zones.get(zone.id)
        return presence if presence is not None and presence.entered is not None else None

    def passage(self, zone_id: str, measure: Measure) -> Passage:
        """Como a estada em uma área será lembrada."""
        presence = self.zones[zone_id]
        assert presence.entered is not None
        way = None
        if measure.bodies(presence.origin, self.spot) >= DIRECTION_BODIES:
            way = measure.direction(presence.origin, self.spot)
        return Passage(self.id, presence.entered, presence.seen, self.look, way)

    def move(self, track: dict, at: float, measure: Measure) -> Spot:
        """Registra uma nova posição e devolve a anterior."""
        before, self.spot, self.box = self.spot, Spot.of(at, track), track["box"]
        recent = (item for item in self.recent if at - item[1].at <= _RECENT_SECONDS)
        self.recent = [*recent, (track["speed"], self.spot)]
        if _apart_at_middle(self.anchor, self.spot, measure) > _STILL_RADIUS:
            self.anchor = self.spot
            self.moved = True
        self._walk(measure)
        # Com as pernas escondidas, o lugar dos pés é um cálculo, e não uma medida.
        if self.group == "person" and "foot" not in track:
            self.climb.step(self.spot, measure)
        return before

    def sprint(self, limit: float) -> tuple[float, Spot]:
        """Velocidade típica e ponto de partida do trecho, até agora, em que não desceu do limite."""
        speeds, start = [0.0], self.spot
        for speed, spot in reversed(self.recent):
            if speed < limit:
                break
            speeds.append(speed)
            start = spot
        return median(speeds[1:] or speeds), start

    def _walk(self, measure: Measure) -> None:
        legs, spot = self.legs, self.spot
        reached = measure.meters(legs.start, legs.far, self.kind)
        now = measure.meters(legs.start, spot, self.kind)
        if now >= reached:
            legs.far = spot
            return
        back = measure.meters(legs.far, spot, self.kind)
        enough = min(reached, back) >= _LEG_METERS and now < reached - 0.5 * _LEG_METERS
        if enough and min(measure.bodies(legs.start, legs.far), measure.bodies(legs.far, spot)) >= _LEG_BODIES:
            legs.turns = [*legs.turns[-_MAX_TIMES + 1 :], spot.at]
            legs.start, legs.far = legs.far, spot

    # ------------------------------------------------------------ áreas

    def enter(self, zone: ZonePlan, measure: Measure) -> bool:
        """Atualiza a estada em uma área. Verdadeiro quando ela começa."""
        if zone.id in self.zones and self.zones[zone.id].version != zone.version:
            del self.zones[zone.id]
        spot, presence = self.spot, self.zones.get(zone.id)
        if inside((spot.x, spot.y), zone.points):
            if presence is None:
                presence = self.zones[zone.id] = Presence(spot.at, spot.at, spot, zone.version)
            elif presence.entered is None and spot.at - presence.seen > 1.0:
                presence.first, presence.origin = spot.at, spot
            presence.seen, presence.away = spot.at, 0.0
            if presence.entered is None and spot.at - presence.first >= zone.tuning.enter:
                presence.entered, presence.track = presence.first, self.track
                presence.visits = [*presence.visits[-_MAX_TIMES + 1 :], presence.first]
                if zone.kind == "entry":
                    self.came_by = zone.name
                return True
        elif presence is not None and presence.entered is not None:
            presence.away = max(presence.away, self.away_from(zone, measure))
        return False

    def away_from(self, zone: ZonePlan, measure: Measure) -> float:
        """Metros até a borda de uma área, para quem está fora dela."""
        edge = nearest((self.spot.x, self.spot.y), (*zone.points, zone.points[0]), measure.aspect)
        return measure.to_point(self.spot, edge, self.kind)

    def gone_from(self, zone_id: str, at: float) -> float | None:
        """Último instante na área, quando a saída é certa. A estada termina aqui."""
        presence = self.zones.get(zone_id)
        if presence is None or presence.entered is None:
            return None
        outside = at - presence.seen
        if outside < _LEFT_SECONDS or (presence.away < LEFT_METERS and outside < _LEFT_ANYWAY):
            return None
        presence.entered, presence.first = None, at
        return presence.seen

    # ------------------------------------------------------------ linhas

    def cross(self, zone: ZonePlan, before: Spot, measure: Measure) -> Crossing | None:
        """Passou por uma linha? Só vale depois de se afastar dela, ou de ficar do outro lado por um tempo.

        Sem isso, o tremor da caixa de quem para em cima da linha viraria dezenas de passagens.
        """
        state = self.lines.get(zone.id)
        if state is None or state.version != zone.version:
            state = self.lines[zone.id] = LineState(zone.version)
        spot = self.spot
        step = crossed((before.x, before.y), (spot.x, spot.y), zone.points)
        if step:
            state.net = max(-1, min(1, state.net + step))
            state.crossed_at = spot.at
        if not state.net:
            return None
        closest = nearest((spot.x, spot.y), zone.points, measure.aspect)
        settled = spot.at - state.crossed_at >= _BEYOND_SECONDS
        margin = zone.tuning.margin * (0.35 if settled else 1)
        if measure.bodies(spot, Spot(spot.at, *closest, spot.height)) < margin:
            return None
        state.last = Crossing(state.crossed_at, "ab" if state.net > 0 else "ba")
        state.net = 0
        return state.last


def _apart_at_middle(a: Spot, b: Spot, measure: Measure) -> float:
    """Distância entre os centros do corpo: os pés somem atrás de um carro e o centro quase não muda."""
    middle_a = Spot(a.at, a.x, a.y - a.height / 2, a.height)
    middle_b = Spot(b.at, b.x, b.y - b.height / 2, b.height)
    return measure.bodies(middle_a, middle_b)
