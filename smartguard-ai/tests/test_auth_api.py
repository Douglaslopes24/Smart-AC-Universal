import asyncio

import pytest
from sqlalchemy import select, text

from backend.auth.setup import SETUP_KEY
from backend.database.models import AuditLog, UserSession
from tests.conftest import ADMIN

pytestmark = pytest.mark.integration


async def _setup_payload(app, **changes):
    code = await app.state.redis.get(SETUP_KEY)
    return {"setup_code": code, "site_name": "Casa", "timezone": "America/Sao_Paulo", **ADMIN, **changes}


async def test_first_run_creates_the_only_admin(app, new_browser):
    browser = new_browser()
    assert (await browser.get("/api/v1/setup/status")).json() == {"needs_setup": True}
    response = await browser.post("/api/v1/setup", json=await _setup_payload(app))
    assert response.status_code == 201
    body = response.json()
    assert body["user"]["role"] == "admin"
    assert body["site_name"] == "Casa"
    assert "password_hash" not in response.text and ADMIN["password"] not in response.text
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert (await browser.get("/api/v1/setup/status")).json() == {"needs_setup": False}
    assert await app.state.redis.get(SETUP_KEY) is None


async def test_setup_cannot_run_twice_even_in_parallel(app, new_browser):
    first, second = new_browser("192.168.0.21"), new_browser("192.168.0.22")
    payload = await _setup_payload(app)
    results = await asyncio.gather(
        first.post("/api/v1/setup", json=payload),
        second.post("/api/v1/setup", json={**payload, "username": "invasor"}),
    )
    assert sorted(r.status_code for r in results) == [201, 409]


async def test_setup_requires_the_server_code(app, new_browser):
    browser = new_browser()
    response = await browser.post("/api/v1/setup", json=await _setup_payload(app, setup_code="ERRADO"))
    assert response.status_code == 403
    assert response.json()["error"]["fields"] == {"setup_code": "Código incorreto."}
    # O código pode ser digitado sem hífens e em minúsculas.
    code = (await app.state.redis.get(SETUP_KEY)).replace("-", "").lower()
    assert (await browser.post("/api/v1/setup", json=await _setup_payload(app, setup_code=code))).status_code == 201


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"password": "curta"}, "password"),
        ({"password": "dono-dono-dono"}, "password"),
        ({"username": "João Silva"}, "username"),
        ({"timezone": "Brasil/Lugar"}, "timezone"),
        ({"full_name": "  "}, "full_name"),
    ],
)
async def test_setup_explains_each_mistake(app, new_browser, changes, field):
    response = await new_browser().post("/api/v1/setup", json=await _setup_payload(app, **changes))
    assert response.status_code == 422
    assert field in response.json()["error"]["fields"]


async def test_login_logout_and_session_storage(app, admin, new_browser):
    browser = new_browser()
    assert (await browser.get("/api/v1/auth/me")).status_code == 401
    response = await browser.login("DONO ", ADMIN["password"])
    assert response.status_code == 200
    token = browser.cookies["sg_session"]
    async with app.state.db.session() as session:
        stored = (await session.scalars(select(UserSession.token_hash))).all()
        assert token not in stored
    assert (await browser.post("/api/v1/auth/logout")).status_code == 204
    browser.cookies.set("sg_session", token)
    assert (await browser.get("/api/v1/auth/me")).status_code == 401


async def test_wrong_password_gives_the_same_answer_for_unknown_user(admin, new_browser):
    browser = new_browser()
    wrong = await browser.login("dono", "senha-errada-1")
    unknown = await browser.login("ninguem", "senha-errada-1")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


async def test_login_is_blocked_after_repeated_failures_only_for_the_attacker(admin, new_browser):
    attacker, owner = new_browser("192.168.0.66"), new_browser("192.168.0.10")
    for _ in range(5):
        assert (await attacker.login("dono", "tentativa-errada")).status_code == 401
    blocked = await attacker.login("dono", ADMIN["password"])
    assert blocked.status_code == 429
    assert int(blocked.headers["retry-after"]) > 0
    assert (await owner.login("dono", ADMIN["password"])).status_code == 200


async def test_changes_without_csrf_token_are_refused(admin):
    del admin.headers["x-csrf-token"]
    response = await admin.put("/api/v1/system/settings/general", json={"site_name": "Outro"})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "csrf"


async def test_spoofed_ip_header_from_untrusted_network_is_ignored(app, settings, monkeypatch):
    from starlette.requests import HTTPConnection

    from backend.api.deps import client_ip

    def connection(peer):
        return HTTPConnection(
            {"type": "http", "app": app, "client": (peer, 1), "headers": [(b"x-real-ip", b"1.2.3.4")]}
        )

    assert client_ip(connection("172.18.0.5")) == "1.2.3.4"
    assert client_ip(connection("8.8.8.8")) == "8.8.8.8"


