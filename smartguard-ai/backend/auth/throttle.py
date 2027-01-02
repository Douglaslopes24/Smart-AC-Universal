"""Bloqueio progressivo de tentativas de login, por usuário e por endereço de rede."""

from redis.asyncio import Redis

# A partir da quinta falha: 30 s, 1 min, 2 min... até 15 min.
_FREE_ATTEMPTS = 4
_BASE_SECONDS = 30
_MAX_SECONDS = 900
_WINDOW_SECONDS = 3600
# Um mesmo endereço pode errar mais vezes, porque várias pessoas podem compartilhar a rede.
_IP_FREE_ATTEMPTS = 19


class LoginThrottle:
    def __init__(self, redis: Redis) -> None:
        self.redis = redis

    @staticmethod
    def _keys(username: str, ip: str) -> list[tuple[str, int]]:
        # O par usuário+endereço impede que um atacante bloqueie a conta do dono a partir de outra máquina.
        return [(f"sg:login:u:{username}:{ip}", _FREE_ATTEMPTS), (f"sg:login:ip:{ip}", _IP_FREE_ATTEMPTS)]

    async def retry_after(self, username: str, ip: str) -> int:
        """Segundos que faltam para liberar uma nova tentativa. Zero quando está liberado."""
        waits = [await self.redis.ttl(f"{key}:lock") for key, _ in self._keys(username, ip)]
        return max(0, *waits)

    async def failure(self, username: str, ip: str) -> None:
        for key, free in self._keys(username, ip):
            count = await self.redis.incr(key)
            await self.redis.expire(key, _WINDOW_SECONDS)
            if count > free:
                seconds = min(_BASE_SECONDS * 2 ** min(count - free - 1, 10), _MAX_SECONDS)
                await self.redis.set(f"{key}:lock", "1", ex=seconds)

    async def success(self, username: str, ip: str) -> None:
        key = f"sg:login:u:{username}:{ip}"
        await self.redis.delete(key, f"{key}:lock")
