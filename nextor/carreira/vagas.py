"""Busca de vagas de emprego em fontes publicas e legitimas (Issue #58).

Diretrizes de etica e conformidade:
- Prefere APIs oficiais e feeds RSS/JSON publicos (ex.: Gupy Portal API, Greenhouse,
  Lever, feeds RSS/JSON configurados pelo usuario).
- Respeita robots.txt antes de acessar feeds ou endpoints publicos na web.
- Nunca burla login, paywall, bloqueio anti-bot ou CAPTCHA: diante de 401/403/429 ou
  desafio de verificacao humana, interrompe imediatamente sem tentar contornar.
- Plataformas que vedam scraping nao autenticado (LinkedIn, Catho, InfoJobs, Indeed)
  so sao consultadas remotamente quando houver endpoint/feed oficial configurado no .env;
  caso contrario, utiliza apenas vagas importadas localmente pela propria pessoa.
"""
import json
import logging
import re
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple, Union
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
import xml.etree.ElementTree as ET

try:
    import feedparser
except ImportError:  # pragma: no cover
    feedparser = None

from .. import config
from .armazenamento import ArmazenamentoCarreira
from .curriculo import obter_curriculo_atual
from .modelos import (
    MODALIDADES_TRABALHO,
    SENIORIDADES,
    CurriculoVersao,
    VagaEmprego,
    normalizar_lista_textos,
)

log = logging.getLogger("nextor.carreira.vagas")

USER_AGENT_NEXTOR = "NextorCarreira/0.1 (+local-assistant)"

HttpGetFn = Callable[[str, Dict[str, str]], Tuple[int, str]]


class ErroTermosPlataforma(PermissionError):
    """Levantado quando um acesso violaria robots.txt, login obrigatorio, CAPTCHA ou termos de uso."""


CATALOGO_PLATAFORMAS: Dict[str, Dict[str, Any]] = {
    "linkedin": {
        "nome": "LinkedIn",
        "modo_acesso": "api_oficial_ou_importacao",
        "exige_endpoint_configurado": True,
        "permite_candidatura_api_padrao": False,
        "politica": "Sem scraping de paginas autenticadas. Usa apenas API oficial configurada ou vagas importadas pela pessoa.",
    },
    "gupy": {
        "nome": "Gupy",
        "modo_acesso": "api_publica_portal",
        "exige_endpoint_configurado": True,
        "permite_candidatura_api_padrao": False,
        "politica": "Consulta API JSON publica de portal configurada respeitando robots.txt; candidatura via API apenas com webhook/token oficial.",
    },
    "infojobs": {
        "nome": "InfoJobs",
        "modo_acesso": "api_oficial_ou_feed",
        "exige_endpoint_configurado": True,
        "permite_candidatura_api_padrao": False,
        "politica": "Consulta apenas API/feed oficial configurado ou vagas salvas localmente, sem automacao de login.",
    },
    "indeed": {
        "nome": "Indeed",
        "modo_acesso": "api_parceiro_ou_feed",
        "exige_endpoint_configurado": True,
        "permite_candidatura_api_padrao": False,
        "politica": "Consulta apenas API de parceiro/feed RSS autorizado ou vagas salvas localmente, sem contornar anti-bot.",
    },
    "catho": {
        "nome": "Catho",
        "modo_acesso": "api_oficial_ou_importacao",
        "exige_endpoint_configurado": True,
        "permite_candidatura_api_padrao": False,
        "politica": "Sem scraping de area logada. Usa endpoint/feed oficial configurado ou importacao manual.",
    },
    "greenhouse": {
        "nome": "Greenhouse",
        "modo_acesso": "api_publica_oficial",
        "exige_endpoint_configurado": False,
        "permite_candidatura_api_padrao": True,
        "politica": "Usa Job Board API publica documentada do Greenhouse quando um board e informado.",
    },
    "lever": {
        "nome": "Lever",
        "modo_acesso": "api_publica_oficial",
        "exige_endpoint_configurado": False,
        "permite_candidatura_api_padrao": True,
        "politica": "Usa Postings API publica documentada do Lever quando um site e informado.",
    },
    "api_publica": {
        "nome": "API ou Feed Publico",
        "modo_acesso": "api_ou_rss_publico",
        "exige_endpoint_configurado": False,
        "permite_candidatura_api_padrao": True,
        "politica": "Usa endpoints JSON ou feeds RSS/Atom abertos respeitando robots.txt.",
    },
}

