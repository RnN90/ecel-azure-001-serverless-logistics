# ADR-003 do LAB — Integração de deployment com a Federation

**Status:** decisões registradas em 02/12/2026 (missão ECEL-AZURE-001 Deployment Integration Readiness). Nenhuma operação cloud, runner, firewall ou concessão real foi criada. `CLOUD_DEPLOYMENT_READY` permanece **PENDING**.

Complementa a [ADR-002](002-pipeline-driven-deployment.md). As configurações administrativas (FICs e roles) ficam no repositório administrativo privado e dependem de aprovação humana para plan e apply.

## AZ-CD-01 — Subjects OIDC imutáveis

O repositório emite o formato imutável (`use_immutable_subject`). As FICs administrativas passam a ser geradas a partir do owner, do repositório e dos dois IDs numéricos:

| Environment | Subject |
| --- | --- |
| `lab-plan` | `repo:<owner>@<owner_id>/<repository>@<repository_id>:environment:lab-plan` |
| `lab-deploy` | `repo:<owner>@<owner_id>/<repository>@<repository_id>:environment:lab-deploy` |
| `lab-cleanup` | `repo:<owner>@<owner_id>/<repository>@<repository_id>:environment:lab-cleanup` |

- Issuer `https://token.actions.githubusercontent.com` e audience `api://AzureADTokenExchange`, sem wildcard.
- Um teste Terraform offline confere os três subjects, o issuer e a audience.
- O plan administrativo recusa a evidência de environments quando o `sub_claim_prefix` observado no GitHub diverge dos IDs informados.
- Renomear ou transferir o repositório muda o subject e invalida as FICs, o que é desejado.

## AZ-CD-02 — RBAC de provisionamento da ci-deploy

O RBAC é dividido em três roles custom, sem Owner, Contributor ou User Access Administrator:

| Role | Escopo | Conteúdo |
| --- | --- | --- |
| Workload Provisioner | RG do LAB | `*/read`, mais write/delete somente para os tipos do workload. Os tipos cobertos são Managed Identity (incluindo `assign/action`), Storage, Flex plan e site, Event Grid, Service Bus, Cosmos DB (incluindo SQL role definitions e assignments), Log Analytics, Application Insights e APIM com API, operação e policy. Nenhuma ação de `Microsoft.Authorization`. `publishxml` excluído |
| Workload RBAC Delegate | RG do LAB | Somente `roleAssignments` read, write e delete. Condição ABAC 2.0 restringe write e delete às seis roles built-in do workload e a `PrincipalType = ServicePrincipal` |
| Workload Subnet Join | Subnet do workload | `subnets/read`, `join/action` e `joinViaServiceEndpoint/action` |

As seis roles da condição ABAC são EventGrid Data Sender, Service Bus Data Receiver e Sender, Monitoring Metrics Publisher e Storage Blob Data Contributor e Owner.

As listagens de chave (`listKeys`, `sharedKeys` e `listConnectionStrings`) entram porque o provider AzureRM as usa ao ler os recursos. Elas não dão acesso efetivo, porque local auth e shared key estão desabilitadas em todos os serviços.

O risco residual da delegação RBAC: a ci-deploy pode atribuir uma das seis roles a qualquer service principal, inclusive a si mesma, mas só dentro do RG do LAB. Não alcança a Federation, a Foundation nem a assinatura. O resumo do plan continua reprovando roles fora da allowlist ou escopos fora do LAB.

A lista de ações é o mínimo derivado do código. Uma negação no primeiro apply é corrigida por nova revisão administrativa, nunca por wildcard.

## AZ-CD-03 — Runner e alcance da Federation Storage

| Critério | GitHub-hosted | Runner dedicado efêmero no linux-lab03 |
| --- | --- | --- |
| Isolamento | VM nova por job, gerida pelo GitHub | Depende de isolamento local: usuário, container ou VM dedicados, sem acesso ao host administrativo |
| Egress para o storage em Deny | Faixas amplas e variáveis. Incompatível com a allowlist /24–/30 | IP de saída fixo e já conhecido |
| Repositório público | Sem risco ao host | Fork PR executando código no host é o risco principal |
| Operação | Nenhuma | Registro JIT por dispatch, `--ephemeral`, remoção ao fim e atualização do runner |

**Decisão:** híbrido.

- Jobs sem credencial continuam GitHub-hosted: `quality`, CI de PR e lint.
- Somente os jobs autenticados (`plan`, `apply`, `acceptance`, `destroy-plan`, `destroy` e `reconcile`) passarão a um runner efêmero isolado no linux-lab03, com label exclusivo.

Condições obrigatórias antes da adoção, todas dependentes de aprovação explícita:

- registro JIT de uso único;
- nenhum `pull_request` alcança o label;
- workflows com o label só por `workflow_dispatch` na `main`, com environment;
- o workflow de PR mantém `ubuntu-26.04`;
- aprovação de fork PR elevada para todos os colaboradores externos (hoje `first_time_contributors`);
- processo sem acesso ao repositório administrativo, a `~/.azure` ou a outros segredos do host.

