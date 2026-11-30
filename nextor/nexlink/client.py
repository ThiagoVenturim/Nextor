"""Cliente NexLink: monta envelopes, anexa o token do projeto destino e envia por transporte.

Transportes suportados:
- `InProcessTransport(server)`: chama um `NexLinkServer` no mesmo processo (testes e exemplos).
- `RouterTransport(servers)`: roteia no mesmo processo entre multiplos `NexLinkServer` por `target`.
- `HttpTransport(base_url)`: envia `POST <url>/nexlink` com `Authorization: Bearer <token>`.
  Aceita um cliente HTTP injetado (ex.: Flask `test_client()` ou `httpx.Client`) ou `urlopen_fn`
  para execucao offline sem rede.

O token de cada projeto destino vem de `NEXTOR_NEXLINK_TOKEN_<TARGET>` (ambiente ou `.env`),
salvo quando informado em memoria para testes/exemplos offline.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
import json
import logging
from pathlib import Path
from typing import Any, Protocol
import urllib.error
import urllib.request

from .protocol import Envelope, EnvelopeValidationError, ErrorCode, Reply
from .security import outgoing_token
from .server import NexLinkServer

logger = logging.getLogger("nextor.nexlink.client")

PATH = "/nexlink"


class Transport(Protocol):
    def send(self, envelope: Envelope, token: str) -> Reply: ...


class InProcessTransport:
    """Transporte em processo para um unico `NexLinkServer`."""

    def __init__(self, server: NexLinkServer) -> None:
        self.server = server

    def send(self, envelope: Envelope, token: str) -> Reply:
        return self.server.handle_sync(envelope, token)


class RouterTransport:
    """Roteia envelopes em processo entre varios servidores NexLink (`{project: server}`)."""

    def __init__(self, servers: Mapping[str, NexLinkServer] | Iterable[NexLinkServer] = ()) -> None:
        if isinstance(servers, Mapping):
            self.servers: dict[str, NexLinkServer] = dict(servers)
        else:
            self.servers = {s.project: s for s in servers}

    def register(self, server: NexLinkServer) -> None:
        self.servers[server.project] = server

    def send(self, envelope: Envelope, token: str) -> Reply:
        server = self.servers.get(envelope.target)
        if server is None:
            return envelope.reply_error(envelope.target, ErrorCode.UNAVAILABLE, "The target is not reachable.")
        return server.handle_sync(envelope, token)


class HttpTransport:
    """NexLink sobre HTTP (`POST /nexlink`).

    O token vai exclusivamente no cabecalho `Authorization: Bearer <token>`, nunca no corpo JSON.
    Em testes offline, passe `client` (Flask `test_client()` ou `httpx.Client`) ou `urlopen_fn`.
    """

    def __init__(
        self,
        base_url: str,
        *,
        client: Any = None,
        urlopen_fn: Callable[..., Any] | None = None,
        timeout: float = 30.0,
        path: str = PATH,
    ) -> None:
        if not base_url.startswith(("http://", "https://")):
            raise ValueError("The NexLink URL must start with http:// or https://")
        self.base_url = base_url.rstrip("/")
        self.path = path if path.startswith("/") else f"/{path}"
        self._client = client
        self._urlopen = urlopen_fn or urllib.request.urlopen
        self.timeout = timeout

    def send(self, envelope: Envelope, token: str) -> Reply:
        body = envelope.model_dump(mode="json")
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }
        url = f"{self.base_url}{self.path}"

        if self._client is not None:
            return self._send_with_client(envelope, url, body, headers)
        return self._send_with_urlopen(envelope, url, body, headers)

    def _send_with_client(
        self,
        envelope: Envelope,
        url: str,
        body: dict[str, Any],
        headers: dict[str, str],
    ) -> Reply:
        try:
            # Suporta tanto Flask test_client (usa path e json=) quanto httpx/requests Client
            post_fn = self._client.post
            try:
                response = post_fn(url, json=body, headers=headers)
            except Exception:
                response = post_fn(self.path, json=body, headers=headers)
        except Exception as exc:
            logger.warning("nexlink http send failed: %s", type(exc).__name__)
            return envelope.reply_error(envelope.target, ErrorCode.UNAVAILABLE, "The target is not reachable.")

        status_code = getattr(response, "status_code", 200)
        try:
            if hasattr(response, "get_json"):
                payload = response.get_json(silent=True)
            else:
                payload = response.json()
            if not isinstance(payload, dict):
                raise ValueError("Response is not a JSON object")
            return Reply.model_validate(payload)
        except (ValueError, EnvelopeValidationError):
            return envelope.reply_error(
                envelope.target,
                ErrorCode.UPSTREAM_ERROR,
                f"Unexpected answer (HTTP {status_code}).",
            )

    def _send_with_urlopen(
        self,
        envelope: Envelope,
        url: str,
        body: dict[str, Any],
        headers: dict[str, str],
    ) -> Reply:
        raw_data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(url, data=raw_data, method="POST", headers=headers)
        status_code = 200
        try:
            with self._urlopen(req, timeout=self.timeout) as resp:
                status_code = getattr(resp, "status", getattr(resp, "code", 200))
                raw_resp = resp.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            status_code = exc.code
            raw_resp = exc.read().decode("utf-8", errors="replace")
        except Exception as exc:
            logger.warning("nexlink http send failed: %s", type(exc).__name__)
            return envelope.reply_error(envelope.target, ErrorCode.UNAVAILABLE, "The target is not reachable.")

        try:
            payload = json.loads(raw_resp)
            return Reply.model_validate(payload)
        except (ValueError, EnvelopeValidationError):
            return envelope.reply_error(
                envelope.target,
                ErrorCode.UPSTREAM_ERROR,
                f"Unexpected answer (HTTP {status_code}).",
            )


class NexLinkClient:
    """Envia pedidos (`request`), avisos (`notify`) e consultas de manifesto em nome de `sender`."""

    def __init__(
        self,
        sender: str,
        transport: Transport,
        *,
        tokens: Mapping[str, str] | None = None,
        environ: Mapping[str, str] | None = None,
        env_file: str | Path | None = ".env",
    ) -> None:
        self.sender = sender
        self.transport = transport
        self._tokens = dict(tokens or {})
        self._environ = environ
        self._env_file = env_file

    def __repr__(self) -> str:
        return f"NexLinkClient(sender={self.sender!r}, targets={sorted(self._tokens)!r}, tokens=***)"

    def _token(self, target: str) -> str:
        if target not in self._tokens:
            self._tokens[target] = outgoing_token(target, environ=self._environ, env_file=self._env_file)
        return self._tokens[target]

    def envelope(
        self,
        target: str,
        action: str,
        params: Mapping[str, Any] | None = None,
        *,
        kind: str = "request",
        correlation_id: str | None = None,
        context: Mapping[str, str] | None = None,
    ) -> Envelope:
        return Envelope(
            sender=self.sender,
            target=target,
            action=action,
            params=dict(params or {}),
            kind=kind,
            correlation_id=correlation_id,
            context=dict(context or {}),
        )

    def request(self, target: str, action: str, params: Mapping[str, Any] | None = None, **kwargs: Any) -> Reply:
        """Pede que `target` execute `action` e aguarda o resultado."""
        envelope = self.envelope(target, action, params, **kwargs)
        return self.transport.send(envelope, self._token(target))

    def notify(self, target: str, action: str, params: Mapping[str, Any] | None = None, **kwargs: Any) -> Reply:
        """Avisa `target` de um evento (`kind="notice"`); a resposta confirma o recebimento sem resultado."""
        return self.request(target, action, params, kind="notice", **kwargs)

    def manifest(self, target: str, **kwargs: Any) -> Reply:
        """Consulta o manifesto (`nexlink.manifest`) publicado por `target`."""
        return self.request(target, "nexlink.manifest", **kwargs)
