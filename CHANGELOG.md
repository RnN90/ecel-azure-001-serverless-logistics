# Changelog

## Unreleased

### Migração controlada dos módulos Azure para `ecel-modules` `v0.5.0` e regularização `AVD-AZU-0010`

- **Referências imutáveis atualizadas:** todas as 7 chamadas aos 5 módulos Azure em `terraform/environments/lab/` (`api.tf`, `query.tf`, `main.tf`) foram migradas de `0b0aebb9c283b6ab96e11555a110efe64e91b83f` para `e364021b31eefc9e05705ac78ae95909f4777d2c` (`ecel-modules` `v0.5.0`), com preservação integral dos contratos Terraform, defaults, lockfiles e arquitetura.
- **Exceção `AVD-AZU-0010`:** regularizada para `2027-03-19` UTC (alinhada à `ADR-003` e ao registro central da Phase 02 do ECEL, sem ampliação de escopo ou bypass global).

### Exercícios hands-on (Phase 02.5.1)

- **Documentação.** Oito exercícios com guias, dicas e soluções separadas em `docs/exercises`, funções de terminal e a matriz de intervenções propostas no Portal. Sem mudança em aplicação, Terraform, workflows ou permissões.

### Publicação do frontend com o cliente oficial (Phase 02.4)

- **Causa.** No Deploy 47949764675, o ARM recusou o `zipdeploy` da Static Web App com HTTP 405. Há relatos iguais nos planos Free e Standard, sem correção publicada.
- **Publicação.** O `StaticSitesClient`, binário usado pelo SWA CLI, envia os arquivos já compilados. O Quality baixa a versão fixada por SHA-256 e a executa sem credenciais. O Apply usa esse mesmo binário, sem Node.js, npm nem novo build.
- **Deployment token.** Fica só em memória e no ambiente do processo do cliente, que roda como outro usuário. Uma etapa própria o rotaciona e bloqueia o aceite se a troca não for comprovada. Limites e recuperação no README.
- **Risco residual aceito até 27/12/2026 (UTC).** A exceção vale só para este binário e este SHA-256. Depois da data, a publicação e os Quality Gates de CI e Deploy recusam o cliente. O Cleanup não depende dele.
  - O cliente embute o .NET 8.0.32, sem suporte desde 10/11/2026. Em 08/12/2026 não havia versão oficial mais nova.
  - Duas CVEs atingem esse runtime no Linux: CVE-2026-111497 (Brotli) e CVE-2026-109475 (`HttpListener`). Pela análise estática, os assemblies do cliente não referenciam essas APIs, e ele não abre porta.
  - Antes de ler o token, o job comprova que o usuário do cliente não alcança a sessão Azure, o bundle, o ambiente do job nem `sudo`.
  - Permanece o risco de confiar em um binário da Microsoft sem código público. Ele recebe só os arquivos do site e o deployment token.
- **Cleanup da Static Web App.** O Cleanup 47952311570 parou com 403 porque o AzAPI acompanha a exclusão no nível da assinatura. Agora o job exclui o site do destroy plan aprovado, espera o NotFound da leitura direta e só então aplica o plan salvo. Sem permissão nova.
- **Cleanup parcial.** Sem Application Insights no destroy plan, a etapa dos alertas não falha. A reconciliação continua exigindo state vazio e nenhum recurso ativo, e só desconsidera um item da listagem com NotFound na leitura direta.
- **Permissões.** A `ci-deploy` passa a ler e rotacionar o token no resource group do LAB. Saem `zipdeploy` e a escrita dela no container de bundles. A `ci-plan` continua sem acesso ao token, com sonda em todo Deploy.

### Histórico e listagem de remessas (Phase 02.2.3)