Nada foi instalado ou registrado. Abrir o firewall a faixas do GitHub ou dar à CI permissão de alterar o firewall da Federation foram rejeitados como escalonamento.

## AZ-CD-04 — Rota OneDeploy para Functions Flex

Fatos da documentação oficial:

- Flex aceita somente o *Flex Consumption package deployment* (OneDeploy).
- `config-zip` e `az functionapp deploy` publicam em `/api/publish` no host SCM.
- Um upload direto no container de deployment não implanta.
- Com private endpoint ou acesso público desabilitado, o endpoint de deployment não é público e exige runner com rede privada ou VPN.
- Alcançar o storage de deployment não dá acesso ao SCM.

Opções:

| Rota | Avaliação |
| --- | --- |
| SCM público com `scm_ip_restriction` para o runner | Rejeitada para a consumer, que não tem acesso público. Para GitHub-hosted, o IP não é fixo |
| Upload direto no container de deployment | Não suportado |
| ARM `Microsoft.Web/sites/extensions/onedeploy` com `packageUri` | **Candidata.** O runner fala só com o management plane. Pendentes: identidade usada para buscar o pacote e comportamento com storage restrito (não documentados) |
| Runner com rede até o SCM (VNet, VPN ou private endpoint) | Exige infraestrutura nova fora do escopo. Reavaliada se a candidata falhar |

**Decisão:** a rota candidata é o OneDeploy via ARM, com o pacote release do bundle servido a partir de um local que o host Flex alcance pela integração VNet e pela Managed Identity, sem SAS de conta e sem shared key.

O `onedeploy-gate` roda no job apply, depois do apply de infraestrutura e antes da publicação. Ele recusa a publicação regular enquanto `ONEDEPLOY_ROUTE_ACCEPTANCE_SHA256` não registrar a evidência de um teste controlado. O bootstrap controlado (input `onedeploy_bootstrap`, só aceito sem evidência registrada) é essa execução. Essa evidência deve conter:

- rota;
- identidade;
- caminho de rede;
- autenticação básica desabilitada;
- hash do pacote implantado.

## AZ-CD-05 — Contrato do preflight de capacidade

Fatos verificados no código do Azure CLI 2.88.0:

- `list-flexconsumption-runtimes` consulta `/providers/Microsoft.Web/locations/{região}/functionAppStacks` com `stack=python` e `sku=FC1`.
- Cada item tem `name`, `version`, `appInsights`, `default`, `sku.skuCode`, `endOfLifeDate` e `githubActionsProperties`.

O `preflight-cloud` exige:

- `name = python`;
- `version = 3.13`;
- `sku.skuCode = FC1`;
- `endOfLifeDate` futura com fuso, ou nula.

Qualquer outro formato reprova. Os testes usam `tests/fixtures/flex-runtimes-python.json`, que é sintético. A resposta real de East US 2 continua sendo gate do primeiro dispatch.

## AZ-CD-06 — TFLint e Trivy

O workload ainda não executa TFLint nem Trivy. Isso fica registrado como lacuna, sem exceção: os dois gates estão **BLOCKED** e bloqueiam `CLOUD_DEPLOYMENT_READY`.

| Ferramenta | Situação upstream (02/12/2026) | Proposta |
| --- | --- | --- |
| Trivy | 0.77.0 (01/12/2026) é a release corrigida, sem advisories conhecidos. O ecel-template já a adotou com SHA-256 fixado | Homologável: fixar 0.77.0 por SHA-256 no lock do workload e executar `config` nos roots Terraform na CI GitHub-hosted, sem credenciais |
| TFLint | 0.66.0 é a mais recente e embute dependência com CVE-2026-128085, sem correção | Duas alternativas, ambas com decisão explícita do owner: (a) aceite de risco próprio do AZURE-001, que não reutiliza o DECISION-06 do AWS-001, com escopo, prazo e revogação; (b) controle compensatório temporário com `terraform validate`, `fmt` e verificação de declarações não usadas e versões fixadas, até haver release corrigida |

## AZ-CD-07 — actionlint 1.7.7

Nem o actionlint 1.7.12 nem o `main` do upstream reconhecem `ubuntu-26.04` (`rule_runner_label.go` vai até `ubuntu-24.04`). Atualizar não remove a limitação.

**Decisão:**

- Manter a 1.7.7 homologada.
- Manter o override de label, que é o mecanismo documentado.
- Restringir o override a esse único rótulo. `tests/test_workflows.py` recusa qualquer outro label, a palavra `self-hosted` e jobs fora de `ubuntu-26.04`.
- A adoção da 1.7.12 por outras correções é independente e depende de homologação no lock com aprovação.
- Quando o upstream suportar o rótulo, o override será removido.

## Resolução objetiva (02/12/2026)

