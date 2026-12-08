# Intervenções práticas no Azure Portal

**Nenhuma permissão foi criada.** I1, I3, I4, I5 e I6 estão aprovadas conceitualmente e aguardam a autorização abaixo. Os oito exercícios funcionam sem elas.

## Matriz

| ID | Exercício | Intervenção | Permissão | Restauração comprovada por | Situação |
| --- | --- | --- | --- | --- | --- |
| I1 | E01 | Mudar uma tag e ver o drift | `Microsoft.Resources/tags/write` | Tag ausente | Aprovada |
| I2 | E03 | Ligar uma instância always ready | `Microsoft.Web/sites/write` | — | **Adiada** |
| I3 | E04 | Pausar e retomar o consumo da fila | `Microsoft.ServiceBus/namespaces/queues/write` | Status `Active` e fila vazia | Aprovada |
| I4 | E06 | Encerrar uma mensagem da DLQ | `Microsoft.ServiceBus/namespaces/messages/receive/action` (dados) | Peek sem a mensagem e com as demais | Aprovada |
| I5 | E07 | Criar e excluir um alerta | `Microsoft.Insights/metricAlerts/write` e `delete` | Listagem vazia | Aprovada |
| I6 | E06, opcional | Interromper a entrega do Event Grid | A mesma de I3 | Status `Active` e evento no histórico | Aprovada, opcional |
| — | E02, E05, E08 | Nenhuma | — | — | Ver o final da página |

## Autorização hands-on

Proposta: **uma role customizada e uma atribuição temporária** para o `ecel-operator`, no resource group do LAB. Ela se soma ao `Reader` e às app roles que ele já tem.

```json
{
  "Name": "ECEL Azure-001 Hands-on",
  "IsCustom": true,
  "Description": "Intervenções temporárias dos exercícios do AZURE-001.",
  "Actions": [
    "Microsoft.Resources/tags/write",
    "Microsoft.ServiceBus/namespaces/queues/write",
    "Microsoft.Insights/metricAlerts/write",
    "Microsoft.Insights/metricAlerts/delete"
  ],
  "NotActions": [],
  "DataActions": ["Microsoft.ServiceBus/namespaces/messages/receive/action"],
  "NotDataActions": [],
  "AssignableScopes": ["/subscriptions/<assinatura>/resourceGroups/rg-ecel-azure001-lab"]
}
```

### O que cada permissão também permite

| Permissão | Efeito além do exercício |
| --- | --- |
| `tags/write` | Mudar tags de qualquer recurso do grupo e do próprio grupo, que pertence à Federation |
| `queues/write` | Criar filas e mudar TTL, número de entregas e encaminhamento. Não exclui filas nem cria chaves |
| `messages/receive/action` | Ler e remover qualquer mensagem, ativa ou em DLQ, inclusive com Purge. Não envia |
| `metricAlerts/write` e `delete` | Criar, alterar e excluir qualquer metric alert do grupo. Não cria action groups |

Nenhuma delas permite alterar RBAC, Functions, APIM, Cosmos DB ou Entra ID.

### Por que não usar roles built-in

