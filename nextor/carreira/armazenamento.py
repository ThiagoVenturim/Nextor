"""Persistencia local em SQLite para o modulo de carreira do Nextor (Issue #58).

Os dados do curriculo (CV), vagas salvas e historico de candidaturas ficam
estritamente no diretorio local do usuario (~/.nextor/carreira.db), nunca no
repositorio nem em logs.
"""
from contextlib import contextmanager
from datetime import datetime
import json
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional, Union
import uuid

from .. import config
from .modelos import Candidatura, CurriculoVersao, VagaEmprego


def _obter_caminho_padrao() -> Path:
    if hasattr(config, "CARREIRA_DB") and config.CARREIRA_DB:
        return Path(config.CARREIRA_DB).resolve()
    return (Path.home() / ".nextor" / "carreira.db").resolve()


class ArmazenamentoCarreira:
    """Gerencia banco SQLite local para curriculos versionados, vagas e candidaturas."""

    def __init__(self, caminho_db: Optional[Union[str, Path]] = None):
        self.caminho = Path(caminho_db).resolve() if caminho_db else _obter_caminho_padrao()
        self.caminho.parent.mkdir(parents=True, exist_ok=True)
        self._inicializar_banco()

    @contextmanager
    def _conexao(self):
        conn = sqlite3.connect(str(self.caminho))
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _inicializar_banco(self) -> None:
        with self._conexao() as conn:
            cur = conn.cursor()
            cur.execute("""
                CREATE TABLE IF NOT EXISTS curriculos (
                    id TEXT PRIMARY KEY,
                    titulo_profissional TEXT NOT NULL,
                    resumo TEXT DEFAULT '',
                    nome_completo TEXT DEFAULT '',
                    contato_local TEXT DEFAULT '',
                    localizacao TEXT DEFAULT '',
                    area TEXT DEFAULT '',
                    senioridade TEXT DEFAULT 'pleno',
                    habilidades_json TEXT DEFAULT '[]',
                    experiencias_json TEXT DEFAULT '[]',
                    formacoes_json TEXT DEFAULT '[]',
                    idiomas_json TEXT DEFAULT '[]',
                    certificacoes_json TEXT DEFAULT '[]',
                    links_json TEXT DEFAULT '[]',
                    versao_numero INTEGER DEFAULT 1,
                    rotulo_versao TEXT DEFAULT 'base',
                    vaga_alvo_id TEXT,
                    vaga_alvo_titulo TEXT DEFAULT '',
                    palavras_chave_ats_json TEXT DEFAULT '[]',
                    criado_em TEXT NOT NULL
                )
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS vagas (
                    id TEXT PRIMARY KEY,
                    titulo TEXT NOT NULL,
                    empresa TEXT NOT NULL,
                    plataforma TEXT DEFAULT 'api_publica',
                    area TEXT DEFAULT '',
                    senioridade TEXT DEFAULT 'qualquer',
                    localizacao TEXT DEFAULT 'Remoto',
                    modalidade TEXT DEFAULT 'remoto',
                    descricao TEXT DEFAULT '',
                    requisitos_json TEXT DEFAULT '[]',
                    diferenciais_json TEXT DEFAULT '[]',
                    url TEXT DEFAULT '',
                    permite_candidatura_api INTEGER DEFAULT 1,
                    faixa_salarial TEXT DEFAULT '',
                    publicada_em TEXT NOT NULL
                )
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS candidaturas (
                    id TEXT PRIMARY KEY,
                    vaga_id TEXT NOT NULL,
                    curriculo_id TEXT NOT NULL,
                    vaga_titulo TEXT DEFAULT '',
                    empresa TEXT DEFAULT '',
                    plataforma TEXT DEFAULT 'api_publica',
                    estado TEXT DEFAULT 'aguardando_confirmacao',
                    confirmada_pelo_usuario INTEGER DEFAULT 0,
                    codigo_confirmacao TEXT NOT NULL,
                    carta_apresentacao TEXT DEFAULT '',
                    notas TEXT DEFAULT '',
                    protocolo_envio TEXT DEFAULT '',
                    registro_envio_json TEXT DEFAULT '{}',
                    gtd_item_id TEXT,
                    criado_em TEXT NOT NULL,
                    confirmado_em TEXT,
                    atualizado_em TEXT
                )
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS historico_envios (
                    id TEXT PRIMARY KEY,
                    candidatura_id TEXT NOT NULL,
                    vaga_id TEXT NOT NULL,
                    curriculo_id TEXT NOT NULL,
                    versao_curriculo INTEGER DEFAULT 1,
                    rotulo_versao TEXT DEFAULT '',
                    plataforma TEXT DEFAULT '',
                    canal_envio TEXT DEFAULT '',
                    protocolo_envio TEXT DEFAULT '',
                    resumo_enviado_json TEXT DEFAULT '{}',
                    confirmado_em TEXT NOT NULL
                )
            """)
            cur.execute("CREATE INDEX IF NOT EXISTS idx_curriculos_versao ON curriculos(versao_numero DESC, criado_em DESC)")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_vagas_area ON vagas(area, senioridade)")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_candidaturas_estado ON candidaturas(estado, criado_em DESC)")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_historico_cand ON historico_envios(candidatura_id, confirmado_em DESC)")

    # ------------------------------------------------------------------
    # Curriculos e Versoes
    # ------------------------------------------------------------------

    def proximo_numero_versao(self) -> int:
        with self._conexao() as conn:
            cur = conn.execute("SELECT COALESCE(MAX(versao_numero), 0) AS max_v FROM curriculos")
            row = cur.fetchone()
            return int(row["max_v"] if row else 0) + 1

    def salvar_curriculo(self, cv: CurriculoVersao) -> CurriculoVersao:
        with self._conexao() as conn:
            conn.execute("""
                INSERT INTO curriculos (
                    id, titulo_profissional, resumo, nome_completo, contato_local,
                    localizacao, area, senioridade, habilidades_json, experiencias_json,
                    formacoes_json, idiomas_json, certificacoes_json, links_json,
                    versao_numero, rotulo_versao, vaga_alvo_id, vaga_alvo_titulo,
                    palavras_chave_ats_json, criado_em
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    titulo_profissional=excluded.titulo_profissional,
                    resumo=excluded.resumo,
                    nome_completo=excluded.nome_completo,
                    contato_local=excluded.contato_local,
                    localizacao=excluded.localizacao,
                    area=excluded.area,
                    senioridade=excluded.senioridade,
                    habilidades_json=excluded.habilidades_json,
                    experiencias_json=excluded.experiencias_json,
                    formacoes_json=excluded.formacoes_json,
                    idiomas_json=excluded.idiomas_json,
                    certificacoes_json=excluded.certificacoes_json,
                    links_json=excluded.links_json,
                    versao_numero=excluded.versao_numero,
                    rotulo_versao=excluded.rotulo_versao,
                    vaga_alvo_id=excluded.vaga_alvo_id,
                    vaga_alvo_titulo=excluded.vaga_alvo_titulo,
                    palavras_chave_ats_json=excluded.palavras_chave_ats_json
            """, (
                cv.id,
                cv.titulo_profissional,
                cv.resumo,
                cv.nome_completo,
                cv.contato_local,
                cv.localizacao,
                cv.area,
                cv.senioridade,
                json.dumps(cv.habilidades, ensure_ascii=False),
                json.dumps([e.to_dict() for e in cv.experiencias], ensure_ascii=False),
                json.dumps([f.to_dict() for f in cv.formacoes], ensure_ascii=False),
                json.dumps(cv.idiomas, ensure_ascii=False),
                json.dumps(cv.certificacoes, ensure_ascii=False),
                json.dumps(cv.links, ensure_ascii=False),
                cv.versao_numero,
                cv.rotulo_versao,
                cv.vaga_alvo_id,
                cv.vaga_alvo_titulo,
                json.dumps(cv.palavras_chave_ats, ensure_ascii=False),
                cv.criado_em,
            ))
        return self.obter_curriculo(cv.id) or cv

    def _row_para_curriculo(self, row: sqlite3.Row) -> CurriculoVersao:
        d = dict(row)
        mapa = {
            "habilidades_json": "habilidades",
            "experiencias_json": "experiencias",
            "formacoes_json": "formacoes",
            "idiomas_json": "idiomas",
            "certificacoes_json": "certificacoes",
            "links_json": "links",
            "palavras_chave_ats_json": "palavras_chave_ats",
        }
        for col_json, campo in mapa.items():
            raw = d.pop(col_json, "[]")
            try:
                d[campo] = json.loads(raw) if raw else []
            except Exception:
                d[campo] = []
        return CurriculoVersao.from_dict(d)

    def obter_curriculo(self, curriculo_id: str) -> Optional[CurriculoVersao]:
        with self._conexao() as conn:
            cur = conn.execute("SELECT * FROM curriculos WHERE id = ?", (curriculo_id,))
            row = cur.fetchone()
            return self._row_para_curriculo(row) if row else None

    def obter_curriculo_atual(self, apenas_base: bool = False) -> Optional[CurriculoVersao]:
        with self._conexao() as conn:
            if apenas_base:
                cur = conn.execute(
                    "SELECT * FROM curriculos WHERE vaga_alvo_id IS NULL OR vaga_alvo_id = '' "
                    "ORDER BY versao_numero DESC, criado_em DESC, rowid DESC LIMIT 1"
                )
            else:
                cur = conn.execute(
                    "SELECT * FROM curriculos ORDER BY versao_numero DESC, criado_em DESC, rowid DESC LIMIT 1"
                )
            row = cur.fetchone()
            return self._row_para_curriculo(row) if row else None

    def listar_curriculos(self, vaga_alvo_id: Optional[str] = None, limite: int = 50) -> List[CurriculoVersao]:
        with self._conexao() as conn:
            if vaga_alvo_id:
                cur = conn.execute(
                    "SELECT * FROM curriculos WHERE vaga_alvo_id = ? ORDER BY versao_numero DESC, criado_em DESC LIMIT ?",
                    (vaga_alvo_id, limite),
                )
            else:
                cur = conn.execute(
                    "SELECT * FROM curriculos ORDER BY versao_numero DESC, criado_em DESC, rowid DESC LIMIT ?",
                    (limite,),
                )
            return [self._row_para_curriculo(r) for r in cur.fetchall()]

    # ------------------------------------------------------------------
    # Vagas de Emprego
    # ------------------------------------------------------------------

    def salvar_vaga(self, vaga: VagaEmprego) -> VagaEmprego:
        with self._conexao() as conn:
            conn.execute("""
                INSERT INTO vagas (
                    id, titulo, empresa, plataforma, area, senioridade,
                    localizacao, modalidade, descricao, requisitos_json,
                    diferenciais_json, url, permite_candidatura_api,
                    faixa_salarial, publicada_em
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    titulo=excluded.titulo,
                    empresa=excluded.empresa,
                    plataforma=excluded.plataforma,
                    area=excluded.area,
                    senioridade=excluded.senioridade,
                    localizacao=excluded.localizacao,
                    modalidade=excluded.modalidade,
                    descricao=excluded.descricao,
                    requisitos_json=excluded.requisitos_json,
                    diferenciais_json=excluded.diferenciais_json,
                    url=excluded.url,
                    permite_candidatura_api=excluded.permite_candidatura_api,
                    faixa_salarial=excluded.faixa_salarial,
                    publicada_em=excluded.publicada_em
            """, (
                vaga.id,
                vaga.titulo,
                vaga.empresa,
                vaga.plataforma,
                vaga.area,
                vaga.senioridade,
                vaga.localizacao,
                vaga.modalidade,
                vaga.descricao,
                json.dumps(vaga.requisitos, ensure_ascii=False),
                json.dumps(vaga.diferenciais, ensure_ascii=False),
                vaga.url,
                1 if vaga.permite_candidatura_api else 0,
                vaga.faixa_salarial,
                vaga.publicada_em,
            ))
        return self.obter_vaga(vaga.id) or vaga

    def _row_para_vaga(self, row: sqlite3.Row) -> VagaEmprego:
        d = dict(row)
        for col, dest in (("requisitos_json", "requisitos"), ("diferenciais_json", "diferenciais")):
            raw = d.pop(col, "[]")
            try:
                d[dest] = json.loads(raw) if raw else []
            except Exception:
                d[dest] = []
        d["permite_candidatura_api"] = bool(d.get("permite_candidatura_api", 1))
        return VagaEmprego.from_dict(d)

    def obter_vaga(self, vaga_id: str) -> Optional[VagaEmprego]:
        with self._conexao() as conn:
            cur = conn.execute("SELECT * FROM vagas WHERE id = ?", (vaga_id,))
            row = cur.fetchone()
            return self._row_para_vaga(row) if row else None

    def listar_vagas(
        self,
        area: Optional[str] = None,
        senioridade: Optional[str] = None,
        localizacao: Optional[str] = None,
        plataforma: Optional[str] = None,
        limite: int = 50,
    ) -> List[VagaEmprego]:
        with self._conexao() as conn:
            query = "SELECT * FROM vagas WHERE 1=1"
            params: List[Union[str, int]] = []
            if area and area.strip():
                termo = f"%{area.strip().lower()}%"
                query += " AND (lower(area) LIKE ? OR lower(titulo) LIKE ? OR lower(descricao) LIKE ? OR lower(requisitos_json) LIKE ?)"
                params.extend([termo, termo, termo, termo])
            if senioridade and senioridade.strip() and senioridade.strip().lower() != "qualquer":
                query += " AND (lower(senioridade) = ? OR lower(senioridade) = 'qualquer')"
                params.append(senioridade.strip().lower())
            if localizacao and localizacao.strip():
                loc = f"%{localizacao.strip().lower()}%"
                query += " AND (lower(localizacao) LIKE ? OR lower(modalidade) LIKE ?)"
                params.extend([loc, loc])
            if plataforma and plataforma.strip():
                query += " AND lower(plataforma) = ?"
                params.append(plataforma.strip().lower())
            query += " ORDER BY publicada_em DESC, rowid DESC LIMIT ?"
            params.append(limite)
            cur = conn.execute(query, params)
            return [self._row_para_vaga(r) for r in cur.fetchall()]

    # ------------------------------------------------------------------
    # Candidaturas
    # ------------------------------------------------------------------

    def _row_para_candidatura(self, row: sqlite3.Row) -> Candidatura:
        d = dict(row)
        raw_reg = d.pop("registro_envio_json", "{}")
        try:
            d["registro_envio"] = json.loads(raw_reg) if raw_reg else {}
        except Exception:
            d["registro_envio"] = {}
        return Candidatura.from_dict(d)

    def salvar_candidatura(self, cand: Candidatura) -> Candidatura:
        cand.atualizado_em = datetime.now().isoformat(timespec="seconds")
        with self._conexao() as conn:
            conn.execute("""
                INSERT INTO candidaturas (
                    id, vaga_id, curriculo_id, vaga_titulo, empresa,
                    plataforma, estado, confirmada_pelo_usuario, codigo_confirmacao,
                    carta_apresentacao, notas, protocolo_envio, registro_envio_json,
                    gtd_item_id, criado_em, confirmado_em, atualizado_em
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    vaga_id=excluded.vaga_id,
                    curriculo_id=excluded.curriculo_id,
                    vaga_titulo=excluded.vaga_titulo,
                    empresa=excluded.empresa,
                    plataforma=excluded.plataforma,
                    estado=excluded.estado,
                    confirmada_pelo_usuario=excluded.confirmada_pelo_usuario,
                    codigo_confirmacao=excluded.codigo_confirmacao,
                    carta_apresentacao=excluded.carta_apresentacao,
                    notas=excluded.notas,
                    protocolo_envio=excluded.protocolo_envio,
                    registro_envio_json=excluded.registro_envio_json,
                    gtd_item_id=excluded.gtd_item_id,
                    confirmado_em=excluded.confirmado_em,
                    atualizado_em=excluded.atualizado_em
            """, (
                cand.id,
                cand.vaga_id,
                cand.curriculo_id,
                cand.vaga_titulo,
                cand.empresa,
                cand.plataforma,
                cand.estado,
                1 if cand.confirmada_pelo_usuario else 0,
                cand.codigo_confirmacao,
                cand.carta_apresentacao,
                cand.notas,
                cand.protocolo_envio,
                json.dumps(cand.registro_envio or {}, ensure_ascii=False),
                cand.gtd_item_id,
                cand.criado_em,
                cand.confirmado_em,
                cand.atualizado_em,
            ))
        return self.obter_candidatura(cand.id) or cand

    def obter_candidatura(self, candidatura_id: str) -> Optional[Candidatura]:
        with self._conexao() as conn:
            cur = conn.execute("SELECT * FROM candidaturas WHERE id = ?", (candidatura_id,))
            row = cur.fetchone()
            return self._row_para_candidatura(row) if row else None

    def obter_ultima_candidatura_pendente(self) -> Optional[Candidatura]:
        with self._conexao() as conn:
            cur = conn.execute(
                "SELECT * FROM candidaturas WHERE estado = 'aguardando_confirmacao' "
                "ORDER BY criado_em DESC, rowid DESC LIMIT 1"
            )
            row = cur.fetchone()
            return self._row_para_candidatura(row) if row else None

    def listar_candidaturas(self, estado: Optional[str] = None, limite: int = 50) -> List[Candidatura]:
        with self._conexao() as conn:
            if estado and estado.strip():
                cur = conn.execute(
                    "SELECT * FROM candidaturas WHERE estado = ? ORDER BY criado_em DESC, rowid DESC LIMIT ?",
                    (estado.strip().lower(), limite),
                )
            else:
                cur = conn.execute(
                    "SELECT * FROM candidaturas ORDER BY criado_em DESC, rowid DESC LIMIT ?",
                    (limite,),
                )
            return [self._row_para_candidatura(r) for r in cur.fetchall()]

    def registrar_historico_envio(
        self,
        candidatura: Candidatura,
        versao_curriculo: int,
        rotulo_versao: str,
        canal_envio: str,
        resumo_enviado: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Grava registro imutavel de auditoria do que foi enviado apos confirmacao humana."""
        reg_id = f"env-{uuid.uuid4().hex[:10]}"
        carimbo = candidatura.confirmado_em or datetime.now().isoformat(timespec="seconds")
        with self._conexao() as conn:
            conn.execute(
                """
                INSERT INTO historico_envios (
                    id, candidatura_id, vaga_id, curriculo_id, versao_curriculo,
                    rotulo_versao, plataforma, canal_envio, protocolo_envio,
                    resumo_enviado_json, confirmado_em
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    reg_id,
                    candidatura.id,
                    candidatura.vaga_id,
                    candidatura.curriculo_id,
                    int(versao_curriculo or 1),
                    rotulo_versao,
                    candidatura.plataforma,
                    canal_envio,
                    candidatura.protocolo_envio,
                    json.dumps(resumo_enviado, ensure_ascii=False),
                    carimbo,
                ),
            )
        return {
            "id": reg_id,
            "candidatura_id": candidatura.id,
            "vaga_id": candidatura.vaga_id,
            "curriculo_id": candidatura.curriculo_id,
            "versao_curriculo": int(versao_curriculo or 1),
            "rotulo_versao": rotulo_versao,
            "plataforma": candidatura.plataforma,
            "canal_envio": canal_envio,
            "protocolo_envio": candidatura.protocolo_envio,
            "resumo_enviado": resumo_enviado,
            "confirmado_em": carimbo,
        }

    def listar_historico_envios(self, candidatura_id: Optional[str] = None, limite: int = 50) -> List[Dict[str, Any]]:
        with self._conexao() as conn:
            if candidatura_id:
                cur = conn.execute(
                    "SELECT * FROM historico_envios WHERE candidatura_id = ? ORDER BY confirmado_em DESC, rowid DESC LIMIT ?",
                    (candidatura_id, limite),
                )
            else:
                cur = conn.execute(
                    "SELECT * FROM historico_envios ORDER BY confirmado_em DESC, rowid DESC LIMIT ?",
                    (limite,),
                )
            saida: List[Dict[str, Any]] = []
            for r in cur.fetchall():
                d = dict(r)
                raw = d.pop("resumo_enviado_json", "{}")
                try:
                    d["resumo_enviado"] = json.loads(raw) if raw else {}
                except Exception:
                    d["resumo_enviado"] = {}
                saida.append(d)
            return saida
