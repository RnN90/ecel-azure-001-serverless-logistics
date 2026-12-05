locals {
  location            = "eastus2"
  resource_group_name = "rg-ecel-azure001-lab"
  suffix              = substr(sha256(lower(var.subscription_id)), 0, 10)
  prefix              = "ecelaz001-${local.suffix}"
  backend_audience    = "api://${var.backend_client_id}"
  tags = {
    program             = "ECEL"
    lab_id              = "azure-001"
    managed_by          = "terraform"
    lifecycle           = "ephemeral"
    cost_center         = "ecel"
    data_classification = "synthetic"
  }
}

resource "terraform_data" "readiness" {
  input = {
    platform = var.platform_acceptance_sha256
    capacity = var.capacity_acceptance_sha256
  }

  lifecycle {
    precondition {
      condition = alltrue([
        for hash in [var.platform_acceptance_sha256, var.capacity_acceptance_sha256] :
        can(regex("^[0-9a-f]{64}$", hash))
      ])
      error_message = "O workload exige evidências aceitas de plataforma e capacidade antes de criar recursos."
    }
  }
}

module "transport" {
  source = "../../modules/event-transport"

  name_prefix              = local.prefix
  location                 = local.location
  resource_group_name      = local.resource_group_name
  dead_letter_account_name = "staz001dl${local.suffix}"
  tags                     = local.tags

  depends_on = [terraform_data.readiness]
}

module "shipments" {
  source = "../../modules/shipment-store"

  account_name        = "${local.prefix}-db"
  location            = local.location
  resource_group_name = local.resource_group_name
  subnet_id           = var.workload_subnet_id
  tags                = local.tags

  depends_on = [terraform_data.readiness]
}

resource "azurerm_log_analytics_workspace" "lab" {
  name                         = "${local.prefix}-logs"
  location                     = local.location
  resource_group_name          = local.resource_group_name
  sku                          = "PerGB2018"
  retention_in_days            = 30
  daily_quota_gb               = 0.5
  local_authentication_enabled = false
  tags                         = local.tags

  depends_on = [terraform_data.readiness]
}

resource "azurerm_application_insights" "lab" {
  name                         = "${local.prefix}-monitor"
  location                     = local.location
  resource_group_name          = local.resource_group_name
  workspace_id                 = azurerm_log_analytics_workspace.lab.id
  application_type             = "web"
  local_authentication_enabled = false
  daily_data_cap_in_gb         = 1
  tags                         = local.tags
}

module "ingestion" {
  source = "../../modules/flex-app"

  name                                   = "${local.prefix}-in"
  resource_group_name                    = local.resource_group_name
  location                               = local.location
  storage_name                           = "staz001in${local.suffix}"
  subnet_id                              = var.workload_subnet_id
  application_insights_connection_string = azurerm_application_insights.lab.connection_string
  max_instances                          = var.max_instances_per_app
  tags                                   = local.tags
  app_settings = {
    EVENT_GRID_ENDPOINT = module.transport.topic_endpoint
  }
  apim_auth = {
    tenant_id      = var.tenant_id
    app_client_id  = var.backend_client_id
    audience       = local.backend_audience
    apim_principal = azurerm_api_management.gateway.identity[0].principal_id
  }
}

module "consumer" {
  source = "../../modules/flex-app"
  # O AzAPI não serializa a VNet integration por subnet como o AzureRM (locks.ByID): os dois sites
  # compartilham a subnet do workload e são criados em sequência.
  depends_on = [module.ingestion]

  name                                   = "${local.prefix}-out"
  resource_group_name                    = local.resource_group_name
  location                               = local.location
  storage_name                           = "staz001out${local.suffix}"
  subnet_id                              = var.workload_subnet_id
  application_insights_connection_string = azurerm_application_insights.lab.connection_string
  max_instances                          = var.max_instances_per_app
  tags                                   = local.tags
  app_settings = {
    SHIPMENT_QUEUE                       = module.transport.queue_name
    ShipmentBus__fullyQualifiedNamespace = module.transport.namespace_fqdn
    ShipmentBus__credential              = "managedidentity"
    COSMOS_ENDPOINT                      = module.shipments.endpoint
    COSMOS_DATABASE                      = module.shipments.database
    COSMOS_CONTAINER                     = module.shipments.container
  }
}

resource "azurerm_role_assignment" "publisher" {
  scope                = module.transport.topic_id
  role_definition_name = "EventGrid Data Sender"
  principal_id         = module.ingestion.principal_id
  principal_type       = "ServicePrincipal"
}

resource "azurerm_role_assignment" "receiver" {
  scope                = module.transport.queue_id
  role_definition_name = "Azure Service Bus Data Receiver"
  principal_id         = module.consumer.principal_id
  principal_type       = "ServicePrincipal"
}

resource "azurerm_role_assignment" "monitoring" {
  for_each = { ingestion = module.ingestion.principal_id, consumer = module.consumer.principal_id }

  scope                = azurerm_application_insights.lab.id
  role_definition_name = "Monitoring Metrics Publisher"
  principal_id         = each.value
  principal_type       = "ServicePrincipal"
}

resource "azurerm_cosmosdb_sql_role_assignment" "metadata" {
  resource_group_name = local.resource_group_name
  account_name        = module.shipments.account_name
  scope               = module.shipments.account_id
  principal_id        = module.consumer.principal_id
  role_definition_id  = module.shipments.metadata_role_id
}

resource "azurerm_cosmosdb_sql_role_assignment" "projection" {
  resource_group_name = local.resource_group_name
  account_name        = module.shipments.account_name
  scope               = module.shipments.data_scope
  principal_id        = module.consumer.principal_id
  role_definition_id  = module.shipments.consumer_role_id
}
