# Intervenções práticas no Azure Portal

Propostas para decisão. **Nenhuma está liberada e nenhuma permissão foi criada.** Os oito exercícios funcionam sem elas.

## Matriz

| ID | Exercício | Intervenção | Permissão mínima | Risco | Recomendação |
| --- | --- | --- | --- | --- | --- |
| I1 | E01 | Mudar uma tag e ver o drift | Escrita de tags no Service Bus | Baixo | Liberar |
| I2 | E03 | Ligar uma instância always ready | Escrita na Function consumidora | **Alto** | Adiar; fazer como demonstração se necessário |
| I3 | E04 | Pausar e retomar o consumo da fila | Escrita na fila `shipments` | Médio | Liberar primeiro |
| I4 | E06 | Inspecionar e encerrar uma mensagem da DLQ | Recebimento de dados na fila | Médio | Liberar |
| I5 | E07 | Criar um alerta da DLQ | Escrita de alertas no resource group | Baixo | Liberar |
| I6 | E06, opcional | Interromper a entrega do Event Grid | A mesma de I3 | Médio | Depois de validar I3 |
| — | E02, E05, E08 | Nenhuma | — | — | Ver o final da página |

Os recursos são recriados a cada ciclo. Uma concessão no escopo de um recurso precisaria ser refeita a cada Deploy; uma permanente teria de ficar no resource group, com alcance maior. Essa escolha faz parte da decisão.

As permissões vêm da documentação e da leitura do código. O Portal pode exigir leituras adicionais, a conferir com a identidade do participante.

**Para ver o drift:** o participante não acessa o state. O responsável executa o Deploy até o plan, compartilha o resumo e **recusa** a aprovação.

## I1 (E01): mudar uma tag e ver o drift

| Campo | Descrição |
| --- | --- |
| Objetivo educacional | Ver uma mudança manual aparecer no plan |
| Serviço afetado | Service Bus namespace |
| Configuração | Acrescentar a tag `exercise = e01` |
| Permissão mínima | `Microsoft.Resources/tags/write`, presente em `Tag Contributor` |
| Escopo | Namespace do LAB |
| Impacto no Terraform | Um update que remove a tag |
| Restauração | Remover a tag no Portal |
| Alternativa | Atividades 3 e 4 do E01, no código |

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
| Permissão mínima | `Microsoft.ServiceBus/namespaces/queues/write`, em role customizada |
| Escopo | Fila `shipments` |
| Impacto no Terraform | Um update que volta o status para `Active` |
| Restauração | Voltar a `Active` e confirmar a fila vazia. Mensagens paradas por mais de 24 h vão para a DLQ |
| Alternativa | Atividade 4 do E04 e o atraso medido no E03 |

A mesma permissão altera outras propriedades da fila, como TTL e número de entregas. A pausa afeta todos os participantes do ambiente: combine o horário.

## I4 (E06): inspecionar e encerrar uma mensagem da DLQ

| Campo | Descrição |
| --- | --- |
| Objetivo educacional | Ler o motivo da falha e concluir a recuperação |
| Serviço afetado | DLQ da fila `shipments` |
| Configuração | Nenhuma: operação de dados. Peek e remoção de uma mensagem já recuperada |
| Permissão mínima | `Azure Service Bus Data Receiver`. A role de envio é desnecessária: o reenvio usa a API |
| Escopo | Fila `shipments` |
| Impacto no Terraform | Nenhum |
| Restauração | A remoção é definitiva. O evento continua em `local/exercises/` e pode ser reenviado pela API |
| Alternativa | Triagem por logs e histórico, no E06 |

A role também permite consumir mensagens ativas e de colegas. Use Peek primeiro e remova só a sua.

## I5 (E07): criar um alerta da DLQ

| Campo | Descrição |
| --- | --- |
| Objetivo educacional | Criar um alerta, vê-lo disparar e avaliar o ruído |
| Serviço afetado | Azure Monitor |
| Configuração | Metric alert em `DeadletteredMessages`, sem action group |
| Permissão mínima | `Microsoft.Insights/metricAlerts/write` e `delete`; o Portal pode exigir também `Microsoft.Resources/deployments/*` |
| Escopo | Resource group do LAB, porque o alerta é um recurso novo |
| Impacto no Terraform | Invisível no plan. **O Cleanup para** se o alerta ainda existir |
| Restauração | Excluir a regra e conferir a lista de alertas |
| Alternativa | O mesmo alerta em Terraform local, na atividade 3 do E07 |

## I6 (E06, opcional): interromper a entrega do Event Grid

| Campo | Descrição |
| --- | --- |
| Objetivo educacional | Distinguir falha de entrega de falha de processamento |
| Serviço afetado | Fila `shipments` e, por consequência, a subscription do Event Grid |
| Configuração | Status `Active` → `Send Disabled` → `Active` |
| Permissão mínima | A mesma de I3. O cenário original exigiria remover e recriar um role assignment |
| Escopo | Fila `shipments` |
| Impacto no Terraform | Um update que volta o status para `Active` |
| Restauração | Voltar a `Active` e esperar uma nova tentativa, que pode levar 5 minutos ou mais |
| Alternativa | Análise no opcional do E06 |

## Avaliadas e não recomendadas

| Exercício | Intervenção | Motivo | Alternativa |
| --- | --- | --- | --- |
| E02 | Editar a policy do APIM | Quem edita a policy pode desligar a autenticação e chamar as Functions com a identidade do APIM | Diff local e teste da policy |
| E02 | Criar a app role e a identidade da parceira | Exige administrar aplicações no Entra ID, fora do LAB | Desenho completo no E02 |
| E05 | Mudar a indexação do container | Economia irrelevante neste volume | Comparação de RUs no E08 |
| E05 | Abrir o Data Explorer | Exige liberar a rede do Cosmos DB e uma role de dados | API, logs e simulação local |
| E08 | Excluir recursos pelo Portal | Quebra o state e contorna a aprovação do Cleanup | Análise do Cleanup |
