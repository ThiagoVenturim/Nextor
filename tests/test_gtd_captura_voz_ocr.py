"""Testes unitarios offline da captura por voz, foto (OCR) e organizacao automatica (Issue #50).

Sem rede, sem chamada a API externa, sem audio fisico.
Cobre:
1) Captura por voz ("Anota: comprar caderno", "tenho prova quinta"), limpeza de prefixos,
   reuso da transcricao offline e integracao com o roteador de voz;
2) Captura por foto / OCR de listas de tarefas: separacao de itens, lote pendente de confirmacao,
   confirmacao (total, parcial ou com ajustes), cancelamento e comportamento seguro sem quebrar
   quando nenhum provedor OCR esta configurado;
3) Organizacao automatica ("organizar_inbox"): sugestao de contexto (@faculdade, @casa,
   @trabalho, @academia, @leitura, @estudo), prazo relativo/dia da semana, projeto ativo e
   coluna do metodo de produtividade ativo (GTD, PARA, Eisenhower, Kanban), aceitando ou ajustando;
4) Endpoints HTTP do PWA (/gtd/capturar/voz, /gtd/capturar/ocr, /gtd/capturar/ocr/confirmar,
   /gtd/capturar/ocr/cancelar, /gtd/organizar) com autenticacao estrita por header;
5) Canais (foto e voz pelo Telegram e pelo WhatsApp viram itens com confirmacao) e ferramentas MCP.
"""
from __future__ import annotations

import base64
from datetime import date
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

os.environ["NEXTOR_VOZ_SAIDA"] = "nenhuma"

from nextor import config, mcp_server, roteador, servico, telegram_bot
from nextor.gtd import (
    ArmazenamentoGTD,
    Projeto,
    aplicar_organizacao_item,
    capturar_por_voz,
    confirmar_lote_ocr,
    descartar_lote_ocr,
    extrair_lista_de_foto,
    extrair_prazo_de_texto,
    inferir_contexto,
    limpar_frase_voz,
    limpar_lotes_ocr_pendentes,
    obter_lote_ocr_pendente,
    separar_itens_lista_ocr,
    status_ocr,
    sugerir_organizacao,
)
from nextor.gtd.configuracao import salvar_config
from nextor.notificacoes.whatsapp import processar_mensagem_whatsapp


class BaseCapturaTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.base_dir = Path(self.tmp.name)
        self.caminho_db = self.base_dir / "teste_captura_gtd.db"
        self.caminho_cfg = self.base_dir / "config.json"
        self.caminho_notas = self.base_dir / "anotacoes.md"
        self.token_mestre = "nxt_token_mestre_captura_1234567890"

        self.env_cfg_antigo = os.environ.get("NEXTOR_GTD_CONFIG_JSON")
        os.environ["NEXTOR_GTD_CONFIG_JSON"] = str(self.caminho_cfg)

        self.patch_db = mock.patch.object(config, "GTD_DB", self.caminho_db)
        self.patch_token = mock.patch.object(config, "TOKEN", self.token_mestre)
        self.patch_notas = mock.patch.object(config, "ANOTACOES", self.caminho_notas)
        self.patch_db.start()
        self.patch_token.start()
        self.patch_notas.start()

        limpar_lotes_ocr_pendentes()
        self.banco = ArmazenamentoGTD(self.caminho_db)
        self.client = servico.app.test_client()
        self.headers = {"X-Nextor-Token": self.token_mestre}

    def tearDown(self) -> None:
        limpar_lotes_ocr_pendentes()
        self.patch_notas.stop()
        self.patch_token.stop()
        self.patch_db.stop()
        if self.env_cfg_antigo is None:
            os.environ.pop("NEXTOR_GTD_CONFIG_JSON", None)
        else:
            os.environ["NEXTOR_GTD_CONFIG_JSON"] = self.env_cfg_antigo
        self.tmp.cleanup()


