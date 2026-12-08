# E02 — Identity & API Security

**Tempo:** 25 min · **Atividades:** Diagnóstico, Configuração, Trade-offs

## Objetivo de aprendizagem

Localizar em qual camada uma chamada é recusada, ler as permissões de cada identidade e desenhar um acesso mínimo.

## Contexto

Uma auditoria encontrou uma resposta **HTTP 200** da API para uma chamada sem token, vinda de um site desconhecido. O relatório diz "possível vazamento de dados". No mesmo dia, uma transportadora parceira pediu acesso para consultar remessas.

## Desafio

Confirme ou refute o vazamento, com evidência. Depois, dê à parceira só o que ela precisa: consultar **uma** remessa por vez, sem listar, ver o histórico ou enviar eventos.

## Atividades

### 1. Diagnóstico: quem recusou? (8 min)

Carregue as [funções de terminal](README.md#funções-de-terminal), sem entrar ainda, e pegue os hostnames das Functions no Portal:

```sh
anonimo() { curl -sS -o /dev/null -w 'HTTP %{http_code}, %{size_download} bytes\n' "$@"; }
```

Escreva a sua previsão **antes** de executar cada chamada:

| # | Chamada | Previsão | Resultado | Camada que respondeu |
| --- | --- | --- | --- | --- |
| A | `anonimo "$API/shipments"` | | | |
| B | `anonimo -H 'Authorization: Bearer invalido' "$API/shipments"` | | | |
| C | `anonimo https://<function -in>/api/shipments/events -X POST -d '{}'` | | | |
| D | `anonimo https://<function -out>/` | | | |
| E | `anonimo -H 'Origin: https://parceiro.example' "$API/shipments"` | | | |

O resultado E é o achado da auditoria. Houve vazamento?

### 2. Diagnóstico: autenticado não é o mesmo que válido (5 min)

Entre com a sua identidade e veja só os claims necessários, nunca o token:

```sh
entrar
printf %s "$token" | python3 -c '
import base64, json, sys
part = sys.stdin.read().split(".")[1]
claims = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
print({key: claims.get(key) for key in ("roles", "scp", "exp")})'
chamar "$API/shipments?limit=1"
chamar -H 'Content-Type: application/json' -d '{}' "$API/shipments/events"
```

Explique por que a última chamada não devolve 401. Qual camada respondeu agora?

### 3. Observação: identidades sem senha (5 min)

1. No Portal, em **Access control (IAM)** do Event Grid topic e da fila `shipments`, descubra quem pode enviar e quem pode receber.
2. Quem pode gravar no Cosmos DB? O IAM da conta não mostra a resposta. Encontre outro caminho.

### 4. Configuração: acesso da parceira (7 min)

> **Limite desta atividade.** Você entrega a mudança de código e o plano de acesso, sem aplicá-los. Criar a app role e a identidade da parceira exige administrar aplicações no Entra ID, e publicar a policy exige um Deploy. O participante não tem essas permissões, e nada no exercício depende delas.

Na sua cópia local, edite `policy.xml.tftpl` para aceitar a app role nova `Shipment.Track` **só** na consulta de uma remessa. Quem já tem `Shipment.Read` não pode perder acesso. Depois rode, na raiz do repositório:

```sh
python3 -m pytest -q tests/test_query.py
```

Um teste vai falhar. Ele encontrou um erro seu ou está cumprindo outro papel? O que mais falta, fora deste arquivo, para a parceira conseguir entrar?

## Intervenção no Portal

Nenhuma recomendada: quem edita a policy do APIM pode desligar a autenticação. Veja as [intervenções avaliadas](interventions.md#avaliadas-e-não-recomendadas).

## Dicas

<details><summary>Dica 1</summary>

Um código HTTP sozinho não prova vazamento. Compare o tamanho do corpo em A e em E.

</details>
<details><summary>Dica 2</summary>

Veja a ordem dos elementos em `policy.xml.tftpl`. O que roda antes da validação do token?

</details>
<details><summary>Dica 3</summary>

O Cosmos DB tem RBAC de dados próprio. Com a sua conta e a assinatura do LAB selecionada, use `az cosmosdb sql role assignment list` e `az cosmosdb sql role definition list`, com `--account-name` e `--resource-group`.

</details>
<details><summary>Dica 4</summary>

Separe a operação `query_operation` em um `<when>` próprio. `match="any"` aceita mais de um `<value>`.

</details>

## Evidências

- Tabela da atividade 1 preenchida, com a conclusão sobre o vazamento.
- Claims `roles` do seu token e os dois códigos da atividade 2.
- Tabela identidade → permissão → escopo para Event Grid, Service Bus e Cosmos DB.
- Diff da policy e a interpretação do teste que falhou.

## Critérios para o Assessment futuro

- O 200 é classificado com base no corpo e na ordem da policy.
- O diff libera só a consulta individual e preserva `Shipment.Read`.
- A resposta distingue autenticação, autorização e validação do contrato.

## Dependências e permissões

E01 recomendado. App roles `Shipment.Submit` e `Shipment.Read`, comprovadas na homologação. `Reader` para o IAM e para as roles do Cosmos DB, previsto na role e a conferir na validação.

## Impacto e restauração

Nenhuma remessa é criada: o `POST` com `{}` é recusado. No final:

```sh
git restore terraform/environments/lab/policy.xml.tftpl
sair
```

## Equivalência na AWS

| Azure | AWS-001 |
| --- | --- |
| Token do Entra ID validado no APIM | Assinatura SigV4 validada pelo IAM no API Gateway |
| App role no token | Policy da role entregue pelo Cognito Identity Pool |
| Managed Identity | Execution role da Lambda |
| Easy Auth restrito ao APIM | Lambda sem endpoint público e com resource policy |

No Azure, a permissão viaja dentro do token. Na AWS, ela é avaliada a cada chamada. Qual das duas revoga um acesso mais rápido?

[Solução](solutions/e02.md)
