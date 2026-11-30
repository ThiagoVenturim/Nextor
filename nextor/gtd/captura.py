"""Captura de tarefas por voz (transcricao) e por foto (OCR de listas) com organizacao automatica (Issue #50).

Integra tres etapas ao painel de produtividade:
1. Captura por voz: entende frases faladas ("Anota: comprar caderno", "tenho prova quinta",
   "preciso pagar boleto amanha") ou transcreve audio (reusando Vosk / Whisper do projeto)
   e adiciona ao inbox com sugestao de organizacao.
2. Captura por foto / OCR de listas: extrai itens de uma imagem de lista de tarefas (papel,
   quadro, print) usando motor OCR plugavel (Tesseract local de preferencia, provedor HTTP
   configuravel ou Ollama vision; se nenhum estiver configurado, avisa sem quebrar).
   Gera um lote pendente pedindo confirmacao antes de salvar cada item no inbox.
3. Organizacao automatica ("organizar_inbox"): sugere contexto (@faculdade, @casa, @trabalho,
   @academia, @leitura, @estudo, @qualquer), prazo, projeto ativo, energia e classificacao
   conforme o metodo de produtividade ativo (GTD, PARA, Eisenhower, Kanban). A pessoa aceita
   a sugestao ou ajusta.

Nenhuma imagem ou tarefa pessoal vai para o repositorio nem para os logs.
"""
from __future__ import annotations

import base64
from datetime import date, datetime, timedelta
import logging
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unicodedata
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Tuple, Union
import urllib.request
import uuid

from .. import config
from .armazenamento import ArmazenamentoGTD
from .configuracao import agente_ativo, carregar_config
from .metodos.operacoes import metodo_ativo
from .modelos import (
    ENERGIAS_PERMITIDAS,
    Item,
    Projeto,
    normalizar_contexto,
    normalizar_prazo,
)

log = logging.getLogger("nextor.gtd.captura")

MOTORES_OCR_SUPORTADOS = ("auto", "tesseract", "ollama", "http", "stub", "nenhum")
LIMITE_BYTES_IMAGEM = 10 * 1024 * 1024  # 10 MB
MAX_LOTES_PENDENTES = 50

# Lotes de OCR aguardando confirmacao antes de virarem itens no inbox
_LOTES_OCR_PENDENTES: Dict[str, Dict[str, Any]] = {}
_ULTIMO_LOTE_OCR_ID: Optional[str] = None

# Palavras-chave para inferencia local de contexto
_MAPA_PALAVRAS_CONTEXTO: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    (
        "@faculdade",
        (
            "faculdade",
            "prova",
            "exame",
            "aula",
            "professor",
            "orientador",
            "tcc",
            "seminario",
            "disciplina",
            "trabalho da faculdade",
            "trabalho de",
            "trabalho da",
            "universidade",
            "pos-graduacao",
            "mestrado",
            "caderno",
            "fichario",
            "apostila",
            "matricula",
            "ava",
            "canvas",
            "classroom",
            "citacoes",
            "monografia",
            "dissertacao",
        ),
    ),
    (
        "@academia",
        (
            "academia",
            "treino",
            "treinar",
            "musculacao",
            "corrida",
            "correr",
            "cardio",
            "suplemento",
            "creatina",
            "whey",
            "alongamento",
            "exercicio fisico",
            "natação",
            "natacao",
            "pilates",
        ),
    ),
    (
        "@leitura",
        (
            "ler ",
            "leitura",
            "livro",
            "artigo cientifico",
            "capitulo",
            "paginas do livro",
            "terminar de ler",
            "resenha",
            "paper",
        ),
    ),
    (
        "@estudo",
        (
            "estudar",
            "estudo",
            "revisar materia",
            "flashcard",
            "anki",
            "quiz",
            "resumo de",
            "curso de",
            "videoaula",
            "licao",
        ),
    ),
    (
        "@casa",
        (
            "casa",
            "mercado",
            "supermercado",
            "comprar pao",
            "comprar leite",
            "comprar cafe",
            "limpar",
            "lavar",
            "cozinha",
            "aluguel",
            "condominio",
            "conta de luz",
            "conta de agua",
            "internet de casa",
            "consertar",
            "farmacia",
            "feira",
            "lixo",
            "roupa",
            "jantar",
            "almoco",
        ),
    ),
    (
        "@trabalho",
        (
            "trabalho",
            "cliente",
            "reuniao",
            "relatorio",
            "deploy",
            "pull request",
            "issue",
            "codigo",
            "escritorio",
            "audiencia",
            "contrato",
            "processo",
            "peticao",
            "orcamento",
            "nota fiscal",
            "planilha",
            "apresentacao",
            "equipe",
            "sprint",
            "servidor",
        ),
    ),
)

_DIAS_SEMANA: Dict[str, int] = {
    "segunda": 0,
    "segunda-feira": 0,
    "terca": 1,
    "terca-feira": 1,
    "quarta": 2,
    "quarta-feira": 2,
    "quinta": 3,
    "quinta-feira": 3,
    "sexta": 4,
    "sexta-feira": 4,
    "sabado": 5,
    "domingo": 6,
}

_PREFIXOS_VOZ_RE = re.compile(
    r"^(?:(?:ei|oi|ola|opa|fala)\s+(?:nextor|nestor|claude|agy)[,:\s]+)*"
    r"(?:(?:anotar|anota|anote|capturar|captura|adicionar|adiciona|lembrete)\b"
    r"(?:\s+(?:ai|aqui|pra\s+mim|para\s+mim|no\s+inbox|na\s+caixa\s+de\s+entrada|no\s+gtd|tarefa|que|de|para))?"
    r"|(?:nova\s+tarefa|tarefa)\b"
    r"|(?:lembrar|lembra)\s*:"
    r")\s*[,:\s-]*",
    flags=re.IGNORECASE,
)

_MARCADOR_LISTA_RE = re.compile(
    r"^\s*(?:[-*•+▪▸▹>]\s*)?(?:(?:\[\s*[xX ]?\s*\])|(?:\(\s*[xX ]?\s*\))|(?:\d{1,3}\s*[.)\]:-]))?\s*(?:[-*•+▪▸▹>]\s*)?"
)


def _sem_acento(texto: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", texto or "") if unicodedata.category(c) != "Mn"
    ).lower()


