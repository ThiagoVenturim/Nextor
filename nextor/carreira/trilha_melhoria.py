"""Identificacao de lacunas de habilidade ("O que aprender para melhorar o curriculo")
e geracao de trilha de melhoria integrada ao Coach de Estudos (Issue #57) e ao painel GTD (Issue #58).
"""
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union
import uuid

from ..coach.armazenamento import ArmazenamentoCoach
from ..coach.coach import criar_plano
from ..coach.integracao_gtd import criar_tarefas_gtd_plano
from ..coach.modelos import Plano, Recurso, Trilha
from ..coach.trilhas import carregar_todas_trilhas, criar_trilha
from ..gtd.armazenamento import ArmazenamentoGTD
from .armazenamento import ArmazenamentoCarreira
from .curriculo import obter_curriculo_atual
from .modelos import CurriculoVersao, LacunaHabilidade, VagaEmprego
from .vagas import calcular_aderencia_vaga, chave_habilidade


def _resolver_vagas_alvo(
    vagas: Optional[Union[Sequence[Union[VagaEmprego, str]], VagaEmprego, str]],
    banco: ArmazenamentoCarreira,
) -> List[VagaEmprego]:
    if vagas is None:
        return banco.listar_vagas(limite=30)

    if isinstance(vagas, VagaEmprego):
        return [vagas]
    if isinstance(vagas, str):
        ids = [x.strip() for x in vagas.split(",") if x.strip()]
        if not ids:
            return banco.listar_vagas(limite=30)
        encontradas = [banco.obter_vaga(vid) for vid in ids]
        return [v for v in encontradas if v is not None]

    resultado: List[VagaEmprego] = []
    for item in vagas:
        if isinstance(item, VagaEmprego):
            resultado.append(item)
        elif isinstance(item, str) and item.strip():
            v = banco.obter_vaga(item.strip())
            if v is not None:
                resultado.append(v)
    return resultado


def identificar_lacunas_habilidade(
    curriculo: Optional[Union[CurriculoVersao, str]] = None,
    vagas: Optional[Union[Sequence[Union[VagaEmprego, str]], VagaEmprego, str]] = None,
    limite: int = 10,
    db: Optional[ArmazenamentoCarreira] = None,
) -> List[LacunaHabilidade]:
    """Compara o curriculo com os requisitos reais das vagas de interesse e ranqueia as lacunas."""
    banco = db if db is not None else ArmazenamentoCarreira()

    if isinstance(curriculo, CurriculoVersao):
        cv = curriculo
    elif isinstance(curriculo, str) and curriculo.strip():
        cv = banco.obter_curriculo(curriculo.strip())
    else:
        cv = obter_curriculo_atual(db=banco)

    vagas_alvo = _resolver_vagas_alvo(vagas, banco)
    if not vagas_alvo:
        return []

    # Acumula frequencia, peso (requisito obrigatorio vale 2; diferencial vale 1) e vagas fonte
    agregado: Dict[str, Dict[str, Any]] = {}

    for vaga in vagas_alvo:
        analise = calcular_aderencia_vaga(cv, vaga)
        rotulo_vaga = f"{vaga.titulo} ({vaga.empresa})"

        for req in analise["requisitos_faltantes"]:
            ch = chave_habilidade(req)
            if not ch:
                continue
            reg = agregado.setdefault(
                ch,
                {
                    "nome": req,
                    "frequencia": 0,
                    "peso": 0,
                    "obrigatorio": False,
                    "vagas": [],
                },
            )
            if rotulo_vaga not in reg["vagas"]:
                reg["frequencia"] += 1
                reg["vagas"].append(rotulo_vaga)
            reg["peso"] += 2
            reg["obrigatorio"] = True

        for dif in analise["diferenciais_faltantes"]:
            ch = chave_habilidade(dif)
            if not ch:
                continue
            reg = agregado.setdefault(
                ch,
                {
                    "nome": dif,
                    "frequencia": 0,
                    "peso": 0,
                    "obrigatorio": False,
                    "vagas": [],
                },
            )
            if rotulo_vaga not in reg["vagas"]:
                reg["frequencia"] += 1
                reg["vagas"].append(rotulo_vaga)
            reg["peso"] += 1

    ordenados = sorted(
        agregado.values(),
        key=lambda item: (int(item["peso"]), int(item["frequencia"]), item["nome"].lower()),
        reverse=True,
    )

    lacunas: List[LacunaHabilidade] = []
    for item in ordenados[: max(1, int(limite or 10))]:
        freq = int(item["frequencia"])
        obrig = bool(item["obrigatorio"])
        if (obrig and freq >= 2) or int(item["peso"]) >= 3:
            prioridade = "alta"
        elif obrig or freq >= 2:
            prioridade = "media"
        else:
            prioridade = "baixa"

        exemplos_vagas = ", ".join(item["vagas"][:3])
        sugestao = (
            f"Estudar fundamentos, construir um exercicio pratico verificavel em {item['nome']} "
            f"e registrar o resultado quantificado no curriculo (pedido em: {exemplos_vagas})."
        )
        lacunas.append(
            LacunaHabilidade(
                habilidade=item["nome"],
                frequencia_vagas=freq,
                prioridade=prioridade,
                vagas_fontes=list(item["vagas"]),
                sugestao_estudo=sugestao,
            )
        )

    return lacunas


