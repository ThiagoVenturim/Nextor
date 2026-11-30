"""Testes offline de seguranca do protocolo NexLink no Nextor: envelope, tokens, escopos e zero vazamento."""

from __future__ import annotations

import hmac
import json
from unittest import mock

import pytest

from nextor import adaptadores
from nextor.nexlink import (
    SCOPE_AGENDA_READ,
    SCOPE_GTD_CAPTURE,
    SCOPE_NOTIFY_SEND,
    ClientRegistry,
    Envelope,
    EnvelopeValidationError,
    TokenError,
    outgoing_token,
)

HUB = "hub-token-0123456789abcdef"
CODER = "coder-token-0123456789abcdef"


def test_envelope_token_nunca_serializado_ou_exibido() -> None:
    env = Envelope(sender="nexhub", target="nextor", action="nextor.day_agenda", token=HUB)
    assert env.token is not None and env.token.get_secret_value() == HUB
    assert HUB not in json.dumps(env.model_dump(mode="json"))
    assert HUB not in env.model_dump_json()
    assert HUB not in repr(env) and HUB not in str(env)
    assert HUB not in repr(env.token) and HUB not in str(env.token)


def test_envelope_validacao_campos_e_contexto() -> None:
    with pytest.raises(EnvelopeValidationError):
        Envelope(sender="NexHub", target="nextor", action="nextor.day_agenda")
    with pytest.raises(EnvelopeValidationError):
        Envelope(sender="nexhub", target="nextor", action="day_agenda")
    with pytest.raises(EnvelopeValidationError):
        Envelope(sender="nexhub", target="nextor", action="nextor.day_agenda", unknown=1)
    with pytest.raises(EnvelopeValidationError):
        Envelope(sender="nexhub", target="nextor", action="nextor.day_agenda", context={"k": "x" * 500})
    with pytest.raises(EnvelopeValidationError):
        Envelope(
            sender="nexhub",
            target="nextor",
            action="nextor.day_agenda",
            context={f"k{i}": "v" for i in range(25)},
        )

    env = Envelope(sender="nexhub", target="nextor", action="nextor.day_agenda")
    assert env.conversation == env.id
    assert Envelope(sender="a1", target="b1", action="x.y", correlation_id="run-1").conversation == "run-1"


def test_registry_from_env_e_dotenv(tmp_path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        f"NEXTOR_NEXLINK_CLIENT_NEXHUB_TOKEN={HUB}\n"
        f"NEXTOR_NEXLINK_CLIENT_NEXHUB_SCOPES={SCOPE_GTD_CAPTURE}, {SCOPE_AGENDA_READ}\n",
        encoding="utf-8",
    )
    environ = {"NEXTOR_NEXLINK_CLIENT_NEXCODER_TOKEN": CODER}
    registry = ClientRegistry.from_env(environ, env_file, allow_adapters=False)
    assert registry.names == ["nexcoder", "nexhub"]

    hub = registry.authenticate("nexhub", HUB)
    assert hub is not None and hub.scopes == {SCOPE_GTD_CAPTURE, SCOPE_AGENDA_READ}
    coder = registry.authenticate("nexcoder", CODER)
    assert coder is not None and coder.scopes == frozenset()

    assert registry.authenticate("nexhub", CODER) is None
    assert registry.authenticate("nexhub", None) is None
    assert registry.authenticate("unknown", HUB) is None
    assert HUB not in repr(registry) and HUB not in repr(hub)


def test_registry_usa_hmac_compare_digest_e_respeita_revogacao_adaptador(tmp_path) -> None:
    with mock.patch.object(adaptadores, "ARQUIVO", tmp_path / "adaptadores.json"):
        adaptadores.resetar_estado_testes()
        registry = ClientRegistry.build({"nexhub": (HUB, [SCOPE_GTD_CAPTURE])})
        with mock.patch.object(hmac, "compare_digest", wraps=hmac.compare_digest) as spy_hmac:
            assert registry.authenticate("nexhub", HUB) is not None
            assert spy_hmac.call_count >= 1

        # Se o adaptador nexhub for cadastrado e revogado em nextor.adaptadores, bloqueia no NexLink
        adaptadores.cadastrar("nexhub", "NexHub", token=HUB)
        adaptadores.revogar("nexhub")
        assert registry.authenticate("nexhub", HUB) is None
        adaptadores.ativar("nexhub")
        assert registry.authenticate("nexhub", HUB) is not None


def test_registry_recusa_configuracao_invalida() -> None:
    with pytest.raises(TokenError) as short:
        ClientRegistry.build({"nexhub": ("short", SCOPE_GTD_CAPTURE)})
    assert "short" not in str(short.value)
    with pytest.raises(TokenError):
        ClientRegistry.build({"nexhub": (HUB, "admin:root")})
    with pytest.raises(TokenError) as reused:
        ClientRegistry.build({"nexhub": (HUB, SCOPE_GTD_CAPTURE), "nexcoder": (HUB, SCOPE_NOTIFY_SEND)})
    assert HUB not in str(reused.value)
    with pytest.raises(TokenError):
        ClientRegistry.build({"Bad Name": (HUB, SCOPE_GTD_CAPTURE)})


def test_outgoing_token() -> None:
    environ = {"NEXTOR_NEXLINK_TOKEN_NEXHUB": HUB}
    assert outgoing_token("nexhub", environ=environ, env_file=None) == HUB
    with pytest.raises(TokenError) as missing:
        outgoing_token("nexcoder", environ=environ, env_file=None)
    assert "NEXTOR_NEXLINK_TOKEN_NEXCODER" in str(missing.value)
    with pytest.raises(TokenError) as short:
        outgoing_token("nexhub", environ={"NEXTOR_NEXLINK_TOKEN_NEXHUB": "abc"}, env_file=None)
    assert "abc" not in str(short.value)
