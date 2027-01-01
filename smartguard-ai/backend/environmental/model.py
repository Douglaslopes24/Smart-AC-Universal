"""O modelo que procura fogo, fumaça e água em uma imagem. Só o serviço ``vision`` usa isto."""

import cv2
import numpy as np

from backend.detection.models import Model
from backend.detection.runtime import Runtime
from backend.environmental.catalog import HAZARDS


class HazardModel:
    def __init__(self, model: Model, runtime: Runtime) -> None:
        self.model = model
        self.runtime = runtime
        # Um modelo pode trazer os perigos em outra ordem, ou conhecer só alguns deles.
        labels = model.card.labels
        self._places = [labels.index(hazard) if hazard in labels else None for hazard in HAZARDS]
        if all(place is None for place in self._places):
            raise ValueError("O modelo não conhece fogo, fumaça nem água")

    def examine(self, image: np.ndarray) -> np.ndarray:
        """``image`` em RGB. Devolve a certeza de 0 a 1 por perigo, na ordem de ``HAZARDS``, linha e coluna."""
        stride = self.model.card.stride
        height, width = (max(stride, round(side / stride) * stride) for side in image.shape[:2])
        if (height, width) != image.shape[:2]:
            image = cv2.resize(image, (width, height), interpolation=cv2.INTER_AREA)
        output = self.runtime.run(cv2.dnn.blobFromImage(image, 1 / 255))[0]
        empty = np.zeros(output.shape[1:], output.dtype)
        return np.stack([empty if place is None else output[place] for place in self._places])
