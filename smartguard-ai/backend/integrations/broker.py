"""A ligação por MQTT: o que foi escolhido no painel, e a que servidor isso leva."""

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, ValidationInfo, field_validator

from backend.core.config import Settings
from backend.core.crypto import decrypt, sign
from backend.core.hosts import check_host
from backend.core.mqtt import MqttServer
from backend.system.settings import tolerant

KEY = "mqtt"
PURPOSE = "integration.mqtt"

# Partes de um tópico. Sem maiúsculas nem acentos, que confundem quem digita em outro programa.
_TOPIC = re.compile(r"[a-z0-9_-]+(/[a-z0-9_-]+)*")


class MqttConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # "own" é o servidor que vem com este sistema. "other" é um que a pessoa já tem.
    broker: Literal["own", "other"] = "own"
    host: str = Field(default="", max_length=255, validate_default=True)
    port: int = Field(default=1883, ge=1, le=65535)
    user: str = Field(default="", max_length=120)
    tls: bool = False
    # Desligado, aceita um certificado que a própria pessoa criou.
    verify_tls: bool = True
    # O começo de todos os tópicos.
    prefix: str = Field(default="smartguard", max_length=60)
    # Onde o Home Assistant procura equipamentos novos.
    discovery_prefix: str = Field(default="homeassistant", max_length=60)
    # A foto do último alerta sai deste servidor. Há quem prefira que não.
    photo: bool = True

    @field_validator("host")
    @classmethod
    def _host(cls, value: str, info: ValidationInfo) -> str:
        if not value.strip():
            if info.data.get("broker") == "other":
                raise ValueError("Informe o endereço do servidor MQTT.")
            return ""
        return check_host(value, "um servidor MQTT")

    @field_validator("user")
    @classmethod
    def _user(cls, value: str) -> str:
        return value.strip()

    @field_validator("prefix", "discovery_prefix")
    @classmethod
    def _topic(cls, value: str) -> str:
        value = value.strip().strip("/")
        if not _TOPIC.fullmatch(value):
            raise ValueError("Use só letras minúsculas sem acento, números, hífen e sublinhado.")
        return value

    @field_validator("prefix", "discovery_prefix")
    @classmethod
    def _apart(cls, value: str, info: ValidationInfo) -> str:
        """Misturar os tópicos de dois programas faz um apagar os do outro."""
        other = "homeassistant" if info.field_name == "prefix" else str(info.data.get("prefix")).partition("/")[0]
        if value.partition("/")[0] in ("frigate", other):
            raise ValueError("Este começo de tópico já é usado para outra coisa. Escolha outro.")
        return value


def node() -> str:
    """Identifica esta instalação no Home Assistant. Não muda com reinício nem com restauração de backup."""
    return f"smartguard_{sign('home-assistant', 'mqtt.node')[:10]}"


def read(stored: dict[str, Any]) -> MqttConfig:
    try:
        return tolerant(MqttConfig, stored)
    except ValidationError:
        return MqttConfig()


def server_of(config: MqttConfig, secret: str | None, settings: Settings) -> MqttServer:
    """Levanta ``SecretUnreadableError`` se a senha salva não puder ser lida."""
    if config.broker == "own":
        return MqttServer.own(settings)
    password = decrypt(secret, PURPOSE) if secret else None
    return MqttServer(config.host, config.port, config.user or None, password, config.tls, config.verify_tls)
