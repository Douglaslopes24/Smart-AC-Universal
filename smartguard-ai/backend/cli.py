"""Comandos de manutenção: ``python -m backend.cli <comando>``."""

import argparse
import asyncio
import getpass
import secrets
import sys
from pathlib import Path

from sqlalchemy import select

from backend.auth import audit, service
from backend.auth.passwords import WeakPasswordError
from backend.auth.permissions import Role
from backend.auth.setup import SETUP_KEY
from backend.core.bus import create_redis
from backend.core.config import get_settings
from backend.core.logging import setup_logging
from backend.database.models import User
from backend.database.session import Database
from backend.system.certs import ensure_certificates
from backend.system.heartbeat import is_alive

ROOT = Path(__file__).resolve().parent.parent


def migrate(_: argparse.Namespace) -> int:
    from alembic import command
    from alembic.config import Config

    command.upgrade(Config(str(ROOT / "alembic.ini")), "head")
    print("Banco de dados atualizado.")
    return 0


def initialize(args: argparse.Namespace) -> int:
    """Roda antes dos outros serviços: pastas, certificados e banco. Pode ser repetido sem efeito colateral."""
    settings = get_settings()
    setup_logging("init", settings.log_level, settings.log_format)
    for folder in (settings.recordings_dir, settings.clips_dir, settings.snapshots_dir):
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except PermissionError:
            print(
                f"Sem permissão para gravar em {settings.data_dir}. No servidor, execute: "
                "sudo chown -R 10001:10001 <pasta das gravações>",
                file=sys.stderr,
            )
            return 1
    ensure_certificates(settings.certs_dir, settings.certificate_hosts)
    return migrate(args)


async def _reset_password(username: str, password: str | None) -> int:
    database = Database(get_settings(), pool_size=1)
    try:
        async with database.session() as session:
            user = await session.scalar(select(User).where(User.username == username.strip().lower()))
            if user is None:
                names = ", ".join(await session.scalars(select(User.username).order_by(User.username)))
                print(f"Usuário não encontrado. Existentes: {names or 'nenhum'}", file=sys.stderr)
                return 1
            generated = password is None
            password = password or "-".join(secrets.token_hex(3) for _ in range(3))
            await service.set_password(session, user, password, must_change=generated)
            user.is_active = True
            await service.close_all_sessions(session, user.id)
            audit.record(session, "user.password_reset", username="(servidor)", entity="user", entity_id=user.id)
        if generated:
            print(f"Senha provisória de {user.username}: {password}\nEla deve ser trocada no próximo acesso.")
        else:
            print("Senha alterada.")
        return 0
    except WeakPasswordError as exc:
        print(exc, file=sys.stderr)
        return 1
    finally:
        await database.close()


def reset_password(args: argparse.Namespace) -> int:
    password = getpass.getpass("Nova senha: ") if args.ask else None
    return asyncio.run(_reset_password(args.username, password))


async def _create_admin(username: str, full_name: str, password: str) -> int:
    database = Database(get_settings(), pool_size=1)
    try:
        async with database.session() as session:
            user = await service.create_user(
                session, username=username, full_name=full_name, password=password, role=Role.ADMIN
            )
            audit.record(session, "user.created", username="(servidor)", entity="user", entity_id=user.id)
        print(f"Administrador {user.username} criado.")
        return 0
    except (WeakPasswordError, service.AuthError) as exc:
        print(exc, file=sys.stderr)
        return 1
    finally:
        await database.close()


def create_admin(args: argparse.Namespace) -> int:
    return asyncio.run(_create_admin(args.username, args.full_name, getpass.getpass("Senha: ")))


async def _setup_code() -> int:
    settings = get_settings()
    if settings.setup_code:
        print("O código é o que está em SMARTGUARD_SETUP_CODE, no arquivo .env.")
        return 0
    redis = create_redis(settings.redis_url)
    try:
        code = await redis.get(SETUP_KEY)
    finally:
        await redis.aclose()
    if code is None:
        print("O primeiro acesso já foi feito. Para recuperar uma conta: reset-password <usuário>")
        return 1
    print(code)
    return 0


def setup_code(_: argparse.Namespace) -> int:
    return asyncio.run(_setup_code())


def home_assistant(_: argparse.Namespace) -> int:
    """A senha só aparece aqui, para quem tem acesso ao servidor. O painel não a mostra."""
    settings = get_settings()
    if settings.mqtt_ha_password is None:
        print("Falta a senha MQTT_HA_PASSWORD no arquivo .env.", file=sys.stderr)
        return 1
    print("No Home Assistant: Configurações, Dispositivos e serviços, Adicionar integração, MQTT.")
    print("Servidor: o endereço deste computador na rede")
    print(f"Porta:    {settings.mqtt_public_port}")
    print(f"Usuário:  {settings.mqtt_ha_user}")
    print(f"Senha:    {settings.mqtt_ha_password.get_secret_value()}")
    return 0


def healthcheck(args: argparse.Namespace) -> int:
    """Usado pelo Docker para saber se um serviço de segundo plano está vivo."""

    async def check() -> bool:
        redis = create_redis(get_settings().redis_url)
        try:
            return await is_alive(redis, args.service)
        finally:
            await redis.aclose()

    try:
        return 0 if asyncio.run(check()) else 1
    except Exception:
        return 1


def main() -> int:
    parser = argparse.ArgumentParser(prog="smartguard", description="Manutenção do SmartGuard AI")
    commands = parser.add_subparsers(required=True, metavar="comando")

    commands.add_parser("init", help="prepara pastas, certificados e banco").set_defaults(run=initialize)
    commands.add_parser("migrate", help="cria ou atualiza as tabelas do banco").set_defaults(run=migrate)

    commands.add_parser("setup-code", help="mostra o código do primeiro acesso").set_defaults(run=setup_code)

    reset = commands.add_parser("reset-password", help="recupera o acesso de um usuário")
    reset.add_argument("username")
    reset.add_argument("--ask", action="store_true", help="digitar a senha em vez de gerar uma provisória")
    reset.set_defaults(run=reset_password)

    admin = commands.add_parser("create-admin", help="cria um administrador sem usar o navegador")
    admin.add_argument("username")
    admin.add_argument("full_name")
    admin.set_defaults(run=create_admin)

    commands.add_parser(
        "home-assistant", help="mostra como ligar o Home Assistant ao servidor MQTT, com a senha"
    ).set_defaults(run=home_assistant)

    health = commands.add_parser("healthcheck", help="verifica se um serviço está ativo")
    health.add_argument("service")
    health.set_defaults(run=healthcheck)

    args = parser.parse_args()
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
