"""Gestao de curriculo (CV): cadastro local, versionamento, geracao de versao por vaga
e sugestoes de melhoria (clareza, verbos de acao, resultados com numeros e formato ATS-friendly).

Nenhum dado pessoal e gravado em repositorio ou logs.
"""
import json
import logging
from pathlib import Path
import re
from typing import Any, Callable, Dict, List, Optional, Union

from .. import config
from .armazenamento import ArmazenamentoCarreira
from .modelos import (
    CurriculoVersao,
    ExperienciaProfissional,
    FormacaoAcademica,
    SugestaoMelhoriaCV,
    VagaEmprego,
    normalizar_lista_textos,
    sanitizar_texto_pessoal,
)

log = logging.getLogger("nextor.carreira.curriculo")

VERBOS_ACAO_RECOMENDADOS = (
    "implementou",
    "desenvolveu",
    "automatizou",
    "liderou",
    "reduziu",
    "aumentou",
    "otimizou",
    "arquitetou",
    "estruturou",
    "entregou",
    "projetou",
    "coordenou",
    "migrou",
    "integrou",
)

EXPRESSOES_FRACAS = {
    "ajudei": "Substitua 'ajudei' por verbos de impacto direto (ex.: 'implementei', 'colaborei na entrega de', 'desenvolvi').",
    "participei": "Substitua 'participei' pela sua acao concreta (ex.: 'projetei', 'executei', 'liderei a frente de').",
    "responsavel por": "Em vez de 'responsavel por', inicie com um verbo de acao no passado (ex.: 'gerenciei', 'mantive', 'estruturei').",
    "fiz ": "Troque 'fiz' por um verbo especifico (ex.: 'construi', 'automatizei', 'entreguei').",
    "trabalhei com": "Substitua 'trabalhei com' por como voce aplicou a tecnologia e qual resultado gerou.",
}

_RE_METRICAS = re.compile(r"(\d+\s*%|\bR\$\s*\d+|\b\d+\s*(?:x|vezes|horas|dias|minutos|ms|segundos|usuarios|clientes|projetos|testes|endpoints|servicos)\b)", re.IGNORECASE)


def _obter_db(db: Optional[ArmazenamentoCarreira]) -> ArmazenamentoCarreira:
    return db if db is not None else ArmazenamentoCarreira()


def _caminho_cv_local(caminho: Optional[Union[str, Path]] = None) -> Path:
    if caminho:
        return Path(caminho).resolve()
    if hasattr(config, "CARREIRA_CV_ARQUIVO") and config.CARREIRA_CV_ARQUIVO:
        return Path(config.CARREIRA_CV_ARQUIVO).resolve()
    return (Path.home() / ".nextor" / "curriculo.json").resolve()


def _salvar_espelho_json_local(cv: CurriculoVersao, caminho: Optional[Union[str, Path]] = None) -> Path:
    """Mantem copia local do CV em ~/.nextor/curriculo.json (fora do repositorio)."""
    arq = _caminho_cv_local(caminho)
    arq.parent.mkdir(parents=True, exist_ok=True)
    arq.write_text(json.dumps(cv.to_dict(incluir_dados_pessoais=True), indent=2, ensure_ascii=False), encoding="utf-8")
    return arq


