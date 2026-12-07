# Consumer do LAB: sem IP de runner (runners GitHub-hosted, publicação por OneDeploy via ARM), a Function fica sem
# acesso público, como na Hosted Proof homologada. Os contratos do Function App (SCM só com o runner, site privado,
# baseline de segurança e recusa de host storage por chave) estão em modules/azure/function-app-flex do ecel-modules,
# no SHA consumido.
# Provider simulado: sem credenciais nem rede.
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

run "lab_plans_without_runner_ip" {
  command = plan
}
