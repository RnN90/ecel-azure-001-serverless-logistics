# Correspondência entre os endereços anteriores e os módulos do ecel-modules v0.2.0 (module.ingestion e
# module.consumer mantêm todos os endereços). Com o LAB destruído a cada ciclo, o state parte vazio e estes
# blocos não alteram o plan; eles migram nativamente um state ainda provisionado, sem manipulação manual.
moved {
  from = terraform_data.cycle
  to   = module.api.terraform_data.cycle
}
moved {
  from = azurerm_api_management.gateway
  to   = module.api.azurerm_api_management.this
}
moved {
  from = azurerm_api_management_api.shipments
  to   = module.api.azurerm_api_management_api.this
}
moved {
  from = azurerm_api_management_api_operation.submit
  to   = module.api.azurerm_api_management_api_operation.this
}
moved {
  from = azurerm_api_management_api_policy.security
  to   = module.api.azurerm_api_management_api_policy.this
}
moved {
  from = azurerm_log_analytics_workspace.lab
  to   = module.monitoring.azurerm_log_analytics_workspace.this
}
moved {
  from = azurerm_application_insights.lab
  to   = module.monitoring.azurerm_application_insights.this
}
moved {
  from = module.transport.azurerm_servicebus_queue.shipments
  to   = module.transport.azurerm_servicebus_queue.this
}
moved {
  from = module.transport.azurerm_eventgrid_event_subscription.shipments
  to   = module.transport.azurerm_eventgrid_event_subscription.this
}
moved {
  from = module.shipments.azurerm_cosmosdb_sql_database.shipments
  to   = module.shipments.azurerm_cosmosdb_sql_database.this
}
moved {
  from = module.shipments.azurerm_cosmosdb_sql_container.shipments
  to   = module.shipments.azurerm_cosmosdb_sql_container.this
}
moved {
  from = module.shipments.azurerm_cosmosdb_sql_role_definition.consumer
  to   = module.shipments.azurerm_cosmosdb_sql_role_definition.writer
}
