# Consumer do LAB: sem IP de runner (runners GitHub-hosted, publicação por OneDeploy via ARM), a Function fica sem
# acesso público, como na Hosted Proof homologada. O módulo continua aceitando um /32 explícito no SCM.
# Provider simulado: sem credenciais nem rede.
mock_provider "azurerm" {
  override_during = plan
}

mock_provider "azapi" {
  override_during = plan
}

variables {
  subscription_id            = "00000000-0000-0000-0000-00000000000c"
  tenant_id                  = "00000000-0000-0000-0000-00000000000b"
  workload_subnet_id         = "/subscriptions/00000000-0000-0000-0000-00000000000c/resourceGroups/net/providers/Microsoft.Network/virtualNetworks/v/subnets/s"
  owner_email                = "owner@example.invalid"
  backend_client_id          = "00000000-0000-0000-0000-0000000000b1"
  ingress_client_id          = "00000000-0000-0000-0000-0000000000a1"
  platform_acceptance_sha256 = "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
  capacity_acceptance_sha256 = "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd"
}

run "lab_plans_without_runner_ip" {
  command = plan
}

run "consumer_scm_only_runner" {
  command = plan
  module {
    source = "../../modules/flex-app"
  }

  variables {
    name                                   = "fn-consumer"
    storage_name                           = "staz001outtest"
    scm_allowed_ip                         = "203.0.113.10"
    resource_group_name                    = "rg-ecel-azure001-lab"
    location                               = "eastus2"
    subnet_id                              = "/subscriptions/00000000-0000-0000-0000-00000000000c/resourceGroups/net/providers/Microsoft.Network/virtualNetworks/v/subnets/s"
    application_insights_connection_string = "InstrumentationKey=00000000-0000-0000-0000-000000000000"
    app_settings                           = {}
    max_instances                          = 1
    tags                                   = {}
  }

  assert {
    condition = (
      azapi_resource.app.body.properties.publicNetworkAccess == "Enabled" &&
      azapi_resource.app.body.properties.siteConfig.ipSecurityRestrictionsDefaultAction == "Deny" &&
      !contains(keys(azapi_resource.app.body.properties.siteConfig), "ipSecurityRestrictions")
    )
    error_message = "O endpoint principal da consumer não pode ter regra Allow."
  }

  assert {
    condition = (
      azapi_resource.app.body.properties.siteConfig.scmIpSecurityRestrictionsDefaultAction == "Deny" &&
      azapi_resource.app.body.properties.siteConfig.scmIpSecurityRestrictionsUseMain == false &&
      length(azapi_resource.app.body.properties.siteConfig.scmIpSecurityRestrictions) == 1 &&
      azapi_resource.app.body.properties.siteConfig.scmIpSecurityRestrictions[0].action == "Allow" &&
      azapi_resource.app.body.properties.siteConfig.scmIpSecurityRestrictions[0].ipAddress == "203.0.113.10/32"
    )
    error_message = "O SCM da consumer aceita só o /32 do runner, com regras próprias."
  }

  assert {
    condition = (
      length(azapi_update_resource.basic_auth) == 2 &&
      alltrue([for policy in azapi_update_resource.basic_auth : policy.body.properties.allow == false]) &&
      length(azapi_update_resource.auth) == 0
    )
    error_message = "Autenticação básica SCM e FTP desabilitada; a consumer não usa Easy Auth."
  }
}

run "without_runner_ip_stays_private" {
  command = plan
  module {
    source = "../../modules/flex-app"
  }

  variables {
    name                                   = "fn-private"
    storage_name                           = "staz001prtest"
    resource_group_name                    = "rg-ecel-azure001-lab"
    location                               = "eastus2"
    subnet_id                              = "/subscriptions/00000000-0000-0000-0000-00000000000c/resourceGroups/net/providers/Microsoft.Network/virtualNetworks/v/subnets/s"
    application_insights_connection_string = "InstrumentationKey=00000000-0000-0000-0000-000000000000"
    app_settings                           = {}
    max_instances                          = 1
    tags                                   = {}
  }

  assert {
    condition = (
      azapi_resource.app.body.properties.publicNetworkAccess == "Disabled" &&
      !contains(keys(azapi_resource.app.body.properties.siteConfig), "scmIpSecurityRestrictions") &&
      !contains(keys(azapi_resource.app.body.properties.siteConfig), "ipSecurityRestrictions")
    )
    error_message = "Sem IP do runner, a Function continua sem acesso público e sem regras."
  }
}

