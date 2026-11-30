"""Envelope de mensagens do protocolo NexLink (nexlink/1).

Contrato unico para um projeto do portfolio (Nextor, NexHub, NexCoder/faccoder,
NexDash/askdash e NexSupport/Support Engine) pedir algo a outro (`kind="request"`),
avisar (`kind="notice"`) ou trocar contexto (`context`), com `correlation_id` para
rastrear cadeias de chamadas entre servicos.

O token nunca entra no corpo JSON do envelope: e excluido da serializacao, ocultado
em `repr` e trafega no cabecalho HTTP (`Authorization: Bearer <token>` ou
`X-Nextor-Token` / `X-API-Key`). Mensagens de erro nunca ecoam valores rejeitados.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import re
from typing import Any
import uuid

PROTOCOL = "nexlink/1"
PROJECT_PATTERN = r"^[a-z][a-z0-9_-]{1,31}$"
ACTION_PATTERN = r"^[a-z][a-z0-9_]{0,31}\.[a-z][a-z0-9_]{0,63}$"
ID_PATTERN = r"^[A-Za-z0-9_.:-]{1,64}$"
MAX_CONTEXT_KEYS = 20
MAX_CONTEXT_CHARS = 200

_RE_PROJECT = re.compile(PROJECT_PATTERN)
_RE_ACTION = re.compile(ACTION_PATTERN)
_RE_ID = re.compile(ID_PATTERN)
_ENVELOPE_FIELDS = frozenset({
    "protocol",
    "id",
    "correlation_id",
    "kind",
    "sender",
    "target",
    "action",
    "params",
    "context",
    "sent_at",
    "token",
})
_REPLY_FIELDS = frozenset({
    "protocol",
    "id",
    "in_reply_to",
    "correlation_id",
    "sender",
    "target",
    "action",
    "status",
    "result",
    "error",
    "sent_at",
})


def new_id() -> str:
    return uuid.uuid4().hex


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class ErrorCode(str, Enum):
    """Codigos de erro estaveis de uma resposta NexLink."""

    INVALID_ENVELOPE = "invalid_envelope"
    WRONG_TARGET = "wrong_target"
    UNAUTHORIZED = "unauthorized"
    FORBIDDEN = "forbidden"
    UNKNOWN_ACTION = "unknown_action"
    INVALID_PARAMS = "invalid_params"
    RATE_LIMITED = "rate_limited"
    UNAVAILABLE = "unavailable"
    UPSTREAM_ERROR = "upstream_error"
    FAILED = "failed"


class EnvelopeValidationError(ValueError):
    """Erro de validacao do envelope ou dos parametros com detalhes seguros (sem valores)."""

    def __init__(self, details: list[dict[str, Any]], message: str = "Invalid NexLink payload.") -> None:
        super().__init__(message)
        self.details = details


class _HiddenToken:
    """Guarda um token em memoria sem exibi-lo em repr ou str."""

    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        self._value = str(value)

    def get_secret_value(self) -> str:
        return self._value

    def __repr__(self) -> str:
        return "SecretStr('**********')"

    def __str__(self) -> str:
        return "**********"


@dataclass
class ErrorInfo:
    code: ErrorCode
    message: str
    details: Any = None

    def __post_init__(self) -> None:
        if not isinstance(self.code, ErrorCode):
            self.code = ErrorCode(self.code.value if hasattr(self.code, "value") else str(self.code))
        self.message = str(self.message)

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code.value,
            "message": self.message,
            "details": self.details,
        }

    def model_dump(self, mode: str = "python") -> dict[str, Any]:
        return self.to_dict()


@dataclass
class Reply:
    """Resposta a um envelope NexLink."""

    sender: str
    status: str
    protocol: str = PROTOCOL
    id: str = field(default_factory=new_id)
    in_reply_to: str | None = None
    correlation_id: str | None = None
    target: str | None = None
    action: str | None = None
    result: dict[str, Any] | None = None
    error: ErrorInfo | None = None
    sent_at: str = field(default_factory=_now_iso)

    def __post_init__(self) -> None:
        if self.protocol != PROTOCOL:
            raise EnvelopeValidationError([{"loc": ["protocol"], "type": "literal_error"}])
        if not isinstance(self.id, str) or not _RE_ID.match(self.id):
            raise EnvelopeValidationError([{"loc": ["id"], "type": "string_pattern_mismatch"}])
        if self.status not in ("ok", "error"):
            raise EnvelopeValidationError([{"loc": ["status"], "type": "literal_error"}])
        if isinstance(self.error, dict):
            raw_code = self.error["code"]
            code_val = raw_code if isinstance(raw_code, ErrorCode) else ErrorCode(
                raw_code.value if hasattr(raw_code, "value") else str(raw_code)
            )
            self.error = ErrorInfo(
                code=code_val,
                message=str(self.error.get("message", "")),
                details=self.error.get("details"),
            )
        if isinstance(self.sent_at, datetime):
            self.sent_at = self.sent_at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")

    @property
    def ok(self) -> bool:
        return self.status == "ok"

    def to_dict(self) -> dict[str, Any]:
        return {
            "protocol": self.protocol,
            "id": self.id,
            "in_reply_to": self.in_reply_to,
            "correlation_id": self.correlation_id,
            "sender": self.sender,
            "target": self.target,
            "action": self.action,
            "status": self.status,
            "result": self.result,
            "error": self.error.to_dict() if self.error is not None else None,
            "sent_at": self.sent_at,
        }

    def model_dump(self, mode: str = "python") -> dict[str, Any]:
        return self.to_dict()

    def model_dump_json(self) -> str:
        import json
        return json.dumps(self.to_dict(), ensure_ascii=False)

    @classmethod
    def model_validate(cls, data: Any) -> Reply:
        if isinstance(data, cls):
            return data
        if not isinstance(data, dict):
            raise EnvelopeValidationError([{"loc": [], "type": "dict_type"}])
        extras = sorted(set(data) - _REPLY_FIELDS)
        if extras:
            raise EnvelopeValidationError([{"loc": [k], "type": "extra_forbidden"} for k in extras])
        if "sender" not in data or "status" not in data:
            missing = [k for k in ("sender", "status") if k not in data]
            raise EnvelopeValidationError([{"loc": [k], "type": "missing"} for k in missing])
        return cls(**data)


class Envelope:
    """Um pedido NexLink (`kind="request"`) ou aviso unidirecional (`kind="notice"`)."""

    def __init__(
        self,
        *,
        sender: str,
        target: str,
        action: str,
        protocol: str = PROTOCOL,
        id: str | None = None,
        correlation_id: str | None = None,
        kind: str = "request",
        params: dict[str, Any] | None = None,
        context: dict[str, str] | None = None,
        sent_at: str | datetime | None = None,
        token: str | _HiddenToken | None = None,
        **extra: Any,
    ) -> None:
        errors: list[dict[str, Any]] = []
        for k in sorted(extra):
            errors.append({"loc": [k], "type": "extra_forbidden"})

        if protocol != PROTOCOL:
            errors.append({"loc": ["protocol"], "type": "literal_error"})
        msg_id = new_id() if id is None else id
        if not isinstance(msg_id, str) or not _RE_ID.match(msg_id):
            errors.append({"loc": ["id"], "type": "string_pattern_mismatch"})
        if correlation_id is not None and (not isinstance(correlation_id, str) or not _RE_ID.match(correlation_id)):
            errors.append({"loc": ["correlation_id"], "type": "string_pattern_mismatch"})
        if kind not in ("request", "notice"):
            errors.append({"loc": ["kind"], "type": "literal_error"})
        if not isinstance(sender, str) or not _RE_PROJECT.match(sender):
            errors.append({"loc": ["sender"], "type": "string_pattern_mismatch"})
        if not isinstance(target, str) or not _RE_PROJECT.match(target):
            errors.append({"loc": ["target"], "type": "string_pattern_mismatch"})
        if not isinstance(action, str) or not _RE_ACTION.match(action):
            errors.append({"loc": ["action"], "type": "string_pattern_mismatch"})

        if params is None:
            clean_params: dict[str, Any] = {}
        elif not isinstance(params, dict):
            errors.append({"loc": ["params"], "type": "dict_type"})
            clean_params = {}
        else:
            clean_params = dict(params)

        clean_context: dict[str, str] = {}
        if context is not None:
            if not isinstance(context, dict):
                errors.append({"loc": ["context"], "type": "dict_type"})
            elif len(context) > MAX_CONTEXT_KEYS:
                errors.append({"loc": ["context"], "type": "too_long"})
            else:
                for k, v in context.items():
                    if not isinstance(k, str) or not isinstance(v, str) or not k or len(k) > 64 or len(v) > MAX_CONTEXT_CHARS:
                        errors.append({"loc": ["context", str(k)], "type": "value_error"})
                    else:
                        clean_context[k] = v

        if errors:
            raise EnvelopeValidationError(errors)

        self.protocol = PROTOCOL
        self.id = msg_id
        self.correlation_id = correlation_id
        self.kind = kind
        self.sender = sender
        self.target = target
        self.action = action
        self.params = clean_params
        self.context = clean_context
        if isinstance(sent_at, datetime):
            self.sent_at = sent_at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        elif isinstance(sent_at, str) and sent_at.strip():
            self.sent_at = sent_at.strip()
        else:
            self.sent_at = _now_iso()

        if isinstance(token, _HiddenToken):
            self.token: _HiddenToken | None = token
        elif isinstance(token, str) and token:
            self.token = _HiddenToken(token)
        else:
            self.token = None

    def __repr__(self) -> str:
        return (
            f"Envelope(protocol={self.protocol!r}, id={self.id!r}, correlation_id={self.correlation_id!r}, "
            f"kind={self.kind!r}, sender={self.sender!r}, target={self.target!r}, action={self.action!r}, "
            f"params={self.params!r}, context={self.context!r}, sent_at={self.sent_at!r})"
        )

    @property
    def conversation(self) -> str:
        """ID de correlacao da conversa; o primeiro pedido inicia uma com seu proprio id."""
        return self.correlation_id or self.id

    def to_dict(self) -> dict[str, Any]:
        """Serializa o envelope para dicionario JSON (nunca inclui o token)."""
        return {
            "protocol": self.protocol,
            "id": self.id,
            "correlation_id": self.correlation_id,
            "kind": self.kind,
            "sender": self.sender,
            "target": self.target,
            "action": self.action,
            "params": dict(self.params),
            "context": dict(self.context),
            "sent_at": self.sent_at,
        }

    def model_dump(self, mode: str = "python") -> dict[str, Any]:
        return self.to_dict()

    def model_dump_json(self) -> str:
        import json
        return json.dumps(self.to_dict(), ensure_ascii=False)

    @classmethod
    def model_validate(cls, data: Any) -> Envelope:
        if isinstance(data, cls):
            return data
        if not isinstance(data, dict):
            raise EnvelopeValidationError([{"loc": [], "type": "dict_type"}])
        errors: list[dict[str, Any]] = []
        for req_field in ("sender", "target", "action"):
            if req_field not in data:
                errors.append({"loc": [req_field], "type": "missing"})
        for extra_field in sorted(set(data) - _ENVELOPE_FIELDS):
            errors.append({"loc": [extra_field], "type": "extra_forbidden"})
        if errors:
            raise EnvelopeValidationError(errors)
        return cls(**data)

    def reply_ok(self, sender: str, result: dict[str, Any] | None) -> Reply:
        return Reply(
            in_reply_to=self.id,
            correlation_id=self.conversation,
            sender=sender,
            target=self.sender,
            action=self.action,
            status="ok",
            result=result,
        )

    def reply_error(self, sender: str, code: ErrorCode, message: str, details: Any = None) -> Reply:
        return Reply(
            in_reply_to=self.id,
            correlation_id=self.conversation,
            sender=sender,
            target=self.sender,
            action=self.action,
            status="error",
            error=ErrorInfo(code=code, message=message, details=details),
        )
