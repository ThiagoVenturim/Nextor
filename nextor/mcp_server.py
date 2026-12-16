"""
Servidor MCP do Nextor.

Expoe as habilidades do Nextor como ferramentas MCP, para que o Claude (ou outro
assistente/agente compativel com MCP) se conecte e use: anotar, ler notas, agenda,
noticias e falar no Nest.

Rodar (stdio, para clientes como o Claude Desktop / claude code):
    .venv/Scripts/python.exe -m nextor.mcp_server

Exemplo de configuracao num cliente MCP (stdio):
    command: <caminho>/.venv/Scripts/python.exe
    args: ["-m", "nextor.mcp_server"]
    cwd: <pasta do projeto>

Quais ferramentas sao expostas depende da config do usuario (tela de Ajustes, Issue #47):
cada ferramenta pertence a uma skill, e so entra no servidor se a skill e a propria
ferramenta estiverem ligadas. O catalogo completo fica em FERRAMENTAS.
"""
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional

try:
    from mcp.server.mcpserver import MCPServer
except ImportError:
    class MCPServer:
        """Fallback leve quando a biblioteca mcp nao esta instalada no ambiente."""
        def __init__(self, name: str):
            self.name = name

        def tool(self, description: str = ""):
            def decorator(fn):
                return fn
            return decorator

        def run(self, *args, **kwargs):
            pass

from . import config

# Catalogo de todas as ferramentas MCP conhecidas: nome -> descricao, skill e funcao.
FERRAMENTAS: Dict[str, Dict[str, Any]] = {}


def ferramenta(description: str = "", skill: str = "geral") -> Callable[[Callable], Callable]:
    """Registra a funcao no catalogo sem expor ainda; construir_servidor decide o que expor."""
    def decorator(fn: Callable) -> Callable:
        FERRAMENTAS[fn.__name__] = {"descricao": description, "skill": skill, "funcao": fn}
        return fn
    return decorator


def listar_ferramentas() -> List[Dict[str, str]]:
    """Catalogo publico (sem as funcoes) para a tela de configuracao."""
    return [
        {"nome": nome, "descricao": meta["descricao"], "skill": meta["skill"]}
        for nome, meta in FERRAMENTAS.items()
    ]


def ferramentas_expostas(cfg: Optional[Dict[str, Any]] = None) -> List[str]:
    """Nomes das ferramentas que a config do usuario permite expor."""
    from .gtd.configuracao import carregar_config, ferramenta_mcp_ativa
    cfg = carregar_config() if cfg is None else cfg
    return [nome for nome, meta in FERRAMENTAS.items() if ferramenta_mcp_ativa(cfg, nome, meta["skill"])]


def construir_servidor(cfg: Optional[Dict[str, Any]] = None) -> MCPServer:
    """Cria o servidor MCP registrando apenas as ferramentas ligadas na config."""
    servidor = MCPServer("nextor")
    for nome in ferramentas_expostas(cfg):
        meta = FERRAMENTAS[nome]
        servidor.tool(description=meta["descricao"])(meta["funcao"])
    return servidor


@ferramenta(skill="notas", description="Salva uma anotacao do usuario e confirma falando no Nest.")
def anotar(texto: str) -> str:
    carimbo = datetime.now().strftime("%Y-%m-%d %H:%M")
    with config.ANOTACOES.open("a", encoding="utf-8") as f:
        f.write(f"- [{carimbo}] {texto}\n")
    try:
        from .voz import falar
        falar(f"Anotei: {texto}")
    except Exception:
        pass
    return f"Anotado em {carimbo}: {texto}"


@ferramenta(skill="notas", description="Devolve as ultimas anotacoes do usuario.")
def listar_notas() -> str:
    if not config.ANOTACOES.exists():
        return "Nenhuma nota ainda."
    return config.ANOTACOES.read_text(encoding="utf-8")


@ferramenta(skill="agenda", description="Compromissos da agenda. quando: 'hoje' ou 'proximos' (7 dias).")
def agenda(quando: str = "hoje") -> str:
    from .agenda import eventos_hoje, eventos_proximos, resumo_falado
    if quando.startswith("prox") or quando == "semana":
        return resumo_falado(eventos_proximos(7), prefixo_dia=True)
    return resumo_falado(eventos_hoje())


@ferramenta(skill="agenda", description="Agenda do dia detalhada com compromissos, reunioes, blocos livres e alertas de sobrecarga.")
def agenda_dia(quando: str = "hoje") -> str:
    from .agenda import eventos_dia, analisar_dia
    evs = eventos_dia()
    analise = analisar_dia(evs)

    partes = []
    if evs:
        partes.append(f"Compromissos de hoje ({len(evs)}):")
        for e in evs:
            hora = e["inicio"].strftime("%H:%M") if hasattr(e["inicio"], "strftime") else "Dia todo"
            tipo = " (Reuniao)" if e.get("eh_reuniao") else ""
            link = f" - Link: {e['link_video']}" if e.get("link_video") else ""
            partes.append(f"- {hora}: {e['titulo']}{tipo}{link}")
    else:
        partes.append("Nenhum compromisso marcado para hoje.")

    if analise.get("dia_cheio"):
        partes.append(f"\nAlerta de dia cheio: {analise.get('motivo_dia_cheio')}")

    blocos = analise.get("blocos_livres", [])
    if blocos:
        partes.append(f"\nEspacos livres ({analise.get('horas_livres', 0)}h total):")
        for b in blocos:
            partes.append(f"- {b['inicio_str']} as {b['fim_str']} ({b['duracao_minutos']} min)")

    sugestoes = analise.get("sugestoes_timeboxing", [])
    if sugestoes:
        partes.append("\nSugestoes de timeboxing:")
        for s in sugestoes:
            partes.append(f"- {s['inicio_str']} as {s['fim_str']}: {s['titulo']} ({s['contexto']})")

    return "\n".join(partes)


