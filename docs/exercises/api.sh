# Funções de terminal dos exercícios. Uso, na raiz do repositório, em bash:
#   SITE=https://<frontend>.azurestaticapps.net; . docs/exercises/api.sh
# O token fica só na memória deste terminal, nunca é impresso e só vai para a API do LAB ativo.
# O Azure CLI usa um diretório próprio (az_lab): as suas outras sessões não são lidas nem alteradas.
ECEL_GRUPO=rg-ecel-azure001-lab
ECEL_EVENTOS=local/exercises
unset API ecel_tenant ecel_scope token

ecel_erro() { echo "exercícios: $*" >&2; return 1; }

# Lê o config.json do frontend e aceita só o formato deste LAB.
ecel_config() {
  [ -n "${BASH_VERSION:-}" ] || { ecel_erro "use bash"; return 1; }
  SITE=${SITE%/}
  [[ $SITE =~ ^https://[a-z0-9-]+(\.[0-9]+)?\.azurestaticapps\.net$ ]] ||
    { ecel_erro "SITE deve ser https://<nome>.azurestaticapps.net"; return 1; }
  local dados
  dados=$(curl -q -fsS --proto =https --max-redirs 0 --max-time 20 "$SITE/config.json" | python3 -I -c '
import json, re, sys
c = json.load(sys.stdin)
guid = r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}"
valores = c["api_url"], c["auth"]["tenant_id"], c["auth"]["scope"]
formatos = r"https://ecelaz001-[0-9a-f]{10}-api-[0-9a-f]{8}\.azure-api\.net/logistics", guid, f"api://{guid}/user_impersonation"
if c["lab_id"] != "azure-001" or not all(re.fullmatch(f, v) for f, v in zip(formatos, valores)):
    sys.exit(1)
print(*valores)' 2>/dev/null) || { ecel_erro "config.json ausente ou de outro LAB"; return 1; }
  read -r API ecel_tenant ecel_scope <<< "$dados"
  ecel_scope=${ecel_scope%/user_impersonation}/.default
  mkdir -p "$ECEL_EVENTOS"
}

# az_lab <argumentos>: Azure CLI com a sessão temporária dos exercícios.
az_lab() {
  [ -d "${ecel_dir:-}" ] || { ecel_erro "execute entrar"; return 1; }
  AZURE_CONFIG_DIR=$ecel_dir AZURE_CORE_LOGIN_EXPERIENCE_V2=off command az "$@"
}

# entrar: login com a sua identidade. O token só é emitido se API e frontend existirem no resource group do LAB.
entrar() {
  local nomes sites
  [ -n "${API:-}" ] || { ecel_erro "carregue api.sh com um SITE válido"; return 1; }
  sair
  ecel_dir=$(mktemp -d /tmp/ecel-exercicios.XXXXXXXXXX) || return 1
  if ! { az_lab login --tenant "$ecel_tenant" --use-device-code --scope "$ecel_scope" -o none &&
    nomes=$(az_lab resource list -g "$ECEL_GRUPO" --resource-type Microsoft.ApiManagement/service --query '[].name' -o tsv) &&
    sites=$(az_lab staticwebapp list -g "$ECEL_GRUPO" --query '[].defaultHostname' -o tsv); }; then
    sair; ecel_erro "login ou leitura do LAB recusados"; return 1
  fi
  if [ "$API" != "https://$nomes.azure-api.net/logistics" ] || [ "$SITE" != "https://$sites" ]; then
    sair; ecel_erro "API ou frontend não pertencem ao LAB ativo"; return 1
  fi
  token=$(az_lab account get-access-token --tenant "$ecel_tenant" --scope "$ecel_scope" --query accessToken -o tsv) ||
    { sair; return 1; }
}

# sair: apaga só o diretório criado por entrar.
sair() {
  unset token
  if [[ ${ecel_dir:-} =~ ^/tmp/ecel-exercicios\.[A-Za-z0-9]{10}$ && -d $ecel_dir && ! -L $ecel_dir && -O $ecel_dir ]]; then
    rm -rf -- "$ecel_dir"
  fi
  unset ecel_dir
}

# Chamada autenticada: só caminhos da API do LAB, só HTTPS e sem seguir redirects.
ecel_pedir() {
  local caminho=$1; shift
  [[ $- != *x* ]] || { ecel_erro "desative set -x: ele exibiria o token"; return 1; }
  [ -n "${token:-}" ] || { ecel_erro "execute entrar"; return 1; }
  [[ $caminho =~ ^/shipments([/?][A-Za-z0-9/_?=\&%-]*)?$ ]] || { ecel_erro "caminho inválido"; return 1; }
  printf 'header = "Authorization: Bearer %s"\n' "$token" |
    curl -q --config - --proto =https --max-redirs 0 --max-time 60 --globoff -sS "$@" "$API$caminho"
}
# chamar <caminho> [corpo JSON]: GET, ou POST quando há corpo. Mostra a resposta e o código HTTP.
chamar() { ecel_pedir "$1" -w ' HTTP %{http_code}\n' ${2+-H 'Content-Type: application/json' --data-raw "$2"}; }
# tempo <caminho>: código HTTP e duração total, em segundos.
tempo() { ecel_pedir "$1" -o /dev/null -w '%{http_code} %{time_total}\n'; }

# evento <arquivo> <event_id> <remessa> <sequência 1-3> <correlation_id>: grava o evento, sem enviar nem sobrescrever.
evento() {
  local estados=(CREATED IN_TRANSIT DELIVERED) id='^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$'
  [[ $# -eq 5 && $1 =~ ^[a-z0-9-]+$ && $2 =~ $id && $3 =~ $id && $4 =~ ^[1-3]$ && $5 =~ $id ]] ||
    { ecel_erro "uso: evento <arquivo> <event_id> <remessa> <1-3> <correlation_id>"; return 1; }
  [ ! -e "$ECEL_EVENTOS/$1.json" ] || { ecel_erro "$1.json já existe; apague-o só em um novo ciclo do LAB"; return 1; }
  printf '{"schema_version":1,"event_type":"shipment.status.updated","event_id":"%s","shipment_id":"%s","sequence":%d,"status":"%s","occurred_at":"%s","correlation_id":"%s"}' \
    "$2" "$3" "$4" "${estados[$4-1]}" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$5" > "$ECEL_EVENTOS/$1.json"
}
enviar() {
  [[ ${1:-} =~ ^[a-z0-9-]+$ && -f $ECEL_EVENTOS/$1.json ]] || { ecel_erro "evento não encontrado"; return 1; }
  chamar /shipments/events "$(< "$ECEL_EVENTOS/$1.json")"
}
historico() { chamar "/shipments/${1:?informe a remessa}/events"; }

ecel_config
