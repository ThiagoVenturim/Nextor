"""Modelos de dados para o modulo de carreira do Nextor (Issue #58):
curriculo versionado, vagas, candidaturas com confirmacao humana e lacunas de estudo.
"""
from dataclasses import asdict, dataclass, field
from datetime import datetime
import json
import re
from typing import Any, Dict, List, Optional
import uuid

PLATAFORMAS_SUPORTADAS = (
    "linkedin",
    "gupy",
    "infojobs",
    "indeed",
    "catho",
    "greenhouse",
    "lever",
    "api_publica",
    "outra",
)

SENIORIDADES = (
    "estagio",
    "junior",
    "pleno",
    "senior",
    "especialista",
    "lideranca",
    "qualquer",
)

MODALIDADES_TRABALHO = (
    "remoto",
    "hibrido",
    "presencial",
    "qualquer",
)

ESTADOS_CANDIDATURA = (
    "aguardando_confirmacao",
    "enviada",
    "em_analise",
    "entrevista",
    "oferta",
    "recusada",
    "cancelada",
)


def _agora_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


_RE_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_RE_CPF = re.compile(r"\b\d{3}\.?\d{3}\.?\d{3}-?\d{2}\b")
_RE_TELEFONE = re.compile(r"(?:\+?\d{1,3}[\s.-]?)?(?:\(?\d{2,3}\)?[\s.-]?)\d{4,5}[\s.-]?\d{4}\b")


def sanitizar_texto_pessoal(texto: str, nome: str = "", contato: str = "") -> str:
    """Remove nome, contato, e-mail, telefone e CPF antes de logs ou prompts de IA."""
    if not texto:
        return ""
    limpo = str(texto)
    for sensivel in (nome, contato):
        s = (sensivel or "").strip()
        if s and len(s) >= 3:
            limpo = re.sub(re.escape(s), "[DADO_LOCAL]", limpo, flags=re.IGNORECASE)
    limpo = _RE_EMAIL.sub("[EMAIL_LOCAL]", limpo)
    limpo = _RE_CPF.sub("[CPF_LOCAL]", limpo)
    limpo = _RE_TELEFONE.sub("[TELEFONE_LOCAL]", limpo)
    return limpo


def normalizar_lista_textos(valor: Any) -> List[str]:
    """Converte lista ou string separada por virgula/ponto-e-virgula em lista limpa sem duplicatas."""
    if not valor:
        return []
    if isinstance(valor, str):
        partes = [p.strip() for p in valor.replace(";", ",").split(",") if p.strip()]
    elif isinstance(valor, (list, tuple, set)):
        partes = [str(p).strip() for p in valor if str(p).strip()]
    else:
        return []
    vistos: List[str] = []
    for p in partes:
        if p and p not in vistos:
            vistos.append(p)
    return vistos


@dataclass
class ExperienciaProfissional:
    """Registro de uma experiencia profissional no curriculo."""
    cargo: str
    empresa: str
    periodo: str = ""
    descricao: str = ""
    conquistas: List[str] = field(default_factory=list)
    tecnologias: List[str] = field(default_factory=list)

    def __post_init__(self):
        self.cargo = (self.cargo or "").strip()
        self.empresa = (self.empresa or "").strip()
        self.periodo = (self.periodo or "").strip()
        self.descricao = (self.descricao or "").strip()
        self.conquistas = normalizar_lista_textos(self.conquistas)
        self.tecnologias = normalizar_lista_textos(self.tecnologias)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, dados: Dict[str, Any]) -> "ExperienciaProfissional":
        campos = {"cargo", "empresa", "periodo", "descricao", "conquistas", "tecnologias"}
        filtrados = {k: v for k, v in dados.items() if k in campos}
        filtrados.setdefault("cargo", "Profissional")
        filtrados.setdefault("empresa", "")
        return cls(**filtrados)


@dataclass
class FormacaoAcademica:
    """Registro de formacao academica ou certificacao no curriculo."""
    curso: str
    instituicao: str
    periodo: str = ""
    status: str = "concluido"

    def __post_init__(self):
        self.curso = (self.curso or "").strip()
        self.instituicao = (self.instituicao or "").strip()
        self.periodo = (self.periodo or "").strip()
        self.status = (self.status or "concluido").strip()

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, dados: Dict[str, Any]) -> "FormacaoAcademica":
        campos = {"curso", "instituicao", "periodo", "status"}
        filtrados = {k: v for k, v in dados.items() if k in campos}
        filtrados.setdefault("curso", "")
        filtrados.setdefault("instituicao", "")
        return cls(**filtrados)


