# E04 — Event-Driven Architecture

**Tempo:** 30 min · **Atividades:** Observação, Diagnóstico, Configuração, Trade-offs

## Objetivo de aprendizagem

Distinguir aceite de processamento, seguir um evento pelos serviços gerenciados e acrescentar um consumidor sem mudar o produtor.

## Contexto

Um parceiro integrou o sistema dele e abriu um chamado: "Enviei a atualização, recebi **202**, e a remessa não existe. Vocês perderam meu evento." Na mesma semana, o marketing pediu um aviso ao cliente sempre que uma remessa for entregue.

## Desafio

Encontre o evento do parceiro e prove o que aconteceu com ele. Depois, desenhe o aviso de entrega sem alterar a ingestão nem a consumidora atual.

## Atividades

### 1. Diagnóstico: reproduzir o chamado (5 min)

Carregue as [funções de terminal](README.md#funções-de-terminal) e envie só o segundo evento de uma remessa nova:

```sh
EU=ana   # seu nome, sem espaços ou acentos
entrar
evento e04-transito "e04-$EU-2" "E04-$EU-001" 2 "e04-$EU"
enviar e04-transito
historico "E04-$EU-001"
```

Anote os dois códigos HTTP. Quem garantiu o 202 e o que exatamente foi garantido?

**Guarde o arquivo e não corrija a remessa.** Ela será recuperada no E06.

### 2. Observação: seguir o evento (10 min)

A telemetria leva cerca de 3 minutos. No Portal, preencha:

| Etapa | Onde olhar | O que encontrou |
| --- | --- | --- |
| Publicação e entrega | Event Grid topic, **Metrics**: `Published Events` e `Delivered Events` | |
| Fila | Service Bus, fila `shipments`: mensagens ativas e em dead-letter | |
| Processamento | Log Analytics, consulta abaixo | |

```kusto
AppTraces
| where TimeGenerated > ago(1h) and Message startswith "{"
| extend m = parse_json(Message)
| where tostring(m.correlation_id) == "e04-ana"
| project TimeGenerated, outcome = tostring(m.outcome), evento = tostring(m.event_id)
| order by TimeGenerated asc
```

Onde o evento está agora? Por que ele foi entregue tantas vezes?

### 3. Configuração: um novo consumidor (10 min)

Na cópia local, crie `terraform/environments/lab/e04.tf` com:

- uma fila `notifications` no mesmo namespace;
- uma subscription no topic atual que entregue só eventos `DELIVERED`;
- a permissão que falta para o Event Grid entregar na fila nova.

Antes de executar, preveja o número em `Plan:`. Confira:

```sh
terraform test -no-color -verbose -filter=tests/consumer_access.tftest.hcl | grep -E '^Plan:|Error'
```

### 4. Trade-offs: dois serviços de mensagens? (5 min)

Um colega sugere remover o Event Grid e publicar direto no Service Bus. O que se ganha e o que se perde, hoje e depois do pedido do marketing?

## Intervenção no Portal

**Pausar o consumo da fila**, com envio ativo. É a melhor forma de ver o desacoplamento. Está **aprovada conceitualmente e ainda sem permissão**. Quando liberada, substitui a atividade 4, que passa a ser discutida na correção.

1. Na fila `shipments`, mude o status para **Receive Disabled**.
2. Crie três remessas pelo frontend. Preveja o código HTTP e o que a tela mostrará após 30 segundos.
3. Veja as mensagens ativas crescerem.
4. Em até 10 minutos, volte o status para **Active**. Meça o tempo até a fila esvaziar e confirme que o status ficou **Active**.

Detalhes em [intervenções](interventions.md#i3-e04-pausar-o-consumo-da-fila).

## Dicas

<details><summary>Dica 1</summary>

O 202 é emitido pela ingestão. Veja em `functions/ingestion/function_app.py` o que precisa dar certo antes dele.

</details>
<details><summary>Dica 2</summary>

Compare `max_delivery_count` da fila com o número de linhas da consulta. A amostragem pode esconder algumas.

</details>
<details><summary>Dica 3</summary>

O filtro é um `advanced_filter` com `string_in` na chave `data.status`. O módulo `transport` mostra uma subscription completa e a role usada pela fila atual.

</details>
<details><summary>Dica 4</summary>

O módulo não exporta o ID do namespace nem a identidade do topic. O primeiro sai de `split("/queues/", module.transport.queue_id)[0]`. Para a segunda, use um GUID fictício no teste e registre a pendência.

</details>

## Evidências

- Códigos HTTP do envio e da consulta.
- Tabela da atividade 2, com a localização final do evento.
- `e04.tf`, previsão e resultado do plan.
- Resposta ao parceiro, em até três frases e sem jargão.

## Critérios para o Assessment futuro

- A resposta separa aceite, entrega e processamento.
- O evento é localizado com pelo menos duas fontes independentes.
- O consumidor novo tem fila própria, filtro e permissão restrita à fila.

## Dependências e permissões

E01 recomendado. App roles de envio e leitura, consulta de logs e métricas, comprovadas na homologação. O Terraform local não usa credenciais.

## Impacto e restauração

Uma mensagem fica na DLQ até o E06 ou o Cleanup. Remova `e04.tf` ao terminar e mantenha `local/exercises/e04-transito.json`.

## Equivalência na AWS

| Azure | AWS-001 |
| --- | --- |
| Event Grid topic e subscription com filtro | EventBridge bus e rule com event pattern |
| Service Bus queue | SQS |
| `MaxDeliveryCount` e DLQ embutida na fila | `maxReceiveCount` e uma segunda fila como DLQ |
| Dead-letter do Event Grid em Blob | DLQ do target do EventBridge, em SQS |

Na SQS, a mensagem com falha só reaparece depois do visibility timeout, de 90 s no AWS-001. Como isso muda a chance de um evento fora de ordem se resolver sozinho?

[Solução](solutions/e04.md)
