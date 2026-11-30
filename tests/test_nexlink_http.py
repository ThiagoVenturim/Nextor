"""Testes offline do transporte HTTP do NexLink no Flask (`POST /nexlink` e `GET /nexlink/manifest`)."""

from __future__ import annotations

from pathlib import Path
from unittest import mock

from nextor import config, mcp_server, servico
from nextor.coach import ArmazenamentoCoach
from nextor.gtd import ArmazenamentoGTD
from nextor.nexlink import (
    SCOPE_AGENDA_READ,
    SCOPE_GTD_CAPTURE,
    SCOPE_GTD_READ,
    ClientRegistry,
    ErrorCode,
    HttpTransport,
    NexLinkClient,
    NextorWorkspace,
    build_nextor_server,
)

HUB = "hub-token-0123456789abcdef"
DASH = "dash-token-0123456789abcdef"
MASTER = "nxt_master_token_seguro_0123456789"


def setup_flask_nexlink(tmp_path: Path, max_body_bytes: int = 5_000_000):
    reg = ClientRegistry.build({
        "nexhub": (HUB, [SCOPE_GTD_CAPTURE, SCOPE_GTD_READ, SCOPE_AGENDA_READ]),
        "nexdash": (DASH, [SCOPE_GTD_READ, SCOPE_AGENDA_READ]),
    })
    ws = NextorWorkspace(
        gtd_db=ArmazenamentoGTD(caminho_db=tmp_path / "gtd.db"),
        coach_db=ArmazenamentoCoach(caminho_db=tmp_path / "coach.db"),
        notes_file=tmp_path / "anotacoes.md",
        ics_content="BEGIN:VCALENDAR\nVERSION:2.0\nEND:VCALENDAR",
    )
    srv = build_nextor_server(reg, workspace=ws)
    servico.app.nexlink_server = srv
    servico.app.nexlink_max_body_bytes = max_body_bytes
    return servico.app.test_client(), srv


def body(action: str = "nextor.day_agenda", sender: str = "nexdash", **extra) -> dict:
    return {"sender": sender, "target": "nextor", "action": action, **extra}


def test_http_status_codes_e_headers(tmp_path: Path) -> None:
    c, _ = setup_flask_nexlink(tmp_path)
    auth_dash = {"Authorization": f"Bearer {DASH}"}
    auth_hub = {"Authorization": f"Bearer {HUB}"}

    ok = c.post("/nexlink", json=body(), headers=auth_dash)
    assert ok.status_code == 200 and ok.get_json()["status"] == "ok"

    # Suporta tambem /v1/nexlink, X-Nextor-Token e X-API-Key
    assert c.post("/v1/nexlink", json=body(), headers={"X-Nextor-Token": DASH}).status_code == 200
    assert c.post("/nexlink", json=body(), headers={"X-API-Key": DASH}).status_code == 200

    # Erros 401, 403, 404, 400
    assert c.post("/nexlink", json=body()).status_code == 401
    assert c.post("/nexlink", json=body(), headers={"Authorization": "Bearer wrong-0123456789abc"}).status_code == 401
    cap_denied = c.post("/nexlink", json=body("nextor.capture_task", params={"title": "X"}), headers=auth_dash)
    assert cap_denied.status_code == 403
    assert c.post("/nexlink", json=body("nextor.nothing", sender="nexhub"), headers=auth_hub).status_code == 404
    assert c.post("/nexlink", json=body(params={"invalid": 1}), headers=auth_dash).status_code == 400
    assert c.post("/nexlink", data=b"{not json", headers=auth_dash).status_code == 400
    assert c.post("/nexlink", json={"sender": "nexdash"}, headers=auth_dash).status_code == 400


def test_http_body_limit_e_restricao_de_rede(tmp_path: Path) -> None:
    c, _ = setup_flask_nexlink(tmp_path, max_body_bytes=180)
    big = body(context={"note": "x" * 120, "more": "y" * 120})
    r = c.post("/nexlink", json=big, headers={"Authorization": f"Bearer {DASH}"})
    assert r.status_code == 413 and r.get_json()["error"]["code"] == ErrorCode.INVALID_ENVELOPE.value

    # Origem externa publica (fora de LAN/VPN) recebe 403
    ext = c.post(
        "/nexlink",
        json=body(),
        headers={"Authorization": f"Bearer {DASH}"},
        environ_base={"REMOTE_ADDR": "8.8.8.8"},
    )
    assert ext.status_code == 403 and ext.get_json()["error"]["code"] == ErrorCode.FORBIDDEN.value


def test_manifest_get_endpoint(tmp_path: Path) -> None:
    c, _ = setup_flask_nexlink(tmp_path)
    assert c.get("/nexlink/manifest").status_code == 401

    r_client = c.get("/nexlink/manifest", headers={"Authorization": f"Bearer {DASH}"})
    assert r_client.status_code == 200
    assert r_client.get_json()["project"] == "nextor"

    with mock.patch.object(config, "TOKEN", MASTER):
        r_master = c.get("/v1/nexlink/manifest", headers={"X-Nextor-Token": MASTER})
        assert r_master.status_code == 200


def test_http_transport_envia_token_apenas_no_header(tmp_path: Path) -> None:
    c, _ = setup_flask_nexlink(tmp_path)
    sent = []
    original = c.post

    def spy(url, **kwargs):
        sent.append(kwargs)
        return original(url, **kwargs)

    c.post = spy  # type: ignore[method-assign]
    client = NexLinkClient("nexhub", HttpTransport("http://localhost:5005", client=c), tokens={"nextor": HUB})
    reply = client.request(
        "nextor",
        "nextor.capture_task",
        {"title": "Tarefa via HttpTransport"},
        correlation_id="chain-1",
    )
    assert reply.ok and reply.correlation_id == "chain-1"
    assert HUB not in str(sent[0]["json"])
    assert sent[0]["headers"]["Authorization"] == f"Bearer {HUB}"


def test_mcp_ferramentas_nexlink(tmp_path: Path) -> None:
    _, srv = setup_flask_nexlink(tmp_path)
    with mock.patch("nextor.nexlink.build_nextor_server", return_value=srv):
        manifest_str = mcp_server.nexlink_manifesto()
        assert '"project": "nextor"' in manifest_str
        assert '"nextor.capture_task"' in manifest_str

        res_str = mcp_server.nexlink_enviar(
            destino="nextor",
            acao="nextor.capture_task",
            parametros_json='{"title": "Tarefa criada via MCP NexLink"}',
            contexto_json='{"origin": "mcp"}',
        )
        assert '"status": "ok"' in res_str
        assert "Tarefa criada via MCP NexLink" in res_str