- **`Tag Contributor`:** inclui também alertas clássicos, deployments e chamados de suporte, e a Microsoft informa que ela [não aplica tags a recursos pelo Portal](https://learn.microsoft.com/azure/azure-resource-manager/management/tag-resources).
- **`Azure Service Bus Data Receiver`:** daria o mesmo acesso às mensagens, com uma segunda atribuição.
- **`Monitoring Contributor` e `Contributor`:** muito mais amplas que o necessário.

### Por recurso ou no resource group

| | Por recurso | No resource group (recomendada) |
| --- | --- | --- |
| Atribuições por ciclo | Três: namespace, fila e grupo. O alerta exige o grupo de qualquer forma | Uma |
| Roles | Pelo menos duas, para não dar tudo em cada escopo | Uma |
| Alcance adicional | Nenhum | Tags dos demais recursos e criação de outras filas. O grupo tem um só namespace e uma só fila |
| Lifecycle | Refazer após cada Deploy. Os nomes se repetem entre ciclos: uma atribuição esquecida pode voltar a valer | Independe da recriação e expira sozinha |

O grupo é exclusivo deste LAB. O ganho real do escopo por recurso seria pequeno diante de três concessões e três revogações por ciclo.

### Permissão auxiliar do Portal

A documentação de alertas pede leitura do recurso monitorado e escrita no resource group, sem detalhar as actions da tela. Se o Portal recusar `Microsoft.Resources/deployments/*`, a role **não** será ampliada durante o ciclo: os guias do E01 e do E07 trazem o comando equivalente. Só uma recusa registrada justifica acrescentar uma action depois.

### Concessão, verificação e revogação

A concessão usa o mecanismo administrativo existente: atribuição **ativa e temporária** pelo PIM, feita pelo administrador.

| Etapa | Quem | O que fazer |
| --- | --- | --- |
| 1. Role | Administrador | Criar a definição uma única vez. Sem atribuição, ela não concede nada |
| 2. Concessão | Administrador | Após o Deploy aceito, atribuir pelo PIM como **Active**, por 8 horas, só no resource group |
| 3. Verificação | Administrador | Conferir role, principal, escopo e expiração |
| 4. Uso | Participante | Sair e entrar de novo no Portal e executar `entrar`. A propagação pode levar 10 minutos |
| 5. Restauração | Participante | Tag ausente, fila `Active`, nenhum alerta `e07-` |
| 6. Revogação | Administrador | Remover a atribuição no PIM **antes** do Cleanup, sem esperar a expiração |
| 7. Verificação | Ambos | Nenhuma atribuição da role no grupo. Após até 10 minutos, em nova sessão, acrescentar uma tag deve ser recusado |
| 8. Cleanup | Responsável | Executar o Cleanup e a reconciliação |

Um token de dados já emitido pode continuar aceito pelo Service Bus até expirar. O Cleanup remove a fila e encerra essa janela. A definição da role pode ficar para os próximos ciclos ou ser excluída, depois de removidas as atribuições.

## Como ver o drift

O participante não acessa o state. O responsável executa o Deploy até o plan, compartilha o resumo e **recusa** a aprovação. A execução termina como reprovada no GitHub, o que é esperado.

## I1 (E01): mudar uma tag e ver o drift

| Campo | Descrição |
| --- | --- |
| Objetivo educacional | Ver uma mudança manual aparecer no plan |
| Serviço afetado | Service Bus namespace |
| Configuração | Acrescentar a tag `exercise = e01` |
| Permissão mínima | `Microsoft.Resources/tags/write` |
| Escopo | Resource group do LAB; usar só no namespace |
| Impacto no Terraform | Um update que remove a tag |
| Restauração | Remover a tag e conferir em **Tags** |
| Alternativa | `az_lab tag update`, se o Portal recusar; sem permissão, atividades 3 e 4 do E01 |

## I2 (E03): ligar uma instância always ready

| Campo | Descrição |
| --- | --- |
| Objetivo educacional | Medir o cold start antes e depois e comparar com o custo |
| Serviço afetado | Function App consumidora (`-out`) |
| Configuração | Always ready = 1 para a function `consume`, por até 20 minutos |
| Permissão mínima | `Microsoft.Web/sites/write`; talvez também a leitura das app settings e a associação da identidade gerenciada |
| Escopo | Function App consumidora |
| Impacto no Terraform | Provavelmente **invisível no plan**: o código não declara always ready. Já o máximo de instâncias é declarado e apareceria |
| Restauração | Voltar always ready a 0 e conferir na tela. Não contar com o Apply para desfazer. Reserva de 20 minutos: menos de USD 0,01; se esquecida, cerca de USD 0,69 por dia |
| Alternativa | Medição e cálculo do E03, ou demonstração pelo responsável, sem empréstimo de identidade |

**Por que adiar:** `sites/write` não se limita à escala. Ela permite mudar a configuração da Function e, por esse caminho, agir com a identidade que grava no Cosmos DB. Reduzir o máximo de instâncias usa a mesma permissão e ensina menos: no volume do LAB, o efeito seria quase invisível.

## I3 (E04): pausar o consumo da fila

| Campo | Descrição |
| --- | --- |
| Objetivo educacional | Ver que a parada do consumidor vira atraso, não erro |
| Serviço afetado | Fila `shipments` do Service Bus |
| Configuração | Status `Active` → `Receive Disabled` → `Active`, por até 10 minutos |
| Permissão mínima | `Microsoft.ServiceBus/namespaces/queues/write` |
| Escopo | Resource group do LAB; usar só na fila `shipments` |
| Impacto no Terraform | Um update que volta o status para `Active` |
| Restauração | Voltar a `Active` e confirmar a fila vazia. Mensagens paradas por mais de 24 h vão para a DLQ |
| Alternativa | Atividade 4 do E04 e o atraso medido no E03 |

A mesma permissão altera outras propriedades da fila, como TTL e número de entregas. A pausa afeta todos os participantes do ambiente: combine o horário.

## I4 (E06): inspecionar e encerrar uma mensagem da DLQ

| Campo | Descrição |
| --- | --- |
| Objetivo educacional | Ler o motivo da falha e concluir a recuperação |
| Serviço afetado | DLQ da fila `shipments` |
| Configuração | Nenhuma: operação de dados. Peek, recebimento em PeekLock na DLQ e Complete só da mensagem selecionada |
| Permissão mínima | `Microsoft.ServiceBus/namespaces/messages/receive/action`. Envio é desnecessário: o reenvio usa a API |
| Escopo | Resource group do LAB; usar só na DLQ da fila `shipments` |
| Impacto no Terraform | Nenhum |
| Restauração | A remoção é definitiva. O evento continua em `local/exercises/` e pode ser reenviado pela API |
| Alternativa | Triagem por logs e histórico, no E06 |

**Seleção individual:** a [documentação do Explorer](https://learn.microsoft.com/azure/service-bus-messaging/explorer) descreve o Complete das mensagens selecionadas depois de um recebimento em PeekLock. O Explorer não busca por ID: a mensagem é localizada pelo corpo e pelo Sequence Number, com folga em uma DLQ pequena. Em uma DLQ grande, ela pode não vir no lote, e a atividade para ali.

A permissão não impede ReceiveAndDelete, Purge nem o consumo de mensagens ativas. Essa proteção depende do procedimento do E06, a validar no LAB.

## I5 (E07): criar e excluir um alerta da DLQ

| Campo | Descrição |
| --- | --- |
| Objetivo educacional | Criar um alerta, vê-lo disparar e avaliar o ruído |
| Serviço afetado | Azure Monitor |
| Configuração | Metric alert em `DeadletteredMessages`, sem action group |
| Permissão mínima | `Microsoft.Insights/metricAlerts/write` e `delete` |
| Escopo | Resource group do LAB, porque o alerta é um recurso novo |
| Impacto no Terraform | Invisível no plan. **O Cleanup para** se o alerta ainda existir |
| Restauração | Excluir a regra e obter uma listagem vazia de `e07-` |
| Alternativa | `az_lab monitor metrics alert create`, se o Portal recusar; sem permissão, o mesmo alerta em Terraform local, na atividade 3 do E07 |

## I6 (E06, opcional): interromper a entrega do Event Grid

| Campo | Descrição |
| --- | --- |
| Objetivo educacional | Distinguir falha de entrega de falha de processamento |
| Serviço afetado | Fila `shipments` e, por consequência, a subscription do Event Grid |
| Configuração | Status `Active` → `Send Disabled` → `Active` |
| Permissão mínima | A mesma de I3. O cenário original exigiria remover e recriar um role assignment |
| Escopo | Resource group do LAB; usar só na fila `shipments` |
| Impacto no Terraform | Um update que volta o status para `Active` |
| Restauração | Voltar a `Active` em até 10 minutos e esperar uma nova tentativa, que pode levar 5 minutos ou mais |
| Alternativa | Análise no opcional do E06 |

## Avaliadas e não recomendadas

| Exercício | Intervenção | Motivo | Alternativa |
| --- | --- | --- | --- |
| E02 | Editar a policy do APIM | Quem edita a policy pode desligar a autenticação e chamar as Functions com a identidade do APIM | Diff local e teste da policy |
| E02 | Criar a app role e a identidade da parceira | Exige administrar aplicações no Entra ID, fora do LAB | Desenho completo no E02 |
| E05 | Mudar a indexação do container | Economia irrelevante neste volume | Comparação de RUs no E08 |
| E05 | Abrir o Data Explorer | Exige liberar a rede do Cosmos DB e uma role de dados | API, logs e simulação local |
| E08 | Excluir recursos pelo Portal | Quebra o state e contorna a aprovação do Cleanup | Análise do Cleanup |
