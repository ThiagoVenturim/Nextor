"""Catalogo de acoes do Nextor no protocolo NexLink.

=========================  =================  ===========================================================
Acao                       Escopo             O que faz
=========================  =================  ===========================================================
`nextor.capture_task`      `gtd:capture`      Captura tarefa no Inbox do GTD (reusa `nextor.gtd.capturar`)
`nextor.day_agenda`        `agenda:read`      Agenda do dia: eventos, reunioes, blocos livres e GTD
`nextor.list_tasks`        `gtd:read`         Lista tarefas GTD por estado e contexto
`nextor.process_task`      `gtd:capture`      Processa item do GTD (proxima, feito, projeto, leitura...)
`nextor.sync_gtd`          `gtd:sync`         Sincroniza GTD com Notion, GitHub e anotacoes
`nextor.write_note`        `notes:write`      Salva uma anotacao rapida com carimbo de data/hora
`nextor.read_notes`        `notes:read`       Le as ultimas anotacoes rapidas
`nextor.notify`            `notify:send`      Envia aviso pelos canais ativos de notificacao
`nextor.ask`               `assistant:ask`    Pergunta/comando via pipeline sem voz de `/v1/assistente`
`nextor.study_progress`    `coach:read`       Resumo do Coach de Estudos (licao do dia, XP, nivel, streak)
`nexlink.manifest`         nenhum             Lista o manifesto de acoes acima e o JSON schema de cada uma
=========================  =================  ===========================================================
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from .. import agenda, config
from ..coach import ArmazenamentoCoach, acao_do_dia, obter_ou_criar_plano_padrao, resumo as resumo_coach
from ..gtd import ArmazenamentoGTD, agenda_do_dia, capturar, processar
from ..gtd.configuracao import CANAIS_NOTIFICACAO
from ..gtd.integracoes import sincronizar_tudo
from ..gtd.modelos import CONTEXTOS_PERMITIDOS, ENERGIAS_PERMITIDAS, ESTADOS_ITEM
from ..notificacoes.base import URGENCIAS
from ..notificacoes.roteador_notificacoes import EVENTOS_PERMITIDOS, RoteadorNotificacoes, notificar
from .protocol import Envelope, ErrorCode
from .security import (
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
)
from .server import ActionError, NexLinkServer, ParamsModel

PROJECT = "nextor"

CATALOG_PORTFOLIO: dict[str, dict[str, Any]] = {
    "nextor": {
        "title": "Nextor (assistente pessoal, GTD, agenda, estudos e notificacoes)",
        "actions": [
            "nextor.capture_task",
            "nextor.day_agenda",
            "nextor.list_tasks",
            "nextor.process_task",
            "nextor.sync_gtd",
            "nextor.write_note",
            "nextor.read_notes",
            "nextor.notify",
            "nextor.ask",
            "nextor.study_progress",
        ],
    },
    "nexhub": {
        "title": "NexHub (orquestrador de floors e agentes)",
        "actions": ["hub.create_floor", "hub.send_message", "hub.floor_status", "hub.list_manifests"],
    },
    "nexcoder": {
        "title": "NexCoder / faccoder (fabrica de codigo e testes de seguranca)",
        "actions": ["coder.run_pipeline", "coder.security_scan", "coder.review_diff"],
    },
    "nexdash": {
        "title": "NexDash / askdash (motor de relatorios e dashboards)",
        "actions": ["dash.generate_dashboard", "dash.run_report", "dash.list_models"],
    },
    "nexsupport": {
        "title": "NexSupport / Support Engine (ingestao, copiloto e metricas de suporte)",
        "actions": ["support.ingest", "support.suggest_reply", "support.metrics"],
    },
}


class CaptureTaskParams(ParamsModel):
    PROPERTIES = {
        "title": {"type": "string", "minLength": 1, "maxLength": 300, "strip": True},
        "note": {"type": "string", "maxLength": 4000, "strip": True},
        "context": {"type": "string", "enum": list(CONTEXTOS_PERMITIDOS)},
        "energy": {"type": "string", "enum": list(ENERGIAS_PERMITIDAS)},
        "due_date": {"type": "string", "minLength": 10, "maxLength": 10, "strip": True},
        "external_ref": {"type": "string", "maxLength": 200, "strip": True},
    }
    REQUIRED = ("title",)
    DEFAULTS = {
        "note": "",
        "context": "@qualquer",
        "energy": "media",
        "due_date": None,
        "external_ref": None,
    }


class DayAgendaParams(ParamsModel):
    PROPERTIES = {
        "when": {"type": "string", "enum": ["today", "week", "hoje", "semana"]},
        "include_free_blocks": {"type": "boolean"},
        "include_tasks": {"type": "boolean"},
    }
    REQUIRED = ()
    DEFAULTS = {
        "when": "today",
        "include_free_blocks": True,
        "include_tasks": True,
    }


class ListTasksParams(ParamsModel):
    PROPERTIES = {
        "state": {"type": "string", "enum": list(ESTADOS_ITEM)},
        "context": {"type": "string", "enum": list(CONTEXTOS_PERMITIDOS)},
        "limit": {"type": "integer", "minimum": 1, "maximum": 100},
    }
    REQUIRED = ()
    DEFAULTS = {
        "state": "proxima",
        "context": None,
        "limit": 25,
    }


class ProcessTaskParams(ParamsModel):
    PROPERTIES = {
        "task_id": {"type": "string", "minLength": 1, "maxLength": 64, "strip": True},
        "target_state": {
            "type": "string",
            "enum": ["inbox", "proxima", "aguardando", "algum_dia", "feito", "lixo", "projeto", "leitura"],
        },
        "context": {"type": "string", "enum": list(CONTEXTOS_PERMITIDOS)},
        "due_date": {"type": "string", "minLength": 10, "maxLength": 10, "strip": True},
    }
    REQUIRED = ("task_id", "target_state")
    DEFAULTS = {
        "context": None,
        "due_date": None,
    }


class SyncGtdParams(ParamsModel):
    PROPERTIES = {
        "sources": {
            "type": "array",
            "minItems": 1,
            "maxItems": 5,
            "items": {"type": "string", "enum": ["notion", "github", "nextor"]},
        }
    }
    REQUIRED = ()
    DEFAULTS = {"sources": None}


class WriteNoteParams(ParamsModel):
    PROPERTIES = {
        "text": {"type": "string", "minLength": 1, "maxLength": 2000, "strip": True},
    }
    REQUIRED = ("text",)
    DEFAULTS = {}


class ReadNotesParams(ParamsModel):
    PROPERTIES = {
        "limit": {"type": "integer", "minimum": 1, "maximum": 100},
    }
    REQUIRED = ()
    DEFAULTS = {"limit": 20}


class NotifyParams(ParamsModel):
    PROPERTIES = {
        "event": {"type": "string", "enum": list(EVENTOS_PERMITIDOS)},
        "title": {"type": "string", "minLength": 1, "maxLength": 200, "strip": True},
        "body": {"type": "string", "minLength": 1, "maxLength": 2000, "strip": True},
        "urgency": {"type": "string", "enum": list(URGENCIAS)},
        "channels": {
            "type": "array",
            "minItems": 1,
            "maxItems": 5,
            "items": {"type": "string", "enum": list(CANAIS_NOTIFICACAO)},
        },
    }
    REQUIRED = ("title", "body")
    DEFAULTS = {
        "event": "lembrete",
        "urgency": "normal",
        "channels": None,
    }


class AskParams(ParamsModel):
    PROPERTIES = {
        "text": {"type": "string", "minLength": 1, "maxLength": 2000, "strip": True},
    }
    REQUIRED = ("text",)
    DEFAULTS = {}


class StudyProgressParams(ParamsModel):
    PROPERTIES = {
        "plan_id": {"type": "string", "maxLength": 64, "strip": True},
    }
    REQUIRED = ()
    DEFAULTS = {"plan_id": ""}


def _serialize_datetime(value: Any) -> Any:
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


def _ensure_tz_events(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Garante que `inicio` e `fim` com datetime sem fuso recebam `agenda.TZ` antes de `analisar_dia`."""
    normalized: list[dict[str, Any]] = []
    for ev in events:
        item = dict(ev)
        for key in ("inicio", "fim"):
            dt_val = item.get(key)
            if isinstance(dt_val, datetime) and dt_val.tzinfo is None:
                item[key] = dt_val.replace(tzinfo=agenda.TZ)
        normalized.append(item)
    return normalized