# Mapa de sinonimos e grafias comuns -> chave canonica sem acento
ALIASES_HABILIDADES: Dict[str, str] = {
    "py": "python",
    "python3": "python",
    "js": "javascript",
    "ecmascript": "javascript",
    "ts": "typescript",
    "node": "node.js",
    "nodejs": "node.js",
    "postgres": "postgresql",
    "psql": "postgresql",
    "k8s": "kubernetes",
    "kube": "kubernetes",
    "cicd": "ci/cd",
    "ci-cd": "ci/cd",
    "continuous integration": "ci/cd",
    "integracao continua": "ci/cd",
    "api rest": "rest api",
    "restful": "rest api",
    "apis rest": "rest api",
    "english": "ingles",
    "ingles avancado": "ingles",
    "ingles intermediario": "ingles",
    "ingles fluente": "ingles",
    "spanish": "espanhol",
    "golang": "go",
    "gcp": "google cloud",
    "amazon web services": "aws",
    "unit tests": "testes automatizados",
    "automated tests": "testes automatizados",
    "testes unitarios": "testes automatizados",
    "tdd": "testes automatizados",
    "microservices": "microsservicos",
    "microservicos": "microsservicos",
    "machine learning": "machine learning",
    "ml": "machine learning",
    "csharp": "c#",
    "dotnet": ".net",
}

CATALOGO_HABILIDADES_PADRAO: Tuple[Tuple[str, str], ...] = (
    ("Python", r"\bpython\b"),
    ("SQL", r"\bsql\b"),
    ("PostgreSQL", r"\bpostgres(?:ql)?\b"),
    ("MySQL", r"\bmysql\b"),
    ("SQLite", r"\bsqlite\b"),
    ("MongoDB", r"\bmongodb\b"),
    ("Redis", r"\bredis\b"),
    ("FastAPI", r"\bfastapi\b"),
    ("Flask", r"\bflask\b"),
    ("Django", r"\bdjango\b"),
    ("JavaScript", r"\bjavascript\b"),
    ("TypeScript", r"\btypescript\b"),
    ("Node.js", r"\bnode\.?js\b"),
    ("React", r"\breact(?:\.js)?\b"),
    ("Vue.js", r"\bvue(?:\.js)?\b"),
    ("Angular", r"\bangular\b"),
    ("Java", r"\bjava\b"),
    ("Spring Boot", r"\bspring\s+boot\b"),
    ("Go", r"\bgolang\b"),
    ("Rust", r"\brust\b"),
    ("C#", r"\bc#\b|\bcsharp\b"),
    (".NET", r"(?<!\w)\.net\b|\bdotnet\b"),
    ("Docker", r"\bdocker\b"),
    ("Kubernetes", r"\bkubernetes\b|\bk8s\b"),
    ("Terraform", r"\bterraform\b"),
    ("AWS", r"\baws\b|\bamazon\s+web\s+services\b"),
    ("Google Cloud", r"\bgcp\b|\bgoogle\s+cloud\b"),
    ("Azure", r"\bazure\b"),
    ("Linux", r"\blinux\b"),
    ("Git", r"\bgit\b"),
    ("CI/CD", r"\bci/cd\b|\bci-cd\b|\bcicd\b"),
    ("REST API", r"\brest(?:ful)?\s+apis?\b|\bapis?\s+rest(?:ful)?\b"),
    ("GraphQL", r"\bgraphql\b"),
    ("gRPC", r"\bgrpc\b"),
    ("Kafka", r"\bkafka\b"),
    ("RabbitMQ", r"\brabbitmq\b"),
    ("Microsservicos", r"\bmicros?servi[cç]os\b|\bmicroservices\b"),
    ("Testes Automatizados", r"\btestes\s+(?:automatizados|unit[aá]rios)\b|\bpytest\b|\bunit\s+tests\b"),
    ("Pytest", r"\bpytest\b"),
    ("SQLAlchemy", r"\bsqlalchemy\b"),
    ("Pandas", r"\bpandas\b"),
    ("Spark", r"\b(?:apache\s+)?spark\b"),
    ("Airflow", r"\bairflow\b"),
    ("dbt", r"\bdbt\b"),
    ("Machine Learning", r"\bmachine\s+learning\b"),
    ("Observabilidade", r"\bobservabilidade\b|\bopentelemetry\b|\bprometheus\b|\bgrafana\b"),
    ("Seguranca da Informacao", r"\bowasp\b|\bappsec\b|\bseguran[cç]a\s+da\s+informa[cç][aã]o\b"),
    ("Scrum", r"\bscrum\b|\bmetodologias\s+[aá]geis\b"),
    ("Ingles", r"\bingl[eê]s\b|\benglish\b"),
    ("Espanhol", r"\bespanhol\b|\bspanish\b"),
)

_MARCADORES_BLOQUEIO = (
    "g-recaptcha",
    "h-captcha",
    "hcaptcha",
    "cf-turnstile",
    "cloudflare turnstile",
    "verify you are human",
    "verifique que voce e humano",
    "confirme que nao e um robo",
    "captcha-delivery",
)

_RE_HTML_TAGS = re.compile(r"<[^>]+>")


