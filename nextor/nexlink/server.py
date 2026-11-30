"""Servidor NexLink do Nextor: valida envelope, token, escopo da acao e parametros, e despacha.

O servidor registra eventos de auditoria com `sender`, `action`, `outcome` e `correlation_id`
sem nunca gravar parametros, resultados ou tokens nos logs. Tambem alimenta `nextor.adaptadores`
(uso e log sanitizado sem texto sensivel).
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
import inspect
import logging
from typing import Any

from .. import adaptadores
from .protocol import PROTOCOL, Envelope, EnvelopeValidationError, ErrorCode, Reply
from .security import ClientRegistry

logger = logging.getLogger("nextor.nexlink")

MANIFEST_ACTION = "nexlink.manifest"

Handler = Callable[[Any, Envelope], Awaitable[dict[str, Any] | None] | dict[str, Any] | None]


class ActionError(Exception):
    """Lancada por um handler para responder com um `ErrorCode` especifico e mensagem segura."""

    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class ParamsModel:
    """Esquema declarativo de parametros de uma acao NexLink (sem ecoar valores invalidos)."""

    PROPERTIES: dict[str, dict[str, Any]] = {}
    REQUIRED: tuple[str, ...] = ()
    DEFAULTS: dict[str, Any] = {}

    def __init__(self, **values: Any) -> None:
        for k, v in values.items():
            setattr(self, k, v)

    @classmethod
    def model_json_schema(cls) -> dict[str, Any]:
        schema: dict[str, Any] = {
            "type": "object",
            "properties": dict(cls.PROPERTIES),
            "additionalProperties": False,
        }
        if cls.REQUIRED:
            schema["required"] = list(cls.REQUIRED)
        return schema

    @classmethod
    def model_validate(cls, data: Any) -> Any:
        if isinstance(data, cls):
            return data
        if not isinstance(data, dict):
            raise EnvelopeValidationError([{"loc": [], "type": "dict_type"}])
        errors: list[dict[str, Any]] = []
        allowed = set(cls.PROPERTIES)
        for extra in sorted(set(data) - allowed):
            errors.append({"loc": [extra], "type": "extra_forbidden"})
        for req in cls.REQUIRED:
            if req not in data or data[req] is None:
                errors.append({"loc": [req], "type": "missing"})

        cleaned: dict[str, Any] = {}
        for name, spec in cls.PROPERTIES.items():
            if name not in data or data[name] is None:
                if name in cls.DEFAULTS:
                    default_val = cls.DEFAULTS[name]
                    cleaned[name] = default_val() if callable(default_val) else default_val
                else:
                    cleaned[name] = None
                continue
            val = data[name]
            ok, coerced, err_type = _validate_field(val, spec)
            if not ok:
                errors.append({"loc": [name], "type": err_type})
            else:
                cleaned[name] = coerced

        if errors:
            raise EnvelopeValidationError(errors)
        return cls(**cleaned)


def _validate_field(val: Any, spec: dict[str, Any]) -> tuple[bool, Any, str]:
    expected_type = spec.get("type")
    if expected_type == "string":
        if not isinstance(val, str):
            return False, None, "string_type"
        s = val.strip() if spec.get("strip", False) else val
        min_len = spec.get("minLength")
        max_len = spec.get("maxLength")
        if min_len is not None and len(s) < min_len:
            return False, None, "string_too_short"
        if max_len is not None and len(s) > max_len:
            return False, None, "string_too_long"
        enum_vals = spec.get("enum")
        if enum_vals is not None and s not in enum_vals:
            return False, None, "enum"
        return True, s, ""
    if expected_type == "integer":
        if isinstance(val, bool) or not isinstance(val, int):
            return False, None, "int_type"
        minimum = spec.get("minimum")
        maximum = spec.get("maximum")
        if minimum is not None and val < minimum:
            return False, None, "greater_than_equal"
        if maximum is not None and val > maximum:
            return False, None, "less_than_equal"
        return True, val, ""
    if expected_type == "boolean":
        if not isinstance(val, bool):
            return False, None, "bool_type"
        return True, val, ""
    if expected_type == "array":
        if not isinstance(val, list):
            return False, None, "list_type"
        min_items = spec.get("minItems")
        max_items = spec.get("maxItems")
        if min_items is not None and len(val) < min_items:
            return False, None, "too_short"
        if max_items is not None and len(val) > max_items:
            return False, None, "too_long"
        item_spec = spec.get("items")
        if isinstance(item_spec, dict):
            coerced_list = []
            for item in val:
                ok_item, c_item, err_item = _validate_field(item, item_spec)
                if not ok_item:
                    return False, None, err_item
                coerced_list.append(c_item)
            return True, coerced_list, ""
        return True, list(val), ""
    if expected_type == "object":
        if not isinstance(val, dict):
            return False, None, "dict_type"
        return True, dict(val), ""
    return True, val, ""


class _NoParams(ParamsModel):
    PROPERTIES: dict[str, dict[str, Any]] = {}
    REQUIRED: tuple[str, ...] = ()


@dataclass
class ActionSpec:
    """Uma entrada do manifesto NexLink de um projeto."""

    name: str
    description: str
    scope: str | None
    params_schema: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "scope": self.scope,
            "params_schema": self.params_schema,
        }

    def model_dump(self, mode: str = "python") -> dict[str, Any]:
        return self.to_dict()


@dataclass
class Manifest:
    """Catalogo que o projeto publica no NexLink. O NexHub coleta os manifestos de todos."""

    project: str
    version: str
    actions: list[ActionSpec]
    protocol: str = PROTOCOL

    def action(self, name: str) -> ActionSpec | None:
        return next((a for a in self.actions if a.name == name), None)

    def to_dict(self) -> dict[str, Any]:
        return {
            "protocol": self.protocol,
            "project": self.project,
            "version": self.version,
            "actions": [a.to_dict() for a in self.actions],
        }

    def model_dump(self, mode: str = "python") -> dict[str, Any]:
        return self.to_dict()


@dataclass(frozen=True)
class Action:
    name: str
    description: str
    scope: str | None
    params: type[ParamsModel] | Any
    handler: Handler

    def spec(self) -> ActionSpec:
        schema = (
            self.params.model_json_schema()
            if hasattr(self.params, "model_json_schema")
            else {"type": "object", "properties": {}, "additionalProperties": False}
        )
        return ActionSpec(
            name=self.name,
            description=self.description,
            scope=self.scope,
            params_schema=schema,
        )


def _extract_validation_details(exc: Exception) -> list[dict[str, Any]]:
    """Extrai apenas `loc` e `type` de falhas de validacao, nunca os valores enviados."""
    if isinstance(exc, EnvelopeValidationError):
        return exc.details
    if hasattr(exc, "errors") and callable(exc.errors):
        return [
            {"loc": [str(p) for p in err.get("loc", ())], "type": str(err.get("type", "invalid"))}
            for err in exc.errors()
        ]
    return [{"loc": [], "type": "value_error"}]


class NexLinkServer:
    """Despacha envelopes NexLink enderecados a `project`."""

    def __init__(self, project: str, registry: ClientRegistry, *, version: str = "0.1.0") -> None:
        self.project = project
        self.registry = registry
        self.version = version
        self.actions: dict[str, Action] = {}
        self.register(
            MANIFEST_ACTION,
            "Actions this project exposes and the scope each one needs.",
            None,
            _NoParams,
            lambda _params, _envelope: self.manifest().model_dump(mode="json"),
        )

    def register(
        self,
        name: str,
        description: str,
        scope: str | None,
        params: type[ParamsModel] | Any,
        handler: Handler,
    ) -> None:
        if name in self.actions:
            raise ValueError(f"Action '{name}' is registered twice")
        if scope is not None and scope not in self.registry.allowed_scopes:
            raise ValueError(f"Action '{name}' uses an unknown scope")
        self.actions[name] = Action(name, description, scope, params, handler)

    def manifest(self) -> Manifest:
        return Manifest(
            project=self.project,
            version=self.version,
            actions=[self.actions[name].spec() for name in sorted(self.actions)],
        )

    def _log(self, envelope: Envelope, outcome: str, status_http: int = 200) -> None:
        logger.info(
            "nexlink %s sender=%s action=%s outcome=%s correlation=%s",
            envelope.kind,
            envelope.sender,
            envelope.action,
            outcome,
            envelope.conversation,
        )
        # Registra auditoria no log de adaptadores sem gravar parametros ou tokens.
        try:
            adaptadores.registrar_log(
                f"nexlink:{envelope.sender}",
                "",
                intencao=envelope.action,
                status_http=status_http,
                detalhe=f"outcome={outcome} correlation={envelope.conversation}",
            )
        except Exception:
            pass

    async def handle(self, message: Envelope | Mapping[str, Any] | Any, token: str | None = None) -> Reply:
        """Processa uma mensagem NexLink. `token` do transporte prevalece sobre `envelope.token`."""
        if isinstance(message, Envelope):
            envelope = message
        else:
            try:
                envelope = Envelope.model_validate(message)
            except Exception as exc:
                logger.info("nexlink invalid envelope")
                return Reply(
                    sender=self.project,
                    status="error",
                    error={
                        "code": ErrorCode.INVALID_ENVELOPE,
                        "message": "The message is not a valid NexLink envelope.",
                        "details": _extract_validation_details(exc),
                    },
                )

        if envelope.target != self.project:
            self._log(envelope, "wrong_target", status_http=400)
            return envelope.reply_error(self.project, ErrorCode.WRONG_TARGET, "This project is not the target.")

        candidate = token if token is not None else (envelope.token.get_secret_value() if envelope.token else None)
        client = self.registry.authenticate(envelope.sender, candidate)
        if client is None:
            self._log(envelope, "unauthorized", status_http=401)
            return envelope.reply_error(self.project, ErrorCode.UNAUTHORIZED, "Missing or invalid token.")

        action = self.actions.get(envelope.action)
        if action is None:
            self._log(envelope, "unknown_action", status_http=404)
            return envelope.reply_error(self.project, ErrorCode.UNKNOWN_ACTION, "Unknown action.")
        if not client.allows(action.scope):
            self._log(envelope, "forbidden", status_http=403)
            return envelope.reply_error(self.project, ErrorCode.FORBIDDEN, "The token lacks the scope of this action.")

        try:
            params = action.params.model_validate(envelope.params)
        except Exception as exc:
            self._log(envelope, "invalid_params", status_http=400)
            return envelope.reply_error(
                self.project,
                ErrorCode.INVALID_PARAMS,
                "Invalid parameters.",
                _extract_validation_details(exc),
            )

        try:
            result = action.handler(params, envelope)
            if inspect.isawaitable(result):
                result = await result
        except ActionError as exc:
            self._log(envelope, exc.code.value, status_http=500)
            return envelope.reply_error(self.project, exc.code, exc.message)
        except Exception as exc:
            logger.warning("nexlink action %s failed: %s", envelope.action, type(exc).__name__)
            self._log(envelope, "failed", status_http=500)
            return envelope.reply_error(self.project, ErrorCode.FAILED, "The action failed.")

        try:
            adaptadores.registrar_uso(envelope.sender)
        except Exception:
            pass
        self._log(envelope, "ok", status_http=200)
        return envelope.reply_ok(self.project, None if envelope.kind == "notice" else result)

    def handle_sync(self, message: Envelope | Mapping[str, Any] | Any, token: str | None = None) -> Reply:
        """Executa `handle` de forma sincrona para chamadores fora de um loop asyncio."""
        return asyncio.run(self.handle(message, token))
