# Painel GTD no celular

Painel de produtividade pessoal baseado em "A Arte de Fazer Acontecer" (GTD). Ele roda como
PWA instalavel servido pelo proprio Nextor em `/gtd` e tambem pelo bot do Telegram
(`nextor/telegram_bot.py`). Os dados ficam no banco local do GTD (`~/.nextor/gtd.db` por
padrao, ou o banco configurado em `docs/DATABASE.md`).

## Fluxo GTD

| Passo | No painel (`/gtd`) | No Telegram |
|-------|--------------------|-------------|
| Capturar (texto e voz) | aba Inbox, campo "Captura Rapida" e botao "Voz" | `/inbox <texto>`, mensagem de voz ou qualquer mensagem do chat do dono |
| Capturar lista por foto (OCR) | aba Inbox, botao "Foto / OCR" com revisao e confirmacao | enviar foto da lista e confirmar com `/confirmar_ocr` |
| Esclarecer e organizar | sugestao automatica no Inbox (botao "Aceitar") ou botao "Esclarecer" | sugestao exibida na captura |
| Contextos | aba Contextos, com o total de acoes por contexto | `/contextos`, `/proximas @casa` |
| Proximas acoes | aba Visao e aba Contextos, botao "Feito" | `/proximas`, `/feito <codigo>` |
| Agenda e ordem do dia | aba Visao, bloco "Ordem do Dia" | `/hoje`, `/ordem` |
| Revisao semanal | aba Visao, bloco "Revisao Semanal" | `/revisao` |
| Leitura do dia | aba Leitura e meta diaria na aba Visao | `/li <paginas>` |

Contextos aceitos: `@faculdade`, `@casa`, `@trabalho`, `@academia`, `@leitura`, `@estudo` e
`@qualquer`. O codigo usado em `/feito` sao os 6 primeiros caracteres do id, mostrados entre
colchetes em `/proximas` e `/ordem`.

## Captura por voz, foto (OCR) e organizacao automatica

A captura alimenta o inbox por tres entradas e ja prepara uma sugestao de organizacao:

1. **Voz**: frases faladas no microfone do PC (`nextor/ouvinte.py`), no botao "Voz" do PWA ou
   em audios do Telegram/WhatsApp ("Anota: comprar caderno", "tenho prova quinta") viram itens
   no inbox reutilizando a transcricao offline do projeto (Vosk / Whisper).
2. **Foto de lista de tarefas (OCR)**: tire foto de uma lista escrita (papel, quadro ou print)
   no PWA, no Telegram ou no WhatsApp. O Nextor le com OCR, separa os itens e mostra uma previa
   editavel pedindo confirmacao antes de salvar cada item no inbox.
   - Provedor local de preferencia: Tesseract (`NEXTOR_TESSERACT_CMD`), ou um provedor HTTP /
     Ollama configuravel no `.env` (`NEXTOR_OCR_PROVEDOR`, `NEXTOR_OCR_URL`,
     `NEXTOR_OCR_OLLAMA_MODELO`). Se nenhum estiver configurado, o Nextor avisa sem quebrar.
3. **Organizacao automatica**: o agente `organizar_inbox` sugere contexto (`@faculdade`,
   `@casa`, `@trabalho`, `@academia`, `@leitura`, `@estudo`), prazo (entendendo "hoje",
   "amanha", "quinta", datas `DD/MM` ou `YYYY-MM-DD`), projeto ativo e a coluna do metodo de
   produtividade ativo (GTD, P.A.R.A., Eisenhower ou Kanban). A pessoa aceita com um toque ou
   ajusta antes de confirmar.

## Lista de leitura e meta diaria

A aba Leitura guarda livros e artigos com tres estados: quero ler, lendo e lido. Cada item
tem um seletor de estado, o botao "+ Lidas" para somar paginas e o botao "Remover". Os chips
acima da lista filtram por estado.

- Somar paginas registra a sessao no historico do dia. Um item em "quero ler" passa para
  "lendo"; quando as paginas lidas chegam ao total, ele vira "lido".
- Marcar "lido" no seletor completa as paginas do item, mas nao soma nada a meta do dia. A
  meta conta so as paginas registradas.
- A meta diaria vem de `NEXTOR_LEITURA_META_DIARIA` (padrao 20 paginas).

Na aba Visao, o card "Meta de Leitura Diaria" mostra a barra de progresso, o item em leitura,
o proximo da fila e quantas paginas faltam. Os mesmos dados estao na chave `leitura` de
`GET /gtd/hoje` (`livro_atual`, `fila_quero_ler`, `contagem`).

### Artigos cientificos na fila

O bloco "Puxar Artigos Cientificos" busca o tema no OpenAlex e no arXiv com
`nextor/artigos_cientificos.py`, o mesmo modulo da busca de artigos dos estudos, e coloca os
novos em "quero ler" como tipo artigo (10 paginas estimadas). Artigos com a mesma URL ou o
mesmo titulo de um item que ja existe sao ignorados.

A rota `POST /gtd/leituras/importar-artigos` aceita dois formatos:

- `{"termo": "redes neurais", "fonte": "todos", "limite": 5}` faz a busca agora. `fonte` aceita
  `todos`, `openalex` ou `arxiv`; `limite` vai de 1 a 20.
- `{"artigos": [...]}` recebe a lista `artigos` devolvida por `/estudos/artigos/buscar` e nao
  faz nova busca.

