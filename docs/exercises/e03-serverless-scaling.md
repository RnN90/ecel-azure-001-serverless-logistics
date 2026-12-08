# E03 — Serverless Computing & Scaling

**Tempo:** 25 min · **Atividades:** Diagnóstico, Configuração, Trade-offs

## Objetivo de aprendizagem

Medir cold start e processamento assíncrono, entender o que limita a escala e decidir com números se vale pagar por instâncias sempre prontas.

## Contexto

O atendimento reclama: "às vezes a remessa atualiza na hora, às vezes demora mais de dez segundos". Um colega propõe manter uma instância da Function consumidora sempre ligada. O financeiro quer saber se compensa.

## Desafio

Descubra onde o tempo é gasto, meça e recomende: manter como está ou pagar para reduzir a espera?

## Atividades

### 1. Diagnóstico: provocar e medir (10 min)

1. No frontend, crie a remessa `E03-<seu nome>-001`. Se o LAB estava parado, este evento deve encontrar a plataforma fria.
2. Assim que ela for confirmada, registre **Em trânsito** e depois **Entregue**.
3. Espere cerca de 3 minutos pela telemetria. Enquanto isso, faça a atividade 2.
4. No Portal, abra o Log Analytics workspace do LAB, em **Logs**, e execute:

```kusto
AppTraces
| where TimeGenerated > ago(1h) and Message startswith "{"
| extend m = parse_json(Message)
| extend outcome = tostring(m.outcome), remessa = tostring(m.shipment_id), evento = tostring(m.event_id)
| where remessa startswith "E03-"
| summarize aceito = minif(TimeGenerated, outcome == "accepted"), aplicado = minif(TimeGenerated, outcome == "applied") by remessa, evento
| extend segundos = round((aplicado - aceito) / 1s, 1)
| order by aceito asc
```

Compare o primeiro evento com os outros. O tempo medido inclui a espera pelo início da Function de ingestão?

### 2. Observação: limites configurados (5 min)

Preencha a tabela com o Portal (Function App, **Settings**, **Scale and concurrency**) e o código:

| Parâmetro | Ingestão | Consumidora |
| --- | --- | --- |
| Memória por instância | | |
| Máximo de instâncias | | |
| Instâncias always ready | | |
| Execuções simultâneas por instância | | |

Quantas mensagens a consumidora processa ao mesmo tempo, no máximo?

### 3. Configuração: limitar a escala com segurança (5 min)

Na cópia local, em `terraform/environments/lab`:

```sh
terraform test -var max_instances_per_app=0
terraform test -var max_instances_per_app=10
```

1. Por que o primeiro falha, e em que momento uma pipeline real pararia?
2. Com 10 instâncias, o que acontece com 2.000 eventos que chegam de uma vez: perda, erro ou espera?

### 4. Trade-offs: a conta do colega (5 min)

Considere um dia com 1.000 eventos, cada um com até 1 s de execução na consumidora:

1. quantos GB-s são consumidos sob demanda?
2. quantos GB-s uma instância always ready reserva em 24 h, mesmo sem eventos?
3. quanto custa cada opção por mês? Use USD 0,000026 por GB-s sob demanda e USD 0,000004 por GB-s de reserva (East US 2, 08/12/2026).

Faça a recomendação em até três frases e diga qual número do negócio mudaria a sua decisão.

## Intervenção no Portal

**Ligar uma instância always ready na consumidora e repetir a medição.** Está **indisponível hoje**, e a recomendação é adiar: a permissão de escala também permite agir com a identidade que grava no Cosmos DB. Se for liberada, substitui a atividade 3:

1. Em **Scale and concurrency**, defina 1 instância always ready para a function `consume`.
2. Com a plataforma parada há alguns minutos, envie um evento e compare o tempo com o da atividade 1.
3. Volte o valor a **0** e confira na tela. O próximo plan provavelmente não mostrará o esquecimento.

Detalhes em [intervenções](interventions.md#i2-e03-ligar-uma-instância-always-ready).

## Dicas

<details><summary>Dica 1</summary>

A aplicação registra `accepted` quando a ingestão termina e `applied` quando a consumidora grava. O que fica de fora desse intervalo?

</details>
<details><summary>Dica 2</summary>

A concorrência da consumidora está em `functions/consumer/host.json`. A da ingestão segue o padrão da plataforma para apps Python: consulte [Concurrency in Azure Functions](https://learn.microsoft.com/azure/azure-functions/functions-concurrency).

</details>
<details><summary>Dica 3</summary>

GB-s = memória em GB × segundos. O Flex Consumption cobra no mínimo 1 s por execução.

</details>

## Evidências

- Resultado da consulta, com o primeiro evento e os seguintes.
- Tabela de limites e o máximo de mensagens simultâneas.
- Respostas da atividade 3.
- Cálculo em GB-s e em USD, com a recomendação.

## Critérios para o Assessment futuro

- A medição separa o tempo da consumidora do tempo total visto pelo usuário.
- O limite simultâneo considera instâncias e concorrência por instância.
- A recomendação usa os números calculados e cita uma condição que a mudaria.

## Dependências e permissões

Frontend acessível. App roles de envio e leitura e consulta ao Log Analytics, comprovadas na homologação. A tela **Scale and concurrency** está prevista na role `Reader` e será conferida na validação; se for recusada, use o código.

## Impacto e restauração

Cria uma remessa sintética, removida com o Cleanup. O Terraform local não muda nenhum arquivo.

## Equivalência na AWS

| Azure Functions Flex | AWS Lambda no AWS-001 |
| --- | --- |
| Máximo de instâncias por app | Reserved concurrency por função |
| Always ready | Provisioned concurrency |
| 2.048 MB por instância | 256 MB por função |
| Uma mensagem por execução | Batch de até 5 mensagens, com falha parcial |

Na Lambda, cada ambiente atende uma invocação por vez. No Flex, uma instância pode atender várias. Como isso muda o cálculo do limite?

[Solução](solutions/e03.md)
