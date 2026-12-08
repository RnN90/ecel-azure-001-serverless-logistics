# E06 — Reliability & Failure Recovery

**Tempo:** 35 min · **Atividades:** Diagnóstico, Recuperação, Configuração, Trade-offs

## Objetivo de aprendizagem

Triar mensagens com falha, recuperar o estado sem efeito colateral e escrever um cliente que repete só o que é seguro repetir.

## Contexto

Plantão de sexta-feira. A DLQ da fila `shipments` tem mensagens, e o parceiro do E04 ainda espera a remessa dele. Alguém sugere: "Reprocessa tudo e vamos para casa."

## Desafio

Decida o que deve ser reprocessado, recupere a remessa do parceiro e prove que nada foi aplicado duas vezes.

## Preparação

Defina `EU` com o mesmo nome dos exercícios anteriores e execute `entrar`. Use as mensagens do E04 e do E05. Se elas não existirem neste ciclo, refaça a atividade 1 de cada um.

## Atividades

### 1. Diagnóstico: triagem (10 min)

```kusto
AppTraces
| where TimeGenerated > ago(1d) and Message startswith "{"
| extend m = parse_json(Message)
| extend outcome = tostring(m.outcome), remessa = tostring(m.shipment_id), evento = tostring(m.event_id)
| where remessa has "ana" and outcome in ("projection_blocked", "event_id_conflict", "write_unconfirmed")
| summarize entregas = sum(ItemCount), primeira = min(TimeGenerated), ultima = max(TimeGenerated) by remessa, evento, outcome
```

Com a consulta e `historico <remessa>`, classifique cada falha:

| Evento | Causa | Reprocessar resolve? | Ação |
| --- | --- | --- | --- |
| `e04-…-2` | | | |
| `e05-…-1` | | | |
| `e05-…-9` | | | |

O que aconteceria com cada mensagem se alguém "reprocessasse tudo" agora?

### 2. Recuperação: a remessa do parceiro (10 min)

Recupere `E04-<seu nome>-001` só pela API:

1. Descubra o evento que falta, crie-o com `evento` e envie.
2. Confirme a criação no histórico **antes** do próximo passo.
3. Reenvie o evento original do parceiro.
4. Reenvie-o mais uma vez e prove que o histórico não mudou.

No passo 3, por que usar o arquivo guardado e não criar um evento novo? Pense na mensagem que continua na DLQ.

### 3. Configuração: cliente resiliente (10 min)

Salve como `local/exercises/cliente.py` e complete `enviar`. O teste simula a API, sem rede:

```python
import random


def enviar(post, evento, dormir, tentativas=5):
    """Devolve "aceito", "recusado" ou "incerto". post(evento) devolve o código HTTP ou lança TimeoutError."""
    raise NotImplementedError


def simular(*respostas):
    fila, corpos, esperas = list(respostas), [], []

    def post(evento):
        corpos.append(dict(evento))
        resposta = fila.pop(0)
        if resposta == "timeout":
            raise TimeoutError
        return resposta

    resultado = enviar(post, {"event_id": "e06-1"}, esperas.append)
    assert all(corpo == corpos[0] for corpo in corpos), "o evento mudou entre tentativas"
    assert len(esperas) == len(corpos) - 1, "espere só entre tentativas"
    return resultado, len(corpos)


assert simular(202) == ("aceito", 1)
assert simular(503, "timeout", 429, 202) == ("aceito", 4)
assert simular(400) == ("recusado", 1)
assert simular(401) == ("recusado", 1)
assert simular(*[503] * 5) == ("incerto", 5)
print("ok")
```

Depois de "aceito", o que o cliente ainda precisa fazer para afirmar que a remessa foi atualizada?

### 4. Trade-offs: evitar a próxima (5 min)

Escolha uma mudança para reduzir eventos fora de ordem na DLQ e justifique: aumentar `max_delivery_count`, usar Service Bus sessions, adiar a mensagem com uma nova entrega agendada ou exigir ordem do produtor.

## Intervenção no Portal

**Inspecionar e encerrar a mensagem na DLQ** pelo Service Bus Explorer. Está **indisponível hoje**: exige a role `Azure Service Bus Data Receiver` na fila. Quando liberada, entra depois da atividade 2:

1. Use **Peek** na DLQ e localize a mensagem do parceiro pelo `event_id`. Leia o motivo do dead-letter e o número de entregas.
2. Com a remessa recuperada, remova **só essa** mensagem e justifique por que ela já não é necessária.

Detalhes em [intervenções](interventions.md#i4-e06-inspecionar-e-encerrar-uma-mensagem-da-dlq).

## Opcional avançado: falha de entrega do Event Grid

**Indisponível hoje** e fora dos 35 minutos. A falha ocorre antes da fila, quando o Event Grid não consegue entregar. O cenário original remove a role de envio do topic e exige escrita de RBAC. Uma alternativa mais restrita é mudar o status da fila para **Send Disabled**. Nenhuma permissão será criada agora.

Mesmo sem executar, responda: o cliente receberia 202? Em qual lugar o evento ficaria, e por quanto tempo?

## Dicas

<details><summary>Dica 1</summary>

Um evento com falha não cria recibo. Para a plataforma, ele nunca aconteceu.

</details>
<details><summary>Dica 2</summary>

`projection_blocked` tem duas causas: falta o evento anterior, ou a sequência já foi ocupada. O histórico mostra qual.

</details>
<details><summary>Dica 3</summary>

Timeout não significa falha: a API pode ter aceitado o evento. Repetir só é seguro com o mesmo corpo.

</details>
<details><summary>Dica 4</summary>

Espera sugerida: `random.uniform(0, min(30, 2 ** tentativa))`. O sorteio evita que muitos clientes repitam juntos.

</details>

## Evidências

- Tabela de triagem.
- Histórico antes da recuperação, depois dela e após o reenvio extra.
- `cliente.py` com a saída `ok`.
- Decisão da atividade 4.

## Critérios para o Assessment futuro

- Separa falha recuperável de conflito permanente, com evidência.
- Recupera na ordem correta, com o evento original.
- O cliente preserva o corpo, limita tentativas e não repete 400 ou 401.

## Dependências e permissões

E04 e E05. App roles de envio e leitura e consulta de logs, comprovadas na homologação. A recuperação pelo reenvio segue o código e os testes locais; será conferida no LAB.

## Impacto e restauração

A remessa do E04 fica em `IN_TRANSIT`. As mensagens permanecem na DLQ até o Cleanup, sem efeito no estado.

## Equivalência na AWS

| Azure | AWS-001 |
| --- | --- |
| Peek e reenvio no Service Bus Explorer | Polling e DLQ redrive no console da SQS |
| Sessions | Fila FIFO com message group |
| Lock e abandono imediato | Visibility timeout |

O redrive da SQS move a mensagem. O reenvio do Service Bus Explorer envia uma cópia e mantém a original. Que cuidado cada um exige?

[Solução](solutions/e06.md)
