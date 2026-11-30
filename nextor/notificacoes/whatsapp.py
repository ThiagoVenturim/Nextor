"""Canal de notificacao via WhatsApp Cloud API (Meta for Developers). Opcional.

Requisitos para uso (passo a passo em docs/NOTIFICACOES.md):
- Um app no Meta for Developers com o produto WhatsApp e uma conta WhatsApp Business
  (a Cloud API exige conta business; o numero de teste do painel serve para comecar).
- WHATSAPP_API_TOKEN: token de acesso (usuario do sistema ou token temporario do painel).
- WHATSAPP_PHONE_NUMBER_ID: ID do numero de envio gerado no painel (so letras e digitos).
- WHATSAPP_DESTINATARIO: numero de destino com DDI e DDD, so digitos (ex: 5511999999999).
- WHATSAPP_TEMPLATE (opcional): nome de um modelo aprovado com dois parametros no corpo
  ({{1}} = titulo, {{2}} = mensagem). Sem modelo, o envio e texto livre, que a Meta so
  entrega se o destinatario falou com o numero nas ultimas 24 horas.
- WHATSAPP_TEMPLATE_IDIOMA (opcional, padrao pt_BR) e WHATSAPP_API_VERSAO (padrao v19.0).

Sem essas variaveis o canal fica desligado e nada quebra.
"""
import json
import logging
import os
from typing import Callable, Optional
import urllib.request

from .. import config
from .base import CanalNotificacao, formatar_titulo

log = logging.getLogger("nextor.notificacoes.whatsapp")

# Limite do corpo de mensagem de texto da Cloud API.
LIMITE_TEXTO = 4096


def _ler(nome: str, padrao: str = "") -> str:
    return (os.getenv(nome, "") or getattr(config, nome, "") or padrao).strip()


class CanalWhatsApp(CanalNotificacao):
    """Adaptador de envio de notificacoes via WhatsApp Cloud API oficial."""

    nome = "WhatsApp"
    slug = "whatsapp"

    def __init__(
        self,
        token: Optional[str] = None,
        phone_id: Optional[str] = None,
        destinatario: Optional[str] = None,
        http_client: Optional[Callable[[str, dict, dict], bool]] = None,
        template: Optional[str] = None,
    ):
        self._token = token
        self._phone_id = phone_id
        self._destinatario = destinatario
        self._http_client = http_client
        self._template = template

    def _obter_token(self) -> str:
        return self._token or _ler("WHATSAPP_API_TOKEN")

    def _obter_phone_id(self) -> str:
        return self._phone_id or _ler("WHATSAPP_PHONE_NUMBER_ID")

    def _obter_destinatario(self) -> str:
        bruto = self._destinatario or _ler("WHATSAPP_DESTINATARIO")
        return "".join(ch for ch in str(bruto) if ch.isdigit())

    def _obter_template(self) -> str:
        return (self._template if self._template is not None else _ler("WHATSAPP_TEMPLATE")).strip()

    def configurado(self) -> bool:
        phone_id = self._obter_phone_id()
        # O ID entra no caminho da URL: so letras e digitos.
        return bool(self._obter_token() and phone_id.isalnum() and self._obter_destinatario())

    def montar_payload(self, titulo: str, corpo: str, urgencia: str = "normal") -> dict:
        titulo_fmt = formatar_titulo(titulo, urgencia)
        corpo_fmt = str(corpo or "").strip()
        destinatario = self._obter_destinatario()
        template = self._obter_template()
        if template:
            return {
                "messaging_product": "whatsapp",
                "to": destinatario,
                "type": "template",
                "template": {
                    "name": template,
                    "language": {"code": _ler("WHATSAPP_TEMPLATE_IDIOMA", "pt_BR")},
                    "components": [
                        {
                            "type": "body",
                            "parameters": [
                                {"type": "text", "text": titulo_fmt[:200]},
                                {"type": "text", "text": corpo_fmt[:1000]},
                            ],
                        }
                    ],
                },
            }
        return {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": destinatario,
            "type": "text",
            "text": {
                "preview_url": False,
                "body": f"[{titulo_fmt}]\n{corpo_fmt}"[:LIMITE_TEXTO],
            },
        }

    def enviar(self, titulo: str, corpo: str, urgencia: str = "normal") -> bool:
        if not self.configurado():
            return False

        versao = _ler("WHATSAPP_API_VERSAO", "v19.0")
        url = f"https://graph.facebook.com/{versao}/{self._obter_phone_id()}/messages"
        payload = self.montar_payload(titulo, corpo, urgencia)
        headers = {
            "Authorization": f"Bearer {self._obter_token()}",
            "Content-Type": "application/json",
            "User-Agent": "Nextor-WhatsApp",
        }

        if self._http_client is not None:
            try:
                return bool(self._http_client(url, payload, headers))
            except Exception as e:
                log.warning("Falha no envio WhatsApp: %s", type(e).__name__)
                return False

        try:
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=12) as resp:
                return resp.status in (200, 201)
        except Exception as e:
            # Nunca vaza o token do WhatsApp no log.
            log.warning("Falha ao despachar notificacao pelo WhatsApp: %s", type(e).__name__)
            return False


