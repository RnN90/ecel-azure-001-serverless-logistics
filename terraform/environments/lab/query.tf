# Consulta de remessas: Function dedicada, somente leitura, atrás do APIM e do Easy Auth existentes.
module "query" {
  source = "git::https://github.com/RnN90/ecel-modules.git//modules/azure/function-app-flex?ref=0b0aebb9c283b6ab96e11555a110efe64e91b83f"
  # Mesma serialização da consumer: os sites compartilham a subnet do workload e são criados em sequência.
  depends_on = [module.consumer]

  name                                   = "${local.prefix}-query"
  resource_group_name                    = local.resource_group_name
  location                               = local.location
  storage_name                           = "staz001qry${local.suffix}"
  subnet_id                              = var.workload_subnet_id
  application_insights_connection_string = module.monitoring.connection_string
  max_instances                          = var.max_instances_per_app
  tags                                   = local.tags
  app_settings = {
    COSMOS_ENDPOINT  = module.shipments.endpoint
    COSMOS_DATABASE  = module.shipments.database
    COSMOS_CONTAINER = module.shipments.container
  }
  apim_auth = {
    tenant_id      = var.tenant_id
    app_client_id  = var.backend_client_id
    audience       = local.backend_audience
    apim_principal = module.api.principal_id
  }
}

# Point read e a query da listagem, sem escrita. Queries pelo SDK exigem executeQuery e readChangeFeed juntos
# (learn.microsoft.com/azure/cosmos-db/nosql/reference-data-plane-security); o código não lê o change feed. A metadata vem da role já existente da conta.
resource "azurerm_cosmosdb_sql_role_definition" "reader" {
  name                = "${local.prefix}-db-shipment-reader"
  resource_group_name = local.resource_group_name
  account_name        = module.shipments.account_name
  type                = "CustomRole"
  assignable_scopes   = [module.shipments.account_id]

  permissions {
    data_actions = [
      "Microsoft.DocumentDB/databaseAccounts/sqlDatabases/containers/executeQuery",
      "Microsoft.DocumentDB/databaseAccounts/sqlDatabases/containers/items/read",
      "Microsoft.DocumentDB/databaseAccounts/sqlDatabases/containers/readChangeFeed",
    ]
  }
}

resource "azurerm_cosmosdb_sql_role_assignment" "query" {
  for_each = {
    metadata = { scope = module.shipments.account_id, role = module.shipments.metadata_role_id }
    reader   = { scope = module.shipments.data_scope, role = azurerm_cosmosdb_sql_role_definition.reader.id }
  }

  resource_group_name = local.resource_group_name
  account_name        = module.shipments.account_name
  scope               = each.value.scope
  principal_id        = module.query.principal_id
  role_definition_id  = each.value.role
}

# Depois de toda a API do módulo (policy e operação de envio) e, no destroy, antes dela: o APIM recusa com 412
# mutações concorrentes na mesma API.
resource "azurerm_api_management_api_operation" "query" {
  operation_id        = local.query_operation
  api_name            = "logistics"
  api_management_name = module.api.name
  resource_group_name = local.resource_group_name
  display_name        = "Get shipment"
  method              = "GET"
  url_template        = "/shipments/{shipment_id}"

  template_parameter {
    name     = "shipment_id"
    type     = "string"
    required = true
  }

  depends_on = [module.api]
}

# Em sequência pelo mesmo motivo: uma mutação por vez na API.
resource "azurerm_api_management_api_operation" "history" {
  operation_id        = local.history_operation
  api_name            = "logistics"
  api_management_name = module.api.name
  resource_group_name = local.resource_group_name
  display_name        = "Get shipment events"
  method              = "GET"
  url_template        = "/shipments/{shipment_id}/events"

  template_parameter {
    name     = "shipment_id"
    type     = "string"
    required = true
  }

  depends_on = [azurerm_api_management_api_operation.query]
}

resource "azurerm_api_management_api_operation" "list" {
  operation_id        = local.list_operation
  api_name            = "logistics"
  api_management_name = module.api.name
  resource_group_name = local.resource_group_name
  display_name        = "List shipments"
  method              = "GET"
  url_template        = "/shipments"

  depends_on = [azurerm_api_management_api_operation.history]
}
