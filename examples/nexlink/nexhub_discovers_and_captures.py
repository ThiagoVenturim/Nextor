"""NexHub descobre os manifestos do portfolio, consulta a agenda do dia no Nextor e captura uma tarefa.

Execucao offline (sem rede, sem tokens reais):

    python examples/nexlink/nexhub_discovers_and_captures.py

Mostra:
- Descoberta (`nexlink.manifest`) de cada projeto pelo NexHub;
- Pedido (`kind="request"`) de `nextor.day_agenda` e `nextor.capture_task` com `context`;
- Aviso (`kind="notice"`) unidirecional em `nextor.notify` e bloqueio de escopo (`forbidden`)
  quando um projeto sem `gtd:capture` (`nexdash`) tenta criar uma tarefa.
"""

from __future__ import annotations

import json
from typing import Any

from demo_setup import PortfolioDemo, build_portfolio_demo


def run(demo: PortfolioDemo) -> dict[str, Any]:
    nexhub = demo.clients["nexhub"]

    # 1. NexHub coleta o manifesto publicado pelo Nextor
    manifest_reply = nexhub.manifest("nextor", correlation_id="hub-plan-1")
    actions = [a["name"] for a in (manifest_reply.result or {}).get("actions", [])]

    # 2. NexHub pede a agenda do dia do Nextor para planejar os floors sem sobrecarregar o usuario
    agenda_reply = nexhub.request(
        "nextor",
        "nextor.day_agenda",
        {"when": "today", "include_free_blocks": True, "include_tasks": True},
        correlation_id="hub-plan-1",
        context={"floor": "nextor--nexlink", "phase": "planning"},
    )

    # 3. NexHub captura uma tarefa de revisao no Inbox do GTD do Nextor trocando contexto
    capture_reply = nexhub.request(
        "nextor",
        "nextor.capture_task",
        {
            "title": "Revisar PR #48 do protocolo NexLink no Nextor",
            "note": "Verificar manifesto, escopos por projeto e exemplos offline",
            "context": "@trabalho",
            "energy": "media",
        },
        correlation_id="hub-plan-1",
        context={"floor": "nextor--nexlink", "issue": "48"},
    )

    # 4. NexHub envia um aviso (notice) para o Nextor disparar notificacao
    notice_reply = nexhub.notify(
        "nextor",
        "nextor.notify",
        {
            "event": "pr_para_revisar",
            "title": "Floor nextor--nexlink pronto",
            "body": "Os testes offline do protocolo NexLink passaram.",
        },
        correlation_id="hub-plan-1",
        context={"floor": "nextor--nexlink"},
    )

    # 5. NexDash (que so possui escopos de leitura) tenta capturar uma tarefa -> recusado com forbidden
    refused = demo.clients["nexdash"].request(
        "nextor",
        "nextor.capture_task",
        {"title": "Tentativa sem escopo"},
    )

    agenda_res = agenda_reply.result or {}
    task_res = (capture_reply.result or {}).get("task") or {}
    return {
        "protocol": manifest_reply.protocol,
        "correlation_id": capture_reply.correlation_id,
        "nextor_actions": actions,
        "agenda_events": agenda_res.get("total_events", 0),
        "free_blocks": len(agenda_res.get("free_blocks", [])),
        "captured_task_title": task_res.get("titulo"),
        "captured_task_ref": task_res.get("ref_externa"),
        "notice_status": notice_reply.status,
        "notice_result": notice_reply.result,
        "notifications_sent": len(demo.canal_memoria.enviadas),
        "nexdash_capture_refused": refused.error.code.value if refused.error else refused.status,
    }


def main() -> int:
    demo = build_portfolio_demo()
    try:
        print(json.dumps(run(demo), indent=2, ensure_ascii=False))
    finally:
        demo.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