def _serialize_event(ev: dict[str, Any]) -> dict[str, Any]:
    return {
        "uid": str(ev.get("uid", "")),
        "title": str(ev.get("titulo", "")),
        "start": _serialize_datetime(ev.get("inicio")),
        "end": _serialize_datetime(ev.get("fim")),
        "time": str(ev.get("horario", "")),
        "all_day": bool(ev.get("dia_inteiro", False)),
        "is_meeting": bool(ev.get("eh_reuniao", False)),
        "video_link": ev.get("link_video"),
        "duration_minutes": int(ev.get("duracao_minutos", 0)),
    }


def _serialize_block(block: dict[str, Any]) -> dict[str, Any]:
    return {
        "start": str(block.get("inicio_str") or _serialize_datetime(block.get("inicio"))),
        "end": str(block.get("fim_str") or _serialize_datetime(block.get("fim"))),
        "duration_minutes": int(block.get("duracao_minutos", 0)),
        "title": str(block.get("titulo", "")),
        "context": str(block.get("contexto", "")),
    }


class NextorWorkspace:
    """Dependencias injetaveis do Nextor para execucao real ou 100% isolada em testes offline."""

    def __init__(
        self,
        *,
        gtd_db: ArmazenamentoGTD | None = None,
        coach_db: ArmazenamentoCoach | None = None,
        notes_file: Path | None = None,
        ics_content: str | bytes | None = None,
        notification_router: RoteadorNotificacoes | None = None,
        notification_config: dict[str, Any] | None = None,
        router_fn: Callable[..., dict[str, Any]] | None = None,
        sync_fn: Callable[..., dict[str, Any]] | None = None,
    ) -> None:
        self._gtd_db = gtd_db
        self._coach_db = coach_db
        self._notes_file = notes_file
        self.ics_content = ics_content
        self.notification_router = notification_router
        self.notification_config = notification_config
        self.router_fn = router_fn
        self.sync_fn = sync_fn

    @property
    def gtd_db(self) -> ArmazenamentoGTD:
        if self._gtd_db is None:
            self._gtd_db = ArmazenamentoGTD()
        return self._gtd_db

    @property
    def coach_db(self) -> ArmazenamentoCoach:
        if self._coach_db is None:
            self._coach_db = ArmazenamentoCoach()
        return self._coach_db

    @property
    def notes_file(self) -> Path:
        return self._notes_file if self._notes_file is not None else config.ANOTACOES