Estas resoluções não executaram nenhuma operação cloud, instalação, alteração do GitHub ou push. Cada item indica o que falta para fechá-lo.

### AZ-CD-02 — roles e lições de ciclo de vida

- O GUID do Storage Blob Data Owner (`b7e6dc6d-f1e8-4753-8033-0f276bb0955b`) foi confirmado como `BuiltInRole` pelo Azure CLI, junto com as outras cinco roles da condição ABAC.
- Lição do AWS-001: a permissão precisa valer em todo o ciclo, inclusive em leituras durante o destroy e em chamadas implícitas do provider. No AzureRM 5.14.0, `features {}` chamava a API de soft delete do APIM no escopo da subscription (purga no destroy e recuperação no create). Também lia o Data Plane das contas com firewall Deny e criava a regra do Application Insights fora do state. Os features passam a ser explícitos (`cb18224` e `6e0848b`), sem ampliar a Workload Provisioner. A purga do APIM continua humana.
- Os pontos a confirmar no primeiro dispatch continuam gates do Acceptance, sem permissão preventiva: o polling assíncrono do ARM com role no RG e eventuais ações `POST` de leitura do Event Grid.

### AZ-CD-03 — runner híbrido (implementado em 03/12/2026)

A conta dona do repositório é pessoal, então runner groups restritos a workflows (o controle do GitHub que limita um runner a workflows específicos) não existem aqui. Rótulos, aprovação de forks e condições YAML não são fronteiras isoladamente. As fronteiras são três:

| Fronteira | Controle | Garantido por |
| --- | --- | --- |
| Credencial | Os environments `lab-*` aceitam só a `main`, sem bypass de administradores; o subject OIDC é imutável e inclui o environment. Um job fora da `main` não obtém token aceito pela federated credential | GitHub e Entra |
| Host | Container LXD não privilegiado, com idmap isolado (root do container = UID alto do host), sem nesting, sem mounts do host, sem socket Docker e sem caches humanos. Usuário `runner` sem sudo. `--ephemeral`: o container some ao parar | Kernel (user namespaces) e LXD |
| Exposição | Runner JIT de um único job, registrado pelo operador somente depois que o job autenticado da `main` está na fila, com rótulo único `ecel-azure001-<run_id>-<attempt>`. Workflows de fork exigem aprovação para todos os colaboradores externos | GitHub (JIT `generate-jitconfig`) |

Mesmo que código não confiável chegasse ao runner, ele não obteria credencial cloud: o storage não aceita shared key e as identidades CI só trocam tokens de jobs nos environments da `main`.

Isolamento comprovado antes do registro:
- rede `ecelrun0` sem IPv6, com ACL `ecel-runner-egress`: DNS apenas no gateway; RFC 1918, link-local (metadata), CGNAT, loopback e multicast rejeitados; ingress rejeitado;
- testes de dentro do container: LAN, host, bridges Docker e 169.254.169.254 bloqueados; GitHub e ARM alcançáveis;
- storage da Federation acessado anonimamente: `PublicAccessNotPermitted` (passou pelo firewall; IP bloqueado responderia `AuthorizationFailure`). Firewall inalterado.

Imagem `ecel-runner-v2`: Ubuntu 24.04, actions/runner 2.338.2 (SHA-256 do release verificado), Azure CLI 2.88.0 (`apt-mark hold`) e CPython 3.13.18 do lock da toolchain (SHA-256 verificado) como `python3` dos jobs.

Workflows: `runs-on: [self-hosted, "ecel-azure001-${{ github.run_id }}-${{ github.run_attempt }}"]` somente nos seis jobs com environment e `id-token: write` (`plan`, `apply`, `acceptance`, `destroy-plan`, `destroy` e `reconcile`). `ci.yml` e `quality-gates.yml` continuam GitHub-hosted, sem id-token e sem secrets; `tests/test_workflows.py` impõe essa divisão.

Procedimento do operador, um container por job, após o dispatch na `main` e com o job na fila (o `lab-deploy` e o `lab-cleanup` ainda exigem o reviewer):

```bash
R=RnN90/ecel-azure-001-serverless-logistics; JOB_HOME=/home/runner  # home do usuário runner dentro do container
label="ecel-azure001-$RUN_ID-$ATTEMPT"; name="jit-$RUN_ID-$(openssl rand -hex 3)"
resp=$(gh api -X POST "repos/$R/actions/runners/generate-jitconfig" -f name="$name" -F runner_group_id=1 \
  -f 'labels[]=self-hosted' -f "labels[]=$label" -f work_folder=_work)
lxc launch ecel-runner-v2 "$name" --ephemeral -p ecel-runner
jq -r .encoded_jit_config <<<"$resp" | lxc exec "$name" --user 1001 --group 1001 --env HOME="$JOB_HOME" \
  --cwd "$JOB_HOME/actions-runner" -- bash -c 'cfg=$(cat); exec ./run.sh --jitconfig "$cfg"'
unset resp; lxc stop "$name" 2>/dev/null || true   # ephemeral: removido ao parar
```

