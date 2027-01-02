"""Frigate no lugar do motor próprio, nas câmeras em que isso foi escolhido.

O SmartGuard escreve a configuração do Frigate a partir do cadastro e recebe por MQTT o que ele vê. Cada objeto vira
uma passagem igual às do motor próprio. Duas diferenças: o Frigate só avisa quando algo importante muda no objeto, e
por isso a posição chega em intervalos maiores, e a foto é pedida a ele.

O Frigate não grava nada: a gravação é do SmartGuard, e ligar as duas ocuparia o disco em dobro.
"""

import asyncio
import json
import logging
import math
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import yaml

from backend.core.clock import utcnow
from backend.core.config import Settings
from backend.core.ids import named_uuid7
from backend.core.mqtt import MqttLink, MqttServer
from backend.detection.catalog import KINDS
from backend.detection.policy import WatchPlan
from backend.detection.visits import Box, Scene, Visits
from backend.tracking.ground import Ground
from backend.zones.ignored import Ignored

logger = logging.getLogger(__name__)

PREFIX = "frigate"
NOT_INSTALLED = "O Frigate não está instalado neste servidor. Escolha o motor do SmartGuard nos ajustes da câmera."
_STATS_SECONDS = 15
# O Frigate demora para ligar. Depois de pedir que reinicie, espera antes de pedir de novo.
_RESTART_SECONDS = 120
# Sem notícia por este tempo, o Frigate é dado como parado.
_SILENT_SECONDS = 90
# Um objeto em movimento fica sem notícia por alguns segundos. Depois disso a posição dele já não é a mesma.
_FRESH_SECONDS = 2.0
_PHOTO_BYTES = 2_000_000
_OVERLOADED = 0.35


def frame_size(plan: WatchPlan) -> tuple[int, int]:
    """Tamanho da imagem analisada, em múltiplos de 8."""
    width, height = (plan.longest, plan.longest / plan.aspect)
    if plan.aspect < 1:
        width, height = plan.longest * plan.aspect, plan.longest
    return max(64, round(width / 8) * 8), max(64, round(height / 8) * 8)


def configuration(base: dict[str, Any], plans: Iterable[WatchPlan], settings: Settings) -> dict[str, Any]:
    """``base`` é a parte que depende do equipamento (``config/frigate/base.yml``)."""
    cameras = {}
    for plan in sorted(plans, key=lambda item: str(item.camera_id)):
        width, height = frame_size(plan)
        # A mesma escala do motor próprio. No Frigate, a certeza de cada imagem e a mediana delas são separadas.
        score = {"min_score": round(plan.start_score, 2), "threshold": round(plan.start_score + 0.2, 2)}
        cameras[str(plan.camera_id)] = {
            "ffmpeg": {"inputs": [{"path": plan.address, "roles": ["detect"]}]},
            "detect": {"enabled": True, "width": width, "height": height, "fps": plan.fps},
            "objects": {"track": sorted(plan.kinds), "filters": {kind: score for kind in sorted(plan.kinds)}},
        }
    mqtt: dict[str, Any] = {"host": settings.mqtt_host, "port": settings.mqtt_port}
    if settings.mqtt_password:
        # A senha vem do ambiente do Frigate e não fica escrita no arquivo.
        mqtt |= {"user": settings.mqtt_user, "password": "{FRIGATE_MQTT_PASSWORD}"}
    mqtt |= {"topic_prefix": PREFIX, "client_id": PREFIX, "stats_interval": _STATS_SECONDS}
    return {**base, "mqtt": mqtt, "cameras": cameras}


@dataclass(slots=True)
class Tracked:
    """Objeto acompanhado pelo Frigate, na forma que ``Visits`` entende."""

    id: UUID
    number: int
    kind: str
    group: str
    first_at: float
    last_at: float
    score: float
    box: Box
    visible: bool = True
    still: bool = False
    early: list[tuple[float, Box]] = field(default_factory=list)
    # As notícias do Frigate não trazem a imagem: sem ela, não há roupa para comparar.
    look: None = None

    @property
    def seen_box(self) -> Box:
        return self.box


@dataclass(slots=True)
class News:
    tracks: list[Tracked]
    started: list[Tracked] = field(default_factory=list)
    ended: list[Tracked] = field(default_factory=list)


def _box(raw: Any) -> Box:
    left, top, right, bottom = (float(value) for value in raw)
    return left, top, max(1.0, right - left), max(1.0, bottom - top)