- **Funcionalidade.** `GET /logistics/shipments/{shipment_id}/events` devolve os eventos aplicados, e `GET /logistics/shipments` lista as remessas com paginação. Contrato e casos de teste em `contracts/collections-v1`, idênticos aos do AWS-001.
- **Dados.** A consumidora grava cada evento aplicado na projeção, no mesmo batch do recibo. Recibos e hashes não mudam. Não há migração: o LAB está vazio.
- **Infraestrutura.** Duas operações no APIM existente, criadas em sequência: de 58 para 60 recursos. O catálogo continua no v0.2.0.
- **Autorização.** `Shipment.Read` nas três consultas. A role Cosmos da consulta ganha `executeQuery` e `readChangeFeed` no container, as duas ações que a Microsoft exige para queries pelo SDK. Operações não reconhecidas continuam com 403.
- **Prazo da listagem.** 5 s no total para iniciar novas páginas e 3 s por leitura, inclusive no query plan, que no SDK 4.17.1 ignora o `read_timeout` do cliente.
- **Pipeline.** O OneDeploy espera as três funções da `query`, e o aceite exige 401 sem token nas três consultas.
- **Preservado.** `contracts/v1`, `contracts/query-v1`, ingestão, Easy Auth e rede.

### Consulta de remessas (Phase 02.2.2)

- **Funcionalidade.** `GET /logistics/shipments/{shipment_id}` devolve a projeção persistida. O contrato e os casos de teste estão em `contracts/query-v1`, idênticos aos do AWS-001.
- **Infraestrutura.** Function App Flex `query` pelo `function-app-flex`, role Cosmos de leitura, dois assignments e a operação no APIM existente: de 44 para 58 recursos. O catálogo continua no v0.2.0.
- **Autorização.** A policy do APIM exige `Shipment.Submit` no envio e `Shipment.Read` na consulta, e recusa com 403 qualquer operação não reconhecida. A app role `Shipment.Read` é criada na unidade administrativa `applications`.
- **Pipeline.** Pacote, OneDeploy, access-check e aceite incluem a Function `query`. O aceite exige 401 no acesso direto e no APIM sem token.
- **Exceção existente.** A nova storage de runtime é a terceira instância de `AVD-AZU-0010` do módulo, com a mesma validade (28/12/2026).
- **Preservado.** Contrato de eventos v1, ingestão e consumidora não mudam.
- **Backlog.** Histórico de eventos e listagem de remessas, com os pré-requisitos no contrato de consulta.

### Gate secrets alinhado à RS-003 (ECEL-FND-013)

- **Decisão.** O owner autorizou em 05/12/2026 o mesmo tratamento homologado no AWS-001 e no ecel-modules:
  - `secret-check` executa `scripts/secrets_gate.py`, que retorna DEFERRED sem executar o Gitleaks 8.24.3;
  - com credenciais cloud no ambiente, ou depois de 28/12/2026, o gate fica BLOCKED (exit 3);
  - a exceção não tem renovação automática.
- **Execução.** O bootstrap só verifica a integridade do artefato e não executa o binário. A variável `GITLEAKS` saiu do Makefile, do workflow de qualidade e do README.
- **Resultado.** DEFERRED não conta como PASS: a conformidade integral é PARCIAL.
- **Controles compensatórios** conferidos no repositório em 05/12/2026: GitHub Secret Scanning e Push Protection habilitados, mais a revisão humana do diff.
- **Ocorrências registradas.** O `make release` do workflow `quality-gates.yml` executou `gitleaks dir --redact` no runner do GitHub em 18 execuções, todas sem credenciais cloud e com resultado `no leaks found`:
  - CI: 47444609641, 47451021371, 47453740084, 47454643409, 47455900071, 47526355996, 47527153380, 47527477784, 47527583714 e 47543398139;
  - Deploy: 47450736303, 47458537977 e 47527896616;
  - Cleanup: 47452158340, 47454382304, 47459992623, 47527754304 e 47528838192.
  
  As execuções vão de 04/12/2026 23:11Z a 05/12/2026 16:40Z e cobrem os commits do baseline até o primeiro push deste PR. A partir deste commit, nenhum caminho executa o binário.

### Módulos consumidos do ecel-modules v0.2.0 (Phase 02.1.2)

- **Composição.** O root consome do catálogo, pelo SHA completo do release:
  - `event-grid-servicebus`, `cosmos-sql-serverless` e `function-app-flex`, antes os módulos locais `event-transport`, `shipment-store` e `flex-app`;
  - `log-analytics-app-insights` e `apim-consumption-api`, antes recursos do root.
