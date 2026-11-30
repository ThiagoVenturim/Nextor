# NexLink: Protocolo Comum de Comunicacao (`nexlink/1`)

O **NexLink** (`nexlink/1`) e o contrato unico de mensagens para os 5 projetos do portfolio conversarem entre si sem cada par inventar o seu protocolo:

- **Nextor** (`nextor`): assistente pessoal, GTD, agenda, estudos, NexRead, NexVoice e notificacoes multicanal;
- **NexHub** (`nexhub`): orquestrador de floors e agentes;
- **NexCoder / faccoder** (`nexcoder`): fabrica de codigo, revisao e testes de seguranca;
- **NexDash / askdash** (`nexdash`): motor de relatorios e dashboards HTML;
- **NexSupport / Support Engine** (`nexsupport`): ingestao de tickets, copiloto e metricas de atendimento.

O codigo vive em `nextor/nexlink/` e reusa os mecanismos de seguranca de `nextor.adaptadores` (comparacao em tempo constante com `hmac.compare_digest`, revogacao por ID e log sanitizado), `nextor.gtd`, `nextor.agenda`, `nextor.coach` e `nextor.notificacoes`.

---

## 1. Envelope de Mensagem e Resposta

### Envelope (`Envelope`)

```json
{
  "protocol": "nexlink/1",
  "id": "5f0c9d1a4b2e4c8f9a1b2c3d4e5f6a7b",
  "correlation_id": "morning-routine-1",
  "kind": "request",
  "sender": "nexhub",
  "target": "nextor",
  "action": "nextor.capture_task",
  "params": {
    "title": "Revisar PR #48 do protocolo NexLink",
    "context": "@trabalho",
    "energy": "media"
  },
  "context": {
    "floor": "nextor--nexlink",
    "issue": "48"
  },
  "sent_at": "2026-11-30T19:00:00Z"
}
```

| Campo | Regras |
| --- | --- |
| `protocol` | `nexlink/1`. |
| `id` | Identificador unico da mensagem (gerado automaticamente por padrao). |
| `correlation_id` | Compartilhado por todas as mensagens de uma conversa para rastrear cadeias (ex.: `NexHub -> Nextor -> NexDash`). Quando omitido na primeira chamada, assume o proprio `id`. |
| `kind` | `request` (pede e aguarda `result`) ou `notice` (avisa; a resposta confirma aceitacao com `result: null`). |
| `sender`, `target` | Nome do projeto em minusculas, 2 a 32 caracteres (`nextor`, `nexhub`, `nexcoder`, `nexdash`, `nexsupport`). |
| `action` | `<namespace>.<nome>`, listado no manifesto do projeto destino. |
| `params` | Validado contra o JSON schema da acao; campos desconhecidos sao recusados. |
| `context` | Referencias curtas trocadas entre projetos (`floor`, `issue`, `ticket_id`, `run`): no maximo 20 chaves, valores de ate 200 caracteres. Nunca texto sensivel. |

Campos desconhecidos no envelope sao recusados. O token **nao** faz parte do corpo JSON: sobre HTTP ele viaja no cabecalho `Authorization: Bearer <token>` (ou `X-Nextor-Token` / `X-API-Key`). Em processo, o campo `token` do modelo e excluido de qualquer serializacao (`to_dict`, `model_dump`, `model_dump_json`) e ocultado em `repr`.

### Resposta (`Reply`)

```json
{
  "protocol": "nexlink/1",
  "id": "9a1e3c4d5f6a7b8c9d0e1f2a3b4c5d6e",
  "in_reply_to": "5f0c9d1a4b2e4c8f9a1b2c3d4e5f6a7b",
  "correlation_id": "morning-routine-1",
  "sender": "nextor",
  "target": "nexhub",
  "action": "nextor.capture_task",
  "status": "ok",
  "result": {
    "task": {"id": "...", "titulo": "Revisar PR #48 do protocolo NexLink", "contexto": "@trabalho", "estado": "inbox"},
    "captured_by": "nexhub",
    "context_echo": {"floor": "nextor--nexlink", "issue": "48"}
  },
  "error": null,
  "sent_at": "2026-11-30T19:00:01Z"
}
```

Em caso de falha, `status` e `"error"` e `error` traz `code`, uma `message` generica e, para erros de validacao, `details` contendo apenas `loc` e `type` (nunca os valores rejeitados).