async def test_roles_limit_what_each_person_can_do(admin, new_browser):
    created = await admin.post(
        "/api/v1/users",
        json={
            "username": "vigia",
            "full_name": "Vigia",
            "password": "portaria-noite-1",
            "role": "viewer",
            "must_change_password": False,
        },
    )
    assert created.status_code == 201
    viewer = new_browser()
    await viewer.login("vigia", "portaria-noite-1")
    assert (await viewer.get("/api/v1/system/overview")).status_code == 200
    assert (await viewer.get("/api/v1/users")).status_code == 403
    assert (await viewer.get("/api/v1/system/audit")).status_code == 403
    assert (await viewer.put("/api/v1/system/settings/general", json={"site_name": "x"})).status_code == 403


async def test_temporary_password_must_be_changed_first(admin, new_browser):
    user = (
        await admin.post(
            "/api/v1/users",
            json={"username": "novo", "full_name": "Novo", "password": "provisoria-xyz", "role": "operator"},
        )
    ).json()
    temporary = (await admin.post(f"/api/v1/users/{user['id']}/reset-password")).json()["password"]
    browser = new_browser()
    assert (await browser.login("novo", temporary)).status_code == 200
    blocked = await browser.get("/api/v1/system/overview")
    assert blocked.json()["error"]["code"] == "password_change_required"
    changed = await browser.post(
        "/api/v1/auth/password", json={"current_password": temporary, "new_password": "minha-senha-nova-9"}
    )
    assert changed.status_code == 204
    assert (await browser.get("/api/v1/system/overview")).status_code == 200


async def test_the_last_admin_is_protected(admin):
    me = (await admin.get("/api/v1/auth/me")).json()["user"]
    assert (await admin.patch(f"/api/v1/users/{me['id']}", json={"role": "viewer"})).status_code == 409
    assert (await admin.patch(f"/api/v1/users/{me['id']}", json={"is_active": False})).status_code == 409
    assert (await admin.delete(f"/api/v1/users/{me['id']}")).status_code == 409


async def test_disabling_a_user_ends_their_access_immediately(admin, new_browser):
    user = (
        await admin.post(
            "/api/v1/users",
            json={
                "username": "saiu",
                "full_name": "Saiu",
                "password": "acesso-antigo-3",
                "role": "operator",
                "must_change_password": False,
            },
        )
    ).json()
    browser = new_browser()
    await browser.login("saiu", "acesso-antigo-3")
    assert (await browser.get("/api/v1/auth/me")).status_code == 200
    assert (await admin.patch(f"/api/v1/users/{user['id']}", json={"is_active": False})).status_code == 200
    assert (await browser.get("/api/v1/auth/me")).status_code == 401
    assert (await browser.login("saiu", "acesso-antigo-3")).status_code == 401


async def test_changing_password_ends_other_sessions(admin, new_browser):
    other = new_browser()
    await other.login("dono", ADMIN["password"])
    response = await admin.post(
        "/api/v1/auth/password", json={"current_password": ADMIN["password"], "new_password": "outra-senha-forte-5"}
    )
    assert response.status_code == 204
    assert (await admin.get("/api/v1/auth/me")).status_code == 200
    assert (await other.get("/api/v1/auth/me")).status_code == 401


async def test_sensitive_actions_are_audited(app, admin, new_browser):
    await new_browser().login("dono", "errada-errada")
    await admin.put("/api/v1/system/settings/general", json={"site_name": "Sítio", "timezone": "America/Manaus"})
    page = (await admin.get("/api/v1/system/audit", params={"limit": 2})).json()
    assert [i["action"] for i in page["items"]] == ["settings.updated", "login.failed"]
    assert page["items"][0]["details"] == {"changed": ["site_name", "timezone"]}
    following = (await admin.get("/api/v1/system/audit", params={"limit": 2, "cursor": page["next"]})).json()
    assert [i["action"] for i in following["items"]] == ["setup.completed"]
    assert following["next"] is None
    async with app.state.db.session() as session:
        assert (await session.scalars(select(AuditLog.ip))).all().count("192.168.0.10") == 3


async def test_a_failed_commit_never_looks_like_success(app, admin):
    """A resposta só sai depois do commit. Aqui o banco recusa a gravação no último instante."""
    async with app.state.db.session() as session:
        await session.execute(
            text(
                "CREATE OR REPLACE FUNCTION recusar() RETURNS trigger LANGUAGE plpgsql AS "
                "$$ BEGIN RAISE EXCEPTION 'recusado no commit'; END $$"
            )
        )
        await session.execute(
            text(
                "CREATE CONSTRAINT TRIGGER recusa AFTER INSERT ON audit_logs DEFERRABLE INITIALLY DEFERRED "
                "FOR EACH ROW WHEN (NEW.action = 'user.created') EXECUTE FUNCTION recusar()"
            )
        )
    try:
        response = await admin.post(
            "/api/v1/users",
            json={"username": "fantasma", "full_name": "F", "password": "nao-deve-existir", "role": "viewer"},
        )
        assert response.status_code == 500
        assert "fantasma" not in [u["username"] for u in (await admin.get("/api/v1/users")).json()]
    finally:
        async with app.state.db.session() as session:
            await session.execute(text("DROP TRIGGER recusa ON audit_logs"))
