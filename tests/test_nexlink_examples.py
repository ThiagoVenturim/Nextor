"""Executa todos os exemplos reproduziveis de `examples/nexlink/` de forma offline na suite de testes."""

from __future__ import annotations

import importlib
from pathlib import Path
import sys

EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "nexlink"
if str(EXAMPLES) not in sys.path:
    sys.path.insert(0, str(EXAMPLES))

demo_setup = importlib.import_module("demo_setup")
nexhub_example = importlib.import_module("nexhub_discovers_and_captures")
nextor_example = importlib.import_module("nextor_calls_portfolio")
workflow_example = importlib.import_module("portfolio_sync_workflow")


def test_nexhub_discovers_and_captures_offline() -> None:
    demo = demo_setup.build_portfolio_demo()
    try:
        result = nexhub_example.run(demo)
        assert result["protocol"] == "nexlink/1"
        assert result["correlation_id"] == "hub-plan-1"
        assert "nextor.capture_task" in result["nextor_actions"]
        assert "nextor.day_agenda" in result["nextor_actions"]
        assert result["agenda_events"] == 2
        assert result["free_blocks"] >= 1
        assert "Revisar PR #48" in result["captured_task_title"]
        assert result["notice_status"] == "ok" and result["notice_result"] is None
        assert result["notifications_sent"] == 1
        assert result["nexdash_capture_refused"] == "forbidden"
    finally:
        demo.close()


def test_nextor_calls_portfolio_offline(tmp_path: Path) -> None:
    demo = demo_setup.build_portfolio_demo()
    try:
        result = nextor_example.run(demo)
        assert result["all_correlated"] is True
        assert result["nexhub_floor"] == "nextor--nexlink-protocolo"
        assert result["nexcoder_security_passed"] is True
        assert result["nexsupport_tone"] == "empathetic"
        assert "[Suporte T-104]" in result["follow_up_task"]
        assert result["nexdash_model"] == "productivity_overview"
        assert result["dashboard_html"].lower().startswith("<!doctype html>")
    finally:
        demo.close()

    assert nextor_example.main(["--out", str(tmp_path)]) == 0
    assert (tmp_path / "productivity_overview.html").is_file()


def test_portfolio_sync_workflow_offline(capsys) -> None:
    demo = demo_setup.build_portfolio_demo()
    try:
        result = workflow_example.run(demo)
        assert result["correlation_id"] == "portfolio-sync-42"
        assert result["note_written"] is True
        assert result["promoted_task_state"] == "proxima"
        assert result["active_work_tasks"] >= 2
        assert result["study_level"] >= 1
        assert result["notifications_dispatched"] == 1
    finally:
        demo.close()

    assert nexhub_example.main() == 0
    assert workflow_example.main() == 0
    out = capsys.readouterr().out
    assert '"protocol": "nexlink/1"' in out
    assert "nxlk_" not in out
