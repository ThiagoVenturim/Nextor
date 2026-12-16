"""Configuracao central do Nextor. Le o .env na raiz do projeto."""
import os
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent

# Perfil (agente): casa, escritorio, etc. Escolha por variavel de ambiente NEXTOR_PERFIL
# ou escrevendo o nome no arquivo .perfil. Cada perfil e um .env proprio (.env.<perfil>).
PERFIL = os.getenv("NEXTOR_PERFIL", "").strip()
if not PERFIL and (RAIZ / ".perfil").exists():
    PERFIL = (RAIZ / ".perfil").read_text(encoding="utf-8").strip()

_ENV = RAIZ / (f".env.{PERFIL}" if PERFIL else ".env")
if not _ENV.exists():
    _ENV = RAIZ / ".env"

try:
    from dotenv import load_dotenv
    load_dotenv(_ENV)
except ImportError:
    pass

# Identidade e dispositivo
NOME = os.getenv("NEXTOR_NOME", "")
DISPOSITIVO = os.getenv("NEXTOR_DISPOSITIVO", "Nome do dispositivo no Google Home")
PERSONA = os.getenv("NEXTOR_PERSONA", "assistente")

# Servico
TOKEN = os.getenv("NEXTOR_TOKEN", "troque-este-token")
PORTA = int(os.getenv("NEXTOR_PORTA", "5005"))
# Redes extras (CIDR, separadas por virgula) aceitas nas rotas de dispositivos, alem da rede
# local e da faixa do Tailscale. Ex.: a faixa de uma VPN WireGuard propria.
REDES_PERMITIDAS = os.getenv("NEXTOR_REDES_PERMITIDAS", "")

# Ponte com o NexDeck (stream deck no celular). Vazio = desligado.
DECK_URL = os.getenv("NEXTOR_DECK_URL", "").rstrip("/")
DECK_TOKEN = os.getenv("NEXTOR_DECK_TOKEN", "")

# Cerebro: "local" (Ollama) ou "claude" (API Anthropic). Claude cai para local se falhar.
CEREBRO = os.getenv("NEXTOR_CEREBRO", "local").lower()
# Cerebro local (Ollama)
MODELO = os.getenv("NEXTOR_MODELO", "qwen2.5:3b")
OLLAMA_URL = os.getenv("NEXTOR_OLLAMA_URL", "http://localhost:11434/api/chat")
# Cerebro na nuvem (Claude). A chave vai em ANTHROPIC_API_KEY no .env.
CLAUDE_MODELO = os.getenv("NEXTOR_CLAUDE_MODELO", "claude-haiku-5-5")
# Cerebro via agy/Maestri: agente da canvas que responde.
AGY_AGENTE = os.getenv("NEXTOR_AGY_AGENTE", "Claude Code")
# Pasta onde salvar textos (traducao/resumo/escrita). Vazio = pasta textos/ do projeto.
# Dica: aponte para um cofre do Obsidian para ler no celular.
TEXTOS_DIR = os.getenv("NEXTOR_TEXTOS_DIR", "")
# Gatilho fisico pelo Nest (experimental): ao levar o volume ao nivel abaixo, roda o comando.
NEST_VIGIA_ACAO = os.getenv("NEXTOR_NEST_VIGIA_ACAO", "")  # ex.: "o que tenho hoje"
NEST_VIGIA_VOLUME = int(os.getenv("NEXTOR_NEST_VIGIA_VOLUME", "100"))

# Ouvinte de voz no microfone (offline, Vosk). As frases de chamada ficam em nextor/chamado.py.
VOSK_MODELO = os.getenv("NEXTOR_VOSK_MODELO", str(RAIZ / "models" / "vosk-pt"))
# Segundos que o ouvinte espera um comando depois de "ei Nextor" sem precisar chamar de novo.
JANELA_ESCUTA = float(os.getenv("NEXTOR_JANELA_ESCUTA", "8"))
# Verificar que a voz e a do dono (opcional; precisa de resemblyzer e cadastro).
VERIFICAR_VOZ = os.getenv("NEXTOR_VERIFICAR_VOZ", "false").lower() in ("1", "true", "sim")
VOZ_DONO = RAIZ / "voz_dono.npy"

