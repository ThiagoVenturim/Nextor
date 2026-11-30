"""Seguranca do NexLink no Nextor: quem pode chamar e quais acoes (escopos) cada cliente pode rodar.

Reusa e estende `nextor.adaptadores` (comparacao em tempo constante via `hmac.compare_digest`,
hash SHA-256 em disco, revogacao por ID, rate limiting e log sanitizado).

Cada projeto chamador (`nexhub`, `nexcoder`, `nexdash`, `nexsupport`, etc.) possui seu proprio
token e lista de escopos lidos exclusivamente do ambiente ou `.env` (nunca embutidos em codigo):

    NEXTOR_NEXLINK_CLIENT_NEXHUB_TOKEN=<gerado>
    NEXTOR_NEXLINK_CLIENT_NEXHUB_SCOPES=gtd:capture,gtd:read,agenda:read,notify:send,assistant:ask
    NEXTOR_NEXLINK_CLIENT_NEXCODER_TOKEN=<gerado>
    NEXTOR_NEXLINK_CLIENT_NEXCODER_SCOPES=gtd:capture,notify:send

Chamadas de saida do Nextor para outros projetos leem o token do destino da mesma forma:
`NEXTOR_NEXLINK_TOKEN_<TARGET>` (ex.: `NEXTOR_NEXLINK_TOKEN_NEXHUB`, `NEXTOR_NEXLINK_TOKEN_NEXSUPPORT`).

Tokens nunca aparecem em `repr`, mensagens de erro, respostas JSON ou logs.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
import hmac
import os
from pathlib import Path
import re
from typing import Any

from .. import adaptadores
from .protocol import PROJECT_PATTERN

SCOPE_GTD_CAPTURE = "gtd:capture"
SCOPE_GTD_READ = "gtd:read"
SCOPE_GTD_SYNC = "gtd:sync"
SCOPE_AGENDA_READ = "agenda:read"
SCOPE_NOTES_WRITE = "notes:write"
SCOPE_NOTES_READ = "notes:read"
SCOPE_NOTIFY_SEND = "notify:send"
SCOPE_ASSISTANT_ASK = "assistant:ask"
SCOPE_COACH_READ = "coach:read"

SCOPES = frozenset({
    SCOPE_GTD_CAPTURE,
    SCOPE_GTD_READ,
    SCOPE_GTD_SYNC,
    SCOPE_AGENDA_READ,
    SCOPE_NOTES_WRITE,
    SCOPE_NOTES_READ,
    SCOPE_NOTIFY_SEND,
    SCOPE_ASSISTANT_ASK,
    SCOPE_COACH_READ,
})

CLIENT_PREFIX = "NEXTOR_NEXLINK_CLIENT_"
OUTGOING_PREFIX = "NEXTOR_NEXLINK_TOKEN_"
MIN_TOKEN_CHARS = 16

_CLIENT_TOKEN = re.compile(rf"^{CLIENT_PREFIX}([A-Z][A-Z0-9_]{{0,31}})_TOKEN$")
_PROJECT = re.compile(PROJECT_PATTERN)


class TokenError(RuntimeError):
    """Configuracao de token ausente ou invalida. A mensagem nunca contem o valor do token."""


def read_env_file(path: str | Path) -> dict[str, str]:
    """Le pares `CHAVE=valor` de um arquivo `.env`, ignorando comentarios e prefixos `export`."""
    file = Path(path)
    if not file.is_file():
        return {}
    values: dict[str, str] = {}
    for raw in file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()
        if key:
            values[key] = value
    return values


def _env_name(project: str) -> str:
    return project.upper().replace("-", "_")


def _merged_env(environ: Mapping[str, str] | None, env_file: str | Path | None) -> dict[str, str]:
    """Valores do `.env` sobrescritos pelas variaveis de ambiente."""
    values = read_env_file(env_file) if env_file is not None else {}
    values.update(os.environ if environ is None else environ)
    return values


def parse_scopes(raw: str | Iterable[str], *, allowed: Iterable[str] = SCOPES) -> frozenset[str]:
    items = [s.strip() for s in raw.split(",")] if isinstance(raw, str) else [str(s).strip() for s in raw]
    scopes = frozenset(s for s in items if s)
    if "*" in scopes:
        return frozenset(allowed)
    unknown = scopes - frozenset(allowed)
    if unknown:
        raise TokenError(f"Unknown NexLink scopes: {', '.join(sorted(unknown))}.")
    return scopes


@dataclass(frozen=True)
class Client:
    """Projeto autorizado a chamar o Nextor via NexLink. `repr` oculta o token."""

    name: str
    scopes: frozenset[str]
    _token: bytes = field(repr=False)

    def __repr__(self) -> str:
        return f"Client(name={self.name!r}, scopes={sorted(self.scopes)!r}, token=***)"

    def matches(self, candidate: str | None) -> bool:
        if not candidate:
            return False
        # Reusa a comparacao em tempo constante (hmac.compare_digest)
        return hmac.compare_digest(candidate.encode("utf-8"), self._token)

    def allows(self, scope: str | None) -> bool:
        return scope is None or scope in self.scopes


class ClientRegistry:
    """Registro de tokens e escopos dos projetos autorizados a chamar o Nextor."""

    def __init__(
        self,
        clients: Iterable[Client] = (),
        *,
        allowed_scopes: Iterable[str] = SCOPES,
        allow_adapters: bool = False,
    ) -> None:
        self.allowed_scopes = frozenset(allowed_scopes)
        self.allow_adapters = allow_adapters
        self._clients: dict[str, Client] = {}
        seen: set[bytes] = set()
        for client in clients:
            if client.name in self._clients:
                raise TokenError(f"NexLink client '{client.name}' is configured twice.")
            if client._token in seen:
                raise TokenError(f"NexLink client '{client.name}' reuses the token of another client.")
            seen.add(client._token)
            self._clients[client.name] = client

    def __repr__(self) -> str:
        return f"ClientRegistry(clients={sorted(self._clients)!r})"

    def __len__(self) -> int:
        return len(self._clients)

    @property
    def names(self) -> list[str]:
        return sorted(self._clients)

    @classmethod
    def build(
        cls,
        clients: Mapping[str, tuple[str, str | Iterable[str]]],
        *,
        allowed_scopes: Iterable[str] = SCOPES,
        min_chars: int = MIN_TOKEN_CHARS,
        allow_adapters: bool = False,
    ) -> ClientRegistry:
        """Constroi o registro a partir de `{projeto: (token, escopos)}`."""
        allowed = frozenset(allowed_scopes)
        items = []
        for name, (token, scopes) in clients.items():
            if not _PROJECT.match(name):
                raise TokenError(f"Invalid NexLink client name '{name}'.")
            if not token or len(token) < min_chars:
                raise TokenError(f"The NexLink token of '{name}' must have at least {min_chars} characters.")
            items.append(Client(name, parse_scopes(scopes, allowed=allowed), token.encode("utf-8")))
        return cls(items, allowed_scopes=allowed, allow_adapters=allow_adapters)

    @classmethod
    def from_env(
        cls,
        environ: Mapping[str, str] | None = None,
        env_file: str | Path | None = ".env",
        *,
        allowed_scopes: Iterable[str] = SCOPES,
        min_chars: int = MIN_TOKEN_CHARS,
        allow_adapters: bool = True,
    ) -> ClientRegistry:
        """Le pares `NEXTOR_NEXLINK_CLIENT_<NAME>_TOKEN` e `..._SCOPES` do ambiente ou `.env`.

        Um cliente sem variavel `_SCOPES` nao recebe escopos de acao e so pode ler o manifesto.
        Quando `allow_adapters=True`, tambem permite que um adaptador cadastrado e ativo em
        `nextor.adaptadores` com `id == sender` autentique caso nao esteja nas variaveis de ambiente.
        """
        values = _merged_env(environ, env_file)
        clients: dict[str, tuple[str, str]] = {}
        for key, token in values.items():
            match = _CLIENT_TOKEN.match(key)
            if not match or not token.strip():
                continue
            env_name = match.group(1)
            project = env_name.lower().replace("_", "-")
            scopes = values.get(f"{CLIENT_PREFIX}{env_name}_SCOPES", "")
            clients[project] = (token.strip(), scopes)
        return cls.build(
            clients,
            allowed_scopes=allowed_scopes,
            min_chars=min_chars,
            allow_adapters=allow_adapters,
        )

    def authenticate(self, sender: str, candidate: str | None) -> Client | None:
        """Retorna o `Client` quando `candidate` e o token de `sender`; `None` caso contrario."""
        # Se o adaptador correspondente em nextor.adaptadores foi explicitamente revogado, bloqueia.
        disp = adaptadores.buscar_por_id(sender)
        if disp is not None and not disp.get("ativo", True):
            hmac.compare_digest(b"-" * MIN_TOKEN_CHARS, (candidate or "").encode("utf-8"))
            return None

        client = self._clients.get(sender)
        if client is not None:
            return client if client.matches(candidate) else None

        if self.allow_adapters and candidate and len(candidate.strip()) >= MIN_TOKEN_CHARS:
            encontrado = adaptadores.buscar_por_token(candidate)
            if (
                encontrado is not None
                and encontrado.get("ativo", True)
                and adaptadores.comparar_tokens(str(encontrado.get("id", "")), sender)
            ):
                escopos_raw = encontrado.get("escopos")
                if escopos_raw is None:
                    escopos = self.allowed_scopes
                else:
                    escopos = parse_scopes(escopos_raw, allowed=self.allowed_scopes)
                return Client(sender, escopos, candidate.strip().encode("utf-8"))

        # Mesmo custo de tempo para remetentes desconhecidos.
        hmac.compare_digest(b"-" * MIN_TOKEN_CHARS, (candidate or "").encode("utf-8"))
        return None


def extract_request_token(
    headers: Mapping[str, Any] | None = None,
    args: Mapping[str, Any] | None = None,
) -> str | None:
    """Extrai o token de `Authorization: Bearer`, `X-Nextor-Token` ou `X-API-Key`."""
    if headers:
        lowered = {str(k).lower(): str(v) for k, v in headers.items() if v is not None}
        auth = lowered.get("authorization", "")
        if auth[:7].lower() == "bearer ":
            val = auth[7:].strip()
            if val:
                return val
        for key in ("x-nextor-token", "x-api-key"):
            val = lowered.get(key, "").strip()
            if val:
                return val
    token = adaptadores.extrair_token_requisicao(headers=dict(headers or {}), args=dict(args or {}))
    return token or None


def outgoing_token(
    target: str,
    *,
    env_var: str | None = None,
    environ: Mapping[str, str] | None = None,
    env_file: str | Path | None = ".env",
    min_chars: int = MIN_TOKEN_CHARS,
) -> str:
    """Token que o Nextor envia ao chamar `target`; lanca `TokenError` se ausente ou curto."""
    name = env_var or f"{OUTGOING_PREFIX}{_env_name(target)}"
    token = _merged_env(environ, env_file).get(name, "").strip()
    if not token:
        raise TokenError(f"Set {name} in the environment or in the .env file to call {target}.")
    if len(token) < min_chars:
        raise TokenError(f"{name} is too short: use at least {min_chars} characters.")
    return token
