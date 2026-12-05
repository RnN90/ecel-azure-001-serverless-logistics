# Respostas reais do Azure (fixtures)

Capturadas na Hosted Proof (04/12/2026), sem segredos:

- `storage-anonymous-409.xml`: corpo do GET anônimo com `allowBlobPublicAccess=false`. O mesmo 409 em HEAD
  não traz `x-ms-error-code` nem corpo; o código só existe aqui.
- `az-storage-403.txt`: texto fixo que o Azure CLI usa no lugar do 403 `AuthorizationPermissionMismatch` do
  `GetUserDelegationKey` antes da propagação RBAC (run 47359884765).
- `arm-async-*.json`: corpos do monitor `Azure-AsyncOperation` do ARM (contrato de operações assíncronas).

- `consumer-site.json` e `consumer-web-config.json`: `az resource show` do site e de `config/web` da consumer no
  LAB do deploy 47394911674 (04/12/2026), depois do Apply do PR #19. `publicNetworkAccess` Disabled e nenhuma regra
  configurada: o Azure devolve só a linha implícita "Allow all" (`ipAddress` Any, prioridade 2147483647).
- `site-get-siteconfig.json`: `siteConfig` do GET de `Microsoft.Web/sites@2024-11-01` da consumer (04/12/2026).
  Todos os campos voltam `null`; os valores efetivos estão em `config/web` e `config/appsettings`. Justifica a
  única exceção de `ignore_changes` (`body.properties.siteConfig`, módulo flex-app).