O `run.sh` termina sozinho após o job. Com o container parado, o runner JIT sai do repositório.

### AZ-CD-04 — reavaliação: push deployment (03/12/2026)

A dependência circular foi removida: plan e apply de criação não exigem mais a rota, que só pode ser testada com a infraestrutura aplicada.

A rota prioritária passa a ser o push deployment nativo (`config-zip`, já no `deploy.yml`):

- A documentação distingue push (o cliente envia o pacote ao `/api/publish` do host SCM) de ARM OneDeploy com `packageUri`.
- No push, o serviço de deployment grava o pacote no container de deployment. O cliente não faz upload direto, então o runner não precisa alcançar o storage de runtime.
- A ci-deploy tem `Microsoft.Web/sites/*` com `publishxml` negado: autenticação Entra sem publishing credentials. `webdeploy_publish_basic_authentication_enabled = false`.
- O ZIP release já traz `.python_packages/lib/site-packages`, por isso `--build-remote false`.

Restrições de rede:

| Function | Entrada | Push |
| --- | --- | --- |
| Ingestão | `public_network_access_enabled = true` (APIM + Easy Auth) | SCM alcançável pelo runner, com token Entra |
| Consumer | `public_network_access_enabled = false` | SCM inacessível fora da VNet; o push falha fechado |

Pendente de evidência no bootstrap: a escrita do serviço de deployment no storage de runtime (Deny, só a subnet, `bypass = None`). A documentação não declara o caminho de rede dessa escrita.

Para a consumer, qualquer rota exige uma mudança de entrada ou de rede, a aprovar em separado (ver a seção seguinte).

### AZ-CD-04 — rede da consumer para o push (aprovada em 03/12/2026)

Mudança só no workload consumer:

- `public_network_access_enabled = true`, com `ip_restriction_default_action = "Deny"` e nenhuma regra Allow no endpoint principal.
- `scm_ip_restriction_default_action = "Deny"` e uma única regra Allow, o `/32` do egress do runner JIT.
- `scm_use_main_ip_restriction = false`.
- Autenticação básica desabilitada; o deployment exige token Entra da ci-deploy.
- O IP vem do secret `RUNNER_EGRESS_IP` do `lab-plan`, o mesmo egress já autorizado no firewall da Federation. Não fica no repositório. A variável recusa prefixo e faixas privadas, reservadas e multicast.
- Sem mudanças na Federation, no firewall do runtime storage nem no bypass (continua `None`). A ingestão não muda.

Antes do push, o `access-check` lê as restrições efetivas (`config/web`) e recusa:

- qualquer Allow no endpoint principal da consumer;
- SCM herdando o principal;
- SCM com mais de uma regra Allow, ou com uma regra que não seja `/32`.

Testes: `terraform test` (`tests/consumer_access.tftest.hcl`) e `tests/test_pipeline.py`.

### Recuperação do primeiro apply parcial (03/12/2026)

O run 47021999035 aplicou parte da infraestrutura e parou com dois diagnósticos. O state foi preservado; nada foi destruído para recomeçar.

**Event Grid, dead-letter com identidade gerenciada.**

- A criação da event subscription falhou com `Managed Identity Authorization Error … does not have authorization to deliver to the deadletter endpoint`.
- A documentação oficial pede **Storage Blob Data Contributor na storage account** usada para dead-letter. O escopo de container é recusado na validação.
- Correção: `deadletter_delivery` passa ao escopo da conta `delivery`.
  - A conta é dedicada ao dead-letter do AZURE-001 e só tem o container `event-delivery-deadletters`.
  - Identidade, role, firewall, bypass, Shared Key e `depends_on` continuam iguais.
- Regressão: `tests/deadletter_scope.tftest.hcl`.

**Application Insights, regra gerada.**

- O cabeçalho do diagnóstico se perdeu (o job mostrava só `tail -n 30`), e a causa exata não pôde ser recuperada.
- Activity log:
  - componente criado às 02:49:26;
  - action group "Application Insights Smart Detection" e regra "Failure Anomalies" criados pelo Azure às 02:59:26–28;
  - nenhuma escrita da ci-deploy na regra.
- Hipótese mais provável, **não comprovada**: o provider desistiu de esperar pela regra antes de o Azure criá-la.
- No AzureRM 5.14.0, `disable_generated_rule = true`:
  - na criação, espera a regra e a desabilita;
  - no destroy, a exclui;
  - nunca trata o action group;
  - exigiria `Microsoft.AlertsManagement/smartDetectorAlertRules/write` e `/delete`, fora da role da ci-deploy.
- Decisão: `disable_generated_rule = false`, sem ampliar RBAC; a regra fica habilitada durante o LAB.
- Os dois recursos gerados ficam fora do state. No reconcile desta recuperação, a remoção administrativa complementar exclui só os dois IDs registrados: primeiro a regra, depois o action group. É uma exceção de cleanup desta recuperação, não o Golden Path.