class TestCapturaPorVozEInferencia(BaseCapturaTestCase):
    def test_limpar_frase_voz_e_inferir_contexto(self) -> None:
        self.assertEqual(limpar_frase_voz("Anota: comprar caderno"), "comprar caderno")
        self.assertEqual(limpar_frase_voz("ei Nextor, anota tarefa estudar calculo"), "estudar calculo")
        self.assertEqual(inferir_contexto("comprar caderno para aula"), "@faculdade")
        self.assertEqual(inferir_contexto("tenho prova quinta"), "@faculdade")
        self.assertEqual(inferir_contexto("comprar leite no supermercado"), "@casa")
        self.assertEqual(inferir_contexto("enviar relatorio para o cliente"), "@trabalho")
        self.assertEqual(inferir_contexto("treino de musculacao e cardio"), "@academia")
        self.assertEqual(inferir_contexto("ler capitulo 3 do livro"), "@leitura")

    def test_extrair_prazo_de_frases_naturais(self) -> None:
        # Segunda-feira, 2026-11-30
        ref = date(2026, 11, 30)
        self.assertEqual(extrair_prazo_de_texto("tenho prova quinta", referencia=ref), "2026-12-03")
        self.assertEqual(extrair_prazo_de_texto("pagar conta amanha", referencia=ref), "2026-12-01")
        self.assertEqual(extrair_prazo_de_texto("entregar relatorio hoje", referencia=ref), "2026-11-30")
        self.assertEqual(extrair_prazo_de_texto("apresentar seminario 15/12/2026", referencia=ref), "2026-12-15")
        self.assertEqual(extrair_prazo_de_texto("meta 2026-12-20", referencia=ref), "2026-12-20")

    def test_capturar_por_voz_frases_da_issue(self) -> None:
        ref = date(2026, 11, 30)
        r1 = capturar_por_voz(texto="Anota: comprar caderno", db=self.banco, referencia_data=ref)
        self.assertTrue(r1["ok"])
        self.assertEqual(r1["item"]["titulo"], "comprar caderno")
        self.assertEqual(r1["item"]["estado"], "inbox")
        self.assertEqual(r1["item"]["contexto"], "@faculdade")

        r2 = capturar_por_voz(texto="tenho prova quinta", db=self.banco, referencia_data=ref)
        self.assertTrue(r2["ok"])
        self.assertEqual(r2["item"]["titulo"], "tenho prova quinta")
        self.assertEqual(r2["item"]["contexto"], "@faculdade")
        self.assertEqual(r2["item"]["prazo"], "2026-12-03")
        self.assertEqual(r2["sugestao"]["prazo"], "2026-12-03")

        itens = self.banco.listar_itens(estado="inbox")
        self.assertEqual(len(itens), 2)

    def test_capturar_por_voz_com_audio_e_stt_plugavel(self) -> None:
        res = capturar_por_voz(
            audio_bytes=b"RIFF_fake_audio",
            stt_fn=lambda **kw: "Anota: treinar perna na academia amanha",
            db=self.banco,
            referencia_data=date(2026, 11, 30),
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["item"]["titulo"], "treinar perna na academia amanha")
        self.assertEqual(res["item"]["contexto"], "@academia")
        self.assertEqual(res["item"]["prazo"], "2026-12-01")

    def test_roteador_de_voz_integra_com_inbox_gtd(self) -> None:
        r1 = roteador.rotear("Anota: comprar caderno")
        self.assertEqual(r1["intencao"], "anotar")
        self.assertIn("comprar caderno", r1["resposta"])

        r2 = roteador.rotear("tenho prova quinta")
        self.assertEqual(r2["intencao"], "gtd_capturar")
        self.assertIn("tenho prova quinta", r2["resposta"])
        self.assertIn("@faculdade", r2["resposta"])

        titulos = [i.titulo for i in self.banco.listar_itens(estado="inbox")]
        self.assertIn("comprar caderno", titulos)
        self.assertIn("tenho prova quinta", titulos)


