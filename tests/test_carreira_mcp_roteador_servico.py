"""Testes unitarios offline das ferramentas MCP, roteador de voz/texto e endpoints HTTP
para o modulo de Carreira (Issue #58).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

os.environ["NEXTOR_VOZ_SAIDA"] = "nenhuma"

from nextor import config, mcp_server, servico  # noqa: E402
from nextor.carreira import ArmazenamentoCarreira  # noqa: E402
from nextor.coach import ArmazenamentoCoach  # noqa: E402
from nextor.gtd.armazenamento import ArmazenamentoGTD  # noqa: E402
from nextor.gtd.configuracao import salvar_config  # noqa: E402
from nextor.roteador import rotear  # noqa: E402


def _proibir_rede(*_args, **_kwargs):
    raise AssertionError("Teste offline tentou acessar a rede.")


class TestCarreiraMCPRoteadorServico(unittest.TestCase):
    def setUp(self) -> None:
        self.p_rede = mock.patch("urllib.request.urlopen", side_effect=_proibir_rede)
        self.p_rede.start()

        self.tmp = tempfile.TemporaryDirectory()
        self.pasta = Path(self.tmp.name)
        self.token = "nxt_token_teste_carreira_0123456789"
        self.cfg_json = self.pasta / "config.json"

        self.env_old = os.environ.get("NEXTOR_GTD_CONFIG_JSON")
        os.environ["NEXTOR_GTD_CONFIG_JSON"] = str(self.cfg_json)

        self.patches = [
            mock.patch.object(config, "TOKEN", self.token),
            mock.patch.object(config, "CARREIRA_DIR", self.pasta),
            mock.patch.object(config, "CARREIRA_DB", self.pasta / "carreira.db"),
            mock.patch.object(config, "CARREIRA_CV_ARQUIVO", self.pasta / "curriculo.json"),
            mock.patch.object(config, "CARREIRA_VAGAS_API_URL", ""),
            mock.patch.object(config, "CARREIRA_FEEDS_VAGAS", ""),
            mock.patch.object(config, "CARREIRA_GUPY_API_URL", ""),
            mock.patch.object(config, "CARREIRA_GREENHOUSE_BOARD", ""),
            mock.patch.object(config, "CARREIRA_LEVER_SITE", ""),
            mock.patch.object(config, "CARREIRA_CANDIDATURA_WEBHOOK_URL", ""),
            mock.patch.object(config, "COACH_DB", self.pasta / "coach.db"),
            mock.patch.object(config, "GTD_DB", self.pasta / "gtd.db", create=True),
            mock.patch.object(config, "LOG_COMANDOS", self.pasta / "comandos.log"),
            mock.patch("nextor.coach.trilhas._obter_pasta_usuario", return_value=self.pasta / "trilhas"),
        ]
        (self.pasta / "trilhas").mkdir(parents=True, exist_ok=True)
        for p in self.patches:
            p.start()

        self.db_carreira = ArmazenamentoCarreira(self.pasta / "carreira.db")
        self.db_coach = ArmazenamentoCoach(self.pasta / "coach.db")
        self.db_gtd = ArmazenamentoGTD(self.pasta / "gtd.db")
        self.client = servico.app.test_client()
        self.headers = {"X-Nextor-Token": self.token, "Content-Type": "application/json"}

    def tearDown(self) -> None:
        for p in reversed(self.patches):
            p.stop()
        if self.env_old is None:
            os.environ.pop("NEXTOR_GTD_CONFIG_JSON", None)
        else:
            os.environ["NEXTOR_GTD_CONFIG_JSON"] = self.env_old
        self.p_rede.stop()
        self.tmp.cleanup()

    def test_ferramentas_mcp_e_toggle_de_skill(self) -> None:
        # 1. Cadastra CV sem expor PII na resposta textual do MCP
        resp_cv = mcp_server.carreira_cadastrar_curriculo(
            titulo_profissional="Engenheiro Backend Python",
            resumo="Desenvolvimento de microsservicos Python com reducao de custos em 25%.",
            habilidades="Python, SQL, Docker",
            area="Backend",
            senioridade="pleno",
            nome_completo="Nome Privado Nao Exibir",
            contato_local="privado@example.com",
        )
        self.assertIn("Curriculo salvo localmente", resp_cv)
        self.assertNotIn("Nome Privado Nao Exibir", resp_cv)
        self.assertNotIn("privado@example.com", resp_cv)

        # 2. Importa vaga e busca
        resp_vaga = mcp_server.carreira_importar_vaga(
            titulo="Backend Python Pleno",
            empresa="CloudTech",
            plataforma="greenhouse",
            area="Backend",
            senioridade="pleno",
            requisitos="Python, SQL, Docker, Kubernetes",
            permite_candidatura_api=True,
        )
        self.assertIn("Vaga salva", resp_vaga)
        vagas = self.db_carreira.listar_vagas()
        vaga_id = vagas[0].id

        resp_busca = mcp_server.carreira_buscar_vagas(area="Backend")
        self.assertIn("CloudTech", resp_busca)
        self.assertIn("75.0%", resp_busca)

        # 3. Sugere melhorias e gera versao para vaga
        resp_melh = mcp_server.carreira_sugerir_melhorias(vaga_id=vaga_id, usar_ia=False)
        self.assertIn("Pontuacao ATS:", resp_melh)
        self.assertIn("Kubernetes", resp_melh)

        resp_ver = mcp_server.carreira_gerar_versao_vaga(vaga_id=vaga_id)
        self.assertIn("Versao adaptada gerada", resp_ver)

        # 4. Prepara e confirma candidatura via MCP
        resp_prep = mcp_server.carreira_preparar_candidatura(vaga_id=vaga_id)
        self.assertIn("Nada foi enviado ainda", resp_prep)
        pend = self.db_carreira.obter_ultima_candidatura_pendente()
        self.assertIsNotNone(pend)
        assert pend is not None

        # Tentar com confirmar=False falha
        negado = mcp_server.carreira_confirmar_candidatura(pend.id, pend.codigo_confirmacao, confirmar=False)
        self.assertIn("Candidatura nao enviada", negado)

        # Com confirmar=True e codigo exato funciona
        confirmado = mcp_server.carreira_confirmar_candidatura(pend.id, pend.codigo_confirmacao, confirmar=True)
        self.assertIn("confirmada e registrada", confirmado)

        resp_lista = mcp_server.carreira_listar_candidaturas()
        self.assertIn("enviada", resp_lista)

        # 5. Gera trilha de melhoria no Coach
        resp_trilha = mcp_server.carreira_trilha_melhoria(vagas_ids=vaga_id)
        self.assertIn("Kubernetes", resp_trilha)
        self.assertIn("Coach", resp_trilha)

        # 6. Desligar skill 'carreira' remove todas as ferramentas carreira_* do servidor MCP
        salvar_config({"skills": {"carreira": False}})
        expostas = set(mcp_server.ferramentas_expostas())
        self.assertFalse(any(n.startswith("carreira_") for n in expostas))

    def test_roteador_voz_e_texto_exige_codigo_de_confirmacao(self) -> None:
        mcp_server.carreira_cadastrar_curriculo(
            titulo_profissional="Dev Python",
            resumo="APIs em Python e SQL.",
            habilidades="Python, SQL",
        )
        mcp_server.carreira_importar_vaga(
            titulo="Python Developer",
            empresa="OpenAPI Corp",
            plataforma="lever",
            area="Python",
            requisitos="Python, SQL, Redis",
            permite_candidatura_api=True,
        )
        vaga_id = self.db_carreira.listar_vagas()[0].id

        r_melh = rotear("sugerir melhorias no meu curriculo")
        self.assertEqual(r_melh["intencao"], "carreira_melhorias_cv")
        self.assertIn("Pontuacao ATS", r_melh["resposta"])

        r_vagas = rotear("buscar vagas de Python")
        self.assertEqual(r_vagas["intencao"], "carreira_buscar_vagas")
        self.assertIn("OpenAPI Corp", r_vagas["resposta"])

        r_prep = rotear(f"preparar candidatura para vaga {vaga_id}")
        self.assertEqual(r_prep["intencao"], "carreira_preparar_candidatura")
        self.assertIn("Nada foi enviado ainda", r_prep["resposta"])

        # Dizer apenas 'confirmar candidatura' sem o codigo NAO envia!
        r_sem_cod = rotear("confirmar candidatura")
        self.assertEqual(r_sem_cod["intencao"], "carreira_confirmar_candidatura")
        self.assertIn("informe explicitamente o codigo", r_sem_cod["resposta"])
        pend = self.db_carreira.obter_ultima_candidatura_pendente()
        self.assertIsNotNone(pend)
        assert pend is not None
        self.assertEqual(pend.estado, "aguardando_confirmacao")

        # Informando o codigo exato confirma
        r_com_cod = rotear(f"confirmar candidatura {pend.codigo_confirmacao}")
        self.assertEqual(r_com_cod["intencao"], "carreira_confirmar_candidatura")
        self.assertIn("confirmada e registrada", r_com_cod["resposta"])

        r_trilha = rotear("o que aprender para melhorar meu curriculo")
        self.assertEqual(r_trilha["intencao"], "carreira_trilha_melhoria")
        self.assertIn("Redis", r_trilha["resposta"])

        r_cands = rotear("minhas candidaturas")
        self.assertEqual(r_cands["intencao"], "carreira_listar_candidaturas")
        self.assertIn("OpenAPI Corp", r_cands["resposta"])

    def test_endpoints_http_autenticacao_privacidade_e_confirmacao(self) -> None:
        # 1. Bloqueia sem token ou com token na query string
        self.assertEqual(self.client.get("/carreira/curriculos").status_code, 401)
        self.assertEqual(self.client.get(f"/carreira/curriculos?token={self.token}").status_code, 401)

        # 2. POST /carreira/curriculos mascara PII na resposta por padrao
        resp_cv = self.client.post(
            "/carreira/curriculos",
            headers=self.headers,
            data=json.dumps(
                {
                    "titulo_profissional": "Engenheiro Backend",
                    "resumo": "Projetou servicos escalaveis reduzindo tempo de build em 50%.",
                    "habilidades": ["Python", "PostgreSQL", "Docker"],
                    "nome_completo": "Fulano Secreto",
                    "contato_local": "fulano.secreto@example.com",
                }
            ),
        )
        self.assertEqual(resp_cv.status_code, 201)
        corpo_cv = resp_cv.get_data(as_text=True)
        self.assertNotIn("Fulano Secreto", corpo_cv)
        self.assertNotIn("fulano.secreto@example.com", corpo_cv)

        resp_atual = self.client.get("/carreira/curriculos/atual", headers=self.headers)
        self.assertEqual(resp_atual.status_code, 200)
        self.assertNotIn("Fulano Secreto", resp_atual.get_data(as_text=True))

        # 3. POST e GET /carreira/vagas
        resp_vaga = self.client.post(
            "/carreira/vagas",
            headers=self.headers,
            data=json.dumps(
                {
                    "titulo": "Senior Python Engineer",
                    "empresa": "Infra Labs",
                    "plataforma": "greenhouse",
                    "area": "Backend",
                    "requisitos": ["Python", "PostgreSQL", "Kubernetes", "Kafka"],
                    "permite_candidatura_api": True,
                }
            ),
        )
        self.assertEqual(resp_vaga.status_code, 201)
        vaga_id = resp_vaga.get_json()["vaga"]["id"]

        resp_busca = self.client.get("/carreira/vagas?area=Python", headers=self.headers)
        self.assertEqual(resp_busca.status_code, 200)
        self.assertEqual(resp_busca.get_json()["total"], 1)

        # 4. POST /carreira/curriculos/melhorias e /carreira/curriculos/versao-vaga
        resp_melh = self.client.post(
            "/carreira/curriculos/melhorias",
            headers=self.headers,
            data=json.dumps({"vaga_id": vaga_id, "usar_ia": False}),
        )
        self.assertEqual(resp_melh.status_code, 200)
        self.assertIn("Kubernetes", resp_melh.get_json()["sugestoes"]["palavras_chave_faltantes"])

        resp_ver = self.client.post(
            "/carreira/curriculos/versao-vaga",
            headers=self.headers,
            data=json.dumps({"vaga_id": vaga_id}),
        )
        self.assertEqual(resp_ver.status_code, 201)

        # 5. POST /carreira/candidaturas -> 201 aguardando_confirmacao
        resp_cand = self.client.post(
            "/carreira/candidaturas",
            headers=self.headers,
            data=json.dumps({"vaga_id": vaga_id}),
        )
        self.assertEqual(resp_cand.status_code, 201)
        dados_cand = resp_cand.get_json()
        self.assertFalse(dados_cand["enviada"])
        cid = dados_cand["candidatura"]["id"]
        cod = dados_cand["resumo_confirmacao"]["codigo_confirmacao"]

        # Sem confirmado=True -> 403
        r_403_a = self.client.post(
            f"/carreira/candidaturas/{cid}/confirmar",
            headers=self.headers,
            data=json.dumps({"codigo_confirmacao": cod, "confirmado": False}),
        )
        self.assertEqual(r_403_a.status_code, 403)

        # Com codigo invalido -> 403
        r_403_b = self.client.post(
            f"/carreira/candidaturas/{cid}/confirmar",
            headers=self.headers,
            data=json.dumps({"codigo_confirmacao": "conf-invalido", "confirmado": True}),
        )
        self.assertEqual(r_403_b.status_code, 403)

        # Tentar PATCH para 'enviada' sem confirmar -> 403
        r_403_patch = self.client.patch(
            f"/carreira/candidaturas/{cid}",
            headers=self.headers,
            data=json.dumps({"estado": "enviada"}),
        )
        self.assertEqual(r_403_patch.status_code, 403)

        # Com confirmacao valida -> 200
        r_ok = self.client.post(
            f"/carreira/candidaturas/{cid}/confirmar",
            headers=self.headers,
            data=json.dumps({"codigo_confirmacao": cod, "confirmado": True}),
        )
        self.assertEqual(r_ok.status_code, 200)
        self.assertTrue(r_ok.get_json()["enviada"])

        # GET /carreira/candidaturas?historico=true
        r_hist = self.client.get("/carreira/candidaturas?historico=true", headers=self.headers)
        self.assertEqual(r_hist.status_code, 200)
        self.assertEqual(len(r_hist.get_json()["historico_envios"]), 1)

        # 6. GET /carreira/lacunas e POST /carreira/trilha-melhoria
        r_lac = self.client.get("/carreira/lacunas", headers=self.headers)
        self.assertEqual(r_lac.status_code, 200)
        self.assertGreaterEqual(len(r_lac.get_json()["lacunas"]), 2)

        r_trilha = self.client.post(
            "/carreira/trilha-melhoria",
            headers=self.headers,
            data=json.dumps({"dias_semana": 4, "minutos_dia": 30}),
        )
        self.assertEqual(r_trilha.status_code, 201)
        self.assertIsNotNone(r_trilha.get_json()["plano"])


if __name__ == "__main__":
    unittest.main()