- **Código local removido.** `terraform/modules` foi removido, assim como os runs de contrato dos módulos em `consumer_access` e `deadletter_scope`. Esses runs migraram para o catálogo sem alteração de asserts. Fica no LAB o run de composição `lab_plans_without_runner_ip`.
- **Endereços.** `module.ingestion` e `module.consumer` não mudam. Os demais seguem `moved.tf`:
  - APIM, API, operação, policy e `terraform_data.cycle` → `module.api.*`;
  - workspace e Application Insights → `module.monitoring.*`;
  - fila e subscription → `.this`;
  - database e container → `.this`;
  - role de escrita → `.writer`.
  
  O cleanup localiza o Application Insights em `module.monitoring.azurerm_application_insights.this` para reconciliar a regra e o action group gerados.
- **Aquisição separada da validação.**
  - `make terraform-modules`, ou o passo do CI, executa o `terraform get`.
  - `scripts/remote_modules.py` confere sem rede cada chamada `module` do HCL contra o manifest (sem keys duplicadas nem entradas extras), a fonte, o diretório e a árvore do commit fixado:
    - clone sem alterações, nem arquivos ignorados;
    - cópias com exatamente os arquivos não ocultos do commit;
    - symlinks recusados.
    
    A única diferença tolerada é a da aquisição nativa, e `tests/test_remote_modules.py` cobre os casos de recusa. A verificação é a mesma do AWS-001.
  - `terraform-validate` usa `init -get=false`.
  - `terraform-security` analisa o root e cada módulo verificado.
  - Os testes de higiene leem o conteúdo efetivamente consumido.
- **Controles preservados** no conteúdo consumido e conferidos pelos testes:
  - serialização policy → operação do APIM (412);
  - nome do APIM por ciclo, sem purge;
  - `disable_generated_rule = false`;
  - AzAPI restrito aos sites Flex, com a única exceção de `ignore_changes`;
  - exceção AVD-AZU-0010 única e com expiração;
  - subscription criada após as duas role assignments.

### Cleanup: inventário do RG distingue índice ARM de recurso existente

- O cleanup 47459992623 aplicou o destroy (44 destruídos) e recusou em seguida: "outros recursos no RG do LAB". Nenhuma escrita no RG além do Terraform e do Azure Smart Alerts (regra e action group gerados), e nenhuma operação iniciada após a recusa. A exclusão assíncrona do Cosmos DB (`Accepted` 01:18:01Z) só ficou `Succeeded` no ARM às 01:26:27Z, 16 s depois do `az resource list`. O índice listou recurso que o Terraform já destruíra.
- Um ID listado e não esperado só é desconsiderado se estiver entre as exclusões do destroy plan aprovado **e** a leitura direta (`az resource show`, uma vez, sem retry) devolver NotFound. Qualquer outro recusa e nomeia tipo e nome sanitizados, marcando "ainda existe após o destroy" ou "fora do destroy plan". A verificação final usa o mesmo critério.
- Revisão independente do #3:
  - NotFound é reconhecido só pelo código ARM do erro (`ResourceNotFound` ou `NotFound`). Autorização, throttling, erros sem código, códigos ambíguos e corpos inválidos ou de outro ID recusam.
  - A mensagem publica tipo, nome sanitizado, exit e código, nunca o stderr do `az`.
  - Falha no `az resource delete` é confirmada por leitura direta (`confirm-absent`), não pelo índice.
  - Na reconciliação final, a regra e o action group esperados são lidos diretamente e precisam devolver NotFound, listados ou não.
- `disable_generated_rule = true` continua inviável: exige `smartDetectorAlertRules/write` e `/delete`, espera a regra (gerada de 10 a 20 min após o componente) e não trata o action group (ADR-003).

### Cleanup sem mutações concorrentes na API do APIM