def limpar_frase_voz(frase: str) -> str:
    """Remove prefixos de comando de voz ('Anota: comprar caderno' -> 'comprar caderno')."""
    texto = (frase or "").strip()
    if not texto:
        return ""
    limpo = _PREFIXOS_VOZ_RE.sub("", texto).strip(" \t\r\n,.;:-")
    return limpo or texto.strip(" \t\r\n,.;:-")


def extrair_contexto_explicito(texto: str) -> Tuple[Optional[str], str]:
    """Procura uma tag @contexto explicita no texto e devolve (contexto_ou_None, texto_limpo)."""
    if not texto:
        return None, ""
    m = re.search(r"(?:^|\s)(@(?:faculdade|casa|trabalho|academia|leitura|estudo|qualquer))\b", texto, flags=re.IGNORECASE)
    if not m:
        return None, texto.strip()
    ctx = normalizar_contexto(m.group(1))
    sem_tag = (texto[: m.start()] + " " + texto[m.end() :]).strip()
    sem_tag = re.sub(r"\s{2,}", " ", sem_tag)
    return ctx, sem_tag or texto.strip()


def inferir_contexto(texto: str) -> str:
    """Infere o contexto GTD (@faculdade, @casa, @trabalho, @academia, @leitura, @estudo) pelo texto."""
    ctx_exp, _ = extrair_contexto_explicito(texto)
    if ctx_exp:
        return ctx_exp

    base = f" {_sem_acento(texto)} "
    for contexto, palavras in _MAPA_PALAVRAS_CONTEXTO:
        for p in palavras:
            if p in base:
                return contexto
    return "@qualquer"


