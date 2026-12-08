# Frontend do LAB na Static Web Apps Free. O Deploy publica os arquivos depois do Apply, com o cliente oficial.
# AzAPI porque o azurerm_static_web_app lê o deployment token e o grava no state. Aqui só o job de Apply o lê, em memória.
resource "azapi_resource" "web" {
  type      = "Microsoft.Web/staticSites@2024-11-01"
  name      = "${local.prefix}-web"
  parent_id = "/subscriptions/${var.subscription_id}/resourceGroups/${local.resource_group_name}"
  location  = local.location
  tags      = local.tags

  body = {
    sku = {
      name = "Free"
      tier = "Free"
    }
    properties = {
      allowConfigFileUpdates   = true
      stagingEnvironmentPolicy = "Disabled"
    }
  }
  response_export_values = ["properties.defaultHostname"]

  depends_on = [terraform_data.readiness]
}

locals {
  web_origin = "https://${azapi_resource.web.output.properties.defaultHostname}"
}

output "web" {
  description = "Frontend do LAB: recurso, URL e config.json público, sem segredo."
  value = {
    id  = azapi_resource.web.id
    url = local.web_origin
    config = {
      lab_id   = "azure-001"
      provider = "azure"
      api_url  = "${module.api.gateway_url}/logistics"
      auth = {
        tenant_id = var.tenant_id
        client_id = var.web_client_id
        scope     = "api://${var.ingress_client_id}/user_impersonation"
      }
    }
  }
}
