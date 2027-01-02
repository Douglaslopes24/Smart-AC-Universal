"""A foto e o vídeo de exemplo que a Meta pede para aprovar os modelos do WhatsApp. São desenhos, não câmeras."""

from pathlib import Path

_HERE = Path(__file__).parent
SAMPLES: dict[str, Path] = {"photo": _HERE / "photo.jpg", "video": _HERE / "video.mp4"}