@dataclass
class CurriculoVersao:
    """Versao armazenada localmente do curriculo (base ou adaptada para uma vaga)."""
    titulo_profissional: str
    resumo: str = ""
    nome_completo: str = ""
    contato_local: str = ""
    localizacao: str = ""
    area: str = ""
    senioridade: str = "pleno"
    habilidades: List[str] = field(default_factory=list)
    experiencias: List[ExperienciaProfissional] = field(default_factory=list)
    formacoes: List[FormacaoAcademica] = field(default_factory=list)
    idiomas: List[str] = field(default_factory=list)
    certificacoes: List[str] = field(default_factory=list)
    links: List[str] = field(default_factory=list)
    versao_numero: int = 1
    rotulo_versao: str = "base"
    vaga_alvo_id: Optional[str] = None
    vaga_alvo_titulo: str = ""
    palavras_chave_ats: List[str] = field(default_factory=list)
    id: str = field(default_factory=lambda: f"cv-{uuid.uuid4().hex[:10]}")
    criado_em: str = field(default_factory=_agora_iso)

    def __post_init__(self):
        self.titulo_profissional = (self.titulo_profissional or "Curriculo Profissional").strip()
        self.resumo = (self.resumo or "").strip()
        self.nome_completo = (self.nome_completo or "").strip()
        self.contato_local = (self.contato_local or "").strip()
        self.localizacao = (self.localizacao or "").strip()
        self.area = (self.area or "").strip()
        sen = (self.senioridade or "pleno").strip().lower()
        self.senioridade = sen if sen in SENIORIDADES else "pleno"
        self.habilidades = normalizar_lista_textos(self.habilidades)
        self.idiomas = normalizar_lista_textos(self.idiomas)
        self.certificacoes = normalizar_lista_textos(self.certificacoes)
        self.links = normalizar_lista_textos(self.links)
        self.palavras_chave_ats = normalizar_lista_textos(self.palavras_chave_ats)
        self.versao_numero = max(1, int(self.versao_numero or 1))
        self.rotulo_versao = (self.rotulo_versao or "base").strip()

        exps: List[ExperienciaProfissional] = []
        for e in self.experiencias or []:
            if isinstance(e, ExperienciaProfissional):
                exps.append(e)
            elif isinstance(e, dict):
                exps.append(ExperienciaProfissional.from_dict(e))
        self.experiencias = exps

        forms: List[FormacaoAcademica] = []
        for f in self.formacoes or []:
            if isinstance(f, FormacaoAcademica):
                forms.append(f)
            elif isinstance(f, dict):
                forms.append(FormacaoAcademica.from_dict(f))
        self.formacoes = forms

    def to_dict(self, incluir_dados_pessoais: bool = True) -> Dict[str, Any]:
        d = asdict(self)
        d["experiencias"] = [e.to_dict() for e in self.experiencias]
        d["formacoes"] = [f.to_dict() for f in self.formacoes]
        if not incluir_dados_pessoais:
            d["nome_completo"] = "[DADO_LOCAL_PROTEGIDO]" if self.nome_completo else ""
            d["contato_local"] = "[DADO_LOCAL_PROTEGIDO]" if self.contato_local else ""
        return d

    @classmethod
    def from_dict(cls, dados: Dict[str, Any]) -> "CurriculoVersao":
        campos = {
            "id", "titulo_profissional", "resumo", "nome_completo", "contato_local",
            "localizacao", "area", "senioridade", "habilidades", "experiencias",
            "formacoes", "idiomas", "certificacoes", "links", "versao_numero",
            "rotulo_versao", "vaga_alvo_id", "vaga_alvo_titulo", "palavras_chave_ats",
            "criado_em",
        }
        filtrados = {k: v for k, v in dados.items() if k in campos}
        for chave_json in ("habilidades", "experiencias", "formacoes", "idiomas", "certificacoes", "links", "palavras_chave_ats"):
            if chave_json in filtrados and isinstance(filtrados[chave_json], str):
                raw = filtrados[chave_json].strip()
                if raw.startswith("["):
                    try:
                        filtrados[chave_json] = json.loads(raw)
                    except Exception:
                        pass
        filtrados.setdefault("titulo_profissional", "Curriculo Profissional")
        return cls(**filtrados)