class NextorActions:
    """Handlers das acoes expostas pelo Nextor no NexLink."""

    def __init__(self, workspace: NextorWorkspace | None = None) -> None:
        self.workspace = workspace or NextorWorkspace()

    def capture_task(self, params: CaptureTaskParams, envelope: Envelope) -> dict[str, Any]:
        ref = params.external_ref
        if not ref and envelope.context:
            parts = [f"{k}={v}" for k, v in sorted(envelope.context.items())]
            ref = f"nexlink:{envelope.sender}:{','.join(parts)}"[:200]
        item = capturar(
            titulo=params.title,
            nota=params.note,
            contexto=params.context,
            energia=params.energy,
            prazo=params.due_date,
            origem=f"nexlink:{envelope.sender}",
            ref_externa=ref,
            db=self.workspace.gtd_db,
        )
        return {
            "task": item.to_dict(),
            "captured_by": envelope.sender,
            "context_echo": dict(envelope.context),
        }

    def day_agenda(self, params: DayAgendaParams, _envelope: Envelope) -> dict[str, Any]:
        when = (params.when or "today").lower()
        is_week = when in ("week", "semana")

        if self.workspace.ics_content is not None:
            raw_evs = (
                agenda.eventos_semana(ics_conteudo=self.workspace.ics_content)
                if is_week
                else agenda.eventos_dia(ics_conteudo=self.workspace.ics_content)
            )
            evs = _ensure_tz_events(raw_evs)
            analise = agenda.analisar_dia(evs)
            res = agenda_do_dia(db=self.workspace.gtd_db)
            eventos_out = [_serialize_event(e) for e in evs]
            blocos_out = [_serialize_block(b) for b in analise.get("blocos_livres", [])]
            sugestoes_out = [_serialize_block(s) for s in analise.get("sugestoes_timeboxing", [])]
            dia_cheio = bool(analise.get("dia_cheio", False))
            motivo_cheio = str(analise.get("motivo_dia_cheio", ""))
        else:
            res = agenda_do_dia(db=self.workspace.gtd_db)
            if is_week:
                evs_sem = agenda.eventos_semana()
                eventos_out = [_serialize_event(e) for e in evs_sem]
            else:
                eventos_out = [_serialize_event(e) for e in res.get("eventos_agenda", [])]
            blocos_out = [_serialize_block(b) for b in res.get("blocos_livres", [])]
            sugestoes_out = [_serialize_block(s) for s in res.get("sugestoes_timeboxing", [])]
            dia_cheio = bool(res.get("dia_cheio", False))
            motivo_cheio = str(res.get("motivo_dia_cheio", ""))

        if self.workspace.ics_content is not None:
            all_week = _ensure_tz_events(agenda.eventos_proximos(dias=7, ics_conteudo=self.workspace.ics_content))
            proxima = agenda.proxima_reuniao(eventos=all_week)
        else:
            proxima = agenda.proxima_reuniao()
        out: dict[str, Any] = {
            "date": res.get("data"),
            "when": "week" if is_week else "today",
            "events": eventos_out,
            "total_events": len(eventos_out),
            "busy_day": dia_cheio,
            "busy_reason": motivo_cheio,
            "next_meeting": _serialize_event(proxima) if proxima else None,
            "reading": res.get("leitura"),
            "summary": res.get("resumo_falado", ""),
        }
        if params.include_free_blocks:
            out["free_blocks"] = blocos_out
            out["timeboxing_suggestions"] = sugestoes_out
        if params.include_tasks:
            out["urgent_tasks"] = res.get("acoes_urgentes", [])
            out["next_actions"] = res.get("proximas_acoes", [])
        return out

    def list_tasks(self, params: ListTasksParams, _envelope: Envelope) -> dict[str, Any]:
        items = self.workspace.gtd_db.listar_itens(estado=params.state, contexto=params.context)
        sliced = [i.to_dict() for i in items[: params.limit]]
        return {
            "state": params.state,
            "context": params.context,
            "total": len(items),
            "tasks": sliced,
        }

    def process_task(self, params: ProcessTaskParams, _envelope: Envelope) -> dict[str, Any]:
        try:
            updated = processar(
                item_id=params.task_id,
                novo_estado=params.target_state,
                novo_contexto=params.context,
                prazo=params.due_date,
                db=self.workspace.gtd_db,
            )
        except ValueError as exc:
            raise ActionError(ErrorCode.INVALID_PARAMS, str(exc)) from exc
        return {
            "task_id": params.task_id,
            "target_state": params.target_state,
            "deleted": updated is None,
            "task": updated.to_dict() if updated is not None else None,
        }

    def sync_gtd(self, params: SyncGtdParams, _envelope: Envelope) -> dict[str, Any]:
        fn = self.workspace.sync_fn or sincronizar_tudo
        result = fn(db=self.workspace.gtd_db, fontes=params.sources, caminho_anotacoes=self.workspace.notes_file)
        return {"sources": result}

    def write_note(self, params: WriteNoteParams, envelope: Envelope) -> dict[str, Any]:
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M")
        note_path = self.workspace.notes_file
        note_path.parent.mkdir(parents=True, exist_ok=True)
        with note_path.open("a", encoding="utf-8") as f:
            f.write(f"- [{timestamp}] ({envelope.sender}) {params.text}\n")
        return {"written": True, "timestamp": timestamp, "sender": envelope.sender}

    def read_notes(self, params: ReadNotesParams, _envelope: Envelope) -> dict[str, Any]:
        note_path = self.workspace.notes_file
        if not note_path.is_file():
            return {"total": 0, "notes": []}
        lines = [ln.strip() for ln in note_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
        selected = lines[-params.limit :]
        return {"total": len(lines), "notes": selected}

    def notify(self, params: NotifyParams, _envelope: Envelope) -> dict[str, Any]:
        if self.workspace.notification_router is not None:
            res = self.workspace.notification_router.notificar(
                evento=params.event,
                titulo=params.title,
                corpo=params.body,
                urgencia=params.urgency,
                canais_especificos=params.channels,
                config_usuario=self.workspace.notification_config or {},
            )
        else:
            res = notificar(
                evento=params.event,
                titulo=params.title,
                corpo=params.body,
                urgencia=params.urgency,
                canais_especificos=params.channels,
                config_usuario=self.workspace.notification_config,
            )
        return {
            "sent": bool(res.get("sucesso", False)),
            "silenced": bool(res.get("silenciado", False)),
            "dispatched": list(res.get("despachados", [])),
            "failed": list(res.get("falhas", [])),
        }

    def ask(self, params: AskParams, envelope: Envelope) -> dict[str, Any]:
        roteador_fn = self.workspace.router_fn
        if roteador_fn is None:
            try:
                from ..roteador import rotear as roteador_padrao
                roteador_fn = roteador_padrao
            except Exception:
                roteador_fn = None
        if roteador_fn is None:
            raise ActionError(ErrorCode.UNAVAILABLE, "The Nextor router is not available.")

        try:
            res = roteador_fn(params.text, canal="remoto", id_dispositivo=f"nexlink:{envelope.sender}")
        except TypeError:
            res = roteador_fn(params.text)
        if isinstance(res, str):
            res = {"resposta": res, "intencao": "conversa"}
        return {
            "reply": str(res.get("resposta", "")),
            "intent": str(res.get("intencao", "")),
            "sender": envelope.sender,
        }

    def study_progress(self, params: StudyProgressParams, _envelope: Envelope) -> dict[str, Any]:
        banco = self.workspace.coach_db
        plano = banco.obter_plano(params.plan_id) if params.plan_id else obter_ou_criar_plano_padrao(banco)
        if not plano:
            raise ActionError(ErrorCode.UNAVAILABLE, "No active study plan found.")
        dados = resumo_coach(plano, db=banco)
        acao = acao_do_dia(plano, db=banco, verificar_dia_saturado=False)
        recurso = banco.obter_recurso(acao.recurso_id) if acao else None
        return {
            "plan_id": plano.id,
            "track": dados.get("trilha", {}).get("titulo", "") if dados.get("trilha") else "",
            "completed": dados.get("concluidas", 0),
            "total_actions": dados.get("total_acoes", 0),
            "percent": dados.get("percentual", 0),
            "level": dados.get("nivel", 1),
            "xp_total": dados.get("xp_total", 0),
            "streak": dados.get("streak", 0),
            "today_lesson": recurso.to_dict() if recurso else None,
        }


def build_nextor_server(
    registry: ClientRegistry | None = None,
    *,
    workspace: NextorWorkspace | None = None,
    project: str = PROJECT,
    version: str = "0.1.0",
) -> NexLinkServer:
    """Cria o servidor NexLink com o catalogo completo de acoes do Nextor."""
    reg = registry if registry is not None else ClientRegistry.from_env()
    server = NexLinkServer(project, reg, version=version)
    actions = NextorActions(workspace)

    server.register(
        "nextor.capture_task",
        "Capture a task or action item into the Nextor GTD Inbox with context and correlation metadata.",
        SCOPE_GTD_CAPTURE,
        CaptureTaskParams,
        actions.capture_task,
    )
    server.register(
        "nextor.day_agenda",
        "Return the daily or weekly agenda, meetings, free time blocks, reading goal and urgent GTD actions.",
        SCOPE_AGENDA_READ,
        DayAgendaParams,
        actions.day_agenda,
    )
    server.register(
        "nextor.list_tasks",
        "List GTD tasks filtered by state and context.",
        SCOPE_GTD_READ,
        ListTasksParams,
        actions.list_tasks,
    )
    server.register(
        "nextor.process_task",
        "Move or clarify a GTD task to another state (proxima, aguardando, algum_dia, feito, projeto, leitura, lixo).",
        SCOPE_GTD_CAPTURE,
        ProcessTaskParams,
        actions.process_task,
    )
    server.register(
        "nextor.sync_gtd",
        "Trigger GTD synchronization across configured sources (Notion, GitHub, Nextor notes).",
        SCOPE_GTD_SYNC,
        SyncGtdParams,
        actions.sync_gtd,
    )
    server.register(
        "nextor.write_note",
        "Append a timestamped quick note to Nextor without voice side effects.",
        SCOPE_NOTES_WRITE,
        WriteNoteParams,
        actions.write_note,
    )
    server.register(
        "nextor.read_notes",
        "Read recent quick notes from Nextor.",
        SCOPE_NOTES_READ,
        ReadNotesParams,
        actions.read_notes,
    )
    server.register(
        "nextor.notify",
        "Send a notification through Nextor multichannel notification router respecting quiet hours.",
        SCOPE_NOTIFY_SEND,
        NotifyParams,
        actions.notify,
    )
    server.register(
        "nextor.ask",
        "Route a natural-language question or command through the unified Nextor assistant pipeline without audio side effects.",
        SCOPE_ASSISTANT_ASK,
        AskParams,
        actions.ask,
    )
    server.register(
        "nextor.study_progress",
        "Return the Study Coach progress (XP, level, streak and today recommended lesson).",
        SCOPE_COACH_READ,
        StudyProgressParams,
        actions.study_progress,
    )
    server.nextor_actions = actions  # type: ignore[attr-defined]
    return server
