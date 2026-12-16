# Modulo de Carreira (`nextor/carreira/`)

Gerencia curriculo versionado localmente, sugestoes de melhoria ATS, busca de vagas em fontes publicas e oficiais, candidaturas sempre com confirmacao humana e trilhas de estudo para fechar lacunas de habilidade.

## Privacidade e dados locais

Os dados do curriculo e o historico de candidaturas ficam apenas na maquina do usuario (`~/.nextor/carreira.db` e `~/.nextor/curriculo.json`, configuraveis no `.env` por `NEXTOR_CARREIRA_DIR`, `NEXTOR_CARREIRA_DB` e `NEXTOR_CARREIRA_CV_ARQUIVO`).

- `.gitignore` bloqueia `curriculo.json`, `curriculo_*.json` e `carreira.db`.
- `sanitizar_texto_pessoal` remove nome, contato, e-mail, telefone e CPF antes de enviar qualquer prompt ao cerebro de IA em `sugerir_melhorias_curriculo`.
- As rotas HTTP (`GET /carreira/curriculos`, `GET /carreira/curriculos/atual` e `POST /carreira/curriculos`) mascaram nome e contato por padrao (`incluir_dados_pessoais=false`).

## Busca de vagas e conformidade

O conector `nextor/carreira/vagas.py` consulta apenas fontes legitimas:

- APIs JSON publicas ou oficiais (Greenhouse `NEXTOR_CARREIRA_GREENHOUSE_BOARD`, Lever `NEXTOR_CARREIRA_LEVER_SITE`, portal Gupy `NEXTOR_CARREIRA_GUPY_API_URL`, API generica `NEXTOR_CARREIRA_VAGAS_API_URL`).
- Feeds RSS/Atom publicos configurados em `NEXTOR_CARREIRA_FEEDS_VAGAS`.
- Vagas importadas pela propria pessoa (`importar_vaga`, `POST /carreira/vagas` ou `carreira_importar_vaga` via MCP), com extracao automatica de requisitos tecnicos do texto.

Regras aplicadas em todas as consultas remotas:

1. Checagem previa do `robots.txt` do dominio (`verificar_robots_txt`). Caminhos com `Disallow` levantam `ErroTermosPlataforma`.
2. Respostas HTTP `401`, `403` ou `429` e paginas com desafios anti-bot ou CAPTCHA interrompem a coleta imediatamente, sem tentativa de contorno.
3. Plataformas que proibem scraping nao autenticado (LinkedIn, Catho, InfoJobs, Indeed) nao sofrem coleta HTML; sem endpoint oficial configurado no `.env`, a busca usa somente vagas salvas localmente e informa o motivo em `avisos_plataformas`.

## Candidatura com confirmacao humana por envio

Nenhuma candidatura sai de forma automatica. O fluxo exige duas etapas independentes para cada vaga que permita envio por API ou fluxo oficial (`permite_candidatura_api=true`):

1. **Preparar** (`preparar_candidatura` / `POST /carreira/candidaturas` / `carreira_preparar_candidatura`): gera opcionalmente uma versao ATS do curriculo direcionada para a vaga, grava o registro em `aguardando_confirmacao` (`confirmada_pelo_usuario=false`) e devolve um `codigo_confirmacao` unico (`conf-...`). Nada e enviado nesta etapa.
2. **Confirmar** (`confirmar_candidatura` / `POST /carreira/candidaturas/<id>/confirmar` / `carreira_confirmar_candidatura`): exige `confirmado=true` e comparacao em tempo constante (`hmac.compare_digest`) do `codigo_confirmacao`. So entao despacha para o webhook/API oficial configurado (`NEXTOR_CARREIRA_CANDIDATURA_WEBHOOK_URL`) ou registra o protocolo local, grava auditoria imutavel na tabela `historico_envios` (versao do CV, palavras-chave ATS e hash SHA-256) e abre uma tarefa `@trabalho` em `aguardando` no painel GTD.

Quando uma candidatura avanca para `entrevista` (`PATCH /carreira/candidaturas/<id>`), a tarefa vinculada no GTD sobe automaticamente para `proxima` com energia `alta`. Lembretes de candidaturas pendentes e entrevistas saem pelos canais configurados no evento `carreira_acompanhamento`.

## Lacunas de habilidade e trilha no Coach

`identificar_lacunas_habilidade` cruza as competencias do curriculo com os requisitos obrigatorios (peso 2) e diferenciais (peso 1) das vagas de interesse. `criar_trilha_melhoria_carreira` reutiliza `nextor.coach` (`criar_trilha`, `criar_plano` e `criar_tarefas_gtd_plano`), aproveitando recursos de trilhas ja existentes (como `ingles_iniciante` quando Ingles aparece entre as lacunas) e criando as acoes de estudo em `@estudo` no painel GTD.

## Ferramentas MCP (skill `carreira`)

- `carreira_cadastrar_curriculo`
- `carreira_sugerir_melhorias`
- `carreira_gerar_versao_vaga`
- `carreira_importar_vaga`
- `carreira_buscar_vagas`
- `carreira_preparar_candidatura`
- `carreira_confirmar_candidatura`
- `carreira_listar_candidaturas`
- `carreira_trilha_melhoria`

A skill `carreira` pode ser ligada ou desligada na tela de Ajustes do `/gtd` (`PUT /gtd/config`).
