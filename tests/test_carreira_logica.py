"""Testes unitarios e de integracao 100% offline para o modulo de Carreira (Issue #58):
curriculo versionado sem vazamento de dados pessoais, busca legitima de vagas respeitando
robots.txt e termos (sem login/CAPTCHA), candidatura sempre com confirmacao humana por envio
e trilha de melhoria integrada ao Coach de Estudos (#57) e ao painel GTD.
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

os.environ["NEXTOR_VOZ_SAIDA"] = "nenhuma"

from nextor import config  # noqa: E402
from nextor.carreira import (  # noqa: E402
    ArmazenamentoCarreira,
    ErroConfirmacaoCandidatura,
    ErroTermosPlataforma,
    atualizar_estado_candidatura,
    buscar_vagas,
    cadastrar_curriculo,
    calcular_aderencia_vaga,
    cancelar_candidatura,
    comparar_versoes_curriculo,
    confirmar_candidatura,
    consultar_api_json_vagas,
    consultar_feed_rss_vagas,
    criar_trilha_melhoria_carreira,
    enviar_lembretes_carreira,
    exportar_curriculo_markdown,
    gerar_versao_curriculo_para_vaga,
    identificar_lacunas_habilidade,
    importar_vaga,
    listar_versoes_curriculo,
    obter_curriculo_atual,
    preparar_candidatura,
    sanitizar_texto_pessoal,
    sugerir_melhorias_curriculo,
    verificar_robots_txt,
)
from nextor.coach import ArmazenamentoCoach, acao_do_dia  # noqa: E402
from nextor.gtd.armazenamento import ArmazenamentoGTD  # noqa: E402
from nextor.notificacoes import avisos  # noqa: E402


def _proibir_rede(*_args, **_kwargs):
    raise AssertionError("Teste offline tentou acessar a rede real via urlopen.")


class BaseCarreiraOffline(unittest.TestCase):
    def setUp(self) -> None:
        self.p_rede = mock.patch("urllib.request.urlopen", side_effect=_proibir_rede)
        self.p_rede.start()

        self.tmp = tempfile.TemporaryDirectory()
        self.pasta = Path(self.tmp.name)
        self.carreira_db_path = self.pasta / "carreira.db"
        self.cv_json_path = self.pasta / "curriculo.json"
        self.coach_db_path = self.pasta / "coach.db"
        self.gtd_db_path = self.pasta / "gtd.db"
        self.trilhas_dir = self.pasta / "trilhas"
        self.trilhas_dir.mkdir(parents=True, exist_ok=True)

        self.patches = [
            mock.patch.object(config, "CARREIRA_DIR", self.pasta),
            mock.patch.object(config, "CARREIRA_DB", self.carreira_db_path),
            mock.patch.object(config, "CARREIRA_CV_ARQUIVO", self.cv_json_path),
            mock.patch.object(config, "CARREIRA_VAGAS_API_URL", ""),
            mock.patch.object(config, "CARREIRA_VAGAS_API_TOKEN", ""),
            mock.patch.object(config, "CARREIRA_FEEDS_VAGAS", ""),
            mock.patch.object(config, "CARREIRA_GUPY_API_URL", ""),
            mock.patch.object(config, "CARREIRA_GREENHOUSE_BOARD", ""),
            mock.patch.object(config, "CARREIRA_LEVER_SITE", ""),
            mock.patch.object(config, "CARREIRA_CANDIDATURA_WEBHOOK_URL", ""),
            mock.patch.object(config, "CARREIRA_CV_TITULO", ""),
            mock.patch.object(config, "CARREIRA_CV_HABILIDADES", ""),
            mock.patch.object(config, "COACH_DB", self.coach_db_path),
            mock.patch.object(config, "GTD_DB", self.gtd_db_path, create=True),
        ]
        for p in self.patches:
            p.start()

        self.db_carreira = ArmazenamentoCarreira(self.carreira_db_path)
        self.db_coach = ArmazenamentoCoach(self.coach_db_path)
        self.db_gtd = ArmazenamentoGTD(self.gtd_db_path)

    def tearDown(self) -> None:
        for p in reversed(self.patches):
            p.stop()
        self.p_rede.stop()
        self.tmp.cleanup()


class TestCurriculoEPrivacidade(BaseCarreiraOffline):
    def test_versionamento_comparacao_e_espelho_local(self) -> None:
        cv1 = cadastrar_curriculo(
            titulo_profissional="Desenvolvedor Python",
            resumo="Desenvolvimento de APIs e servicos internos.",
            habilidades=["Python", "SQL", "Flask", "Git"],
            experiencias=[
                {
                    "cargo": "Desenvolvedor Backend",
                    "empresa": "Empresa Exemplo",
                    "periodo": "2023-2026",
                    "descricao": "Ajudei na manutencao de servicos web.",
                    "tecnologias": ["Python", "PostgreSQL"],
                }
            ],
            nome_completo="Pessoa Ficticia Teste",
            contato_local="pessoa.teste@example.com | (11) 98888-7777",
            area="Backend",
            senioridade="pleno",
            db=self.db_carreira,
        )
        self.assertEqual(cv1.versao_numero, 1)
        self.assertTrue(self.cv_json_path.is_file())

        vaga = importar_vaga(
            titulo="Engenheiro Backend Senior",
            empresa="Acme Cloud",
            plataforma="greenhouse",
            requisitos=["PostgreSQL", "Python", "Docker", "Kubernetes"],
            diferenciais=["Terraform"],
            permite_candidatura_api=True,
            db=self.db_carreira,
        )

        cv2 = gerar_versao_curriculo_para_vaga(vaga=vaga, curriculo_base=cv1, db=self.db_carreira)
        self.assertEqual(cv2.versao_numero, 2)
        self.assertEqual(cv2.vaga_alvo_id, vaga.id)
        # PostgreSQL estava nas tecnologias da experiencia e Python nas habilidades: sobem para o topo
        self.assertIn("Python", cv2.habilidades[:2])
        self.assertIn("PostgreSQL", cv2.habilidades)
        # Nunca inventa Kubernetes ou Terraform que a pessoa nao possui
        self.assertNotIn("Kubernetes", cv2.habilidades)
        self.assertNotIn("Terraform", cv2.habilidades)

        versoes = listar_versoes_curriculo(db=self.db_carreira)
        self.assertEqual(len(versoes), 2)

        diff = comparar_versoes_curriculo(cv1.id, cv2.id, db=self.db_carreira)
        self.assertIn("PostgreSQL", diff["habilidades_adicionadas"])
        self.assertTrue(diff["resumo_alterado"])

        md_publico = exportar_curriculo_markdown(cv2, incluir_dados_pessoais=False)
        self.assertNotIn("Pessoa Ficticia Teste", md_publico)
        self.assertNotIn("pessoa.teste@example.com", md_publico)
        self.assertNotIn("98888-7777", md_publico)

    def test_sugestoes_melhoria_nao_enviam_dados_pessoais_para_ia(self) -> None:
        cv = cadastrar_curriculo(
            titulo_profissional="Analista de Dados",
            resumo="Contato direto: maria.silva@example.org, CPF 123.456.789-00, tel (21) 99999-1234.",
            habilidades=["Python", "SQL"],
            experiencias=[
                {
                    "cargo": "Analista",
                    "empresa": "Dados SA",
                    "descricao": "Fui responsavel por relatorios semanais e ajudei o time.",
                }
            ],
            nome_completo="Maria Silva",
            contato_local="maria.silva@example.org",
            db=self.db_carreira,
        )
        vaga = importar_vaga(
            titulo="Engenheira de Dados",
            empresa="DataCorp",
            requisitos=["Python", "SQL", "Airflow", "dbt"],
            db=self.db_carreira,
        )

        prompts_recebidos: list[str] = []

        def ia_falsa(prompt: str, _sistema: str) -> str:
            prompts_recebidos.append(prompt)
            return "1. Substitua termos vagos por verbos de acao. 2. Inclua metricas. 3. Destaque SQL."

        sug = sugerir_melhorias_curriculo(
            curriculo=cv,
            vaga=vaga,
            usar_ia=True,
            fn_ia=ia_falsa,
            db=self.db_carreira,
        )
        self.assertLess(sug.pontuacao_ats, 95)
        self.assertIn("Airflow", sug.palavras_chave_faltantes)
        self.assertIn("dbt", sug.palavras_chave_faltantes)
        self.assertTrue(any("responsavel por" in v or "ajudei" in v for v in sug.verbos_acao_sugeridos))
        self.assertTrue(any("quantifique" in n.lower() for n in sug.sugestoes_resultados_numericos))

        # Garantia de privacidade: nenhum dado pessoal chegou ao prompt da IA
        self.assertEqual(len(prompts_recebidos), 1)
        prompt_enviado = prompts_recebidos[0]
        self.assertNotIn("Maria Silva", prompt_enviado)
        self.assertNotIn("maria.silva@example.org", prompt_enviado)
        self.assertNotIn("123.456.789-00", prompt_enviado)
        self.assertNotIn("99999-1234", prompt_enviado)

        # Mascara no to_dict(incluir_dados_pessoais=False) e sanitizador direto
        anon = cv.to_dict(incluir_dados_pessoais=False)
        self.assertEqual(anon["nome_completo"], "[DADO_LOCAL_PROTEGIDO]")
        self.assertEqual(anon["contato_local"], "[DADO_LOCAL_PROTEGIDO]")
        self.assertNotIn("123.456.789-00", sanitizar_texto_pessoal("CPF 123.456.789-00"))

    def test_fallback_curriculo_via_variaveis_env(self) -> None:
        with mock.patch.object(config, "CARREIRA_CV_TITULO", "Engenheiro de Plataforma"), \
             mock.patch.object(config, "CARREIRA_CV_HABILIDADES", "Linux, Docker, Go"):
            cv = obter_curriculo_atual(db=self.db_carreira)
            self.assertIsNotNone(cv)
            assert cv is not None
            self.assertEqual(cv.titulo_profissional, "Engenheiro de Plataforma")
            self.assertEqual(cv.habilidades, ["Linux", "Docker", "Go"])


class TestBuscaDeVagasEConformidade(BaseCarreiraOffline):
    def test_respeita_robots_txt_e_bloqueia_caminho_proibido(self) -> None:
        def http_mock(url: str, _headers: dict) -> tuple[int, str]:
            if url.endswith("/robots.txt"):
                return 200, "User-agent: *\nDisallow: /privado/\nAllow: /api/vagas\n"
            if "/api/vagas" in url:
                return 200, json.dumps(
                    {
                        "data": [
                            {
                                "id": "101",
                                "name": "Pessoa Desenvolvedora Python Pleno",
                                "careerPageName": "Tech Brasil",
                                "isRemoteWork": True,
                                "description": "<p>Experiencia com Python, FastAPI, PostgreSQL e Docker.</p>",
                                "jobUrl": "https://vagas.example.com/101",
                            }
                        ]
                    }
                )
            return 404, ""

        self.assertTrue(verificar_robots_txt("https://vagas.example.com/api/vagas", http_get=http_mock))
        self.assertFalse(verificar_robots_txt("https://vagas.example.com/privado/lista", http_get=http_mock))

        with self.assertRaises(ErroTermosPlataforma):
            consultar_api_json_vagas("https://vagas.example.com/privado/lista", plataforma="gupy", http_get=http_mock)

        vagas = consultar_api_json_vagas("https://vagas.example.com/api/vagas", plataforma="gupy", http_get=http_mock)
        self.assertEqual(len(vagas), 1)
        self.assertEqual(vagas[0].empresa, "Tech Brasil")
        self.assertEqual(vagas[0].senioridade, "pleno")
        self.assertEqual(vagas[0].modalidade, "remoto")
        self.assertIn("Python", vagas[0].requisitos)
        self.assertIn("FastAPI", vagas[0].requisitos)
        self.assertIn("PostgreSQL", vagas[0].requisitos)

    def test_recusa_login_forcado_rate_limit_e_captcha(self) -> None:
        def http_captcha(url: str, _headers: dict) -> tuple[int, str]:
            if url.endswith("/robots.txt"):
                return 404, ""
            return 200, "<html><body><div class='cf-turnstile'>Verify you are human</div></body></html>"

        with self.assertRaises(ErroTermosPlataforma):
            consultar_api_json_vagas("https://portal.example.com/jobs.json", http_get=http_captcha)

        def http_401(url: str, _headers: dict) -> tuple[int, str]:
            if url.endswith("/robots.txt"):
                return 404, ""
            return 401, "Unauthorized"

        with self.assertRaises(ErroTermosPlataforma):
            consultar_api_json_vagas("https://portal.example.com/jobs.json", http_get=http_401)

    def test_feed_rss_e_plataformas_sem_scraping_ilegitimo(self) -> None:
        rss_xml = """<?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0">
          <channel>
            <title>Quadro Publico de Vagas</title>
            <item>
              <title>Engenheiro Backend Senior - Nuvem Aberta</title>
              <link>https://quadro.example.org/vagas/99</link>
              <description>Vaga remota. Requisitos: Python, Kubernetes, AWS e Ingles.</description>
            </item>
          </channel>
        </rss>"""

        def http_rss(url: str, _headers: dict) -> tuple[int, str]:
            if url.endswith("/robots.txt"):
                return 200, "User-agent: *\nAllow: /\n"
            return 200, rss_xml

        vagas_rss = consultar_feed_rss_vagas("https://quadro.example.org/feed.xml", http_get=http_rss)
        self.assertEqual(len(vagas_rss), 1)
        self.assertEqual(vagas_rss[0].empresa, "Nuvem Aberta")
        self.assertIn("Kubernetes", vagas_rss[0].requisitos)
        self.assertIn("Ingles", vagas_rss[0].requisitos)

        # Se pedir LinkedIn/Catho sem API oficial configurada, nao faz scraping e devolve aviso claro
        importar_vaga(
            titulo="Backend Python Pleno",
            empresa="Fintech Local",
            plataforma="linkedin",
            area="Backend",
            senioridade="pleno",
            localizacao="Sao Paulo - Hibrido",
            requisitos=["Python", "SQL", "Docker"],
            db=self.db_carreira,
        )
        res = buscar_vagas(area="Python", plataformas=["linkedin", "catho"], db=self.db_carreira)
        self.assertEqual(res["total"], 1)
        self.assertEqual(res["vagas"][0]["plataforma"], "linkedin")
        self.assertTrue(any("LinkedIn" in a for a in res["avisos_plataformas"]))
        self.assertTrue(any("Catho" in a for a in res["avisos_plataformas"]))

    def test_calculo_de_aderencia_com_sinonimos_e_acentos(self) -> None:
        cv = cadastrar_curriculo(
            titulo_profissional="Dev Backend",
            habilidades=["Python", "Postgres", "K8s"],
            idiomas=["Inglês Intermediário"],
            db=self.db_carreira,
        )
        vaga = importar_vaga(
            titulo="Backend Pleno",
            empresa="CloudX",
            requisitos=["Python", "PostgreSQL", "Kubernetes", "Ingles", "Terraform"],
            db=self.db_carreira,
        )
        aderencia = calcular_aderencia_vaga(cv, vaga)
        self.assertEqual(aderencia["aderencia_percentual"], 80.0)
        self.assertEqual(aderencia["requisitos_faltantes"], ["Terraform"])


class TestCandidaturaComConfirmacaoHumana(BaseCarreiraOffline):
    def setUp(self) -> None:
        super().setUp()
        self.cv = cadastrar_curriculo(
            titulo_profissional="Engenheiro de Software Python",
            resumo="Construcao de servicos distribuidos com testes automatizados e reducao de latencia em 40%.",
            habilidades=["Python", "SQL", "PostgreSQL", "Docker", "Pytest"],
            db=self.db_carreira,
        )
        self.vaga_oficial = importar_vaga(
            titulo="Engenheiro Python Pleno",
            empresa="Plataforma Aberta",
            plataforma="greenhouse",
            requisitos=["Python", "PostgreSQL", "Docker"],
            url="https://boards.example.com/jobs/42",
            permite_candidatura_api=True,
            db=self.db_carreira,
        )
        self.vaga_sem_api = importar_vaga(
            titulo="Desenvolvedor Python",
            empresa="Portal Fechado",
            plataforma="linkedin",
            requisitos=["Python"],
            permite_candidatura_api=False,
            db=self.db_carreira,
        )

    def test_bloqueia_vaga_sem_api_oficial(self) -> None:
        with self.assertRaises(ErroConfirmacaoCandidatura):
            preparar_candidatura(vaga=self.vaga_sem_api, db=self.db_carreira)

    def test_fluxo_completo_exige_confirmacao_por_envio_e_registra_auditoria_e_gtd(self) -> None:
        chamadas_api: list[dict] = []

        def enviador_mock(payload: dict) -> dict:
            chamadas_api.append(payload)
            return {"protocolo": "gh-proto-9001"}

        # 1. Preparar candidatura NUNCA envia nada
        prep = preparar_candidatura(
            vaga=self.vaga_oficial,
            carta_apresentacao="Interesse direto na arquitetura Python da equipe.",
            db=self.db_carreira,
        )
        self.assertFalse(prep["enviada"])
        self.assertTrue(prep["requer_confirmacao_humana"])
        self.assertEqual(len(chamadas_api), 0)

        cand_id = prep["candidatura"]["id"]
        cod_correto = prep["resumo_confirmacao"]["codigo_confirmacao"]

        # 2. Tentativa com confirmado=False e bloqueada
        with self.assertRaises(ErroConfirmacaoCandidatura):
            confirmar_candidatura(
                candidatura_id=cand_id,
                codigo_confirmacao=cod_correto,
                confirmado=False,
                enviador_api=enviador_mock,
                db=self.db_carreira,
                db_gtd=self.db_gtd,
            )
        self.assertEqual(len(chamadas_api), 0)

        # 3. Tentativa com codigo errado ou vazio e bloqueada
        with self.assertRaises(ErroConfirmacaoCandidatura):
            confirmar_candidatura(
                candidatura_id=cand_id,
                codigo_confirmacao="conf-errado00",
                confirmado=True,
                enviador_api=enviador_mock,
                db=self.db_carreira,
                db_gtd=self.db_gtd,
            )
        self.assertEqual(len(chamadas_api), 0)

        # 4. Tentativa de forcar estado 'enviada' via atualizar_estado_candidatura sem confirmar e bloqueada
        with self.assertRaises(ErroConfirmacaoCandidatura):
            atualizar_estado_candidatura(cand_id, "enviada", db=self.db_carreira, db_gtd=self.db_gtd)

        # 5. Confirmacao explicita com codigo correto envia exatamente 1 vez, registra auditoria e cria tarefa GTD
        conf = confirmar_candidatura(
            candidatura_id=cand_id,
            codigo_confirmacao=cod_correto,
            confirmado=True,
            enviador_api=enviador_mock,
            db=self.db_carreira,
            db_gtd=self.db_gtd,
        )
        self.assertTrue(conf["enviada"])
        self.assertEqual(len(chamadas_api), 1)
        self.assertEqual(conf["candidatura"]["estado"], "enviada")
        self.assertEqual(conf["candidatura"]["protocolo_envio"], "gh-proto-9001")

        # Verifica auditoria no banco
        historico = self.db_carreira.listar_historico_envios(candidatura_id=cand_id)
        self.assertEqual(len(historico), 1)
        self.assertEqual(historico[0]["protocolo_envio"], "gh-proto-9001")
        self.assertEqual(historico[0]["versao_curriculo"], 2)  # Versao adaptada gerada para a vaga

        # Verifica tarefa criada no GTD
        gtd_id = conf["candidatura"]["gtd_item_id"]
        self.assertIsNotNone(gtd_id)
        item_gtd = self.db_gtd.obter_item(gtd_id)
        self.assertIsNotNone(item_gtd)
        assert item_gtd is not None
        self.assertEqual(item_gtd.contexto, "@trabalho")
        self.assertEqual(item_gtd.estado, "aguardando")

        # 6. Segunda chamada na mesma candidatura e idempotente (nao reenvia)
        conf_rep = confirmar_candidatura(
            candidatura_id=cand_id,
            codigo_confirmacao=cod_correto,
            confirmado=True,
            enviador_api=enviador_mock,
            db=self.db_carreira,
            db_gtd=self.db_gtd,
        )
        self.assertTrue(conf_rep.get("ja_confirmada"))
        self.assertEqual(len(chamadas_api), 1)

        # 7. Nova candidatura exige seu proprio codigo de confirmacao (nao aceita o codigo da anterior)
        outra_vaga = importar_vaga(
            titulo="Arquiteto Python",
            empresa="Outra Empresa",
            plataforma="lever",
            requisitos=["Python"],
            permite_candidatura_api=True,
            db=self.db_carreira,
        )
        prep2 = preparar_candidatura(vaga=outra_vaga, db=self.db_carreira)
        with self.assertRaises(ErroConfirmacaoCandidatura):
            confirmar_candidatura(
                candidatura_id=prep2["candidatura"]["id"],
                codigo_confirmacao=cod_correto,
                confirmado=True,
                enviador_api=enviador_mock,
                db=self.db_carreira,
                db_gtd=self.db_gtd,
            )
        cancelada = cancelar_candidatura(prep2["candidatura"]["id"], db=self.db_carreira)
        self.assertEqual(cancelada.estado, "cancelada")

        # 8. Avancar para entrevista promove a tarefa GTD para 'proxima'
        em_entrevista = atualizar_estado_candidatura(
            cand_id,
            "entrevista",
            notas="Entrevista tecnica agendada.",
            db=self.db_carreira,
            db_gtd=self.db_gtd,
        )
        self.assertEqual(em_entrevista.estado, "entrevista")
        item_atualizado = self.db_gtd.obter_item(gtd_id)
        assert item_atualizado is not None
        self.assertEqual(item_atualizado.estado, "proxima")
        self.assertIn("Preparar entrevista", item_atualizado.titulo)

        # 9. Lembretes multicanal via roteador de notificacoes
        notificacoes_capturadas: list[dict] = []

        def notif_mock(**kw):
            notificacoes_capturadas.append(kw)
            return {"despachados": ["telegram"], "falhas": [], "silenciado": False}

        lemb = enviar_lembretes_carreira(db=self.db_carreira, notificador=notif_mock)
        self.assertTrue(lemb["enviado"])
        self.assertEqual(notificacoes_capturadas[0]["evento"], "carreira_acompanhamento")
        self.assertIn("Entrevistas ativas", notificacoes_capturadas[0]["corpo"])

        # E via catalogo central de avisos
        res_aviso = avisos.avisar_carreira_acompanhamento(db=self.db_carreira, notificador=notif_mock)
        self.assertTrue(res_aviso["enviado"])


class TestTrilhaMelhoriaECriterioDeAceite(BaseCarreiraOffline):
    def test_jornada_completa_pronto_quando(self) -> None:
        """Valida a jornada completa da issue #58:
        cadastra CV -> recebe sugestoes -> busca vagas -> confirma candidatura -> ganha trilha de estudo e tarefas GTD.
        """
        # 1. Cadastra CV local
        cv = cadastrar_curriculo(
            titulo_profissional="Desenvolvedor Python Backend",
            resumo="Desenvolvimento de APIs REST em Python e SQL.",
            habilidades=["Python", "SQL", "Flask", "Git"],
            experiencias=[
                {
                    "cargo": "Desenvolvedor Python",
                    "empresa": "Sistemas Locais",
                    "periodo": "2024-2026",
                    "descricao": "Automatizou 15 rotinas de integracao reduzindo falhas em 45%.",
                    "tecnologias": ["Python", "SQL"],
                }
            ],
            area="Backend",
            senioridade="pleno",
            db=self.db_carreira,
        )

        # 2. Recebe sugestoes de melhoria
        sugestoes = sugerir_melhorias_curriculo(curriculo=cv, usar_ia=False, db=self.db_carreira)
        self.assertGreaterEqual(sugestoes.pontuacao_ats, 50)
        self.assertTrue(sugestoes.verbos_acao_sugeridos)

        # 3. Busca vagas de uma area (com fontes mockadas offline)
        fonte_mock = [
            {
                "id": "v1",
                "titulo": "Backend Python Pleno",
                "empresa": "Nuvem Brasil",
                "plataforma": "greenhouse",
                "area": "Backend",
                "senioridade": "pleno",
                "localizacao": "Remoto",
                "requisitos": ["Python", "SQL", "Kubernetes", "Ingles"],
                "diferenciais": ["Terraform"],
                "permite_candidatura_api": True,
            },
            {
                "id": "v2",
                "titulo": "Engenheiro de Dados Python",
                "empresa": "Analytics Co",
                "plataforma": "lever",
                "area": "Backend",
                "senioridade": "pleno",
                "localizacao": "Remoto",
                "requisitos": ["Python", "SQL", "Kubernetes", "Airflow"],
                "permite_candidatura_api": True,
            },
        ]
        busca = buscar_vagas(area="Backend", senioridade="pleno", fontes=fonte_mock, db=self.db_carreira)
        self.assertEqual(busca["total"], 2)
        vaga_escolhida_id = busca["vagas"][0]["id"]

        # 4. Prepara e confirma candidatura
        prep = preparar_candidatura(vaga=vaga_escolhida_id, curriculo=cv, db=self.db_carreira)
        self.assertFalse(prep["enviada"])
        conf = confirmar_candidatura(
            candidatura_id=prep["candidatura"]["id"],
            codigo_confirmacao=prep["resumo_confirmacao"]["codigo_confirmacao"],
            confirmado=True,
            enviador_api=lambda _p: {"protocolo": "ok-58"},
            db=self.db_carreira,
            db_gtd=self.db_gtd,
        )
        self.assertTrue(conf["enviada"])

        # 5. Identifica lacunas e ganha trilha no Coach de Estudos (#57) + tarefas no GTD
        lacunas = identificar_lacunas_habilidade(curriculo=cv, db=self.db_carreira)
        nomes_lacunas = [lac.habilidade for lac in lacunas]
        # Kubernetes aparece como requisito obrigatorio nas 2 vagas -> prioridade alta no topo
        self.assertEqual(nomes_lacunas[0], "Kubernetes")
        self.assertEqual(lacunas[0].prioridade, "alta")
        self.assertIn("Ingles", nomes_lacunas)

        trilha_res = criar_trilha_melhoria_carreira(
            curriculo=cv,
            ritmo={"dias_semana": 5, "minutos_dia": 40},
            pasta_trilhas=self.trilhas_dir,
            db_carreira=self.db_carreira,
            db_coach=self.db_coach,
            db_gtd=self.db_gtd,
        )
        self.assertTrue(trilha_res["ok"])
        self.assertIsNotNone(trilha_res["trilha"])
        self.assertIsNotNone(trilha_res["plano"])
        self.assertGreater(len(trilha_res["tarefas_gtd"]), 0)

        # Reaproveitou recursos da trilha embutida ingles_iniciante para a lacuna de Ingles
        titulos_recursos = [r["titulo"] for r in trilha_res["trilha"]["recursos"]]
        self.assertTrue(any("Ingles:" in t for t in titulos_recursos))

        # O plano criado funciona diretamente com coach.acao_do_dia
        with mock.patch("nextor.coach.coach.dia_esta_cheio", return_value=False):
            acao = acao_do_dia(trilha_res["plano"]["id"], db=self.db_coach)
            self.assertIsNotNone(acao)

        # Painel GTD agora contem tanto a candidatura (@trabalho) quanto os estudos (@estudo)
        itens_trabalho = self.db_gtd.listar_itens(contexto="@trabalho")
        itens_estudo = self.db_gtd.listar_itens(contexto="@estudo")
        self.assertEqual(len(itens_trabalho), 1)
        self.assertGreaterEqual(len(itens_estudo), 3)


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    unittest.main()