class FrigateWatch:
    """O mesmo papel de ``Watch``, com o Frigate fazendo a análise."""

    def __init__(
        self,
        plan: WatchPlan,
        name: str,
        engine: "Frigate",
        deliver: Callable[[Scene], None],
        *,
        first_number: int = 1,
        ground: Ground | None = None,
    ) -> None:
        self.plan, self.name, self.engine = plan, name, engine
        self.size = frame_size(plan)
        self.allowed = asyncio.Event()
        self.state, self.since = "starting", utcnow()
        self.detail: str | None = None
        self.next_number = first_number
        self.visits = Visits(plan.camera_id, self.size, deliver, ground=ground, engine="frigate")
        self._tracks: dict[str, Tracked] = {}
        self._numbers: dict[str, Any] = {}
        self._photos: dict[str, float] = {}
        # Pode ser trocado a qualquer momento, sem recomeçar nada no Frigate.
        self.ignored = Ignored()
        # Objetos que o Frigate acompanha e estão em uma zona ignorada.
        self._hidden: set[str] = set()
        self._at = 0.0
        engine.watches[str(plan.camera_id)] = self

    @property
    def counts(self) -> dict[str, int]:
        return self.visits.counts

    def _change(self, state: str, detail: str | None = None) -> None:
        if state != self.state:
            self.state, self.since = state, utcnow()
        self.detail = detail

    def refresh(self) -> None:
        """Chamado de poucos em poucos segundos: atualiza a situação e repete quem continua em cena."""
        self._numbers = stats = self.engine.stats.get(str(self.plan.camera_id)) or {}
        if not self.engine.online:
            self._leave()
            self._change("waiting", self.engine.problem)
        elif not stats:
            self._change("starting")
        elif not stats.get("camera_fps"):
            self._change("waiting", "O Frigate não está recebendo imagens desta câmera.")
        elif (stats.get("skipped_fps") or 0) / stats["camera_fps"] > _OVERLOADED:
            self._change("late", "O Frigate não está dando conta de todas as imagens desta câmera.")
        else:
            self._change("active")
        if self._tracks:
            now = time.time()
            # Quem está parado não gera notícia, e a zona pode ter sido desenhada ou ter entrado no horário agora.
            for event, track in [*self._tracks.items()]:
                if self._ignores(event, track.kind, track.box, now):
                    self._hide(event, now)
            for track in self._tracks.values():
                track.visible = track.still or now - track.last_at < _FRESH_SECONDS
                if track.still:
                    track.last_at = max(track.last_at, now)
            self._tell(News([*self._tracks.values()]), now)

    def public(self) -> dict[str, Any]:
        unreachable = self.state == "waiting" and not self.allowed.is_set()
        working = self.state in ("active", "late")
        stats = self._numbers
        return {
            "state": self.state, "since": self.since,
            "detail": "A câmera está sem conexão." if unreachable else self.detail,
            "fps": round(stats.get("camera_fps") or 0, 1) if working else None,
            "analysed": round(stats.get("process_fps") or 0, 1) if working else None,
            "ms": self.engine.milliseconds if working else None, "counts": self.counts,
        }  # fmt: skip

    def receive(self, change: str, after: dict[str, Any]) -> None:
        """Uma notícia sobre um objeto: apareceu, mudou ou saiu de cena."""
        event, kind = str(after["id"]), str(after["label"])
        if kind not in KINDS or kind not in self.plan.kinds or after.get("false_positive"):
            return
        ending = change == "end"
        track, news = self._tracks.get(event), News([])
        at = float(after["end_time"] if ending and after.get("end_time") else after["frame_time"])
        seen_at, box = float(after["frame_time"]), _box(after["box"])
        if self._ignores(event, kind, box, seen_at):
            self._hide(event, at)
            if ending:
                self._hidden.discard(event)
            return
        came_out = event in self._hidden
        self._hidden.discard(event)
        if track is None:
            if ending:
                return
            # Quem sai de uma zona ignorada chega agora. Por onde andou nela não é contado.
            began = seen_at if came_out else min(float(after["start_time"]), seen_at)
            track = self._tracks[event] = Tracked(
                named_uuid7(began, event), self.next_number, kind, KINDS[kind].group, began, seen_at, 0.0, box
            )
            self.next_number += 1
            track.early = [*(() if came_out else self._walked(after, box, box, 0.0, seen_at)), (seen_at, box)]
            news.started = [track]
        else:
            self.visits.walk(track.id, self._walked(after, track.box, box, track.last_at, seen_at))
        for other in self._tracks.values():
            other.visible = other is track or other.still
        track.box, track.last_at = box, max(track.last_at, seen_at)
        track.score = float(after.get("score") or 0)
        track.still = bool(after.get("stationary"))
        if ending:
            del self._tracks[event]
            self._photos.pop(event, None)
            news.ended = [track]
        else:
            self._ask_photo(event, after)
        news.tracks = [*self._tracks.values()]
        self._tell(news, at)

    def _ignores(self, event: str, kind: str, box: Box, at: float) -> bool:
        known = self._tracks.get(event)
        return self.ignored.covers(kind, self.visits.foot_of(box, known.id if known else None), at)

    def _hide(self, event: str, at: float) -> None:
        """Entrou em uma zona ignorada: para o SmartGuard, saiu de cena."""
        self._hidden.add(event)
        self._photos.pop(event, None)
        if track := self._tracks.pop(event, None):
            self._tell(News([*self._tracks.values()], ended=[track]), at)

    def _tell(self, news: News, at: float) -> None:
        self._at = max(self._at, at)  # as notícias de dois objetos podem chegar trocadas
        self.visits.update(news, self._at)

    def _walked(
        self, after: dict[str, Any], old: Box, new: Box, since: float, until: float
    ) -> list[tuple[float, Box]]:
        """Pontos do caminho entre duas notícias. O Frigate informa só onde os pés estavam."""
        width, height = self.size
        places = []
        for (x, y), seconds in after.get("path_data") or ():
            if since < seconds < until:
                part = (seconds - since) / (until - since) if since else 1.0
                size = [a + (b - a) * part for a, b in zip(old[2:], new[2:], strict=True)]
                places.append((seconds, (x * width - size[0] / 2, y * height - size[1], size[0], size[1])))
        return places

    def _ask_photo(self, event: str, after: dict[str, Any]) -> None:
        """Pede a foto quando o Frigate troca a melhor imagem do objeto."""
        best = after.get("snapshot_time") or (after.get("snapshot") or {}).get("frame_time") or 0.0
        if best > self._photos.get(event, 0.0):
            self._photos[event] = best
            self.engine.ask_photo(self, event)

    def set_photo(self, event: str, jpeg: bytes) -> None:
        if track := self._tracks.get(event):
            self.visits.set_photo(track.id, jpeg)

    def _leave(self) -> None:
        if self._tracks:
            self.visits.leave(self._tracks.values())
            self._tracks.clear()
            self._photos.clear()

    async def stop(self) -> None:
        self._leave()
        if self.engine.watches.get(str(self.plan.camera_id)) is self:
            del self.engine.watches[str(self.plan.camera_id)]


