"""Liga o MQTT dentro do Home Assistant, e confere se os itens deste sistema chegaram lá.

Usa o mesmo caminho da tela "Adicionar integração" dele. Ligar exige uma conta administradora. Conferir, não.
"""

import logging
from collections.abc import Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from typing import Any

import httpx

from backend.integrations.homeassistant import HomeAssistant, HomeAssistantError, Link, explain

logger = logging.getLogger(__name__)

_FLOW = "/api/config/config_entries/flow"
# Ele experimenta a conexão com o servidor MQTT antes de responder.
_SECONDS = 40


class NotAdminError(HomeAssistantError):
    """O token é de uma conta que não pode acrescentar integrações."""


@dataclass(frozen=True, slots=True)
class House:
    """Como está o MQTT do lado de lá."""

    version: str | None
    # O token pode acrescentar integrações.
    admin: bool
    # Já existe uma ligação MQTT nele. Só cabe uma, e pode ser com outro servidor.
    mqtt: bool
    # Quantos itens deste sistema já existem, e o endereço da página deles.
    items: int
    page: str | None


async def look(link: Link, node: str) -> House:
    async with HomeAssistant(link) as home:
        user = await home.ask(type="auth/current_user")
        entries = await home.ask(type="config_entries/get", domain="mqtt")
        known = await home.ask(type="config/entity_registry/list")
    ours = f"{node}_"
    mine = [
        item for item in known if item.get("platform") == "mqtt" and str(item.get("unique_id")).startswith(ours)
    ]
    device = next((item.get("device_id") for item in mine if item["unique_id"] == f"{node}_risk"), None)
    return House(
        version=home.version, admin=bool(user.get("is_admin")), mqtt=bool(entries), items=len(mine),
        page=f"{link.address}/config/devices/device/{device}" if device else None,
    )  # fmt: skip


async def configure(link: Link, *, host: str, port: int, user: str, password: str) -> None:
    """Acrescenta a integração MQTT. ``host`` é este servidor, como o Home Assistant o encontra."""
    context = link.context()
    async with httpx.AsyncClient(
        base_url=link.address, headers={"Authorization": f"Bearer {link.token}"}, trust_env=False,
        verify=context if context else True, timeout=_SECONDS,
    ) as http:  # fmt: skip
        step = await _post(http, _FLOW, {"handler": "mqtt"})
        try:
            if step.get("type") == "menu":
                step = await _post(http, f"{_FLOW}/{step['flow_id']}", {"next_step_id": "broker"})
            if step.get("type") == "form":
                values = {"broker": host, "port": port, "username": user, "password": password}
                step = await _post(http, f"{_FLOW}/{step['flow_id']}", answer(step["data_schema"], values))
        finally:
            if step.get("type") in ("form", "menu") and step.get("flow_id"):
                with suppress(httpx.HTTPError):
                    await http.delete(f"{_FLOW}/{step['flow_id']}")
    if step.get("type") == "create_entry":
        return
    reason = step.get("reason") or next(iter((step.get("errors") or {}).values()), "")
    if reason in ("single_instance_allowed", "already_configured"):
        raise HomeAssistantError("O Home Assistant já tem uma ligação MQTT.")
    if reason in ("cannot_connect", "invalid_auth"):
        raise HomeAssistantError(
            f"O Home Assistant não conseguiu chegar ao servidor MQTT em {host}, porta {port}. "
            "Confira se este é o endereço deste servidor na rede."
        )
    logger.warning("O Home Assistant não aceitou a ligação MQTT: %s", reason or step.get("type"))
    raise HomeAssistantError("Esta versão do Home Assistant não aceitou a configuração. Faça pelos passos abaixo.")


async def _post(http: httpx.AsyncClient, path: str, body: Mapping[str, Any]) -> dict[str, Any]:
    try:
        response = await http.post(path, json=body)
    except httpx.TimeoutException as exc:
        raise HomeAssistantError(explain(TimeoutError())) from exc
    except httpx.HTTPError as exc:
        raise HomeAssistantError(explain(_origin(exc))) from exc
    if response.status_code in (401, 403):
        raise NotAdminError("Este token é de uma conta que não pode acrescentar integrações.")
    try:
        found = response.json()
    except ValueError:
        found = None
    if not isinstance(found, dict):
        raise HomeAssistantError("O endereço respondeu, mas não parece ser um Home Assistant.")
    return found


def _origin(error: BaseException) -> BaseException:
    """A biblioteca embrulha o erro da rede em outros."""
    while inner := error.__cause__ or error.__context__:
        error = inner
    return error


def answer(schema: Sequence[Mapping[str, Any]], values: Mapping[str, Any]) -> dict[str, Any]:
    """Preenche o formulário como ele vem. Os campos mudam de uma versão para outra, e os padrões são os dele."""
    found: dict[str, Any] = {}
    for item in schema:
        name = item["name"]
        if item.get("type") == "expandable":
            found[name] = answer(item["schema"], values)
        elif name in values:
            found[name] = values[name]
        elif "default" in item:
            found[name] = item["default"]
        elif item.get("required"):
            found[name] = _simplest(item)
    return found


def _simplest(item: Mapping[str, Any]) -> Any:
    """O valor que não liga nada, para um campo obrigatório que não conhecemos."""
    selector = item.get("selector") or {}
    if "boolean" in selector or item.get("type") == "boolean":
        return False
    choices = [
        choice["value"] if isinstance(choice, dict) else choice
        for choice in (selector.get("select") or {}).get("options", [])
    ]
    if choices:
        return "off" if "off" in choices else choices[0]
    return (selector.get("number") or {}).get("min", "")