def cadastrar_curriculo(
    titulo_profissional: str,
    resumo: str = "",
    habilidades: Any = None,
    experiencias: Optional[List[Union[Dict[str, Any], ExperienciaProfissional]]] = None,
    formacoes: Optional[List[Union[Dict[str, Any], FormacaoAcademica]]] = None,
    idiomas: Any = None,
    certificacoes: Any = None,
    links: Any = None,
    area: str = "",
    senioridade: str = "pleno",
    localizacao: str = "",
    nome_completo: str = "",
    contato_local: str = "",
    rotulo_versao: str = "base",
    vaga_alvo_id: Optional[str] = None,
    vaga_alvo_titulo: str = "",
    palavras_chave_ats: Any = None,
    db: Optional[ArmazenamentoCarreira] = None,
    arquivo_cv_local: Optional[Union[str, Path]] = None,
) -> CurriculoVersao:
    """Cadastra e versiona o curriculo localmente no banco e no arquivo JSON do usuario."""
    banco = _obter_db(db)
    prox_versao = banco.proximo_numero_versao()

    cv = CurriculoVersao(
        titulo_profissional=titulo_profissional,
        resumo=resumo,
        nome_completo=nome_completo,
        contato_local=contato_local,
        localizacao=localizacao,
        area=area,
        senioridade=senioridade,
        habilidades=normalizar_lista_textos(habilidades),
        experiencias=experiencias or [],
        formacoes=formacoes or [],
        idiomas=normalizar_lista_textos(idiomas),
        certificacoes=normalizar_lista_textos(certificacoes),
        links=normalizar_lista_textos(links),
        versao_numero=prox_versao,
        rotulo_versao=rotulo_versao or f"v{prox_versao}",
        vaga_alvo_id=vaga_alvo_id,
        vaga_alvo_titulo=vaga_alvo_titulo,
        palavras_chave_ats=normalizar_lista_textos(palavras_chave_ats),
    )
    salvo = banco.salvar_curriculo(cv)
    try:
        _salvar_espelho_json_local(salvo, arquivo_cv_local)
    except Exception as e:
        log.warning("Falha ao atualizar espelho local do CV (%s)", type(e).__name__)
    return salvo


def obter_curriculo_atual(
    apenas_base: bool = False,
    db: Optional[ArmazenamentoCarreira] = None,
    arquivo_cv_local: Optional[Union[str, Path]] = None,
) -> Optional[CurriculoVersao]:
    """Retorna a versao mais recente do curriculo cadastrada localmente."""
    banco = _obter_db(db)
    cv = banco.obter_curriculo_atual(apenas_base=apenas_base)
    if cv is not None:
        return cv
    arq = _caminho_cv_local(arquivo_cv_local)
    if arq.is_file():
        try:
            dados = json.loads(arq.read_text(encoding="utf-8"))
            if isinstance(dados, dict):
                cv_lido = CurriculoVersao.from_dict(dados)
                return banco.salvar_curriculo(cv_lido)
        except Exception:
            return None

    # Fallback opcional do .env local (sem gravar nada no repositorio)
    tit_env = getattr(config, "CARREIRA_CV_TITULO", "")
    habs_env = getattr(config, "CARREIRA_CV_HABILIDADES", "")
    if tit_env or habs_env:
        cv_env = CurriculoVersao(
            titulo_profissional=tit_env or "Curriculo Profissional",
            area=getattr(config, "CARREIRA_CV_AREA", ""),
            senioridade=getattr(config, "CARREIRA_CV_SENIORIDADE", "pleno") or "pleno",
            habilidades=normalizar_lista_textos(habs_env),
            rotulo_versao="env_local",
        )
        return banco.salvar_curriculo(cv_env)
    return None


def listar_versoes_curriculo(
    vaga_alvo_id: Optional[str] = None,
    limite: int = 50,
    db: Optional[ArmazenamentoCarreira] = None,
) -> List[CurriculoVersao]:
    """Lista o historico de versoes do curriculo."""
    banco = _obter_db(db)
    return banco.listar_curriculos(vaga_alvo_id=vaga_alvo_id, limite=limite)


