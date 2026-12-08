#!/usr/bin/env bash
# Probes de leitura e troca de token para as identidades CI. Nenhuma chamada de escrita ou exclusão.
# Só a negação de autorização confirmada pelo serviço conta como PASS; bloqueio de rede, recurso
# inexistente ou erro não classificado ficam INCONCLUSIVO e reprovam o job.
set +x
set -euo pipefail

role="${1:?plan|deploy}"
case "$role" in
  plan|deploy) ;;
  *) echo "role de probe inválida" >&2; exit 3 ;;
esac
: "${FOUNDATION_STATE_ACCOUNT:?}" "${ECEL_WORK:?}"

report() {
  printf '%s\n' "$1"
  if [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then
    printf '%s\n' "$1" >> "$GITHUB_STEP_SUMMARY"
  fi
}

# expect_denied <sonda> <códigos aceitos como negação, separados por |> <comando az...>
expect_denied() {
  local description="$1" accepted="$2"
  shift 2
  local error rc code="-" category="CLI não classificado" result="INCONCLUSIVO"
  # stdout descartado; nenhum trecho de stderr entra no relatório, somente o código classificado.
  if error=$("$@" --only-show-errors --output none 2>&1 >/dev/null); then
    rc=0
    category="Sucesso inesperado"
    result="FAIL"
  else
    rc=$?
    code=$(grep -oE 'AADSTS[0-9]+|AuthorizationPermissionMismatch|AuthorizationFailed|AuthorizationFailure|ResourceGroupNotFound|ContainerNotFound|BlobNotFound|ResourceNotFound|InvalidAuthenticationToken|ExpiredAuthenticationToken' <<<"$error" | head -n 1 || true)
    code="${code:--}"
    # Azure CLI 2.88 (command_modules/storage/__init__.py, get_handler_suppress_some_400) troca a mensagem dos 403
    # de storage por um texto fixo sem o código. Só esses dois textos, de origem conhecida, viram o código original.
    if [[ "$code" == "-" ]]; then
      case "$error" in
        *"You do not have the required permissions needed to perform this operation."*) code=AuthorizationPermissionMismatch ;;
        *"The request may be blocked by network rules of storage account."*) code=AuthorizationFailure ;;
      esac
    fi
    if [[ "$code" != "-" && "|$accepted|" == *"|$code|"* ]]; then
      category="Negação de autorização"
      result="PASS"
    else
      case "$code" in
        AuthorizationFailure) category="Bloqueio de rede, sem diagnóstico RBAC" ;;
        ResourceGroupNotFound|ContainerNotFound|BlobNotFound|ResourceNotFound) category="Recurso inexistente" ;;
        InvalidAuthenticationToken|ExpiredAuthenticationToken|AADSTS*) category="Credencial ou federação não classificada" ;;
      esac
    fi
  fi
  report "| ${description} | ${rc} | ${code} | ${category} | ${result} |"
  [[ "$result" == PASS ]] || return 3
}

report "### Isolamento da identidade ci-${role}"
report "| Sonda | Exit CLI | Código | Categoria | Resultado |"
report "| --- | --- | --- | --- | --- |"
# Runner GitHub-hosted: o firewall da Foundation (inalterado) nega antes do RBAC com AuthorizationFailure.
# As duas negações vêm do serviço; o isolamento RBAC da Foundation segue comprovado pelas evidências da Federation.
expect_denied "Foundation: leitura do state canônico" 'AuthorizationPermissionMismatch|AuthorizationFailure' \
  az storage blob show --auth-mode login --account-name "$FOUNDATION_STATE_ACCOUNT" \
  --container-name tfstate-foundation --name foundation/azure/terraform.tfstate
expect_denied "Plataforma: leitura do resource group da Federation" AuthorizationFailed \
  az group show --name rg-ecel-azure001-platform

# Deployment token da Static Web App: negado à ci-plan no LAB e à ci-deploy fora dele. Nome inexistente, porque o ARM
# autoriza antes de procurar o recurso. Só no Deploy: o Cleanup não depende desta sonda.
if [[ "${GITHUB_WORKFLOW:-}" == Deploy ]]; then
  case "$role" in plan) group=rg-ecel-azure001-lab ;; deploy) group=rg-ecel-azure001-platform ;; esac
  expect_denied "Deployment token: listSecrets em $group" AuthorizationFailed \
    az rest --method post --url "/subscriptions/{subscriptionId}/resourceGroups/$group/providers/Microsoft.Web/staticSites/isolation-probe/listSecrets?api-version=2024-11-01"
fi

if [[ "$role" == plan ]]; then
  : "${DEPLOY_CLIENT_ID:?}" "${LAB_TENANT_ID:?}"
  probe_dir=$(mktemp -d "${ECEL_WORK}/oidc-negative.XXXXXXXX")
  trap 'rm -rf -- "$probe_dir"' EXIT
  if ! python3 -B scripts/pipeline.py oidc-token --out "$probe_dir/token" >/dev/null 2>&1; then
    report "| OIDC: subject lab-plan contra ci-deploy | - | - | Emissão de token | INCONCLUSIVO |"
    exit 3
  fi
  # Sessão descartável e isolada: a sessão CI do job permanece intacta.
  # AADSTS700213 / AADSTS70021: nenhuma federated credential corresponde ao subject apresentado.
  AZURE_CONFIG_DIR="$probe_dir/az" expect_denied "OIDC: subject lab-plan contra ci-deploy" 'AADSTS700213|AADSTS70021' \
    az login --service-principal --username "$DEPLOY_CLIENT_ID" --tenant "$LAB_TENANT_ID" \
    --federated-token "$(cat "$probe_dir/token")" --allow-no-subscriptions
fi

report "Restrições de escrita e exclusão: consultar as evidências de RBAC da Federation."
report "Probes de leitura e federação da ci-${role}: PASS"
