"""Ambiente de testes com PostgreSQL e Redis reais.

Sem ``TEST_DATABASE_URL`` e ``TEST_REDIS_URL``, sobe contêineres descartáveis pelo Docker.
"""

import asyncio
import os
import secrets
import shutil
import socket
import subprocess
import time
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import httpx
import pytest

from tests.broker import Broker

ROOT = Path(__file__).resolve().parent.parent
CONTAINER_PREFIX = f"sgtest-{os.getpid()}"


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _docker(*args: str) -> str:
    return subprocess.run(["docker", *args], check=True, capture_output=True, text=True).stdout.strip()


def _wait(check, seconds: float = 40) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(0.2)
    raise RuntimeError("O serviço de teste não respondeu a tempo")


@pytest.fixture(scope="session")
def services() -> Iterator[dict[str, str]]:
    urls = {"database": os.environ.get("TEST_DATABASE_URL", ""), "redis": os.environ.get("TEST_REDIS_URL", "")}
    started: list[str] = []
    if not all(urls.values()) and not shutil.which("docker"):
        pytest.skip("Testes de integração precisam de Docker ou de TEST_DATABASE_URL e TEST_REDIS_URL")
    try:
        if not urls["database"]:
            port, name = _free_port(), f"{CONTAINER_PREFIX}-pg"
            _docker(
                "run", "-d", "--rm", "--name", name, "-e", "POSTGRES_PASSWORD=test", "-e", "POSTGRES_USER=test",
                "-e", "POSTGRES_DB=test", "-p", f"127.0.0.1:{port}:5432", "--tmpfs", "/var/lib/postgresql",
                "postgres:18-alpine", "-c", "fsync=off", "-c", "full_page_writes=off",
            )  # fmt: skip
            started.append(name)
            # Conexão por TCP: durante a criação do banco, a imagem só atende pelo socket local.
            _wait(
                lambda: (
                    subprocess.run(
                        ["docker", "exec", name, "pg_isready", "-h", "127.0.0.1", "-U", "test"], capture_output=True
                    ).returncode
                    == 0
                )
            )
            urls["database"] = f"postgresql://test:test@127.0.0.1:{port}/test"
        if not urls["redis"]:
            port, name = _free_port(), f"{CONTAINER_PREFIX}-redis"
            _docker("run", "-d", "--rm", "--name", name, "-p", f"127.0.0.1:{port}:6379", "redis:8-alpine")
            started.append(name)
            _wait(
                lambda: (
                    "PONG"
                    in subprocess.run(
                        ["docker", "exec", name, "redis-cli", "ping"], capture_output=True, text=True
                    ).stdout
                )
            )
            urls["redis"] = f"redis://127.0.0.1:{port}/0"
        yield urls
    finally:
        for name in started:
            subprocess.run(["docker", "rm", "-f", name], capture_output=True)


@pytest.fixture(scope="session")
def broker(tmp_path_factory) -> Iterator[Broker]:
    """O servidor MQTT de verdade, com a configuração do próprio projeto."""
    if not shutil.which("docker"):
        pytest.skip("Estes testes precisam de Docker")
    found = Broker(f"{CONTAINER_PREFIX}-mqtt", tmp_path_factory.mktemp("mqtt"), _free_port(), _free_port())
    try:
        found.create()
        _wait(found.ready)
        yield found
    finally:
        found.remove()


@pytest.fixture(scope="session")
def settings(services, tmp_path_factory):
    os.environ.update(
        SMARTGUARD_ENVIRONMENT="test",
        SMARTGUARD_DATABASE_URL=services["database"],
        SMARTGUARD_REDIS_URL=services["redis"],
        SMARTGUARD_SECRET_KEY=secrets.token_hex(32),
        SMARTGUARD_DATA_DIR=str(tmp_path_factory.mktemp("data")),
        SMARTGUARD_COOKIE_SECURE="false",
        SMARTGUARD_LOG_FORMAT="text",
    )
    from backend.core.config import get_settings
    from backend.core.crypto import reset_key_cache

    get_settings.cache_clear()
    reset_key_cache()
    subprocess.run(["alembic", "upgrade", "head"], cwd=ROOT, check=True, capture_output=True, env=os.environ)
    return get_settings()


@pytest.fixture
async def clean(settings) -> None:
    """Banco e Redis vazios antes de cada teste."""
    from sqlalchemy import text

    import backend.database.models  # noqa: F401  registra as tabelas
    from backend.core.bus import create_redis
    from backend.database.base import Base
    from backend.database.session import Database

    database, redis = Database(settings, pool_size=1), create_redis(settings.redis_url)
    async with database.session() as session:
        names = ", ".join(table.name for table in Base.metadata.sorted_tables)
        await session.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))
    await redis.flushdb()
    await redis.aclose()
    await database.close()


@pytest.fixture
async def app(settings, clean):
    from backend.api.app import create_app

    application = create_app(settings)
    async with application.router.lifespan_context(application):
        yield application


class Browser(httpx.AsyncClient):
    """Cliente que se comporta como o painel: guarda o cookie e envia o token anti-CSRF."""

    def signed(self, payload: dict) -> dict:
        self.headers["x-csrf-token"] = payload["csrf"]
        return payload

    async def login(self, username: str, password: str, **extra) -> httpx.Response:
        response = await self.post("/api/v1/auth/login", json={"username": username, "password": password, **extra})
        if response.status_code == 200:
            self.signed(response.json())
        return response


@pytest.fixture
async def new_browser(app) -> AsyncIterator:
    opened: list[Browser] = []

    def factory(ip: str = "192.168.0.10") -> Browser:
        client = Browser(
            transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 5000), raise_app_exceptions=False),
            base_url="http://painel.local",
            headers={"x-real-ip": ip},
        )
        opened.append(client)
        return client

    yield factory
    await asyncio.gather(*(client.aclose() for client in opened))


ADMIN = {"username": "dono", "full_name": "Pessoa Responsável", "password": "porteira-azul-77"}


@pytest.fixture
async def admin(app, new_browser):
    """Navegador já autenticado como administrador, criado pelo assistente real."""
    from backend.auth.setup import SETUP_KEY

    browser = new_browser()
    code = await app.state.redis.get(SETUP_KEY)
    response = await browser.post(
        "/api/v1/setup",
        json={"setup_code": code, "site_name": "Casa de Teste", "timezone": "America/Sao_Paulo", **ADMIN},
    )
    assert response.status_code == 201, response.text
    browser.signed(response.json())
    return browser


@pytest.fixture
async def live_server(app) -> AsyncIterator[str]:
    """Servidor HTTP de verdade, para WebSocket e testes de rede."""
    import uvicorn

    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, lifespan="off", log_config=None))
    running = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.02)
    yield f"127.0.0.1:{port}"
    server.should_exit = True
    await running
