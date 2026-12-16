"""Candidatura a vagas com confirmacao humana obrigatoria, auditoria e integracao GTD/notificacoes (Issue #58).

Regras inegociaveis de etica e seguranca:
1. Nenhuma candidatura e enviada automaticamente: toda candidatura nasce em
   'aguardando_confirmacao' e exige confirmacao humana explicita por envio
   (confirmado=True + codigo_confirmacao unico verificado em tempo constante).
2. So permite candidatura onde a vaga/plataforma suportar API ou fluxo oficial
   (permite_candidatura_api=True). Nunca automatiza formularios fechados nem burla login/CAPTCHA.
3. Registra auditoria local do que foi enviado (versao do CV, habilidades, hash SHA-256,
   protocolo e carimbo de data/hora) sem expor dados pessoais em logs.
4. Integra com o painel GTD (@trabalho) e com o roteador multicanal de notificacoes.
"""
from datetime import date, datetime, timedelta
import hashlib
import hmac
import json
import logging
from typing import Any, Callable, Dict, List, Optional, Union
import urllib.parse
import urllib.request
import uuid

from .. import config
from ..gtd.armazenamento import ArmazenamentoGTD
from ..gtd.modelos import Item
from .armazenamento import ArmazenamentoCarreira
from .curriculo import (
    exportar_curriculo_markdown,
    gerar_versao_curriculo_para_vaga,
    obter_curriculo_atual,
)
from .modelos import ESTADOS_CANDIDATURA, Candidatura, CurriculoVersao, VagaEmprego

log = logging.getLogger("nextor.carreira.candidatura")


class ErroConfirmacaoCandidatura(PermissionError):
    """Levantado quando uma candidatura viola a exigencia de confirmacao humana ou politica de API oficial."""


