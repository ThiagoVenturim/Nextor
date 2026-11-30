# Exemplos do NexLink no Nextor

Exemplos reproduziveis e 100% offline do Nextor conversando com os outros projetos do portfolio (`nexhub`, `nexcoder`, `nexdash` e `nexsupport`) pelo protocolo `nexlink/1`.

Nenhuma chamada usa a rede nem exige chaves reais: cada execucao gera tokens criptograficos efemeros em memoria e opera sobre bancos SQLite temporarios.

| Exemplo | Quem chama quem |
| --- | --- |
| `nexhub_discovers_and_captures.py` | O NexHub descobre o manifesto do Nextor (`nexlink.manifest`), consulta a agenda do dia (`nextor.day_agenda`), captura uma tarefa no GTD (`nextor.capture_task`) e envia um aviso (`nextor.notify`) |
| `nextor_calls_portfolio.py` | O Nextor coordena uma rotina chamando NexHub (`hub.create_floor`), NexCoder (`coder.run_pipeline`), NexSupport (`support.suggest_reply`) e NexDash (`dash.generate_dashboard`) com o mesmo `correlation_id` |
| `portfolio_sync_workflow.py` | NexCoder grava nota e notifica o Nextor; NexSupport abre uma tarefa de follow-up no GTD; NexDash le as tarefas ativas e o progresso do Coach de Estudos |

Execute a partir da raiz do repositorio:

```bash
python examples/nexlink/nexhub_discovers_and_captures.py
python examples/nexlink/nextor_calls_portfolio.py --out dashboards/
python examples/nexlink/portfolio_sync_workflow.py
```

A suite de testes (`tests/test_nexlink_examples.py`) executa todos os exemplos automaticamente.
Veja [docs/NEXLINK.md](../../docs/NEXLINK.md) para a especificacao completa do envelope, catalogo de acoes, escopos e variaveis de ambiente.