def baixar_midia_whatsapp(media_id: str, token: Optional[str] = None) -> bytes:
    """Baixa os bytes de uma midia (imagem ou audio) recebida pelo webhook da WhatsApp Cloud API."""
    tk = (token or _ler("WHATSAPP_API_TOKEN")).strip()
    if not tk:
        raise ValueError("WHATSAPP_API_TOKEN nao configurado.")
    m_id = "".join(ch for ch in str(media_id or "") if ch.isalnum() or ch in "-_")
    if not m_id:
        raise ValueError("media_id invalido.")

    versao = _ler("WHATSAPP_API_VERSAO", "v19.0")
    url_meta = f"https://graph.facebook.com/{versao}/{m_id}"
    headers = {"Authorization": f"Bearer {tk}", "User-Agent": "Nextor-WhatsApp"}
    req_info = urllib.request.Request(url_meta, headers=headers)
    with urllib.request.urlopen(req_info, timeout=15) as resp:
        info = json.loads(resp.read().decode("utf-8"))
        url_dl = str(info.get("url") or "").strip()

    if not url_dl:
        raise ValueError("URL de download da midia nao encontrada no WhatsApp.")

    req_dl = urllib.request.Request(url_dl, headers=headers)
    with urllib.request.urlopen(req_dl, timeout=30) as resp:
        return resp.read()


