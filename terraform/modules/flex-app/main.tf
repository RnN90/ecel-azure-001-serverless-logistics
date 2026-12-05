variable "name" { type = string }
variable "resource_group_name" { type = string }
variable "location" { type = string }
variable "storage_name" { type = string }
variable "subnet_id" { type = string }
variable "application_insights_connection_string" {
  type      = string
  sensitive = true
}
variable "app_settings" {
  type = map(string)
  # O host storage é do módulo: só identidade gerenciada, nunca a connection string AzureWebJobsStorage.
  validation {
    condition = alltrue([
      for key, value in var.app_settings :
      !startswith(lower(key), "azurewebjobsstorage") && !strcontains(lower(value), "accountkey=")
    ])
    error_message = "AzureWebJobsStorage* e connection strings com AccountKey são proibidos em app_settings."
  }
}
variable "max_instances" { type = number }
variable "tags" { type = map(string) }
variable "apim_auth" {
  type = object({
    tenant_id      = string
    app_client_id  = string
    audience       = string
    apim_principal = string
  })
  default = null
}
# IP de egress do runner (sem prefixo) que pode chegar ao SCM. Com ele, o endpoint principal fica sem nenhuma
# regra Allow (default Deny) e o SCM aceita só esse /32, com regras independentes do endpoint principal.
variable "scm_allowed_ip" {
  type    = string
  default = null
  validation {
    condition     = var.scm_allowed_ip == null || can(cidrhost("${var.scm_allowed_ip}/32", 0))
    error_message = "Informe um IPv4 sem prefixo."
  }
}

resource "azurerm_user_assigned_identity" "storage" {
  name                = "${var.name}-storage"
  resource_group_name = var.resource_group_name
  location            = var.location
  tags                = var.tags
}

resource "azurerm_storage_account" "runtime" {
  name                             = var.storage_name
  resource_group_name              = var.resource_group_name
  location                         = var.location
  account_kind                     = "StorageV2"
  account_tier                     = "Standard"
  account_replication_type         = "LRS"
  min_tls_version                  = "TLS1_2"
  https_traffic_only_enabled       = true
  shared_access_key_enabled        = false
  default_to_oauth_authentication  = true
  allow_nested_items_to_be_public  = false
  cross_tenant_replication_enabled = false
  is_hns_enabled                   = false
  local_user_enabled               = false
  tags                             = var.tags

  # Exceção AVD-AZU-0010 (ADR-003, AZ-CD-06), aprovada em 03/12/2026 e revisada até 28/12/2026: sem bypass de
  # serviços Microsoft confiáveis. A Function alcança o storage pela VNet integration com service endpoint;
  # Shared Key desabilitada e acesso só por Managed Identity. Validar no primeiro Deploy.
  #trivy:ignore:AVD-AZU-0010:exp:2026-12-28
  network_rules {
    default_action             = "Deny"
    bypass                     = ["None"]
    virtual_network_subnet_ids = [var.subnet_id]
  }
}

resource "azurerm_storage_container" "packages" {
  name                  = "function-packages"
  storage_account_id    = azurerm_storage_account.runtime.id
  container_access_type = "private"
}

resource "azurerm_role_assignment" "storage" {
  scope                = azurerm_storage_account.runtime.id
  role_definition_name = "Storage Blob Data Owner"
  principal_id         = azurerm_user_assigned_identity.storage.principal_id
  principal_type       = "ServicePrincipal"
}

resource "azurerm_service_plan" "flex" {
  name                = "${var.name}-plan"
  resource_group_name = var.resource_group_name
  location            = var.location
  os_type             = "Linux"
  sku_name            = "FC1"
  tags                = var.tags
}

locals {
  public_network = var.apim_auth != null || var.scm_allowed_ip != null
  # Host storage só por identidade gerenciada. O AzureRM 5.14.0 grava AzureWebJobsStorage com AccountKey vazio
  # (issues #29693, #29149 e #33211 do provider), e o host prefere essa string às settings __*; por isso o
  # site é gerenciado pelo AzAPI, que envia exatamente estas settings.
  app_settings = merge(var.app_settings, {
    "AzureWebJobsStorage__accountName"          = azurerm_storage_account.runtime.name
    "AzureWebJobsStorage__credential"           = "managedidentity"
    "AzureWebJobsStorage__clientId"             = azurerm_user_assigned_identity.storage.client_id
    "APPLICATIONINSIGHTS_CONNECTION_STRING"     = var.application_insights_connection_string
    "APPLICATIONINSIGHTS_AUTHENTICATION_STRING" = "Authorization=AAD"
  })
  # Com o IP do runner: endpoint principal sem regra Allow (default Deny) e SCM só com o /32 do runner.
  scm_restrictions = [for ip in(var.scm_allowed_ip == null ? [] : [var.scm_allowed_ip]) : {
    ipSecurityRestrictionsDefaultAction    = "Deny"
    scmIpSecurityRestrictionsDefaultAction = "Deny"
    scmIpSecurityRestrictions = [{
      name      = "ci-runner-egress"
      action    = "Allow"
      priority  = 100
      ipAddress = "${ip}/32"
    }]
  }]
  site_config = merge({
    minTlsVersion                    = "1.2"
    scmMinTlsVersion                 = "1.2"
    ftpsState                        = "Disabled"
    remoteDebuggingEnabled           = false
    scmIpSecurityRestrictionsUseMain = false
    appSettings                      = [for name in sort(keys(local.app_settings)) : { name = name, value = local.app_settings[name] }]
  }, local.scm_restrictions...)
}

