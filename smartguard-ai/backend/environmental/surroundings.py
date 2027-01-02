"""O ambiente inteiro: as câmeras que observam fogo, fumaça e água, os sensores físicos, e quem confirma quem."""

import json
import logging
from collections.abc import Iterable, Iterator
from dataclasses import dataclass

from pydantic import TypeAdapter, ValidationError

from backend.behavior.ledger import Change
from backend.environmental import scene, sensors
from backend.environmental.catalog import SENSOR_KINDS, Hazard
from backend.environmental.policy import PlacePlan, SensorPlan
from backend.environmental.scene import CameraSurroundings, Witness
from backend.environmental.sensors import SensorWatch

logger = logging.getLogger(__name__)

# Fogo e fumaça contam a mesma história. Água, só com água.
_RELATED: dict[Hazard, frozenset[Hazard]] = {
    "fire": frozenset({"fire", "smoke"}), "smoke": frozenset({"fire", "smoke"}), "water": frozenset({"water"}),
}  # fmt: skip
_CAMERA, _SENSOR = "e:", "s:"
_camera_memory: TypeAdapter[scene.Memory] = TypeAdapter(scene.Memory)
_sensor_memory: TypeAdapter[sensors.Memory] = TypeAdapter(sensors.Memory)


@dataclass(frozen=True, slots=True)
class Notice:
    """Algo que mudou, e de quem é. Um sensor pode não ter câmera por perto."""

    change: Change
    camera_id: str | None
    sensor_id: str | None = None