@ferramenta(skill="agenda", description="Informa a proxima reuniao agendada com horario e link de acesso.")
def proxima_reuniao() -> str:
    from .agenda import proxima_reuniao as _proxima_reuniao
    prox = _proxima_reuniao()
    if not prox:
        return "Nenhuma reuniao agendada para os proximos dias."

    ini = prox["inicio"]
    hora_str = ini.strftime("%H:%M") if hasattr(ini, "strftime") else str(ini)
    data_str = ini.strftime("%d/%m") if hasattr(ini, "strftime") else ""
    link = f" Link: {prox['link_video']}" if prox.get("link_video") else " (sem link de video)"
    return f"Proxima reuniao: '{prox['titulo']}' em {data_str} as {hora_str}.{link}"


@ferramenta(skill="agenda", description="Lista os blocos de tempo livres do dia com sugestoes de foco e descanso.")
def blocos_livres(quando: str = "hoje") -> str:
    from .agenda import eventos_dia, calcular_blocos_livres, sugerir_timeboxing
    evs = eventos_dia()
    blocos = calcular_blocos_livres(evs)
    if not blocos:
        return "Nenhum bloco livre disponivel no horario de expediente hoje."

    sugestoes = sugerir_timeboxing(blocos)
    linhas = ["Blocos livres de hoje:"]
    for b in blocos:
        linhas.append(f"- {b['inicio_str']} as {b['fim_str']} ({b['duracao_minutos']} minutos)")

    if sugestoes:
        linhas.append("\nSugestoes de foco:")
        for s in sugestoes:
            linhas.append(f"- {s['inicio_str']} as {s['fim_str']}: {s['titulo']} ({s['contexto']})")

    return "\n".join(linhas)


@ferramenta(skill="noticias", description="Resumo das noticias recentes de um assunto (padrao: o do .env).")
def noticias(assunto: str = "") -> str:
    from .noticias import resumir
    return resumir(assunto)


@ferramenta(skill="voz", description="Fala um texto em voz alta no Google Nest do usuario.")
def falar(texto: str) -> str:
    from .voz import falar as _falar
    _falar(texto)
    return "Falado no Nest."


@ferramenta(skill="gtd", description="Captura uma nova tarefa ou ideia para a caixa de entrada (Inbox) do GTD.")
def gtd_capturar(titulo: str, nota: str = "", contexto: str = "@qualquer") -> str:
    from .gtd import capturar
    item = capturar(titulo=titulo, nota=nota, contexto=contexto)
    return f"Capturado no GTD: {item.titulo} ({item.contexto})"


@ferramenta(skill="gtd", description="Consulta a agenda do dia completa do GTD (eventos, tarefas prioritarias e meta de leitura).")
def gtd_dia() -> str:
    from .gtd import agenda_do_dia
    res = agenda_do_dia()
    return res.get("resumo_falado", "Agenda do dia indisponivel.")


@ferramenta(skill="gtd", description="Sincroniza o GTD com Notion, GitHub (issues e PRs) e anotacoes do Nextor. fontes: lista separada por virgula ou vazio para todas.")
def gtd_sincronizar(fontes: str = "") -> str:
    from .gtd.integracoes import sincronizar_tudo
    lista = [f.strip().lower() for f in fontes.split(",") if f.strip()] or None
    res = sincronizar_tudo(fontes=lista)
    partes = []
    for fonte in ("notion", "github", "nextor"):
        r = res.get(fonte)
        if not isinstance(r, dict):
            continue
        if r.get("status") != "ok":
            partes.append(f"{fonte}: {r.get('status')}")
        elif fonte == "notion":
            partes.append(f"notion: {r.get('sincronizados', 0)} alteracoes")
        else:
            novas = r.get("novas_tarefas", r.get("novas", 0))
            mud = r.get("atualizadas_local", 0) + r.get("atualizadas_remoto", 0)
            partes.append(f"{fonte}: {novas} novas, {mud} atualizadas")
    return "Sincronizacao: " + ("; ".join(partes) if partes else "nenhuma fonte")


@ferramenta(skill="gtd", description="Processa um item do GTD mudando seu destino (proxima, aguardando, algum_dia, feito, lixo, projeto ou leitura).")
def gtd_processar(item_id: str, destino: str, contexto: str = "") -> str:
    from .gtd import processar
    resultado = processar(item_id=item_id, novo_estado=destino, novo_contexto=contexto or None)
    if resultado is None:
        return f"Item {item_id} descartado."
    return f"Item {item_id} movido para {resultado.estado}."


@ferramenta(skill="gtd", description="Registra paginas lidas e atualiza o progresso da meta diaria de leitura.")
def leitura_progresso(paginas: int, leitura_id: str = "") -> str:
    from .gtd import atualizar_progresso, listar_leituras
    id_alvo = leitura_id
    if not id_alvo:
        leituras_ativas = listar_leituras(estado="lendo")
        if not leituras_ativas:
            leituras_ativas = listar_leituras(estado="quero_ler")
        if not leituras_ativas:
            from .gtd.armazenamento import ArmazenamentoGTD
            banco = ArmazenamentoGTD()
            total = banco.registrar_progresso_leitura("geral", paginas)
            meta = getattr(config, "LEITURA_META_DIARIA", 20)
            status = "Meta batida!" if total >= meta else f"Faltam {max(0, meta - total)} paginas."
            return f"Registradas {paginas} paginas. Total hoje: {total}/{meta}. {status}"
        id_alvo = leituras_ativas[0].id

    res = atualizar_progresso(id_alvo, paginas)
    status_meta = "Meta batida!" if res["meta_atingida"] else f"Faltam {res['faltam_paginas']} paginas para a meta."
    return f"Registradas {paginas} paginas. Total hoje: {res['paginas_lidas_hoje']}/{res['meta_diaria']}. {status_meta}"