class TestOrganizacaoAutomaticaPorMetodo(BaseCapturaTestCase):
    def test_sugere_projeto_ativo_e_metodos_intercambiaveis(self) -> None:
        proj = Projeto(nome="Artigo Direito Digital", descricao="Paper da faculdade")
        self.banco.salvar_projeto(proj)
        ref = date(2026, 11, 30)

        # 1. Metodo GTD
        salvar_config({"metodo_ativo": "gtd"})
        sug_gtd = sugerir_organizacao(
            "Revisar citacoes do Artigo Direito Digital ate quinta",
            db=self.banco,
            referencia_data=ref,
        )
        self.assertEqual(sug_gtd["contexto"], "@faculdade")
        self.assertEqual(sug_gtd["prazo"], "2026-12-03")
        self.assertEqual(sug_gtd["projeto_id"], proj.id)
        self.assertEqual(sug_gtd["metodo"], "gtd")
        self.assertEqual(sug_gtd["coluna_sugerida"], "proxima")

        # 2. Metodo Eisenhower (urgente + importante -> fazer Q1)
        salvar_config({"metodo_ativo": "eisenhower"})
        sug_eis = sugerir_organizacao(
            "Entregar prova da faculdade hoje",
            db=self.banco,
            referencia_data=ref,
        )
        self.assertEqual(sug_eis["metodo"], "eisenhower")
        self.assertEqual(sug_eis["coluna_sugerida"], "fazer")
        self.assertTrue(sug_eis["metadados_sugeridos"]["urgente"])
        self.assertTrue(sug_eis["metadados_sugeridos"]["importante"])

        # 3. Metodo P.A.R.A. (vinculado a projeto -> balde projetos; leitura -> recursos)
        salvar_config({"metodo_ativo": "para"})
        sug_para_proj = sugerir_organizacao(
            "Escrever conclusao do Artigo Direito Digital",
            db=self.banco,
            referencia_data=ref,
        )
        self.assertEqual(sug_para_proj["metodo"], "para")
        self.assertEqual(sug_para_proj["coluna_sugerida"], "projetos")

        sug_para_rec = sugerir_organizacao("Ler livro de arquitetura de software", db=self.banco)
        self.assertEqual(sug_para_rec["coluna_sugerida"], "recursos")

        # 4. Metodo Kanban
        salvar_config({"metodo_ativo": "kanban"})
        sug_kb = sugerir_organizacao("Arrumar cozinha em casa", db=self.banco)
        self.assertEqual(sug_kb["metodo"], "kanban")
        self.assertEqual(sug_kb["coluna_sugerida"], "a_fazer")

    def test_aceitar_ou_ajustar_sugestao_no_item(self) -> None:
        salvar_config({"metodo_ativo": "eisenhower"})
        cap = capturar_por_voz(
            texto="Preparar relatorio do cliente para reuniao",
            db=self.banco,
            referencia_data=date(2026, 11, 30),
        )
        item_id = cap["item"]["id"]

        # Aceita a sugestao automatica
        res_aceite = aplicar_organizacao_item(item_id, aceitar_sugestao=True, db=self.banco)
        self.assertTrue(res_aceite["ok"])
        self.assertEqual(res_aceite["item"]["contexto"], "@trabalho")
        self.assertEqual(res_aceite["item"]["estado"], "proxima")
        self.assertIn(res_aceite["coluna"], ("fazer", "agendar"))

        # Ajusta manualmente contexto, prazo e quadrante
        res_ajuste = aplicar_organizacao_item(
            item_id,
            aceitar_sugestao=False,
            contexto="@casa",
            prazo="2026-12-10",
            coluna="delegar",
            db=self.banco,
        )
        self.assertEqual(res_ajuste["item"]["contexto"], "@casa")
        self.assertEqual(res_ajuste["item"]["prazo"], "2026-12-10")
        self.assertEqual(res_ajuste["coluna"], "delegar")


class TestCapturaPorFotoOCR(BaseCapturaTestCase):
    def test_separar_itens_lista_ocr(self) -> None:
        texto_bruto = """
        Lista de Tarefas:
        - [ ] Comprar caderno de calculo
        - [x] Tarefa ja feita no papel
        1) Tenho prova quinta
        2. Pagar conta de luz amanha
        * Ler artigo sobre redes neurais
        """
        itens = separar_itens_lista_ocr(texto_bruto)
        self.assertEqual(
            itens,
            [
                "Comprar caderno de calculo",
                "Tenho prova quinta",
                "Pagar conta de luz amanha",
                "Ler artigo sobre redes neurais",
            ],
        )

    def test_sem_ocr_configurado_avisa_sem_quebrar(self) -> None:
        with mock.patch.dict(os.environ, {"NEXTOR_OCR_PROVEDOR": "nenhum"}):
            st = status_ocr()
            self.assertFalse(st["configurado"])
            self.assertIn("OCR", st["aviso"])

            res = extrair_lista_de_foto(imagem_bytes=b"bytes_ficticios_png", db=self.banco)
            self.assertFalse(res["ok"])
            self.assertEqual(res["erro"], "ocr_nao_configurado")
            self.assertIn("OCR", res["aviso"])
            self.assertEqual(res["itens"], [])
            # Nada foi salvo no banco
            self.assertEqual(len(self.banco.listar_itens()), 0)

    def test_fluxo_ocr_pede_confirmacao_antes_de_salvar(self) -> None:
        texto_lista = (
            "- Comprar caderno novo\n"
            "- Tenho prova quinta\n"
            "- Comprar cafe e leite no mercado\n"
        )
        res = extrair_lista_de_foto(
            imagem_bytes=b"fake_image_bytes",
            ocr_fn=lambda _b: texto_lista,
            db=self.banco,
            referencia_data=date(2026, 11, 30),
        )
        self.assertTrue(res["ok"])
        self.assertTrue(res["requer_confirmacao"])
        self.assertEqual(res["total_itens"], 3)
        self.assertEqual(res["itens"][0]["contexto"], "@faculdade")
        self.assertEqual(res["itens"][1]["prazo"], "2026-12-03")
        self.assertEqual(res["itens"][2]["contexto"], "@casa")

        # Antes da confirmacao, o inbox continua vazio!
        self.assertEqual(len(self.banco.listar_itens(estado="inbox")), 0)
        self.assertIsNotNone(obter_lote_ocr_pendente(res["lote_id"]))

        # Confirma salvando no inbox
        conf = confirmar_lote_ocr(lote_id=res["lote_id"], db=self.banco)
        self.assertTrue(conf["ok"])
        self.assertEqual(conf["total_salvos"], 3)
        self.assertIsNone(obter_lote_ocr_pendente(res["lote_id"]))

        itens_inbox = self.banco.listar_itens(estado="inbox")
        self.assertEqual(len(itens_inbox), 3)

    def test_cancelar_lote_ocr_nao_salva_nada(self) -> None:
        res = extrair_lista_de_foto(
            imagem_bytes=b"fake_image_bytes",
            ocr_fn=lambda _b: "1. Comprar livro\n2. Treinar academia",
            db=self.banco,
        )
        self.assertTrue(res["ok"])
        canc = descartar_lote_ocr(res["lote_id"])
        self.assertTrue(canc["ok"])
        self.assertEqual(canc["descartados"], 2)
        self.assertEqual(len(self.banco.listar_itens()), 0)


