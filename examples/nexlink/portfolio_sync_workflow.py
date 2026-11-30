"""Fluxo cruzado: NexCoder, NexSupport e NexDash conversam com o Nextor via NexLink.

Execucao offline (sem rede):

    python examples/nexlink/portfolio_sync_workflow.py

Demonstra:
1. NexCoder termina uma pipeline e avisa (`notify`) o Nextor + registra nota tecnica (`nextor.write_note`);
2. NexSupport captura uma tarefa de follow-up no GTD do Nextor (`nextor.capture_task`);
3. NexDash le as tarefas ativas (`nextor.list_tasks`), a agenda (`nextor.day_agenda`) e o
   progresso de estudos no Coach (`nextor.study_progress`) para alimentar seus indicadores.
"""

from __future__ import annotations

import json
from typing import Any

from demo_setup import PortfolioDemo, build_portfolio_demo


def run(demo: PortfolioDemo) -> dict[str, Any]:
    nexcoder = demo.clients["nexcoder"]
    nexsupport = demo.clients["nexsupport"]
    nexdash = demo.clients["nexdash"]
    corr = "portfolio-sync-42"

    # 1. NexCoder registra nota de release e avisa o Nextor
    note_reply = nexcoder.request(
        "nextor",
        "nextor.write_note",
        {"text": "Build de seguranca do Nextor concluido sem alertas."},
        correlation_id=corr,
        context={"pipeline": "sec-check", "commit": "a1b2c3d"},
    )
    nexcoder.notify(
        "nextor",
        "nextor.notify",
        {
            "event": "lembrete",
            "title": "Pipeline NexCoder concluida",
            "body": "Todos os testes offline e verificacoes de seguranca passaram.",
        },
        correlation_id=corr,
        context={"pipeline": "sec-check"},
    )

    # 2. NexSupport cria tarefa no GTD do Nextor e NexHub a promove para 'proxima'
    cap_reply = nexsupport.request(
        "nextor",
        "nextor.capture_task",
        {
            "title": "Documentar FAQ de pareamento via VPN Tailscale",
            "context": "@trabalho",
            "energy": "media",
        },
        correlation_id=corr,
        context={"ticket_id": "T-209"},
    )
    task_id = ((cap_reply.result or {}).get("task") or {}).get("id", "")
    proc_reply = demo.clients["nexhub"].request(
        "nextor",
        "nextor.process_task",
        {"task_id": task_id, "target_state": "proxima", "context": "@trabalho"},
        correlation_id=corr,
        context={"ticket_id": "T-209"},
    )

    # 3. NexDash coleta metricas de tarefas, agenda e progresso do Coach de Estudos no Nextor
    tasks_reply = nexdash.request(
        "nextor",
        "nextor.list_tasks",
        {"state": "proxima", "context": "@trabalho"},
        correlation_id=corr,
        context={"report": "daily_snapshot"},
    )
    coach_reply = nexdash.request(
        "nextor",
        "nextor.study_progress",
        {},
        correlation_id=corr,
        context={"report": "daily_snapshot"},
    )

    return {
        "correlation_id": corr,
        "note_written": (note_reply.result or {}).get("written", False),
        "promoted_task_state": ((proc_reply.result or {}).get("task") or {}).get("estado"),
        "active_work_tasks": (tasks_reply.result or {}).get("total", 0),
        "study_level": (coach_reply.result or {}).get("level"),
        "study_track": (coach_reply.result or {}).get("track"),
        "notifications_dispatched": len(demo.canal_memoria.enviadas),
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