def sugerir_melhorias_curriculo(
    curriculo: Optional[Union[CurriculoVersao, str]] = None,
    vaga: Optional[Union[VagaEmprego, str]] = None,
    usar_ia: bool = True,
    fn_ia: Optional[Callable[[str, str], str]] = None,
    db: Optional[ArmazenamentoCarreira] = None,
) -> SugestaoMelhoriaCV:
    """Analisa o curriculo e devolve sugestoes de clareza, verbos de acao, metricas com numeros e ATS.

    Os dados pessoais (nome, telefone, e-mail) nunca sao enviados ao modelo de IA nem para logs.
    """
    banco = _obter_db(db)
    if isinstance(curriculo, str) and curriculo.strip():
        cv = banco.obter_curriculo(curriculo.strip())
    elif isinstance(curriculo, CurriculoVersao):
        cv = curriculo
    else:
        cv = banco.obter_curriculo_atual()

    if cv is None:
        raise ValueError("Nenhum curriculo cadastrado para analisar.")

    vaga_obj: Optional[VagaEmprego] = None
    if isinstance(vaga, VagaEmprego):
        vaga_obj = vaga
    elif isinstance(vaga, str) and vaga.strip():
        vaga_obj = banco.obter_vaga(vaga.strip())
    elif cv.vaga_alvo_id:
        vaga_obj = banco.obter_vaga(cv.vaga_alvo_id)

    verbos_sugeridos: List[str] = []
    sugestoes_numeros: List[str] = []
    sugestoes_clareza: List[str] = []
    alertas_ats: List[str] = []
    palavras_faltantes: List[str] = []

    pontuacao = 100

    # 1. Avaliacao do resumo
    if not cv.resumo or len(cv.resumo.split()) < 12:
        pontuacao -= 15
        sugestoes_clareza.append(
            "Adicione um resumo profissional objetivo (2 a 4 frases) destacando especialidade, tempo de experiencia e principais tecnologias."
        )

    # 2. Avaliacao das habilidades e requisitos da vaga (ATS)
    if len(cv.habilidades) < 4:
        pontuacao -= 15
        alertas_ats.append(
            "Liste pelo menos 5 habilidades tecnicas explicitas e padronizadas para facilitar a leitura por sistemas ATS."
        )

    habs_lower = {h.lower() for h in cv.habilidades}
    texto_cv_lower = " ".join([
        cv.titulo_profissional,
        cv.resumo,
        " ".join(cv.habilidades),
        " ".join(f"{e.cargo} {e.descricao} {' '.join(e.conquistas)} {' '.join(e.tecnologias)}" for e in cv.experiencias),
    ]).lower()

    if vaga_obj:
        todos_reqs = list(dict.fromkeys(vaga_obj.requisitos + vaga_obj.diferenciais))
        for req in todos_reqs:
            req_limpo = req.strip()
            if req_limpo and req_limpo.lower() not in habs_lower and req_limpo.lower() not in texto_cv_lower:
                palavras_faltantes.append(req_limpo)
        if palavras_faltantes:
            desconto = min(25, len(palavras_faltantes) * 5)
            pontuacao -= desconto
            alertas_ats.append(
                f"Palavras-chave da vaga '{vaga_obj.titulo}' ausentes no CV: {', '.join(palavras_faltantes[:6])}."
            )

    # 3. Avaliacao de verbos de acao e resultados quantificados com numeros
    if not cv.experiencias:
        pontuacao -= 20
        alertas_ats.append("Inclua ao menos uma experiencia profissional ou projeto pratico estruturado com cargo, periodo e entregas.")
    else:
        tem_alguma_metrica = False
        for exp in cv.experiencias:
            bloco_exp = f"{exp.descricao} {' '.join(exp.conquistas)}".strip()
            bloco_lower = bloco_exp.lower()

            for termo_fraco, dica in EXPRESSOES_FRACAS.items():
                if termo_fraco in bloco_lower and dica not in verbos_sugeridos:
                    verbos_sugeridos.append(dica)

            if _RE_METRICAS.search(bloco_exp):
                tem_alguma_metrica = True
            else:
                sugestoes_numeros.append(
                    f"Na experiencia '{exp.cargo}' ({exp.empresa or 'projeto'}), quantifique o impacto com numeros "
                    "(ex.: reduziu tempo de resposta em 35%, automatizou 12 rotinas, aumentou cobertura de testes para 90%)."
                )

            if len(bloco_exp.split()) < 8:
                sugestoes_clareza.append(
                    f"Detalhe melhor as entregas em '{exp.cargo}' usando a estrutura: Verbo de Acao + Contexto Tecnico + Resultado Medido."
                )

        if not tem_alguma_metrica:
            pontuacao -= 15
        if verbos_sugeridos:
            pontuacao -= min(15, len(verbos_sugeridos) * 5)

    if not verbos_sugeridos:
        verbos_sugeridos.append(
            "Use verbos de acao fortes no inicio de cada topico: " + ", ".join(VERBOS_ACAO_RECOMENDADOS[:8]) + "."
        )

    if not sugestoes_numeros:
        sugestoes_numeros.append(
            "Mantenha metricas concretas (percentuais, tempo economizado, volume processado, SLA) em todas as conquistas."
        )

    if not alertas_ats:
        alertas_ats.append(
            "Estrutura compativel com ATS: secoes padronizadas, sem tabelas complexas e com palavras-chave alinhadas."
        )

    pontuacao = max(10, min(100, pontuacao))

    # 4. Resumo otimizado e parecer do cerebro/IA (sem enviar dados pessoais)
    habs_destaque = ", ".join(cv.habilidades[:6]) if cv.habilidades else "tecnologias da area"
    foco_vaga = f" com foco em {vaga_obj.titulo}" if vaga_obj else ""
    resumo_otimizado = (
        f"{cv.titulo_profissional} ({cv.senioridade}){foco_vaga}, com experiencia pratica em {habs_destaque} "
        "e historico de entregas orientadas a resultados mensuraveis, automacao e qualidade."
    )

    parecer_ia = ""
    if usar_ia:
        resumo_anonimo = sanitizar_texto_pessoal(cv.resumo, nome=cv.nome_completo, contato=cv.contato_local)
        prompt_ia = (
            f"Analise este curriculo anonimizado para a vaga '{vaga_obj.titulo if vaga_obj else cv.titulo_profissional}'.\n"
            f"Titulo: {cv.titulo_profissional} ({cv.senioridade})\n"
            f"Resumo atual: {resumo_anonimo}\n"
            f"Habilidades: {', '.join(cv.habilidades)}\n"
            f"Palavras faltantes para ATS: {', '.join(palavras_faltantes)}\n"
            "De 3 recomendacoes diretas de melhoria focadas em clareza, verbos de acao, resultados com numeros e ATS."
        )
        try:
            if fn_ia is not None:
                parecer_ia = (fn_ia(prompt_ia, "Consultor de carreira e especialista em ATS.") or "").strip()
            else:
                from ..cerebro import responder
                parecer_ia = (responder(prompt_ia, sistema="Consultor de carreira e especialista em ATS.", tokens=180) or "").strip()
        except Exception:
            parecer_ia = ""

    if not parecer_ia:
        parecer_ia = (
            f"Pontuacao ATS estimada: {pontuacao}/100. "
            f"{sugestoes_numeros[0]} {verbos_sugeridos[0]}"
        )

    return SugestaoMelhoriaCV(
        curriculo_id=cv.id,
        pontuacao_ats=pontuacao,
        verbos_acao_sugeridos=verbos_sugeridos,
        sugestoes_resultados_numericos=sugestoes_numeros,
        sugestoes_clareza=sugestoes_clareza,
        alertas_ats=alertas_ats,
        palavras_chave_faltantes=palavras_faltantes,
        resumo_otimizado=resumo_otimizado,
        parecer_ia=parecer_ia,
    )


