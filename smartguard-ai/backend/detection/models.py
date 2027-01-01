"""Modelos de IA disponíveis. Cada um é um arquivo ONNX acompanhado de uma ficha ``.json``.

A ficha diz de onde o modelo veio, sob qual licença e o que conhece. Trocar de modelo é trocar os dois arquivos:
nenhum código muda.
"""

import hashlib
import json
import logging
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from backend.detection.catalog import KINDS

logger = logging.getLogger(__name__)

# Como interpretar a saída. "yolo" aponta objetos (``backend.detection.yolo``) e "environment" diz onde há fogo,
# fumaça e água (``backend.environmental.model``).
Family = Literal["yolo", "environment"]


class ModelCard(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]{0,59}$")
    title: str
    family: Family
    file: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*\.onnx$")
    sha256: str
    license: str
    source: str
    labels: list[str]
    stride: int = Field(default=32, ge=1, le=128)
    # Ordem para escolha automática: o mais leve primeiro.
    size: int = 0


class Model:
    def __init__(self, card: ModelCard, path: Path) -> None:
        self.card = card
        self.path = path

    def verify(self) -> None:
        """Um arquivo cortado ou trocado é recusado, em vez de produzir detecções erradas em silêncio."""
        digest = hashlib.sha256()
        with self.path.open("rb") as file:
            while block := file.read(1 << 20):
                digest.update(block)
        if digest.hexdigest() != self.card.sha256:
            raise ValueError(f"O arquivo do modelo {self.card.name} não confere com a ficha dele")

    @property
    def known(self) -> dict[int, str]:
        """Posição na saída do modelo e objeto correspondente, só para o que o sistema usa."""
        return {index: label for index, label in enumerate(self.card.labels) if label in KINDS}


def available(*folders: Path, family: Family = "yolo") -> dict[str, Model]:
    """Modelos instalados, do mais leve para o mais pesado. Uma ficha com defeito é ignorada com aviso."""
    found: dict[str, Model] = {}
    for folder in folders:
        for card_path in sorted(folder.glob("*.json")) if folder.is_dir() else ():
            try:
                card = ModelCard.model_validate(json.loads(card_path.read_text("utf-8")))
            except (OSError, ValueError, ValidationError) as exc:
                logger.warning("Ficha de modelo ignorada (%s): %s", card_path.name, exc)
                continue
            if card.family != family:
                continue
            path = folder / card.file
            if path.is_file():
                found[card.name] = Model(card, path)
            else:
                logger.warning("O modelo %s não tem o arquivo %s", card.name, card.file)
    return dict(sorted(found.items(), key=lambda item: (item[1].card.size, item[0])))
