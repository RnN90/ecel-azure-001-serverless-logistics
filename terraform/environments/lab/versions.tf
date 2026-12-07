terraform {
  required_version = "= 1.15.8"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "= 5.14.0"
    }
    # Somente os Microsoft.Web/sites das Flex Functions (AzureWebJobsStorage por identidade, ADR-003) e a Static Web App.
    azapi = {
      source  = "Azure/azapi"
      version = "= 2.14.0"
    }
  }

  backend "azurerm" {
    container_name   = "tfstate-azure001"
    key              = "labs/azure-001/lab/terraform.tfstate"
    use_azuread_auth = true
    use_oidc         = true
    use_cli          = false
  }
}

provider "azurerm" {
  # Defaults do AzureRM 5.14.0 chamariam a API de soft delete do APIM no escopo da subscription
  # (purga no destroy e recuperação no create), fora da role Workload Provisioner no RG do LAB.
  # Sem purga: o nome do APIM muda a cada ciclo (terraform_data.cycle), e o soft delete anterior não bloqueia. Regra "Failure Anomalies" e action group gerados pelo Application Insights:
  # o provider não os gerencia; com disable_generated_rule = true ele esperaria a regra e exigiria
  # smartDetectorAlertRules/write e /delete, fora da role da ci-deploy (ADR-003, recuperação de 03/12/2026).
  features {
    api_management {
      purge_soft_delete_on_destroy = false
      recover_soft_deleted         = false
    }
    application_insights {
      disable_generated_rule = false
    }
    # Sem queue_properties/static_website: nenhuma leitura no Data Plane das contas com firewall Deny.
    storage {
      data_plane_available = false
    }
  }

  subscription_id                 = var.subscription_id
  tenant_id                       = var.tenant_id
  use_oidc                        = true
  use_cli                         = false
  use_msi                         = false
  storage_use_azuread             = true
  resource_provider_registrations = "none"
}

provider "azapi" {
  subscription_id            = var.subscription_id
  tenant_id                  = var.tenant_id
  use_oidc                   = true
  use_cli                    = false
  use_msi                    = false
  skip_provider_registration = true
  disable_default_output     = true
}