# API version fixada; o AzAPI valida o body contra o schema embutido desta versão.
resource "azapi_resource" "app" {
  type      = "Microsoft.Web/sites@2024-11-01"
  name      = var.name
  parent_id = join("/", slice(split("/", azurerm_service_plan.flex.id), 0, 5))
  location  = var.location
  tags      = var.tags

  identity {
    type         = "SystemAssigned, UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.storage.id]
  }

  body = {
    kind = "functionapp,linux"
    properties = {
      # O GET de Microsoft.Web/sites devolve o segmento serverfarms em minúsculas.
      serverFarmId           = replace(azurerm_service_plan.flex.id, "Microsoft.Web/serverFarms/", "Microsoft.Web/serverfarms/")
      httpsOnly              = true
      clientCertEnabled      = false
      publicNetworkAccess    = local.public_network ? "Enabled" : "Disabled"
      virtualNetworkSubnetId = var.subnet_id
      functionAppConfig = {
        deployment = {
          storage = {
            type  = "blobContainer"
            value = "${azurerm_storage_account.runtime.primary_blob_endpoint}${azurerm_storage_container.packages.name}"
            authentication = {
              type                           = "UserAssignedIdentity"
              userAssignedIdentityResourceId = azurerm_user_assigned_identity.storage.id
            }
          }
        }
        runtime = { name = "python", version = "3.13" }
        scaleAndConcurrency = {
          maximumInstanceCount = var.max_instances
          instanceMemoryMB     = 2048
        }
      }
      siteConfig = local.site_config
    }
  }

  # O GET de Microsoft.Web/sites devolve siteConfig com os campos em null (os valores vivem em config/web e
  # config/appsettings), e o AzAPI 2.14.0 só ignora propriedades ausentes, não nulas: sem a exceção abaixo, todo
  # plan mostra siteConfig como update (deploys 47394911674 e 47399165459). siteConfig é enviado na criação e
  # ignorado depois; o access-check confere a configuração efetiva a cada deploy e falha fechado se divergir,
  # o que exige novo ciclo do LAB. Única exceção de ignore_changes do repositório (tests/test_terraform_hygiene.py).
  ignore_missing_property = true
  response_export_values  = ["properties.defaultHostName"]
  depends_on              = [azurerm_role_assignment.storage]

  lifecycle {
    ignore_changes = [body.properties.siteConfig]
  }
}

# Publicação só por identidade (OneDeploy com token Entra): autenticação básica SCM e FTP desabilitada.
# Sub-recursos de configuração sem DELETE no ARM: o destroy do site os remove.
resource "azapi_update_resource" "basic_auth" {
  for_each    = toset(["scm", "ftp"])
  type        = "Microsoft.Web/sites/basicPublishingCredentialsPolicies@2024-11-01"
  resource_id = "${azapi_resource.app.id}/basicPublishingCredentialsPolicies/${each.key}"
  body        = { properties = { allow = false } }
}

resource "azapi_update_resource" "auth" {
  count       = var.apim_auth == null ? 0 : 1
  type        = "Microsoft.Web/sites/config@2024-11-01"
  resource_id = "${azapi_resource.app.id}/config/authsettingsV2"
  body = {
    properties = {
      platform         = { enabled = true }
      globalValidation = { requireAuthentication = true, unauthenticatedClientAction = "Return401" }
      httpSettings     = { requireHttps = true }
      login            = { tokenStore = { enabled = false } }
      identityProviders = {
        azureActiveDirectory = {
          enabled = true
          registration = {
            clientId     = var.apim_auth.app_client_id
            openIdIssuer = "https://login.microsoftonline.com/${var.apim_auth.tenant_id}/v2.0/"
          }
          validation = {
            allowedAudiences           = [var.apim_auth.audience]
            defaultAuthorizationPolicy = { allowedPrincipals = { identities = [var.apim_auth.apim_principal] } }
          }
        }
      }
    }
  }
}

output "name" { value = azapi_resource.app.name }
output "hostname" { value = azapi_resource.app.output.properties.defaultHostName }
output "principal_id" { value = azapi_resource.app.identity[0].principal_id }

# Valores esperados do host storage por identidade, conferidos pelo access-check (não são segredos).
output "host_storage" {
  value = {
    account_name = azurerm_storage_account.runtime.name
    client_id    = azurerm_user_assigned_identity.storage.client_id
  }
}