def _recursos_para_lacunas(
    trilha_id: str,
    lacunas: Sequence[LacunaHabilidade],
    trilhas_existentes: Sequence[Trilha],
) -> List[Recurso]:
    """Monta recursos pedagogicos para o Coach, reaproveitando recursos de trilhas existentes quando batem."""
    mapa_existentes: Dict[str, Trilha] = {
        chave_habilidade(t.habilidade): t for t in trilhas_existentes if t.habilidade
    }

    recursos: List[Recurso] = []
    ordem = 1

    for lacuna in lacunas:
        ch = chave_habilidade(lacuna.habilidade)
        trilha_base = mapa_existentes.get(ch)
        vagas_ref = ", ".join(lacuna.vagas_fontes[:2])

        if trilha_base and trilha_base.recursos:
            # Reaproveita ate 2 recursos iniciais da trilha ja cadastrada no Coach
            for rec_orig in sorted(trilha_base.recursos, key=lambda r: r.ordem)[:2]:
                recursos.append(
                    Recurso(
                        id=f"car_{uuid.uuid4().hex[:8]}",
                        trilha_id=trilha_id,
                        tipo=rec_orig.tipo,
                        titulo=f"{lacuna.habilidade}: {rec_orig.titulo}",
                        ordem=ordem,
                        duracao_min=rec_orig.duracao_min,
                        dominio_publico=rec_orig.dominio_publico,
                        url=rec_orig.url,
                        descricao=f"{rec_orig.descricao} (Foco nas vagas: {vagas_ref})".strip(),
                    )
                )
                ordem += 1
        else:
            recursos.append(
                Recurso(
                    id=f"car_{uuid.uuid4().hex[:8]}",
                    trilha_id=trilha_id,
                    tipo="aula",
                    titulo=f"Fundamentos e conceitos essenciais de {lacuna.habilidade}",
                    ordem=ordem,
                    duracao_min=20,
                    dominio_publico=False,
                    url=None,
                    descricao=f"Estudo estruturado dos requisitos pedidos em {vagas_ref}.",
                )
            )
            ordem += 1

            recursos.append(
                Recurso(
                    id=f"car_{uuid.uuid4().hex[:8]}",
                    trilha_id=trilha_id,
                    tipo="exercicio",
                    titulo=f"Projeto pratico aplicado em {lacuna.habilidade}",
                    ordem=ordem,
                    duracao_min=25,
                    dominio_publico=False,
                    url=None,
                    descricao=(
                        f"Implementar entrega demonstravel com {lacuna.habilidade} "
                        "e anotar metricas concretas para atualizar o curriculo."
                    ),
                )
            )
            ordem += 1

        recursos.append(
            Recurso(
                id=f"car_{uuid.uuid4().hex[:8]}",
                trilha_id=trilha_id,
                tipo="revisao",
                titulo=f"Revisao e atualizacao do CV com {lacuna.habilidade}",
                ordem=ordem,
                duracao_min=15,
                dominio_publico=False,
                url=None,
                descricao=f"Consolidar aprendizado de {lacuna.habilidade} e incluir evidencia real no CV base.",
            )
        )
        ordem += 1

    return recursos