def extrair_prazo_de_texto(texto: str, referencia: Optional[date] = None) -> Optional[str]:
    """Extrai data de prazo em formato YYYY-MM-DD a partir de expressoes naturais em portugues."""
    if not texto:
        return None
    hoje = referencia or date.today()
    base = _sem_acento(texto)

    # 1. Data ISO explicita YYYY-MM-DD
    m_iso = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", base)
    if m_iso:
        try:
            d = date(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3)))
            return d.isoformat()
        except ValueError:
            pass

    # 2. Data BR DD/MM/YYYY ou DD/MM
    m_br = re.search(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b", base)
    if m_br:
        dia_n = int(m_br.group(1))
        mes_n = int(m_br.group(2))
        ano_raw = m_br.group(3)
        if ano_raw:
            ano_n = int(ano_raw)
            if ano_n < 100:
                ano_n += 2000
        else:
            ano_n = hoje.year
        try:
            d = date(ano_n, mes_n, dia_n)
            if not ano_raw and d < hoje:
                d = date(hoje.year + 1, mes_n, dia_n)
            return d.isoformat()
        except ValueError:
            pass

    # 3. Expressoes relativas
    if re.search(r"\bdepois\s+de\s+amanha\b", base):
        return (hoje + timedelta(days=2)).isoformat()
    if re.search(r"\bamanha\b", base):
        return (hoje + timedelta(days=1)).isoformat()
    if re.search(r"\bhoje\b", base):
        return hoje.isoformat()
    if re.search(r"\b(?:semana\s+que\s+vem|proxima\s+semana)\b", base):
        return (hoje + timedelta(days=7)).isoformat()

    m_daqui = re.search(r"\bdaqui\s+a\s+(\d{1,3})\s+dias?\b", base)
    if m_daqui:
        return (hoje + timedelta(days=int(m_daqui.group(1)))).isoformat()

    # 4. Dia da semana ("tenho prova quinta", "ate sexta", "na segunda-feira")
    for nome_dia, alvo_weekday in sorted(_DIAS_SEMANA.items(), key=lambda x: -len(x[0])):
        if re.search(rf"\b{re.escape(nome_dia)}\b", base):
            delta = (alvo_weekday - hoje.weekday()) % 7
            if delta == 0:
                delta = 7
            return (hoje + timedelta(days=delta)).isoformat()

    return None


def inferir_energia(texto: str, contexto: str = "@qualquer") -> str:
    """Infere o nivel de energia (baixa, media, alta) com base no esforco sugerido pelo texto."""
    base = _sem_acento(texto)
    if any(
        p in base
        for p in (
            "prova",
            "exame",
            "tcc",
            "artigo",
            "treino",
            "academia",
            "relatorio",
            "arquitetura",
            "audiencia",
            "apresentacao",
            "urgente",
            "importante",
        )
    ):
        return "alta"
    if any(
        p in base
        for p in (
            "comprar",
            "ligar",
            "agendar",
            "responder",
            "email",
            "mensagem",
            "separar",
            "lembrar",
            "anotar",
        )
    ):
        return "baixa"
    if contexto == "@academia":
        return "alta"
    return "media"


def sugerir_projeto(
    texto: str,
    projetos_ativos: Optional[Iterable[Projeto]] = None,
    db: Optional[ArmazenamentoGTD] = None,
) -> Optional[Dict[str, str]]:
    """Associa o texto a um projeto ativo existente quando houver correspondencia de palavras."""
    if projetos_ativos is None:
        try:
            banco = db if db is not None else ArmazenamentoGTD()
            projetos_ativos = banco.listar_projetos(estado="ativo")
        except Exception:
            projetos_ativos = []

    base_txt = _sem_acento(texto)
    tokens_txt = {t for t in re.findall(r"[a-z0-9]{3,}", base_txt)}
    melhor: Optional[Projeto] = None
    melhor_pontuacao = 0

    for proj in projetos_ativos or []:
        nome_norm = _sem_acento(proj.nome)
        if not nome_norm:
            continue
        if nome_norm in base_txt:
            return {"id": proj.id, "nome": proj.nome}
        tokens_proj = {t for t in re.findall(r"[a-z0-9]{4,}", nome_norm)}
        comuns = len(tokens_txt & tokens_proj)
        if comuns > melhor_pontuacao:
            melhor_pontuacao = comuns
            melhor = proj

    if melhor and melhor_pontuacao > 0:
        return {"id": melhor.id, "nome": melhor.nome}
    return None


def sugerir_organizacao(
    titulo_ou_item: Union[str, Item],
    db: Optional[ArmazenamentoGTD] = None,
    cfg: Optional[Mapping[str, Any]] = None,
    referencia_data: Optional[date] = None,
    projetos_ativos: Optional[Iterable[Projeto]] = None,
) -> Dict[str, Any]:
    """Gera sugestao completa de organizacao para um item capturado usando o metodo ativo.

    Sugere:
    - contexto (@faculdade, @casa, @trabalho, @academia, @leitura, @estudo, @qualquer)
    - prazo (YYYY-MM-DD ou None)
    - projeto_id e projeto_nome (se casar com algum projeto ativo)
    - energia (baixa, media, alta)
    - metodo (slug e nome do metodo ativo)
    - coluna_sugerida e coluna_titulo (onde o item fica melhor no metodo ativo)
    - metadados_sugeridos (ex: quadrante de Eisenhower, balde do PARA, coluna do Kanban)
    """
    config_efetiva = dict(cfg) if cfg is not None else carregar_config()
    organizador_ligado = agente_ativo(config_efetiva, "organizar_inbox")

    if isinstance(titulo_ou_item, Item):
        item_base = Item.from_dict(titulo_ou_item.to_dict())
        texto = f"{item_base.titulo} {item_base.nota}".strip()
    else:
        titulo_limpo = limpar_frase_voz(str(titulo_ou_item or ""))
        ctx_exp, titulo_sem_tag = extrair_contexto_explicito(titulo_limpo)
        item_base = Item(
            titulo=titulo_sem_tag or titulo_limpo,
            contexto=ctx_exp or "@qualquer",
            estado="inbox",
        )
        texto = titulo_limpo

    contexto_sug = (
        item_base.contexto
        if item_base.contexto != "@qualquer"
        else (inferir_contexto(texto) if organizador_ligado else "@qualquer")
    )
    prazo_sug = item_base.prazo or (
        extrair_prazo_de_texto(texto, referencia=referencia_data) if organizador_ligado else None
    )
    energia_sug = inferir_energia(texto, contexto=contexto_sug) if organizador_ligado else item_base.energia

    proj_info = None
    if item_base.projeto_id:
        proj_info = {"id": item_base.projeto_id, "nome": ""}
        if db is not None:
            p_obj = db.obter_projeto(item_base.projeto_id)
            if p_obj:
                proj_info["nome"] = p_obj.nome
    elif organizador_ligado:
        proj_info = sugerir_projeto(texto, projetos_ativos=projetos_ativos, db=db)

    metodo = metodo_ativo(config_efetiva)
    # Simula o item com os atributos sugeridos como acao ativa para ver a coluna recomendada
    item_simulado = Item(
        id=item_base.id,
        titulo=item_base.titulo,
        nota=item_base.nota,
        contexto=contexto_sug,
        estado="proxima",
        projeto_id=proj_info["id"] if proj_info else None,
        prazo=prazo_sug,
        energia=energia_sug,
        metadados=dict(item_base.metadados or {}),
    )

    if metodo.slug == "gtd":
        base_lower = _sem_acento(texto)
        if any(p in base_lower for p in ("aguardando", "esperando", "cobrar de", "resposta de")):
            coluna_sug = "aguardando"
        elif any(p in base_lower for p in ("algum dia", "talvez", "no futuro", "ideia para")):
            coluna_sug = "algum_dia"
        else:
            coluna_sug = "proxima"
    elif metodo.slug == "kanban":
        coluna_sug = "a_fazer"
    else:
        coluna_sug = metodo.classificar(item_simulado)

    colunas_mapa = {c["id"]: c["titulo"] for c in metodo.colunas()}
    coluna_titulo = colunas_mapa.get(coluna_sug, coluna_sug)

    metadados_sug: Dict[str, Any] = {}
    if metodo.slug == "eisenhower" and coluna_sug in ("fazer", "agendar", "delegar", "eliminar"):
        metadados_sug["quadrante"] = coluna_sug
        metadados_sug["urgente"] = coluna_sug in ("fazer", "delegar")
        metadados_sug["importante"] = coluna_sug in ("fazer", "agendar")
    elif metodo.slug == "para" and coluna_sug in ("inbox", "projetos", "areas", "recursos", "arquivos"):
        metadados_sug["balde_para"] = coluna_sug
    elif metodo.slug == "kanban" and coluna_sug in ("a_fazer", "fazendo", "feito"):
        metadados_sug["coluna_kanban"] = coluna_sug

    partes_resumo = [f"Contexto {contexto_sug}"]
    if prazo_sug:
        partes_resumo.append(f"prazo {prazo_sug}")
    if proj_info and proj_info.get("nome"):
        partes_resumo.append(f"projeto '{proj_info['nome']}'")
    partes_resumo.append(f"{metodo.nome}: {coluna_titulo}")

    return {
        "titulo": item_base.titulo,
        "contexto": contexto_sug,
        "prazo": prazo_sug,
        "energia": energia_sug,
        "projeto_id": proj_info["id"] if proj_info else None,
        "projeto_nome": proj_info["nome"] if proj_info else None,
        "metodo": metodo.slug,
        "metodo_nome": metodo.nome,
        "coluna_sugerida": coluna_sug,
        "coluna_titulo": coluna_titulo,
        "estado_sugerido": coluna_sug if metodo.slug == "gtd" else "proxima",
        "metadados_sugeridos": metadados_sug,
        "organizador_ativo": organizador_ligado,
        "resumo": ", ".join(partes_resumo),
    }


def aplicar_organizacao_item(
    item_id: str,
    aceitar_sugestao: bool = True,
    contexto: Optional[str] = None,
    prazo: Optional[str] = None,
    projeto_id: Optional[str] = None,
    energia: Optional[str] = None,
    coluna: Optional[str] = None,
    estado: Optional[str] = None,
    titulo: Optional[str] = None,
    nota: Optional[str] = None,
    db: Optional[ArmazenamentoGTD] = None,
    cfg: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Aplica a sugestao automatica (ou os ajustes escolhidos pela pessoa) a um item do inbox."""
    banco = db if db is not None else ArmazenamentoGTD()
    item = banco.obter_item(str(item_id or "").strip())
    if item is None:
        raise ValueError(f"Item com id '{item_id}' nao encontrado.")

    config_efetiva = dict(cfg) if cfg is not None else carregar_config()
    sugestao = item.obter_meta("sugestao_organizacao")
    if not isinstance(sugestao, dict):
        sugestao = sugerir_organizacao(item, db=banco, cfg=config_efetiva)

    if titulo is not None and str(titulo).strip():
        item.titulo = str(titulo).strip()
    if nota is not None:
        item.nota = str(nota).strip()

    if aceitar_sugestao:
        ctx_final = contexto if contexto is not None else sugestao.get("contexto", item.contexto)
        prazo_final = prazo if prazo is not None else sugestao.get("prazo", item.prazo)
        proj_final = projeto_id if projeto_id is not None else sugestao.get("projeto_id", item.projeto_id)
        energia_final = energia if energia is not None else sugestao.get("energia", item.energia)
        coluna_final = coluna if coluna is not None else sugestao.get("coluna_sugerida")
        estado_final = estado if estado is not None else sugestao.get("estado_sugerido", "proxima")
    else:
        ctx_final = contexto if contexto is not None else item.contexto
        prazo_final = prazo if prazo is not None else item.prazo
        proj_final = projeto_id if projeto_id is not None else item.projeto_id
        energia_final = energia if energia is not None else item.energia
        coluna_final = coluna
        estado_final = estado if estado is not None else item.estado

    item.contexto = normalizar_contexto(ctx_final)
    item.prazo = normalizar_prazo(prazo_final)
    item.projeto_id = (str(proj_final).strip() or None) if proj_final is not None else None
    if energia_final in ENERGIAS_PERMITIDAS:
        item.energia = str(energia_final)

    metodo = metodo_ativo(config_efetiva)
    if coluna_final and coluna_final in metodo.ids_colunas():
        metodo.mover(item, coluna_final, banco.listar_itens())
        if metodo.slug != "gtd" and item.estado == "inbox" and estado_final == "proxima":
            item.estado = "proxima"
    elif estado_final in ("inbox", "proxima", "aguardando", "algum_dia", "feito"):
        item.estado = estado_final

    item.definir_meta("sugestao_organizacao", sugestao)
    item.definir_meta("organizado_em", datetime.now().isoformat(timespec="seconds"))
    salvo = banco.salvar_item(item)

    return {
        "ok": True,
        "item": salvo.to_dict(),
        "metodo": metodo.slug,
        "coluna": metodo.classificar(salvo),
        "sugestao": sugestao,
    }


def _decodificar_bytes_entrada(
    dados: Optional[Union[bytes, str]] = None,
    caminho: Optional[Union[str, Path]] = None,
) -> bytes:
    """Converte bytes, base64 (com ou sem data URI) ou caminho de arquivo em bytes brutos."""
    if isinstance(dados, bytes):
        bruto = dados
    elif isinstance(dados, str) and dados.strip():
        s = dados.strip()
        if s.startswith("data:") and "," in s:
            s = s.split(",", 1)[1].strip()
        try:
            bruto = base64.b64decode(s, validate=False)
        except Exception as e:
            raise ValueError("Conteudo base64 invalido.") from e
    elif caminho:
        p = Path(caminho)
        if not p.exists() or not p.is_file():
            raise ValueError("Arquivo nao encontrado para captura.")
        bruto = p.read_bytes()
    else:
        raise ValueError("Nenhum conteudo fornecido para captura.")

    if len(bruto) > LIMITE_BYTES_IMAGEM:
        raise ValueError("Arquivo excede o tamanho maximo permitido (10 MB).")
    return bruto


def transcrever_voz_para_captura(
    texto: str = "",
    audio_bytes: Optional[Union[bytes, str]] = None,
    caminho_audio: Optional[Union[str, Path]] = None,
    idioma: str = "pt-BR",
    stt_fn: Optional[Callable[..., str]] = None,
) -> Tuple[str, str]:
    """Reusa a transcricao de voz existente no projeto (telegram_bot.transcrever_audio e nexvoice).

    Se ``texto`` ja vier preenchido (por exemplo do Web Speech API do PWA ou do ouvinte Vosk),
    usa o texto diretamente sem reprocessar audio.
    Retorna (texto_transcrito, motor_usado).
    """
    if texto and str(texto).strip():
        return str(texto).strip(), "texto"

    raw_bytes: Optional[bytes] = None
    if audio_bytes is not None:
        raw_bytes = _decodificar_bytes_entrada(dados=audio_bytes)

    if stt_fn is not None:
        res = stt_fn(audio_bytes=raw_bytes, caminho_audio=caminho_audio, idioma=idioma)
        return (str(res or "").strip(), "custom")

    # 1. Reusa o pipeline de transcricao local do Telegram (Vosk offline) quando disponivel
    try:
        from .. import telegram_bot
        entrada = raw_bytes if raw_bytes is not None else caminho_audio
        if entrada is not None:
            transcrito_tg = telegram_bot.transcrever_audio(entrada)
            if (
                transcrito_tg
                and not transcrito_tg.startswith("Modulo Vosk")
                and not transcrito_tg.startswith("Modelo Vosk")
                and not transcrito_tg.startswith("Formato de audio")
            ):
                return transcrito_tg.strip(), "vosk"
    except Exception:
        pass

    # 2. Reusa o pipeline de STT local do NexVoice (faster-whisper / whisper / vosk)
    try:
        from ..nexvoice.pipeline import transcrever_trecho_audio
        motor_cfg = getattr(config, "NEXVOICE_STT_MOTOR", "faster_whisper") or "faster_whisper"
        txt_nv, motor_nv = transcrever_trecho_audio(
            audio_bytes=raw_bytes,
            caminho_wav=caminho_audio,
            idioma_origem=idioma,
            motor_stt=motor_cfg,
        )
        if txt_nv and motor_nv != "stub":
            return txt_nv.strip(), motor_nv
    except Exception:
        pass

    return "", "indisponivel"


_GATILHOS_FRASE_TAREFA = (
    "tenho prova",
    "tenho exame",
    "tenho aula",
    "tenho trabalho",
    "tenho que ",
    "preciso ",
    "nao esquecer de ",
    "nao posso esquecer de ",
    "lembrar de ",
    "entregar ",
    "pagar ",
    "comprar ",
    "estudar para ",
)


def frase_parece_captura_tarefa(frase: str) -> bool:
    """Identifica frases naturais de captura ('Anota: comprar caderno', 'tenho prova quinta')."""
    limpa = (frase or "").strip()
    if not limpa:
        return False
    base = _sem_acento(limpa)
    if re.match(r"^(?:anota|anotar|anote|lembra|lembrar|lembrete|captura|capturar)\s*[:,-]\s*.+$", base):
        return True
    if re.match(r"^(?:anota|anotar|anote|captura|capturar|nova)\s+tarefa\b", base):
        return True
    if any(base.startswith(g) for g in _GATILHOS_FRASE_TAREFA):
        return True
    return False


def capturar_por_voz(
    texto: str = "",
    audio_bytes: Optional[Union[bytes, str]] = None,
    caminho_audio: Optional[Union[str, Path]] = None,
    nota: str = "",
    contexto: Optional[str] = None,
    prazo: Optional[str] = None,
    projeto_id: Optional[str] = None,
    aplicar_sugestao_automatica: bool = False,
    origem: str = "voz",
    db: Optional[ArmazenamentoGTD] = None,
    cfg: Optional[Mapping[str, Any]] = None,
    stt_fn: Optional[Callable[..., str]] = None,
    referencia_data: Optional[date] = None,
) -> Dict[str, Any]:
    """Captura uma tarefa por voz, adiciona ao inbox e devolve sugestao de organizacao automatica."""
    banco = db if db is not None else ArmazenamentoGTD()
    config_efetiva = dict(cfg) if cfg is not None else carregar_config()

    bruto, motor_stt = transcrever_voz_para_captura(
        texto=texto,
        audio_bytes=audio_bytes,
        caminho_audio=caminho_audio,
        stt_fn=stt_fn,
    )
    if not bruto or not bruto.strip():
        raise ValueError("Nao foi possivel transcrever ou identificar a tarefa falada.")

    limpo = limpar_frase_voz(bruto)
    ctx_explicito, titulo_final = extrair_contexto_explicito(limpo)
    if not titulo_final:
        raise ValueError("O titulo da tarefa falada nao pode ser vazio.")

    sugestao = sugerir_organizacao(
        titulo_limpo := limpo,
        db=banco,
        cfg=config_efetiva,
        referencia_data=referencia_data,
    )

    ctx_item = normalizar_contexto(contexto) if contexto else (ctx_explicito or sugestao["contexto"])
    prazo_item = normalizar_prazo(prazo) if prazo is not None else sugestao["prazo"]
    proj_item = projeto_id if projeto_id is not None else sugestao["projeto_id"]
    energia_item = sugestao["energia"]

    item = Item(
        id=str(uuid.uuid4()),
        titulo=titulo_final,
        nota=(nota or "").strip(),
        contexto=ctx_item,
        estado="inbox",
        projeto_id=proj_item,
        prazo=prazo_item,
        energia=energia_item,
        origem=origem,
        metadados={
            "captura_tipo": "voz",
            "motor_stt": motor_stt,
            "transcricao_original": titulo_limpo,
            "sugestao_organizacao": sugestao,
        },
    )
    salvo = banco.salvar_item(item)

    if aplicar_sugestao_automatica:
        aplicado = aplicar_organizacao_item(
            salvo.id,
            aceitar_sugestao=True,
            contexto=ctx_item,
            prazo=prazo_item,
            projeto_id=proj_item,
            db=banco,
            cfg=config_efetiva,
        )
        salvo = Item.from_dict(aplicado["item"])

    return {
        "ok": True,
        "item": salvo.to_dict(),
        "transcricao": bruto,
        "motor_stt": motor_stt,
        "sugestao": sugestao,
        "mensagem": (
            f"Capturado no inbox: '{salvo.titulo}'. "
            f"Sugestao ({sugestao['metodo_nome']}): {sugestao['resumo']}."
        ),
    }


# ---------------------------------------------------------------------------
# OCR plugavel de listas de tarefas (Tesseract local, HTTP ou Ollama vision)
# ---------------------------------------------------------------------------


def _resolver_executavel_tesseract() -> Optional[str]:
    cmd_cfg = (os.getenv("NEXTOR_TESSERACT_CMD", "") or getattr(config, "TESSERACT_CMD", "")).strip()
    if cmd_cfg:
        p = Path(cmd_cfg)
        if p.is_file():
            return str(p)
        achado_cfg = shutil.which(cmd_cfg)
        if achado_cfg:
            return achado_cfg
        return None
    achado = shutil.which("tesseract")
    if achado:
        return achado
    for candidato in (
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
        "/usr/bin/tesseract",
        "/usr/local/bin/tesseract",
    ):
        if Path(candidato).is_file():
            return candidato
    return None


def status_ocr(motor: Optional[str] = None) -> Dict[str, Any]:
    """Informa qual provedor de OCR esta configurado e se esta pronto para uso."""
    motor_cfg = (
        motor
        or os.getenv("NEXTOR_OCR_PROVEDOR", "")
        or getattr(config, "OCR_PROVEDOR", "auto")
        or "auto"
    ).strip().lower()
    if motor_cfg not in MOTORES_OCR_SUPORTADOS:
        motor_cfg = "auto"

    if motor_cfg == "nenhum":
        return {
            "configurado": False,
            "provedor": "nenhum",
            "aviso": (
                "Nenhum provedor de OCR configurado. Instale o Tesseract OCR local "
                "(NEXTOR_TESSERACT_CMD) ou configure NEXTOR_OCR_PROVEDOR no .env."
            ),
        }

    if motor_cfg == "stub":
        return {"configurado": True, "provedor": "stub", "aviso": ""}

    tess_bin = _resolver_executavel_tesseract()
    tem_pytesseract = False
    try:
        import pytesseract  # type: ignore  # noqa: F401
        tem_pytesseract = True
    except ImportError:
        tem_pytesseract = False

    tess_disponivel = bool(tess_bin)
    url_http = (os.getenv("NEXTOR_OCR_URL", "") or getattr(config, "OCR_URL", "")).strip()
    modelo_ollama = (os.getenv("NEXTOR_OCR_OLLAMA_MODELO", "") or getattr(config, "OCR_OLLAMA_MODELO", "")).strip()

    if motor_cfg == "tesseract":
        if tess_disponivel:
            return {"configurado": True, "provedor": "tesseract", "pytesseract": tem_pytesseract, "aviso": ""}
        return {
            "configurado": False,
            "provedor": "tesseract",
            "aviso": (
                "Tesseract OCR nao encontrado no sistema. Instale o tesseract-ocr ou defina "
                "NEXTOR_TESSERACT_CMD no .env."
            ),
        }

    if motor_cfg == "http":
        if url_http:
            return {"configurado": True, "provedor": "http", "aviso": ""}
        return {
            "configurado": False,
            "provedor": "http",
            "aviso": "Provedor OCR HTTP selecionado, mas NEXTOR_OCR_URL nao esta definido no .env.",
        }

    if motor_cfg == "ollama":
        if modelo_ollama:
            return {"configurado": True, "provedor": "ollama", "aviso": ""}
        return {
            "configurado": False,
            "provedor": "ollama",
            "aviso": "Provedor OCR Ollama selecionado, mas NEXTOR_OCR_OLLAMA_MODELO nao esta definido no .env.",
        }

    # modo "auto": prioriza tesseract local, depois http, depois ollama
    if tess_disponivel:
        return {"configurado": True, "provedor": "tesseract", "pytesseract": tem_pytesseract, "aviso": ""}
    if url_http:
        return {"configurado": True, "provedor": "http", "aviso": ""}
    if modelo_ollama:
        return {"configurado": True, "provedor": "ollama", "aviso": ""}

    return {
        "configurado": False,
        "provedor": "nenhum",
        "aviso": (
            "Nenhum provedor de OCR disponível. Instale o Tesseract local (ou defina "
            "NEXTOR_TESSERACT_CMD / NEXTOR_OCR_URL / NEXTOR_OCR_OLLAMA_MODELO no .env)."
        ),
    }


def _ocr_via_tesseract(imagem_bytes: bytes, idioma: str = "por+eng") -> str:
    tess_bin = _resolver_executavel_tesseract()
    if not tess_bin:
        raise RuntimeError("Executavel do Tesseract nao encontrado.")

    lang = (os.getenv("NEXTOR_OCR_IDIOMA", "") or getattr(config, "OCR_IDIOMA", "") or idioma or "por+eng").strip()

    with tempfile.NamedTemporaryFile(suffix=".png", prefix="nextor_ocr_", delete=False) as tmp:
        tmp.write(imagem_bytes)
        caminho_img = Path(tmp.name)

    try:
        # Tenta CLI direto do Tesseract para nao depender obrigatoriamente de PIL/pytesseract
        for lang_tentativa in (lang, "por", "eng"):
            cmd = [tess_bin, str(caminho_img), "stdout", "-l", lang_tentativa]
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
            if res.returncode == 0:
                saida = res.stdout.decode("utf-8", errors="replace").strip()
                if saida:
                    return saida
        cmd_sem_lang = [tess_bin, str(caminho_img), "stdout"]
        res = subprocess.run(cmd_sem_lang, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
        return res.stdout.decode("utf-8", errors="replace").strip()
    finally:
        if caminho_img.exists():
            try:
                caminho_img.unlink()
            except Exception:
                pass


def _ocr_via_http(imagem_bytes: bytes) -> str:
    import json

    url = (os.getenv("NEXTOR_OCR_URL", "") or getattr(config, "OCR_URL", "")).strip()
    if not url:
        raise RuntimeError("NEXTOR_OCR_URL nao configurado.")
    token = (os.getenv("NEXTOR_OCR_TOKEN", "") or getattr(config, "OCR_TOKEN", "")).strip()

    payload = json.dumps({
        "image_base64": base64.b64encode(imagem_bytes).decode("ascii"),
    }).encode("utf-8")
    headers = {"Content-Type": "application/json", "User-Agent": "Nextor-OCR/1.0"}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 - URL configurada pelo dono no .env
        dados = json.loads(resp.read().decode("utf-8"))
        return str(dados.get("texto") or dados.get("text") or "").strip()


def _ocr_via_ollama(imagem_bytes: bytes) -> str:
    import json

    modelo = (os.getenv("NEXTOR_OCR_OLLAMA_MODELO", "") or getattr(config, "OCR_OLLAMA_MODELO", "")).strip()
    if not modelo:
        raise RuntimeError("NEXTOR_OCR_OLLAMA_MODELO nao configurado.")
    url = getattr(config, "OLLAMA_URL", "http://localhost:11434/api/chat")

    payload = json.dumps({
        "model": modelo,
        "stream": False,
        "messages": [
            {
                "role": "user",
                "content": (
                    "Transcreva fielmente a lista de tarefas escrita nesta imagem, "
                    "mantendo um item por linha, sem comentarios extras."
                ),
                "images": [base64.b64encode(imagem_bytes).decode("ascii")],
            }
        ],
    }).encode("utf-8")
    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=45) as resp:  # noqa: S310 - Ollama local
        dados = json.loads(resp.read().decode("utf-8"))
        msg = dados.get("message") or {}
        return str(msg.get("content") or dados.get("response") or "").strip()


def extrair_texto_ocr(
    imagem_bytes: Optional[Union[bytes, str]] = None,
    caminho_imagem: Optional[Union[str, Path]] = None,
    texto_ocr_simulado: Optional[str] = None,
    motor: Optional[str] = None,
    ocr_fn: Optional[Callable[[bytes], str]] = None,
) -> Dict[str, Any]:
    """Executa OCR na imagem da lista de tarefas usando o provedor configurado.

    Se nenhum provedor estiver configurado ou instalado, retorna ``ok=False`` e um
    ``aviso`` claro sem quebrar a aplicacao.
    """
    if texto_ocr_simulado is not None and str(texto_ocr_simulado).strip():
        return {
            "ok": True,
            "provedor": "texto_direto",
            "texto": str(texto_ocr_simulado).strip(),
            "aviso": "",
        }

    try:
        bruto = _decodificar_bytes_entrada(dados=imagem_bytes, caminho=caminho_imagem)
    except ValueError as e:
        return {"ok": False, "provedor": "nenhum", "texto": "", "erro": str(e), "aviso": str(e)}

    if ocr_fn is not None:
        try:
            texto_custom = str(ocr_fn(bruto) or "").strip()
            return {"ok": True, "provedor": "custom", "texto": texto_custom, "aviso": ""}
        except Exception as e:
            log.warning("Falha no provedor OCR customizado: %s", type(e).__name__)
            return {
                "ok": False,
                "provedor": "custom",
                "texto": "",
                "erro": "falha_ocr",
                "aviso": "Nao foi possivel ler a imagem com o provedor configurado.",
            }

    info = status_ocr(motor=motor)
    if not info["configurado"]:
        return {
            "ok": False,
            "provedor": info["provedor"],
            "texto": "",
            "erro": "ocr_nao_configurado",
            "aviso": info["aviso"],
        }

    provedor = info["provedor"]
    try:
        if provedor == "stub":
            texto = "- Comprar caderno de calculo\n- Entregar trabalho de direito quinta\n- Treinar costas na academia"
        elif provedor == "tesseract":
            texto = _ocr_via_tesseract(bruto)
        elif provedor == "http":
            texto = _ocr_via_http(bruto)
        elif provedor == "ollama":
            texto = _ocr_via_ollama(bruto)
        else:
            texto = ""
    except Exception as e:
        # Nunca loga a imagem nem tokens do provedor
        log.warning("Falha ao executar OCR (%s): %s", provedor, type(e).__name__)
        return {
            "ok": False,
            "provedor": provedor,
            "texto": "",
            "erro": "falha_execucao_ocr",
            "aviso": f"O provedor de OCR ({provedor}) falhou ao ler a imagem. Verifique a configuracao no .env.",
        }

    return {
        "ok": True,
        "provedor": provedor,
        "texto": texto,
        "aviso": "" if texto else "Nenhum texto legivel foi encontrado na imagem.",
    }


def separar_itens_lista_ocr(texto_ocr: str) -> List[str]:
    """Separa o texto extraido por OCR de uma lista (papel, quadro, print) em itens individuais."""
    if not texto_ocr or not texto_ocr.strip():
        return []

    linhas_brutas: List[str] = []
    for linha in texto_ocr.splitlines():
        ln = linha.strip()
        if not ln:
            continue
        # Se uma unica linha tiver varios itens separados por ponto e virgula, divide tambem
        if ";" in ln and not ln.startswith("http"):
            partes = [p.strip() for p in ln.split(";") if p.strip()]
            if len(partes) > 1:
                linhas_brutas.extend(partes)
                continue
        linhas_brutas.append(ln)

    itens: List[str] = []
    vistos: set = set()
    cabecalhos_ignorar = {
        "lista de tarefas",
        "tarefas",
        "to do",
        "to-do",
        "todo",
        "todo list",
        "afazeres",
        "pendencias",
        "inbox",
    }

    for linha in linhas_brutas:
        # Ignora itens ja marcados como concluidos na lista escrita: - [x] ou [x] ou (x)
        if re.match(r"^\s*(?:[-*•+▪▸▹>]\s*)?[\[(]\s*[xX]\s*[\])]", linha):
            continue
        limpo = _MARCADOR_LISTA_RE.sub("", linha).strip(" \t\r\n-–—•*:")
        limpo = re.sub(r"\s{2,}", " ", limpo)
        if len(limpo) < 2:
            continue
        chave = _sem_acento(limpo).rstrip(":.")
        if chave in cabecalhos_ignorar:
            continue
        if chave not in vistos:
            vistos.add(chave)
            itens.append(limpo)

    return itens


def extrair_lista_de_foto(
    imagem_bytes: Optional[Union[bytes, str]] = None,
    caminho_imagem: Optional[Union[str, Path]] = None,
    texto_ocr: Optional[str] = None,
    motor: Optional[str] = None,
    origem: str = "foto",
    db: Optional[ArmazenamentoGTD] = None,
    cfg: Optional[Mapping[str, Any]] = None,
    ocr_fn: Optional[Callable[[bytes], str]] = None,
    referencia_data: Optional[date] = None,
) -> Dict[str, Any]:
    """Le uma foto de lista de tarefas via OCR, separa os itens, monta sugestoes de organizacao
    e guarda um lote pendente de confirmacao (sem salvar no banco antes da confirmacao).
    """
    global _ULTIMO_LOTE_OCR_ID

    res_ocr = extrair_texto_ocr(
        imagem_bytes=imagem_bytes,
        caminho_imagem=caminho_imagem,
        texto_ocr_simulado=texto_ocr,
        motor=motor,
        ocr_fn=ocr_fn,
    )
    if not res_ocr.get("ok"):
        return {
            "ok": False,
            "erro": res_ocr.get("erro", "ocr_indisponivel"),
            "provedor": res_ocr.get("provedor", "nenhum"),
            "aviso": res_ocr.get("aviso", "OCR indisponivel."),
            "mensagem": res_ocr.get("aviso", "OCR indisponivel."),
            "itens": [],
        }

    banco = db if db is not None else ArmazenamentoGTD()
    config_efetiva = dict(cfg) if cfg is not None else carregar_config()
    projetos_ativos = banco.listar_projetos(estado="ativo")

    titulos = separar_itens_lista_ocr(res_ocr.get("texto", ""))
    itens_propostos: List[Dict[str, Any]] = []
    for idx, titulo in enumerate(titulos, 1):
        sug = sugerir_organizacao(
            titulo,
            db=banco,
            cfg=config_efetiva,
            referencia_data=referencia_data,
            projetos_ativos=projetos_ativos,
        )
        itens_propostos.append({
            "indice": idx,
            "titulo": sug["titulo"],
            "contexto": sug["contexto"],
            "prazo": sug["prazo"],
            "energia": sug["energia"],
            "projeto_id": sug["projeto_id"],
            "projeto_nome": sug["projeto_nome"],
            "metodo": sug["metodo"],
            "coluna_sugerida": sug["coluna_sugerida"],
            "coluna_titulo": sug["coluna_titulo"],
            "selecionado": True,
            "sugestao": sug,
        })

    lote_id = f"ocr_{uuid.uuid4().hex[:10]}"
    lote = {
        "lote_id": lote_id,
        "provedor": res_ocr.get("provedor", "tesseract"),
        "origem": origem,
        "total_itens": len(itens_propostos),
        "itens": itens_propostos,
        "requer_confirmacao": True,
        "criado_em": datetime.now().isoformat(timespec="seconds"),
    }

    if itens_propostos:
        if len(_LOTES_OCR_PENDENTES) >= MAX_LOTES_PENDENTES:
            mais_antigo = next(iter(_LOTES_OCR_PENDENTES))
            _LOTES_OCR_PENDENTES.pop(mais_antigo, None)
        _LOTES_OCR_PENDENTES[lote_id] = lote
        _ULTIMO_LOTE_OCR_ID = lote_id
        resumo_linhas = [
            f"{it['indice']}. {it['titulo']} ({it['contexto']}"
            + (f", prazo {it['prazo']}" if it.get("prazo") else "")
            + f", {it['coluna_titulo']})"
            for it in itens_propostos[:10]
        ]
        mensagem = (
            f"Encontrei {len(itens_propostos)} item(ns) na imagem:\n"
            + "\n".join(resumo_linhas)
            + "\nConfirme para salvar no inbox (ex.: /confirmar_ocr ou no painel)."
        )
    else:
        mensagem = res_ocr.get("aviso") or "Nenhum item de tarefa foi identificado na imagem."

    return {
        "ok": True,
        **lote,
        "aviso": res_ocr.get("aviso", ""),
        "mensagem": mensagem,
    }


def obter_lote_ocr_pendente(lote_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Retorna o lote de OCR pendente pelo ID ou o mais recente."""
    alvo = (lote_id or _ULTIMO_LOTE_OCR_ID or "").strip()
    if not alvo:
        return None
    return _LOTES_OCR_PENDENTES.get(alvo)


def descartar_lote_ocr(lote_id: Optional[str] = None) -> Dict[str, Any]:
    """Cancela e descarta um lote de OCR pendente sem salvar nada no banco."""
    global _ULTIMO_LOTE_OCR_ID
    alvo = (lote_id or _ULTIMO_LOTE_OCR_ID or "").strip()
    if not alvo or alvo not in _LOTES_OCR_PENDENTES:
        return {"ok": False, "erro": "lote_nao_encontrado", "mensagem": "Nenhuma lista de foto pendente para cancelar."}
    removido = _LOTES_OCR_PENDENTES.pop(alvo)
    if _ULTIMO_LOTE_OCR_ID == alvo:
        _ULTIMO_LOTE_OCR_ID = next(reversed(_LOTES_OCR_PENDENTES), None) if _LOTES_OCR_PENDENTES else None
    return {
        "ok": True,
        "lote_id": alvo,
        "descartados": len(removido.get("itens") or []),
        "mensagem": "Captura por foto cancelada. Nenhum item foi salvo.",
    }


def confirmar_lote_ocr(
    lote_id: Optional[str] = None,
    itens_confirmados: Optional[List[Dict[str, Any]]] = None,
    indices_selecionados: Optional[Iterable[int]] = None,
    aplicar_organizacao: bool = False,
    origem: Optional[str] = None,
    db: Optional[ArmazenamentoGTD] = None,
    cfg: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Confirma e salva os itens extraidos por OCR no inbox do GTD (com sugestoes ou ajustes)."""
    global _ULTIMO_LOTE_OCR_ID
    banco = db if db is not None else ArmazenamentoGTD()
    config_efetiva = dict(cfg) if cfg is not None else carregar_config()

    lote = None
    alvo = (lote_id or _ULTIMO_LOTE_OCR_ID or "").strip()
    if alvo and alvo in _LOTES_OCR_PENDENTES:
        lote = _LOTES_OCR_PENDENTES.pop(alvo)
        if _ULTIMO_LOTE_OCR_ID == alvo:
            _ULTIMO_LOTE_OCR_ID = next(reversed(_LOTES_OCR_PENDENTES), None) if _LOTES_OCR_PENDENTES else None

    if itens_confirmados is not None:
        lista_fonte = list(itens_confirmados)
    elif lote is not None:
        lista_fonte = list(lote.get("itens") or [])
    else:
        return {
            "ok": False,
            "erro": "nenhum_lote_pendente",
            "mensagem": "Nenhuma captura por foto pendente para confirmar.",
            "itens_salvos": [],
        }

    conjunto_indices = {int(i) for i in indices_selecionados} if indices_selecionados is not None else None
    origem_final = origem or (lote.get("origem") if lote else None) or "foto_ocr"
    salvos: List[Dict[str, Any]] = []

    for idx, entrada in enumerate(lista_fonte, 1):
        if not isinstance(entrada, dict):
            continue
        if entrada.get("selecionado", True) is False:
            continue
        ind_item = int(entrada.get("indice") or idx)
        if conjunto_indices is not None and ind_item not in conjunto_indices:
            continue

        titulo = str(entrada.get("titulo") or "").strip()
        if not titulo:
            continue

        sug = entrada.get("sugestao")
        if not isinstance(sug, dict):
            sug = sugerir_organizacao(titulo, db=banco, cfg=config_efetiva)

        ctx = normalizar_contexto(entrada.get("contexto") or sug.get("contexto") or "@qualquer")
        prazo = normalizar_prazo(entrada.get("prazo") if "prazo" in entrada else sug.get("prazo"))
        proj_id = entrada.get("projeto_id") if "projeto_id" in entrada else sug.get("projeto_id")
        energia = entrada.get("energia") or sug.get("energia") or "media"
        if energia not in ENERGIAS_PERMITIDAS:
            energia = "media"

        item = Item(
            id=str(uuid.uuid4()),
            titulo=titulo,
            nota=str(entrada.get("nota") or "").strip(),
            contexto=ctx,
            estado="inbox",
            projeto_id=proj_id,
            prazo=prazo,
            energia=energia,
            origem=origem_final,
            metadados={
                "captura_tipo": "foto_ocr",
                "lote_id": alvo or (lote.get("lote_id") if lote else ""),
                "sugestao_organizacao": sug,
            },
        )
        item_salvo = banco.salvar_item(item)

        if aplicar_organizacao:
            coluna_alvo = entrada.get("coluna") or entrada.get("coluna_sugerida") or sug.get("coluna_sugerida")
            res_org = aplicar_organizacao_item(
                item_salvo.id,
                aceitar_sugestao=True,
                contexto=ctx,
                prazo=prazo,
                projeto_id=proj_id,
                energia=energia,
                coluna=coluna_alvo,
                db=banco,
                cfg=config_efetiva,
            )
            salvos.append(res_org["item"])
        else:
            salvos.append(item_salvo.to_dict())

    return {
        "ok": True,
        "lote_id": alvo,
        "total_salvos": len(salvos),
        "itens_salvos": salvos,
        "mensagem": f"{len(salvos)} item(ns) adicionados ao inbox com sugestoes de organizacao.",
    }


def limpar_lotes_ocr_pendentes() -> None:
    """Limpa lotes pendentes em memoria (util para isolamento de testes)."""
    global _ULTIMO_LOTE_OCR_ID
    _LOTES_OCR_PENDENTES.clear()
    _ULTIMO_LOTE_OCR_ID = None
