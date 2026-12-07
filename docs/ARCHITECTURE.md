# Arquitetura do AZURE-001

O AZURE-001 reproduz na Azure o núcleo do AWS-001, com o mesmo contrato v1 e os mesmos casos de teste. A implementação local foi homologada como LOCAL_RELEASE_READY em 02/12/2026. O LAB usa dados sintéticos, Terraform, Python e GitHub Actions como destino de CI/CD. Deployment, exercício cloud, assessment e teardown dependem de autorizações posteriores. [ADR do núcleo](decisions/001-nucleo-serverless.md)

## Fluxo e contrato

```mermaid
flowchart LR
    A[Cliente Entra com app role] -->|POST com token| B[APIM Consumption]
    B -->|Managed Identity, audience fixo| C[Function Flex de ingestão]
    C -->|CloudEvents 1.0| D[Event Grid custom topic]
    D -->|identidade do topic| E[Service Bus queue]
    D -. falha de entrega .-> F[Blob dead-letter privado]
    E -->|PeekLock, 1 mensagem| G[Function Flex consumidora]
    E -. MaxDeliveryCount 10 .-> H[DeadLetterQueue]
    G -->|transactional batch| I[(Cosmos DB NoSQL Serverless)]
```

O produtor chama `POST /logistics/shipments/events` com token Entra e app role `Shipment.Submit`. O [contrato v1](../contracts/v1/README.md) é byte a byte o do AWS-001 aprovado em `d7764d4` (árvore `contracts/v1` `7a7538f`). Ele define os oito campos, o limite de 4 KiB, as transições `CREATED → IN_TRANSIT → DELIVERED`, a ordenação por sequência e o SHA-256 canônico. O CloudEvent envolve o evento sem alterá-lo.

A ingestão responde 202 somente após a confirmação do Event Grid. Uma falha ou resposta ambígua gera 503, e o cliente repete o mesmo `event_id`. A consumidora é a única escritora. Num transactional batch na partição `/shipment_id`, ela cria o recibo `event:<event_id>` e cria ou avança a projeção com `if_match_etag`. Em 409/412 ou resposta ambígua, relê recibo e projeção, e somente um hash idêntico permite ack. 429 tem retry limitado que respeita `x-ms-retry-after-ms`. Gap, conflito e falha inconclusiva lançam exceção: o host devolve a mensagem, e o Service Bus a leva à DLQ depois de 10 entregas.

## Consulta de remessas

`GET /logistics/shipments/{shipment_id}` usa o mesmo APIM e uma Function App Flex dedicada. O [contrato de consulta](../contracts/query-v1/README.md) é byte a byte o do AWS-001.