@ferramenta(skill="gtd", description="Lista a fila de leitura (livros e artigos). estado: quero_ler, lendo, lido ou vazio para todos.")
def leitura_listar(estado: str = "") -> str:
    from .gtd import listar_leituras
    leituras = listar_leituras(estado=estado.strip() or None)
    if not leituras:
        return "Fila de leitura vazia."
    linhas = []
    for leitura in leituras[:20]:
        paginas = f"{leitura.paginas_lidas}/{leitura.paginas_total or '?'} pag"
        linhas.append(f"[{leitura.id[:8]}] {leitura.titulo} ({leitura.tipo}, {leitura.estado}, {paginas})")
    return "\n".join(linhas)


@ferramenta(skill="gtd", description="Muda o estado de uma leitura para quero_ler, lendo ou lido.")
def leitura_estado(leitura_id: str, estado: str) -> str:
    from .gtd import definir_estado_leitura
    try:
        leitura = definir_estado_leitura(leitura_id, estado)
    except ValueError as e:
        return str(e)
    return f"'{leitura.titulo}' agora esta em {leitura.estado}."


@ferramenta(skill="gtd", description="Busca artigos cientificos (OpenAlex e arXiv) e coloca os novos na fila 'quero ler'.")
def leitura_importar_artigos(termo: str, fonte: str = "todos", limite: int = 5) -> str:
    from .gtd import importar_artigos
    importados = importar_artigos(termo=termo, fonte=fonte, limite=limite)
    if not importados:
        return "Nenhum artigo novo para a fila de leitura."
    titulos = "; ".join(leitura.titulo for leitura in importados)
    return f"{len(importados)} artigo(s) em quero ler: {titulos}"


@ferramenta(skill="gtd", description="Troca o metodo ativo de produtividade (gtd, para, eisenhower, kanban ou outro registrado).")
def gtd_trocar_metodo(metodo: str) -> str:
    from .gtd.configuracao import salvar_config
    from .gtd.metodos import REGISTRO_METODOS, metodo_existe, obter_metodo
    if not metodo_existe(metodo):
        return f"Metodo desconhecido: {metodo}. Disponiveis: {', '.join(REGISTRO_METODOS)}."
    m = obter_metodo(metodo)
    salvar_config({"metodo_ativo": m.slug})
    return f"Metodo alterado para {m.nome}. Seus itens continuam os mesmos."


@ferramenta(skill="gtd", description="Move uma tarefa (id ou inicio do id) para uma coluna do metodo ativo.")
def gtd_mover_item(item_id: str, coluna: str) -> str:
    from .gtd import buscar_item_por_prefixo
    from .gtd.metodos import ErroMovimento
    from .gtd.metodos.operacoes import mover_item
    alvo = buscar_item_por_prefixo(item_id, estados=["inbox", "proxima", "aguardando", "algum_dia", "feito"])
    if alvo is None:
        return f"Item nao encontrado: {item_id}."
    try:
        item, metodo = mover_item(alvo.id, coluna)
    except ErroMovimento as e:
        return f"Nao movido: {e}"
    return f"'{item.titulo}' agora esta em {metodo.classificar(item)} ({metodo.nome})."


@ferramenta(
    skill="gtd",
    description="Captura uma tarefa falada por voz (com inferencia automatica de contexto, prazo, projeto e metodo ativo).",
)
def gtd_capturar_voz(frase: str, aplicar_sugestao: bool = False) -> str:
    from .gtd import capturar_por_voz
    res = capturar_por_voz(texto=frase, aplicar_sugestao_automatica=aplicar_sugestao)
    return res["mensagem"]


@ferramenta(
    skill="gtd",
    description="Le uma lista de tarefas por OCR (foto ou texto extraido), separa os itens e gera lote aguardando confirmacao.",
)
def gtd_ocr_lista(caminho_imagem: str = "", texto_ocr: str = "") -> str:
    from .gtd import extrair_lista_de_foto
    res = extrair_lista_de_foto(
        caminho_imagem=caminho_imagem or None,
        texto_ocr=texto_ocr or None,
        origem="mcp_ocr",
    )
    return res.get("mensagem") or res.get("aviso") or "Nao foi possivel extrair itens."


@ferramenta(
    skill="gtd",
    description="Confirma e salva no inbox do GTD os itens extraidos da ultima foto de lista (OCR).",
)
def gtd_ocr_confirmar(lote_id: str = "", aplicar_organizacao: bool = False) -> str:
    from .gtd import confirmar_lote_ocr
    res = confirmar_lote_ocr(lote_id=lote_id or None, aplicar_organizacao=aplicar_organizacao)
    return res.get("mensagem", "Lista confirmada.")