# Agenda e fuso
AGENDA_ICAL = os.getenv("NEXTOR_AGENDA_ICAL", "")
FUSO = os.getenv("NEXTOR_FUSO", "America/Sao_Paulo")

# Noticias
NOTICIAS_ASSUNTO = os.getenv("NEXTOR_NOTICIAS_ASSUNTO", "inteligencia artificial generativa")

# Rotina matinal
ROTINA_HORA = os.getenv("NEXTOR_ROTINA_HORA", "07:00")
ROTINA_ASSUNTO = os.getenv("NEXTOR_ROTINA_ASSUNTO", "")

# Modo Estudos: biblioteca de disciplinas e materiais locais
ESTUDOS_DIR = Path(os.getenv("NEXTOR_ESTUDOS_DIR", "")) if os.getenv("NEXTOR_ESTUDOS_DIR") else (RAIZ / "dados_estudos")
ESTUDOS_DB = Path(os.getenv("NEXTOR_ESTUDOS_DB", "")) if os.getenv("NEXTOR_ESTUDOS_DB") else (ESTUDOS_DIR / "indice_estudos.db")


def obter_pastas_importacao_estudos():
    env_pastas = os.getenv("NEXTOR_ESTUDOS_IMPORTAR_DE", "")
    if env_pastas:
        return [Path(p.strip()).resolve() for p in env_pastas.split(";") if p.strip()]
    home = Path.home()
    padroes = [home / "Downloads", home / "Documents", home / "Documentos"]
    return [p.resolve() for p in padroes if p.exists()] or [home.resolve()]


ESTUDOS_IMPORTAR_DE = obter_pastas_importacao_estudos()

# Artigos cientificos (OpenAlex e arXiv - Issue #7)
OPENALEX_API_URL = os.getenv("NEXTOR_OPENALEX_API_URL", "https://api.openalex.org/works")
ARXIV_API_URL = os.getenv("NEXTOR_ARXIV_API_URL", "http://export.arxiv.org/api/query")

# Integracao Canvas LMS (Issue #17)
CANVAS_BASE_URL = os.getenv("CANVAS_BASE_URL", "").rstrip("/")
CANVAS_TOKEN = os.getenv("CANVAS_TOKEN", "").strip()

# Integracao Google Sala de Aula / Classroom (Issue #18)
GOOGLE_CLASSROOM_TOKEN = os.getenv("GOOGLE_CLASSROOM_TOKEN", "").strip()
GOOGLE_CLASSROOM_CREDENTIALS = os.getenv("GOOGLE_CLASSROOM_CREDENTIALS", "").strip()

# Adaptadores de assistentes (Issue #8)
SIRI_ADAPTADOR_TOKEN = os.getenv("SIRI_ADAPTADOR_TOKEN", "").strip()
GOOGLE_ADAPTADOR_TOKEN = os.getenv("GOOGLE_ADAPTADOR_TOKEN", "").strip()
MCP_ADAPTADOR_TOKEN = os.getenv("MCP_ADAPTADOR_TOKEN", "").strip()

# Protocolo NexLink (Issue #48): URLs locais opcionais dos outros projetos do portfolio.
# Tokens ficam em NEXTOR_NEXLINK_CLIENT_<PROJETO>_TOKEN e NEXTOR_NEXLINK_TOKEN_<PROJETO> no .env.
NEXHUB_URL = os.getenv("NEXTOR_NEXLINK_URL_NEXHUB", "http://127.0.0.1:8100").rstrip("/")
NEXCODER_URL = os.getenv("NEXTOR_NEXLINK_URL_NEXCODER", "http://127.0.0.1:8200").rstrip("/")
NEXDASH_URL = os.getenv("NEXTOR_NEXLINK_URL_NEXDASH", "http://127.0.0.1:8000").rstrip("/")
NEXSUPPORT_URL = os.getenv("NEXTOR_NEXLINK_URL_NEXSUPPORT", "http://127.0.0.1:8300").rstrip("/")

