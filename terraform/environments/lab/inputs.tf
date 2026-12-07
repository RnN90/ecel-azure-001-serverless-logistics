variable "subscription_id" { type = string }
variable "tenant_id" {
  type = string
  validation {
    condition     = can(regex("^[0-9a-fA-F-]{36}$", var.tenant_id))
    error_message = "Informe o UUID do tenant revisado."
  }
}
variable "workload_subnet_id" {
  description = "Subnet revisada em East US 2, delegada a Microsoft.App/environments, com endpoints Storage e Cosmos."
  type        = string
  validation {
    condition     = startswith(lower(var.workload_subnet_id), lower("/subscriptions/${var.subscription_id}/")) && can(regex("/providers/Microsoft.Network/virtualNetworks/[^/]+/subnets/[^/]+$", var.workload_subnet_id))
    error_message = "A subnet deve pertencer à assinatura autorizada."
  }
}
variable "owner_email" { type = string }
variable "backend_client_id" {
  type = string
  validation {
    condition     = can(regex("^[0-9a-fA-F-]{36}$", var.backend_client_id))
    error_message = "Informe o UUID da app Entra aprovada para o backend."
  }
}
variable "ingress_client_id" {
  type = string
  validation {
    condition     = can(regex("^[0-9a-fA-F-]{36}$", var.ingress_client_id))
    error_message = "Informe o UUID da app Entra aprovada para a API."
  }
}
variable "web_client_id" {
  description = "App Entra pública (SPA) do frontend, sem secret."
  type        = string
  validation {
    condition     = can(regex("^[0-9a-fA-F-]{36}$", var.web_client_id))
    error_message = "Informe o UUID da app Entra aprovada para o frontend."
  }
}
variable "max_instances_per_app" {
  description = "Máximo por app após quota Flex confirmada na assinatura."
  type        = number
  default     = 40
  validation {
    condition     = var.max_instances_per_app >= 1 && var.max_instances_per_app <= 1000 && floor(var.max_instances_per_app) == var.max_instances_per_app
    error_message = "Informe um limite inteiro válido de instâncias."
  }
}
variable "platform_acceptance_sha256" {
  description = "Hash da evidência de plataforma homologada. Ausente por padrão."
  type        = string
  default     = ""
}
variable "capacity_acceptance_sha256" {
  description = "Hash da evidência de quota e oferta da região."
  type        = string
  default     = ""
}