**Substituição controlada.**

- `summarize --kind apply` continua recusando exclusões e substituições.
- A única exceção é temporária: substituição completa de `module.transport.azurerm_role_assignment.deadletter_delivery`, com:
  - mesma identidade e mesma role;
  - escopo antigo no container de dead-letter;
  - escopo novo na conta que o contém.
- A exceção expira com a janela deste LAB (2026-12-04T02:43:29Z).
- Qualquer outra substituição, como a do Application Insights caso esteja tainted, faz o plan ser recusado.

**Logs.** O resumo sanitizado do plan e o SHA-256 do bundle vão também para o log. Falhas de plan/apply/destroy mostram todos os diagnósticos do Terraform, não só as últimas 30 linhas. O saved plan continua apenas no container WORM privado.

### AZ-CD-04 — protocolo do teste controlado do OneDeploy

O teste roda depois da Federation e do primeiro apply de infraestrutura, no `lab-deploy`, sem rota pública alternativa:

1. Publicar o `*-release.zip` (SHA-256 do bundle) no container de deployment da própria function, por `--auth-mode login`.
2. `PUT {site}/extensions/onedeploy` via ARM, com `packageUri` desse blob, sem SAS e sem shared key.
3. Registrar a identidade que buscou o pacote (logs da plataforma), o caminho de rede (VNet integration), a autenticação básica desabilitada e o SHA-256 do pacote ativo.
4. Uma falha de alcance ou de identidade reprova a rota. Nesse caso, reavaliar o runner com rede privada (AZ-CD-03), sem abrir o SCM.

`ONEDEPLOY_ROUTE_ACCEPTANCE_SHA256` só é definido com essa evidência, e até lá o gate continua fechado.

### AZ-CD-06 — Trivy e TFLint

- **Trivy 0.77.0:** adotado em `8c8927d` (lock por SHA-256, checks embutidos, HIGH/CRITICAL bloqueiam). A primeira execução real será na CI GitHub-hosted, porque o host não executa binários recém-baixados e o perfil local continua em 0.76.2 (migração dependente de aprovação). Revalidar os advisories da 0.77.0 antes do merge.
- **TFLint:** a proposta (b) está implementada como controle compensatório em `tests/test_terraform_hygiene.py` (declarações não usadas, versões exatas na root, faixa nos módulos e sources locais). Ela não aceita risco nem substitui o TFLint. A escolha entre (a) e (b) continua com o owner, e o gate do TFLint continua BLOCKED enquanto não houver release corrigida ou aceite próprio.

**Exceção AVD-AZU-0010 (aprovada pelo owner em 03/12/2026).** Na primeira execução remota, o Trivy 0.77.0 reprovou com AZU-0010 HIGH nas duas instâncias de `module.flex-app` (`azurerm_storage_account.runtime`, `network_rules` com `bypass = ["None"]`). A correção sugerida (`bypass = ["AzureServices"]`) abriria caminho de rede para serviços Microsoft confiáveis de qualquer tenant. Isso contraria o desenho: o storage de runtime só aceita a subnet do LAB.

- **Justificativa:**
  - as Functions Flex alcançam o storage pela VNet integration, na subnet delegada a `Microsoft.App/environments` com service endpoint `Microsoft.Storage`;
  - `default_action = "Deny"`;
  - Shared Key desabilitada (`shared_access_key_enabled = false`, `default_to_oauth_authentication = true`);
  - acesso só por Managed Identity user-assigned com `Storage Blob Data Owner` no próprio storage.
- **Mecanismo:** comentário inline nativo `#trivy:ignore:AVD-AZU-0010:exp:2026-12-28`, imediatamente acima do bloco `network_rules`. Sem `.trivyignore` nem supressão global. O Trivy restringe a supressão ao ID e ao bloco anotado; os demais checks continuam bloqueantes. `tests/test_terraform_hygiene.py` impõe uma única ocorrência, nesse bloco, com expiração.
- **Validade:** a supressão expira em 28/12/2026, quando o gate volta a reprovar. Ela deve ser revista antes disso se a arquitetura de rede mudar.
  - *Atualização (19/12/2026 — ECEL Phase 02 / Plan 02.1 e migração para `ecel-modules` `v0.5.0`):* exceção renovada formalmente até `2027-03-19` UTC (revisões intermediárias em `2027-01-19` e `2027-02-19`), com atualização das referências dos módulos Azure para `e364021b31eefc9e05705ac78ae95909f4777d2c` sem alteração de recursos ou contratos.
- **Validação funcional obrigatória no primeiro Deploy:** as Functions iniciam, leem o pacote e operam com o storage sem bypass. Se falhar, a exceção é reavaliada; o bypass não é habilitado.


## Platform Acceptance e capacidade real (03/12/2026)

