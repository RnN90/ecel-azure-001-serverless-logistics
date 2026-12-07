# Consulta: identidade só de leitura e operação GET. As ligações entre recursos, desconhecidas no plan, são conferidas
# em tests/test_query.py. Provider simulado: sem credenciais nem rede.
mock_provider "azurerm" {
  override_during = plan
}

mock_provider "azapi" {
  override_during = plan
  override_resource {
    target = azapi_resource.web
    values = { output = { properties = { defaultHostname = "web.example.azurestaticapps.net" } } }
  }
}

variables {
  subscription_id            = "00000000-0000-0000-0000-00000000000c"
  tenant_id                  = "00000000-0000-0000-0000-00000000000b"
  workload_subnet_id         = "/subscriptions/00000000-0000-0000-0000-00000000000c/resourceGroups/net/providers/Microsoft.Network/virtualNetworks/v/subnets/s"
  owner_email                = "owner@example.invalid"
  backend_client_id          = "00000000-0000-0000-0000-0000000000b1"
  ingress_client_id          = "00000000-0000-0000-0000-0000000000a1"
  web_client_id              = "00000000-0000-0000-0000-0000000000e1"
  platform_acceptance_sha256 = "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
  capacity_acceptance_sha256 = "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd"
}

run "query_is_read_only" {
  command = plan

  assert {
    condition     = toset(one(azurerm_cosmosdb_sql_role_definition.reader.permissions).data_actions) == toset(["Microsoft.DocumentDB/databaseAccounts/sqlDatabases/containers/executeQuery", "Microsoft.DocumentDB/databaseAccounts/sqlDatabases/containers/items/read", "Microsoft.DocumentDB/databaseAccounts/sqlDatabases/containers/readChangeFeed"])
    error_message = "A role da consulta só tem as ações de leitura exigidas pelo point read e pela query do SDK."
  }

  assert {
    condition     = toset(keys(azurerm_cosmosdb_sql_role_assignment.query)) == toset(["metadata", "reader"])
    error_message = "A consulta recebe só metadata e leitura de itens."
  }

  assert {
    condition = (
      azurerm_api_management_api_operation.query.method == "GET" &&
      azurerm_api_management_api_operation.query.url_template == "/shipments/{shipment_id}" &&
      azurerm_api_management_api_operation.query.operation_id == "get-shipment"
    )
    error_message = "A consulta é a operação GET reconhecida pela policy."
  }

  assert {
    condition = [
      for operation in [azurerm_api_management_api_operation.history, azurerm_api_management_api_operation.list] :
      "${operation.operation_id} ${operation.method} ${operation.url_template}"
    ] == ["get-shipment-events GET /shipments/{shipment_id}/events", "list-shipments GET /shipments"]
    error_message = "Histórico e listagem são as operações GET reconhecidas pela policy."
  }
}
