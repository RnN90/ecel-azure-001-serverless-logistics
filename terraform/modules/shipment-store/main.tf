variable "account_name" { type = string }
variable "resource_group_name" { type = string }
variable "location" { type = string }
variable "subnet_id" { type = string }
variable "tags" { type = map(string) }

resource "azurerm_cosmosdb_account" "db" {
  name                                  = var.account_name
  resource_group_name                   = var.resource_group_name
  location                              = var.location
  offer_type                            = "Standard"
  kind                                  = "GlobalDocumentDB"
  local_authentication_enabled          = false
  access_key_metadata_writes_enabled    = false
  public_network_access_enabled         = true
  is_virtual_network_filter_enabled     = true
  network_acl_bypass_for_azure_services = false
  minimal_tls_version                   = "Tls12"
  tags                                  = var.tags

  virtual_network_rule {
    id                                   = var.subnet_id
    ignore_missing_vnet_service_endpoint = false
  }

  consistency_policy {
    consistency_level = "Session"
  }

  capabilities {
    name = "EnableServerless"
  }

  geo_location {
    location          = var.location
    failover_priority = 0
    zone_redundant    = false
  }
}

resource "azurerm_cosmosdb_sql_database" "shipments" {
  name                = "logistics"
  resource_group_name = var.resource_group_name
  account_name        = azurerm_cosmosdb_account.db.name
}

resource "azurerm_cosmosdb_sql_container" "shipments" {
  name                = "shipments"
  resource_group_name = var.resource_group_name
  account_name        = azurerm_cosmosdb_account.db.name
  database_name       = azurerm_cosmosdb_sql_database.shipments.name
  partition_key_paths = ["/shipment_id"]
}

resource "azurerm_cosmosdb_sql_role_definition" "consumer" {
  name                = "${var.account_name}-shipment-writer"
  resource_group_name = var.resource_group_name
  account_name        = azurerm_cosmosdb_account.db.name
  type                = "CustomRole"
  assignable_scopes   = [azurerm_cosmosdb_account.db.id]

  permissions {
    data_actions = [
      "Microsoft.DocumentDB/databaseAccounts/readMetadata",
      "Microsoft.DocumentDB/databaseAccounts/sqlDatabases/containers/items/read",
      "Microsoft.DocumentDB/databaseAccounts/sqlDatabases/containers/items/create",
      "Microsoft.DocumentDB/databaseAccounts/sqlDatabases/containers/items/replace",
    ]
  }
}

resource "azurerm_cosmosdb_sql_role_definition" "metadata" {
  name                = "${var.account_name}-metadata-reader"
  resource_group_name = var.resource_group_name
  account_name        = azurerm_cosmosdb_account.db.name
  type                = "CustomRole"
  assignable_scopes   = [azurerm_cosmosdb_account.db.id]

  permissions {
    data_actions = ["Microsoft.DocumentDB/databaseAccounts/readMetadata"]
  }
}

output "endpoint" { value = azurerm_cosmosdb_account.db.endpoint }
output "account_id" { value = azurerm_cosmosdb_account.db.id }
output "account_name" { value = azurerm_cosmosdb_account.db.name }
output "database" { value = azurerm_cosmosdb_sql_database.shipments.name }
output "container" { value = azurerm_cosmosdb_sql_container.shipments.name }
output "data_scope" {
  value = "${azurerm_cosmosdb_account.db.id}/dbs/${azurerm_cosmosdb_sql_database.shipments.name}/colls/${azurerm_cosmosdb_sql_container.shipments.name}"
}
output "consumer_role_id" { value = azurerm_cosmosdb_sql_role_definition.consumer.id }
output "metadata_role_id" { value = azurerm_cosmosdb_sql_role_definition.metadata.id }
