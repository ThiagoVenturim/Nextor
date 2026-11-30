"""Nextor chama NexHub, NexCoder, NexDash e NexSupport via NexLink compartilhando correlation_id.

Execucao offline (sem rede, servidores em memoria):

    python examples/nexlink/nextor_calls_portfolio.py
    python examples/nexlink/nextor_calls_portfolio.py --out dashboards/

Cadeia demonstrada (`correlation_id="morning-routine-1"`):
1. Nextor -> NexHub (`hub.create_floor`) para abrir um floor de trabalho;
2. Nextor -> NexCoder (`coder.run_pipeline`) para rodar a bateria de seguranca no repositorio;
3. Nextor -> NexSupport (`support.suggest_reply`) para obter sugestao de resposta a um chamado
   e registra o proximo passo como tarefa no proprio GTD (`nextor.capture_task`);
4. Nextor -> NexDash (`dash.generate_dashboard`) para gerar o painel HTML de produtividade.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from demo_setup import PortfolioDemo, build_portfolio_demo


def run(demo: PortfolioDemo) -> dict[str, Any]:
    nextor = demo.clients["nextor"]
    corr = "morning-routine-1"
    shared_ctx = {"routine": "morning", "owner": "nextor"}

    # 1. Nextor pede ao NexHub para provisionar um floor
    floor_reply = nextor.request(
        "nexhub",
        "hub.create_floor",
        {"repo": "Nextor", "branch": "feat/nexlink-protocolo", "goal": "Implementar protocolo NexLink (#48)"},
        correlation_id=corr,
        context=shared_ctx,
    )

    # 2. Nextor pede ao NexCoder para rodar os testes de seguranca no floor
    pipeline_reply = nextor.request(
        "nexcoder",
        "coder.run_pipeline",
        {"repo": "Nextor", "suite": "security"},
        correlation_id=corr,
        context={**shared_ctx, "floor": (floor_reply.result or {}).get("floor", "")},
    )

    # 3. Nextor pede ao NexSupport uma sugestao de resposta para um chamado prioritario
    support_reply = nextor.request(
        "nexsupport",
        "support.suggest_reply",
        {"ticket_id": "T-104", "subject": "Falha ao sincronizar calendario via VPN"},
        correlation_id=corr,
        context={**shared_ctx, "ticket_id": "T-104"},
    )

    # E o Nextor transforma o next_step retornado pelo NexSupport em tarefa no GTD
    next_step = (support_reply.result or {}).get("next_step", "Acompanhar chamado T-104")
    follow_up = demo.clients["nexsupport"].request(
        "nextor",
        "nextor.capture_task",
        {
            "title": f"[Suporte T-104] {next_step}",
            "context": "@trabalho",
            "energy": "baixa",
        },
        correlation_id=corr,
        context={"ticket_id": "T-104", "source": "nexsupport"},
    )

    # 4. Nextor pede ao NexDash o dashboard consolidado de produtividade
    dash_reply = nextor.request(
        "nexdash",
        "dash.generate_dashboard",
        {"model": "productivity_overview", "locale": "pt-BR"},
        correlation_id=corr,
        context=shared_ctx,
    )

    dash_res = dash_reply.result or {}
    return {
        "correlation_id": corr,
        "all_correlated": all(
            r.correlation_id == corr
            for r in (floor_reply, pipeline_reply, support_reply, follow_up, dash_reply)
        ),
        "nexhub_floor": (floor_reply.result or {}).get("floor"),
        "nexcoder_security_passed": (pipeline_reply.result or {}).get("passed"),
        "nexsupport_tone": (support_reply.result or {}).get("tone"),
        "follow_up_task": ((follow_up.result or {}).get("task") or {}).get("titulo"),
        "nexdash_model": dash_res.get("model"),
        "nexdash_panels": dash_res.get("panels"),
        "dashboard_html": dash_res.get("dashboard_html", ""),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, help="diretorio opcional para salvar o HTML do dashboard")
    args = parser.parse_args(argv)

    demo = build_portfolio_demo()
    try:
        result = run(demo)
        html = result.pop("dashboard_html", "")
        if args.out:
            args.out.mkdir(parents=True, exist_ok=True)
            (args.out / "productivity_overview.html").write_text(html, encoding="utf-8")
        result["dashboard_chars"] = len(html)
        print(json.dumps(result, indent=2, ensure_ascii=False))
    finally:
        demo.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