def gerar_versao_curriculo_para_vaga(
    vaga: Union[VagaEmprego, str],
    curriculo_base: Optional[Union[CurriculoVersao, str]] = None,
    incorporar_requisitos_compativeis: bool = True,
    db: Optional[ArmazenamentoCarreira] = None,
) -> CurriculoVersao:
    """Gera e salva uma nova versao do curriculo adaptada (ATS-friendly) para uma vaga especifica.

    Reordena as habilidades que coincidem com os requisitos da vaga para o topo,
    ajusta o resumo profissional e registra as palavras-chave ATS da vaga.
    Nunca inventa experiencias falsas: destaca apenas o que o candidato ja possui
    no curriculo ou domina.
    """
    banco = _obter_db(db)
    if isinstance(vaga, VagaEmprego):
        vaga_obj = vaga
        banco.salvar_vaga(vaga_obj)
    else:
        vaga_obj = banco.obter_vaga(str(vaga).strip())
        if vaga_obj is None:
            raise ValueError(f"Vaga '{vaga}' nao encontrada.")

    if isinstance(curriculo_base, CurriculoVersao):
        base = curriculo_base
    elif isinstance(curriculo_base, str) and curriculo_base.strip():
        base = banco.obter_curriculo(curriculo_base.strip())
    else:
        base = banco.obter_curriculo_atual(apenas_base=True) or banco.obter_curriculo_atual()

    if base is None:
        raise ValueError("Cadastre um curriculo base antes de gerar uma versao para vaga.")

    reqs_vaga = list(dict.fromkeys(vaga_obj.requisitos + vaga_obj.diferenciais))
    reqs_lower = {r.lower(): r for r in reqs_vaga}

    # Prioriza habilidades do candidato que batem com a vaga
    habs_prioritarias: List[str] = []
    habs_restantes: List[str] = []
    for h in base.habilidades:
        if h.lower() in reqs_lower:
            habs_prioritarias.append(h)
        else:
            habs_restantes.append(h)

    # Verifica tecnologias mencionadas nas experiencias que batem com a vaga
    if incorporar_requisitos_compativeis:
        texto_exp_lower = " ".join(
            f"{e.cargo} {e.descricao} {' '.join(e.conquistas)} {' '.join(e.tecnologias)}"
            for e in base.experiencias
        ).lower()
        for r_low, r_orig in reqs_lower.items():
            if r_low in texto_exp_lower and all(h.lower() != r_low for h in habs_prioritarias):
                habs_prioritarias.append(r_orig)

    habilidades_ordenadas = habs_prioritarias + habs_restantes
    destaque_ats = ", ".join((habs_prioritarias or habilidades_ordenadas)[:5]) or base.area or "tecnologia"

    novo_resumo = base.resumo
    complemento_vaga = (
        f"Foco direcionado para {vaga_obj.titulo} na {vaga_obj.empresa}, "
        f"com dominio aplicado em {destaque_ats}."
    )
    if complemento_vaga not in novo_resumo:
        novo_resumo = f"{novo_resumo.rstrip('. ')}. {complemento_vaga}".strip(". ")
        if not novo_resumo.endswith("."):
            novo_resumo += "."

    prox_versao = banco.proximo_numero_versao()
    slug_empresa = re.sub(r"[^a-z0-9]+", "_", vaga_obj.empresa.lower()).strip("_") or "vaga"
    rotulo = f"v{prox_versao}_{slug_empresa}"

    nova_versao = CurriculoVersao(
        titulo_profissional=f"{base.titulo_profissional} - {vaga_obj.titulo}",
        resumo=novo_resumo,
        nome_completo=base.nome_completo,
        contato_local=base.contato_local,
        localizacao=base.localizacao or vaga_obj.localizacao,
        area=base.area or vaga_obj.area,
        senioridade=base.senioridade,
        habilidades=habilidades_ordenadas,
        experiencias=list(base.experiencias),
        formacoes=list(base.formacoes),
        idiomas=list(base.idiomas),
        certificacoes=list(base.certificacoes),
        links=list(base.links),
        versao_numero=prox_versao,
        rotulo_versao=rotulo,
        vaga_alvo_id=vaga_obj.id,
        vaga_alvo_titulo=f"{vaga_obj.titulo} ({vaga_obj.empresa})",
        palavras_chave_ats=reqs_vaga,
    )
    return banco.salvar_curriculo(nova_versao)