class Surroundings:
    def __init__(self) -> None:
        self.cameras: dict[str, CameraSurroundings] = {}
        self.sensors: dict[str, SensorWatch] = {}
        self.window = 600.0
        # Quem mudou desde a última cópia guardada, como nas chaves de ``dump``.
        self.changed: set[str] = set()
        self._troubled: set[str] = set()

    # ------------------------------------------------------------ cadastro

    def replace(self, cameras: Iterable[PlacePlan], watches: Iterable[SensorPlan]) -> Iterator[Notice]:
        """Aplica o cadastro novo. O que deixou de ser observado termina."""
        plans, wanted = {plan.id: plan for plan in cameras if plan.watch}, {plan.id: plan for plan in watches}
        for camera_id in [*self.cameras]:
            if camera_id not in plans:
                for change in self.cameras.pop(camera_id).silence():
                    yield Notice(change, camera_id)
                self.changed.add(_CAMERA + camera_id)
        for camera_id, plan in plans.items():
            if camera_id in self.cameras:
                self.cameras[camera_id].plan = plan
            else:
                self.cameras[camera_id] = CameraSurroundings(plan)
        for sensor_id in [*self.sensors]:
            if sensor_id not in wanted or wanted[sensor_id].kind != self.sensors[sensor_id].plan.kind:
                gone = self.sensors.pop(sensor_id)
                for change in gone.memory.ledger.finish():
                    yield Notice(change, gone.plan.camera_id, sensor_id)
                self.changed.add(_SENSOR + sensor_id)
        for sensor_id, plan_ in wanted.items():
            if sensor_id in self.sensors:
                self.sensors[sensor_id].plan = plan_
            else:
                self.sensors[sensor_id] = SensorWatch(plan_)

    # ------------------------------------------------------------ notícias

    def hear(self, fields: dict[str, str]) -> Iterator[Notice]:
        """Uma mensagem de ``state.STREAM``: ``c`` é uma câmera e ``s`` é um sensor."""
        camera_id, sensor_id = fields.get("c", ""), fields.get("s", "")
        try:
            if camera_id in self.cameras:
                place = self.cameras[camera_id]
                message = json.loads(fields["d"])
                self.changed.add(_CAMERA + camera_id)
                for change in place.hear(message, lambda hazard, at: self._others(place, hazard, at)):
                    yield Notice(change, camera_id)
            elif sensor_id in self.sensors:
                watch = self.sensors[sensor_id]
                message = json.loads(fields["d"])
                self.changed.add(_SENSOR + sensor_id)
                for change in watch.hear(message, self._filmed(watch, message["at"] / 1000)):
                    yield Notice(change, watch.plan.camera_id, sensor_id)
        except Exception:
            # Uma mensagem estragada não pode parar a análise das outras.
            name = camera_id or sensor_id
            if name not in self._troubled:
                self._troubled.add(name)
                logger.exception("A notícia do ambiente de %s não pôde ser lida", name)
            return
        self._troubled.discard(camera_id or sensor_id)

    def tick(self, now: float) -> Iterator[Notice]:
        """O tempo passa mesmo sem notícia: um sensor só fala quando muda, e uma câmera pode cair."""
        for sensor_id, watch in self.sensors.items():
            if watch.memory.on:
                self.changed.add(_SENSOR + sensor_id)
                for change in watch.settle(now, self._filmed(watch, now)):
                    yield Notice(change, watch.plan.camera_id, sensor_id)
        for camera_id, place in self.cameras.items():
            if place.memory.heard and now - place.memory.heard > scene.SILENCE:
                for change in place.silence():
                    self.changed.add(_CAMERA + camera_id)
                    yield Notice(change, camera_id)

    def underway(self) -> Iterator[Notice]:
        for camera_id, place in self.cameras.items():
            for change in place.underway():
                yield Notice(change, camera_id)
        for sensor_id, watch in self.sensors.items():
            for change in watch.underway():
                yield Notice(change, watch.plan.camera_id, sensor_id)

    # ------------------------------------------------------------ quem confirma quem

    def _others(self, place: CameraSurroundings, hazard: Hazard, at: float) -> list[Witness]:
        """Sensores e câmeras do mesmo lugar que perceberam o mesmo perigo há pouco."""
        since, here = at - self.window, place.plan.environment_id
        found = [
            Witness("sensor", watch.plan.name, watch.plan.level)
            for watch in self.sensors.values()
            if hazard in SENSOR_KINDS[watch.plan.kind].confirms and watch.active_since(since)
            and (watch.plan.linked_id == place.plan.id or (here and watch.plan.environment_id == here))
        ]  # fmt: skip
        found += [
            Witness("camera", other.plan.name)
            for other in self.cameras.values()
            if other is not place and here and other.plan.environment_id == here
            and other.saw(_RELATED[hazard], since)
        ]  # fmt: skip
        return found

    def _filmed(self, watch: SensorWatch, at: float) -> list[Witness]:
        """Câmeras que viram, no lugar do sensor, o que ele detectou."""
        here, confirms = watch.plan.environment_id, SENSOR_KINDS[watch.plan.kind].confirms
        return [
            Witness("camera", place.plan.name)
            for place in self.cameras.values()
            if (watch.plan.linked_id == place.plan.id or (here and place.plan.environment_id == here))
            and place.saw(confirms, at - self.window)
        ]  # fmt: skip

    # ------------------------------------------------------------ memória

    def dump(self, names: Iterable[str]) -> dict[str, str]:
        """O que guardar de cada um. Quem não existe mais fica de fora."""
        found = {}
        for name in names:
            kind, item_id = name[:2], name[2:]
            if kind == _CAMERA and item_id in self.cameras:
                found[name] = _camera_memory.dump_json(self.cameras[item_id].memory).decode()
            elif kind == _SENSOR and item_id in self.sensors:
                found[name] = _sensor_memory.dump_json(self.sensors[item_id].memory).decode()
        return found

    @staticmethod
    def owns(name: str) -> bool:
        return name[:2] in (_CAMERA, _SENSOR)

    def restore(self, name: str, raw: str) -> None:
        # Regravada na próxima cópia, para o que não serve mais não ficar para trás.
        self.changed.add(name)
        kind, item_id = name[:2], name[2:]
        try:
            if kind == _CAMERA and item_id in self.cameras:
                self.cameras[item_id].memory = _camera_memory.validate_json(raw)
            elif kind == _SENSOR and item_id in self.sensors:
                self.sensors[item_id].memory = _sensor_memory.validate_json(raw)
        except ValidationError:
            logger.warning("A memória do ambiente de %s é de outra versão e foi descartada", item_id)
