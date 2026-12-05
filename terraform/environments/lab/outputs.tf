output "shipment_api" {
  value = "${azurerm_api_management.gateway.gateway_url}/logistics/shipments/events"
}

output "host_storage" {
  description = "Storage Account e client ID esperados no host storage de cada Function (access-check)."
  value       = { ingestion = module.ingestion.host_storage, consumer = module.consumer.host_storage }
}

output "function_names" {
  value = { ingestion = module.ingestion.name, consumer = module.consumer.name }
}