def exportar_curriculo_markdown(cv: CurriculoVersao, incluir_dados_pessoais: bool = True) -> str:
    """Formata uma versao do curriculo em Markdown limpo e ATS-friendly."""
    linhas: List[str] = []
    nome_topo = cv.nome_completo if (incluir_dados_pessoais and cv.nome_completo) else cv.titulo_profissional
    linhas.append(f"# {nome_topo}")
    linhas.append(f"**{cv.titulo_profissional}** ({cv.senioridade.capitalize()})")

    sub: List[str] = []
    if cv.localizacao:
        sub.append(cv.localizacao)
    if incluir_dados_pessoais and cv.contato_local:
        sub.append(cv.contato_local)
    if cv.links:
        sub.extend(cv.links)
    if sub:
        linhas.append(" | ".join(sub))

    if cv.resumo:
        linhas.append("\n## Resumo Profissional")
        linhas.append(cv.resumo)

    if cv.habilidades:
        linhas.append("\n## Habilidades e Competencias")
        linhas.append(", ".join(cv.habilidades))

    if cv.experiencias:
        linhas.append("\n## Experiencia Profissional")
        for exp in cv.experiencias:
            periodo_str = f" ({exp.periodo})" if exp.periodo else ""
            linhas.append(f"### {exp.cargo} - {exp.empresa}{periodo_str}")
            if exp.descricao:
                linhas.append(exp.descricao)
            for c in exp.conquistas:
                linhas.append(f"- {c}")
            if exp.tecnologias:
                linhas.append(f"- Tecnologias: {', '.join(exp.tecnologias)}")

    if cv.formacoes:
        linhas.append("\n## Formacao Academica")
        for form in cv.formacoes:
            per = f" ({form.periodo})" if form.periodo else ""
            linhas.append(f"- **{form.curso}** - {form.instituicao}{per} [{form.status}]")

    if cv.certificacoes:
        linhas.append("\n## Certificacoes")
        for cert in cv.certificacoes:
            linhas.append(f"- {cert}")

    if cv.idiomas:
        linhas.append("\n## Idiomas")
        linhas.append(", ".join(cv.idiomas))

    return "\n".join(linhas)


