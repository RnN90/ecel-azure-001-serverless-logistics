# E07 — Observability & Troubleshooting

**Tempo:** 25 min · **Atividades:** Diagnóstico, Configuração, Trade-offs

## Objetivo de aprendizagem

Reconstruir um incidente a partir de um correlation ID, reconhecer lacunas da telemetria e criar um alerta que teria avisado antes do cliente.

## Contexto

O suporte recebeu só isto: "Processo `e05-ana`. Quatro envios aceitos, um aparece no sistema. O que houve?" Quem atendeu o caso não está disponível. Você tem a telemetria.

## Desafio

Responda ao cliente com uma linha do tempo comprovada e diga qual alerta teria revelado o problema antes dele.

## Preparação

Use os eventos do E05. Se eles não existirem neste ciclo, refaça a atividade 1 daquele guia.

## Atividades

### 1. Diagnóstico: a linha do tempo (10 min)

Escreva a consulta a partir deste início:

```kusto
AppTraces
| where TimeGenerated > ago(1d) and Message startswith "{"
| extend m = parse_json(Message)
| where tostring(m.correlation_id) == "e05-ana"
```

Ela deve mostrar, em ordem, horário, Function (`AppRoleName`), `event_id` e `outcome`. Depois responda:

1. Quantos envios foram aceitos e qual foi o desfecho de cada um?
2. `OperationId` liga a ingestão ao processamento? Compare com `correlation_id`.

### 2. Diagnóstico: o que a telemetria não mostra (5 min)

1. Event Grid e Service Bus não aparecem em `AppTraces`. Que métricas provam a passagem por eles?
2. Compare as entregas que você vê com as 10 esperadas para cada falha. Se faltarem registros, qual é a explicação mais provável? `ItemCount` ajuda?
3. Uma linha ausente prova que algo não aconteceu?

### 3. Configuração: o alerta que faltou (7 min)

Na cópia local, crie `terraform/environments/lab/e07.tf` com um `azurerm_monitor_metric_alert` que dispare quando a fila `shipments` tiver mensagens na DLQ. Escolha janela, frequência e severidade. Confira:

```sh
terraform test -no-color -verbose -filter=tests/consumer_access.tftest.hcl | grep -E '^Plan:|Error'
```

### 4. Trade-offs: alerta útil ou ruído? (3 min)

A DLQ já tem mensagens de conflitos permanentes. O seu alerta ajudaria amanhã ou ficaria sempre aceso? O que você mudaria?

## Intervenção no Portal

**Criar o alerta e vê-lo disparar.** Está **aprovada conceitualmente e ainda sem permissão**. Quando liberada, substitui a atividade 3.

1. No Service Bus, em **Alerts**, crie a regra `e07-<seu nome>` no resource group do LAB, com a métrica de dead-letter da fila `shipments` maior que 0 e **sem action group**. Se o Portal recusar a criação, anote a operação negada e use o terminal, com `EU` definido e depois de `entrar`:

   ```sh
   BUS=$(az_lab resource list -g rg-ecel-azure001-lab --resource-type Microsoft.ServiceBus/namespaces --query '[0].id' -o tsv)
   az_lab monitor metrics alert create -g rg-ecel-azure001-lab -n "e07-$EU" --scopes "$BUS" --evaluation-frequency 1m --window-size 5m \
     --condition "max DeadletteredMessages > 0 where EntityName includes shipments" -o none
   ```

2. A DLQ já tem mensagens dos exercícios anteriores. Espere o disparo em **Alerts** e relacione-o com a atividade 4.

**Restauração obrigatória:**

1. Em **Alerts**, **Alert rules**, exclua a sua regra. Pelo terminal: `az_lab monitor metrics alert delete -g rg-ecel-azure001-lab -n "e07-$EU"`.
2. Comprove a ausência. A saída precisa ser vazia, sem mensagem de erro:

   ```sh
   az_lab monitor metrics alert list -g rg-ecel-azure001-lab --query "[?starts_with(name, 'e07-')].name" -o tsv
   ```

O alerta já disparado pode continuar no histórico; o que precisa sumir é a regra. O Cleanup recusa recursos desconhecidos no resource group e não os exclui por você.

Detalhes em [intervenções](interventions.md#i5-e07-criar-e-excluir-um-alerta-da-dlq).

## Dicas

<details><summary>Dica 1</summary>

`project` escolhe as colunas e `order by TimeGenerated asc` monta a sequência. Para resumir, `summarize sum(ItemCount) by` evento e outcome.

</details>
<details><summary>Dica 2</summary>

`samplingSettings` está ativo nos três `host.json`. Com amostragem, um registro pode representar vários.

</details>
<details><summary>Dica 3</summary>

A métrica é `DeadletteredMessages`, no namespace `Microsoft.ServiceBus/namespaces`, com a dimensão `EntityName`. O recurso monitorado é o namespace do Service Bus.

</details>

## Evidências

- Consulta e linha do tempo.
- Lista de lacunas, cada uma com a fonte alternativa usada.
- `e07.tf` e resultado do plan ou, na intervenção, o disparo e a listagem vazia após a exclusão.
- Resposta ao cliente, em até quatro frases.

## Critérios para o Assessment futuro

- Cada afirmação da linha do tempo tem uma fonte.
- Reconhece que ausência de log não prova ausência de evento.
- O alerta tem métrica, escopo e limiar coerentes e uma ação esperada de quem o recebe.

## Dependências e permissões

E05. Consulta de logs e métricas, comprovada na homologação. O Terraform local não usa credenciais.

## Impacto e restauração

Sem a intervenção, nenhum impacto no Azure. Com ela, o exercício só termina com a regra excluída e a listagem vazia. Remova `e07.tf`.

## Equivalência na AWS

| Azure | AWS-001 |
| --- | --- |
| Log Analytics e KQL | CloudWatch Logs Insights |
| Application Insights | X-Ray |
| Metric alert | CloudWatch alarm |
| `DeadletteredMessages` na própria fila | `ApproximateNumberOfMessagesVisible` na fila DLQ |

O `correlation_id` faz parte do contrato v1, igual nas duas clouds. Por que isso vale mais do que o tracing de cada provedor?

[Solução](solutions/e07.md)