class Frigate:
    """A ligação com o Frigate: configuração, situação, notícias e fotos."""

    def __init__(self, settings: Settings, http: httpx.AsyncClient | None = None) -> None:
        self.settings = settings
        self.link = MqttLink(MqttServer.own(settings), "smartguard-vision")
        self.watches: dict[str, FrigateWatch] = {}
        self.stats: dict[str, Any] = {}
        self.version: str | None = None
        self.milliseconds: float | None = None
        self._broken = False
        self._plans: list[WatchPlan] | None = None
        self._available = False
        self._heard_at = -math.inf
        self._written_at = 0.0
        self._restarted_at = -math.inf
        self._http = http or httpx.AsyncClient(base_url=settings.frigate_url, timeout=5)
        self._wanted: asyncio.Queue[tuple[FrigateWatch, str]] = asyncio.Queue(maxsize=50)

    @property
    def online(self) -> bool:
        recent = time.monotonic() - self._heard_at < _SILENT_SECONDS
        return self.link.connected and self._available and recent

    @property
    def problem(self) -> str | None:
        if self._broken:
            return "A configuração do Frigate não pôde ser escrita. O registro do sistema tem os detalhes."
        if not self.link.connected:
            return "O servidor MQTT, que liga o sistema ao Frigate, não está respondendo."
        return None if self.online else "O Frigate não está respondendo. Ao ligar, ele leva cerca de um minuto."

    @property
    def file(self) -> Path:
        return self.settings.frigate_dir / "config.yml"

    async def run(self) -> None:
        topics = [f"{PREFIX}/available", f"{PREFIX}/events", f"{PREFIX}/stats"]
        async with asyncio.TaskGroup() as group:
            group.create_task(self.link.run(topics, self.receive))
            group.create_task(self._fetch_photos())

    async def close(self) -> None:
        await self._http.aclose()

    def public(self) -> dict[str, Any]:
        return {"online": self.online, "version": self.version}

    # ------------------------------------------------------------ configuração

    async def configure(self, plans: Iterable[WatchPlan]) -> None:
        """Escreve a configuração quando o cadastro muda e pede ao Frigate que a leia."""
        plans = list(plans)
        if plans == self._plans:
            return
        try:
            changed = await asyncio.to_thread(self._write, plans)
        except (OSError, yaml.YAMLError, ValueError) as exc:
            if not self._broken:
                logger.error("A configuração do Frigate não pôde ser escrita: %s", exc)
            self._broken = True
            return
        self._plans, self._broken = plans, False
        if changed:
            self._restarted_at = -math.inf
            await self._restart()

    def _write(self, plans: list[WatchPlan]) -> bool:
        base = yaml.safe_load(self.settings.frigate_base.read_text()) or {}
        if not isinstance(base, dict):
            raise ValueError("o arquivo base precisa ter o formato do Frigate")
        text = (
            "# Escrito pelo SmartGuard a partir do cadastro de câmeras. Mudanças feitas aqui são desfeitas.\n"
            "# O que depende do equipamento fica em config/frigate/base.yml.\n"
            + yaml.safe_dump(configuration(base, plans, self.settings), allow_unicode=True, sort_keys=False)
        )
        current = self.file.read_text() if self.file.exists() else None
        if current == text:
            self._written_at = self._written_at or self.file.stat().st_mtime
            return False
        part = self.file.with_suffix(".part")
        part.write_text(text)
        part.replace(self.file)
        self._written_at = time.time()
        return True

    async def _restart(self) -> None:
        """Sem conexão, nada se perde: ao ligar, o Frigate lê o arquivo novo."""
        if self.online and time.monotonic() - self._restarted_at > _RESTART_SECONDS:
            self._restarted_at = time.monotonic()
            logger.info("O cadastro mudou. Reiniciando o Frigate")
            await self.link.publish(f"{PREFIX}/restart", "")

    # ------------------------------------------------------------ notícias

    def receive(self, topic: str, payload: bytes, _stored: bool = False) -> None:
        self._heard_at = time.monotonic()
        match topic.removeprefix(f"{PREFIX}/"):
            case "available":
                self._available = payload == b"online"
                if not self._available:
                    self.stats = {}
            case "events":
                message = json.loads(payload)
                after = message["after"]
                if watch := self.watches.get(after.get("camera")):
                    watch.receive(message["type"], after)
            case "stats":
                self._learn_stats(json.loads(payload))

    def _learn_stats(self, stats: dict[str, Any]) -> None:
        self._available = True
        # As versões mais antigas põem cada câmera direto na raiz.
        self.stats = stats.get("cameras") or stats
        service = stats.get("service") or {}
        self.version = service.get("version")
        speeds = [item.get("inference_speed") or 0 for item in (stats.get("detectors") or {}).values()]
        self.milliseconds = round(max(speeds), 1) if speeds else None
        started = time.time() - float(service.get("uptime") or 0)
        if self._written_at and started < self._written_at - 1:
            # Ligou antes da última mudança e perdeu o pedido para reiniciar.
            self._retry = asyncio.create_task(self._restart())

    # ------------------------------------------------------------ fotos

    def ask_photo(self, watch: FrigateWatch, event: str) -> None:
        # Com a fila cheia, a foto fica para a próxima vez que o objeto mudar.
        if not self._wanted.full():
            self._wanted.put_nowait((watch, event))

    async def _fetch_photos(self) -> None:
        # As versões antigas chamam a altura de "h".
        query = {"crop": 1, "bbox": 0, "timestamp": 0, "h": 360, "height": 360, "quality": 84}
        while True:
            watch, event = await self._wanted.get()
            try:
                answer = await self._http.get(f"/api/events/{event}/snapshot.jpg", params=query)
            except httpx.HTTPError as exc:
                logger.debug("Foto não recebida do Frigate: %s", exc)
                continue
            jpeg = answer.content
            if answer.status_code == 200 and jpeg.startswith(b"\xff\xd8") and len(jpeg) < _PHOTO_BYTES:
                watch.set_photo(event, jpeg)