**AZ-CD-05, resposta real.** O primeiro preflight real em East US 2 (Azure CLI 2.88.0) reprovou fechado: o `endOfLifeDate` chega como Date JavaScript (`Wed Oct 31 2029 00:00:00 GMT+0000 (Coordinated Universal Time)`), não em ISO 8601. O gate passa a aceitar esse formato somente com UTC explícito. Qualquer outro fuso ou formato continua reprovando. A resposta real fica em `tests/fixtures/flex-runtimes-python-eastus2-20261203.json`, e a oferta Python 3.13/FC1 vai até 31/10/2029.

**AZF-007.** `platform-acceptance.yml` (somente `workflow_dispatch` na `main`) executa, no runner JIT, uma sessão por identidade CI. Cada sessão faz login OIDC efetivo, Identity Guard por claims, `init` autenticado do backend do LAB, probes de isolamento (Foundation e RG da plataforma negados; subject `lab-plan` recusado pela ci-deploy) e leituras autorizadas: blob list e `state list` na ci-plan; `state list` e leitura da subnet na ci-deploy. O workflow não cria recursos nem o state do LAB: o lock do backend só é exercido pelo primeiro plan real. O `repository_checks.py` passa a permitir OIDC neste workflow, além de `deploy.yml` e `cleanup.yml`.

### Recuperação — untaint excepcional do Application Insights (03/12/2026)

O primeiro apply (run 47021999035) falhou no polling do create de `azurerm_application_insights.lab`, que ficou marcado como tainted. O recurso real é idêntico à configuração. O plan de recuperação (run 47211716986) recusou o replacement.

Decisão do owner: remover só essa marcação com `terraform untaint -lock=true`, pelo job `recovery-untaint` do `deploy.yml`:
- `lab-deploy` com aprovação humana, ci-deploy e runner JIT;
- endereço fixo, starts_at original e validade até o fim daquela janela;
- pré-condições de state e ARM e pós-condições: mesmo lineage, nova versão, nenhuma outra alteração e lease liberado.

Intervenção excepcional, fora do Golden Path. O job e o subcomando `recovery-untaint` saem do repositório depois do uso.

Uso registrado: run 47214362467, lineage preservado, serial 11 → 12, lease liberado.

### Recuperação — untaint excepcional da event subscription (03/12/2026)

O apply do run 47214823098 criou a event subscription `shipments` (`Succeeded`), mas o read-after-create chamou `GetFullURL` sem a action `getFullUrl/action` e recebeu 403. O AzureRM 5.14.0 só tolera 400 nessa chamada (`eventgrid_event_subscription/r_read.go:41-47`), por isso o recurso ficou tainted. A correção RBAC está na Federation, na matriz Provider Authorization Contract.

O mesmo job `recovery-untaint` passa a ter como único alvo `module.transport.azurerm_eventgrid_event_subscription.shipments`. O caminho do App Insights foi removido depois do uso.

Pré-condições:
- o alvo é o único recurso tainted e não há instância deposed;
- mesmo ID sob o topic do state, `Succeeded`;
- topic, fila Service Bus (sem webhook), identidades SystemAssigned, dead-letter (conta e container), retry (10/1440), filtros e schema iguais ao Terraform.

Se o recurso não estiver tainted, a pré-condição recusa e nada é alterado. Pós-condições: as mesmas do App Insights. O job e o subcomando saem do repositório depois da recuperação.

### Encerramento das intervenções de recuperação (04/12/2026)

O ciclo terminou com o cleanup 47230410469. Já usados e expirados, saem do repositório:
- o job e o subcomando `recovery-untaint`;
- a exceção de substituição de `deadletter_delivery`.

As seções acima são o registro histórico. A Approved Execution Window também saiu: o lifecycle passa a ser sob demanda (ADR-002).

### Workload Stabilization (04/12/2026)

**AzureWebJobsStorage (AzAPI 2.14.0, só nos dois `Microsoft.Web/sites`):**
- O AzureRM 5.14.0 grava `AzureWebJobsStorage` com `AccountKey` vazio, mesmo com `UserAssignedIdentity`:
  - `function_app_flex_consumption_resource.go:426-429`;
  - `helpers/function_app_schema.go:2088-2089`.