# Controles do site que o Trivy 0.77.0 não analisa (o adapter de App Service não cobre Flex nem AzAPI):
# HTTPS, TLS, FTP, depuração remota, identidade, VNet integration e host storage sem chave.
run "site_security_baseline" {
  command = plan
  module {
    source = "../../modules/flex-app"
  }

  override_resource {
    target          = azurerm_service_plan.flex
    override_during = plan
    values = {
      id = "/subscriptions/00000000-0000-0000-0000-00000000000c/resourceGroups/rg-ecel-azure001-lab/providers/Microsoft.Web/serverFarms/fn-ingestion-plan"
    }
  }

  override_resource {
    target          = azurerm_user_assigned_identity.storage
    override_during = plan
    values = {
      id           = "/subscriptions/00000000-0000-0000-0000-00000000000c/resourceGroups/rg-ecel-azure001-lab/providers/Microsoft.ManagedIdentity/userAssignedIdentities/fn-ingestion-storage"
      client_id    = "00000000-0000-0000-0000-0000000000c1"
      principal_id = "00000000-0000-0000-0000-0000000000c2"
    }
  }

  variables {
    name                                   = "fn-ingestion"
    storage_name                           = "staz001intest"
    resource_group_name                    = "rg-ecel-azure001-lab"
    location                               = "eastus2"
    subnet_id                              = "/subscriptions/00000000-0000-0000-0000-00000000000c/resourceGroups/net/providers/Microsoft.Network/virtualNetworks/v/subnets/s"
    application_insights_connection_string = "InstrumentationKey=00000000-0000-0000-0000-000000000000"
    app_settings                           = { EVENT_GRID_ENDPOINT = "https://topic.example.invalid/api/events" }
    max_instances                          = 1
    tags                                   = {}
    apim_auth = {
      tenant_id      = "00000000-0000-0000-0000-00000000000b"
      app_client_id  = "00000000-0000-0000-0000-0000000000b1"
      audience       = "api://00000000-0000-0000-0000-0000000000b1"
      apim_principal = "00000000-0000-0000-0000-0000000000a2"
    }
  }

  assert {
    condition     = azapi_resource.app.body.properties.serverFarmId == "/subscriptions/00000000-0000-0000-0000-00000000000c/resourceGroups/rg-ecel-azure001-lab/providers/Microsoft.Web/serverfarms/fn-ingestion-plan"
    error_message = "O payload do site deve usar o ID completo do plano no formato retornado pelo GET ARM."
  }

  assert {
    condition = (
      azapi_resource.app.type == "Microsoft.Web/sites@2024-11-01" &&
      azapi_resource.app.body.kind == "functionapp,linux" &&
      azapi_resource.app.body.properties.httpsOnly == true &&
      azapi_resource.app.body.properties.clientCertEnabled == false &&
      azapi_resource.app.body.properties.virtualNetworkSubnetId == var.subnet_id &&
      azapi_resource.app.body.properties.siteConfig.minTlsVersion == "1.2" &&
      azapi_resource.app.body.properties.siteConfig.scmMinTlsVersion == "1.2" &&
      azapi_resource.app.body.properties.siteConfig.ftpsState == "Disabled" &&
      azapi_resource.app.body.properties.siteConfig.remoteDebuggingEnabled == false
    )
    error_message = "HTTPS, TLS 1.2, FTP desabilitado, sem depuração remota e VNet integration."
  }

  assert {
    condition = (
      azapi_resource.app.identity[0].type == "SystemAssigned, UserAssigned" &&
      azapi_resource.app.body.properties.functionAppConfig.deployment.storage.authentication.type == "UserAssignedIdentity" &&
      azapi_resource.app.body.properties.functionAppConfig.runtime.name == "python" &&
      azapi_resource.app.body.properties.functionAppConfig.runtime.version == "3.13" &&
      azapi_resource.app.body.properties.functionAppConfig.scaleAndConcurrency.maximumInstanceCount == 1
    )
    error_message = "Deployment storage por identidade gerenciada e runtime Python 3.13 com escala limitada."
  }

  assert {
    condition = (
      !contains([for setting in azapi_resource.app.body.properties.siteConfig.appSettings : setting.name], "AzureWebJobsStorage") &&
      alltrue([for setting in azapi_resource.app.body.properties.siteConfig.appSettings : !strcontains(lower(setting.value), "accountkey=")]) &&
      contains([for setting in azapi_resource.app.body.properties.siteConfig.appSettings : "${setting.name}=${setting.value}"], "AzureWebJobsStorage__credential=managedidentity") &&
      contains([for setting in azapi_resource.app.body.properties.siteConfig.appSettings : setting.name], "AzureWebJobsStorage__clientId") &&
      contains([for setting in azapi_resource.app.body.properties.siteConfig.appSettings : setting.name], "AzureWebJobsStorage__accountName") &&
      contains([for setting in azapi_resource.app.body.properties.siteConfig.appSettings : "${setting.name}=${setting.value}"], "APPLICATIONINSIGHTS_AUTHENTICATION_STRING=Authorization=AAD")
    )
    error_message = "Host storage só por identidade: nenhuma connection string AzureWebJobsStorage ou AccountKey."
  }

  assert {
    condition = (
      length(azapi_update_resource.auth) == 1 &&
      azapi_update_resource.auth[0].body.properties.globalValidation.requireAuthentication == true &&
      azapi_update_resource.auth[0].body.properties.globalValidation.unauthenticatedClientAction == "Return401" &&
      azapi_update_resource.auth[0].body.properties.login.tokenStore.enabled == false &&
      azapi_update_resource.auth[0].body.properties.identityProviders.azureActiveDirectory.validation.defaultAuthorizationPolicy.allowedPrincipals.identities == ["00000000-0000-0000-0000-0000000000a2"]
    )
    error_message = "Easy Auth: 401 sem token e só a identidade do APIM autorizada."
  }
}