No MCP, as ferramentas `leitura_listar`, `leitura_estado`, `leitura_importar_artigos` e
`leitura_progresso` fazem o mesmo.

## Ordem sugerida do dia

O planejador (`nextor/gtd/ordem_dia.py`) cruza tres fontes:

1. A rotina do dia: blocos de horario ligados a um contexto.
2. Os compromissos de hoje da agenda (`NEXTOR_AGENDA_ICAL`).
3. As proximas acoes de cada contexto.

Para cada bloco da rotina ele desconta os compromissos que caem dentro dele. Se sobrarem menos
de 15 minutos, o bloco aparece como "ocupado pela agenda". Nos demais, entram ate 3 acoes do
contexto: atrasadas primeiro, depois as que vencem hoje, as que tem prazo e as sem prazo. De
manha as acoes de energia alta vem antes; a noite, as de energia baixa. Acoes de `@qualquer`
completam os blocos com espaco. O que ficou sem bloco e vence hoje (ou atrasou), ou e de um
contexto fora da rotina, aparece em "sem bloco". O bloco `@leitura` mostra quantas paginas
faltam para a meta diaria.

O resultado esta em `GET /gtd/ordem` e tambem na chave `ordem_sugerida` de `GET /gtd/hoje`.
O agente "Planejador do Dia" nos Ajustes liga e desliga a sugestao.

### Configurar a rotina

Formato: `HH:MM-HH:MM @contexto`, um bloco por linha no painel ou separados por ponto e
virgula no `.env`. A rotina vem, nesta ordem, de:

1. Ajustes do painel, campo "Rotina do dia" (gravado no `config.json` local).
2. `NEXTOR_GTD_ROTINA` no `.env`.
3. A rotina generica embutida (faculdade de manha, trabalho a tarde, academia, estudo em casa
   e leitura a noite).

Exemplo com valores ficticios:

```
NEXTOR_GTD_ROTINA=08:00-12:00 @faculdade; 13:00-18:00 @trabalho; 18:30-19:30 @academia; 20:00-21:00 @estudo; 21:00-21:30 @leitura
```

Coloque os seus horarios reais so no `.env` ou nos Ajustes do painel. Eles nao vao para o
repositorio.

## Rotas HTTP

Todas exigem o token mestre no cabecalho `X-Nextor-Token` (ou `Authorization: Bearer`). Token
na URL e recusado.

| Rota | Uso |
|------|-----|
| `POST /gtd/capturar` | captura rapida para o inbox com sugestao de organizacao |
| `POST /gtd/capturar/voz` | captura tarefa falada (texto transcrito ou audio) com sugestao do metodo ativo |
| `GET /gtd/capturar/ocr/status` | informa se o OCR (Tesseract, HTTP ou Ollama) esta configurado |
| `POST /gtd/capturar/ocr` | le foto de lista de tarefas por OCR e devolve lote aguardando confirmacao |
| `POST /gtd/capturar/ocr/confirmar` | confirma e salva os itens da foto no inbox |
| `POST /gtd/capturar/ocr/cancelar` | descarta a previa de OCR sem salvar |
| `POST /gtd/organizar` | sugere ou aplica organizacao automatica (contexto, prazo, projeto e coluna) |
| `POST /gtd/processar` | esclarece um item (proxima, projeto, leitura, aguardando, algum dia, feito, lixo) |
| `GET /gtd/itens?estado=&contexto=` | lista itens |
| `GET /gtd/contextos` | numero de proximas acoes por contexto |
| `GET /gtd/hoje` | agenda do dia, proximas acoes, meta de leitura e ordem sugerida |
| `GET /gtd/ordem` | ordem sugerida do dia |
| `GET /gtd/revisao` | revisao semanal |
| `GET/POST /gtd/projetos` | lista e cria projetos |
| `GET/PUT /gtd/config` | ajustes do painel, inclusive `rotina` |
| `GET /gtd/metodos`, `GET /gtd/visao`, `POST /gtd/visao/mover` | metodos intercambiaveis (veja `docs/METODOS_PRODUTIVIDADE.md`) |
| `GET/POST /gtd/leituras?estado=&tipo=` | lista e cadastra livros e artigos |
| `POST /gtd/leituras/<id>/progresso` | soma paginas lidas (`{"paginas": 12}`) ao item e a meta do dia |
| `POST /gtd/leituras/<id>/estado` | muda o estado (`{"estado": "quero_ler"}`, `lendo` ou `lido`) |
| `DELETE /gtd/leituras/<id>` | remove o item da lista |
| `GET /gtd/leituras/meta` | meta do dia, contagem por estado, o que esta em leitura e a fila |
| `POST /gtd/leituras/importar-artigos` | leva artigos cientificos para "quero ler" |

## Acesso de fora de casa

O painel (`/gtd` e todas as rotas `/gtd/...`) so responde para a rede local ou para a VPN:
loopback, redes privadas, a faixa do Tailscale e as redes de `NEXTOR_REDES_PERMITIDAS`. De
qualquer outro endereco a resposta e 403. A unica excecao e `POST /gtd/webhook/github`, que
recebe chamadas do GitHub e e protegida pela assinatura HMAC (veja `docs/INTEGRACOES_GTD.md`).
O bot do Telegram continua funcionando de qualquer lugar, porque ele so atende os usuarios de
`TELEGRAM_USUARIOS_AUTORIZADOS`.
