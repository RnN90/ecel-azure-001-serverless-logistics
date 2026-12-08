# E01 — Architecture Discovery & IaC

**Tempo:** 20 min · **Atividades:** Observação, Configuração, Trade-offs

## Objetivo de aprendizagem

Reconstruir uma arquitetura a partir do ambiente real e distinguir o que o Terraform controla, o que ele ignora e o que existe fora dele.

## Contexto

Você assumiu a plataforma de logística hoje. A pessoa anterior saiu, e a diretoria quer saber se o ambiente pode ser recriado a partir do código. Antes de responder, você precisa entender o que está no ar.

## Desafio

O Terraform informa **61** recursos. O Azure Portal mostra bem menos. Explique a diferença e responda: se alguém mudar algo pelo Portal, o próximo Deploy percebe?

## Atividades

### 1. Observação: mapa do ambiente (7 min)

1. No Portal, abra `rg-ecel-azure001-lab` e veja a lista de recursos e o **Resource visualizer**.
2. Desenhe o caminho de um evento, do navegador ao banco, com o nome real de cada recurso.
3. Anote quantos recursos têm a tag `lab_id = azure-001` e se há algum sem ela.

### 2. Observação: do Portal ao código (5 min)

Em `terraform/environments/lab`, descubra:

1. qual módulo cria o Service Bus e como a versão dele está fixada;
2. por que o nome do APIM muda a cada ciclo;
3. por que o resource group não é destruído no Cleanup.

### 3. Configuração: prever o impacto de uma mudança (5 min)

Na sua cópia local, acrescente `exercise = "e01"` ao mapa `local.tags` de `main.tf`. **Antes** de executar, escreva quantos recursos você espera ver com a tag nova. Depois confira:

```sh
terraform test -no-color -verbose -filter=tests/consumer_access.tftest.hcl > /tmp/e01.txt
grep '^Plan:' /tmp/e01.txt
awk '/will be created/ {r=$2} /exercise/ {print r}' /tmp/e01.txt | sort -u
```

> **Isto não é um plan do LAB.** `terraform test` usa providers simulados e parte de um state vazio: por isso tudo aparece como `to add`. Ele prova que o código é válido e mostra o alcance da mudança, mas não lê o Azure e **não detecta drift**. Só um plan com o state e as APIs reais compara código e ambiente.

### 4. Trade-offs: mudança pelo Portal (3 min)

Alguém edita pelo Portal, em dois momentos: (a) uma tag do Service Bus; (b) uma app setting da Function de ingestão. Para cada caso, o próximo plan mostra a diferença? Defenda a resposta com uma linha do código.

## Intervenção: drift real

Está **aprovada conceitualmente e ainda sem permissão**. Comprova o caso (a) da atividade 4.

1. No Service Bus, em **Tags**, acrescente `exercise = e01`. A Microsoft informa que a permissão mínima de tags não funciona para recursos no Portal. Se ele recusar, use o terminal, depois de `entrar`:

   ```sh
   BUS=$(az_lab resource list -g rg-ecel-azure001-lab --resource-type Microsoft.ServiceBus/namespaces --query '[0].id' -o tsv)
   az_lab tag update --resource-id "$BUS" --operation Merge --tags exercise=e01 -o none
   ```

2. Preveja o resumo do plan. O responsável executa o Deploy até o plan, mostra o resumo e **recusa** a aprovação.
3. Restaure: remova a tag no Portal ou repita o comando com `--operation Delete`. Confira em **Tags**.

Detalhes em [intervenções](interventions.md#i1-e01-mudar-uma-tag-e-ver-o-drift).

## Dicas

<details><summary>Dica 1</summary>

Nem todo recurso do Terraform é um recurso com tela própria no Portal. Pense em filas, roles e políticas.

</details>
<details><summary>Dica 2</summary>

Procure `terraform_data`, `role_assignment` e `azapi_update_resource`. O que eles viram no Azure?

</details>
<details><summary>Dica 3</summary>

Para a atividade 4, abra o módulo `function-app-flex` em `.terraform/modules/ingestion` e procure `ignore_changes`.

</details>

## Evidências

- Diagrama do fluxo com os nomes reais.
- Tabela com a explicação da diferença entre 61 e o número visto no Portal.
- Previsão e resultado da atividade 3.
- Resposta da atividade 4, com a linha de código.

## Critérios para o Assessment futuro

- O fluxo inclui as três Functions, o Event Grid, o Service Bus e o Cosmos DB, na ordem correta.
- A diferença é explicada por categoria, não só por "recursos ocultos".
- A resposta distingue drift detectado de drift ignorado.

## Dependências e permissões

LAB provisionado e preparação do Terraform concluída. `Reader` no resource group; a leitura pelo Portal está prevista na role e será conferida na validação. As atividades locais não usam credenciais.

## Impacto e restauração

Nenhum impacto no Azure. Para desfazer a mudança local: `git restore main.tf`.

## Equivalência na AWS

| Azure | AWS-001 |
| --- | --- |
| Resource group | Sem equivalente direto: tags e Resource Groups Tagging API |
| State no Blob Storage com lease | State no S3 com lockfile |
| Resource visualizer | Inventário por tag e por serviço |

Na AWS não existe um contêiner que delimite o LAB. Como isso muda a forma de provar que nada sobrou depois do Cleanup? O E08 retoma a pergunta.

[Solução](solutions/e01.md)
