"""NexLink (`nexlink/1`): protocolo comum de comunicacao entre Nextor, NexHub,
NexCoder (faccoder), NexDash (askdash) e NexSupport (Support Engine).

O Nextor expoe suas acoes (capturar tarefa GTD, agenda do dia, listar/processar
tarefas, sincronizar GTD, anotacoes, notificacoes multicanal, assistente e coach)
com escopo por acao e autenticacao de token em tempo constante, e consome os
demais servicos do portfolio pelo cliente `NexLinkClient`.

Uso tipico::

    from nextor.nexlink import ClientRegistry, NexLinkClient, HttpTransport, build_nextor_server

    server = build_nextor_server(ClientRegistry.from_env())
    reply = server.handle_sync(envelope_dict, token)

    client = NexLinkClient("nextor", HttpTransport("http://127.0.0.1:8100"))
    reply_hub = client.request("nexhub", "hub.send_message", {"agent": "coordinator", "text": "..."})

Veja `docs/NEXLINK.md` e `examples/nexlink/` para o catalogo completo e exemplos offline.
"""

from .actions import (
    CATALOG_PORTFOLIO,
    PROJECT,
    AskParams,
    CaptureTaskParams,
    DayAgendaParams,
    ListTasksParams,
    NextorActions,
    NextorWorkspace,
    NotifyParams,
    ProcessTaskParams,
    StudyProgressParams,
    SyncGtdParams,
    WriteNoteParams,
    ReadNotesParams,
    build_nextor_server,
)
from .api import DEFAULT_MAX_BODY_BYTES, STATUS, handle_http_post, http_status
from .client import PATH, HttpTransport, InProcessTransport, NexLinkClient, RouterTransport, Transport
from .protocol import (
    ACTION_PATTERN,
    ID_PATTERN,
    MAX_CONTEXT_CHARS,
    MAX_CONTEXT_KEYS,
    PROJECT_PATTERN,
    PROTOCOL,
    Envelope,
    EnvelopeValidationError,
    ErrorCode,
    ErrorInfo,
    Reply,
    new_id,
)
from .security import (
    CLIENT_PREFIX,
    MIN_TOKEN_CHARS,
    OUTGOING_PREFIX,
    SCOPE_AGENDA_READ,
    SCOPE_ASSISTANT_ASK,
    SCOPE_COACH_READ,
    SCOPE_GTD_CAPTURE,
    SCOPE_GTD_READ,
    SCOPE_GTD_SYNC,
    SCOPE_NOTES_READ,
    SCOPE_NOTES_WRITE,
    SCOPE_NOTIFY_SEND,
    SCOPES,
    Client,
    ClientRegistry,
    TokenError,
    extract_request_token,
    outgoing_token,
    parse_scopes,
    read_env_file,
)
from .server import MANIFEST_ACTION, Action, ActionError, ActionSpec, Manifest, NexLinkServer, ParamsModel

__all__ = [
    "ACTION_PATTERN",
    "CATALOG_PORTFOLIO",
    "CLIENT_PREFIX",
    "DEFAULT_MAX_BODY_BYTES",
    "ID_PATTERN",
    "MANIFEST_ACTION",
    "MAX_CONTEXT_CHARS",
    "MAX_CONTEXT_KEYS",
    "MIN_TOKEN_CHARS",
    "OUTGOING_PREFIX",
    "PATH",
    "PROJECT",
    "PROJECT_PATTERN",
    "PROTOCOL",
    "SCOPES",
    "SCOPE_AGENDA_READ",
    "SCOPE_ASSISTANT_ASK",
    "SCOPE_COACH_READ",
    "SCOPE_GTD_CAPTURE",
    "SCOPE_GTD_READ",
    "SCOPE_GTD_SYNC",
    "SCOPE_NOTES_READ",
    "SCOPE_NOTES_WRITE",
    "SCOPE_NOTIFY_SEND",
    "STATUS",
    "Action",
    "ActionError",
    "ActionSpec",
    "AskParams",
    "CaptureTaskParams",
    "Client",
    "ClientRegistry",
    "DayAgendaParams",
    "Envelope",
    "EnvelopeValidationError",
    "ErrorCode",
    "ErrorInfo",
    "HttpTransport",
    "InProcessTransport",
    "ListTasksParams",
    "Manifest",
    "NexLinkClient",
    "NexLinkServer",
    "NextorActions",
    "NextorWorkspace",
    "NotifyParams",
    "ParamsModel",
    "ProcessTaskParams",
    "ReadNotesParams",
    "Reply",
    "RouterTransport",
    "StudyProgressParams",
    "SyncGtdParams",
    "TokenError",
    "Transport",
    "WriteNoteParams",
    "build_nextor_server",
    "extract_request_token",
    "handle_http_post",
    "http_status",
    "new_id",
    "outgoing_token",
    "parse_scopes",
    "read_env_file",
]
