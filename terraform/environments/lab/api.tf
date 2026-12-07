# APIM Consumption do catálogo: nome por ciclo (terraform_data.cycle no módulo), sem purge nem recuperação de
# soft delete (features.api_management no provider) e operação serializada atrás da policy de segurança.
module "api" {
  source = "git::https://github.com/RnN90/ecel-modules.git//modules/azure/apim-consumption-api?ref=0b0aebb9c283b6ab96e11555a110efe64e91b83f"

  name_prefix         = local.prefix
  location            = local.location
  resource_group_name = local.resource_group_name
  publisher_name      = "ECEL"
  publisher_email     = var.owner_email
  backend_url         = "https://${module.ingestion.hostname}/api"
  tags                = local.tags
  api = {
    name         = "logistics"
    display_name = "Enterprise Serverless Logistics"
    path         = "logistics"
  }
  operation = {
    id           = local.submit_operation
    display_name = "Submit shipment event"
    method       = "POST"
    url_template = "/shipments/events"
  }
  policy_xml = templatefile("${path.module}/policy.xml.tftpl", {
    web_origin        = local.web_origin
    tenant_id         = var.tenant_id
    ingress_audience  = "api://${var.ingress_client_id}"
    backend_audience  = local.backend_audience
    submit_operation  = local.submit_operation
    query_operation   = local.query_operation
    history_operation = local.history_operation
    list_operation    = local.list_operation
    query_backend_url = "https://${module.query.hostname}/api"
  })

  depends_on = [terraform_data.readiness]
}
