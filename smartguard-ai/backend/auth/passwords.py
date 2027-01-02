"""Senhas de usuários com Argon2id."""

import asyncio

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

MIN_LENGTH = 10
MAX_LENGTH = 128

# 64 MiB, 3 passagens: cerca de 50 a 100 ms por verificação em um servidor comum.
_hasher = PasswordHasher(time_cost=3, memory_cost=64 * 1024, parallelism=2)
# Limita o uso de memória quando várias pessoas (ou um atacante) tentam entrar ao mesmo tempo.
_slots = asyncio.Semaphore(4)

_COMMON = {
    "1234567890", "12345678910", "0123456789", "senha12345", "senha123456", "admin12345", "administrador",
    "password12", "password123", "qwertyuiop", "smartguard", "smartguard1", "smartguard123", "brasil2024",
    "brasil2025", "brasil2026", "mudar12345", "abcd123456", "1q2w3e4r5t",
}  # fmt: skip


class WeakPasswordError(ValueError):
    pass


def check_strength(password: str, username: str = "") -> None:
    if len(password) < MIN_LENGTH:
        raise WeakPasswordError(f"A senha precisa ter pelo menos {MIN_LENGTH} caracteres.")
    if len(password) > MAX_LENGTH:
        raise WeakPasswordError(f"A senha pode ter no máximo {MAX_LENGTH} caracteres.")
    lowered = password.lower()
    if lowered in _COMMON or len(set(lowered)) < 5:
        raise WeakPasswordError("Essa senha é muito fácil de adivinhar. Escolha outra.")
    if len(username) >= 4 and username.lower() in lowered:
        raise WeakPasswordError("A senha não pode conter o nome de usuário.")


async def hash_password(password: str) -> str:
    async with _slots:
        return await asyncio.to_thread(_hasher.hash, password)


async def verify_password(password: str, password_hash: str) -> bool:
    def check() -> bool:
        try:
            return _hasher.verify(password_hash, password)
        except (VerificationError, InvalidHashError):
            return False

    async with _slots:
        return await asyncio.to_thread(check)


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


# Usado quando o usuário não existe, para que a resposta demore o mesmo tempo.
DUMMY_HASH = _hasher.hash("senha-inexistente-para-tempo-constante")