class TestEndpointsHTTPCaptura(BaseCapturaTestCase):
    def test_endpoints_exigem_token_no_header(self) -> None:
        rotas = [
            ("POST", "/gtd/capturar/voz"),
            ("GET", "/gtd/capturar/ocr/status"),
            ("POST", "/gtd/capturar/ocr"),
            ("POST", "/gtd/capturar/ocr/confirmar"),
            ("POST", "/gtd/capturar/ocr/cancelar"),
            ("POST", "/gtd/organizar"),
        ]
        for metodo, rota in rotas:
            res = self.client.get(rota) if metodo == "GET" else self.client.post(rota, json={})
            self.assertEqual(res.status_code, 401, rota)

    def test_fluxo_http_voz_ocr_e_organizar(self) -> None:
        # 1. Captura por voz via HTTP
        res_voz = self.client.post(
            "/gtd/capturar/voz",
            headers=self.headers,
            json={"texto": "Anota: comprar caderno para a faculdade"},
        )
        self.assertEqual(res_voz.status_code, 200)
        dados_voz = res_voz.get_json()
        self.assertTrue(dados_voz["ok"])
        self.assertEqual(dados_voz["item"]["contexto"], "@faculdade")
        item_id = dados_voz["item"]["id"]

        # 2. Organizar item aceitando sugestao
        res_org = self.client.post(
            "/gtd/organizar",
            headers=self.headers,
            json={"item_id": item_id, "aplicar": True, "aceitar_sugestao": True},
        )
        self.assertEqual(res_org.status_code, 200)
        self.assertEqual(res_org.get_json()["item"]["estado"], "proxima")

        # 3. Previa de OCR via HTTP e confirmacao com edicao
        img_b64 = base64.b64encode(b"fake_png_bytes").decode("ascii")
        with mock.patch.dict(os.environ, {"NEXTOR_OCR_PROVEDOR": "stub"}):
            res_ocr = self.client.post(
                "/gtd/capturar/ocr",
                headers=self.headers,
                json={"imagem_base64": img_b64},
            )
        self.assertEqual(res_ocr.status_code, 200)
        lote = res_ocr.get_json()
        self.assertTrue(lote["ok"])
        self.assertEqual(lote["total_itens"], 3)

        # Ajusta o primeiro item e desmarca os outros
        itens_ajustados = [
            {
                "titulo": "Comprar caderno de calculo II",
                "contexto": "@faculdade",
                "prazo": "2026-12-05",
                "selecionado": True,
            },
            {"titulo": "Ignorar", "selecionado": False},
        ]
        res_conf = self.client.post(
            "/gtd/capturar/ocr/confirmar",
            headers=self.headers,
            json={"lote_id": lote["lote_id"], "itens": itens_ajustados},
        )
        self.assertEqual(res_conf.status_code, 200)
        dados_conf = res_conf.get_json()
        self.assertEqual(dados_conf["total_salvos"], 1)
        self.assertEqual(dados_conf["itens_salvos"][0]["titulo"], "Comprar caderno de calculo II")
        self.assertEqual(dados_conf["itens_salvos"][0]["prazo"], "2026-12-05")


