# E05 — NoSQL & Distributed Consistency

**Tempo:** 30 min · **Atividades:** Diagnóstico, Configuração, Trade-offs

## Objetivo de aprendizagem

Explicar como recibo, transactional batch e ETag protegem o estado, e relacionar a partition key ao custo e aos limites de consistência.

## Contexto

Três integradores reenviaram eventos da mesma remessa ontem. Todos receberam 202. O time de produto pergunta: "Se a API aceitou tudo, como sabemos que a remessa não ficou errada?"

## Desafio

Preveja o efeito de cada reenvio, prove que o estado está correto e mostre o que aconteceria se uma das proteções fosse removida.

## Atividades

### 1. Diagnóstico: três reenvios, três desfechos (10 min)

```sh
EU=ana; R="E05-$EU-001"
entrar
evento e05-a "e05-$EU-1" "$R" 1 "e05-$EU";  enviar e05-a
sleep 30; historico "$R"
```

Escreva a previsão de `outcome` **antes** de enviar:

| # | Envio | Previsão | Observado | Vai para a DLQ? |
| --- | --- | --- | --- | --- |
| A | `enviar e05-a` (mesmo arquivo) | | | |
| B | `evento e05-b "e05-$EU-1" "$R" 1 "e05-$EU"; enviar e05-b` (mesmo ID, horário novo) | | | |
| C | `evento e05-c "e05-$EU-9" "$R" 1 "e05-$EU"; enviar e05-c` (ID novo, mesma sequência) | | | |

Confira com `historico "$R"` e, após cerca de 3 minutos, no Log Analytics:

```kusto
AppTraces
| where TimeGenerated > ago(1h) and Message startswith "{"
| extend m = parse_json(Message)
| where tostring(m.correlation_id) == "e05-ana"
| summarize registros = sum(ItemCount) by outcome = tostring(m.outcome), evento = tostring(m.event_id)
```

### 2. Observação: o modelo de dados (5 min)

Com `src/logistics.py` e a tela da conta Cosmos DB no Portal, responda:

1. Que itens existem na partição da sua remessa agora?
2. Por que recibo e projeção precisam da mesma partition key?
3. Qual é o nível de consistência da conta? A consulta pode devolver um estado antigo?

### 3. Configuração: remover a proteção (10 min)

Dois eventos diferentes disputam a sequência 2 ao mesmo tempo. Na raiz do repositório, salve como `local/exercises/disputa.py`:

```python
import sys
from dataclasses import replace

sys.path[:0] = ["src", "tests"]
from logistics import PROJECTION, ProjectionBlocked, project
from test_logistics import CREATED, IN_TRANSIT, Database

COM_ETAG = sys.argv[1] == "com"


class Disputa(Database):
    rival = None

    def write(self, key, operations):
        action, _, options = operations[-1]
        if action == "replace" and self.rival:
            rival, self.rival = self.rival, None
            print("rival:    ", project(self, rival))
        if action == "replace" and not COM_ETAG:
            options["if_match_etag"] = self.read(key, PROJECTION)["_etag"]
        super().write(key, operations)


db = Disputa()
project(db, CREATED)
db.rival = replace(IN_TRANSIT, event_id="evt-rival")
try:
    print("principal:", project(db, IN_TRANSIT))
except ProjectionBlocked:
    print("principal: projection_blocked")
print("recibos:  ", sorted(item for _, item in db.documents if item != PROJECTION))
print("histórico:", [e["event_id"] for e in db.read(CREATED.shipment_id, PROJECTION)["events"]])
```

Preveja a saída e execute os dois modos:

```sh
python3 -B local/exercises/disputa.py com
python3 -B local/exercises/disputa.py sem
```

No modo `sem`, compare recibos e histórico. Que problema de negócio isso representa?

### 4. Trade-offs: outra partition key (5 min)

Um colega propõe particionar por `status`, porque "a listagem por status ficaria mais barata". Avalie a proposta para a gravação, a distribuição de carga e a transação.

## Intervenção no Portal

Nenhuma recomendada. A partition key não muda depois da criação, e ajustar índices economizaria uma fração de centavo neste volume. Abrir o Data Explorer exigiria liberar rede e dados para ver o que a API e os logs já mostram. Veja as [intervenções avaliadas](interventions.md#avaliadas-e-não-recomendadas).

## Dicas

<details><summary>Dica 1</summary>

O hash do recibo cobre os oito campos do evento, inclusive `occurred_at`.

</details>
<details><summary>Dica 2</summary>

Leia `project()` na ordem: primeiro o recibo, depois a projeção. Em qual passo cada envio para?

</details>
<details><summary>Dica 3</summary>

No modo `sem`, o segundo gravador escreve por cima de algo que ele não leu. O nome disso é *lost update*.

</details>

## Evidências

- Tabela da atividade 1 com previsão e resultado.
- Respostas da atividade 2.
- Saída dos dois modos e a explicação da diferença.
- Parecer sobre a partition key.

## Critérios para o Assessment futuro

- Distingue repetição idêntica, reuso de ID e disputa de sequência.
- Explica que idempotência (recibo) e concorrência (ETag) resolvem problemas diferentes.
- Relaciona partition key, transação e distribuição de carga.

## Dependências e permissões

E04 recomendado. App roles de envio e leitura e consulta de logs, comprovadas na homologação. `Reader` para a tela do Cosmos DB, a conferir na validação.

## Impacto e restauração

Cria uma remessa e deixa duas mensagens na DLQ, usadas no E06. A disputa roda só em memória, e `local/` não é versionado.

## Equivalência na AWS

| Azure | AWS-001 |
| --- | --- |
| Transactional batch, na mesma partição | `TransactWriteItems`, entre partições e tabelas |
| ETag com `if_match` | `ConditionExpression` |
| Request Units | RCU e WCU sob demanda |
| Consistência Session | Leitura eventual ou forte, por chamada |

O DynamoDB aceitaria recibo e projeção em partições diferentes. O que isso permitiria, e a que custo?

[Solução](solutions/e05.md)
