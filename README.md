# AZURE-001 — Enterprise Serverless Logistics Platform

Primeiro LAB Azure do Enterprise Cloud Engineering Labs: projetar, construir, operar e investigar uma plataforma serverless de eventos logísticos na Azure, com o mesmo contrato funcional do [AWS-001](https://github.com/RnN90/ecel-aws-001-serverless-logistics).

![Licença: Apache 2.0](https://img.shields.io/badge/licen%C3%A7a-Apache%202.0-blue)

> **Estado atual.** Golden Path Azure homologado: Deploy (run 47411249451) e Cleanup com reconciliação (run 47408722102), registrados no histórico anterior a este baseline.

## Contexto

Uma operação logística recebe eventos de diversas origens ao longo do ciclo de vida das remessas. Esses eventos precisam ser processados de forma assíncrona e confiável. O estado de cada remessa precisa permanecer consistente, e qualquer falha de processamento precisa ser rastreável e recuperável.

O cenário, o contrato v1 e os casos de teste são os do AWS-001. Só mudam os serviços, as identidades e os SDKs. O exercício compara decisões equivalentes nas duas clouds: autenticação no ingresso, desacoplamento, entrega e processamento com DLQs distintas, escrita transacional, observabilidade, custo e cleanup verificável. Somente dados sintéticos.

## Objetivos de aprendizagem

Objetivos propostos. Ao concluir o LAB, o participante deverá ser capaz de:

- projetar uma arquitetura orientada a eventos na Azure e justificar as equivalências com o AWS-001 em ADRs;
- implementar processamento assíncrono resiliente, com Idempotency, Retry, PeekLock e Dead Letter;
- aplicar Managed Identities, RBAC de Data Plane e Least Privilege sem chaves ou SAS;
- investigar incidentes com Application Insights, Log Analytics e correlation ID;
- estimar, acompanhar e reduzir o custo da solução e executar um cleanup verificável.

## Arquitetura

```mermaid
flowchart LR
    CL[Cliente Entra] -->|token com Shipment.Submit| APIM[APIM Consumption]
    APIM -->|Managed Identity| ING[Function Flex de ingestão]
    ING -->|CloudEvents, Entra| EG[Event Grid custom topic]
    EG --> SB[Service Bus queue]
    EG -. falha de entrega .-> DL1[Blob dead-letter privado]
    SB -->|PeekLock| CON[Function Flex consumidora]
    SB -. MaxDeliveryCount .-> DL2[DeadLetterQueue]
    CON -->|transactional batch| DB[(Cosmos DB NoSQL Serverless)]
    CL -->|token com Shipment.Read| APIM
    APIM -->|Managed Identity| QRY[Function Flex de consulta]
    QRY -->|point read| DB
```

O APIM valida o token Entra do cliente com a app role da operação (`Shipment.Submit` no envio, `Shipment.Read` nas consultas) e chama a Function correspondente com Managed Identity. O Easy Auth da Function aceita somente o principal da APIM. A ingestão valida o corpo de até 4 KiB, publica um CloudEvent no Event Grid e responde 202 após a confirmação. O Service Bus entrega uma mensagem por invocação à consumidora, que não tem ingresso público. A consumidora grava recibo e projeção num transactional batch, na partição da remessa, com ETag contra escrita concorrente. Gap, conflito e falha inconclusiva deixam a mensagem para reprocessamento e eventual DLQ.

O nome e o hostname do APIM mudam a cada ciclo (`terraform_data.cycle`). Para chamar a API, inclusive nos exercícios hands-on, use sempre o output do ciclo corrente: `terraform -chdir=terraform/environments/lab output -raw shipment_api`.

Local auth fica desabilitada no Event Grid, Service Bus, Cosmos DB e contas Blob. A identidade de storage de cada Function é separada da identidade de negócio. Detalhes em [arquitetura](docs/ARCHITECTURE.md), [contrato v1](contracts/v1/README.md), [ADR-001](docs/decisions/001-nucleo-serverless.md), [ADR-002](docs/decisions/002-pipeline-driven-deployment.md) e [ADR-003](docs/decisions/003-deployment-integration.md).

## Competências e cobertura preliminar

| Competência | Evidência planejada |
| --- | --- |
| Event-Driven Architecture | Contrato v1 compartilhado com o AWS-001, ADRs e cenários de processamento |
| Resiliência e recuperação | Replay, conflito, ordem 3–2–1, DLQs e recuperação observada |
| Segurança | Managed Identities, RBAC de Data Plane, Easy Auth e ausência de chaves |
| Observability | Correlation ID, Application Insights e Log Analytics sem payload |
| FinOps | Estimativa regional, limites de uso e auditoria de resíduos |

As certificações-alvo ainda não foram definidas. Esta tabela não afirma cobertura de exame; a visão do programa está na [cobertura preliminar de certificações](https://github.com/RnN90/ecel/blob/main/docs/PROGRAM.md#cobertura-preliminar-de-certificações).

## Exercício local

`make quality` usa Python 3.13.18, Terraform 1.15.8, AzureRM 5.14.0, actionlint e o lock de qualidade do ECEL Template, todos verificados por SHA-256 em `governance/`. O gate `secrets` fica DEFERRED até 28/12/2026 pela RS-003 (ECEL-FND-013): o Gitleaks 8.24.3 do lock só tem a integridade verificada e nunca é executado. Com credenciais cloud no ambiente ou depois do prazo, o gate fica BLOCKED (exit 3), sem renovação automática. Controles compensatórios: GitHub Secret Scanning, Push Protection e revisão humana do diff. DEFERRED não conta como PASS: a conformidade integral é PARCIAL. `make release` acrescenta a auditoria de vulnerabilidades dos locks e o pacote implantável e exige acesso ao índice oficial, sem credenciais cloud.

```sh
python3 -B scripts/bootstrap_ci.py "$TOOLCHAIN"   # diretório novo
make terraform-modules TERRAFORM="$TOOLCHAIN/bin/terraform"   # única etapa com rede: módulos do catálogo por SHA
make release PYTHON="$TOOLCHAIN/bin/python3.13" UV="$TOOLCHAIN/bin/uv" \
  TERRAFORM="$TOOLCHAIN/bin/terraform" \
  ACTIONLINT="$TOOLCHAIN/bin/actionlint"
```

Os módulos vêm do catálogo [ecel-modules](https://github.com/RnN90/ecel-modules) v0.2.0, fixados pelo SHA completo do commit do release. `make terraform-modules` os adquire com `terraform get`. Os gates seguintes (`scripts/remote_modules.py`) conferem cada chamada `module` do HCL contra o manifest da aquisição, o SHA do clone e o conteúdo de cada cópia, e recusam módulos ausentes, divergentes ou alterados. Com um mirror local do provider correspondente ao lock, informe `PROVIDER_MIRROR=<diretório>`. Sem ele, o `init` usa o registry e verifica os hashes do `.terraform.lock.hcl`. O Terraform usa `init -backend=false -lockfile=readonly -get=false` e `validate`, sem credenciais. O Trivy analisa o root, com os módulos resolvidos pelo manifest, e cada módulo verificado.

`requirements.in` fixa as dependências diretas de cada Function. `requirements.lock` fixa a árvore transitiva com hashes, somente wheels, para Linux x86_64 e CPython 3.13. Para revisar uma atualização de dependência:

```sh
for app in ingestion consumer query; do
  "$TOOLCHAIN/bin/uv" --no-config pip compile "functions/$app/requirements.in" \
    --python "$TOOLCHAIN/bin/python3.13" --python-version 3.13 --python-platform x86_64-manylinux_2_28 \
    --generate-hashes --only-binary :all: --no-header -o "functions/$app/requirements.lock"
done
```

`make package` gera o ZIP fonte (`dist/<app>.zip`), sem dependências, para inspeção e referência de hash. O artefato de implantação é `dist/<app>-release.zip`, gerado por `make release-package` com as wheels do lock em `.python_packages/lib/site-packages`. É o layout que o Flex Consumption executa via OneDeploy sem remote build. Duas gerações independentes precisam ser idênticas, e o smoke importa cada Function App somente a partir do ZIP. ZIPs, caches e dependências vendorizadas nunca são versionados.

## Teste funcional autenticado

Com o LAB provisionado e as app roles `Shipment.Submit` e `Shipment.Read` atribuídas ao operador:

```sh
token=$(az account get-access-token --resource "api://$INGRESS_CLIENT_ID" --query accessToken -o tsv)
call() { printf 'header = "Authorization: Bearer %s"\n' "$token" | curl --config - --proto =https -sS -w ' %{http_code}\n' "$@"; }
for event in example in-transit delivered; do
  call -H 'Content-Type: application/json' --data-binary "@contracts/v1/$event.json" "$API/shipments/events"
  call "$API/shipments/shipment-001"   # repetir com backoff até a sequence esperada
done
call "$API/shipments/shipment-001/events"   # histórico
call "$API/shipments?limit=2"                # listagem; continuar com &next_token=<valor devolvido>
```

`$API` é `https://<apim>.azure-api.net/logistics` do ciclo corrente. O aceite exige `CREATED`, `IN_TRANSIT` e `DELIVERED`, nesta ordem, 404 para uma remessa inexistente e 400 para um identificador inválido. Para demonstrar o isolamento, um token só com `Shipment.Read` recebe 401 no envio, e um token só com `Shipment.Submit` recebe 401 na consulta. Depois de mudar uma atribuição, obtenha um token novo.

## Exercícios hands-on

Oito exercícios de engenharia cloud, com guias, dicas e soluções: [matriz e preparação](docs/exercises/README.md). Os guias aguardam validação no próximo ciclo do LAB.

## CI/CD

O LAB segue o modelo Pipeline-Driven Infrastructure Deployment ([ADR-002](docs/decisions/002-pipeline-driven-deployment.md)): plan, apply e destroy oficiais acontecem somente no GitHub Actions.

| Workflow | Gatilho | Credenciais |
| --- | --- | --- |
| `ci.yml` (CI) | Pull Requests e push na `main` | Nenhuma: só Quality Gates (`quality-gates.yml`) |
| `deploy.yml` (Deploy) | `workflow_dispatch` na `main` | Plan (`lab-plan`) → aprovação → apply do saved plan e pacotes (`lab-deploy`) → aceite (`lab-plan`) |
| `cleanup.yml` (Cleanup) | `workflow_dispatch` na `main`, com confirmação | Destroy plan (`lab-plan`) → aprovação → destroy (`lab-cleanup`) → reconciliação (`lab-plan`) |
| `platform-acceptance.yml` (Platform Acceptance) | `workflow_dispatch` na `main` | Leitura e sondas de isolamento em `lab-plan` e `lab-deploy`, com aprovação para `lab-deploy` |

Os jobs autenticados usam Workload Identity Federation, com `id-token: write` só no job e Managed Identity CI por environment. Saved plans ficam no container WORM privado da Federation, nunca em artifacts. Os logs públicos mostram só o resumo de endereços, ações e concessões RBAC, com UUIDs mascarados. TFLint e Trivy não executam neste LAB, porque não há aceite remoto Azure vigente, e nunca contam como PASS. Nenhuma exceção do AWS-001 foi estendida.

O `Deploy` não tem inputs: o primeiro deployment e os seguintes usam o mesmo fluxo, como no AWS-001. A publicação dos pacotes é verificada em toda execução (pacote idêntico ao do bundle aprovado, SAS de escopo restrito, sondas da origem, acesso do site, autenticação básica desabilitada, estado final do OneDeploy e indexação das Functions). O diagnóstico faz parte do aceite: se o no-op encontrar mudanças, o resumo mostra endereços, ações, atributos e valores ainda desconhecidos, com os valores omitidos, e um segundo plan sem refresh ajuda a localizar a divergência. As sondas HTTP sem token também rodam quando o no-op falha.

Após o aceite, use a identidade Entra já atribuída à app role `Shipment.Submit` para enviar um evento sintético com identificadores inéditos ao endpoint `shipment_api` do ciclo. Confirme HTTP 202 e, no Application Insights, procure o mesmo `correlation_id` com `outcome=applied` da consumidora após a gravação no Cosmos DB. Em seguida, dispare `Cleanup` na `main` com `confirm=destroy azure-001`, revise o destroy plan e aprove `lab-cleanup`. A etapa de reconciliação confere que o state e o resource group do LAB ficaram vazios.

## Operação do LAB

O owner dispara Deploy na `main` e revisa o plano antes da aprovação de `lab-deploy`. Use o endpoint do ciclo corrente no exercício autenticado e solicite Cleanup ao terminar. O Deploy publica os pacotes via OneDeploy ARM pela rota homologada. O APIM Consumption removido pode permanecer em soft delete até expirar.

### Deployment token do frontend

O job de Apply lê o deployment token da Static Web App em memória, publica com o cliente oficial e rotaciona o token na etapa seguinte, também depois de falha, timeout da etapa ou cancelamento. A rotação não é garantida se o runner for perdido, se o job for encerrado à força ou se o Azure estiver indisponível.

Se a etapa `Rotação do deployment token` falhar ou não tiver executado depois da publicação, não inicie a homologação. Há dois caminhos:

1. **Cleanup (preferencial).** Disparar `Cleanup` e aprovar `lab-cleanup`. A exclusão da Static Web App encerra o uso do token.
2. **Rotação pelo administrador**, na sessão administrativa isolada, sem exibir o token. Depois, dispare `Cleanup` ou um novo `Deploy`: o aceite só roda em uma execução completa.

   ```bash
   az rest --method post --output none --only-show-errors \
     --url "/subscriptions/{subscriptionId}/resourceGroups/rg-ecel-azure001-lab/providers/Microsoft.Web/staticSites/<nome>/resetapikey?api-version=2024-11-01" \
     --body '{"properties":{"shouldUpdateRepository":false}}'
   ```

A Hosted Proof foi encerrada. O código, o procedimento e as evidências (runs de homologação 47378422491 e de cleanup sintético 47381453630) estão preservados nos registros históricos do ECEL.

## Ecossistema ECEL

| Repositório | Responsabilidade |
| --- | --- |
| [ecel](https://github.com/RnN90/ecel) | Governança, padrões de engenharia, roadmap e catálogo |
| [ecel-template](https://github.com/RnN90/ecel-template) | Golden Path para criar LABs e Quality Framework |
| [ecel-modules](https://github.com/RnN90/ecel-modules) | Catálogo incremental de módulos Terraform |
| [ecel-aws-001-serverless-logistics](https://github.com/RnN90/ecel-aws-001-serverless-logistics) | AWS-001: referência canônica do contrato e do Golden Path |
| **ecel-azure-001-serverless-logistics** (este repositório) | AZURE-001: Enterprise Serverless Logistics Platform |

## Contribuição, segurança e licença

Veja [CONTRIBUTING.md](CONTRIBUTING.md) e [SECURITY.md](SECURITY.md). Licenciado sob [Apache License 2.0](LICENSE); consulte também [NOTICE](NOTICE).