# Telegram
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_USUARIOS_AUTORIZADOS = os.getenv("TELEGRAM_USUARIOS_AUTORIZADOS", "").strip()
TELEGRAM_ADAPTADOR_TOKEN = os.getenv("TELEGRAM_ADAPTADOR_TOKEN", "").strip()

# Alexa
ALEXA_SKILL_ID = os.getenv("ALEXA_SKILL_ID", "").strip()
ALEXA_ADAPTADOR_TOKEN = os.getenv("ALEXA_ADAPTADOR_TOKEN", "").strip()
ALEXA_VERIFICAR_ASSINATURA = os.getenv("ALEXA_VERIFICAR_ASSINATURA", "1").strip().lower() not in ("0", "false", "nao")

# Organizador de pastas
def obter_pastas_organizacao_permitidas():
    env_pastas = os.getenv("NEXTOR_ORGANIZAR_PASTAS_PERMITIDAS", "")
    if env_pastas:
        separadores = [";", ","]
        texto = env_pastas
        for s in separadores:
            texto = texto.replace(s, ";")
        return [Path(p.strip()).resolve() for p in texto.split(";") if p.strip()]
    home = Path.home()
    padroes = [home / "Downloads", home / "Documents", home / "Documentos"]
    return [p.resolve() for p in padroes if p.exists()] or [home.resolve()]


ORGANIZAR_PASTAS_PERMITIDAS = obter_pastas_organizacao_permitidas()

# Integracao GitHub (Issue #16)
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "").strip()
GITHUB_USUARIO = os.getenv("GITHUB_USUARIO", "ThiagoVenturim").strip()
GITHUB_REPOSITORIO_PADRAO = os.getenv("GITHUB_REPOSITORIO_PADRAO", "Nextor").strip()
GITHUB_PROJECT_NUMERO = os.getenv("GITHUB_PROJECT_NUMERO", "").strip()

# Gravacoes de reunioes e tela (Issue #14)
REUNIOES_DIR = Path(os.getenv("NEXTOR_REUNIOES_DIR", "")) if os.getenv("NEXTOR_REUNIOES_DIR") else (RAIZ / "reunioes")
GRAVACOES_TELA_DIR = Path(os.getenv("NEXTOR_GRAVACOES_TELA_DIR", "")) if os.getenv("NEXTOR_GRAVACOES_TELA_DIR") else (RAIZ / "gravacoes_tela")

# Banco de dados plugavel (Issue #66 - SQLAlchemy / ODBC / PostgreSQL / MySQL / MSSQL / SQLite)
DB_URL = os.getenv("NEXTOR_DB_URL", os.getenv("DB_URL", "")).strip()

# GTD e Produtividade Pessoal (Issues #42, #43, #44)
GTD_DIR = Path(os.getenv("NEXTOR_GTD_DIR", "")).resolve() if os.getenv("NEXTOR_GTD_DIR") else (Path.home() / ".nextor")
GTD_DB = Path(os.getenv("NEXTOR_GTD_DB", "")).resolve() if os.getenv("NEXTOR_GTD_DB") else (GTD_DIR / "gtd.db")
LEITURA_META_DIARIA = int(os.getenv("NEXTOR_LEITURA_META_DIARIA", "20"))
# Rotina do dia para a ordem sugerida (Issue #43): "HH:MM-HH:MM @contexto" separados por ponto e virgula.
# Vazio usa a rotina generica de nextor/gtd/ordem_dia.py. O painel pode sobrescrever no config.json.
GTD_ROTINA = os.getenv("NEXTOR_GTD_ROTINA", "").strip()
NOTION_TOKEN = os.getenv("NOTION_TOKEN", "").strip()
NOTION_DB_TAREFAS = os.getenv("NOTION_DB_TAREFAS", "").strip()
NOTION_DB_LEITURAS = os.getenv("NOTION_DB_LEITURAS", "").strip()
NOTION_DB_PROJETOS = os.getenv("NOTION_DB_PROJETOS", "").strip()
# Segredo do webhook do GitHub (Issue #42): valida X-Hub-Signature-256 em tempo constante.
GITHUB_WEBHOOK_SECRET = os.getenv("GITHUB_WEBHOOK_SECRET", "").strip()
TELEGRAM_DONO_CHAT_ID = os.getenv("TELEGRAM_DONO_CHAT_ID", "").strip()

