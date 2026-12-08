# E08 — Performance, FinOps & Lifecycle

**Tempo:** 25 min · **Atividades:** Observação, Configuração, Trade-offs

## Objetivo de aprendizagem

Relacionar desempenho, custo e volume, escolher a otimização certa para cada escala e provar que um ambiente foi encerrado.

## Contexto

A plataforma vai passar de 1.000 para 100.000 eventos por mês. O financeiro quer uma previsão e um corte. A segurança quer a prova de que o ambiente de testes foi mesmo destruído.

## Desafio

Aponte o maior custo em cada volume, proponha **um** corte para cada caso e diga que evidência aceitaria como prova de encerramento.

## Atividades

### 1. Observação: medir antes de otimizar (6 min)

Carregue as [funções de terminal](README.md#funções-de-terminal), entre e meça dez leituras de cada tipo com uma remessa sua:

```sh
entrar
medir() { for i in $(seq 10); do chamar -o /dev/null -w '%{time_total}\n' "$1"; done | sort -n | sed -n '5p;10p'; }
medir "$API/shipments/E05-ana-001"   # mediana e pior caso, em segundos
medir "$API/shipments?limit=20"
```

Após cerca de 3 minutos, veja quantas RUs a listagem consumiu:

```kusto
AppTraces
| where TimeGenerated > ago(1h) and Message has "list_read"
| extend m = parse_json(Message)
| summarize leituras = count(), media_RU = avg(todouble(m.request_charge))
```

O pior caso tem a mesma causa da mediana? Use o que você aprendeu no E03.

### 2. Trade-offs: custo por volume (9 min)

Preços retail de East US 2 em 08/12/2026, em USD. Ignore as franquias:

| Item | Preço | Consumo por evento |
| --- | --- | --- |
| Service Bus Standard | 10,00 por mês, com 13 milhões de operações | Poucas operações |
| Functions, sob demanda | 0,000026 por GB-s | 2 execuções × 1 s × 2 GB |
| API Management | 0,035 por 10 mil chamadas | 1 chamada |
| Event Grid | 0,06 por 100 mil operações | 2 operações |
| Cosmos DB Serverless | 0,25 por milhão de RUs | 30 RUs, hipótese |

1. Calcule o total mensal para 1.000 e para 100.000 eventos.
2. Qual item domina em cada volume? A partir de quantos eventos o líder muda?
3. Proponha um corte para cada volume e diga o que se perde.

### 3. Configuração: testar o corte (3 min)

O módulo fixa `instanceMemoryMB = 2048`, e o Flex Consumption aceita 512. Estime a economia em 100.000 eventos. Que medição você exigiria antes de aprovar a mudança?

### 4. Observação: provar o encerramento (7 min)

Abra o último **Cleanup** concluído em [Actions](https://github.com/RnN90/ecel-azure-001-serverless-logistics/actions/workflows/cleanup.yml) e encontre a quantidade destruída, o state final e o resultado da reconciliação. Depois, julgue este caso real do AWS-001:

> Terraform: 35 recursos destruídos. State vazio. O índice de tags da AWS ainda lista um User Pool. A leitura direta desse recurso devolve `ResourceNotFoundException`. A reconciliação automática reprovou.

1. O ambiente foi encerrado? Qual fonte vale mais?
2. E se a leitura direta devolvesse `AccessDenied`?
3. O resultado histórico da pipeline deveria ser alterado para sucesso?

## Intervenção no Portal

Nenhuma recomendada. O encerramento pertence à pipeline, com aprovação humana, e excluir recursos pelo Portal quebraria o state. O [Cost analysis](https://learn.microsoft.com/azure/cost-management-billing/costs/assign-access-acm-data) exige ao menos `Cost Management Reader`, que o participante não tem. Os dados de custo também demoram a aparecer, muitas vezes depois do fim de um LAB curto.

## Dicas

<details><summary>Dica 1</summary>

Separe custo fixo, que existe sem nenhum evento, de custo variável.

</details>
<details><summary>Dica 2</summary>

Functions por evento: 2 × 1 × 2 × 0,000026 = USD 0,000104. Divida o custo fixo por esse valor.

</details>
<details><summary>Dica 3</summary>

Um índice é uma cópia atualizada com atraso. "Não encontrei" e "não tenho permissão para ver" são respostas diferentes.

</details>

## Evidências

- Mediana e pior caso das duas consultas, com a média de RUs.
- Tabela de custos para os dois volumes e o ponto de virada.
- Um corte por volume, com a perda aceita.
- Parecer sobre o encerramento.

## Critérios para o Assessment futuro

- Separa custo fixo de variável e calcula o ponto de virada.
- Cada corte vem com uma perda e uma medição de controle.
- Aceita ausência só com prova direta e preserva o resultado histórico.

## Dependências e permissões

E03 e E05. App role de leitura e consulta de logs, comprovadas na homologação. Conta no GitHub para ver o resumo do Cleanup.

## Impacto e restauração

Vinte leituras na API. Ao terminar, execute `sair`. O Cleanup é disparado só pelo responsável pelo LAB.

## Equivalência na AWS

| Azure | AWS-001 |
| --- | --- |
| Service Bus Standard, com preço-base | SQS, sem preço-base |
| Functions com mínimo de 1 s por execução | Lambda cobrada por milissegundo |
| Resource group vazio como prova | Tags e inventário por serviço |

Com 1.000 eventos por mês, qual das duas arquiteturas custa menos parada, e por quê?

[Solução](solutions/e08.md)