@ferramenta(
    skill="gtd",
    description="Sugere e opcionalmente aplica organizacao automatica (contexto, prazo, projeto e coluna do metodo ativo) a um item do GTD.",
)
def gtd_organizar_item(
    item_id: str,
    aplicar: bool = True,
    contexto: str = "",
    prazo: str = "",
    projeto_id: str = "",
    coluna: str = "",
) -> str:
    from .gtd import aplicar_organizacao_item, buscar_item_por_prefixo, sugerir_organizacao
    alvo = buscar_item_por_prefixo(item_id, estados=["inbox", "proxima", "aguardando", "algum_dia", "feito"])
    if alvo is None:
        return f"Item nao encontrado: {item_id}."
    if not aplicar:
        sug = sugerir_organizacao(alvo)
        return f"Sugestao para '{alvo.titulo}' ({sug['metodo_nome']}): {sug['resumo']}."
    res = aplicar_organizacao_item(
        alvo.id,
        aceitar_sugestao=True,
        contexto=contexto or None,
        prazo=prazo or None,
        projeto_id=projeto_id or None,
        coluna=coluna or None,
    )
    it = res["item"]
    return f"Organizado: '{it['titulo']}' em {it['contexto']} (coluna {res['coluna']} de {res['metodo']})."


@ferramenta(skill="pomodoro", description="Inicia uma sessao Pomodoro de foco.")
def pomodoro_iniciar(minutos: int = 25, item_id: str = "") -> str:
    from .gtd.metodos import pomodoro
    res = pomodoro.iniciar(item_id=item_id or None, duracao_min=minutos)
    return f"Pomodoro iniciado: {res['tempo_formatado']} minutos de foco."


@ferramenta(skill="pomodoro", description="Interrompe a sessao Pomodoro ativa.")
def pomodoro_parar() -> str:
    from .gtd.metodos import pomodoro
    pomodoro.parar()
    return "Pomodoro interrompido."


@ferramenta(skill="pomodoro", description="Consulta o status atual do Pomodoro.")
def pomodoro_estado() -> str:
    from .gtd.metodos import pomodoro
    res = pomodoro.obter_estado()
    if not res["ativo"]:
        return "Nenhum Pomodoro ativo no momento."
    return f"Pomodoro em andamento ({res['modo']}): {res['tempo_formatado']} restantes."


@ferramenta(skill="notificacoes", description="Envia notificacao de teste pelos canais de notificacao.")
def notificacao_teste(canal: str = "", mensagem: str = "Teste de notificacao Nextor") -> str:
    from .notificacoes import notificar
    from .gtd.configuracao import carregar_config
    cfg = carregar_config()
    canais_especificos = [canal] if canal else None
    res = notificar(
        evento="lembrete",
        titulo="Teste Nextor",
        corpo=mensagem,
        canais_especificos=canais_especificos,
        config_usuario=cfg,
    )
    if res["silenciado"]:
        return "Notificacao silenciada pelo horario de silencio."
    if res["despachados"]:
        return f"Notificacao enviada com sucesso para: {', '.join(res['despachados'])}."
    return "Nenhum canal ativo ou configurado para envio."


@ferramenta(skill="coach", description="Consulta a acao de estudo do dia recomendada pelo Coach de Estudos.")
def coach_acao_do_dia(plano_id: str = "") -> str:
    from .coach import ArmazenamentoCoach, acao_do_dia, obter_ou_criar_plano_padrao
    banco = ArmazenamentoCoach()
    plano = banco.obter_plano(plano_id) if plano_id else obter_ou_criar_plano_padrao(banco)
    if not plano:
        return "Nenhum plano de estudos ativo encontrado."
    acao = acao_do_dia(plano, db=banco)
    if not acao:
        # Verifica se o dia esta saturado ou se tudo foi concluido
        res = banco.listar_acoes(plano.id, estado="pendente")
        if not res:
            return "Parabens! Todas as acoes da sua trilha de estudos estao concluidas."
        return "Sua agenda hoje possui compromissos prioritarios ou esta cheia. Recomendado descansar ou focar nas entregas."
    rec = banco.obter_recurso(acao.recurso_id)
    titulo_rec = rec.titulo if rec else "Estudo do dia"
    tipo = rec.tipo if rec else "aula"
    duracao = rec.duracao_min if rec else 15
    link = f" Link: {rec.url}" if (rec and rec.url) else ""
    return f"Acao de estudo de hoje: {titulo_rec} ({duracao} min, tipo: {tipo}).{link}"


@ferramenta(skill="coach", description="Conclui uma acao de estudo, ganha XP, avanca streak e atualiza o nivel no Coach.")
def coach_concluir(recurso_id: str = "", plano_id: str = "") -> str:
    from .coach import ArmazenamentoCoach, acao_do_dia, concluir, obter_ou_criar_plano_padrao
    banco = ArmazenamentoCoach()
    plano = banco.obter_plano(plano_id) if plano_id else obter_ou_criar_plano_padrao(banco)
    if not plano:
        return "Nenhum plano de estudos ativo encontrado."

    r_id = recurso_id
    if not r_id:
        acao_pend = acao_do_dia(plano, db=banco, verificar_dia_saturado=False)
        if not acao_pend:
            return "Nenhuma acao de estudo pendente para concluir hoje."
        r_id = acao_pend.recurso_id

    res = concluir(plano=plano.id, recurso=r_id, db=banco)
    rec = banco.obter_recurso(r_id)
    titulo = rec.titulo if rec else "Licao"
    msg = (
        f"Licao '{titulo}' concluida com sucesso! "
        f"+{res['xp_ganho']} XP. Total: {res['xp_total']} XP (Nivel {res['nivel']}). "
        f"Sequencia (streak): {res['streak']} dias."
    )
    if res.get("subiu_de_nivel"):
        msg += f" Parabens! Voce subiu para o nivel {res['nivel']}!"
    return msg


