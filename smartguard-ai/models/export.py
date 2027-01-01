"""Prepara os modelos de detecção: converte para ONNX, confere e escreve a ficha de cada um.

Roda dentro da imagem oficial da Ultralytics, durante a construção do serviço de análise:

    python export.py <pasta de saída> yolo26n [yolo26s yolo26m]

O ``yolo26n`` já vem na imagem. Os maiores são baixados do endereço oficial da Ultralytics.
"""

import hashlib
import json
import shutil
import sys
from pathlib import Path

import numpy as np
import onnxruntime
import ultralytics
from PIL import Image
from ultralytics import YOLO

MODELS = {"yolo26n": ("YOLO26 nano", 1), "yolo26s": ("YOLO26 pequeno", 2), "yolo26m": ("YOLO26 médio", 3)}
STRIDE = 32


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check(path: Path, labels: list[str]) -> None:
    """A foto de demonstração da Ultralytics tem quatro pessoas e um ônibus. Sem isso, a conversão falhou."""
    photo = Image.open(Path(ultralytics.__file__).parent / "assets" / "bus.jpg").convert("RGB")
    scale = 640 / max(photo.size)
    size = tuple(int(side * scale) // STRIDE * STRIDE for side in photo.size)
    image = np.asarray(photo.resize(size), np.float32).transpose(2, 0, 1)[None] / 255
    session = onnxruntime.InferenceSession(str(path), providers=["CPUExecutionProvider"])
    output = session.run(None, {session.get_inputs()[0].name: image})[0][0]
    if output.shape[0] != 4 + len(labels):
        raise SystemExit(f"{path.name}: formato de saída inesperado {output.shape}")
    for label in ("person", "bus"):
        score = float(output[4 + labels.index(label)].max())
        if score < 0.6:
            raise SystemExit(f"{path.name}: não reconheceu '{label}' na foto de teste (certeza {score:.2f})")


def main() -> None:
    folder = Path(sys.argv[1])
    folder.mkdir(parents=True, exist_ok=True)
    for name in sys.argv[2:]:
        title, size = MODELS[name]
        model = YOLO(f"{name}.pt")
        original = digest(Path(f"{name}.pt"))
        labels = [model.names[index] for index in range(len(model.names))]
        # Tamanho livre: cada câmera é analisada na proporção dela.
        exported = Path(model.export(format="onnx", dynamic=True, simplify=True, verbose=False))
        target = folder / f"{name}.onnx"
        shutil.move(exported, target)
        check(target, labels)
        card = {
            "name": name,
            "title": title,
            "family": "yolo",
            "file": target.name,
            "sha256": digest(target),
            "license": "AGPL-3.0",
            "source": f"Ultralytics {ultralytics.__version__}, {name}.pt (sha256 {original[:16]})",
            "labels": labels,
            "stride": STRIDE,
            "size": size,
        }
        (folder / f"{name}.json").write_text(json.dumps(card, ensure_ascii=False, indent=1), "utf-8")
        print(f"{name}: {target.stat().st_size / 1e6:.1f} MB, conferido")


if __name__ == "__main__":
    main()
