"""Integracao HTTP do NexLink com o servico Flask do Nextor.

`POST /nexlink` (e `POST /v1/nexlink`) recebe um envelope JSON e responde um `Reply`.
O token vai em `Authorization: Bearer <token>`, `X-Nextor-Token` ou `X-API-Key`.
`GET /nexlink/manifest` (e `GET /v1/nexlink/manifest`) retorna o manifesto de acoes do Nextor.

Codigos HTTP mapeados a partir de `ErrorCode`:
    ok -> 200
    invalid_envelope / invalid_params / wrong_target -> 400
    unauthorized -> 401
    forbidden -> 403
    unknown_action -> 404
    rate_limited -> 429
    failed -> 500
    upstream_error -> 502
    unavailable -> 503
"""

from __future__ import annotations

from collections.abc import Mapping
import json
from typing import Any

from .actions import build_nextor_server
from .protocol import ErrorCode, Reply
from .security import extract_request_token
from .server import NexLinkServer

STATUS = {
    ErrorCode.INVALID_ENVELOPE: 400,
    ErrorCode.INVALID_PARAMS: 400,
    ErrorCode.WRONG_TARGET: 400,
    ErrorCode.UNAUTHORIZED: 401,
    ErrorCode.FORBIDDEN: 403,
    ErrorCode.UNKNOWN_ACTION: 404,
    ErrorCode.RATE_LIMITED: 429,
    ErrorCode.FAILED: 500,
    ErrorCode.UPSTREAM_ERROR: 502,
    ErrorCode.UNAVAILABLE: 503,
}

DEFAULT_MAX_BODY_BYTES = 5_000_000


def http_status(reply: Reply) -> int:
    return 200 if reply.ok or reply.error is None else STATUS.get(reply.error.code, 500)


def handle_http_post(
    raw_body: bytes | str,
    headers: Mapping[str, Any] | None = None,
    *,
    server: NexLinkServer | None = None,
    max_body_bytes: int = DEFAULT_MAX_BODY_BYTES,
) -> tuple[dict[str, Any], int]:
    """Processa uma requisicao HTTP `POST /nexlink` e devolve `(corpo_json, status_http)`."""
    srv = server if server is not None else build_nextor_server()

    if headers:
        lowered = {str(k).lower(): str(v) for k, v in headers.items() if v is not None}
        content_len = lowered.get("content-length")
        if content_len and content_len.isdigit() and int(content_len) > max_body_bytes:
            reply = Reply(
                sender=srv.project,
                status="error",
                error={"code": ErrorCode.INVALID_ENVELOPE, "message": "The message is too large."},
            )
            return reply.model_dump(mode="json"), 413

    raw_bytes = raw_body.encode("utf-8") if isinstance(raw_body, str) else raw_body
    if len(raw_bytes) > max_body_bytes:
        reply = Reply(
            sender=srv.project,
            status="error",
            error={"code": ErrorCode.INVALID_ENVELOPE, "message": "The message is too large."},
        )
        return reply.model_dump(mode="json"), 413

    try:
        payload = json.loads(raw_bytes.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        reply = Reply(
            sender=srv.project,
            status="error",
            error={"code": ErrorCode.INVALID_ENVELOPE, "message": "The body is not JSON."},
        )
        return reply.model_dump(mode="json"), 400

    token = extract_request_token(headers=headers)
    reply = srv.handle_sync(payload, token=token)
    return reply.model_dump(mode="json"), http_status(reply)