@ferramenta(skill="coach", description="Consulta o progresso geral, XP, nivel, streak e proximas licoes do plano de estudos.")
def coach_progresso(plano_id: str = "") -> str:
    from .coach import ArmazenamentoCoach, obter_ou_criar_plano_padrao, resumo
    banco = ArmazenamentoCoach()
    plano = banco.obter_plano(plano_id) if plano_id else obter_ou_criar_plano_padrao(banco)
    if not plano:
        return "Nenhum plano de estudos ativo encontrado."
    r = resumo(plano, db=banco)
    trilha_tit = r.get("trilha", {}).get("titulo", "Trilha") if r.get("trilha") else "Trilha"
    return (
        f"Trilha '{trilha_tit}': {r['concluidas']}/{r['total_acoes']} licoes feitas ({r['percentual']}%). "
        f"Nivel {r['nivel']} com {r['xp_total']} XP acumulados. "
        f"Sequencia de estudo: {r['streak']} dias consecutivos."
    )


@ferramenta(skill="coach", description="Cria uma nova trilha de estudos personalizada no Coach.")
def coach_criar_trilha(
    titulo: str,
    habilidade: str,
    nivel: str = "iniciante",
    descricao: str = "",
    recursos_json: str = "[]",
) -> str:
    import json
    from .coach import criar_trilha
    recs = []
    if recursos_json:
        try:
            recs = json.loads(recursos_json)
        except Exception:
            recs = []
    t = criar_trilha(
        id_trilha="",
        titulo=titulo,
        habilidade=habilidade,
        nivel=nivel,
        descricao=descricao,
        recursos=recs,
    )
    return f"Trilha '{t.titulo}' criada com sucesso (ID: {t.id}) com {len(t.recursos)} recursos."


@ferramenta(skill="nexread", description="Traduz ao vivo um artigo ou pagina aberta pelo usuario no NexRead mantendo os blocos de layout.")
def nexread_traduzir_pagina(
    conteudo_ou_html: str,
    idioma_destino: str = "pt-BR",
    titulo: str = "",
    url: str = "",
    modo_layout: str = "bilingue",
) -> str:
    from .nexread import traduzir_pagina_ao_vivo
    artigo = traduzir_pagina_ao_vivo(
        conteudo_html=conteudo_ou_html,
        url=url,
        titulo=titulo,
        idioma_destino=idioma_destino,
        modo_layout=modo_layout,
        aberta_pelo_usuario=True,
    )
    resumo_blocos = " ".join(b.texto_traduzido for b in artigo.blocos[:2])
    return (
        f"Artigo traduzido no NexRead (ID: {artigo.id}): '{artigo.titulo_traduzido}' "
        f"({len(artigo.blocos)} blocos). Trecho inicial: {resumo_blocos}"
    )


@ferramenta(skill="nexread", description="Marca e anota um trecho de um artigo aberto no NexRead.")
def nexread_marcar_trecho(
    artigo_id: str,
    trecho: str,
    nota: str = "",
    cor: str = "amarelo",
) -> str:
    from .nexread import marcar_trecho
    m = marcar_trecho(artigo_id=artigo_id, trecho=trecho, nota=nota, cor=cor)
    detalhe_nota = f" com nota '{m.nota}'" if m.nota else ""
    return f"Trecho marcado em {m.cor} no artigo {artigo_id} (ID: {m.id}){detalhe_nota}: \"{m.trecho_original}\""


@ferramenta(skill="nexread", description="Registra uma nota de voz ou gravacao de estudo vinculada a um artigo no NexRead.")
def nexread_gravar_nota(
    artigo_id: str,
    transcricao: str,
    titulo: str = "Nota de voz do estudo",
    duracao_seg: int = 0,
) -> str:
    from .nexread import gravar_nota_leitura
    g = gravar_nota_leitura(
        artigo_id=artigo_id,
        transcricao=transcricao,
        titulo=titulo,
        duracao_seg=duracao_seg,
    )
    return f"Gravacao '{g.titulo}' salva no artigo {artigo_id} (ID: {g.id}): {g.transcricao}"


@ferramenta(skill="nexread", description="Salva o artigo traduzido, marcacoes e gravacoes do NexRead na biblioteca do modo estudante.")
def nexread_salvar_estudos(artigo_id: str, disciplina: str) -> str:
    from .nexread import salvar_na_biblioteca_estudos
    res = salvar_na_biblioteca_estudos(artigo_id=artigo_id, disciplina_nome=disciplina)
    return res.get("aviso") or f"Artigo salvo na disciplina {disciplina}."


@ferramenta(skill="nexread", description="Conversa com a IA sobre o tema do artigo no NexRead (perguntar, resumir, discutir) citando as fontes do texto.")
def nexread_conversar(
    artigo_id: str,
    pergunta: str = "",
    acao: str = "perguntar",
    buscar_fontes_cientificas: bool = False,
) -> str:
    from .nexread import conversar_sobre_artigo
    res = conversar_sobre_artigo(
        artigo_id=artigo_id,
        pergunta=pergunta,
        acao=acao,
        buscar_fontes_cientificas=buscar_fontes_cientificas,
    )
    fontes_str = "; ".join(res.get("fontes") or [])
    return f"{res.get('resposta', '')} (Fontes: {fontes_str})"


@ferramenta(skill="nexvoice",
    description=(
        "Inicia uma sessao do NexVoice (tradutor de audio ao vivo para videos/aulas no modo 'ouvir' "
        "ou reunioes bidirecionais no modo 'reuniao'). Exige consentimento confirmado para reunioes e aulas."
    )
)
def nexvoice_iniciar_sessao(
    titulo: str = "Sessao NexVoice",
    modo: str = "ouvir",
    fonte: str = "video",
    idioma_meu: str = "pt-BR",
    idioma_outro: str = "en-US",
    consentimento_confirmado: bool = False,
    consentimento_participantes: str = "",
    disciplina: str = "",
) -> str:
    from .nexvoice import iniciar_sessao_nexvoice
    sessao = iniciar_sessao_nexvoice(
        titulo=titulo,
        modo=modo,
        fonte=fonte,
        idioma_meu=idioma_meu,
        idioma_outro=idioma_outro,
        consentimento_confirmado=consentimento_confirmado,
        consentimento_participantes=consentimento_participantes,
        disciplina=disciplina,
    )
    aviso_str = f" {sessao.aviso_consentimento}" if sessao.aviso_consentimento else ""
    return (
        f"Sessao NexVoice iniciada (ID: {sessao.id}): '{sessao.titulo}' "
        f"[modo={sessao.modo}, {sessao.idioma_outro} <-> {sessao.idioma_meu}].{aviso_str}"
    )


