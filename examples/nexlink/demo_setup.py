"""Configuracao compartilhada dos exemplos do NexLink no Nextor.

Totalmente offline (sem rede, sem chaves reais):
- Cria bancos SQLite isolados em diretorio temporario para o GTD e Coach do Nextor;
- Instancia o `NexLinkServer` real do Nextor (`build_nextor_server`) e servidores simulados
  para os outros 4 projetos do portfolio (`nexhub`, `nexcoder`, `nexdash` e `nexsupport`);
- Gera tokens criptograficos efemeros por par de projetos com escopos minimos;
- Conecta todos os 5 projetos por `RouterTransport` no mesmo processo.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
import secrets
import tempfile
from typing import Any

from nextor.agenda import TZ
from nextor.coach import ArmazenamentoCoach
from nextor.gtd import ArmazenamentoGTD, capturar
from nextor.nexlink import (
    SCOPE_AGENDA_READ,
    SCOPE_ASSISTANT_ASK,
    SCOPE_COACH_READ,
    SCOPE_GTD_CAPTURE,
    SCOPE_GTD_READ,
    SCOPE_GTD_SYNC,
    SCOPE_NOTES_READ,
    SCOPE_NOTES_WRITE,
    SCOPE_NOTIFY_SEND,
    ClientRegistry,
    NexLinkClient,
    NexLinkServer,
    NextorWorkspace,
    ParamsModel,
    RouterTransport,
    build_nextor_server,
)
from nextor.notificacoes.base import CanalNotificacao
from nextor.notificacoes.roteador_notificacoes import RoteadorNotificacoes

PROJECTS = ("nextor", "nexhub", "nexcoder", "nexdash", "nexsupport")

NEXTOR_CLIENT_SCOPES: dict[str, list[str]] = {
    "nexhub": [
        SCOPE_GTD_CAPTURE,
        SCOPE_GTD_READ,
        SCOPE_GTD_SYNC,
        SCOPE_AGENDA_READ,
        SCOPE_NOTES_WRITE,
        SCOPE_NOTES_READ,
        SCOPE_NOTIFY_SEND,
        SCOPE_ASSISTANT_ASK,
        SCOPE_COACH_READ,
    ],
    "nexcoder": [SCOPE_GTD_CAPTURE, SCOPE_NOTIFY_SEND, SCOPE_NOTES_WRITE],
    "nexdash": [SCOPE_GTD_READ, SCOPE_AGENDA_READ, SCOPE_COACH_READ],
    "nexsupport": [SCOPE_GTD_CAPTURE, SCOPE_NOTIFY_SEND],
}


class CanalMemoria(CanalNotificacao):
    """Canal de notificacao em memoria para demonstracoes e testes offline."""

    slug = "telegram"
    nome = "Telegram (Stub Offline)"

    def __init__(self) -> None:
        self.enviadas: list[dict[str, str]] = []

    def configurado(self) -> bool:
        return True

    def enviar(self, titulo: str, corpo: str, urgencia: str = "normal") -> bool:
        self.enviadas.append({"titulo": titulo, "corpo": corpo, "urgencia": urgencia})
        return True


def synthetic_ics_today() -> str:
    """Gera um calendario iCal sintetico para a data de hoje (com uma reuniao com link de video)."""
    hoje = datetime.now(TZ).strftime("%Y%m%d")
    return "\n".join([
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Nextor//NexLink Demo//PT",
        "BEGIN:VEVENT",
        "UID:demo-reuniao-1",
        f"DTSTART:{hoje}T100000",
        f"DTEND:{hoje}T110000",
        "SUMMARY:Revisao de Arquitetura NexLink",
        "DESCRIPTION:Alinhamento em https://meet.jit.si/nextor-nexlink-demo",
        "END:VEVENT",
        "BEGIN:VEVENT",
        "UID:demo-bloco-2",
        f"DTSTART:{hoje}T140000",
        f"DTEND:{hoje}T150000",
        "SUMMARY:Planejamento Semanal",
        "END:VEVENT",
        "END:VCALENDAR",
    ])


class _HubCreateFloorParams(ParamsModel):
    PROPERTIES = {
        "repo": {"type": "string", "minLength": 1, "maxLength": 80, "strip": True},
        "branch": {"type": "string", "minLength": 1, "maxLength": 80, "strip": True},
        "goal": {"type": "string", "minLength": 1, "maxLength": 400, "strip": True},
    }
    REQUIRED = ("repo", "branch", "goal")


class _HubSendMessageParams(ParamsModel):
    PROPERTIES = {
        "agent": {"type": "string", "minLength": 1, "maxLength": 64, "strip": True},
        "text": {"type": "string", "minLength": 1, "maxLength": 1000, "strip": True},
    }
    REQUIRED = ("agent", "text")


class _CoderPipelineParams(ParamsModel):
    PROPERTIES = {
        "repo": {"type": "string", "minLength": 1, "maxLength": 80, "strip": True},
        "suite": {"type": "string", "enum": ["unit", "security", "full"]},
    }
    REQUIRED = ("repo",)
    DEFAULTS = {"suite": "security"}


class _DashDashboardParams(ParamsModel):
    PROPERTIES = {
        "model": {"type": "string", "enum": ["productivity_overview", "support_metrics"]},
        "locale": {"type": "string", "enum": ["pt-BR", "en"]},
    }
    REQUIRED = ()
    DEFAULTS = {"model": "productivity_overview", "locale": "pt-BR"}


class _SupportSuggestParams(ParamsModel):
    PROPERTIES = {
        "ticket_id": {"type": "string", "minLength": 1, "maxLength": 64, "strip": True},
        "subject": {"type": "string", "minLength": 1, "maxLength": 300, "strip": True},
    }
    REQUIRED = ("ticket_id", "subject")


def _build_peer_servers(tokens_by_target: dict[str, dict[str, str]]) -> dict[str, NexLinkServer]:
    """Cria servidores NexLink simulados (offline) para nexhub, nexcoder, nexdash e nexsupport."""
    # 1. NexHub
    hub_reg = ClientRegistry.build(
        {
            "nextor": (tokens_by_target["nexhub"]["nextor"], ["floor:write", "agent:message"]),
            "nexcoder": (tokens_by_target["nexhub"]["nexcoder"], ["agent:message"]),
            "nexsupport": (tokens_by_target["nexhub"]["nexsupport"], ["agent:message"]),
        },
        allowed_scopes={"floor:write", "agent:message"},
    )
    hub_srv = NexLinkServer("nexhub", hub_reg)
    hub_srv.register(
        "hub.create_floor",
        "Create an isolated worktree floor in NexHub.",
        "floor:write",
        _HubCreateFloorParams,
        lambda p, env: {
            "floor": f"{p.repo.lower()}--{p.branch.split('/')[-1]}",
            "branch": p.branch,
            "goal": p.goal,
            "requested_by": env.sender,
            "state": "active",
        },
    )
    hub_srv.register(
        "hub.send_message",
        "Send a message to an active agent on the NexHub canvas.",
        "agent:message",
        _HubSendMessageParams,
        lambda p, env: {"delivered": True, "agent": p.agent, "from": env.sender},
    )

    # 2. NexCoder (faccoder)
    coder_reg = ClientRegistry.build(
        {
            "nextor": (tokens_by_target["nexcoder"]["nextor"], ["pipeline:run"]),
            "nexhub": (tokens_by_target["nexcoder"]["nexhub"], ["pipeline:run"]),
        },
        allowed_scopes={"pipeline:run"},
    )
    coder_srv = NexLinkServer("nexcoder", coder_reg)
    coder_srv.register(
        "coder.run_pipeline",
        "Run code generation or security verification pipeline on a repository.",
        "pipeline:run",
        _CoderPipelineParams,
        lambda p, _env: {
            "repo": p.repo,
            "suite": p.suite,
            "passed": True,
            "checks": ["ruff", "pytest", "check_no_emoji", "secret_scan"],
            "findings": 0,
        },
    )

    # 3. NexDash (askdash)
    dash_reg = ClientRegistry.build(
        {
            "nextor": (tokens_by_target["nexdash"]["nextor"], ["reports:run"]),
            "nexhub": (tokens_by_target["nexdash"]["nexhub"], ["reports:run"]),
            "nexsupport": (tokens_by_target["nexdash"]["nexsupport"], ["reports:run"]),
        },
        allowed_scopes={"reports:run"},
    )
    dash_srv = NexLinkServer("nexdash", dash_reg)
    dash_srv.register(
        "dash.generate_dashboard",
        "Generate a self-contained HTML dashboard and KPI panels.",
        "reports:run",
        _DashDashboardParams,
        lambda p, _env: {
            "model": p.model,
            "locale": p.locale,
            "panels": {"tasks_done": 12, "focus_hours": 18.5, "reading_streak": 7},
            "dashboard_html": f"<!doctype html><html><head><title>{p.model}</title></head><body><main><svg></svg></main></body></html>",
        },
    )

    # 4. NexSupport (Support Engine)
    sup_reg = ClientRegistry.build(
        {
            "nextor": (tokens_by_target["nexsupport"]["nextor"], ["copilot:suggest", "metrics:read"]),
            "nexhub": (tokens_by_target["nexsupport"]["nexhub"], ["copilot:suggest", "metrics:read"]),
        },
        allowed_scopes={"copilot:suggest", "metrics:read"},
    )
    sup_srv = NexLinkServer("nexsupport", sup_reg)
    sup_srv.register(
        "support.suggest_reply",
        "Suggest a grounded reply and next step for an open support ticket.",
        "copilot:suggest",
        _SupportSuggestParams,
        lambda p, _env: {
            "ticket_id": p.ticket_id,
            "reply": f"Recebemos o chamado '{p.subject}'. Limpe o cache em Ajustes e tente novamente.",
            "next_step": "Follow up with tier-2 if error persists after cache reset",
            "tone": "empathetic",
        },
    )

    return {
        "nexhub": hub_srv,
        "nexcoder": coder_srv,
        "nexdash": dash_srv,
        "nexsupport": sup_srv,
    }


@dataclass
class PortfolioDemo:
    tmp_dir: tempfile.TemporaryDirectory
    workspace: NextorWorkspace
    canal_memoria: CanalMemoria
    servers: dict[str, NexLinkServer]
    clients: dict[str, NexLinkClient]
    router: RouterTransport
    tokens: dict[str, dict[str, str]] = field(default_factory=dict)

    @property
    def nextor_server(self) -> NexLinkServer:
        return self.servers["nextor"]

    def close(self) -> None:
        self.tmp_dir.cleanup()


def build_portfolio_demo() -> PortfolioDemo:
    """Monta os 5 projetos do portfolio conectados por NexLink em memoria."""
    tmp = tempfile.TemporaryDirectory()
    base_dir = Path(tmp.name)

    gtd_db = ArmazenamentoGTD(caminho_db=base_dir / "gtd.db")
    coach_db = ArmazenamentoCoach(caminho_db=base_dir / "coach.db")
    notes_file = base_dir / "anotacoes.md"
    canal = CanalMemoria()
    notif_router = RoteadorNotificacoes(canais={"telegram": canal})
    notif_cfg = {
        "horario_silencio": {"ativo": False, "inicio": "22:00", "fim": "07:00"},
        "canais_ativos": ["telegram"],
        "eventos_notificacao": {"lembrete": ["telegram"], "pr_para_revisar": ["telegram"]},
    }

    # Tarefa inicial no GTD para demonstracao
    item_inicial = capturar(
        titulo="Revisar especificacao do protocolo NexLink",
        nota="Garantir comparacao em tempo constante e escopos por projeto",
        contexto="@trabalho",
        energia="alta",
        db=gtd_db,
    )
    item_inicial.estado = "proxima"
    gtd_db.salvar_item(item_inicial)

    def _fake_router(texto: str, **_kwargs: Any) -> dict[str, str]:
        return {"resposta": f"Nextor processou: {texto}", "intencao": "nexlink_assistente"}

    workspace = NextorWorkspace(
        gtd_db=gtd_db,
        coach_db=coach_db,
        notes_file=notes_file,
        ics_content=synthetic_ics_today(),
        notification_router=notif_router,
        notification_config=notif_cfg,
        router_fn=_fake_router,
    )

    # Tokens efemeros por par (target -> sender -> token)
    tokens_by_target: dict[str, dict[str, str]] = {target: {} for target in PROJECTS}
    for target in PROJECTS:
        for sender in PROJECTS:
            if sender != target:
                tokens_by_target[target][sender] = f"nxlk_{target}_{sender}_{secrets.token_urlsafe(18)}"

    nextor_reg = ClientRegistry.build({
        sender: (tokens_by_target["nextor"][sender], scopes)
        for sender, scopes in NEXTOR_CLIENT_SCOPES.items()
    })
    nextor_srv = build_nextor_server(nextor_reg, workspace=workspace)

    peers = _build_peer_servers(tokens_by_target)
    servers = {"nextor": nextor_srv, **peers}
    router = RouterTransport(servers)

    clients: dict[str, NexLinkClient] = {}
    for sender in PROJECTS:
        outgoing = {target: tokens_by_target[target][sender] for target in PROJECTS if target != sender}
        clients[sender] = NexLinkClient(sender, router, tokens=outgoing, env_file=None)

    return PortfolioDemo(
        tmp_dir=tmp,
        workspace=workspace,
        canal_memoria=canal,
        servers=servers,
        clients=clients,
        router=router,
        tokens=tokens_by_target,
    )
