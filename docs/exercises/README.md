# Exercícios hands-on do AZURE-001

Oito exercícios, 3h35 no total. Você recebe uma plataforma serverless em operação e trabalha como o engenheiro responsável por ela: investiga no Azure Portal, propõe mudanças em código e justifica decisões. Somente dados sintéticos.

## Matriz

| Exercício | Tempo | Desafio | Tipos de atividade | Cenários técnicos | Guia |
| --- | --- | --- | --- | --- | --- |
| E01 Architecture Discovery & IaC | 20 min | Explicar a plataforma e dizer o que o Terraform controla ou não | Observação, Configuração, Trade-offs | Inventário, módulos, drift | [E01](e01-architecture-discovery-iac.md) |
| E02 Identity & API Security | 25 min | Descobrir qual camada recusa cada chamada e atender a um pedido de acesso mínimo | Diagnóstico, Configuração, Trade-offs | Fronteiras de identidade, CORS | [E02](e02-identity-api-security.md) |
| E03 Serverless Computing & Scaling | 25 min | Explicar por que alguns eventos demoram e decidir se vale pagar para evitar | Diagnóstico, Configuração, Trade-offs | Cold start, concorrência, limites | [E03](e03-serverless-scaling.md) |
| E04 Event-Driven Architecture | 30 min | Provar a diferença entre "aceito" e "processado" | Observação, Diagnóstico, Configuração, Trade-offs | Evento fora de ordem, papel de Event Grid e Service Bus | [E04](e04-event-driven-architecture.md) |
| E05 NoSQL & Distributed Consistency | 30 min | Explicar como o Cosmos DB protege o estado sob repetição e disputa | Diagnóstico, Configuração, Trade-offs | `duplicate` e `event_id_conflict`, conflito de sequência, partição, ETag e RUs | [E05](e05-nosql-consistency.md) |
| E06 Reliability & Failure Recovery | 35 min | Recuperar uma remessa travada sem criar outro problema | Diagnóstico, Recuperação, Configuração, Trade-offs | Retry, DLQ, cliente resiliente. Opcional avançado: falha de entrega do Event Grid | [E06](e06-reliability-recovery.md) |
| E07 Observability & Troubleshooting | 25 min | Reconstruir um incidente só pela telemetria | Diagnóstico, Configuração, Trade-offs | Correlação end-to-end, KQL, lacunas e atraso da telemetria | [E07](e07-observability-troubleshooting.md) |
| E08 Performance, FinOps & Lifecycle | 25 min | Apontar o que custa, o que cortar e provar que nada sobrou | Observação, Configuração, Trade-offs | Custo fixo e variável, destroy plan, reconciliação | [E08](e08-performance-finops-lifecycle.md) |

Cada cenário é exercitado em um só guia. O E06 recupera a remessa travada no E04, e o E07 investiga os envios do E05: faça os três no mesmo ciclo do LAB.

## Tipos de atividade

| Tipo | O que você faz |
| --- | --- |
| **Observação** | Lê configuração e estado, sem mudar nada |
| **Diagnóstico** | Formula uma hipótese e a confirma com evidência |
| **Configuração** | Muda código ou configuração, com efeito previsto e reversível |
| **Recuperação** | Devolve o sistema ao estado correto |
| **Trade-offs** | Compara alternativas e defende uma decisão |

## Como trabalhar

1. Leia o contexto e o desafio. Tente resolver antes de abrir as dicas, que vão da mais leve à mais direta.
2. Guarde as evidências pedidas. Não registre tokens, IDs de assinatura ou de tenant.
3. Só então compare com a solução, em [solutions](solutions/).

Use um prefixo próprio nas remessas, como `E03-ANA-001`, e nunca altere as remessas de outra pessoa. O Azure fica como está: as mudanças de código são feitas em uma cópia local, sem Apply, e descartadas no final.

## Intervenções no Portal

Quatro intervenções reais e uma opcional estão aprovadas conceitualmente em [intervenções](interventions.md), com a proposta de autorização. Nenhuma permissão foi concedida, e cada guia funciona sem elas.

## Preparação

- LAB provisionado pelo `Deploy` e URL do frontend registrada com `ecel-azure001-redirect set`.
- Acesso ao Azure Portal e ao resource group `rg-ecel-azure001-lab`.
- Clone deste repositório, Terraform 1.15.8, Python 3.13 com pytest, `curl` e Azure CLI.
- Para as atividades de Terraform, uma vez, sem credenciais cloud:

```sh
make terraform-modules
cd terraform/environments/lab
terraform init -backend=false -input=false -lockfile=readonly -get=false
terraform test
```

## Funções de terminal

O frontend só envia o próximo evento válido. Para repetir, reordenar ou reutilizar eventos, use as funções de [api.sh](api.sh), em bash, na raiz do repositório:

```sh
SITE=https://<frontend>.azurestaticapps.net; . docs/exercises/api.sh
entrar   # login com a sua identidade
```

`evento` grava um evento em `local/exercises/`, sem sobrescrever; `enviar` o envia; `historico` consulta a remessa; `az_lab` executa o Azure CLI na sessão dos exercícios; `sair` a encerra. Suas outras sessões do Azure CLI não são usadas nem alteradas.

O login só continua se a API e o frontend existirem no resource group do LAB. O token dura cerca de uma hora, nunca é impresso e só é enviado a essa API. Execute `sair` antes de fechar o terminal, para apagar a sessão temporária. Se ele expirar, use `sair` e `entrar`. Nas consultas KQL, troque `ana` pelo seu nome.

## Permissões

Hoje só o operador do LAB tem este acesso: `Reader` no resource group e as app roles `Shipment.Submit` e `Shipment.Read`.

| Operação | Usada em | Situação |
| --- | --- | --- |
| Enviar e consultar remessas pelo frontend e pela API | E02 a E08 | **Comprovada** na homologação de 08/12/2026 |
| Consultar logs no Log Analytics | E03 a E08 | **Comprovada** pela API; a tela do Portal será conferida na validação |
| Ler métricas e a contagem de mensagens da fila e da DLQ | E03, E04, E06, E07 | **Comprovada** pela API; a tela do Portal será conferida na validação |
| Ler recursos, tags, role assignments e a policy do APIM | E01, E02, E05 | **Prevista** na role `Reader` (`*/read`); conferir na validação |
| Ler role assignments de dados do Cosmos DB pelo Azure CLI | E02 | **Prevista** na role `Reader`; conferir na validação |
| Ver os valores das app settings das Functions | Nenhum | **Indisponível**: exige `Microsoft.Web/sites/config/list/action` |
| Abrir mensagens no Service Bus Explorer | Intervenção do E06 | **Indisponível**: depende da [autorização hands-on](interventions.md#autorização-hands-on) |
| Ler itens no Data Explorer do Cosmos DB | Nenhum | **Indisponível**: exige role de dados e acesso pela subnet do LAB |
| Ver custos no Cost analysis | Nenhum | **Indisponível**: exige `Cost Management Reader` |
| Alterar tags, fila ou alertas | Intervenções | **Indisponível**: depende da [autorização hands-on](interventions.md#autorização-hands-on) |
| Alterar a escala de uma Function | Nenhum | **Adiada** |

Nenhum exercício usa a identidade administrativa no lugar do participante. Uma tela recusada é uma informação válida: registre a operação negada e siga.

## Assessment

Cada guia lista critérios para o Assessment futuro. Eles ainda não são verificados automaticamente.
