"""Erros da API em um formato único e em português.

Formato: ``{"error": {"code": "...", "message": "...", "fields": {"campo": "motivo"}}}``
"""

import logging
from collections.abc import Iterable, Mapping
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ValidationError
from sqlalchemy.exc import DBAPIError, InterfaceError, OperationalError
from starlette.exceptions import HTTPException

logger = logging.getLogger(__name__)


class ApiError(Exception):
    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        *,
        fields: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.fields = fields
        self.headers = headers


def not_found(what: str = "Registro") -> ApiError:
    return ApiError(404, "not_found", f"{what} não encontrado.")


_HTTP_MESSAGES = {
    400: ("bad_request", "Não foi possível entender a solicitação."),
    401: ("unauthenticated", "Entre na sua conta para continuar."),
    403: ("forbidden", "Seu perfil não tem permissão para isso."),
    404: ("not_found", "Endereço não encontrado."),
    405: ("method_not_allowed", "Operação não permitida neste endereço."),
    413: ("too_large", "O conteúdo enviado é grande demais."),
    415: ("unsupported_media", "Formato de conteúdo não aceito."),
}


def _translate(error: Mapping[str, Any]) -> str:
    kind, ctx = error.get("type", ""), error.get("ctx") or {}
    match kind:
        case "missing":
            return "Campo obrigatório."
        case "string_too_short":
            minimum = ctx.get("min_length", 1)
            return "Campo obrigatório." if minimum == 1 else f"Use pelo menos {minimum} caracteres."
        case "string_too_long":
            return f"Use no máximo {ctx.get('max_length')} caracteres."
        case "greater_than_equal" | "greater_than":
            limit = ctx.get("ge", ctx.get("gt"))
            return (
                f"O valor mínimo é {limit}." if kind == "greater_than_equal" else f"Use um valor maior que {limit}."
            )
        case "less_than_equal" | "less_than":
            limit = ctx.get("le", ctx.get("lt"))
            return f"O valor máximo é {limit}." if kind == "less_than_equal" else f"Use um valor menor que {limit}."
        case "enum" | "literal_error":
            return f"Valor não aceito. Opções: {ctx.get('expected', '')}."
        case "value_error":
            return str(ctx.get("error") or error.get("msg", "")).removeprefix("Value error, ")
        case "extra_forbidden":
            return "Campo desconhecido."
        case "json_invalid":
            return "O conteúdo enviado não é um JSON válido."
        case "too_long":
            return f"Use no máximo {ctx.get('max_length')} itens."
        case "too_short":
            return f"Use pelo menos {ctx.get('min_length')} itens."
    if kind.endswith(("_parsing", "_type")) or kind in ("uuid_version", "finite_number"):
        return "Valor em formato inválido."
    return "Valor inválido."


def _invalid(errors: Iterable[tuple[tuple[int | str, ...], Mapping[str, Any]]]) -> ApiError:
    """Motivo de cada campo recusado. O que vale para o conteúdo inteiro vai na mensagem, sempre visível na tela."""
    fields: dict[str, str] = {}
    general: list[str] = []
    for location, error in errors:
        reason = _translate(error)
        if location and error.get("type") != "json_invalid":
            fields.setdefault(".".join(map(str, location)), reason)
        else:
            general.append(reason)
    message = "Confira os campos destacados." if fields else next(iter(general), "Valor inválido.")
    return ApiError(422, "invalid", message, fields=fields)


def validate[T: BaseModel](model: type[T], body: dict[str, Any]) -> T:
    """Valida um conteúdo cujo formato só se conhece durante a chamada, com o mesmo erro das outras rotas."""
    try:
        return model.model_validate(body)
    except ValidationError as exc:
        raise _invalid((error["loc"], error) for error in exc.errors()) from exc


def _response(
    status: int,
    code: str,
    message: str,
    fields: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    error: dict[str, Any] = {"code": code, "message": message}
    if fields:
        error["fields"] = fields
    return JSONResponse({"error": error}, status_code=status, headers=headers)


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(_: Request, exc: ApiError) -> JSONResponse:
        return _response(exc.status, exc.code, exc.message, exc.fields, exc.headers)

    @app.exception_handler(HTTPException)
    async def _http_error(_: Request, exc: HTTPException) -> JSONResponse:
        code, message = _HTTP_MESSAGES.get(exc.status_code, ("error", "A solicitação falhou."))
        return _response(exc.status_code, code, message, headers=dict(exc.headers or {}))

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        # O primeiro item do endereço é a origem: corpo, consulta ou caminho.
        error = _invalid((error["loc"][1:], error) for error in exc.errors())
        return _response(error.status, error.code, error.message, error.fields)

    @app.exception_handler(OperationalError)
    @app.exception_handler(InterfaceError)
    @app.exception_handler(ConnectionError)
    @app.exception_handler(TimeoutError)
    async def _unavailable(request: Request, exc: Exception) -> JSONResponse:
        logger.error("Dependência indisponível em %s: %s", request.url.path, exc)
        return _response(
            503, "unavailable", "O sistema está temporariamente indisponível. Tente de novo em instantes.",
            headers={"Retry-After": "5"},
        )  # fmt: skip

    @app.exception_handler(DBAPIError)
    async def _database(request: Request, exc: DBAPIError) -> JSONResponse:
        if exc.connection_invalidated:
            return await _unavailable(request, exc)
        logger.exception("Erro de banco em %s", request.url.path, exc_info=exc)
        return _response(500, "internal", "Ocorreu um erro interno. O registro foi salvo nos logs.")

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Erro inesperado em %s", request.url.path, exc_info=exc)
        return _response(500, "internal", "Ocorreu um erro interno. O registro foi salvo nos logs.")