def remover_acentos(texto: str) -> str:
    nfkd = unicodedata.normalize("NFKD", texto or "")
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def chave_habilidade(habilidade: str) -> str:
    """Normaliza nome de habilidade para comparacao insensivel a caixa, acentos e apelidos."""
    limpa = remover_acentos((habilidade or "").strip().lower())
    limpa = re.sub(r"\s+", " ", limpa)
    return ALIASES_HABILIDADES.get(limpa, limpa)


def limpar_html_simples(texto: str) -> str:
    if not texto:
        return ""
    sem_tags = _RE_HTML_TAGS.sub(" ", str(texto))
    return re.sub(r"\s+", " ", sem_tags).strip()


def extrair_requisitos_texto(texto: str) -> List[str]:
    """Extrai habilidades e requisitos reais mencionados na descricao de uma vaga."""
    if not texto:
        return []
    encontrados: List[str] = []
    vistos: set = set()

    for nome_canonico, padrao in CATALOGO_HABILIDADES_PADRAO:
        if re.search(padrao, texto, flags=re.IGNORECASE):
            ch = chave_habilidade(nome_canonico)
            if ch not in vistos:
                vistos.add(ch)
                encontrados.append(nome_canonico)

    # Tambem captura itens curtos listados explicitamente sob 'Requisitos:' / 'Requirements:'
    linhas = str(texto).splitlines()
    em_secao_req = False
    for linha in linhas:
        l_strip = linha.strip()
        l_low = remover_acentos(l_strip.lower())
        if re.match(r"^(?:requisitos|requirements|qualificacoes|obrigatorio)\s*:?\s*$", l_low):
            em_secao_req = True
            continue
        if em_secao_req:
            if not l_strip:
                continue
            if re.match(r"^(?:beneficios|benefits|sobre|about|responsabilidades|etapas)\b", l_low):
                em_secao_req = False
                continue
            if l_strip.startswith(("-", "*", "•")):
                item = l_strip.lstrip("-*• ").strip(" .;:")
                if 2 <= len(item) <= 45:
                    ch = chave_habilidade(item)
                    if ch not in vistos:
                        vistos.add(ch)
                        encontrados.append(item)

    return encontrados


def inferir_senioridade(titulo: str, descricao: str = "") -> str:
    texto = remover_acentos(f"{titulo} {descricao}".lower())
    mapa = (
        ("estagio", ("estagio", "estagiario", "intern", "internship")),
        ("junior", ("junior", "jr.", " jr ", "entry level")),
        ("especialista", ("staff", "principal", "especialista", "architect", "arquiteto")),
        ("lideranca", ("tech lead", "lider", "gerente", "manager", "head ", "coordenador")),
        ("senior", ("senior", "sr.", " sr ")),
        ("pleno", ("pleno", "mid-level", "mid level")),
    )
    for nivel, termos in mapa:
        if any(t in texto for t in termos):
            return nivel
    return "qualquer"


def inferir_modalidade(localizacao: str, descricao: str = "") -> str:
    texto = remover_acentos(f"{localizacao} {descricao}".lower())
    if any(t in texto for t in ("remoto", "remote", "home office", "anywhere")):
        return "remoto"
    if any(t in texto for t in ("hibrido", "hybrid")):
        return "hibrido"
    if any(t in texto for t in ("presencial", "on-site", "onsite")):
        return "presencial"
    return "qualquer"


def _http_get_padrao(url: str, headers: Dict[str, str]) -> Tuple[int, str]:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"Esquema de URL nao permitido: {parsed.scheme}")
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            status = getattr(resp, "status", 200) or 200
            corpo = resp.read().decode("utf-8", errors="replace")
            return int(status), corpo
    except urllib.error.HTTPError as e:
        corpo_erro = ""
        try:
            corpo_erro = e.read().decode("utf-8", errors="replace")
        except Exception:
            pass
        return int(e.code), corpo_erro


def validar_resposta_legitima(status: int, corpo: str, url: str = "") -> None:
    """Garante que a resposta nao exige login forçado, anti-bot ou resolucao de CAPTCHA."""
    if status in (401, 403):
        raise ErroTermosPlataforma(
            "Fonte exigiu autenticacao ou recusou o acesso automatizado (HTTP "
            f"{status}). O Nextor nunca burla login ou restricoes de plataforma."
        )
    if status == 429:
        raise ErroTermosPlataforma(
            "Limite de requisicoes atingido na plataforma (HTTP 429). "
            "Consulta interrompida para respeitar os termos do servico."
        )
    corpo_low = (corpo or "").lower()
    for marcador in _MARCADORES_BLOQUEIO:
        if marcador in corpo_low:
            raise ErroTermosPlataforma(
                "Desafio anti-bot ou CAPTCHA detectado na fonte. "
                "O Nextor nunca resolve nem contorna CAPTCHAs."
            )