| Codigo (`ErrorCode`) | HTTP | Quando ocorre |
| --- | --- | --- |
| `invalid_envelope` | 400 | A mensagem nao e um envelope NexLink valido (ou nao e JSON) |
| `wrong_target` | 400 | `target` nao e este projeto (`nextor`) |
| `invalid_params` | 400 | Os parametros nao batem com o schema da acao |
| `unauthorized` | 401 | Token ausente, invalido ou nao pertence ao `sender` informado |
| `forbidden` | 403 | O token nao possui o escopo exigido pela acao (ou origem fora da rede local/VPN) |
| `unknown_action` | 404 | A acao nao existe no manifesto do projeto |
| `rate_limited` | 429 | Limite de requisicoes excedido |
| `failed` | 500 | A acao lancou erro interno; a causa e registrada no log apenas pelo tipo da excecao |
| `upstream_error` | 502 | O servico remoto respondeu formato inesperado |
| `unavailable` | 503 | Dependencia ou destino nao configurado / inacessivel |

---

## 2. Catalogo de Acoes do Nextor e do Portfolio

O nome do projeto no protocolo e `nextor`. A acao `nexlink.manifest` (ou `GET /nexlink/manifest`) publica a tabela abaixo com o JSON schema de cada acao.

| Acao no Nextor | Escopo exigido | Parametros | Resultado |
| --- | --- | --- | --- |
| `nexlink.manifest` | nenhum (qualquer token valido) | nenhum | Projeto, versao e lista de acoes com `params_schema` |
| `nextor.capture_task` | `gtd:capture` | `title` (obrig.), `note`, `context`, `energy`, `due_date`, `external_ref` | Tarefa criada no Inbox do GTD (`task`), `captured_by` e `context_echo` |
| `nextor.day_agenda` | `agenda:read` | `when` (`today` ou `week`), `include_free_blocks`, `include_tasks` | Eventos da agenda, proxima reuniao, blocos livres, timeboxing, meta de leitura e acoes urgentes |
| `nextor.list_tasks` | `gtd:read` | `state` (padrao `proxima`), `context`, `limit` | Contagem e lista de tarefas do GTD |
| `nextor.process_task` | `gtd:capture` | `task_id`, `target_state` (`proxima`, `feito`, `projeto`, `leitura`, `lixo`...), `context`, `due_date` | Tarefa atualizada no GTD |
| `nextor.sync_gtd` | `gtd:sync` | `sources` (`notion`, `github`, `nextor`) | Status da sincronizacao por fonte |
| `nextor.write_note` | `notes:write` | `text` | Anotacao gravada com carimbo de data/hora e remetente |
| `nextor.read_notes` | `notes:read` | `limit` | Ultimas anotacoes rapidas |
| `nextor.notify` | `notify:send` | `title`, `body`, `event`, `urgency`, `channels` | Disparo pelo roteador multicanal respeitando horario de silencio |
| `nextor.ask` | `assistant:ask` | `text` | Resposta e intencao pelo pipeline sem voz de `/v1/assistente` |
| `nextor.study_progress` | `coach:read` | `plan_id` (opcional) | Nivel, XP, streak, percentual concluido e licao recomendada de hoje |

### Catalogo de referencia entre os 5 projetos (`CATALOG_PORTFOLIO`)

| Projeto | Identificador | Exemplos de acoes no portfolio |
| --- | --- | --- |
| Nextor | `nextor` | `nextor.capture_task`, `nextor.day_agenda`, `nextor.notify`, `nextor.ask`, `nextor.study_progress` |
| NexHub | `nexhub` | `hub.create_floor`, `hub.send_message`, `hub.floor_status`, `hub.list_manifests` |
| NexCoder (faccoder) | `nexcoder` | `coder.run_pipeline`, `coder.security_scan`, `coder.review_diff` |
| NexDash (askdash) | `nexdash` | `dash.generate_dashboard`, `dash.run_report`, `dash.list_models` |
| NexSupport (Support Engine) | `nexsupport` | `support.ingest`, `support.suggest_reply`, `support.metrics` |

---

## 3. Como Usar (Servidor HTTP, Cliente Python e MCP)

### Servidor HTTP no Nextor

O servico principal do Nextor (`python -m nextor`) ja expoe:

- `POST /nexlink` (e `POST /v1/nexlink`): recebe um envelope JSON e responde um `Reply`.
- `GET /nexlink/manifest` (e `GET /v1/nexlink/manifest`): retorna o manifesto do Nextor.

### Chamando outro projeto a partir do Nextor (`NexLinkClient`)

```python
from nextor.nexlink import HttpTransport, NexLinkClient

client = NexLinkClient("nextor", HttpTransport("http://127.0.0.1:8100"))
reply = client.request(
    "nexhub",
    "hub.create_floor",
    {"repo": "Nextor", "branch": "feat/nexlink-protocolo", "goal": "Integrar NexLink"},
    context={"issue": "48"},
)
```

O token de saida para cada projeto destino e lido automaticamente de `NEXTOR_NEXLINK_TOKEN_<TARGET>` no ambiente ou `.env`.

### Servidor MCP (`nextor.mcp_server`)

A skill `nexlink` (configuravel na aba Ajustes de `/gtd`) adiciona duas ferramentas ao servidor MCP do Nextor:

- `nexlink_manifesto()`: devolve o manifesto JSON completo do Nextor;
- `nexlink_enviar(destino, acao, parametros_json, contexto_json, tipo, correlation_id, url_destino)`: executa uma acao NexLink localmente ou envia um envelope HTTP para outro projeto do portfolio.

---

## 4. Seguranca

1. **Token exclusivo e escopos minimos por projeto** (lidos somente do ambiente ou `.env`):
   ```bash
   NEXTOR_NEXLINK_CLIENT_NEXHUB_TOKEN=<token-gerado-com-32-bytes>
   NEXTOR_NEXLINK_CLIENT_NEXHUB_SCOPES=gtd:capture,gtd:read,agenda:read,notify:send,assistant:ask
   NEXTOR_NEXLINK_CLIENT_NEXCODER_TOKEN=<token-gerado-com-32-bytes>
   NEXTOR_NEXLINK_CLIENT_NEXCODER_SCOPES=gtd:capture,notify:send,notes:write
   NEXTOR_NEXLINK_CLIENT_NEXDASH_TOKEN=<token-gerado-com-32-bytes>
   NEXTOR_NEXLINK_CLIENT_NEXDASH_SCOPES=gtd:read,agenda:read,coach:read
   NEXTOR_NEXLINK_CLIENT_NEXSUPPORT_TOKEN=<token-gerado-com-32-bytes>
   NEXTOR_NEXLINK_CLIENT_NEXSUPPORT_SCOPES=gtd:capture,notify:send
   ```
   Gere tokens com `python -c "import secrets; print(secrets.token_urlsafe(32))"`. Tokens com menos de 16 caracteres, escopos desconhecidos ou dois projetos compartilhando o mesmo token sao recusados na inicializacao. Um cliente sem variavel `_SCOPES` so pode consultar `nexlink.manifest`.
2. **Dupla verificacao em tempo constante**:
   - O token enviado deve corresponder exatamente ao projeto declarado em `sender` via `hmac.compare_digest`;
   - O cliente autenticado deve possuir o escopo exigido pela acao;
   - Se o adaptador correspondente em `nextor.adaptadores` for revogado (`adaptadores.revogar("<projeto>")`), o acesso via NexLink e bloqueado imediatamente.
3. **Zero segredo em logs, erros ou serializacao**:
   - Tokens nunca entram em logs, respostas, mensagens de excecao, `repr` ou dumps JSON;
   - Os logs registram apenas `kind`, `sender`, `action`, `outcome` e `correlation_id`, sem parametros nem resultados;
   - Corpos HTTP maiores que 5 MB sao recusados antes do parse (`413`).
4. **Restricao de rede**:
   - As rotas HTTP `/nexlink` e `/nexlink/manifest` so aceitam requisicoes da rede local (loopback / RFC 1918), Tailscale ou VPNs listadas em `NEXTOR_REDES_PERMITIDAS`. Fora de casa, o acesso e feito exclusivamente por VPN privada.

---

## 5. Exemplos Reproduziveis Offline

Os scripts em `examples/nexlink/` rodam 100% offline, com tokens efemeros gerados em memoria e bancos SQLite temporarios:

```bash
python examples/nexlink/nexhub_discovers_and_captures.py
python examples/nexlink/nextor_calls_portfolio.py --out dashboards/
python examples/nexlink/portfolio_sync_workflow.py
```