def criar_trilha_melhoria_carreira(
    curriculo: Optional[Union[CurriculoVersao, str]] = None,
    vagas: Optional[Union[Sequence[Union[VagaEmprego, str]], VagaEmprego, str]] = None,
    titulo_trilha: str = "",
    ritmo: Optional[Dict[str, int]] = None,
    limite_lacunas: int = 5,
    criar_plano_estudo: bool = True,
    integrar_gtd: bool = True,
    pasta_trilhas: Optional[Union[str, Path]] = None,
    db_carreira: Optional[ArmazenamentoCarreira] = None,
    db_coach: Optional[ArmazenamentoCoach] = None,
    db_gtd: Optional[ArmazenamentoGTD] = None,
) -> Dict[str, Any]:
    """Gera uma trilha no Coach de Estudos (#57) para fechar as lacunas do CV frente as vagas alvo
    e cria as tarefas correspondentes no painel GTD (@estudo).
    """
    banco_carreira = db_carreira if db_carreira is not None else ArmazenamentoCarreira()
    banco_coach = db_coach if db_coach is not None else ArmazenamentoCoach()

    if isinstance(curriculo, CurriculoVersao):
        cv = curriculo
    elif isinstance(curriculo, str) and curriculo.strip():
        cv = banco_carreira.obter_curriculo(curriculo.strip())
    else:
        cv = obter_curriculo_atual(db=banco_carreira)

    lacunas = identificar_lacunas_habilidade(
        curriculo=cv,
        vagas=vagas,
        limite=limite_lacunas,
        db=banco_carreira,
    )

    if not lacunas:
        return {
            "ok": True,
            "lacunas": [],
            "trilha": None,
            "plano": None,
            "tarefas_gtd": [],
            "mensagem": "Nenhuma lacuna de habilidade encontrada entre o curriculo atual e as vagas analisadas.",
        }

    nomes_habs = [lac.habilidade for lac in lacunas]
    foco_area = (cv.area if cv and cv.area else nomes_habs[0]).strip()
    slug = re.sub(r"[^a-z0-9]+", "_", foco_area.lower()).strip("_") or "carreira"
    trilha_id = f"carreira_{slug}_{uuid.uuid4().hex[:6]}"

    titulo_efetivo = (titulo_trilha or "").strip() or (
        f"Trilha de Melhoria de Curriculo: {', '.join(nomes_habs[:3])}"
    )
    descricao = (
        "Trilha gerada a partir das lacunas reais entre o curriculo e as vagas de interesse: "
        + ", ".join(f"{lac.habilidade} ({lac.prioridade})" for lac in lacunas)
        + "."
    )

    existentes = carregar_todas_trilhas(pasta_usuario=pasta_trilhas)
    recursos = _recursos_para_lacunas(trilha_id, lacunas, existentes)

    trilha = criar_trilha(
        id_trilha=trilha_id,
        titulo=titulo_efetivo,
        habilidade=nomes_habs[0].lower(),
        nivel="intermediario",
        descricao=descricao,
        recursos=recursos,
        pasta=pasta_trilhas,
    )
    banco_coach.salvar_trilha(trilha)

    plano_obj: Optional[Plano] = None
    tarefas_criadas: List[Dict[str, Any]] = []

    if criar_plano_estudo:
        ritmo_efetivo: Tuple[int, int] = (
            int((ritmo or {}).get("dias_semana", 5)),
            int((ritmo or {}).get("minutos_dia", 30)),
        )
        plano_obj = criar_plano(
            trilha=trilha,
            ritmo={"dias_semana": ritmo_efetivo[0], "minutos_dia": ritmo_efetivo[1]},
            db=banco_coach,
            integrar_gtd=False,
        )
        if integrar_gtd:
            banco_gtd = db_gtd if db_gtd is not None else ArmazenamentoGTD()
            acoes_pendentes = banco_coach.listar_acoes(plano_id=plano_obj.id, estado="pendente")
            itens_gtd = criar_tarefas_gtd_plano(
                plano=plano_obj,
                acoes=acoes_pendentes,
                db_coach=banco_coach,
                db_gtd=banco_gtd,
            )
            tarefas_criadas = [it.to_dict() for it in itens_gtd]

    return {
        "ok": True,
        "lacunas": [lac.to_dict() for lac in lacunas],
        "trilha": trilha.to_dict(),
        "plano": plano_obj.to_dict() if plano_obj else None,
        "tarefas_gtd": tarefas_criadas,
        "mensagem": (
            f"Identificadas {len(lacunas)} lacuna(s) ({', '.join(nomes_habs)}). "
            f"Trilha '{trilha.titulo}' criada no Coach com {len(trilha.recursos)} etapas"
            + (f" e {len(tarefas_criadas)} tarefa(s) no GTD." if tarefas_criadas else ".")
        ),
    }