@ferramenta(skill="nexvoice",
    description=(
        "Processa e traduz ao vivo um trecho de fala no NexVoice (STT local -> traducao -> TTS Piper). "
        "Use direcao='entrada' quando o video/outra pessoa fala e direcao='saida' quando voce fala na reuniao."
    )
)
def nexvoice_traduzir_trecho(
    sessao_id: str,
    texto_fala: str = "",
    direcao: str = "entrada",
    locutor: str = "",
    caminho_wav: str = "",
) -> str:
    from .nexvoice import processar_trecho_ao_vivo
    trecho = processar_trecho_ao_vivo(
        sessao_id=sessao_id,
        texto_fala=texto_fala,
        caminho_wav=caminho_wav or None,
        direcao=direcao,
        locutor=locutor,
    )
    return f"{trecho.legenda_formatada} (Original: {trecho.texto_original} | fala_id={trecho.fala_id})"


@ferramenta(skill="nexvoice", description="Exporta as legendas sincronizadas (.srt) de uma sessao do NexVoice.")
def nexvoice_exportar_legendas(sessao_id: str, bilingue: bool = True) -> str:
    from .nexvoice import exportar_legendas_srt
    return exportar_legendas_srt(sessao_id=sessao_id, bilingue=bilingue)


@ferramenta(skill="nexvoice", description="Salva a transcricao bilingue e as legendas de uma sessao do NexVoice na biblioteca do modo estudante.")
def nexvoice_salvar_estudos(sessao_id: str, disciplina: str) -> str:
    from .nexvoice import salvar_sessao_nos_estudos
    res = salvar_sessao_nos_estudos(sessao_id=sessao_id, disciplina_nome=disciplina)
    return res.get("aviso") or f"Sessao salva na disciplina {disciplina}."


@ferramenta(skill="nexvoice", description="Encerra uma sessao do NexVoice, gerando ata bilingue de reuniao e opcionalmente salvando nos estudos.")
def nexvoice_encerrar_sessao(
    sessao_id: str,
    salvar_estudos: bool = False,
    disciplina: str = "",
    gerar_ata: bool = False,
) -> str:
    from .nexvoice import encerrar_sessao_nexvoice
    res = encerrar_sessao_nexvoice(
        sessao_id=sessao_id,
        salvar_estudos=salvar_estudos,
        disciplina_nome=disciplina,
        gerar_ata=gerar_ata,
    )
    sessao_dict = res.get("sessao") or {}
    total_tr = len(sessao_dict.get("trechos") or [])
    resumo_ata = ""
    if res.get("ata_reuniao"):
        resumo_ata = f" Resumo da ata: {res['ata_reuniao'].get('resumo', '')}"
    return f"Sessao NexVoice '{sessao_dict.get('titulo', sessao_id)}' encerrada ({total_tr} trechos).{resumo_ata}"


@ferramenta(
    skill="nexlink",
    description="Retorna o manifesto NexLink do Nextor com o catalogo de acoes expostas e seus escopos.",
)
def nexlink_manifesto() -> str:
    import json
    from .nexlink import build_nextor_server
    servidor = build_nextor_server()
    return json.dumps(servidor.manifest().model_dump(mode="json"), ensure_ascii=False, indent=2)


@ferramenta(
    skill="nexlink",
    description=(
        "Executa um envelope NexLink (nexlink/1) no servidor local do Nextor ou envia um pedido "
        "a outro projeto do portfolio (nexhub, nexcoder, nexdash, nexsupport)."
    ),
)
def nexlink_enviar(
    destino: str,
    acao: str,
    parametros_json: str = "{}",
    contexto_json: str = "{}",
    tipo: str = "request",
    correlation_id: str = "",
    url_destino: str = "",
) -> str:
    import json
    from .nexlink import HttpTransport, NexLinkClient, build_nextor_server

    try:
        params = json.loads(parametros_json) if parametros_json.strip() else {}
    except Exception:
        return "Erro: parametros_json nao e um JSON valido."
    try:
        ctx = json.loads(contexto_json) if contexto_json.strip() else {}
    except Exception:
        return "Erro: contexto_json nao e um JSON valido."

    alvo = destino.strip().lower()
    if alvo == "nextor" and not url_destino.strip():
        servidor = build_nextor_server()
        acoes = servidor.actions
        item = acoes.get(acao.strip())
        if item is None:
            return f"Erro: acao '{acao}' desconhecida no Nextor."
        try:
            from .nexlink import Envelope
            env = Envelope(
                sender="nextor",
                target="nextor",
                action=acao.strip(),
                params=params,
                context=ctx,
                kind="notice" if tipo == "notice" else "request",
                correlation_id=correlation_id.strip() or None,
            )
            validados = item.params.model_validate(env.params)
            res = item.handler(validados, env)
            resposta = env.reply_ok("nextor", None if env.kind == "notice" else res)
            return json.dumps(resposta.model_dump(mode="json"), ensure_ascii=False)
        except Exception as exc:
            return f"Erro ao executar acao NexLink local ({type(exc).__name__})."

    mapa_urls = {
        "nexhub": getattr(config, "NEXHUB_URL", "http://127.0.0.1:8100"),
        "nexcoder": getattr(config, "NEXCODER_URL", "http://127.0.0.1:8200"),
        "nexdash": getattr(config, "NEXDASH_URL", "http://127.0.0.1:8000"),
        "nexsupport": getattr(config, "NEXSUPPORT_URL", "http://127.0.0.1:8300"),
    }
    base_url = url_destino.strip() or mapa_urls.get(alvo, "")
    if not base_url:
        return f"Erro: informe url_destino para o projeto '{alvo}'."

    try:
        cliente = NexLinkClient("nextor", HttpTransport(base_url))
        if tipo == "notice":
            resp = cliente.notify(
                alvo,
                acao.strip(),
                params,
                context=ctx,
                correlation_id=correlation_id.strip() or None,
            )
        else:
            resp = cliente.request(
                alvo,
                acao.strip(),
                params,
                context=ctx,
                correlation_id=correlation_id.strip() or None,
            )
        return json.dumps(resp.model_dump(mode="json"), ensure_ascii=False)
    except Exception as exc:
        return f"Erro ao chamar '{alvo}' via NexLink: {exc}"


