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

**Inspecionar e encerrar só a sua mensagem na DLQ**, pelo Service Bus Explorer. Está **aprovada conceitualmente e ainda sem permissão**. Entra depois da atividade 2.

1. Na fila `shipments`, abra o **Service Bus Explorer** em **Peek Mode**, escolha **DeadLetter** e depois **Peek from start**. Peek não remove nada.
2. Encontre a mensagem cujo corpo tem o seu `event_id` (`e04-<seu nome>-2`). Anote o **Sequence Number**, o número de entregas e o motivo do dead-letter.
3. Mude para **Receive Mode**, confira que **DeadLetter** continua selecionado e receba em **PeekLock**, com a quantidade de mensagens vista no passo 1.
4. Selecione **só** a linha com o Sequence Number anotado, confira o corpo e use **Complete**. Nas demais, use **Abandon lock**.
5. Repita o Peek: a sua mensagem sumiu, e as outras continuam.

O lock dura 1 minuto. Se ele expirar, o Complete falha e nada é removido; recomece no passo 3.

> **Nunca use ReceiveAndDelete nem Purge, e não receba mensagens com Queue selecionado.** Se a sua mensagem não aparecer, se a seleção individual não estiver disponível ou se houver dúvida, pare. A recuperação já foi concluída pela API, e a mensagem pode ficar na DLQ até o Cleanup.

Detalhes em [intervenções](interventions.md#i4-e06-inspecionar-e-encerrar-uma-mensagem-da-dlq).

## Opcional avançado: falha de entrega do Event Grid

**Aprovado conceitualmente, ainda sem permissão** e fora dos 35 minutos. A falha ocorre antes da fila, quando o Event Grid não consegue entregar:

1. Mude o status da fila para **Send Disabled** e envie um evento válido.
2. Nas métricas do topic, procure falhas de entrega. Confirme que a fila não recebeu a mensagem.
3. Em até 10 minutos, volte o status para **Active** e espere a nova tentativa, que pode levar 5 minutos ou mais.
4. Confirme o evento no histórico. Se ele demorar, reenvie o mesmo arquivo: a entrega atrasada será tratada como `duplicate`.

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
