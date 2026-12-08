# Funções de terminal dos exercícios. Uso, na raiz do repositório, em bash:
#   SITE=https://<frontend>.azurestaticapps.net; . docs/exercises/api.sh
# O token fica só na memória deste terminal e nunca é impresso.
SITE=${SITE%/}
campo() { curl -fsS "$SITE/config.json" | python3 -c 'import json,sys; c=json.load(sys.stdin); print({"api":c["api_url"],"tenant":c["auth"]["tenant_id"],"scope":c["auth"]["scope"].rsplit("/",1)[0]+"/.default"}[sys.argv[1]])' "$1"; }
API=$(campo api)
EVENTOS=local/exercises
mkdir -p "$EVENTOS"

# entrar: login com a sua identidade, em um diretório temporário do Azure CLI.
entrar() {
  local tenant scope
  tenant=$(campo tenant) && scope=$(campo scope) || return 1
  AZURE_CONFIG_DIR=$(mktemp -d); export AZURE_CONFIG_DIR
  az login --tenant "$tenant" --use-device-code --allow-no-subscriptions --scope "$scope" -o none &&
    token=$(az account get-access-token --tenant "$tenant" --scope "$scope" --query accessToken -o tsv)
}
sair() { az logout 2>/dev/null; [ -n "$AZURE_CONFIG_DIR" ] && rm -rf "$AZURE_CONFIG_DIR"; unset token AZURE_CONFIG_DIR; }

# chamar <argumentos do curl>: chamada autenticada; mostra o corpo e o código HTTP.
chamar() { printf 'header = "Authorization: Bearer %s"\n' "$token" | curl --config - --proto =https -sS -w ' HTTP %{http_code}\n' "$@"; }

# evento <arquivo> <event_id> <remessa> <sequência 1-3> <correlation_id>: grava o evento, sem enviar.
evento() {
  local estados=(CREATED IN_TRANSIT DELIVERED)
  printf '{"schema_version":1,"event_type":"shipment.status.updated","event_id":"%s","shipment_id":"%s","sequence":%d,"status":"%s","occurred_at":"%s","correlation_id":"%s"}' \
    "$2" "$3" "$4" "${estados[$4-1]}" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$5" > "$EVENTOS/$1.json"
}
enviar() { chamar -H 'Content-Type: application/json' --data-binary "@$EVENTOS/$1.json" "$API/shipments/events"; }
historico() { chamar "$API/shipments/$1/events"; }
