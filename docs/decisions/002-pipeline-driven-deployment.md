# ADR-002 do LAB — Pipeline-Driven Infrastructure Deployment

**Status:** workflows preparados (CD_WORKFLOWS_PREPARED), não executados. Adapta à Azure a [ADR-002 do AWS-001](https://github.com/RnN90/ecel-aws-001-serverless-logistics/blob/main/docs/decisions/002-pipeline-driven-deployment.md). Os riscos aceitos e as exceções de segurança concedidas ao AWS-001 não se estendem a este LAB.

## Decisão

Plan, apply, destroy plan e destroy oficiais do LAB acontecem somente no GitHub Actions. Os requisitos:

- Workload Identity Federation e Quality Gates;
- state remoto exclusivo (`tfstate-azure001/labs/azure-001/lab/terraform.tfstate`, lease nativo);
- aprovação humana.

Não existe deployment local alternativo nem fallback silencioso quando a pipeline falha. Nunca há credenciais permanentes, `-auto-approve` ou `force-unlock`.

| Responsabilidade | Onde |
| --- | --- |
| Código, testes, fmt/validate, pacotes reproduzíveis e desenvolvimento dos workflows | Engenharia local |
| Quality Gates, plan oficial, aprovação, apply, pacotes, aceite, destroy plan, cleanup e reconciliação | CI/CD |
| Federation, FICs, RBAC de provisionamento, aprovações, exercícios e recovery excepcional | Operações humanas, no repositório administrativo |

## Fluxo

| Workflow | Job (environment, identidade) | Controles |
| --- | --- | --- |
| `deploy.yml` | `quality` (sem credenciais) | Reusa `quality-gates.yml` no mesmo commit, somente na `main` |
| | `plan` (`lab-plan`, ci-plan) | Preflight de entradas, pacotes release, OIDC, Identity Guard, backend, Isolation Probe, preflight de região, saved plan, resumo e bundle WORM |
| | `apply` (`lab-deploy`, ci-deploy) | OIDC, Identity Guard, Isolation Probe, SHA-256 e manifest, resumo regenerado byte a byte, apply do saved plan; depois do apply, gate da rota e push deployment dos pacotes do bundle |
| | `acceptance` (`lab-plan`, ci-plan) | No-op plan, inventário e negativas sem token: ingestão 401, consumer 403 e APIM 401 |
| `cleanup.yml` | `quality` | Exige `confirm = "destroy azure-001"` e a `main` |
| | `destroy-plan` (`lab-plan`, ci-plan) | Inventário não vazio, destroy plan somente com deletes e bundle WORM |
| | `destroy` (`lab-cleanup`, ci-deploy) | Mesma verificação do apply e destroy do plan aprovado |
| | `reconcile` (`lab-plan`, ci-plan) | State vazio e resource group do LAB sem recursos |

`deploy.yml` e `cleanup.yml` compartilham o concurrency group `ecel-azure-001-lab-state`, sem cancelamento. Um plan vale por no máximo 4 h. O lifecycle do LAB é sob demanda (On-Demand Infrastructure Lifecycle Management, 04/12/2026): não há `starts_at`, janela ou expiração; o LAB fica provisionado até o owner disparar o cleanup, sem destruição automática.

## Saved plan vinculado

O bundle contém o plan, os dois pacotes release, o manifest e o resumo sanitizado. O manifest vincula:

- repositório, ID do repositório, commit, workflow e run;
- versão do Terraform, `.terraform.lock.hcl` e os `requirements.lock` das duas Functions;
- backend: hash do nome da conta, container e key;
- SHA-256 do plan, dos pacotes e do resumo.

O bundle é gravado sem sobrescrita (`--overwrite false`) no container WORM `saved-plans-azure001`. O apply aceita somente a key da própria execução e confere o SHA-256 e o manifest. Antes de aplicar, regenera o resumo e o compara byte a byte com o aprovado. A CI não tem delete no container: o bundle expira pela retenção da Federation e nunca é aceito por outra execução. O Terraform também recusa um plan obsoleto.

O resumo publicado lista endereços, tipos e ações e as concessões RBAC e Cosmos criadas ou alteradas, com UUIDs mascarados. O plan é reprovado antes da aprovação em três casos:

- uma role fora da allowlist do LAB;
- uma concessão com escopo conhecido fora de `rg-ecel-azure001-lab`;
- um deploy com delete ou replace.

## Identidades e subjects OIDC

| Identidade | Environments | Uso | Escopo previsto |
| --- | --- | --- | --- |
| `id-ecel-azure001-ci-plan` | `lab-plan` | Plan, destroy plan, aceite e reconciliação | Reader no RG do LAB; leitura e escrita no state do LAB (lease); escrita de bundle |
| `id-ecel-azure001-ci-deploy` | `lab-deploy`, `lab-cleanup` | Apply, pacotes e destroy de saved plans aprovados | Leitura e escrita no state do LAB; leitura de bundle; roles de provisionamento do workload definidas na [ADR-003](003-deployment-integration.md#az-cd-02--rbac-de-provisionamento-da-ci-deploy), não concedidas |

As duas Managed Identities ficam em `rg-ecel-azure001-platform`, criadas pelo plan da Federation, que não foi aplicado. Cada environment recebe uma Federated Identity Credential própria:

- issuer `https://token.actions.githubusercontent.com`;
- audience `api://AzureADTokenExchange`;
- subject exato do environment, sem wildcard.

O subject é o formato imutável que o GitHub emite para este repositório: `repo:<owner>@<owner_id>/<repository>@<repository_id>:environment:<environment>`, com os IDs numéricos do GitHub informados ao plan OIDC administrativo (`github_repository_id`). O plan OIDC administrativo gera exatamente esse formato e recusa evidência com `sub_claim_prefix` divergente ([ADR-003](003-deployment-integration.md#az-cd-01--subjects-oidc-imutáveis)). Jobs sem environment, inclusive os de `pull_request`, recebem outro subject e são recusados. A restrição de branch fica no próprio environment, que aceita só `main`.

Deploy e Cleanup compartilham a identidade `ci-deploy`, com subjects distintos. A segregação é feita por workflow, environment, aprovação separada e saved plan, não por permissões RBAC. Uma identidade dedicada ao destroy só será criada se houver necessidade demonstrada.

O Identity Guard decodifica o access token emitido ao job, sem imprimi-lo. Ele exige tenant, `oid`, `appid` e `xms_mirid` exatos da identidade do environment, além da assinatura esperada no contexto do Azure CLI.

O Isolation Probe executa somente leituras e trocas de token. A sessão precisa receber negação de autorização ao:

- ler o state da Foundation;
- ler o RG da plataforma;
- trocar o token do subject `lab-plan` pela identidade deploy.

Bloqueio de rede, recurso inexistente ou erro não classificado ficam INCONCLUSIVO e reprovam o job.

## Configuração dos environments

| Environment | Proteções | Secrets |
| --- | --- | --- |
| `lab-plan` | Somente `main`; bypass de administradores desabilitado | `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, `AZURE_CLIENT_ID` e `AZURE_PRINCIPAL_ID` (ci-plan), `TF_STATE_ACCOUNT`, `FOUNDATION_STATE_ACCOUNT`, `DEPLOY_CLIENT_ID`, `WORKLOAD_SUBNET_ID`, `LAB_OWNER_EMAIL`, `BACKEND_CLIENT_ID`, `INGRESS_CLIENT_ID`, `WEB_CLIENT_ID`, `PLATFORM_ACCEPTANCE_SHA256`, `CAPACITY_ACCEPTANCE_SHA256` |
| `lab-deploy` | Somente `main`; required reviewer; bypass desabilitado | `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, `AZURE_CLIENT_ID` e `AZURE_PRINCIPAL_ID` (ci-deploy), `TF_STATE_ACCOUNT`, `FOUNDATION_STATE_ACCOUNT` |
| `lab-cleanup` | Somente `main`; required reviewer; bypass desabilitado | Mesmos secrets de `lab-deploy` |

A variável `ONEDEPLOY_ROUTE_ACCEPTANCE_SHA256` registra o hash da evidência de homologação da rota de publicação. O gate roda depois do apply de infraestrutura, porque a rota só pode ser testada com a infraestrutura criada. Sem a evidência, a publicação só ocorre no bootstrap controlado (input `onedeploy_bootstrap`), que gera essa evidência. A aprovação humana do `lab-deploy` continua antes do apply.

> Atualização (05/12/2026): o gate e a variável foram retirados; a rota é verificada em toda publicação. Ver [ADR-003](003-deployment-integration.md#deploy-sem-inputs-e-sem-gate-de-rota-05122026).

## Gates antes do primeiro dispatch

| Gate | Comportamento atual |
| --- | --- |
| Federation, FICs e Recovery Drill (AZF-006) | Sem FIC, o login OIDC falha no primeiro job autenticado |
| Subject efetivo do repositório | FICs locais no formato imutável, testadas offline; plan e apply administrativos pendentes |
| Evidências de plataforma e capacidade | `preflight-inputs` e o `precondition` do root recusam hashes ausentes |
| RBAC de provisionamento da ci-deploy | Três roles e condição ABAC definidas (ADR-003), não incluídas em plan nem concedidas; sem elas, o apply falha por autorização |
| Alcance do runner ao storage da Federation | Firewall em Deny. Decisão: jobs autenticados em runner efêmero isolado no linux-lab03, não instalado (ADR-003); sem alcance, falha no `init` |
| Rota de publicação | `onedeploy-gate` no job apply, depois da infraestrutura: publicação regular só com a rota homologada; sem ela, só o bootstrap controlado. Push deployment (ADR-003): ingestão alcançável; consumer sem acesso público bloqueia o SCM |
| Offer Flex Python 3.13 em East US 2 | `preflight-cloud` valida o contrato do Azure CLI 2.88.0 com fixture; a resposta real é gate do primeiro dispatch |
| TFLint e Trivy | BLOCKED: ainda não executados no workload; versões e alternativas na ADR-003, dependentes de aprovação |

## Consequências

- **Rerun:** depois de um apply parcial, falho ou cancelado, o plan obsoleto é descartado. Não há retry cego; um novo dispatch gera novo plan e nova revisão.
- **Aprovação:** o owner é hoje o único aprovador, sem *Prevent self-review*. A aprovação registra decisão humana, mas não há segregação entre pessoas.
- **Outros workflows:** a FIC identifica repositório e environment, não o arquivo do workflow. Qualquer workflow que chegue à `main` e declare o mesmo environment recebe o mesmo subject. As mitigações são a revisão do PR, a restrição dos environments à `main` e os reviewers de `lab-deploy` e `lab-cleanup`.
- **State:** `blobs/write` permite o lease e também a sobrescrita do state do próprio LAB por uma CI Plan comprometida. Versionamento, aprovação e Recovery Drill reduzem o impacto, conforme registrado na Federation.
