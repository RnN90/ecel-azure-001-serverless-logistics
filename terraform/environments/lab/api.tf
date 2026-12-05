# Identificador do ciclo de provisionamento: o terraform_data (built-in, sem provider) recebe um UUID no create,
# que o state preserva até o cleanup; o próximo ciclo cria outro. O APIM em soft delete do ciclo anterior
# (48 h, sem custo) não bloqueia o create, e não há purge nem permissão na subscription (ADR-003).
resource "terraform_data" "cycle" {}

resource "azurerm_api_management" "gateway" {
  name                = "${local.prefix}-api-${substr(replace(terraform_data.cycle.id, "-", ""), 0, 8)}"
  location            = local.location
  resource_group_name = local.resource_group_name
  publisher_name      = "ECEL"
  publisher_email     = var.owner_email
  sku_name            = "Consumption_0"
  tags                = local.tags

  identity {
    type = "SystemAssigned"
  }

  depends_on = [terraform_data.readiness]
}

resource "azurerm_api_management_api" "shipments" {
  name                  = "logistics"
  resource_group_name   = local.resource_group_name
  api_management_name   = azurerm_api_management.gateway.name
  revision              = "1"
  display_name          = "Enterprise Serverless Logistics"
  path                  = "logistics"
  protocols             = ["https"]
  subscription_required = false
  service_url           = "https://${module.ingestion.hostname}/api"
}

resource "azurerm_api_management_api_operation" "submit" {
  operation_id        = "submit-shipment-event"
  api_name            = azurerm_api_management_api.shipments.name
  api_management_name = azurerm_api_management.gateway.name
  resource_group_name = local.resource_group_name
  display_name        = "Submit shipment event"
  method              = "POST"
  url_template        = "/shipments/events"

  # O APIM recusa com 412 (PreconditionFailed) mutações concorrentes na mesma API: a policy e a operação
  # não podem ser criadas ou excluídas em paralelo. A operação só existe depois da policy de segurança
  # e é excluída antes dela (cleanup 47452158340).
  depends_on = [azurerm_api_management_api_policy.security]
}

resource "azurerm_api_management_api_policy" "security" {
  api_name            = azurerm_api_management_api.shipments.name
  api_management_name = azurerm_api_management.gateway.name
  resource_group_name = local.resource_group_name

  xml_content = templatefile("${path.module}/policy.xml.tftpl", {
    tenant_id        = var.tenant_id
    ingress_audience = "api://${var.ingress_client_id}"
    backend_audience = local.backend_audience
  })
}