@dataclass
class SugestaoMelhoriaCV:
    """Resultado da analise de melhorias de um curriculo (clareza, verbos de acao, numeros, ATS)."""
    curriculo_id: str
    pontuacao_ats: int
    verbos_acao_sugeridos: List[str] = field(default_factory=list)
    sugestoes_resultados_numericos: List[str] = field(default_factory=list)
    sugestoes_clareza: List[str] = field(default_factory=list)
    alertas_ats: List[str] = field(default_factory=list)
    palavras_chave_faltantes: List[str] = field(default_factory=list)
    resumo_otimizado: str = ""
    parecer_ia: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class VagaEmprego:
    """Vaga de emprego obtida de plataforma ou API publica/oficial."""
    titulo: str
    empresa: str
    plataforma: str = "api_publica"
    area: str = ""
    senioridade: str = "pleno"
    localizacao: str = "Remoto"
    modalidade: str = "remoto"
    descricao: str = ""
    requisitos: List[str] = field(default_factory=list)
    diferenciais: List[str] = field(default_factory=list)
    url: str = ""
    permite_candidatura_api: bool = True
    faixa_salarial: str = ""
    id: str = field(default_factory=lambda: f"vaga-{uuid.uuid4().hex[:10]}")
    publicada_em: str = field(default_factory=_agora_iso)

    def __post_init__(self):
        self.titulo = (self.titulo or "Vaga sem titulo").strip()
        self.empresa = (self.empresa or "Empresa").strip()
        plat = (self.plataforma or "api_publica").strip().lower()
        self.plataforma = plat if plat in PLATAFORMAS_SUPORTADAS else "outra"
        self.area = (self.area or "").strip()
        sen = (self.senioridade or "qualquer").strip().lower()
        self.senioridade = sen if sen in SENIORIDADES else "qualquer"
        self.localizacao = (self.localizacao or "Remoto").strip()
        mod = (self.modalidade or "qualquer").strip().lower()
        self.modalidade = mod if mod in MODALIDADES_TRABALHO else "qualquer"
        self.descricao = (self.descricao or "").strip()
        self.requisitos = normalizar_lista_textos(self.requisitos)
        self.diferenciais = normalizar_lista_textos(self.diferenciais)
        self.url = (self.url or "").strip()
        self.faixa_salarial = (self.faixa_salarial or "").strip()

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, dados: Dict[str, Any]) -> "VagaEmprego":
        campos = {
            "id", "titulo", "empresa", "plataforma", "area", "senioridade",
            "localizacao", "modalidade", "descricao", "requisitos", "diferenciais",
            "url", "permite_candidatura_api", "faixa_salarial", "publicada_em",
        }
        filtrados = {k: v for k, v in dados.items() if k in campos}
        for k in ("requisitos", "diferenciais"):
            if k in filtrados and isinstance(filtrados[k], str) and filtrados[k].strip().startswith("["):
                try:
                    filtrados[k] = json.loads(filtrados[k])
                except Exception:
                    pass
        if "permite_candidatura_api" in filtrados:
            filtrados["permite_candidatura_api"] = bool(filtrados["permite_candidatura_api"])
        filtrados.setdefault("titulo", "Vaga")
        filtrados.setdefault("empresa", "Empresa")
        return cls(**filtrados)


@dataclass
class Candidatura:
    """Registro de candidatura a uma vaga.

    Regra inegociavel de etica e seguranca: toda candidatura nasce em
    'aguardando_confirmacao' com confirmada_pelo_usuario=False e so pode ser
    efetivada ('enviada') mediante confirmacao explicita da pessoa.
    """
    vaga_id: str
    curriculo_id: str
    vaga_titulo: str = ""
    empresa: str = ""
    plataforma: str = "api_publica"
    estado: str = "aguardando_confirmacao"
    confirmada_pelo_usuario: bool = False
    codigo_confirmacao: str = field(default_factory=lambda: f"conf-{uuid.uuid4().hex[:8]}")
    carta_apresentacao: str = ""
    notas: str = ""
    protocolo_envio: str = ""
    registro_envio: Dict[str, Any] = field(default_factory=dict)
    gtd_item_id: Optional[str] = None
    id: str = field(default_factory=lambda: f"cand-{uuid.uuid4().hex[:10]}")
    criado_em: str = field(default_factory=_agora_iso)
    confirmado_em: Optional[str] = None
    atualizado_em: Optional[str] = None

    def __post_init__(self):
        est = (self.estado or "aguardando_confirmacao").strip().lower()
        self.estado = est if est in ESTADOS_CANDIDATURA else "aguardando_confirmacao"
        if not self.confirmada_pelo_usuario and self.estado == "enviada":
            self.estado = "aguardando_confirmacao"
        if not isinstance(self.registro_envio, dict):
            if isinstance(self.registro_envio, str) and self.registro_envio.strip().startswith("{"):
                try:
                    self.registro_envio = json.loads(self.registro_envio)
                except Exception:
                    self.registro_envio = {}
            else:
                self.registro_envio = {}

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, dados: Dict[str, Any]) -> "Candidatura":
        campos = {
            "id", "vaga_id", "curriculo_id", "vaga_titulo", "empresa",
            "plataforma", "estado", "confirmada_pelo_usuario", "codigo_confirmacao",
            "carta_apresentacao", "notas", "protocolo_envio", "registro_envio",
            "gtd_item_id", "criado_em", "confirmado_em", "atualizado_em",
        }
        filtrados = {k: v for k, v in dados.items() if k in campos}
        if "confirmada_pelo_usuario" in filtrados:
            filtrados["confirmada_pelo_usuario"] = bool(filtrados["confirmada_pelo_usuario"])
        if "registro_envio" in filtrados and isinstance(filtrados["registro_envio"], str):
            try:
                filtrados["registro_envio"] = json.loads(filtrados["registro_envio"])
            except Exception:
                filtrados["registro_envio"] = {}
        return cls(**filtrados)


@dataclass
class LacunaHabilidade:
    """Lacuna de habilidade identificada entre o curriculo do usuario e as vagas de interesse."""
    habilidade: str
    frequencia_vagas: int = 1
    prioridade: str = "alta"
    vagas_fontes: List[str] = field(default_factory=list)
    sugestao_estudo: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