@ferramenta(
    skill="carreira",
    description=(
        "Cadastra e versiona localmente o curriculo (CV) do usuario. "
        "Dados pessoais ficam apenas no banco/arquivo local (~/.nextor), nunca no git ou em logs."
    ),
)
def carreira_cadastrar_curriculo(
    titulo_profissional: str,
    resumo: str = "",
    habilidades: str = "",
    area: str = "",
    senioridade: str = "pleno",
    localizacao: str = "",
    experiencias_json: str = "[]",
    formacoes_json: str = "[]",
    idiomas: str = "",
    certificacoes: str = "",
    links: str = "",
    nome_completo: str = "",
    contato_local: str = "",
    rotulo_versao: str = "base",
) -> str:
    import json
    from .carreira import cadastrar_curriculo

    try:
        exps = json.loads(experiencias_json) if experiencias_json.strip() else []
    except Exception:
        exps = []
    try:
        forms = json.loads(formacoes_json) if formacoes_json.strip() else []
    except Exception:
        forms = []

    cv = cadastrar_curriculo(
        titulo_profissional=titulo_profissional,
        resumo=resumo,
        habilidades=habilidades,
        experiencias=exps if isinstance(exps, list) else [],
        formacoes=forms if isinstance(forms, list) else [],
        idiomas=idiomas,
        certificacoes=certificacoes,
        links=links,
        area=area,
        senioridade=senioridade,
        localizacao=localizacao,
        nome_completo=nome_completo,
        contato_local=contato_local,
        rotulo_versao=rotulo_versao,
    )
    return (
        f"Curriculo salvo localmente (ID: {cv.id}, versao v{cv.versao_numero} '{cv.rotulo_versao}'): "
        f"{cv.titulo_profissional} com {len(cv.habilidades)} habilidade(s) e {len(cv.experiencias)} experiencia(s)."
    )


@ferramenta(
    skill="carreira",
    description=(
        "Analisa o curriculo e sugere melhorias de clareza, verbos de acao, resultados com numeros "
        "e aderencia ATS (opcionalmente comparando com uma vaga especifica), sem expor dados pessoais."
    ),
)
def carreira_sugerir_melhorias(curriculo_id: str = "", vaga_id: str = "", usar_ia: bool = False) -> str:
    from .carreira import sugerir_melhorias_curriculo

    try:
        sug = sugerir_melhorias_curriculo(
            curriculo=curriculo_id or None,
            vaga=vaga_id or None,
            usar_ia=usar_ia,
        )
    except ValueError as e:
        return str(e)

    partes = [
        f"Pontuacao ATS: {sug.pontuacao_ats}/100 (CV: {sug.curriculo_id}).",
        f"Verbos de acao: {sug.verbos_acao_sugeridos[0]}",
        f"Metricas com numeros: {sug.sugestoes_resultados_numericos[0]}",
    ]
    if sug.sugestoes_clareza:
        partes.append(f"Clareza: {sug.sugestoes_clareza[0]}")
    if sug.palavras_chave_faltantes:
        partes.append("Palavras-chave faltantes: " + ", ".join(sug.palavras_chave_faltantes[:6]) + ".")
    return "\n".join(partes)


@ferramenta(
    skill="carreira",
    description="Gera e salva uma nova versao ATS-friendly do curriculo adaptada para uma vaga especifica.",
)
def carreira_gerar_versao_vaga(vaga_id: str, curriculo_id: str = "") -> str:
    from .carreira import gerar_versao_curriculo_para_vaga

    try:
        cv = gerar_versao_curriculo_para_vaga(vaga=vaga_id, curriculo_base=curriculo_id or None)
    except ValueError as e:
        return str(e)
    return (
        f"Versao adaptada gerada (ID: {cv.id}, v{cv.versao_numero} '{cv.rotulo_versao}') "
        f"para {cv.vaga_alvo_titulo}. Habilidades priorizadas: {', '.join(cv.habilidades[:6])}."
    )


