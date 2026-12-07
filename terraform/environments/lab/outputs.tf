output "shipment_api" {
  value = "${module.api.gateway_url}/logistics/shipments/events"
}

output "query_api" {
  description = "URL da listagem e base das consultas por remessa."
  value       = "${module.api.gateway_url}/logistics/shipments"
}

output "host_storage" {
  description = "Storage Account e client ID esperados no host storage de cada Function (access-check)."
  value       = { ingestion = module.ingestion.host_storage, consumer = module.consumer.host_storage, query = module.query.host_storage }
}

output "function_names" {
  value = { ingestion = module.ingestion.name, consumer = module.consumer.name, query = module.query.name }
}
