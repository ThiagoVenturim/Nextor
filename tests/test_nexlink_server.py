"""Testes offline do servidor NexLink do Nextor: manifesto, autenticacao, escopos, acoes e logs sem segredo."""

from __future__ import annotations

import logging
from pathlib import Path

from nextor.coach import ArmazenamentoCoach
from nextor.gtd import ArmazenamentoGTD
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
    ErrorCode,
    InProcessTransport,
    NexLinkClient,
    NextorWorkspace,
    RouterTransport,
    build_nextor_server,
)
from nextor.notificacoes.base import CanalNotificacao
from nextor.notificacoes.roteador_notificacoes import RoteadorNotificacoes

HUB = "hub-token-0123456789abcdef"
CODER = "coder-token-0123456789abcdef"
DASH = "dash-token-0123456789abcdef"
SECRET_TEXT = "segredo-privado-nao-vazar@example.com"


class _CanalFalso(CanalNotificacao):
    slug = "telegram"
    nome = "Telegram Stub"

    def __init__(self) -> None:
        self.mensagens: list[dict[str, str]] = []

    def configurado(self) -> bool:
        return True

    def enviar(self, titulo: str, corpo: str, urgencia: str = "normal") -> bool:
        self.mensagens.append({"titulo": titulo, "corpo": corpo, "urgencia": urgencia})
        return True


