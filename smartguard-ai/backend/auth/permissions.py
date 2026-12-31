"""Perfis e permissões."""

from enum import StrEnum


class Permission(StrEnum):
    LIVE_VIEW = "live.view"
    RECORDINGS_VIEW = "recordings.view"
    RECORDINGS_EXPORT = "recordings.export"
    RECORDINGS_PROTECT = "recordings.protect"
    RECORDINGS_DELETE = "recordings.delete"
    INCIDENTS_VIEW = "incidents.view"
    INCIDENTS_REVIEW = "incidents.review"
    ANALYTICS_VIEW = "analytics.view"
    CAMERAS_MANAGE = "cameras.manage"
    ZONES_MANAGE = "zones.manage"
    ALERTS_MANAGE = "alerts.manage"
    SETTINGS_MANAGE = "settings.manage"
    USERS_MANAGE = "users.manage"
    SYSTEM_VIEW = "system.view"
    AUDIT_VIEW = "audit.view"


class Role(StrEnum):
    ADMIN = "admin"
    OPERATOR = "operator"
    VIEWER = "viewer"


ROLE_LABELS = {
    Role.ADMIN: "Administrador",
    Role.OPERATOR: "Operador",
    Role.VIEWER: "Visualizador",
}

_VIEWER = {Permission.LIVE_VIEW, Permission.INCIDENTS_VIEW, Permission.SYSTEM_VIEW}
_OPERATOR = _VIEWER | {
    Permission.RECORDINGS_VIEW,
    Permission.RECORDINGS_EXPORT,
    Permission.RECORDINGS_PROTECT,
    Permission.INCIDENTS_REVIEW,
    Permission.ANALYTICS_VIEW,
    Permission.ZONES_MANAGE,
}

ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.ADMIN: frozenset(Permission),
    Role.OPERATOR: frozenset(_OPERATOR),
    Role.VIEWER: frozenset(_VIEWER),
}


def permissions_for(role: str) -> frozenset[Permission]:
    return ROLE_PERMISSIONS.get(Role(role), frozenset())