def verificar_robots_txt(
    url: str,
    http_get: Optional[HttpGetFn] = None,
    user_agent: str = USER_AGENT_NEXTOR,
    cache_robots: Optional[Dict[str, urllib.robotparser.RobotFileParser]] = None,
) -> bool:
    """Consulta robots.txt do dominio e devolve True somente se a coleta do caminho for permitida."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return False

    origem = f"{parsed.scheme}://{parsed.netloc}"
    if cache_robots is not None and origem in cache_robots:
        return cache_robots[origem].can_fetch(user_agent, url)

    robots_url = f"{origem}/robots.txt"
    getter = http_get or _http_get_padrao
    rp = urllib.robotparser.RobotFileParser()

    try:
        status, conteudo = getter(robots_url, {"User-Agent": user_agent})
        if status == 200 and conteudo:
            rp.parse(conteudo.splitlines())
        elif status in (401, 403):
            rp.disallow_all = True
        else:
            # Sem arquivo robots.txt (404), padrao RFC 9309 permite endpoints publicos
            rp.allow_all = True
    except Exception:
        # Em falha de rede ao checar robots.txt, falha fechado por precaucao? Se o proprio host
        # estiver inacessivel, a chamada seguinte tambem falhara; manter padrao conservador:
        rp.disallow_all = True

    if cache_robots is not None:
        cache_robots[origem] = rp
    return rp.can_fetch(user_agent, url)


def _normalizar_item_json_para_vaga(item: Dict[str, Any], plataforma_padrao: str = "api_publica") -> VagaEmprego:
    """Converte formatos publicos conhecidos (Gupy, Greenhouse, Lever, Adzuna, Nextor JSON) em VagaEmprego."""
    titulo = str(
        item.get("titulo")
        or item.get("title")
        or item.get("name")
        or item.get("text")
        or "Vaga"
    ).strip()

    empresa_raw = item.get("empresa") or item.get("company") or item.get("careerPageName") or item.get("board")
    if isinstance(empresa_raw, dict):
        empresa = str(empresa_raw.get("display_name") or empresa_raw.get("name") or "Empresa").strip()
    else:
        empresa = str(empresa_raw or "Empresa").strip()

    categorias = item.get("categories") if isinstance(item.get("categories"), dict) else {}
    loc_raw = (
        item.get("localizacao")
        or item.get("location")
        or categorias.get("location")
        or item.get("city")
        or "Remoto"
    )
    if isinstance(loc_raw, dict):
        localizacao = str(loc_raw.get("name") or loc_raw.get("display_name") or "Remoto").strip()
    else:
        localizacao = str(loc_raw).strip()

    area = str(
        item.get("area")
        or item.get("department")
        or categorias.get("team")
        or categorias.get("department")
        or ""
    ).strip()

    desc_bruta = str(
        item.get("descricao")
        or item.get("description")
        or item.get("descriptionPlain")
        or item.get("content")
        or ""
    )
    descricao = limpar_html_simples(desc_bruta)

    requisitos = normalizar_lista_textos(item.get("requisitos") or item.get("requirements") or item.get("skills"))
    if not requisitos and descricao:
        requisitos = extrair_requisitos_texto(f"{titulo}\n{descricao}")

    diferenciais = normalizar_lista_textos(item.get("diferenciais") or item.get("nice_to_have"))

    plat = str(item.get("plataforma") or plataforma_padrao).strip().lower()
    meta_plat = CATALOGO_PLATAFORMAS.get(plat, CATALOGO_PLATAFORMAS["api_publica"])

    if "permite_candidatura_api" in item:
        permite_api = bool(item["permite_candidatura_api"])
    elif "isRemoteWork" in item and plat == "gupy":
        permite_api = bool(getattr(config, "CARREIRA_CANDIDATURA_WEBHOOK_URL", ""))
    else:
        permite_api = bool(meta_plat.get("permite_candidatura_api_padrao", False))

    if item.get("isRemoteWork") is True:
        modalidade = "remoto"
    else:
        modalidade = str(item.get("modalidade") or "").strip().lower() or inferir_modalidade(localizacao, descricao)

    senioridade = str(item.get("senioridade") or "").strip().lower() or inferir_senioridade(titulo, descricao)
    url = str(
        item.get("url")
        or item.get("jobUrl")
        or item.get("hostedUrl")
        or item.get("absolute_url")
        or item.get("redirect_url")
        or ""
    ).strip()

    vaga_id = str(item.get("id") or "").strip()
    if vaga_id and not vaga_id.startswith("vaga-"):
        vaga_id = f"vaga-{plat}-{re.sub(r'[^a-zA-Z0-9_-]', '', vaga_id)[:24]}"

    kwargs: Dict[str, Any] = {
        "titulo": titulo,
        "empresa": empresa,
        "plataforma": plat,
        "area": area,
        "senioridade": senioridade,
        "localizacao": localizacao,
        "modalidade": modalidade,
        "descricao": descricao[:4000],
        "requisitos": requisitos,
        "diferenciais": diferenciais,
        "url": url,
        "permite_candidatura_api": permite_api,
        "faixa_salarial": str(item.get("faixa_salarial") or item.get("salary") or "").strip(),
    }
    if vaga_id:
        kwargs["id"] = vaga_id
    return VagaEmprego(**kwargs)


def consultar_api_json_vagas(
    url: str,
    plataforma: str = "api_publica",
    token: str = "",
    http_get: Optional[HttpGetFn] = None,
    verificar_robots: bool = True,
    cache_robots: Optional[Dict[str, urllib.robotparser.RobotFileParser]] = None,
) -> List[VagaEmprego]:
    """Consulta um endpoint JSON oficial/publico respeitando robots.txt e termos de uso."""
    if verificar_robots and not verificar_robots_txt(url, http_get=http_get, cache_robots=cache_robots):
        raise ErroTermosPlataforma(f"Acesso bloqueado por robots.txt para '{url}'.")

    headers = {"User-Agent": USER_AGENT_NEXTOR, "Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    getter = http_get or _http_get_padrao
    status, corpo = getter(url, headers)
    validar_resposta_legitima(status, corpo, url=url)
    if status >= 400:
        raise RuntimeError(f"Endpoint de vagas retornou HTTP {status}.")

    dados = json.loads(corpo)
    itens_brutos: List[Dict[str, Any]] = []
    if isinstance(dados, list):
        itens_brutos = [x for x in dados if isinstance(x, dict)]
    elif isinstance(dados, dict):
        for chave in ("vagas", "data", "jobs", "results", "postings", "items"):
            val = dados.get(chave)
            if isinstance(val, list):
                itens_brutos = [x for x in val if isinstance(x, dict)]
                break

    return [_normalizar_item_json_para_vaga(it, plataforma_padrao=plataforma) for it in itens_brutos]


def consultar_feed_rss_vagas(
    url: str,
    plataforma: str = "api_publica",
    http_get: Optional[HttpGetFn] = None,
    verificar_robots: bool = True,
    cache_robots: Optional[Dict[str, urllib.robotparser.RobotFileParser]] = None,
) -> List[VagaEmprego]:
    """Consulta um feed RSS/Atom publico de vagas respeitando robots.txt."""
    if verificar_robots and not verificar_robots_txt(url, http_get=http_get, cache_robots=cache_robots):
        raise ErroTermosPlataforma(f"Acesso ao feed bloqueado por robots.txt para '{url}'.")

    getter = http_get or _http_get_padrao
    status, corpo = getter(url, {"User-Agent": USER_AGENT_NEXTOR, "Accept": "application/rss+xml, application/xml, text/xml"})
    validar_resposta_legitima(status, corpo, url=url)
    if status >= 400:
        raise RuntimeError(f"Feed RSS retornou HTTP {status}.")

    vagas: List[VagaEmprego] = []
    if feedparser is not None:
        parsed = feedparser.parse(corpo)
        titulo_canal = str(getattr(parsed.feed, "title", "") or "Feed Publico").strip()
        for entry in getattr(parsed, "entries", []) or []:
            raw_tit = str(getattr(entry, "title", "") or "Vaga").strip()
            empresa = str(getattr(entry, "author", "") or "").strip()
            titulo = raw_tit
            if not empresa and " - " in raw_tit:
                partes = [p.strip() for p in raw_tit.split(" - ", 1)]
                titulo, empresa = partes[0], partes[1]
            empresa = empresa or titulo_canal
            resumo = limpar_html_simples(str(getattr(entry, "summary", "") or getattr(entry, "description", "") or ""))
            link = str(getattr(entry, "link", "") or "").strip()
            reqs = extrair_requisitos_texto(f"{titulo}\n{resumo}")
            vagas.append(
                VagaEmprego(
                    titulo=titulo,
                    empresa=empresa,
                    plataforma=plataforma,
                    senioridade=inferir_senioridade(titulo, resumo),
                    localizacao="Remoto" if inferir_modalidade("", resumo) == "remoto" else "Nao informado",
                    modalidade=inferir_modalidade("", resumo),
                    descricao=resumo[:4000],
                    requisitos=reqs,
                    url=link,
                    permite_candidatura_api=False,
                )
            )
        return vagas

    # Fallback XML padrao caso feedparser nao esteja disponivel
    raiz = ET.fromstring(corpo)
    for item_el in raiz.findall(".//item"):
        tit = (item_el.findtext("title") or "Vaga").strip()
        desc = limpar_html_simples(item_el.findtext("description") or "")
        link = (item_el.findtext("link") or "").strip()
        vagas.append(
            VagaEmprego(
                titulo=tit,
                empresa="Feed Publico",
                plataforma=plataforma,
                senioridade=inferir_senioridade(tit, desc),
                modalidade=inferir_modalidade("", desc),
                descricao=desc[:4000],
                requisitos=extrair_requisitos_texto(f"{tit}\n{desc}"),
                url=link,
                permite_candidatura_api=False,
            )
        )
    return vagas


def importar_vaga(
    titulo: str,
    empresa: str,
    plataforma: str = "outra",
    area: str = "",
    senioridade: str = "",
    localizacao: str = "Remoto",
    modalidade: str = "",
    descricao: str = "",
    requisitos: Any = None,
    diferenciais: Any = None,
    url: str = "",
    permite_candidatura_api: Optional[bool] = None,
    faixa_salarial: str = "",
    vaga_id: Optional[str] = None,
    db: Optional[ArmazenamentoCarreira] = None,
) -> VagaEmprego:
    """Cadastra localmente uma vaga trazida pela pessoa (LinkedIn, Gupy, InfoJobs, Indeed, Catho etc.),
    extraindo automaticamente os requisitos reais do texto quando nao informados em separado.
    """
    banco = db if db is not None else ArmazenamentoCarreira()
    reqs = normalizar_lista_textos(requisitos)
    if not reqs and (descricao or titulo):
        reqs = extrair_requisitos_texto(f"{titulo}\n{descricao}")
    difs = normalizar_lista_textos(diferenciais)

    plat = (plataforma or "outra").strip().lower()
    meta_plat = CATALOGO_PLATAFORMAS.get(plat, {})
    if permite_candidatura_api is None:
        permite_api = bool(meta_plat.get("permite_candidatura_api_padrao", False))
    else:
        permite_api = bool(permite_candidatura_api)

    sen = (senioridade or "").strip().lower() or inferir_senioridade(titulo, descricao)
    mod = (modalidade or "").strip().lower() or inferir_modalidade(localizacao, descricao)

    kwargs: Dict[str, Any] = {
        "titulo": titulo,
        "empresa": empresa,
        "plataforma": plat,
        "area": area,
        "senioridade": sen,
        "localizacao": localizacao,
        "modalidade": mod,
        "descricao": descricao,
        "requisitos": reqs,
        "diferenciais": difs,
        "url": url,
        "permite_candidatura_api": permite_api,
        "faixa_salarial": faixa_salarial,
    }
    if vaga_id:
        kwargs["id"] = vaga_id

    vaga = VagaEmprego(**kwargs)
    return banco.salvar_vaga(vaga)


def _habilidades_do_curriculo(cv: CurriculoVersao) -> Tuple[set, str]:
    chaves = {chave_habilidade(h) for h in cv.habilidades if h.strip()}
    for exp in cv.experiencias:
        for tec in exp.tecnologias:
            if tec.strip():
                chaves.add(chave_habilidade(tec))
    for idi in cv.idiomas:
        for token in idi.replace("-", " ").replace("(", " ").replace(")", " ").split():
            ch = chave_habilidade(token)
            if ch in ("ingles", "espanhol", "frances", "alemao"):
                chaves.add(ch)
    texto_completo = remover_acentos(
        " ".join(
            [
                cv.titulo_profissional,
                cv.resumo,
                " ".join(cv.habilidades),
                " ".join(cv.certificacoes),
                " ".join(cv.idiomas),
                " ".join(f"{e.cargo} {e.descricao} {' '.join(e.conquistas)} {' '.join(e.tecnologias)}" for e in cv.experiencias),
            ]
        ).lower()
    )
    for req_extraido in extrair_requisitos_texto(texto_completo):
        chaves.add(chave_habilidade(req_extraido))
    return chaves, texto_completo


def calcular_aderencia_vaga(curriculo: Optional[CurriculoVersao], vaga: VagaEmprego) -> Dict[str, Any]:
    """Compara as habilidades do curriculo com os requisitos e diferenciais reais da vaga."""
    reqs = list(vaga.requisitos)
    difs = list(vaga.diferenciais)
    if not reqs and vaga.descricao:
        reqs = extrair_requisitos_texto(f"{vaga.titulo}\n{vaga.descricao}")

    if curriculo is None:
        return {
            "aderencia_percentual": 0.0,
            "requisitos_atendidos": [],
            "requisitos_faltantes": reqs,
            "diferenciais_atendidos": [],
            "diferenciais_faltantes": difs,
        }

    chaves_cv, texto_cv = _habilidades_do_curriculo(curriculo)

    def _domina(habilidade: str) -> bool:
        ch = chave_habilidade(habilidade)
        if not ch:
            return True
        if ch in chaves_cv:
            return True
        return bool(re.search(rf"(?<!\w){re.escape(ch)}(?!\w)", texto_cv))

    reqs_ok = [r for r in reqs if _domina(r)]
    reqs_faltam = [r for r in reqs if not _domina(r)]
    difs_ok = [d for d in difs if _domina(d)]
    difs_faltam = [d for d in difs if not _domina(d)]

    peso_total = len(reqs) * 2 + len(difs)
    if peso_total == 0:
        pct = 100.0
    else:
        pontos = len(reqs_ok) * 2 + len(difs_ok)
        pct = round((pontos / peso_total) * 100.0, 1)

    return {
        "aderencia_percentual": pct,
        "requisitos_atendidos": reqs_ok,
        "requisitos_faltantes": reqs_faltam,
        "diferenciais_atendidos": difs_ok,
        "diferenciais_faltantes": difs_faltam,
    }


def _vaga_casa_filtros(
    vaga: VagaEmprego,
    area: Optional[str] = None,
    senioridade: Optional[str] = None,
    localizacao: Optional[str] = None,
    modalidade: Optional[str] = None,
    plataformas: Optional[Sequence[str]] = None,
) -> bool:
    if area and area.strip():
        termo = remover_acentos(area.strip().lower())
        alvo = remover_acentos(
            " ".join([vaga.area, vaga.titulo, vaga.descricao, " ".join(vaga.requisitos)]).lower()
        )
        if not all(parte in alvo for parte in termo.split() if parte):
            return False

    if senioridade and senioridade.strip():
        sen = remover_acentos(senioridade.strip().lower())
        if sen in SENIORIDADES and sen != "qualquer":
            if vaga.senioridade not in (sen, "qualquer"):
                return False

    if localizacao and localizacao.strip():
        loc = remover_acentos(localizacao.strip().lower())
        alvo_loc = remover_acentos(f"{vaga.localizacao} {vaga.modalidade}".lower())
        if loc not in alvo_loc:
            return False

    if modalidade and modalidade.strip():
        mod = remover_acentos(modalidade.strip().lower())
        if mod in MODALIDADES_TRABALHO and mod != "qualquer":
            if vaga.modalidade not in (mod, "qualquer"):
                return False

    if plataformas:
        plats_norm = {p.strip().lower() for p in plataformas if p and p.strip()}
        if plats_norm and vaga.plataforma.lower() not in plats_norm:
            return False

    return True


def _fontes_configuradas_env(
    http_get: Optional[HttpGetFn] = None,
    cache_robots: Optional[Dict[str, urllib.robotparser.RobotFileParser]] = None,
) -> List[Tuple[str, Callable[[], List[VagaEmprego]]]]:
    """Monta conectores a partir das APIs e feeds oficiais configurados no .env."""
    conectores: List[Tuple[str, Callable[[], List[VagaEmprego]]]] = []

    api_url = getattr(config, "CARREIRA_VAGAS_API_URL", "")
    api_token = getattr(config, "CARREIRA_VAGAS_API_TOKEN", "")
    if api_url:
        conectores.append(
            (
                "api_publica",
                lambda u=api_url, t=api_token: consultar_api_json_vagas(
                    u, plataforma="api_publica", token=t, http_get=http_get, cache_robots=cache_robots
                ),
            )
        )

    gupy_url = getattr(config, "CARREIRA_GUPY_API_URL", "")
    if gupy_url:
        conectores.append(
            (
                "gupy",
                lambda u=gupy_url: consultar_api_json_vagas(
                    u, plataforma="gupy", http_get=http_get, cache_robots=cache_robots
                ),
            )
        )

    gh_board = getattr(config, "CARREIRA_GREENHOUSE_BOARD", "")
    if gh_board and re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", gh_board):
        url_gh = f"https://boards-api.greenhouse.io/v1/boards/{gh_board}/jobs?content=true"
        conectores.append(
            (
                "greenhouse",
                lambda u=url_gh: consultar_api_json_vagas(
                    u, plataforma="greenhouse", http_get=http_get, cache_robots=cache_robots
                ),
            )
        )

    lever_site = getattr(config, "CARREIRA_LEVER_SITE", "")
    if lever_site and re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", lever_site):
        url_lv = f"https://api.lever.co/v0/postings/{lever_site}?mode=json"
        conectores.append(
            (
                "lever",
                lambda u=url_lv: consultar_api_json_vagas(
                    u, plataforma="lever", http_get=http_get, cache_robots=cache_robots
                ),
            )
        )

    feeds_str = getattr(config, "CARREIRA_FEEDS_VAGAS", "")
    if feeds_str:
        for feed_url in [f.strip() for f in feeds_str.split(",") if f.strip()]:
            conectores.append(
                (
                    "api_publica",
                    lambda u=feed_url: consultar_feed_rss_vagas(
                        u, plataforma="api_publica", http_get=http_get, cache_robots=cache_robots
                    ),
                )
            )

    return conectores


def buscar_vagas(
    area: str = "",
    senioridade: str = "",
    localizacao: str = "",
    modalidade: str = "",
    plataformas: Optional[Union[str, Sequence[str]]] = None,
    fontes: Optional[Iterable[Union[Callable[[], Iterable[Union[VagaEmprego, Dict[str, Any]]]], Dict[str, Any], VagaEmprego]]] = None,
    http_get: Optional[HttpGetFn] = None,
    curriculo: Optional[CurriculoVersao] = None,
    incluir_salvas: bool = True,
    limite: int = 20,
    db: Optional[ArmazenamentoCarreira] = None,
) -> Dict[str, Any]:
    """Busca vagas por area, senioridade e local nas fontes legitimas configuradas e no banco local.

    - Nunca faz scraping que viole termos de uso, login ou CAPTCHA.
    - Salva as vagas descobertas no banco local e calcula a aderencia ao curriculo atual.
    """
    banco = db if db is not None else ArmazenamentoCarreira()
    cv = curriculo if curriculo is not None else obter_curriculo_atual(db=banco)

    plats_lista: List[str] = []
    if isinstance(plataformas, str) and plataformas.strip():
        plats_lista = [p.strip().lower() for p in plataformas.split(",") if p.strip()]
    elif isinstance(plataformas, (list, tuple, set)):
        plats_lista = [str(p).strip().lower() for p in plataformas if str(p).strip()]

    avisos_plataformas: List[str] = []
    coletadas: List[VagaEmprego] = []
    cache_robots: Dict[str, urllib.robotparser.RobotFileParser] = {}

    if fontes is not None:
        for fonte in fontes:
            try:
                if isinstance(fonte, VagaEmprego):
                    coletadas.append(fonte)
                elif isinstance(fonte, dict):
                    coletadas.append(_normalizar_item_json_para_vaga(fonte))
                elif callable(fonte):
                    for item in fonte():
                        if isinstance(item, VagaEmprego):
                            coletadas.append(item)
                        elif isinstance(item, dict):
                            coletadas.append(_normalizar_item_json_para_vaga(item))
            except ErroTermosPlataforma as e:
                avisos_plataformas.append(str(e))
            except Exception as e:
                log.warning("Falha ao consultar fonte de vagas (%s)", type(e).__name__)
                avisos_plataformas.append(f"Fonte indisponivel ({type(e).__name__}).")
    else:
        conectores_env = _fontes_configuradas_env(http_get=http_get, cache_robots=cache_robots)
        plats_com_conector = {plat for plat, _ in conectores_env}

        for plat_pedida in plats_lista:
            meta = CATALOGO_PLATAFORMAS.get(plat_pedida)
            if meta and meta.get("exige_endpoint_configurado") and plat_pedida not in plats_com_conector:
                avisos_plataformas.append(
                    f"{meta['nome']}: nenhum endpoint/feed oficial configurado no .env. "
                    f"Consultando apenas vagas locais importadas ({meta['politica']})"
                )

        for plat_con, fn_con in conectores_env:
            if plats_lista and plat_con not in plats_lista and "api_publica" not in plats_lista:
                continue
            try:
                coletadas.extend(fn_con())
            except ErroTermosPlataforma as e:
                avisos_plataformas.append(f"{plat_con}: {e}")
            except Exception as e:
                log.warning("Falha ao consultar conector %s (%s)", plat_con, type(e).__name__)
                avisos_plataformas.append(f"{plat_con}: falha de consulta ({type(e).__name__}).")

    # Persiste vagas novas no banco local
    for v in coletadas:
        if not v.requisitos and v.descricao:
            v.requisitos = extrair_requisitos_texto(f"{v.titulo}\n{v.descricao}")
        banco.salvar_vaga(v)

    # Combina com vagas salvas localmente quando solicitado
    universo: List[VagaEmprego] = list(coletadas)
    if incluir_salvas:
        universo.extend(banco.listar_vagas(limite=max(100, limite * 3)))

    # Deduplica por URL ou (titulo, empresa, plataforma)
    unicas: List[VagaEmprego] = []
    chaves_vistas: set = set()
    for v in universo:
        chave_dedup = (
            v.url.strip().lower()
            if v.url.strip()
            else f"{v.titulo.strip().lower()}|{v.empresa.strip().lower()}|{v.plataforma.strip().lower()}"
        )
        if chave_dedup in chaves_vistas:
            continue
        chaves_vistas.add(chave_dedup)
        if _vaga_casa_filtros(
            v,
            area=area,
            senioridade=senioridade,
            localizacao=localizacao,
            modalidade=modalidade,
            plataformas=plats_lista or None,
        ):
            unicas.append(v)

    resultados: List[Dict[str, Any]] = []
    for v in unicas:
        aderencia = calcular_aderencia_vaga(cv, v)
        d = v.to_dict()
        d["aderencia"] = aderencia
        resultados.append(d)

    resultados.sort(
        key=lambda x: (
            float(x["aderencia"]["aderencia_percentual"]),
            x.get("publicada_em") or "",
        ),
        reverse=True,
    )
    recortados = resultados[: max(1, int(limite or 20))]

    return {
        "vagas": recortados,
        "total": len(recortados),
        "avisos_plataformas": avisos_plataformas,
        "plataformas_suportadas": CATALOGO_PLATAFORMAS,
    }
