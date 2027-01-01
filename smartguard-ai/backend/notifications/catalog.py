"""Por onde os alertas saem, e do que o próprio sistema avisa."""

from typing import Literal

Channel = Literal["telegram", "whatsapp"]
CHANNELS: dict[Channel, str] = {"telegram": "Telegram", "whatsapp": "WhatsApp"}

# O que pode dar errado com a própria vigilância.
Topic = Literal["cameras", "storage", "server"]
TOPICS: dict[Topic, str] = {
    "cameras": "Câmera sem imagem",
    "storage": "Disco cheio ou gravação parada",
    "server": "Serviço parado ou servidor desligado",
}