- O cleanup 47452158340 falhou com 412 `PreconditionFailed` ao excluir a policy da API `logistics`. O Activity Log mostra a exclusão da policy em paralelo com a da operação da mesma API; a exclusão da operação concluiu durante a da policy.
- O AzureRM (5.14.0, sem mudança até 5.16.0) exclui a policy sem `If-Match`; não há opção nativa no provider. A correção nativa é ordenar os recursos: `depends_on` da operação para a policy. Na criação, a operação só existe depois da policy de segurança; na exclusão, sai antes dela. Sem retries nem esperas.

### Deploy com a mesma interface do AWS-001

- `deploy.yml` sem inputs: saem `onedeploy_bootstrap` e `diagnose`. O primeiro deployment usa o mesmo fluxo dos seguintes, sem evidência manual de publicação.
- Sai o `onedeploy-gate` e a variável `ONEDEPLOY_ROUTE_ACCEPTANCE_SHA256`: o gate só conferia o formato de um hash. A rota homologada (ADR-003, AZ-CD-04) continua verificada em toda publicação, fail-closed.
- O diagnóstico do no-op (plan sem refresh) e as sondas de aceite após falha do no-op passam a rodar no fluxo normal.

### No-op do LAB sem drift de siteConfig

- O GET de `Microsoft.Web/sites` devolve `siteConfig` com campos `null`, e o AzAPI 2.14.0 não ignora nulos. Resultado: update permanente nos dois sites e na API do APIM, e o no-op do acceptance recusava (deploy 47399165459).
- Exceção única: `ignore_changes = [body.properties.siteConfig]` no módulo flex-app. O `access-check` continua conferindo a configuração efetiva a cada deploy.
- Fixture com o contrato real do GET e teste de higiene que só aceita essa exceção.

### Golden Path definitivo em runners GitHub-hosted (ADR-003)

- Os 8 jobs autenticados (`deploy.yml`, `cleanup.yml` e `platform-acceptance.yml`) saem do runner JIT LXD para `ubuntu-26.04`. Saem também o IP de egress (`RUNNER_EGRESS_IP`) e a regra de SCM da consumer, que passa a ter `publicNetworkAccess = Disabled`, como na Hosted Proof.
- Publicação por `scripts/onedeploy.py`, a rota homologada na Hosted Proof (runs 47374707434 e 47378422491):
  - pacotes no container WORM, ao lado do bundle, e leitura OAuth comparada ao pacote aprovado;
  - User Delegation SAS de leitura do blob exato, válido por 10 min;
  - sondas 206/403/409 e `PUT extensions/onedeploy`, com o monitor assíncrono do ARM acompanhado até o estado final;
  - indexação de `ingest` e `consume`.
- Permissão no data plane: `AuthorizationPermissionMismatch` (propagação RBAC) é repetido com backoff limitado de 340 s; as demais recusas falham na hora. Sem grant nem revoke por execução.
- Fixtures em `tests/fixtures/azure-responses/` com respostas reais do Azure: 409 sem cabeçalho e com corpo XML, e o texto fixo do CLI para o 403.
- Sonda de isolamento: a negação de rede do firewall da Foundation, que não muda, é aceita só na sonda da Foundation.

### Correções da revisão independente (04/12/2026)

- `access-check`: confere, sem imprimir, `AzureWebJobsStorage` ausente, `__credential` = `managedidentity` e `__clientId`/`__accountName` iguais ao novo output `host_storage`.
- `generated-alerts`: correspondência exata de `groupIds` e dos receivers do action group; novos casos negativos (lista vazia, receivers vazios, receiver ausente, referência divergente).
- ADR-003: limitação de referências externas ao action group, regra de exclusividade e endpoint do APIM só pelo output `shipment_api`.

### Workload Stabilization (ADR-003)

- Sites Flex em AzAPI 2.14.0 (`Microsoft.Web/sites@2024-11-01`): host storage só por identidade gerenciada, sem a `AzureWebJobsStorage` com chave gerada pelo AzureRM 5.14.0. Easy Auth e basic auth SCM/FTP em `azapi_update_resource`; lockfile com hashes verificados contra o SHA256SUMS assinado.
- Testes compensatórios: `consumer_access.tftest.hcl` (baseline, host storage, Easy Auth, recusas) e `access-check` com HTTPS, TLS, FTP, depuração remota e nomes das settings de host storage.
- APIM com nome por ciclo (`terraform_data.cycle`): ciclos consecutivos sem esperar o purge do soft delete.
- `cleanup.yml`: remoção restrita e fail-closed da regra Failure Anomalies e do action group gerados pelo Application Insights, depois do destroy.

