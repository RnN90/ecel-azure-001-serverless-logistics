# ADR-001 do LAB — núcleo logístico Azure e escrita transacional

**Status:** implementado localmente e homologado como LOCAL_RELEASE_READY em 02/12/2026, por direcionamento do owner nas missões ECEL-AZURE-001. Deployment, identidade, uso do backend real e publicação dependem das respectivas aprovações.

## Contexto

O AWS-001 fixou o contrato v1 e o comportamento sob repetição, reordenação e falha parcial. O AZURE-001 reproduz esse comportamento na Azure, sem alterar o contrato nem a especificação funcional, para comparar decisões equivalentes nas duas clouds.

## Decisão

`Cliente Entra → APIM Consumption → Function Flex de ingestão → Event Grid custom topic → Service Bus Standard queue → Function Flex consumidora → Cosmos DB NoSQL Serverless`, em East US 2.

- **Ingresso autenticado:** APIM valida o token Entra e a app role `Shipment.Submit` e chama o backend por Managed Identity com audience fixo. O Easy Auth da Function aceita somente o principal da APIM; HTTP sem proteção da plataforma não é aceitável.
- **Confirmação de entrada:** o 202 significa recebimento pelo Event Grid. Uma falha ou resposta ambígua gera 503, e o cliente repete o mesmo `event_id`.
- **Entrega e processamento separados:** falhas de entrega do Event Grid vão para dead-letter Blob privado. Falhas de processamento seguem para a `$DeadLetterQueue` do Service Bus após `MaxDeliveryCount`.
- **Escritora única:** a consumidora cria recibo e projeção num transactional batch, na partição da remessa, com ETag. Sem upsert do recibo. Somente um recibo de hash idêntico permite ack.
- **Sem chaves:** local auth desabilitada em todos os serviços que a suportam. Managed Identities com RBAC de Data Plane no menor escopo.
- **Contrato compartilhado:** `src/contract.py`, fixtures e casos de contrato são cópias verificadas do AWS-001 `d7764d4`. Os adaptadores HTTP, CloudEvents, Service Bus e Cosmos são específicos da Azure.

## Alternativas consideradas

- **Service Bus Basic:** mais barato, mas depende de comprovar a mesma integração Entra, DLQ e replay. Fica para reavaliação no gate de capacidade.
- **Duplicate detection e sessions do Service Bus:** encobririam o exercício de idempotência e ordenação previsto no contrato.
- **Escrita no Cosmos DB pela ingestão:** exigiria resolver a falha entre duas escritas independentes. Foi rejeitada pelo mesmo motivo do AWS-001.
- **Remote build no deploy:** foi substituído por pacote com wheels verificadas por hash, para não resolver dependências no momento do deploy.

## Consequências

- Não há `partial batch failure`. Cada mensagem é processada isoladamente, e um gap pode exigir replay manual depois das mensagens anteriores.
- Um transactional batch não se estende a partições diferentes, o que é suficiente porque recibo e projeção compartilham a partição da remessa.
- O APIM Consumption excluído pode permanecer em soft delete fora do resource group do LAB. Purga e verificação são humanas.
- O custo em repouso é dominado pelo preço-base do Service Bus Standard. Ver [FinOps](../ARCHITECTURE.md#finops-e-teardown).