# Captura por foto / OCR de listas de tarefas (Issue #50): tesseract local ou provedor no .env.
OCR_PROVEDOR = os.getenv("NEXTOR_OCR_PROVEDOR", "auto").strip().lower()
TESSERACT_CMD = os.getenv("NEXTOR_TESSERACT_CMD", "").strip()
OCR_IDIOMA = os.getenv("NEXTOR_OCR_IDIOMA", "por+eng").strip()
OCR_URL = os.getenv("NEXTOR_OCR_URL", "").strip()
OCR_TOKEN = os.getenv("NEXTOR_OCR_TOKEN", "").strip()
OCR_OLLAMA_MODELO = os.getenv("NEXTOR_OCR_OLLAMA_MODELO", "").strip()

# Notificacoes multicanal (Issue #46): segredos so no .env, nunca no repositorio nem em log.
DISCORD_WEBHOOK_URL = os.getenv("DISCORD_WEBHOOK_URL", "").strip()
DISCORD_BOT_TOKEN = os.getenv("DISCORD_BOT_TOKEN", "").strip()
DISCORD_CANAL_ID = os.getenv("DISCORD_CANAL_ID", "").strip()
WHATSAPP_API_TOKEN = os.getenv("WHATSAPP_API_TOKEN", "").strip()
WHATSAPP_PHONE_NUMBER_ID = os.getenv("WHATSAPP_PHONE_NUMBER_ID", "").strip()
WHATSAPP_DESTINATARIO = os.getenv("WHATSAPP_DESTINATARIO", "").strip()
WHATSAPP_TEMPLATE = os.getenv("WHATSAPP_TEMPLATE", "").strip()
VAPID_PUBLIC_KEY = os.getenv("VAPID_PUBLIC_KEY", "").strip()
VAPID_PRIVATE_KEY = os.getenv("VAPID_PRIVATE_KEY", "").strip()
VAPID_SUBSCRIBER_EMAIL = os.getenv("VAPID_SUBSCRIBER_EMAIL", "").strip()

# Coach de estudos (Issue #57)
COACH_DIR = Path(os.getenv("NEXTOR_COACH_DIR", "")).resolve() if os.getenv("NEXTOR_COACH_DIR") else (Path.home() / ".nextor")
COACH_DB = Path(os.getenv("NEXTOR_COACH_DB", "")).resolve() if os.getenv("NEXTOR_COACH_DB") else (COACH_DIR / "coach.db")
COACH_TRILHAS_DIR = Path(os.getenv("NEXTOR_COACH_TRILHAS_DIR", "")).resolve() if os.getenv("NEXTOR_COACH_TRILHAS_DIR") else (COACH_DIR / "trilhas")

# NexRead: tradutor de artigo/pagina ao vivo com marcacao, gravacao e conversa com IA (Issue #55)
NEXREAD_DIR = Path(os.getenv("NEXTOR_NEXREAD_DIR", "")).resolve() if os.getenv("NEXTOR_NEXREAD_DIR") else (Path.home() / ".nextor")
NEXREAD_DB = Path(os.getenv("NEXTOR_NEXREAD_DB", "")).resolve() if os.getenv("NEXTOR_NEXREAD_DB") else (NEXREAD_DIR / "nexread.db")
NEXREAD_TRADUTOR = os.getenv("NEXTOR_NEXREAD_TRADUTOR", "local").strip().lower()
NEXREAD_IDIOMA_PADRAO = os.getenv("NEXTOR_NEXREAD_IDIOMA", "pt-BR").strip()
LIBRETRANSLATE_URL = os.getenv("NEXTOR_LIBRETRANSLATE_URL", "http://localhost:5000/translate").strip()

