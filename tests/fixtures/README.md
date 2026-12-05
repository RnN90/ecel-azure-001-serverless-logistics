# Fixtures

`flex-runtimes-python.json` reproduz o formato de `az functionapp list-flexconsumption-runtimes --location eastus2 --runtime python --output json`. Os campos vêm do código do Azure CLI 2.88.0 (`_FlexFunctionAppStackRuntimeHelper`, serializado por `todict`): `name`, `version`, `appInsights`, `default`, `sku` (objeto bruto da API `functionAppStacks`, com `skuCode`), `endOfLifeDate` e `githubActionsProperties`.

Os valores são sintéticos e não foram capturados da Azure. A resposta real de East US 2 continua sendo gate do primeiro dispatch (`preflight-cloud`).