@ferramenta(
    skill="carreira",
    description=(
        "Importa e salva localmente uma vaga de emprego (LinkedIn, Gupy, InfoJobs, Indeed, Catho, Greenhouse, Lever), "
        "extraindo requisitos reais automaticamente."
    ),
)
def carreira_importar_vaga(
    titulo: str,
    empresa: str,
    plataforma: str = "outra",
    area: str = "",
    senioridade: str = "",
    localizacao: str = "Remoto",
    descricao: str = "",
    requisitos: str = "",
    diferenciais: str = "",
    url: str = "",
    permite_candidatura_api: bool = False,
) -> str:
    from .carreira import importar_vaga

    vaga = importar_vaga(
        titulo=titulo,
        empresa=empresa,
        plataforma=plataforma,
        area=area,
        senioridade=senioridade,
        localizacao=localizacao,
        descricao=descricao,
        requisitos=requisitos,
        diferenciais=diferenciais,
        url=url,
        permite_candidatura_api=permite_candidatura_api,
    )
    reqs_txt = ", ".join(vaga.requisitos[:6]) if vaga.requisitos else "nenhum extraido"
    return (
        f"Vaga salva (ID: {vaga.id}): '{vaga.titulo}' na {vaga.empresa} [{vaga.plataforma}]. "
        f"Requisitos: {reqs_txt}."
    )


@ferramenta(
    skill="carreira",
    description=(
        "Busca vagas de emprego por area, senioridade e local em fontes publicas/oficiais configuradas "
        "e vagas salvas localmente, ordenando pela aderencia ao curriculo."
    ),
)
def carreira_buscar_vagas(
    area: str = "",
    senioridade: str = "",
    localizacao: str = "",
    plataforma: str = "",
    limite: int = 10,
) -> str:
    from .carreira import buscar_vagas

    res = buscar_vagas(
        area=area,
        senioridade=senioridade,
        localizacao=localizacao,
        plataformas=plataforma or None,
        limite=limite,
    )
    vagas = res.get("vagas") or []
    linhas = []
    if not vagas:
        linhas.append("Nenhuma vaga encontrada para os filtros informados.")
    else:
        linhas.append(f"{len(vagas)} vaga(s) encontrada(s):")
        for v in vagas:
            pct = v["aderencia"]["aderencia_percentual"]
            faltam = v["aderencia"]["requisitos_faltantes"]
            lacuna_str = f" | Faltam: {', '.join(faltam[:3])}" if faltam else ""
            linhas.append(
                f"- [{v['id']}] {v['titulo']} - {v['empresa']} ({v['plataforma']}, {v['localizacao']}) "
                f"| Aderencia: {pct}%{lacuna_str}"
            )
    for aviso in res.get("avisos_plataformas") or []:
        linhas.append(f"Aviso: {aviso}")
    return "\n".join(linhas)


@ferramenta(
    skill="carreira",
    description=(
        "Prepara uma candidatura para uma vaga que permita API/fluxo oficial SEM enviar nada. "
        "Gera um codigo_confirmacao exclusivo e aguarda confirmacao humana explicita."
    ),
)
def carreira_preparar_candidatura(
    vaga_id: str,
    curriculo_id: str = "",
    carta_apresentacao: str = "",
    gerar_versao_adaptada: bool = True,
) -> str:
    from .carreira import ErroConfirmacaoCandidatura, preparar_candidatura

    try:
        res = preparar_candidatura(
            vaga=vaga_id,
            curriculo=curriculo_id or None,
            carta_apresentacao=carta_apresentacao,
            gerar_versao_adaptada=gerar_versao_adaptada,
        )
    except (ErroConfirmacaoCandidatura, ValueError) as e:
        return f"Nao foi possivel preparar a candidatura: {e}"
    return res["mensagem"]


@ferramenta(
    skill="carreira",
    description=(
        "Confirma e registra/envia uma candidatura preparada. Exige confirmar=True e o codigo_confirmacao "
        "exato fornecido na preparacao; cria tarefa de acompanhamento no painel GTD."
    ),
)
def carreira_confirmar_candidatura(
    candidatura_id: str,
    codigo_confirmacao: str,
    confirmar: bool = True,
    notificar_canais: bool = False,
) -> str:
    from .carreira import ErroConfirmacaoCandidatura, confirmar_candidatura

    try:
        res = confirmar_candidatura(
            candidatura_id=candidatura_id,
            codigo_confirmacao=codigo_confirmacao,
            confirmado=confirmar,
            notificar_canais=notificar_canais,
        )
    except (ErroConfirmacaoCandidatura, ValueError) as e:
        return f"Candidatura nao enviada: {e}"
    return res["mensagem"]


@ferramenta(
    skill="carreira",
    description="Lista as candidaturas registradas (pendentes de confirmacao, enviadas, em entrevista, etc.).",
)
def carreira_listar_candidaturas(estado: str = "") -> str:
    from .carreira import ArmazenamentoCarreira

    banco = ArmazenamentoCarreira()
    lista = banco.listar_candidaturas(estado=estado or None)
    if not lista:
        return "Nenhuma candidatura registrada."
    linhas = [f"Candidaturas ({len(lista)}):"]
    for c in lista[:20]:
        proto = f" | protocolo={c.protocolo_envio}" if c.protocolo_envio else ""
        linhas.append(f"- [{c.id}] {c.vaga_titulo} ({c.empresa}) -> {c.estado}{proto}")
    return "\n".join(linhas)


@ferramenta(
    skill="carreira",
    description=(
        "Identifica lacunas de habilidade entre o curriculo e as vagas de interesse e cria uma trilha "
        "personalizada no Coach de Estudos com tarefas no painel GTD."
    ),
)
def carreira_trilha_melhoria(
    vagas_ids: str = "",
    dias_semana: int = 5,
    minutos_dia: int = 30,
) -> str:
    from .carreira import criar_trilha_melhoria_carreira

    res = criar_trilha_melhoria_carreira(
        vagas=vagas_ids or None,
        ritmo={"dias_semana": dias_semana, "minutos_dia": minutos_dia},
    )
    return res["mensagem"]


def main():
    construir_servidor().run(transport="stdio")


if __name__ == "__main__":
    main()