run "key_based_host_storage_is_refused" {
  command = plan
  module {
    source = "../../modules/flex-app"
  }

  variables {
    name                                   = "fn-refused"
    storage_name                           = "staz001rftest"
    resource_group_name                    = "rg-ecel-azure001-lab"
    location                               = "eastus2"
    subnet_id                              = "/subscriptions/00000000-0000-0000-0000-00000000000c/resourceGroups/net/providers/Microsoft.Network/virtualNetworks/v/subnets/s"
    application_insights_connection_string = "InstrumentationKey=00000000-0000-0000-0000-000000000000"
    app_settings                           = { AzureWebJobsStorage = "DefaultEndpointsProtocol=https;AccountName=x;AccountKey=" }
    max_instances                          = 1
    tags                                   = {}
  }

  expect_failures = [var.app_settings]
}

run "account_key_in_any_setting_is_refused" {
  command = plan
  module {
    source = "../../modules/flex-app"
  }

  variables {
    name                                   = "fn-refused"
    storage_name                           = "staz001rftest"
    resource_group_name                    = "rg-ecel-azure001-lab"
    location                               = "eastus2"
    subnet_id                              = "/subscriptions/00000000-0000-0000-0000-00000000000c/resourceGroups/net/providers/Microsoft.Network/virtualNetworks/v/subnets/s"
    application_insights_connection_string = "InstrumentationKey=00000000-0000-0000-0000-000000000000"
    app_settings                           = { OTHER = "AccountName=x;AccountKey=secret" }
    max_instances                          = 1
    tags                                   = {}
  }

  expect_failures = [var.app_settings]
}