def make_registry() -> ClientRegistry:
    return ClientRegistry.build({
        "nexhub": (
            HUB,
            [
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
        ),
        "nexcoder": (CODER, [SCOPE_GTD_CAPTURE, SCOPE_NOTIFY_SEND]),
        "nexdash": (DASH, [SCOPE_GTD_READ, SCOPE_AGENDA_READ, SCOPE_COACH_READ]),
    })


def make_workspace(tmp_path: Path) -> tuple[NextorWorkspace, _CanalFalso]:
    canal = _CanalFalso()
    notif_router = RoteadorNotificacoes(canais={"telegram": canal})
    notif_cfg = {
        "horario_silencio": {"ativo": False, "inicio": "22:00", "fim": "07:00"},
        "canais_ativos": ["telegram"],
        "eventos_notificacao": {"lembrete": ["telegram"]},
    }
    ics = (
        "BEGIN:VCALENDAR\nVERSION:2.0\nBEGIN:VEVENT\nUID:ev-1\n"
        "DTSTART:20261130T100000\nDTEND:20261130T110000\n"
        "SUMMARY:Reuniao de Alinhamento\nDESCRIPTION:https://meet.jit.si/demo\n"
        "END:VEVENT\nEND:VCALENDAR"
    )
    ws = NextorWorkspace(
        gtd_db=ArmazenamentoGTD(caminho_db=tmp_path / "gtd.db"),
        coach_db=ArmazenamentoCoach(caminho_db=tmp_path / "coach.db"),
        notes_file=tmp_path / "anotacoes.md",
        ics_content=ics,
        notification_router=notif_router,
        notification_config=notif_cfg,
        router_fn=lambda txt, **_kw: {"resposta": f"Eco: {txt}", "intencao": "conversa"},
        sync_fn=lambda **_kw: {"nextor": {"status": "ok", "novas": 0}},
    )
    return ws, canal


def envelope(action: str, params=None, sender: str = "nexhub", **kwargs) -> dict:
    body = {"sender": sender, "target": "nextor", "action": action, "params": params or {}}
    body.update(kwargs)
    return body


def test_manifest_lista_acoes_e_escopos(tmp_path: Path) -> None:
    ws, _ = make_workspace(tmp_path)
    srv = build_nextor_server(make_registry(), workspace=ws)
    reply = srv.handle_sync(envelope("nexlink.manifest"), HUB)
    assert reply.ok
    actions = {a["name"]: a["scope"] for a in reply.result["actions"]}
    assert actions["nexlink.manifest"] is None
    assert actions["nextor.capture_task"] == SCOPE_GTD_CAPTURE
    assert actions["nextor.day_agenda"] == SCOPE_AGENDA_READ
    assert actions["nextor.notify"] == SCOPE_NOTIFY_SEND
    assert actions["nextor.study_progress"] == SCOPE_COACH_READ


def test_token_deve_pertencer_ao_remetente(tmp_path: Path) -> None:
    ws, _ = make_workspace(tmp_path)
    srv = build_nextor_server(make_registry(), workspace=ws)
    for sender, token in (("nexhub", None), ("nexhub", "wrong-token-0123456789"), ("nexhub", CODER), ("other", HUB)):
        reply = srv.handle_sync(envelope("nextor.day_agenda", sender=sender), token)
        assert reply.error is not None and reply.error.code == ErrorCode.UNAUTHORIZED
        dumped = reply.model_dump_json()
        assert HUB not in dumped and CODER not in dumped


def test_escopo_por_acao(tmp_path: Path) -> None:
    ws, _ = make_workspace(tmp_path)
    srv = build_nextor_server(make_registry(), workspace=ws)

    # nexdash nao tem gtd:capture
    refused = srv.handle_sync(
        envelope("nextor.capture_task", {"title": "Nova tarefa"}, sender="nexdash"),
        DASH,
    )
    assert refused.error is not None and refused.error.code == ErrorCode.FORBIDDEN

    # mas nexdash tem agenda:read
    allowed = srv.handle_sync(envelope("nextor.day_agenda", sender="nexdash"), DASH)
    assert allowed.ok


def test_erros_sao_genericos_e_nao_ecoam_valores(tmp_path: Path) -> None:
    ws, _ = make_workspace(tmp_path)
    srv = build_nextor_server(make_registry(), workspace=ws)

    assert srv.handle_sync(envelope("nextor.delete_all"), HUB).error.code == ErrorCode.UNKNOWN_ACTION
    wrong = srv.handle_sync({**envelope("nextor.day_agenda"), "target": "nexdash"}, HUB)
    assert wrong.error.code == ErrorCode.WRONG_TARGET

    broken = srv.handle_sync({"sender": "nexhub", "params": {"secret": SECRET_TEXT}}, HUB)
    assert broken.error.code == ErrorCode.INVALID_ENVELOPE and broken.in_reply_to is None
    assert SECRET_TEXT not in broken.model_dump_json()

    bad_params = srv.handle_sync(
        envelope("nextor.capture_task", {"title": "T", "unknown_field": SECRET_TEXT}),
        HUB,
    )
    assert bad_params.error.code == ErrorCode.INVALID_PARAMS
    assert SECRET_TEXT not in bad_params.model_dump_json()
    assert bad_params.error.details and all("loc" in d and "type" in d for d in bad_params.error.details)


def test_acoes_nextor_e_logs_sem_segredo(tmp_path: Path, caplog) -> None:
    ws, canal = make_workspace(tmp_path)
    srv = build_nextor_server(make_registry(), workspace=ws)

    with caplog.at_level(logging.INFO):
        cap = srv.handle_sync(
            envelope(
                "nextor.capture_task",
                {"title": "Revisar PR #48", "context": "@trabalho"},
                correlation_id="corr-99",
                context={"issue": "48"},
            ),
            HUB,
        )
    assert cap.ok and cap.correlation_id == "corr-99"
    task_id = cap.result["task"]["id"]
    assert cap.result["task"]["ref_externa"] == "nexlink:nexhub:issue=48"
    assert HUB not in caplog.text and "Revisar PR #48" not in caplog.text
    assert "action=nextor.capture_task outcome=ok correlation=corr-99" in caplog.text

    # Promove para proxima e lista
    proc = srv.handle_sync(
        envelope("nextor.process_task", {"task_id": task_id, "target_state": "proxima"}),
        HUB,
    )
    assert proc.ok and proc.result["task"]["estado"] == "proxima"

    listed = srv.handle_sync(
        envelope("nextor.list_tasks", {"state": "proxima", "context": "@trabalho"}, sender="nexdash"),
        DASH,
    )
    assert listed.ok and listed.result["total"] == 1

    # Anotacoes
    assert srv.handle_sync(envelope("nextor.write_note", {"text": "Nota via NexLink"}), HUB).ok
    notes = srv.handle_sync(envelope("nextor.read_notes", {"limit": 5}), HUB)
    assert notes.ok and notes.result["total"] == 1

    # Notificacao, assistente, sincronizacao e coach
    notif = srv.handle_sync(
        envelope("nextor.notify", {"title": "Aviso", "body": "Tudo pronto"}),
        HUB,
    )
    assert notif.ok and notif.result["sent"] and len(canal.mensagens) == 1

    ask = srv.handle_sync(envelope("nextor.ask", {"text": "bom dia"}), HUB)
    assert ask.ok and ask.result["reply"] == "Eco: bom dia"

    sync = srv.handle_sync(envelope("nextor.sync_gtd", {"sources": ["nextor"]}), HUB)
    assert sync.ok and sync.result["sources"]["nextor"]["status"] == "ok"

    coach = srv.handle_sync(envelope("nextor.study_progress", {}), HUB)
    assert coach.ok and coach.result["level"] >= 1


def test_notice_e_falha_interna_logada_por_tipo(tmp_path: Path, caplog) -> None:
    ws, _ = make_workspace(tmp_path)
    srv = build_nextor_server(make_registry(), workspace=ws)

    notice = srv.handle_sync(
        envelope("nextor.write_note", {"text": "Aviso unidirecional"}, kind="notice"),
        HUB,
    )
    assert notice.ok and notice.result is None

    def boom(_params, _env):
        raise RuntimeError(f"leak {SECRET_TEXT}")

    srv.actions["nextor.day_agenda"] = srv.actions["nextor.day_agenda"].__class__(
        "nextor.day_agenda",
        "x",
        SCOPE_AGENDA_READ,
        srv.actions["nextor.day_agenda"].params,
        boom,
    )
    with caplog.at_level(logging.WARNING):
        reply = srv.handle_sync(envelope("nextor.day_agenda"), HUB)
    assert reply.error.code == ErrorCode.FAILED
    assert SECRET_TEXT not in reply.model_dump_json()
    assert "RuntimeError" in caplog.text and SECRET_TEXT not in caplog.text


def test_client_in_process_e_router_transport(tmp_path: Path) -> None:
    ws, _ = make_workspace(tmp_path)
    srv = build_nextor_server(make_registry(), workspace=ws)

    client = NexLinkClient(
        "nexdash",
        InProcessTransport(srv),
        environ={"NEXTOR_NEXLINK_TOKEN_NEXTOR": DASH},
        env_file=None,
    )
    reply = client.request("nextor", "nextor.day_agenda", context={"run": "r1"})
    assert reply.ok and reply.target == "nexdash" and reply.sender == "nextor"
    assert client.manifest("nextor").ok
    assert DASH not in repr(client)

    router = RouterTransport([srv])
    routed_client = NexLinkClient("nexhub", router, tokens={"nextor": HUB, "nexsupport": HUB})
    assert routed_client.request("nextor", "nextor.day_agenda").ok
    missing_target = routed_client.request("nexsupport", "support.metrics")
    assert missing_target.error.code == ErrorCode.UNAVAILABLE
