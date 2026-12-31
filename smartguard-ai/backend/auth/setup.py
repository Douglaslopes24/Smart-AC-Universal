"""Primeiro acesso: um código exibido no servidor prova que a pessoa é a responsável pela instalação."""

import hmac
import logging
import secrets

from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.auth.service import count_users
from backend.core.config import Settings

logger = logging.getLogger(__name__)

SETUP_KEY = "sg:setup:code"
_SETUP_LOCK = 7_341_902_656
# Sem caracteres que se confundem na leitura (0/O, 1/I/L).
_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def _normalize(code: str) -> str:
    return "".join(ch for ch in code.upper() if ch.isalnum())


async def prepare(session: AsyncSession, redis: Redis, settings: Settings) -> None:
    """Na inicialização, mostra o código enquanto nenhum usuário existe."""
    if await count_users(session):
        await redis.delete(SETUP_KEY)
        return
    if settings.setup_code:
        logger.warning("Nenhum usuário cadastrado. Use o código de configuração definido na instalação.")
        return
    raw = "".join(secrets.choice(_ALPHABET) for _ in range(12))
    await redis.set(SETUP_KEY, "-".join(raw[i : i + 4] for i in range(0, 12, 4)), nx=True)
    code = await redis.get(SETUP_KEY)
    logger.warning("Código de configuração inicial: %s", code, extra={"_no_forward": True})


async def code_matches(redis: Redis, settings: Settings, provided: str) -> bool:
    expected = settings.setup_code.get_secret_value() if settings.setup_code else await redis.get(SETUP_KEY)
    if not expected:
        return False
    return hmac.compare_digest(_normalize(expected).encode(), _normalize(provided).encode())


async def lock(session: AsyncSession) -> bool:
    """Trava a criação do primeiro administrador. Devolve ``False`` se ele já existe."""
    await session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _SETUP_LOCK})
    return await count_users(session) == 0