def processar_mensagem_whatsapp(
    payload: dict,
    baixador_midia: Optional[Callable[[str, Optional[str]], bytes]] = None,
    ocr_fn: Optional[Callable[[bytes], str]] = None,
    stt_fn: Optional[Callable[..., str]] = None,
    token: Optional[str] = None,
) -> dict:
    """Processa mensagem recebida pelo webhook do WhatsApp (foto de lista via OCR, voz ou texto).

    Filtra pelo remetente autorizado (WHATSAPP_DESTINATARIO).
    """
    import hmac

    if not isinstance(payload, dict):
        return {"ok": False, "erro": "payload_invalido"}

    # Extrai a primeira mensagem do formato Cloud API ou de formato simplificado
    msg = payload.get("message")
    if not isinstance(msg, dict):
        try:
            entries = payload.get("entry") or []
            changes = (entries[0].get("changes") or []) if entries else []
            value = (changes[0].get("value") or {}) if changes else {}
            msgs = value.get("messages") or []
            msg = msgs[0] if msgs else None
        except Exception:
            msg = None

    if not isinstance(msg, dict):
        return {"ok": False, "motivo": "sem_mensagem"}

    remetente = "".join(ch for ch in str(msg.get("from") or "") if ch.isdigit())
    autorizado_cfg = "".join(ch for ch in _ler("WHATSAPP_DESTINATARIO") if ch.isdigit())
    if not autorizado_cfg or not remetente or not hmac.compare_digest(remetente.encode("utf-8"), autorizado_cfg.encode("utf-8")):
        return {"ok": False, "autorizado": False, "erro": "remetente_nao_autorizado"}

    tipo = str(msg.get("type") or "").strip().lower()
    fn_midia = baixador_midia or baixar_midia_whatsapp

    # 1. Foto de lista de tarefas -> OCR com pedido de confirmacao
    if tipo == "image" or "image" in msg:
        img_info = msg.get("image") or {}
        media_id = str(img_info.get("id") or "")
        img_base64 = img_info.get("base64")
        try:
            from ..gtd import extrair_lista_de_foto
            bytes_img = fn_midia(media_id, token) if (media_id and not img_base64) else img_base64
            res_ocr = extrair_lista_de_foto(
                imagem_bytes=bytes_img,
                origem="whatsapp_foto",
                ocr_fn=ocr_fn,
            )
            return {
                "ok": True,
                "autorizado": True,
                "tipo": "foto_ocr",
                "lote_id": res_ocr.get("lote_id"),
                "itens": res_ocr.get("itens", []),
                "resposta": res_ocr.get("mensagem") or res_ocr.get("aviso", ""),
            }
        except Exception as e:
            log.warning("Erro ao processar imagem do WhatsApp: %s", type(e).__name__)
            return {"ok": False, "autorizado": True, "erro": "falha_imagem", "resposta": "Nao consegui ler a imagem enviada."}

    # 2. Audio / nota de voz -> transcricao e captura no inbox
    if tipo in ("audio", "voice") or "audio" in msg or "voice" in msg:
        aud_info = msg.get("audio") or msg.get("voice") or {}
        media_id = str(aud_info.get("id") or "")
        aud_base64 = aud_info.get("base64")
        try:
            from ..gtd import capturar_por_voz
            bytes_aud = fn_midia(media_id, token) if (media_id and not aud_base64) else aud_base64
            res_voz = capturar_por_voz(
                audio_bytes=bytes_aud,
                origem="whatsapp_voz",
                stt_fn=stt_fn,
            )
            return {
                "ok": True,
                "autorizado": True,
                "tipo": "voz",
                "item": res_voz["item"],
                "sugestao": res_voz["sugestao"],
                "resposta": res_voz["mensagem"],
            }
        except Exception as e:
            log.warning("Erro ao processar audio do WhatsApp: %s", type(e).__name__)
            return {"ok": False, "autorizado": True, "erro": "falha_audio", "resposta": "Nao consegui transcrever o audio."}

    # 3. Texto (confirmacao de OCR ou captura rapida)
    texto_obj = msg.get("text")
    texto = (texto_obj.get("body") if isinstance(texto_obj, dict) else str(texto_obj or "")).strip()
    if not texto:
        return {"ok": True, "autorizado": True, "tipo": "vazio", "resposta": "Mensagem vazia."}

    cmd_baixo = texto.lower().strip()
    if cmd_baixo in ("confirmar", "confirma", "/confirmar_ocr", "confirmar ocr", "confirmar foto"):
        from ..gtd import confirmar_lote_ocr
        res_conf = confirmar_lote_ocr(origem="whatsapp_foto")
        return {"ok": res_conf["ok"], "autorizado": True, "tipo": "confirmar_ocr", "resposta": res_conf["mensagem"]}

    if cmd_baixo in ("cancelar", "cancela", "/cancelar_ocr", "cancelar ocr", "cancelar foto"):
        from ..gtd import descartar_lote_ocr
        res_canc = descartar_lote_ocr()
        return {"ok": res_canc["ok"], "autorizado": True, "tipo": "cancelar_ocr", "resposta": res_canc["mensagem"]}

    from ..gtd import capturar_por_voz
    res_txt = capturar_por_voz(texto=texto, origem="whatsapp")
    return {
        "ok": True,
        "autorizado": True,
        "tipo": "texto",
        "item": res_txt["item"],
        "sugestao": res_txt["sugestao"],
        "resposta": res_txt["mensagem"],
    }
