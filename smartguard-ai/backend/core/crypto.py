"""Criptografia de segredos guardados no banco e assinaturas internas.

Todas as chaves derivam de ``SMARTGUARD_SECRET_KEY`` por HKDF, uma por finalidade. Perder essa chave
significa ter que digitar de novo as senhas das câmeras e os tokens das integrações.
"""

import base64
import hashlib
import hmac
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from backend.core.config import get_settings


class SecretUnreadableError(RuntimeError):
    """O segredo foi gravado com outra chave mestra."""


@lru_cache
def _derive(purpose: str) -> bytes:
    master = get_settings().secret_key.get_secret_value().encode()
    return HKDF(algorithm=SHA256(), length=32, salt=b"smartguard-ai", info=purpose.encode()).derive(master)


def encrypt(value: str, purpose: str = "field") -> str:
    return Fernet(base64.urlsafe_b64encode(_derive(purpose))).encrypt(value.encode()).decode()


def decrypt(token: str, purpose: str = "field") -> str:
    try:
        return Fernet(base64.urlsafe_b64encode(_derive(purpose))).decrypt(token.encode()).decode()
    except InvalidToken as exc:
        raise SecretUnreadableError(
            "Não foi possível abrir um segredo salvo. A SMARTGUARD_SECRET_KEY mudou desde a gravação."
        ) from exc


def sign(message: str, purpose: str) -> str:
    return hmac.new(_derive(purpose), message.encode(), hashlib.sha256).hexdigest()


def verify_signature(message: str, signature: str, purpose: str) -> bool:
    return hmac.compare_digest(sign(message, purpose), signature)


def token_hash(token: str) -> str:
    """Hash para tokens aleatórios longos. Senhas humanas usam Argon2, em ``backend.auth.passwords``."""
    return hashlib.sha256(token.encode()).hexdigest()


def reset_key_cache() -> None:
    _derive.cache_clear()
