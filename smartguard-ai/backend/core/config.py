"""Configuração do sistema, lida de variáveis de ambiente com prefixo ``SMARTGUARD_``."""

from functools import lru_cache
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_PLACEHOLDERS = ("troque", "change", "secret", "senha", "exemplo", "example")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SMARTGUARD_", extra="ignore")

    environment: Literal["production", "development", "test"] = "production"

    database_url: str
    database_pool_size: int = 10
    redis_url: str = "redis://redis:6379/0"

    # Chave mestra: dela derivam a criptografia de senhas de câmeras e as assinaturas.
    secret_key: SecretStr
    # Código exigido na criação do primeiro administrador. Sem ele, um é gerado e escrito no log.
    setup_code: SecretStr | None = None

    data_dir: Path = Path("/data")
    certs_dir: Path = Path("/certs")
    # Modelos de IA que vêm com o serviço de análise. Outros podem ser postos em "models", na pasta de dados.
    models_dir: Path = Path("/models")
    # Abertura do vídeo pela placa: "cuda" (NVIDIA), "vaapi" ou "qsv" (Intel e AMD). Vazio usa o processador.
    decoder: Literal["", "cuda", "vaapi", "qsv"] = ""
    # Nomes e endereços pelos quais o painel é acessado, separados por vírgula. Entram no certificado HTTPS.
    hostnames: str = ""
    timezone: str = "America/Sao_Paulo"

    go2rtc_api_url: str = "http://go2rtc:1984"
    go2rtc_rtsp_url: str = "rtsp://go2rtc:8554"
    # Conversa com o serviço de descoberta, que fica em outra rede, por um arquivo de socket.
    discovery_socket: Path = Path("/run/smartguard/discovery.sock")
    mqtt_host: str = "mqtt"
    mqtt_port: int = 1883
    mqtt_user: str = "smartguard"
    mqtt_password: SecretStr | None = None
    # Como o Home Assistant entra no mesmo servidor MQTT. A senha vem do arquivo .env.
    mqtt_ha_user: str = "homeassistant"
    mqtt_ha_password: SecretStr | None = None
    # A porta do servidor MQTT para quem está fora deste computador.
    mqtt_public_port: int = 1883

    # Para onde vão as mensagens. Outro endereço é um ambiente de testes, e as mensagens são marcadas assim.
    telegram_url: str = "https://api.telegram.org"
    whatsapp_url: str = "https://graph.facebook.com/v26.0"

    # Partes opcionais ligadas no Docker Compose, separadas por vírgula. Exemplo: "frigate".
    profiles: str = ""
    frigate_url: str = "http://frigate:5000"
    # Pasta de configuração do Frigate, escrita por este sistema, e a parte dela que depende do equipamento.
    frigate_dir: Path = Path("/frigate")
    frigate_base: Path = Path("/app/config/frigate/base.yml")

    # Endereços aceitos no cabeçalho Origin além do próprio servidor (somente desenvolvimento).
    allowed_origins: list[str] = []
    # Redes de proxies confiáveis para ler o IP real do cliente.
    trusted_proxies: list[str] = ["172.16.0.0/12", "10.0.0.0/8", "192.168.0.0/16", "127.0.0.0/8"]
    cookie_secure: bool = True
    session_hours: int = 12
    session_max_days: int = 30

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_format: Literal["json", "text"] = "json"

    @field_validator("secret_key")
    @classmethod
    def _strong_secret(cls, value: SecretStr) -> SecretStr:
        raw = value.get_secret_value()
        if len(raw) < 32:
            raise ValueError("SMARTGUARD_SECRET_KEY precisa ter pelo menos 32 caracteres")
        if any(word in raw.lower() for word in _PLACEHOLDERS) or len(set(raw)) < 10:
            raise ValueError("SMARTGUARD_SECRET_KEY parece um texto de exemplo. Gere com: openssl rand -hex 32")
        return value

    @field_validator("database_url")
    @classmethod
    def _async_driver(cls, value: str) -> str:
        if value.startswith("postgres://"):
            value = "postgresql://" + value.removeprefix("postgres://")
        if value.startswith("postgresql://"):
            value = "postgresql+asyncpg://" + value.removeprefix("postgresql://")
        if not value.startswith("postgresql+asyncpg://"):
            raise ValueError("SMARTGUARD_DATABASE_URL precisa apontar para um PostgreSQL")
        return value

    @field_validator("timezone")
    @classmethod
    def _known_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"Fuso horário desconhecido: {value}") from exc
        return value

    @property
    def frigate_installed(self) -> bool:
        return "frigate" in {name.strip() for name in self.profiles.split(",")}

    @property
    def certificate_hosts(self) -> list[str]:
        return [host.strip() for host in self.hostnames.split(",") if host.strip()]

    @property
    def recordings_dir(self) -> Path:
        return self.data_dir / "recordings"

    @property
    def clips_dir(self) -> Path:
        return self.data_dir / "clips"

    @property
    def snapshots_dir(self) -> Path:
        return self.data_dir / "snapshots"


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