- **Autorização por operação.** A policy reconhece quatro operações: `submit-shipment-event` exige `Shipment.Submit`; `get-shipment`, `get-shipment-events` e `list-shipments` exigem `Shipment.Read`. Tenant e audience são os mesmos. Qualquer outra operação recebe 403, inclusive uma criada sem alterar a policy.
- **Identidade.** A Function `query` tem uma role Cosmos própria, só com `items/read`, `executeQuery` e `readChangeFeed` no container, sem escrita, e a role `metadata` existente na conta. A Microsoft [exige as duas últimas](https://learn.microsoft.com/azure/cosmos-db/nosql/reference-data-plane-security) para queries pelo SDK; o código não lê o change feed. O Cosmos não separa projeção e recibos do mesmo container: o código faz apenas o point read de `projection` e a query da listagem.
- **Backend.** Easy Auth restrito à identidade do APIM, storage e rede iguais aos da ingestão.
- **Ordenação.** A Function é criada depois da consumer, na mesma subnet. As operações são criadas uma por vez, depois de toda a API do módulo, e excluídas antes dela, para evitar o 412 do APIM.
- **Consistência.** A conta usa Session, e a consulta não compartilha a sessão da consumidora: uma leitura pode devolver um estado anterior por um instante.

### Histórico e listagem

O [contrato de coleções](../contracts/collections-v1/README.md) é byte a byte o do AWS-001.

- **Histórico.** A consumidora grava `event_id`, `sequence`, `status` e `occurred_at` de cada evento aplicado na projeção, no mesmo batch do recibo. A consulta é um point read. O desenho atende ao limite atual de três eventos por remessa e não é um modelo genérico de Event Sourcing.
- **Listagem.** Uma query parametrizada e ordenada por `shipment_id` lê só as projeções. Ela é cross-partition, porque cada remessa é uma partição lógica, e usa a política de indexação padrão do container. O consumo cresce com o número de partições físicas; no volume do LAB, espera-se uma.
- **Limites.** No máximo 101 itens por chamada, 3 s por leitura e 5 s para iniciar novas páginas internas. Somada a leitura em andamento, a operação termina em cerca de 8 s, além da obtenção do token da Managed Identity. Cada listagem registra no log o número de requisições e as RUs.
- **Ordem.** A função recusa com 503 uma página fora da ordem ASCII, em vez de pular remessas.

## Equivalência com o AWS-001

| AWS-001 | AZURE-001 | Diferença justificada |
| --- | --- | --- |
| HTTP API com IAM/SigV4 | APIM Consumption com `validate-azure-ad-token` | O cliente usa token Entra com app role. O APIM chama o backend por Managed Identity, e o Easy Auth da Function rejeita acesso direto (401). |
| Lambda de ingestão | Function Flex Python 3.13, HTTP | Identidade de storage separada da identidade de negócio. Rede pública somente na ingestão, protegida pelo Easy Auth. |
| EventBridge + DLQ do target | Event Grid custom topic + dead-letter Blob privado | O topic entrega com identidade própria, somente na fila e no container de dead-letter. |
| SQS + DLQ de processamento | Service Bus Standard, queue com `$DeadLetterQueue` | Sem duplicate detection nem sessions: a idempotência é exercitada pelo contrato. |
| Lambda consumidora com batch parcial | Function Flex, trigger Service Bus, uma mensagem por invocação | Sem `partial batch failure`. O ack depende do retorno normal. |
| DynamoDB TransactWriteItems | Cosmos DB NoSQL Serverless, transactional batch | Role customizada com `read`, `create` e `replace` no container, exatamente as operações usadas. |
| CloudWatch e X-Ray | Application Insights workspace-based e Log Analytics | Autenticação Entra, sampling, limite diário e retenção de 30 dias. Logs sem payload. |
| S3 state e plans | Backend `azurerm` e containers da Federation | Lease nativo, Entra/OIDC e key exclusiva, sem Shared Key, SAS ou state local. |

## Limites de confiança e identidades de runtime

| Identidade | Concessão | Escopo |
| --- | --- | --- |
| APIM (system-assigned) | Autorizada pelo Easy Auth da ingestão e da consulta (`allowed_identities`) | Functions de ingestão e consulta |
| Ingestão (system-assigned) | `EventGrid Data Sender` | Topic do LAB |
| Event Grid topic (system-assigned) | `Azure Service Bus Data Sender` e `Storage Blob Data Contributor` | Queue `shipments` e container de dead-letter |
| Consumidora (system-assigned) | `Azure Service Bus Data Receiver` e roles Cosmos customizadas (metadata e escrita) | Queue `shipments`, conta (metadata) e container `shipments` |
| Consulta (system-assigned) | Roles Cosmos customizadas (metadata, `items/read`, `executeQuery` e `readChangeFeed`) | Conta (metadata) e container `shipments` |
| Funções (system-assigned) | `Monitoring Metrics Publisher` | Application Insights do LAB |
| Storage de cada Function (user-assigned) | `Storage Blob Data Owner` | Storage de runtime da própria Function |

Event Grid, Service Bus, Cosmos DB, Log Analytics, Application Insights e contas Blob operam com local auth desabilitada. Os storages de runtime negam acesso fora da subnet do LAB, e o Cosmos DB aceita somente a subnet com service endpoint. O consumer não tem ingresso público. O resumo do plan na pipeline reprova roles fora dessa allowlist ou concessões fora do resource group do LAB.

## Repositório, módulos e backend

O root `terraform/environments/lab/` fixa Terraform 1.15.8, AzureRM 5.14.0, lockfile e backend parcial. Ele compõe módulos do catálogo `ecel-modules` v0.2.0 (ADR-015), todos fixados pelo SHA completo do commit do release:

- `transport` (`modules/azure/event-grid-servicebus`): topic, namespace, fila `shipments`, dead-letter e subscription de `shipment.status.updated`;
- `shipments` (`modules/azure/cosmos-sql-serverless`): conta, database `logistics`, container `shipments` e roles Cosmos;
- `monitoring` (`modules/azure/log-analytics-app-insights`): workspace e Application Insights;
- `ingestion`, `consumer` e `query` (`modules/azure/function-app-flex`): plan FC1, storage, identidade e Function;
- `api` (`modules/azure/apim-consumption-api`): APIM por ciclo, API, operação e a policy de `policy.xml.tftpl`.

`moved.tf` registra a correspondência com os endereços anteriores. Configuração dos providers (incluindo `features` de APIM e Application Insights), concessões entre módulos e a policy da API ficam no root. Antes de criar qualquer recurso, um `precondition` exige os hashes das evidências de plataforma e capacidade. `resource_provider_registrations = "none"` impede que a pipeline registre providers. O resource group `rg-ecel-azure001-lab` pertence à Federation e não ao state do LAB.

O state fica na key `labs/azure-001/lab/terraform.tfstate` do container `tfstate-azure001`, com lease nativo, `use_azuread_auth` e OIDC. Os saved plans ficam no container `saved-plans-azure001`, com WORM desbloqueado de 1 dia. O storage da Federation fica em East US, e o workload, em East US 2.

## FinOps e teardown

Estimativa de engenharia retail para East US 2: cerca de USD 2,05 por 24 h, incluindo APIM Consumption, Flex Consumption, Event Grid, Service Bus Standard, Cosmos DB Serverless com storage, Log Analytics e storages de runtime. O preço-base do Service Bus Standard domina o custo em repouso. Preços do offer da assinatura e quota Flex são confirmados na evidência de capacidade antes do primeiro plan. O budget alerta, mas não interrompe despesas. A camada de consulta acrescenta menos de USD 0,10 por 1.000 consultas, sem franquia: Flex on-demand a USD 0,000026 por GB-s (cerca de USD 0,05, supondo 1 s a 2 GB por consulta), APIM a USD 0,035 por 10 mil chamadas e Cosmos DB a USD 0,25 por milhão de RUs (Retail Prices API, East US 2, 07/12/2026). A listagem segue essa mesma ordem de custo: mesmo a 10 RUs por página, hipótese a medir na homologação, mil páginas custam USD 0,0025 de Cosmos DB.

Todos os recursos compatíveis recebem as tags `program`, `lab_id`, `managed_by`, `lifecycle`, `cost_center`, `data_classification=synthetic`. O lifecycle é sob demanda: o LAB fica provisionado até o owner disparar `cleanup.yml`, sem destruição automática. O cleanup:

- revisa o destroy plan e verifica que ele contém somente deletes;
- confirma state vazio e ausência de recursos no resource group do LAB;
- registra resíduos fora do RG para reconciliação humana, como APIM Consumption em soft delete.

Foundation, Federation, backend e demais LABs ficam fora do escopo.

## Exercício, aceite e publicação

1. O aceite mínimo da pipeline é somente leitura:
   - no-op plan e inventário;
   - Functions `Running`;
   - acesso direto à ingestão e à consulta negado com 401;
   - consumer negado com 403;
   - APIM sem token negado com 401 nas quatro operações.
2. O exercício humano cobre:
   - 202 via APIM e consulta de cada estado;
   - cada app role recusada na operação da outra;
   - sequência 1–2–3, replay, conflito e ordem 3–2–1;
   - entrega negada no Event Grid;
   - DLQs e leitura da projeção;
   - logs sem payload.
3. O assessment registra esperado e observado, versão, duração, correlação, inventário e custo. Evidência insuficiente mantém o item pendente.

O ciclo editorial segue o [programa ECEL](https://github.com/RnN90/ecel/blob/main/docs/PROGRAM.md). No site pessoal, a publicação usa o template editorial e um Markdown em `content/blog/azure/` para renanortega.com.br. O texto apresenta:

- o problema logístico e o diagrama;
- a equivalência com o AWS-001;
- as alternativas e a escolha;
- a evidência de duplicidade e recuperação;
- os custos previstos e observados;
- o teardown, as limitações e o link para este repositório.

O passo a passo permanece no LAB. A publicação exige revisão de anonimização, build e aprovação editorial.