def comparar_versoes_curriculo(
    id_anterior: str,
    id_nova: str,
    db: Optional[ArmazenamentoCarreira] = None,
) -> Dict[str, Any]:
    """Compara duas versoes armazenadas do curriculo sem expor dados pessoais sensiveis."""
    banco = _obter_db(db)
    ant = banco.obter_curriculo(id_anterior)
    nova = banco.obter_curriculo(id_nova)
    if ant is None or nova is None:
        raise ValueError("Ambas as versoes do curriculo precisam existir para comparacao.")

    set_ant = {h.lower(): h for h in ant.habilidades}
    set_nov = {h.lower(): h for h in nova.habilidades}
    adicionadas = [v for k, v in set_nov.items() if k not in set_ant]
    removidas = [v for k, v in set_ant.items() if k not in set_nov]

    return {
        "versao_anterior": {"id": ant.id, "versao_numero": ant.versao_numero, "rotulo": ant.rotulo_versao},
        "versao_nova": {"id": nova.id, "versao_numero": nova.versao_numero, "rotulo": nova.rotulo_versao},
        "vaga_alvo_titulo": nova.vaga_alvo_titulo,
        "habilidades_adicionadas": adicionadas,
        "habilidades_removidas": removidas,
        "ordem_habilidades_alterada": ant.habilidades != nova.habilidades,
        "resumo_alterado": ant.resumo != nova.resumo,
        "palavras_chave_ats": list(nova.palavras_chave_ats),
    }