class TestCanaisTelegramWhatsAppEMCP(BaseCapturaTestCase):
    def test_foto_no_telegram_gera_itens_e_confirma(self) -> None:
        dono_id = "555666"
        with mock.patch.dict(
            os.environ,
            {"TELEGRAM_USUARIOS_AUTORIZADOS": dono_id, "TELEGRAM_DONO_CHAT_ID": dono_id},
        ), mock.patch.object(config, "TELEGRAM_DONO_CHAT_ID", dono_id):
            update_foto = {
                "message": {
                    "from": {"id": int(dono_id)},
                    "chat": {"id": int(dono_id)},
                    "photo": [
                        {"file_id": "foto_pequena", "width": 90},
                        {"file_id": "foto_grande", "width": 800},
                    ],
                }
            }
            res_foto = telegram_bot.processar_update(
                update_foto,
                enviar_resposta=False,
                baixador_foto=lambda fid, _tk: b"bytes_da_foto_" + fid.encode("utf-8"),
                ocr_fn=lambda _b: "- Estudar direito civil\n- Comprar arroz no mercado",
            )
            self.assertTrue(res_foto["ok"])
            self.assertTrue(res_foto["eh_foto"])
            self.assertIn("Encontrei 2 item(ns)", res_foto["resposta"])
            self.assertEqual(len(self.banco.listar_itens(estado="inbox")), 0)

            # Confirma pelo comando /confirmar_ocr no Telegram
            resp_cmd = telegram_bot.tratar_comando("/confirmar_ocr", "")
            self.assertIn("2 item(ns) adicionados ao inbox", resp_cmd)
            self.assertEqual(len(self.banco.listar_itens(estado="inbox")), 2)

    def test_foto_e_voz_no_whatsapp_viram_itens(self) -> None:
        numero_dono = "5511988887777"
        with mock.patch.dict(os.environ, {"WHATSAPP_DESTINATARIO": numero_dono}):
            # 1. Envia foto pelo WhatsApp
            payload_foto = {
                "message": {
                    "from": numero_dono,
                    "type": "image",
                    "image": {"id": "media_img_1"},
                }
            }
            res_img = processar_mensagem_whatsapp(
                payload_foto,
                baixador_midia=lambda _mid, _tk: b"bytes_lista_whatsapp",
                ocr_fn=lambda _b: "1. Pagar aluguel de casa\n2. Treinar costas na academia",
            )
            self.assertTrue(res_img["ok"])
            self.assertEqual(res_img["tipo"], "foto_ocr")
            self.assertEqual(len(res_img["itens"]), 2)
            self.assertEqual(len(self.banco.listar_itens(estado="inbox")), 0)

            # 2. Envia "confirmar" pelo WhatsApp
            payload_conf = {
                "message": {
                    "from": numero_dono,
                    "type": "text",
                    "text": {"body": "confirmar"},
                }
            }
            res_conf = processar_mensagem_whatsapp(payload_conf)
            self.assertTrue(res_conf["ok"])
            self.assertEqual(len(self.banco.listar_itens(estado="inbox")), 2)

            # 3. Envia nota de voz pelo WhatsApp
            payload_voz = {
                "message": {
                    "from": numero_dono,
                    "type": "audio",
                    "audio": {"id": "media_aud_1"},
                }
            }
            res_voz = processar_mensagem_whatsapp(
                payload_voz,
                baixador_midia=lambda _mid, _tk: b"bytes_audio_whatsapp",
                stt_fn=lambda **_kw: "tenho prova quinta",
            )
            self.assertTrue(res_voz["ok"])
            self.assertEqual(res_voz["item"]["contexto"], "@faculdade")
            self.assertEqual(len(self.banco.listar_itens(estado="inbox")), 3)

    def test_ferramentas_mcp_captura_voz_ocr_e_organizar(self) -> None:
        resp_voz = mcp_server.gtd_capturar_voz("Anota: comprar caderno")
        self.assertIn("comprar caderno", resp_voz)
        self.assertIn("@faculdade", resp_voz)

        resp_ocr = mcp_server.gtd_ocr_lista(texto_ocr="- Ler capitulo 4 do livro\n- Fazer cardio na academia")
        self.assertIn("Encontrei 2 item(ns)", resp_ocr)

        resp_conf = mcp_server.gtd_ocr_confirmar()
        self.assertIn("2 item(ns) adicionados ao inbox", resp_conf)

        itens = self.banco.listar_itens(estado="inbox")
        self.assertEqual(len(itens), 3)

        resp_org = mcp_server.gtd_organizar_item(itens[0].id[:6], aplicar=True)
        self.assertIn("Organizado:", resp_org)


if __name__ == "__main__":
    unittest.main()