### Python Function Binding

- `ingest` recebe `req`, o `arg_name` padrão do `@app.route` no azure-functions 2.4.0. Com `request`, o host recusava a função (`FunctionLoadError … {'request'}`, deploy 47227937507) e o worker reiniciava em loop.
- O smoke do `make release-package` passa a indexar as duas Functions com o SDK vendorizado no pacote (`scripts/package.py indexed`): parâmetros e bindings precisam coincidir, exceto `$return`, como no worker. Regressão em `tests/test_package.py`.

### On-Demand Infrastructure Lifecycle Management

- Remove a Approved Execution Window: input `starts_at`, subcomando `window`, TTL de 24 h, `workload_start_utc`, tag `expires_at` e output `exercise_expires_utc`. O manifest do saved plan passa ao schema 2, sem `starts_at`; validade de 4 h do plan, vínculos de integridade e aprovação humana preservados.
- Remove o job e o subcomando `recovery-untaint` e a exceção temporária de substituição do `deadletter_delivery`, ambos já usados e expirados (ADR-003). O plan de deploy volta a recusar qualquer exclusão ou substituição.

### Integração de deployment (Deployment Integration Readiness)

- ADR-003: subjects OIDC imutáveis, RBAC de provisionamento em três roles com condição ABAC, runner híbrido, rota OneDeploy candidata via ARM, contrato do preflight Flex, TFLint/Trivy BLOCKED com proposta e limitação do actionlint. `CLOUD_DEPLOYMENT_READY` permanece PENDING.
- `preflight-cloud` valida o formato do Azure CLI 2.88.0 (`name`, `version`, `sku.skuCode = FC1`, `endOfLifeDate`) com fixture sintética e recusa formato desconhecido.
- `tests/test_workflows.py` limita o override do actionlint ao rótulo `ubuntu-26.04`.

### Correções

- Pacote release independente do host: o RECORD vendorizado deixa de listar os scripts `bin/`, que não são enviados e carregam a shebang do interpretador local. O CI e o linux-lab03 passam a gerar o mesmo SHA-256.

### Golden Path de CI/CD (Pipeline-Driven Infrastructure Deployment)

- ADR-002: plan, apply e destroy oficiais somente no GitHub Actions, com Workload Identity Federation, Quality Gates, state remoto exclusivo e aprovação humana.
- `ci.yml`, `deploy.yml`, `cleanup.yml` e `quality-gates.yml` (reusable, referência local no mesmo commit), mais a composite action `lab-session` (Terraform verificado, OIDC Entra, Identity Guard e backend).
- `scripts/pipeline.py`: Identity Guard por claims do token, preflight, gate OneDeploy, tfvars, manifest e verificação do saved plan, resumo sanitizado com allowlist RBAC, inventário e resíduos; testes em `tests/test_pipeline.py`.
- `scripts/isolation_probe.sh`: negativas de leitura da Foundation e da plataforma e troca de token entre environments.
- Quality Gates: `repository_checks.py` (cópia verificada do ecel-template), actionlint fixado por SHA-256, mypy estrito, reprodutibilidade dos ZIPs e `make release` no CI.
- Documentação alinhada ao AWS-001: arquitetura, ADRs, segurança, contribuição e templates.

### Release local

- Locks transitivos com hashes e somente wheels por Function; pip-audit sem achados.
- Pacotes Flex implantáveis com dependências em `.python_packages`, reproduzíveis e com smoke de import.

### Implementação local do AZURE-001

- Contrato v1, fixtures e casos de contrato idênticos ao AWS-001 `d7764d4`.
- Núcleo Python, adaptadores Event Grid, Service Bus e Cosmos DB e testes.
- Root Terraform em East US 2 com módulos `event-transport`, `shipment-store` e `flex-app`.