# NexVoice: tradutor de audio ao vivo para videos e reunioes bidirecional (Issue #56)
NEXVOICE_DIR = Path(os.getenv("NEXTOR_NEXVOICE_DIR", "")).resolve() if os.getenv("NEXTOR_NEXVOICE_DIR") else (Path.home() / ".nextor")
NEXVOICE_DB = Path(os.getenv("NEXTOR_NEXVOICE_DB", "")).resolve() if os.getenv("NEXTOR_NEXVOICE_DB") else (NEXVOICE_DIR / "nexvoice.db")
NEXVOICE_STT_MOTOR = os.getenv("NEXTOR_NEXVOICE_STT", "faster_whisper").strip().lower()
NEXVOICE_STT_MODELO = os.getenv("NEXTOR_NEXVOICE_STT_MODELO", "base").strip()
NEXVOICE_TRADUTOR = os.getenv("NEXTOR_NEXVOICE_TRADUTOR", "local").strip().lower()
NEXVOICE_TTS_MOTOR = os.getenv("NEXTOR_NEXVOICE_TTS", "piper").strip().lower()
NEXVOICE_IDIOMA_MEU = os.getenv("NEXTOR_NEXVOICE_IDIOMA_MEU", "pt-BR").strip()
NEXVOICE_IDIOMA_OUTRO = os.getenv("NEXTOR_NEXVOICE_IDIOMA_OUTRO", "en-US").strip()
NEXVOICE_LOCAL_ESTRITO = os.getenv("NEXTOR_NEXVOICE_LOCAL_ESTRITO", "true").strip().lower() not in ("0", "false", "nao")

# Carreira: curriculo, busca de emprego, candidatura com confirmacao e trilha de melhoria (Issue #58)
# Dados pessoais do CV ficam somente em diretorio local (~/.nextor) ou no .env, nunca no repositorio.
CARREIRA_DIR = Path(os.getenv("NEXTOR_CARREIRA_DIR", "")).resolve() if os.getenv("NEXTOR_CARREIRA_DIR") else (Path.home() / ".nextor")
CARREIRA_DB = Path(os.getenv("NEXTOR_CARREIRA_DB", "")).resolve() if os.getenv("NEXTOR_CARREIRA_DB") else (CARREIRA_DIR / "carreira.db")
CARREIRA_CV_ARQUIVO = Path(os.getenv("NEXTOR_CARREIRA_CV_ARQUIVO", "")).resolve() if os.getenv("NEXTOR_CARREIRA_CV_ARQUIVO") else (CARREIRA_DIR / "curriculo.json")
CARREIRA_CV_TITULO = os.getenv("NEXTOR_CARREIRA_CV_TITULO", "").strip()
CARREIRA_CV_AREA = os.getenv("NEXTOR_CARREIRA_CV_AREA", "").strip()
CARREIRA_CV_SENIORIDADE = os.getenv("NEXTOR_CARREIRA_CV_SENIORIDADE", "").strip()
CARREIRA_CV_HABILIDADES = os.getenv("NEXTOR_CARREIRA_CV_HABILIDADES", "").strip()
CARREIRA_VAGAS_API_URL = os.getenv("NEXTOR_CARREIRA_VAGAS_API_URL", "").strip()
CARREIRA_VAGAS_API_TOKEN = os.getenv("NEXTOR_CARREIRA_VAGAS_API_TOKEN", "").strip()
CARREIRA_FEEDS_VAGAS = os.getenv("NEXTOR_CARREIRA_FEEDS_VAGAS", "").strip()
CARREIRA_GUPY_API_URL = os.getenv("NEXTOR_CARREIRA_GUPY_API_URL", "").strip()
CARREIRA_GREENHOUSE_BOARD = os.getenv("NEXTOR_CARREIRA_GREENHOUSE_BOARD", "").strip()
CARREIRA_LEVER_SITE = os.getenv("NEXTOR_CARREIRA_LEVER_SITE", "").strip()
CARREIRA_CANDIDATURA_WEBHOOK_URL = os.getenv("NEXTOR_CARREIRA_CANDIDATURA_WEBHOOK_URL", "").strip()

# Caminhos de dados (ficam na raiz, fora do git)
ANOTACOES = RAIZ / "anotacoes.md"
MP3 = RAIZ / "nextor_fala.mp3"
LOG_COMANDOS = RAIZ / "comandos.log"
HISTORICO_ORGANIZACOES = RAIZ / "historico_organizacoes.json"
CATT = RAIZ / ".venv" / "Scripts" / "catt.exe"
