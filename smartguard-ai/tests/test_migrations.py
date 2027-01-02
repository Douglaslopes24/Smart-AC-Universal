"""As migrations precisam subir, descer e corresponder exatamente aos modelos."""

import os
import subprocess

import asyncpg
import pytest

from tests.conftest import ROOT

pytestmark = pytest.mark.integration


async def test_upgrade_downgrade_and_match_models(settings, services):
    admin_url = services["database"].replace("postgresql+asyncpg", "postgresql")
    base, _, name = admin_url.rpartition("/")
    connection = await asyncpg.connect(admin_url)
    try:
        await connection.execute(f'DROP DATABASE IF EXISTS "{name}_mig"')
        await connection.execute(f'CREATE DATABASE "{name}_mig"')
        env = {**os.environ, "SMARTGUARD_DATABASE_URL": f"{base}/{name}_mig"}

        def alembic(*args: str) -> str:
            result = subprocess.run(["alembic", *args], cwd=ROOT, env=env, capture_output=True, text=True)
            assert result.returncode == 0, result.stdout + result.stderr
            return result.stdout

        alembic("upgrade", "head")
        assert "No new upgrade operations detected" in alembic("check")
        alembic("downgrade", "base")
        alembic("upgrade", "head")
    finally:
        await connection.execute(f'DROP DATABASE IF EXISTS "{name}_mig" WITH (FORCE)')
        await connection.close()
