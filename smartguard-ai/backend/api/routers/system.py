"""Estado do servidor, logs, auditoria e configurações gerais."""

import json
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import ValidationError
from sqlalchemy import select

from backend import __version__
from backend.api.deps import Bus, ClientIp, DbSession, Principal, require
from backend.api.errors import ApiError, _translate, not_found
from backend.api.schemas import AuditOut, LogOut, Page
from backend.auth import audit
from backend.auth.permissions import Permission
from backend.core.bus import METRICS_HISTORY, METRICS_KEY, SERVICES_KEY
from backend.database.models import AuditLog, SystemLog
from backend.system import settings as system_settings

router = APIRouter(prefix="/api/v1/system", tags=["sistema"])
Viewer = Annotated[Principal, Depends(require(Permission.SYSTEM_VIEW))]
Auditor = Annotated[Principal, Depends(require(Permission.AUDIT_VIEW))]
Manager = Annotated[Principal, Depends(require(Permission.SETTINGS_MANAGE))]


@router.get("/overview")
async def overview(_: Viewer, bus: Bus) -> dict[str, Any]:
    """Última medição do servidor e situação dos serviços. Valores ausentes vêm como ``null``."""
    metrics, services = await bus.redis.mget(METRICS_KEY, SERVICES_KEY)
    return {
        "version": __version__,
        "metrics": json.loads(metrics) if metrics else None,
        "services": json.loads(services) if services else [],
    }


@router.get("/metrics/history")
async def metrics_history(_: Viewer, bus: Bus, minutes: Annotated[int, Query(ge=5, le=1440)] = 60) -> list[Any]:
    newest = await bus.redis.xrevrange(METRICS_HISTORY, count=1)
    if not newest:
        return []
    start = int(newest[0][0].split("-")[0]) - minutes * 60_000
    rows = await bus.redis.xrange(METRICS_HISTORY, min=str(start))
    # No máximo 240 pontos, para o gráfico continuar leve em celulares.
    step = max(1, len(rows) // 240)
    return [json.loads(fields["d"]) for _, fields in rows[::step]]


@router.get("/logs")
async def logs(
    _: Auditor,
    session: DbSession,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: int | None = None,
    level: Literal["WARNING", "ERROR", "CRITICAL"] | None = None,
    service: Annotated[str | None, Query(max_length=32)] = None,
) -> Page[LogOut]:
    query = select(SystemLog).order_by(SystemLog.id.desc()).limit(limit + 1)
    if cursor:
        query = query.where(SystemLog.id < cursor)
    if level:
        query = query.where(SystemLog.level == level)
    if service:
        query = query.where(SystemLog.service == service)
    rows = list(await session.scalars(query))
    items = [LogOut.model_validate(row) for row in rows[:limit]]
    return Page(items=items, next=str(items[-1].id) if len(rows) > limit else None)


@router.get("/audit")
async def audit_logs(
    _: Auditor,
    session: DbSession,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: UUID | None = None,
    action: Annotated[str | None, Query(max_length=64)] = None,
    username: Annotated[str | None, Query(max_length=64)] = None,
    since: datetime | None = None,
) -> Page[AuditOut]:
    # O identificador é um UUIDv7: a ordem dele é a ordem dos acontecimentos.
    query = select(AuditLog).order_by(AuditLog.id.desc()).limit(limit + 1)
    if cursor:
        query = query.where(AuditLog.id < cursor)
    if action:
        query = query.where(AuditLog.action.startswith(action, autoescape=True))
    if username:
        query = query.where(AuditLog.username == username.lower())
    if since:
        query = query.where(AuditLog.at >= since)
    rows = list(await session.scalars(query))
    items = [
        AuditOut(
            id=r.id, at=r.at, username=r.username, action=r.action, entity=r.entity, entity_id=r.entity_id,
            ip=str(r.ip) if r.ip else None, details=r.details,
        )
        for r in rows[:limit]
    ]  # fmt: skip
    return Page(items=items, next=str(items[-1].id) if len(rows) > limit else None)


@router.get("/settings/{key}")
async def read_settings(key: str, _: Manager, session: DbSession) -> dict[str, Any]:
    model = system_settings.SECTIONS.get(key)
    if model is None:
        raise not_found("Seção de configuração")
    return (await system_settings.load(session, key, model)).model_dump(mode="json")


@router.put("/settings/{key}")
async def write_settings(
    key: str, body: dict[str, Any], principal: Manager, session: DbSession, bus: Bus, ip: ClientIp
) -> dict[str, Any]:
    model = system_settings.SECTIONS.get(key)
    if model is None:
        raise not_found("Seção de configuração")
    try:
        value = model.model_validate(body)
    except ValidationError as exc:
        fields = {".".join(map(str, e["loc"])): _translate(dict(e)) for e in exc.errors()}
        raise ApiError(422, "invalid", "Confira os campos destacados.", fields=fields) from exc
    before = (await system_settings.load(session, key, model)).model_dump(mode="json")
    data = await system_settings.save(session, key, value, principal.user.id)
    changed = sorted(k for k in data if data[k] != before.get(k))
    audit.record(
        session, "settings.updated", user=principal.user, entity="settings", entity_id=key, ip=ip,
        details={"changed": changed},
    )  # fmt: skip
    await session.commit()
    await bus.publish("settings.updated", {"key": key})
    return data