- O host prefere essa string às settings `__*` e recebe 403 (Shared Key desabilitada).
- Sem correção nativa ou em release: as issues #29693, #29149 e #33211 e o PR #29910 seguem abertos, e as releases 5.15.0 e 5.16.0 não corrigem.
- `AzureWebJobsStorage = ""` é parcial: o scale controller deixa de escalar triggers não-HTTP (#29149).
- O site passa a `azapi_resource` (`Microsoft.Web/sites@2024-11-01`):
  - deployment storage e host storage por identidade gerenciada;
  - nenhuma connection string;
  - HTTPS, TLS 1.2, FTP e depuração remota desabilitados;
  - VNet integration e restrições existentes.
- Easy Auth e basic auth SCM/FTP desabilitada via `azapi_update_resource`: sub-recursos de configuração, removidos com o site.
- Procedência do provider:
  - SHA256SUMS assinado (chave `6F0B91BDE98478CF`, publicada pelo registry no namespace Azure), assinatura válida;
  - SHA-256 do zip linux_amd64 igual;
  - lockfile com `h1` (linux_amd64) e `zh` das 13 plataformas.
- **Cobertura:** o Trivy 0.77.0 não analisava o `azurerm_function_app_flex_consumption`, porque o adapter de App Service cobre só `app_service`, `*_web_app` e `*function_app`. A troca não remove análise existente.
- **Compensações:**
  - `consumer_access.tftest.hcl` (baseline, host storage, Easy Auth, casos negativos);
  - validação do módulo que recusa `AzureWebJobsStorage*` e `AccountKey=`;
  - `access-check` pré-push com a configuração efetiva. Para o host storage, confere que `AzureWebJobsStorage` está ausente, `__credential` = `managedidentity`, e `__clientId` e `__accountName` iguais ao output `host_storage` do app. Os três valores (não secretos) são só comparados, nunca impressos; nenhuma outra setting tem valor lido.
- O GET do site devolve `siteConfig` com todos os campos `null` (fixture `site-get-siteconfig.json`), e o AzAPI 2.14.0 só ignora propriedades ausentes, não nulas. Os deploys 47394911674 e 47399165459 mostraram update permanente nos dois sites, e na API do APIM por dependência do hostname, e o no-op do acceptance recusou. Exceção única: `ignore_changes = [body.properties.siteConfig]` no site do módulo flex-app. O `siteConfig` é enviado na criação; mudanças posteriores exigem novo ciclo do LAB. O `access-check` confere a configuração efetiva a cada deploy e falha fechado.
  - **Aprovação do proprietário (04/12/2026, PR #21):** exceção aceita só no contexto dos LABs descartáveis, restrita a `body.properties.siteConfig` do site do módulo flex-app, sem extensão a outros recursos ou atributos.
  - **Limite da compensação:** o `access-check` valida os controles de segurança (TLS, FTP, depuração remota, SCM com regras próprias, restrições de acesso) e o host storage por identidade (`AzureWebJobsStorage` ausente, `__credential`, `__clientId` e `__accountName`). Ele **não** valida a totalidade dos valores de `appSettings`. O no-op do Terraform não representa ausência integral de drift nesse bloco.
- `ignore_missing_property = true` permanece só com a justificativa acima e os controles compensatórios listados. Por isso o no-op do Terraform **não** comprova ausência de drift em `siteConfig.appSettings` e nas restrições; essa parte é coberta pelo `access-check`.
- Runtime e no-op: comprovação no próximo ciclo real.

**APIM em soft delete:**
- Mecanismo definitivo (owner, 04/12/2026). O nome passa a incluir 8 caracteres do UUID de `terraform_data.cycle` (built-in, sem input ou triggers): criado no início do ciclo, preservado no state até o cleanup e novo no próximo ciclo.
- Sem purge, sem recuperação e sem permissão na subscription. O soft delete anterior (48 h, sem custo) não bloqueia.
- O AzureRM só chama `GET` e `DELETE` em `/locations/{loc}/deletedServices/{name}` (`locations/deletedservices/read` e `/delete`); nunca `deletedservices/read` (lista da subscription).

**Alertas gerados pelo Application Insights:**
- `disable_generated_rule = false` (o polling da regra falhou no create em 03/12).
- O job `destroy` do `cleanup.yml` (ci-deploy, mesma aprovação lab-cleanup), depois do apply:
  - deriva os IDs da regra Failure Anomalies e do action group "Application Insights Smart Detection" do Application Insights do destroy plan aprovado;
  - recusa qualquer outro recurso no RG, escopo, detector, referência, tags ou receivers divergentes;
  - remove a regra antes do action group; NotFound é idempotente.
- Exige da Provisioner só `smartDetectorAlertRules/delete` e `actionGroups/delete` (leituras já cobertas por `*/read`).
- Correspondência exata quando presentes: a regra referencia exatamente o action group gerado (lista vazia ou adicional recusa), e o action group tem exatamente os receivers Monitoring Contributor e Monitoring Reader, sem outros receivers nem tags.
- **Limitação:** a identidade do cleanup (ci-deploy, só no RG do LAB) **não consegue verificar** referências ao action group feitas de fora do RG. O mecanismo não comprova ausência de referências externas, e o escopo RBAC não é ampliado para isso.
- **Índice do ARM (05/12/2026, cleanup 47459992623):** logo após o destroy, `az resource list` pode listar recursos cuja exclusão o Terraform já concluiu. Cada ID listado é lido diretamente uma vez. NotFound só é aceito para IDs entre as exclusões do destroy plan aprovado. Os demais recusam com tipo e nome sanitizados. Sem retry, sem espera e sem allowlist nova.
- **Regra operacional:** a regra Failure Anomalies e o action group "Application Insights Smart Detection" do LAB são exclusivos do LAB e não podem ter consumidores externos (alertas, regras ou automações de outros escopos).

**Endpoint do APIM por ciclo:** o hostname muda a cada ciclo. Acceptance, documentação, exercícios hands-on e integrações obtêm o endpoint pelo output `shipment_api` (`terraform -chdir=terraform/environments/lab output -raw shipment_api`), nunca por um hostname fixo de um ciclo.

## Golden Path em runners GitHub-hosted (04/12/2026)

A Hosted Proof homologou, em runner GitHub-hosted, a publicação por OneDeploy via ARM a partir de blob privado com User Delegation SAS: runs 47374707434 (v1) e 47378422491 (v2), com 6 invocações reais da TimerProof. O LAB adota essa rota e retira o runner JIT LXD (AZ-CD-03) e a dependência do IP de egress do homelab.

| Antes (AZ-CD-03/04) | Agora | Motivo |
| --- | --- | --- |
| Runner JIT LXD por job, registrado pelo operador | `ubuntu-26.04` efêmero | Reprodutível por terceiros; sem homelab nem registro manual |
| `config-zip` para o SCM, com o SCM da consumer liberado só no /32 do runner | `PUT extensions/onedeploy` (ARM) com `packageUri` SAS; consumer com `publicNetworkAccess = Disabled` | O runner não precisa de rede até o site, e a exposição diminui |
| Grant e revoke RBAC por execução (Hosted Proof) | `Storage Blob Delegator` permanente da ci-deploy na conta da Federation, mais a leitura de bundles existente | Autorização proporcional aprovada uma vez; o SAS continua limitado a um blob, leitura, HTTPS e 10 min |
| Espera fixa de 10 min após o grant | Leitura OAuth e emissão do SAS com backoff limitado só para `AuthorizationPermissionMismatch` | Elimina a corrida entre grant e Deploy sem repetir recusas permanentes |

Pré-requisitos da Federation, que exigem aprovação de RBAC e de rede e um Apply administrativo:

- `Storage Blob Delegator` para a ci-deploy na conta de state e bundles;
- acesso de rede público com autenticação somente Entra (Shared Key desabilitada, sem acesso anônimo), como no storage homologado da prova.

O aceite da Platform Acceptance e o primeiro deploy depois do Apply comprovam a rota. Os controles mantidos:

- OIDC por environment com subject imutável;
- aprovação humana em `lab-plan`, `lab-deploy` e `lab-cleanup`;
- bundle WORM de uso único e saved plan vinculado;
- Basic Auth SCM/FTP desabilitada;
- host storage só por identidade gerenciada.

Diferença em relação ao AWS-001: o AWS publica o código das Lambdas pelo próprio `apply` (S3 com IAM), sem endpoint de publicação no runtime. Na Azure, o pacote Flex precisa passar pelo OneDeploy, por isso existem o SAS e o monitor assíncrono.

## Deploy sem inputs e sem gate de rota (05/12/2026)

**Status:** aceito. Atualiza o `onedeploy-gate`, o bootstrap controlado (AZ-CD-04) e o modo `diagnose`; as decisões e evidências anteriores permanecem como registro histórico.

**Contexto:** a rota OneDeploy via ARM foi homologada (Hosted Proof, runs 47374707434 e 47378422491; publicação regular no lifecycle de 04/12/2026). O `onedeploy-gate` conferia apenas o formato SHA-256 de `ONEDEPLOY_ROUTE_ACCEPTANCE_SHA256`, sem ler a evidência correspondente. Na prática, exigia que o primeiro deployment de cada repositório usasse um input de bootstrap e que alguém registrasse um hash manualmente.

**Decisão:**

- `deploy.yml` sem inputs, com a mesma interface do AWS-001.
- Sai o gate e a variável. A garantia passa a ser a verificação efetiva da rota em toda publicação, já existente e fail-closed: pacote no blob idêntico ao do bundle aprovado; User Delegation SAS de leitura do blob exato, https, 10 min; sondas positivas e negativas da origem; `access-check` do site; autenticação básica (SCM e FTP) desabilitada; OneDeploy ARM até o estado final; indexação das Functions esperadas; aceite com no-op e sondas.
- O diagnóstico do `diagnose` passa ao aceite normal: com mudanças no no-op, roda também o plan sem refresh; as sondas rodam mesmo quando o no-op falha.

**Consequências:** a aprovação humana do `lab-deploy`, o OIDC por environment, o bundle WORM e a integridade do saved plan permanecem inalterados. Nenhuma permissão nova. O diagnóstico sem apply de um LAB existente deixa de existir como modo separado: um `Deploy` sobre um LAB íntegro produz plan sem mudanças, e o aceite mostra qualquer divergência.

