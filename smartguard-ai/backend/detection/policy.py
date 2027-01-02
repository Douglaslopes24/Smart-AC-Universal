"""O que procurar em cada câmera, com que detalhe e quantas vezes por segundo."""

from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

from pydantic import Field, field_validator

from backend.cameras import options
from backend.cameras.options import CameraOptions, camera_options
from backend.cameras.sources import Kind, best_source, camera_sources
from backend.database.models import Camera
from backend.detection.catalog import GROUPS, Group, kinds_of
from backend.system.settings import Section, section

Detail = Literal["light", "normal", "high"]
Device = Literal["auto", "cpu", "intel", "nvidia"]
# Quem analisa a câmera. Nunca os dois ao mesmo tempo.
Engine = Literal["native", "frigate"]

# Maior lado da imagem analisada. Mais pixels enxergam mais longe e custam mais processador.
LONGEST: dict[Detail, int] = {"light": 416, "normal": 640, "high": 960}
# Certeza mínima para começar a acompanhar um objeto.
START_SCORE = {"low": 0.6, "normal": 0.45, "high": 0.3}
_DEFAULT_OBJECTS: tuple[Group, ...] = ("person", "vehicle", "motorcycle", "bicycle", "animal")


@section("detection")
class DetectionSettings(Section):
    enabled: bool = True
    # Nome do modelo instalado. "auto" usa o mais leve, que serve para qualquer computador.
    model: str = Field(default="auto", max_length=60)
    device: Device = "auto"
    # Por quantos dias guardar quem e o que passou em cada câmera, com foto.
    history_days: int = Field(default=30, ge=1, le=365)


@camera_options("detection")
class CameraDetection(CameraOptions):
    enabled: bool = True
    engine: Engine = "native"
    # Objetos soltos (mochila, mala) ficam fora do padrão: geram muitas detecções sem interesse.
    objects: list[Group] = Field(default=list(_DEFAULT_OBJECTS), min_length=1)
    sensitivity: Literal["low", "normal", "high"] = "normal"
    detail: Detail = "normal"
    fps: int = Field(default=5, ge=1, le=15)

    @field_validator("objects")
    @classmethod
    def _ordered(cls, value: list[Group]) -> list[Group]:
        """Sempre na mesma ordem e sem repetição, para que a comparação com o padrão funcione."""
        return [group for group in GROUPS if group in value]


@dataclass(frozen=True, slots=True)
class WatchPlan:
    """O que muda aqui obriga a recomeçar a análise da câmera."""

    camera_id: UUID
    address: str
    # Vazio quando a câmera só é observada pelo ambiente.
    kinds: frozenset[str]
    start_score: float
    longest: int
    # Largura dividida por altura da cena de verdade.
    aspect: float
    fps: int
    # De quantas em quantas imagens o FFmpeg entrega uma. Alivia câmeras com 25 ou 30 por segundo.
    step: int
    # Imagem grande pede mais de uma linha de execução para ser aberta a tempo.
    threads: int
    # Segundos que cada imagem espera pela seguinte antes de poder ser aberta.
    held: float = 0.0
    engine: Engine = "native"


def choose_stream(streams: dict[str, Any], detail: Detail) -> Kind:
    """A análise detalhada só compensa com uma imagem grande o bastante. As outras usam a secundária."""
    if detail != "high":
        return "sub"
    width = (streams.get("sub") or {}).get("width") or 0
    return "sub" if width >= 0.9 * LONGEST["high"] else "main"


def plan_for(camera: Camera, rtsp_url: str) -> WatchPlan | None:
    """``None`` quando a câmera está desligada ou não deve ser analisada."""
    own = options.read(camera, "detection", CameraDetection)
    if not camera.enabled or not own.enabled:
        return None
    return _plan(
        camera, rtsp_url, detail=own.detail, fps=own.fps, kinds=kinds_of(own.objects),
        start_score=START_SCORE[own.sensitivity], engine=own.engine,
    )  # fmt: skip


def lookout_plan(camera: Camera, rtsp_url: str) -> WatchPlan:
    """Só para observar o ambiente, sem procurar objetos: poucas imagens por segundo bastam."""
    return _plan(camera, rtsp_url, detail="normal", fps=2, kinds=frozenset(), start_score=1.0, engine="native")


def _plan(
    camera: Camera, rtsp_url: str, *, detail: Detail, fps: int, kinds: frozenset[str], start_score: float,
    engine: Engine,
) -> WatchPlan:  # fmt: skip
    sources = camera_sources(camera)
    kind: Kind = choose_stream(camera.streams, detail)
    source = best_source(sources, kind)
    used = camera.streams.get(kind if kind in sources else "main") or {}
    main = camera.streams.get("main") or used
    width, height = main.get("width"), main.get("height")
    sent = used.get("fps") or 0
    # O vídeo não avisa onde uma imagem termina: isso só se sabe quando a seguinte começa. Com imagens fora de ordem
    # ("quadros B"), ela ainda espera as que passam na frente.
    waiting = 1 + (used.get("reorder") or 0)
    return WatchPlan(
        camera_id=camera.id,
        address=f"{rtsp_url}/{source.name}?video",
        kinds=kinds,
        start_score=start_score,
        longest=LONGEST[detail],
        # Muitos DVRs enviam a imagem secundária espremida (704x480). A proporção certa é a da principal.
        aspect=round(width / height, 3) if width and height else round(16 / 9, 3),
        fps=fps,
        # Metade do que daria: à noite muitas câmeras diminuem sozinhas a quantidade de imagens.
        step=max(1, int(sent // (2 * fps))),
        threads=1 if (used.get("width") or 0) <= 1280 else 2,
        # Arredondado, para que uma pequena variação na medida da câmera não recomece a análise.
        held=round(waiting / sent, 2) if sent >= 1 else 0.0,
        engine=engine,
    )