def _agora_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _enviar_http_oficial(url: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError("URL de envio oficial deve usar HTTP ou HTTPS.")
    dados_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=dados_bytes,
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "User-Agent": "NextorCarreira/0.1 (+official-webhook)",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        status = getattr(resp, "status", 200) or 200
        corpo = resp.read().decode("utf-8", errors="replace").strip()
        if status >= 400:
            raise RuntimeError(f"Endpoint oficial recusou envio (HTTP {status}).")
        if corpo.startswith("{"):
            try:
                return json.loads(corpo)
            except Exception:
                pass
        return {"ok": True, "status": status}


def criar_tarefa_gtd_candidatura(
    candidatura: Candidatura,
    prazo_dias: int = 7,
    db_gtd: Optional[ArmazenamentoGTD] = None,
) -> Item:
    """Cria ou atualiza no painel GTD a tarefa de acompanhamento de uma candidatura."""
    banco_gtd = db_gtd if db_gtd is not None else ArmazenamentoGTD()
    ref = f"carreira:candidatura:{candidatura.id}"
    existente = banco_gtd.buscar_item_por_ref(ref)

    prazo_str = (date.today() + timedelta(days=max(1, int(prazo_dias)))).isoformat()
    nota = (
        f"Candidatura enviada pela plataforma {candidatura.plataforma}. "
        f"Curriculo: {candidatura.curriculo_id}. "
        f"Protocolo: {candidatura.protocolo_envio or 'registrado'}."
    )

    if existente is not None:
        existente.nota = nota
        existente.prazo = existente.prazo or prazo_str
        return banco_gtd.salvar_item(existente)

    item = Item(
        id=str(uuid.uuid4()),
        titulo=f"[Carreira] Acompanhar candidatura: {candidatura.vaga_titulo} ({candidatura.empresa})",
        nota=nota,
        contexto="@trabalho",
        estado="aguardando",
        prazo=prazo_str,
        energia="baixa",
        origem="carreira",
        ref_externa=ref,
        metadados={
            "candidatura_id": candidatura.id,
            "vaga_id": candidatura.vaga_id,
            "curriculo_id": candidatura.curriculo_id,
            "plataforma": candidatura.plataforma,
            "protocolo_envio": candidatura.protocolo_envio,
        },
    )
    return banco_gtd.salvar_item(item)


def preparar_candidatura(
    vaga: Union[VagaEmprego, str],
    curriculo: Optional[Union[CurriculoVersao, str]] = None,
    carta_apresentacao: str = "",
    notas: str = "",
    gerar_versao_adaptada: bool = True,
    db: Optional[ArmazenamentoCarreira] = None,
) -> Dict[str, Any]:
    """Prepara uma candidatura em estado 'aguardando_confirmacao' SEM enviar nada.

    Exige que a vaga permita candidatura por API/fluxo oficial e devolve um
    codigo_confirmacao exclusivo que a pessoa precisa informar para efetivar o envio.
    """
    banco = db if db is not None else ArmazenamentoCarreira()

    if isinstance(vaga, VagaEmprego):
        vaga_obj = banco.salvar_vaga(vaga)
    else:
        vaga_obj = banco.obter_vaga(str(vaga).strip())
        if vaga_obj is None:
            raise ValueError(f"Vaga '{vaga}' nao encontrada.")

    if not vaga_obj.permite_candidatura_api:
        raise ErroConfirmacaoCandidatura(
            f"A vaga '{vaga_obj.titulo}' ({vaga_obj.plataforma}) nao permite candidatura "
            "via API ou fluxo oficial. O Nextor nao envia formularios automatizados sem suporte oficial."
        )

    cv_escolhido: Optional[CurriculoVersao] = None
    if isinstance(curriculo, CurriculoVersao):
        cv_escolhido = banco.salvar_curriculo(curriculo)
    elif isinstance(curriculo, str) and curriculo.strip():
        cv_escolhido = banco.obter_curriculo(curriculo.strip())
    else:
        cv_escolhido = obter_curriculo_atual(apenas_base=True, db=banco) or obter_curriculo_atual(db=banco)

    if cv_escolhido is None:
        raise ValueError("Cadastre seu curriculo antes de preparar uma candidatura.")

    if gerar_versao_adaptada and cv_escolhido.vaga_alvo_id != vaga_obj.id:
        cv_envio = gerar_versao_curriculo_para_vaga(vaga=vaga_obj, curriculo_base=cv_escolhido, db=banco)
    else:
        cv_envio = cv_escolhido

    cand = Candidatura(
        vaga_id=vaga_obj.id,
        curriculo_id=cv_envio.id,
        vaga_titulo=vaga_obj.titulo,
        empresa=vaga_obj.empresa,
        plataforma=vaga_obj.plataforma,
        estado="aguardando_confirmacao",
        confirmada_pelo_usuario=False,
        carta_apresentacao=(carta_apresentacao or "").strip(),
        notas=(notas or "").strip(),
    )
    cand_salva = banco.salvar_candidatura(cand)

    resumo_confirmacao = {
        "candidatura_id": cand_salva.id,
        "codigo_confirmacao": cand_salva.codigo_confirmacao,
        "estado": cand_salva.estado,
        "vaga_id": vaga_obj.id,
        "vaga_titulo": vaga_obj.titulo,
        "empresa": vaga_obj.empresa,
        "plataforma": vaga_obj.plataforma,
        "curriculo_id": cv_envio.id,
        "versao_curriculo": cv_envio.versao_numero,
        "rotulo_versao": cv_envio.rotulo_versao,
        "habilidades_destacadas": cv_envio.habilidades[:8],
        "tem_carta_apresentacao": bool(cand_salva.carta_apresentacao),
    }

    mensagem = (
        f"Candidatura preparada para '{vaga_obj.titulo}' na {vaga_obj.empresa} "
        f"usando o curriculo {cv_envio.rotulo_versao} (v{cv_envio.versao_numero}). "
        f"Nada foi enviado ainda. Confirme informando candidatura_id='{cand_salva.id}' "
        f"e codigo_confirmacao='{cand_salva.codigo_confirmacao}'."
    )

    return {
        "ok": True,
        "enviada": False,
        "requer_confirmacao_humana": True,
        "candidatura": cand_salva.to_dict(),
        "resumo_confirmacao": resumo_confirmacao,
        "mensagem": mensagem,
    }


def confirmar_candidatura(
    candidatura_id: str,
    codigo_confirmacao: str,
    confirmado: bool = True,
    enviador_api: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None,
    webhook_url: Optional[str] = None,
    integrar_gtd: bool = True,
    notificar_canais: bool = False,
    prazo_acompanhamento_dias: int = 7,
    db: Optional[ArmazenamentoCarreira] = None,
    db_gtd: Optional[ArmazenamentoGTD] = None,
    config_notificacao: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Efetiva e registra o envio da candidatura SOMENTE mediante confirmacao humana explicita."""
    if confirmado is not True:
        raise ErroConfirmacaoCandidatura(
            "Envio bloqueado: a candidatura exige confirmacao humana explicita (confirmado=True)."
        )

    banco = db if db is not None else ArmazenamentoCarreira()
    cand = banco.obter_candidatura((candidatura_id or "").strip())
    if cand is None:
        raise ValueError(f"Candidatura '{candidatura_id}' nao encontrada.")

    if cand.estado == "cancelada":
        raise ValueError("Esta candidatura foi cancelada e nao pode mais ser enviada.")

    cod_recebido = (codigo_confirmacao or "").strip()
    if not cod_recebido or not hmac.compare_digest(
        cand.codigo_confirmacao.encode("utf-8"),
        cod_recebido.encode("utf-8"),
    ):
        raise ErroConfirmacaoCandidatura("Codigo de confirmacao invalido para esta candidatura.")

    # Idempotencia: se ja foi confirmada e enviada antes, nao duplica o envio externo
    if cand.confirmada_pelo_usuario and cand.estado != "aguardando_confirmacao":
        return {
            "ok": True,
            "enviada": True,
            "ja_confirmada": True,
            "candidatura": cand.to_dict(),
            "registro_envio": cand.registro_envio,
            "mensagem": f"Candidatura '{cand.id}' ja estava confirmada (protocolo {cand.protocolo_envio}).",
        }

    vaga_obj = banco.obter_vaga(cand.vaga_id)
    if vaga_obj is not None and not vaga_obj.permite_candidatura_api:
        raise ErroConfirmacaoCandidatura(
            f"Envio bloqueado: a vaga '{vaga_obj.titulo}' nao permite candidatura via API oficial."
        )

    cv = banco.obter_curriculo(cand.curriculo_id)
    if cv is None:
        raise ValueError(f"Curriculo '{cand.curriculo_id}' vinculado a candidatura nao encontrado.")

    markdown_cv = exportar_curriculo_markdown(cv, incluir_dados_pessoais=True)
    hash_cv = hashlib.sha256(markdown_cv.encode("utf-8")).hexdigest()

    url_oficial = (
        webhook_url
        if webhook_url is not None
        else getattr(config, "CARREIRA_CANDIDATURA_WEBHOOK_URL", "")
    ).strip()

    payload_oficial = {
        "candidatura_id": cand.id,
        "vaga_id": cand.vaga_id,
        "vaga_titulo": cand.vaga_titulo,
        "empresa": cand.empresa,
        "plataforma": cand.plataforma,
        "vaga_url": vaga_obj.url if vaga_obj else "",
        "curriculo": cv.to_dict(incluir_dados_pessoais=True),
        "curriculo_markdown": markdown_cv,
        "carta_apresentacao": cand.carta_apresentacao,
        "confirmada_pelo_usuario": True,
        "enviado_em": _agora_iso(),
    }

    if enviador_api is not None:
        resposta_api = enviador_api(payload_oficial) or {}
        canal_envio = "api_oficial"
        protocolo = str(resposta_api.get("protocolo") or resposta_api.get("id") or f"api-{uuid.uuid4().hex[:8]}")
    elif url_oficial:
        resposta_api = _enviar_http_oficial(url_oficial, payload_oficial)
        canal_envio = "webhook_oficial"
        protocolo = str(resposta_api.get("protocolo") or resposta_api.get("id") or f"wh-{uuid.uuid4().hex[:8]}")
    else:
        canal_envio = "fluxo_oficial_registrado"
        protocolo = f"reg-{uuid.uuid4().hex[:8]}"

    carimbo = _agora_iso()
    resumo_enviado = {
        "vaga_id": cand.vaga_id,
        "vaga_titulo": cand.vaga_titulo,
        "empresa": cand.empresa,
        "plataforma": cand.plataforma,
        "vaga_url": vaga_obj.url if vaga_obj else "",
        "curriculo_id": cv.id,
        "versao_curriculo": cv.versao_numero,
        "rotulo_versao": cv.rotulo_versao,
        "titulo_profissional": cv.titulo_profissional,
        "habilidades_enviadas": list(cv.habilidades),
        "palavras_chave_ats": list(cv.palavras_chave_ats),
        "tem_carta_apresentacao": bool(cand.carta_apresentacao),
        "tamanho_carta_caracteres": len(cand.carta_apresentacao or ""),
        "hash_curriculo_sha256": hash_cv,
        "canal_envio": canal_envio,
        "protocolo_envio": protocolo,
        "confirmado_em": carimbo,
    }

    cand.confirmada_pelo_usuario = True
    cand.estado = "enviada"
    cand.confirmado_em = carimbo
    cand.protocolo_envio = protocolo
    cand.registro_envio = resumo_enviado

    item_gtd: Optional[Item] = None
    if integrar_gtd:
        try:
            item_gtd = criar_tarefa_gtd_candidatura(
                cand,
                prazo_dias=prazo_acompanhamento_dias,
                db_gtd=db_gtd,
            )
            cand.gtd_item_id = item_gtd.id
        except Exception as e:
            log.warning("Falha ao criar tarefa GTD para candidatura %s (%s)", cand.id, type(e).__name__)

    cand_salva = banco.salvar_candidatura(cand)
    auditoria = banco.registrar_historico_envio(
        candidatura=cand_salva,
        versao_curriculo=cv.versao_numero,
        rotulo_versao=cv.rotulo_versao,
        canal_envio=canal_envio,
        resumo_enviado=resumo_enviado,
    )

    resultado_notificacao: Optional[Dict[str, Any]] = None
    if notificar_canais:
        try:
            from ..notificacoes import notificar
            resultado_notificacao = notificar(
                evento="carreira_acompanhamento",
                titulo="Candidatura confirmada",
                corpo=(
                    f"Candidatura enviada para '{cand_salva.vaga_titulo}' ({cand_salva.empresa}) "
                    f"com CV {cv.rotulo_versao}. Protocolo: {protocolo}."
                ),
                config_usuario=config_notificacao,
            )
        except Exception as e:
            log.warning("Falha ao notificar candidatura confirmada (%s)", type(e).__name__)

    return {
        "ok": True,
        "enviada": True,
        "candidatura": cand_salva.to_dict(),
        "registro_envio": auditoria,
        "gtd_item": item_gtd.to_dict() if item_gtd else None,
        "notificacao": resultado_notificacao,
        "mensagem": (
            f"Candidatura para '{cand_salva.vaga_titulo}' na {cand_salva.empresa} confirmada e registrada "
            f"(protocolo {protocolo})."
        ),
    }


def cancelar_candidatura(
    candidatura_id: str,
    db: Optional[ArmazenamentoCarreira] = None,
    db_gtd: Optional[ArmazenamentoGTD] = None,
) -> Candidatura:
    """Cancela uma candidatura pendente ou em andamento sem enviar dados externos."""
    banco = db if db is not None else ArmazenamentoCarreira()
    cand = banco.obter_candidatura((candidatura_id or "").strip())
    if cand is None:
        raise ValueError(f"Candidatura '{candidatura_id}' nao encontrada.")

    cand.estado = "cancelada"
    salva = banco.salvar_candidatura(cand)

    if salva.gtd_item_id and db_gtd is not None:
        item = db_gtd.obter_item(salva.gtd_item_id)
        if item and item.estado != "feito":
            item.estado = "feito"
            item.concluido_em = _agora_iso()
            db_gtd.salvar_item(item)

    return salva


def atualizar_estado_candidatura(
    candidatura_id: str,
    novo_estado: str,
    notas: str = "",
    db: Optional[ArmazenamentoCarreira] = None,
    db_gtd: Optional[ArmazenamentoGTD] = None,
) -> Candidatura:
    """Atualiza o acompanhamento de uma candidatura ja confirmada (em_analise, entrevista, oferta, recusada)."""
    banco = db if db is not None else ArmazenamentoCarreira()
    cand = banco.obter_candidatura((candidatura_id or "").strip())
    if cand is None:
        raise ValueError(f"Candidatura '{candidatura_id}' nao encontrada.")

    est = (novo_estado or "").strip().lower()
    if est not in ESTADOS_CANDIDATURA:
        raise ValueError(f"Estado invalido: '{novo_estado}'. Permitidos: {', '.join(ESTADOS_CANDIDATURA)}.")

    if est != "cancelada" and est != "aguardando_confirmacao" and not cand.confirmada_pelo_usuario:
        raise ErroConfirmacaoCandidatura(
            "Nao e permitido mudar uma candidatura para enviada ou em andamento sem confirmacao humana previa."
        )

    cand.estado = est
    if notas and notas.strip():
        cand.notas = f"{cand.notas}\n{notas.strip()}".strip() if cand.notas else notas.strip()
    salva = banco.salvar_candidatura(cand)

    if salva.gtd_item_id:
        try:
            b_gtd = db_gtd if db_gtd is not None else ArmazenamentoGTD()
            item = b_gtd.obter_item(salva.gtd_item_id)
            if item:
                if est == "entrevista":
                    item.estado = "proxima"
                    item.energia = "alta"
                    item.titulo = f"[Carreira] Preparar entrevista: {salva.vaga_titulo} ({salva.empresa})"
                elif est in ("oferta", "recusada", "cancelada"):
                    item.estado = "feito"
                    item.concluido_em = _agora_iso()
                b_gtd.salvar_item(item)
        except Exception as e:
            log.warning("Falha ao sincronizar estado da candidatura com GTD (%s)", type(e).__name__)

    return salva


def enviar_lembretes_carreira(
    db: Optional[ArmazenamentoCarreira] = None,
    notificador: Optional[Callable[..., Dict[str, Any]]] = None,
    config_usuario: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Envia lembrete pelos canais ativos sobre candidaturas pendentes de confirmacao, entrevistas e retornos."""
    banco = db if db is not None else ArmazenamentoCarreira()
    todas = banco.listar_candidaturas(limite=50)

    pendentes_conf = [c for c in todas if c.estado == "aguardando_confirmacao"]
    entrevistas = [c for c in todas if c.estado == "entrevista"]
    em_acompanhamento = [c for c in todas if c.estado in ("enviada", "em_analise")]

    if not pendentes_conf and not entrevistas and not em_acompanhamento:
        return {
            "evento": "carreira_acompanhamento",
            "enviado": False,
            "motivo": "sem_pendencias",
            "itens": 0,
            "despachados": [],
            "falhas": [],
        }

    linhas: List[str] = []
    if entrevistas:
        linhas.append(
            "Entrevistas ativas: "
            + "; ".join(f"{c.vaga_titulo} ({c.empresa})" for c in entrevistas[:3])
        )
    if pendentes_conf:
        linhas.append(
            f"Aguardando sua confirmacao para envio ({len(pendentes_conf)}): "
            + "; ".join(f"{c.vaga_titulo} [{c.id}]" for c in pendentes_conf[:3])
        )
    if em_acompanhamento:
        linhas.append(
            f"Candidaturas em acompanhamento ({len(em_acompanhamento)}): "
            + "; ".join(f"{c.vaga_titulo} ({c.empresa})" for c in em_acompanhamento[:3])
        )

    corpo = "\n".join(linhas)
    total_itens = len(pendentes_conf) + len(entrevistas) + len(em_acompanhamento)

    if notificador is None:
        from ..notificacoes import notificar as _notificar
        fn_notif = _notificar
    else:
        fn_notif = notificador

    kwargs_notif: Dict[str, Any] = {
        "evento": "carreira_acompanhamento",
        "titulo": "Acompanhamento de carreira",
        "corpo": corpo,
    }
    if config_usuario is not None:
        kwargs_notif["config_usuario"] = config_usuario

    res = fn_notif(**kwargs_notif)
    return {
        "evento": "carreira_acompanhamento",
        "enviado": bool(res.get("despachados")),
        "itens": total_itens,
        "corpo": corpo,
        "silenciado": bool(res.get("silenciado", False)),
        "despachados": list(res.get("despachados") or []),
        "falhas": list(res.get("falhas") or []),
    }
