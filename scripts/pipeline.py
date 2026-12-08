"""Controles dos jobs autenticados do Golden Path (deploy.yml e cleanup.yml).

Cada subcomando falha fechado (exit 3) e nunca imprime credenciais, tokens ou valores do plan.
O conteúdo integral do plan e do state não vai para logs nem artifacts públicos: o resumo
publicado contém somente endereços, tipos, ações e as concessões RBAC criadas ou alteradas,
com UUIDs mascarados.
"""

import argparse
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import zipfile
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
LAB = ROOT / "terraform/environments/lab"
APPS = ("ingestion", "consumer", "query")
WEB_FILES = ("web.zip", "web-manifest.json")
TERRAFORM_VERSION = "1.15.8"
REGION = "eastus2"
LAB_GROUP = "rg-ecel-azure001-lab"
PLATFORM_GROUP = "rg-ecel-azure001-platform"
BACKEND_CONTAINER = "tfstate-azure001"
BACKEND_KEY = "labs/azure-001/lab/terraform.tfstate"
BUNDLE_CONTAINER = "saved-plans-azure001"
AUDIENCE = "api://AzureADTokenExchange"
IDENTITIES = {
    "plan": "id-ecel-azure001-ci-plan",
    "deploy": "id-ecel-azure001-ci-deploy",
}
# O root não registra resource providers (resource_provider_registrations = "none").
PROVIDERS = (
    "Microsoft.ApiManagement",
    "Microsoft.App",
    "Microsoft.DocumentDB",
    "Microsoft.EventGrid",
    "Microsoft.Insights",
    "Microsoft.ManagedIdentity",
    "Microsoft.OperationalInsights",
    "Microsoft.ServiceBus",
    "Microsoft.Storage",
    "Microsoft.Web",
)
# Únicas roles built-in que o LAB concede; qualquer outra reprova o plan antes da aprovação.
ALLOWED_ROLES = {
    "Azure Service Bus Data Receiver",
    "Azure Service Bus Data Sender",
    "EventGrid Data Sender",
    "Monitoring Metrics Publisher",
    "Storage Blob Data Contributor",
    "Storage Blob Data Owner",
}
# Um plan aprovado expira: depois disso, novo plan e nova revisão (sem reaproveitar o antigo).
MAX_PLAN_AGE = timedelta(hours=4)
KINDS = ("apply", "destroy")
UUID = re.compile(
    r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.IGNORECASE
)
SHA256 = re.compile(r"^[0-9a-f]{64}$")


class Refused(Exception):
    """Condição de segurança não atendida."""


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def text_sha256(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def utc(value: str) -> datetime:
    if not value.endswith("Z"):
        raise Refused("timestamp sem sufixo Z: " + value)
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except ValueError:
        raise Refused("timestamp inválido: " + value) from None


def require(environ: dict[str, str], *names: str) -> list[str]:
    values = [environ.get(name, "") for name in names]
    missing = [name for name, value in zip(names, values, strict=True) if not value]
    if missing:
        raise Refused("entradas ausentes: " + ", ".join(missing))
    return values


def install_terraform(prefix: Path, cache: Path) -> Path:
    """Instala somente o Terraform fixado no lock da toolchain, com SHA-256 verificado."""
    sys.path.insert(0, str(ROOT / "scripts"))
    from bootstrap_ci import acquire

    lock = json.loads((ROOT / "governance/quality-toolchain.lock.json").read_text())
    tool = lock["tools"]["terraform"]
    if tool["version"] != TERRAFORM_VERSION:
        raise Refused("versão do Terraform diverge da homologada")
    cache.mkdir(parents=True, exist_ok=True)
    archive = acquire(lock["artifacts"][tool["artifact"]], cache)
    prefix.mkdir(parents=True, exist_ok=True)
    target = prefix / "terraform"
    with zipfile.ZipFile(archive) as package:
        target.write_bytes(package.read(tool["member"]))
    target.chmod(0o755)
    return target


def oidc_token(out: Path, environ: dict[str, str]) -> None:
    """Grava o ID token do GitHub (audience Entra) em arquivo 0600, sem imprimi-lo."""
    url, token = (
        environ.get("ACTIONS_ID_TOKEN_REQUEST_URL"),
        environ.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN"),
    )
    if not url or not token:
        raise Refused("job sem permissão id-token: write")
    separator = "&" if urllib.parse.urlparse(url).query else "?"
    request = urllib.request.Request(
        url + separator + urllib.parse.urlencode({"audience": AUDIENCE}),
        headers={"Authorization": "Bearer " + token},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        value = json.load(response)["value"]
    descriptor = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as stream:
        stream.write(value)


def claims(token: str) -> dict[str, Any]:
    """Payload do access token emitido pelo Entra ao próprio job (sem validar assinatura)."""
    parts = token.strip().split(".")
    if len(parts) != 3:
        raise Refused("access token malformado")
    payload = parts[1] + "=" * (-len(parts[1]) % 4)
    try:
        value: dict[str, Any] = json.loads(base64.urlsafe_b64decode(payload))
    except ValueError:
        raise Refused("access token malformado") from None
    return value


def identity(
    token: str,
    account: dict[str, Any],
    role: str,
    expected: dict[str, str],
) -> str:
    """A sessão precisa ser exatamente a Managed Identity CI esperada, no tenant e assinatura esperados."""
    if role not in IDENTITIES:
        raise Refused("identidade CI desconhecida")
    values = claims(token)
    mirid = str(values.get("xms_mirid", "")).lower()
    suffix = (
        f"/resourcegroups/{PLATFORM_GROUP}/providers/microsoft.managedidentity"
        f"/userassignedidentities/{IDENTITIES[role]}"
    )
    checks = {
        "tenant": values.get("tid") == expected["tenant"],
        "principal": values.get("oid") == expected["principal"],
        "client": (values.get("appid") or values.get("azp")) == expected["client"],
        "identity": mirid
        == f"/subscriptions/{expected['subscription'].lower()}{suffix}",
        "account": account.get("id") == expected["subscription"]
        and account.get("tenantId") == expected["tenant"]
        and (account.get("user") or {}).get("type") == "servicePrincipal"
        and (account.get("user") or {}).get("name") == expected["client"],
    }
    failed = [name for name, ok in checks.items() if not ok]
    if failed:
        raise Refused("identidade Entra inesperada: " + ", ".join(failed))
    return f"PASS: {IDENTITIES[role]}"


HOST_STORAGE = {
    "AzureWebJobsStorage__accountName",
    "AzureWebJobsStorage__credential",
    "AzureWebJobsStorage__clientId",
}


# Linha que o Azure devolve quando não há regra de acesso configurada (capturada do LAB em 04/12/2026).
PLATFORM_DEFAULT_RULE = {"ipAddress": "Any", "action": "Allow", "priority": 2147483647}


def explicit_rules(rules: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Regras configuradas, sem a linha implícita "Allow all" que o Azure devolve quando não há nenhuma."""
    return [
        r
        for r in rules or []
        if {k: r.get(k) for k in PLATFORM_DEFAULT_RULE} != PLATFORM_DEFAULT_RULE
    ]


def access_restrictions(
    app: str,
    site: dict[str, Any],
    web: dict[str, Any],
    settings: dict[str, Any],
    expected: dict[str, Any],
) -> str:
    """Configuração efetiva antes da publicação (o GET do site não devolve siteConfig ao AzAPI nem é analisado pelo Trivy).

    Golden Path GitHub-hosted (PR #19): a consumer não tem acesso público (`publicNetworkAccess` Disabled, endpoint
    principal e SCM), como o site da Hosted Proof, e nenhuma regra de acesso configurada; a publicação é por ARM
    OneDeploy, sem rede até o SCM. Os dois apps exigem HTTPS, TLS 1.2, FTP e depuração remota desabilitados, SCM com
    regras próprias e host storage só por identidade: `AzureWebJobsStorage` ausente, credencial `managedidentity`,
    clientId e accountName iguais aos outputs Terraform do app. Os valores só são comparados, nunca impressos.
    """
    if (
        site.get("httpsOnly") is not True
        or web.get("minTlsVersion") != "1.2"
        or web.get("scmMinTlsVersion") != "1.2"
        or web.get("ftpsState") != "Disabled"
        or web.get("remoteDebuggingEnabled") is not False
    ):
        raise Refused(
            f"{app}: HTTPS, TLS 1.2, FTP ou depuração remota fora da baseline"
        )
    names = set(settings.get("names") or [])
    if (
        "AzureWebJobsStorage" in names
        or not HOST_STORAGE <= names
        or settings.get("credential") != "managedidentity"
        or not expected.get("client_id")
        or settings.get("clientId") != expected["client_id"]
        or not expected.get("account_name")
        or settings.get("accountName") != expected["account_name"]
    ):
        raise Refused(f"{app}: host storage fora da identidade gerenciada")
    if web.get("scmIpSecurityRestrictionsUseMain") is not False:
        raise Refused(f"{app}: SCM herda as restrições do endpoint principal")
    main = explicit_rules(web.get("ipSecurityRestrictions"))
    scm = explicit_rules(web.get("scmIpSecurityRestrictions"))
    if app == "consumer":
        if site.get("publicNetworkAccess") != "Disabled":
            raise Refused("consumer: acesso público habilitado")
        if main or scm:
            raise Refused(
                "consumer: regra de acesso configurada no endpoint principal ou no SCM"
            )
    return f"PASS: {app} publicNetworkAccess={site.get('publicNetworkAccess')}, regras principal={len(main)}, scm={len(scm)}"


def preflight_inputs(kind: str, environ: dict[str, str]) -> dict[str, Any]:
    """Entradas da plataforma e de capacidade, antes de qualquer autenticação.

    A rota de publicação não entra aqui: ela só pode ser testada com a infraestrutura aplicada.
    """
    subscription, subnet, platform, capacity = require(
        environ,
        "LAB_SUBSCRIPTION_ID",
        "WORKLOAD_SUBNET_ID",
        "PLATFORM_ACCEPTANCE_SHA256",
        "CAPACITY_ACCEPTANCE_SHA256",
    )
    result: dict[str, Any] = {"region": REGION, "resource_group": LAB_GROUP}
    for name, value in (("platform", platform), ("capacity", capacity)):
        if not SHA256.match(value):
            raise Refused(f"evidência de aceite {name} ausente ou inválida")
        result[f"{name}_acceptance"] = "PRESENT"
    if not subnet.lower().startswith(f"/subscriptions/{subscription.lower()}/"):
        raise Refused("subnet fora da assinatura do LAB")
    result["subnet"] = "SUBSCRIPTION_MATCH"
    result["verdict"] = "PASS"
    return result


def flex_python_313(runtimes: list[dict[str, Any]], now: datetime) -> bool:
    """Oferta Flex (FC1) Python 3.13 no formato do Azure CLI, sem fim de suporte vencido."""
    for item in runtimes:
        if not isinstance(item, dict) or item.get("name") != "python":
            continue
        sku = item.get("sku")
        if str(item.get("version")) != "3.13" or not isinstance(sku, dict):
            continue
        if sku.get("skuCode") != "FC1":
            continue
        end = item.get("endOfLifeDate")
        if end is None:
            return True
        return _end_of_life(str(end)) > now
    return False


# Resposta real de East US 2 (03/12/2026, CLI 2.88.0): Date JavaScript em UTC, p. ex.
# "Wed Oct 31 2029 00:00:00 GMT+0000 (Coordinated Universal Time)". Só UTC explícito é aceito.
JS_UTC_DATE = re.compile(
    r"[A-Z][a-z]{2} ([A-Z][a-z]{2} \d{2} \d{4} \d{2}:\d{2}:\d{2}) GMT\+0000 \(Coordinated Universal Time\)"
)


def _end_of_life(value: str) -> datetime:
    """endOfLifeDate em ISO 8601 com fuso ou no formato Date JavaScript UTC; qualquer outro reprova."""
    match = JS_UTC_DATE.fullmatch(value)
    if match:
        return datetime.strptime(match.group(1), "%b %d %Y %H:%M:%S").replace(
            tzinfo=UTC
        )
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as error:
        raise Refused("endOfLifeDate em formato não homologado") from error
    if parsed.tzinfo is None:
        raise Refused("endOfLifeDate sem fuso horário")
    return parsed


def preflight_cloud(
    providers: list[dict[str, Any]],
    group: dict[str, Any],
    runtimes: list[dict[str, Any]],
    now: datetime | None = None,
) -> dict[str, Any]:
    """Região, providers registrados e oferta Flex Python 3.13, somente com leituras."""
    states = {
        str(item.get("namespace")).lower(): item.get("state") for item in providers
    }
    pending = [name for name in PROVIDERS if states.get(name.lower()) != "Registered"]
    result = {
        "resource_group_region": group.get("location"),
        "providers_not_registered": pending,
        "flex_python_313": flex_python_313(runtimes, now or datetime.now(UTC)),
    }
    if group.get("name") != LAB_GROUP or group.get("location") != REGION:
        raise Refused("resource group do LAB ausente ou fora de " + REGION)
    if pending:
        raise Refused("resource providers não registrados: " + ", ".join(pending))
    if not result["flex_python_313"]:
        raise Refused("Flex Consumption sem Python 3.13 suportado em " + REGION)
    return result | {"verdict": "PASS"}


def tfvars(out: Path, environ: dict[str, str]) -> None:
    names = {
        "subscription_id": "LAB_SUBSCRIPTION_ID",
        "tenant_id": "LAB_TENANT_ID",
        "workload_subnet_id": "WORKLOAD_SUBNET_ID",
        "owner_email": "LAB_OWNER_EMAIL",
        "backend_client_id": "BACKEND_CLIENT_ID",
        "ingress_client_id": "INGRESS_CLIENT_ID",
        "web_client_id": "WEB_CLIENT_ID",
        "platform_acceptance_sha256": "PLATFORM_ACCEPTANCE_SHA256",
        "capacity_acceptance_sha256": "CAPACITY_ACCEPTANCE_SHA256",
    }
    values: dict[str, Any] = dict(
        zip(names, require(environ, *names.values()), strict=True)
    )
    descriptor = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as stream:
        json.dump(values, stream)


def context(environ: dict[str, str]) -> dict[str, str]:
    keys = {
        "repository": "GITHUB_REPOSITORY",
        "repository_id": "GITHUB_REPOSITORY_ID",
        "commit": "GITHUB_SHA",
        "workflow_ref": "GITHUB_WORKFLOW_REF",
        "run_id": "GITHUB_RUN_ID",
    }
    values = {name: environ.get(variable, "") for name, variable in keys.items()}
    if not all(values.values()):
        raise Refused("contexto do workflow incompleto")
    return values


def bound(
    kind: str, plan: Path, packages: Path, summary: Path, environ: dict[str, str]
) -> dict[str, Any]:
    """Tudo o que o plan aprovado vincula, recalculado a partir dos arquivos e do ambiente."""
    (account,) = require(environ, "TF_STATE_ACCOUNT")
    artifacts = {}
    if kind == "apply":
        for name in (*(f"{app}-release.zip" for app in APPS), *WEB_FILES):
            path = packages / name
            if not path.is_file():
                raise Refused("pacote de release ausente: " + name)
            artifacts[path.name] = sha256(path)
    return {
        "terraform_version": TERRAFORM_VERSION,
        "lock_sha256": sha256(LAB / ".terraform.lock.hcl"),
        "requirements_sha256": {
            app: sha256(ROOT / "functions" / app / "requirements.lock") for app in APPS
        },
        "backend": {
            "account_sha256": text_sha256(account),
            "container": BACKEND_CONTAINER,
            "key": BACKEND_KEY,
        },
        "plan_sha256": sha256(plan),
        "packages_sha256": artifacts,
        "summary_sha256": sha256(summary),
    }


def manifest(
    kind: str,
    plan: Path,
    packages: Path,
    summary: Path,
    environ: dict[str, str],
    now: datetime,
) -> dict[str, Any]:
    if kind not in KINDS:
        raise Refused("tipo de plan desconhecido")
    return {
        "schema": 2,
        **context(environ),
        "plan_run_attempt": environ.get("GITHUB_RUN_ATTEMPT", ""),
        "kind": kind,
        "created_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        **bound(kind, plan, packages, summary, environ),
    }


def verify(
    record: dict[str, Any],
    kind: str,
    plan: Path,
    packages: Path,
    summary: Path,
    environ: dict[str, str],
    now: datetime,
) -> str:
    """O apply aceita somente o plan revisado desta execução, deste commit, desta toolchain e deste backend."""
    if record.get("schema") != 2 or record.get("kind") != kind:
        raise Refused("manifest de outro tipo de plan")
    for name, value in context(environ).items():
        if record.get(name) != value:
            raise Refused("manifest de outra execução, commit ou workflow: " + name)
    for name, value in bound(kind, plan, packages, summary, environ).items():
        if record.get(name) != value:
            raise Refused("integridade divergente: " + name)
    created = utc(record["created_at"])
    if not created <= now <= created + MAX_PLAN_AGE:
        raise Refused("plan expirado: gere novo plan e nova revisão")
    return "PASS: plan " + str(record["plan_sha256"])


def masked(value: str) -> str:
    """Repositório público: tenant, assinatura e principals nunca aparecem no resumo."""
    return UUID.sub("<uuid>", value)


def changes(show: dict[str, Any]) -> list[tuple[str, str, list[str]]]:
    rows = []
    for item in show.get("resource_changes", []):
        actions = item["change"]["actions"]
        if actions in (["no-op"], ["read"]):
            continue
        rows.append((item["address"], item["type"], actions))
    return rows


def plan_diff(show: dict[str, Any], comparison: str) -> str:
    """Extrai somente metadados do plan JSON para o log público."""
    headings = {
        "live": "Terraform plan com refresh",
        "state": "Terraform plan sem refresh (comparação com o state persistido)",
    }
    # Dentro do body dinâmico do AzAPI, só chaves do contrato ARM do LAB são
    # publicáveis. Em mapas arbitrários (tags, app settings), publique o campo pai.
    arm_fields = {
        "kind",
        "properties",
        "defaultHostName",
        "defaultHostname",
        "allowConfigFileUpdates",
        "stagingEnvironmentPolicy",
        "sku",
        "tier",
        "serverFarmId",
        "httpsOnly",
        "clientCertEnabled",
        "publicNetworkAccess",
        "virtualNetworkSubnetId",
        "functionAppConfig",
        "deployment",
        "storage",
        "type",
        "value",
        "authentication",
        "userAssignedIdentityResourceId",
        "runtime",
        "name",
        "version",
        "scaleAndConcurrency",
        "maximumInstanceCount",
        "instanceMemoryMB",
        "siteConfig",
        "minTlsVersion",
        "scmMinTlsVersion",
        "ftpsState",
        "remoteDebuggingEnabled",
        "scmIpSecurityRestrictionsUseMain",
        "appSettings",
        "ipSecurityRestrictionsDefaultAction",
        "scmIpSecurityRestrictionsDefaultAction",
        "scmIpSecurityRestrictions",
        "allow",
        "platform",
        "enabled",
        "globalValidation",
        "requireAuthentication",
        "unauthenticatedClientAction",
        "httpSettings",
        "requireHttps",
        "login",
        "tokenStore",
        "identityProviders",
        "azureActiveDirectory",
        "registration",
        "clientId",
        "openIdIssuer",
        "validation",
        "allowedAudiences",
        "defaultAuthorizationPolicy",
        "allowedPrincipals",
        "identities",
    }
    missing = object()
    action_names = {"create", "update", "delete", "read", "no-op", "forget"}

    def has_unknown(value: Any) -> bool:
        if isinstance(value, dict):
            return any(has_unknown(item) for item in value.values())
        if isinstance(value, list):
            return any(has_unknown(item) for item in value)
        return value is True

    def paths(
        before: Any, after: Any, unknown: Any, path: str = ""
    ) -> list[tuple[str, str]]:
        if unknown is True:
            return [(path or "(recurso)", "desconhecido até o apply")]
        if (
            before is not missing
            and after is not missing
            and before == after
            and not has_unknown(unknown)
        ):
            return []
        if (
            path in ("body", "output")
            or path.startswith(("body.", "output."))
            or not path
        ):
            old = before if isinstance(before, dict) else {}
            new = after if isinstance(after, dict) else {}
            pending = unknown if isinstance(unknown, dict) else {}
            if keys := old.keys() | new.keys() | pending.keys():
                found = []
                for key in sorted(keys):
                    if (path and key not in arm_fields) or not re.fullmatch(
                        r"[A-Za-z_][A-Za-z_0-9]*", key
                    ):
                        if old.get(key, missing) != new.get(
                            key, missing
                        ) or has_unknown(pending.get(key)):
                            marker = (path or "(atributo)", "mudança em chave omitida")
                            if marker not in found:
                                found.append(marker)
                        continue
                    child = f"{path}.{key}" if path else key
                    found.extend(
                        paths(
                            old.get(key, missing),
                            new.get(key, missing),
                            pending.get(key),
                            child,
                        )
                    )
                return found
        status = "mudança de valor"
        if has_unknown(unknown):
            status = "mudança com valor parcialmente desconhecido"
        elif (
            path == "body.properties.serverFarmId"
            and isinstance(before, str)
            and isinstance(after, str)
        ):
            old_id = before.split("/")
            new_id = after.split("/")
            if before.casefold() == after.casefold():
                segments = (
                    "",
                    "subscriptions",
                    "assinatura",
                    "resourceGroups",
                    "grupo",
                    "providers",
                    "namespace",
                    "tipo",
                    "nome",
                )
                if len(old_id) == len(new_id) == len(segments):
                    static = {
                        "resourceGroups",
                        "resourcegroups",
                        "Microsoft.Web",
                        "microsoft.web",
                        "serverfarms",
                        "serverFarms",
                        "ServerFarms",
                    }
                    differences = ", ".join(
                        f"{old} → {new}"
                        if index in (3, 6, 7) and {old, new} <= static
                        else label
                        for index, (label, old, new) in enumerate(
                            zip(segments, old_id, new_id, strict=True)
                        )
                        if old != new
                    )
                    status = f"mesmo ID ARM, diferença de maiúsculas/minúsculas em {differences}"
                else:
                    status = "mesmo ID ARM, diferença de maiúsculas/minúsculas"
            else:
                status = "IDs distintos após comparação sem distinção de maiúsculas/minúsculas"
        return [(path or "(recurso)", status)]

    def actions(change: dict[str, Any]) -> str:
        return ", ".join(
            action if action in action_names else "(outra)"
            for action in change["actions"]
        )

    lines = [
        f"### {headings[comparison]}",
        "",
        "| Origem | Endereço | Ação | Atributo | Estado do valor |",
        "| --- | --- | --- | --- | --- |",
    ]
    for section, label in (
        ("resource_drift", "State persistido → leitura do provider"),
        ("resource_changes", "Plano → configuração"),
    ):
        for item in show.get(section, []):
            change = item["change"]
            if change["actions"] == ["no-op"]:
                continue
            address = re.sub(r'\["(?:[^"\\]|\\.)*"\]', '["…"]', item["address"])
            if not re.fullmatch(r'[A-Za-z0-9_.\[\]"…-]+', address):
                address = "(endereço omitido)"
            # Estes índices são literais na configuração do LAB.
            if item.get("index") in ("scm", "ftp", "metadata", "reader", *APPS):
                address = address.replace('["…"]', f'["{item["index"]}"]', 1)
            changed = paths(
                change.get("before"), change.get("after"), change.get("after_unknown")
            )
            for path, status in changed or [
                ("—", "sem diferença de valor renderizável")
            ]:
                lines.append(
                    f"| {label} | `{address}` | {actions(change)} | `{path}` | {status} |"
                )
    for name, change in sorted(show.get("output_changes", {}).items()):
        if change["actions"] != ["no-op"]:
            name = (
                name if re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", name) else "(omitido)"
            )
            status = (
                "desconhecido até o apply"
                if has_unknown(change.get("after_unknown"))
                else "mudança de valor"
            )
            lines.append(
                f"| Output | `output.{name}` | {actions(change)} | — | {status} |"
            )
    if len(lines) == 4:
        lines.append("| — | — | — | — | Sem diferenças reportadas |")
    return "\n".join(lines) + "\n"


UNKNOWN = "(conhecido somente após o apply)"


def rbac_details(show: dict[str, Any]) -> list[str]:
    """Concessões RBAC e Cosmos DB criadas ou alteradas; role fora da allowlist reprova o plan."""
    lines: list[str] = []
    for item in show.get("resource_changes", []):
        change = item["change"]
        kind = item["type"]
        if kind not in {
            "azurerm_role_assignment",
            "azurerm_cosmosdb_sql_role_assignment",
        } or not {"create", "update"} & set(change["actions"]):
            continue
        after = change.get("after") or {}
        unknown = change.get("after_unknown") or {}
        scope = UNKNOWN if unknown.get("scope") else masked(str(after.get("scope")))
        if scope != UNKNOWN and f"/resourcegroups/{LAB_GROUP}/" not in scope.lower():
            raise Refused(f"{item['address']}: concessão fora do resource group do LAB")
        if kind == "azurerm_role_assignment":
            role = after.get("role_definition_name")
            if role not in ALLOWED_ROLES:
                raise Refused(f"{item['address']}: role fora da allowlist do LAB")
        else:
            role = "Cosmos DB SQL custom role do LAB"
        lines.append(f"| `{item['address']}` | {role} | `{scope}` |")
    if not lines:
        return []
    return [
        "",
        "### Concessões RBAC",
        "",
        "| Recurso | Role | Escopo |",
        "| --- | --- | --- |",
        *lines,
    ]


def summarize(show: dict[str, Any], kind: str) -> str:
    """Resumo publicável: endereços, tipos, ações e concessões RBAC, recusando planos fora do tipo aprovado."""
    rows = changes(show)
    actions = [action for _, _, item in rows for action in item]
    counts = {name: actions.count(name) for name in ("create", "update", "delete")}
    blocked = [
        f"{entry['address']} ({', '.join(entry['change']['actions'])}"
        + (f"; {entry['action_reason']}" if entry.get("action_reason") else "")
        + ")"
        for entry in show.get("resource_changes", [])
        if kind == "apply" and "delete" in entry["change"]["actions"]
    ]
    if blocked:
        # Endereço, ações e action_reason já são públicos no resumo; nenhum valor de atributo é exposto.
        raise Refused(
            "plan de deploy com exclusão ou substituição: use o cleanup: "
            + "; ".join(blocked)
        )
    if kind == "destroy" and (
        not rows or any(item != ["delete"] for _, _, item in rows)
    ):
        unexpected = ", ".join(
            f"{address} ({', '.join(item)})"
            for address, _, item in rows
            if item != ["delete"]
        )
        raise Refused(
            f"destroy plan contém ações além de delete: {unexpected}"
            if unexpected
            else "destroy plan vazio: confira o inventário do state"
        )
    lines = [
        f"### Terraform plan ({kind})",
        f"{counts['create']} to add, {counts['update']} to change, {counts['delete']} to destroy.",
        "",
        "| Recurso | Tipo | Ações |",
        "| --- | --- | --- |",
    ]
    lines += [
        f"| `{address}` | {kind_} | {', '.join(item)} |"
        for address, kind_, item in rows
    ]
    lines += rbac_details(show)
    return "\n".join(lines) + "\n"


def inventory(state: dict[str, Any]) -> list[str]:
    root = state.get("values", {}).get("root_module", {})
    pending = [root]
    found = []
    while pending:
        module = pending.pop()
        found += [
            r["address"] for r in module.get("resources", []) if r["mode"] == "managed"
        ]
        pending += module.get("child_modules", [])
    return sorted(found)


SMART_GROUP = "Application Insights Smart Detection"
# Receivers do action group criado pelo Azure: Monitoring Contributor e Monitoring Reader, sem e-mail ou webhook.
SMART_ROLES = {
    "749f88d5-cbae-40b8-bcfc-e573ddc772fa",
    "43d0d8ad-25c7-4714-9337-8ba259a9fe05",
}


def described(resource_id: str) -> str:
    """Tipo e nome de um ID ARM para diagnóstico, sem assinatura nem UUIDs."""
    _, _, provider = resource_id.partition("/providers/")
    parts = provider.split("/")
    kind = "/".join([parts[0], *parts[1::2]]) if len(parts) > 2 else "?"
    return f"{kind}/{masked(parts[-1]) if len(parts) > 2 else '?'}"


def alert_ids(plan: dict[str, Any]) -> tuple[str, str, str]:
    """Application Insights do destroy plan aprovado e os IDs da regra e do action group que o Azure deriva dele."""
    (component,) = [
        item["change"]["before"]["id"]
        for item in plan.get("resource_changes", [])
        if item["address"] == "module.monitoring.azurerm_application_insights.this"
        and item["change"]["actions"] == ["delete"]
    ] or [""]
    parts = component.split("/")
    if len(parts) != 9 or parts[4].lower() != LAB_GROUP.lower():
        raise Refused(
            "alertas gerados: Application Insights do LAB ausente do destroy plan"
        )
    group = "/".join(parts[:5])
    return (
        component,
        f"{group}/providers/Microsoft.AlertsManagement/smartDetectorAlertRules/Failure Anomalies - {parts[8]}",
        f"{group}/providers/Microsoft.Insights/actionGroups/{SMART_GROUP}",
    )


# Códigos ARM que comprovam inexistência na leitura direta; qualquer outro (autorização, throttling, 5xx) recusa.
NOT_FOUND_CODES = {"ResourceNotFound", "NotFound"}
AZ_ERROR_CODE = re.compile(r"^(?:ERROR: \((\w+)\)|Code: (\w+)$)", re.MULTILINE)
Runner = Callable[..., "subprocess.CompletedProcess[str]"]


def read_resource(resource_id: str, run: Runner | None = None) -> dict[str, Any] | None:
    """Leitura direta de um ID ARM, uma vez, sem retry: o corpo, ou None somente com código NotFound do Azure.

    Saída do az sem código, com código ambíguo ou diferente de NotFound, ou corpo de outro ID recusa. A mensagem
    publica só tipo, nome sanitizado, exit e código, nunca o stderr do az.
    """
    read = (run or subprocess.run)(
        [
            "az",
            "resource",
            "show",
            "--ids",
            resource_id,
            "--output",
            "json",
            "--only-show-errors",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if read.returncode != 0:
        codes = {a or b for a, b in AZ_ERROR_CODE.findall(read.stderr or "")}
        if codes and codes <= NOT_FOUND_CODES:
            return None
        code = ",".join(sorted(codes)) if codes else "sem código"
        raise Refused(
            f"leitura direta de {described(resource_id)} falhou (exit {read.returncode}, código {code})"
        )
    try:
        body = json.loads(read.stdout)
    except json.JSONDecodeError:
        body = None
    if (
        not isinstance(body, dict)
        or str(body.get("id", "")).lower() != resource_id.lower()
    ):
        raise Refused(f"leitura direta de {described(resource_id)}: resposta inválida")
    return body


def alerts_inventory(
    plan: dict[str, Any], resources: list[str], run: Runner | None = None
) -> tuple[dict[str, Any], list[str]]:
    """Lê diretamente cada ID listado no RG: corpos da regra e do action group esperados (por ID exato) e ausentes."""
    _, rule_id, group_id = alert_ids(plan)
    keys = {rule_id.lower(): "rule", group_id.lower(): "group"}
    if len({item.lower() for item in resources}) != len(resources):
        raise Refused("alertas gerados: inventário do RG com IDs duplicados")
    found: dict[str, Any] = {"rule": None, "group": None}
    absent = []
    for item in resources:
        body = read_resource(item, run)
        if body is None:
            absent.append(item)
        elif item.lower() in keys:
            found[keys[item.lower()]] = body
    return found, absent


def confirm_removed(
    plan: dict[str, Any], resources: list[str], run: Runner | None = None
) -> None:
    """Reconciliação final: os dois IDs esperados são lidos diretamente e precisam devolver NotFound, listados ou não;
    o restante do RG segue o mesmo critério da primeira passada."""
    _, rule_id, group_id = alert_ids(plan)
    remaining = [
        described(item)
        for item in (rule_id, group_id)
        if read_resource(item, run) is not None
    ]
    if remaining:
        raise Refused(
            "alertas gerados ainda existem após a remoção: " + "; ".join(remaining)
        )
    found, absent = alerts_inventory(plan, resources, run)
    if generated_alerts(plan, resources, found, absent):
        raise Refused("alertas gerados: leitura divergente na reconciliação final")


def generated_alerts(
    plan: dict[str, Any],
    resources: list[str],
    found: dict[str, Any],
    absent: list[str] | tuple[str, ...] = (),
) -> list[str]:
    """Regra Failure Anomalies e action group que o Azure cria fora do state, removidos depois do destroy.

    IDs determinísticos a partir do Application Insights do destroy plan aprovado; só no RG do LAB. Correspondência
    exata quando presentes: a regra referencia só este action group, e o action group tem exatamente os dois
    receivers de role gerados pelo Azure. Qualquer outro recurso no RG ou divergência recusa (fail-closed).
    Limitação: a ci-deploy não enxerga referências ao action group fora do RG do LAB; por isso estes recursos são
    exclusivos do LAB e não podem ter consumidores externos. Retorna os IDs a
    excluir, regra antes do action group; os ausentes (NotFound) ficam de fora.

    O `az resource list` é um índice do ARM: logo após o destroy ainda pode listar recursos cuja exclusão
    assíncrona o Terraform já concluiu (Cleanup 47459992623: Cosmos DB `Succeeded` no ARM 16 s depois do
    inventário). Só é desconsiderado o ID que está entre as exclusões do destroy plan aprovado E que a leitura
    direta (`absent`, NotFound em `az resource show`) comprova inexistente. Qualquer outro recusa, com tipo e nome.
    """
    component, rule_id, group_id = alert_ids(plan)
    expected = {rule_id.lower(), group_id.lower()}
    destroyed = {
        str((item["change"].get("before") or {}).get("id", "")).lower()
        for item in plan.get("resource_changes", [])
        if item["change"]["actions"] == ["delete"]
    }
    gone = {item.lower() for item in absent} & destroyed
    unexpected = sorted(
        f"{described(item)} ({'ainda existe após o destroy' if item.lower() in destroyed else 'fora do destroy plan'})"
        for item in resources
        if item.lower() not in expected and item.lower() not in gone
    )
    if unexpected:
        raise Refused(
            f"alertas gerados: {len(unexpected)} outro(s) recurso(s) no RG do LAB (reconciliação humana): "
            + "; ".join(unexpected)
        )
    targets = []
    rule = found.get("rule")
    if rule is not None:
        properties = rule.get("properties") or {}
        groups = [
            item.lower()
            for item in (properties.get("actionGroups") or {}).get("groupIds") or []
        ]
        if (
            str(rule.get("id", "")).lower() != rule_id.lower()
            or [item.lower() for item in properties.get("scope") or []]
            != [component.lower()]
            or (properties.get("detector") or {}).get("id")
            != "FailureAnomaliesDetector"
            or groups != [group_id.lower()]
        ):
            raise Refused("alertas gerados: regra Failure Anomalies divergente")
        targets.append(rule_id)
    action = found.get("group")
    if action is not None:
        properties = action.get("properties") or {}
        receivers = {
            key: value
            for key, value in properties.items()
            if key.endswith("Receivers") and value
        }
        roles = sorted(
            str(item.get("roleId")) for item in receivers.pop("armRoleReceivers", [])
        )
        if (
            str(action.get("id", "")).lower() != group_id.lower()
            or action.get("tags")
            or receivers
            or roles != sorted(SMART_ROLES)
        ):
            raise Refused(
                "alertas gerados: action group divergente do criado pelo Azure"
            )
        targets.append(group_id)
    return targets


def has_insights(plan: dict[str, Any]) -> bool:
    """Um Cleanup parcial anterior pode já ter excluído o Application Insights. A reconciliação ainda exige o RG vazio."""
    return any(
        item["address"] == "module.monitoring.azurerm_application_insights.this"
        for item in plan.get("resource_changes", [])
    )


SITE_TYPE = "Microsoft.Web/staticSites"
SITE_API = "2024-11-01"


def remove_site(
    plan: dict[str, Any],
    subscription: str,
    run: Runner | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> str:
    """Exclui a Static Web App do destroy plan aprovado e espera o NotFound da leitura direta, por até 15 min.

    O AzAPI acompanha a exclusão em um endereço da assinatura, que a ci-deploy não lê (403 no Cleanup 47952311570).
    Com o site já ausente, o DELETE do plan salvo recebe 204 ou 404, e o provider conclui sem essa consulta.
    """
    sites = [
        item
        for item in plan.get("resource_changes", [])
        if item["address"] == "azapi_resource.web"
        or str((item["change"].get("before") or {}).get("type", "")).startswith(
            SITE_TYPE
        )
    ]
    if not sites:
        return "Static Web App fora do destroy plan: nada a excluir."
    before = sites[0]["change"].get("before") or {}
    name, target = str(before.get("name")), str(before.get("id"))
    if (
        len(sites) != 1
        or sites[0]["address"] != "azapi_resource.web"
        or sites[0]["change"]["actions"] != ["delete"]
        or before.get("type") != f"{SITE_TYPE}@{SITE_API}"
        or not re.fullmatch(r"[0-9a-f-]{36}", subscription)
        or not re.fullmatch(r"ecelaz001-[0-9a-f]+-web", name)
        or target
        != f"/subscriptions/{subscription}/resourceGroups/{LAB_GROUP}/providers/{SITE_TYPE}/{name}"
    ):
        raise Refused("Static Web App do destroy plan fora do escopo do LAB")
    if read_resource(target, run) is None:
        return "Static Web App já ausente (NotFound na leitura direta)."
    # az rest envia só o DELETE e não acompanha a operação.
    request = (run or subprocess.run)(
        [
            "az",
            "rest",
            "--method",
            "delete",
            "--url",
            f"https://management.azure.com{target}?api-version={SITE_API}",
            "--output",
            "none",
            "--only-show-errors",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if request.returncode != 0:
        raise Refused(
            f"exclusão da Static Web App recusada (exit {request.returncode})"
        )
    for _ in range(60):
        sleep(15)
        if read_resource(target, run) is None:
            return "Static Web App excluída (NotFound na leitura direta)."
    raise Refused("Static Web App ainda existe após o prazo de exclusão")


def residuals(
    resources: list[dict[str, Any]], run: Runner | None = None
) -> dict[str, Any]:
    """Recursos remanescentes no resource group do LAB; resíduo exige reconciliação humana.

    O índice do ARM pode listar um recurso já excluído (Static Web App, mais de 7 min em 08/12/2026). Só o NotFound da
    leitura direta o desconsidera. Qualquer outro erro, inclusive 403, recusa.
    """
    names: list[str] = []
    absent: list[str] = []
    for item in resources:
        name = f"{item.get('type')}/{masked(str(item.get('name')))}"
        (absent if read_resource(str(item["id"]), run) is None else names).append(name)
    return {
        "residuals": sorted(names),
        "listed_but_absent": sorted(absent),
        "verdict": "FAIL" if names else "PASS",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    install = sub.add_parser("install-terraform")
    install.add_argument("--prefix", type=Path, required=True)
    install.add_argument("--cache", type=Path, required=True)
    token = sub.add_parser("oidc-token")
    token.add_argument("--out", type=Path, required=True)
    who = sub.add_parser("identity")
    who.add_argument("--role", choices=sorted(IDENTITIES), required=True)
    who.add_argument("--account", type=Path, required=True)
    access = sub.add_parser("access-check")
    access.add_argument("--app", choices=APPS, required=True)
    access.add_argument("--site", type=Path, required=True)
    access.add_argument("--web", type=Path, required=True)
    access.add_argument("--settings", type=Path, required=True)
    access.add_argument("--expected", type=Path, required=True)
    inputs = sub.add_parser("preflight-inputs")
    inputs.add_argument("--kind", choices=KINDS, required=True)
    cloud = sub.add_parser("preflight-cloud")
    cloud.add_argument("--providers", type=Path, required=True)
    cloud.add_argument("--group", type=Path, required=True)
    cloud.add_argument("--runtimes", type=Path, required=True)
    variables = sub.add_parser("tfvars")
    variables.add_argument("--out", type=Path, required=True)
    record = sub.add_parser("manifest")
    check = sub.add_parser("verify")
    for item in (record, check):
        item.add_argument("--kind", choices=KINDS, required=True)
        item.add_argument("--plan", type=Path, required=True)
        item.add_argument("--packages", type=Path, required=True)
        item.add_argument("--summary", type=Path, required=True)
    check.add_argument("--manifest", type=Path, required=True)
    summary = sub.add_parser("summarize")
    summary.add_argument("--kind", choices=KINDS, required=True)
    diff = sub.add_parser("plan-diff")
    diff.add_argument("--comparison", choices=("live", "state"), required=True)
    sub.add_parser("inventory")
    sub.add_parser("residuals")
    alerts = sub.add_parser("generated-alerts")
    alerts.add_argument("--plan", type=Path, required=True)
    alerts.add_argument("--resources", type=Path, required=True)
    alerts.add_argument("--final", action="store_true")
    sub.add_parser("remove-site").add_argument("--plan", type=Path, required=True)
    gone = sub.add_parser("confirm-absent")
    gone.add_argument("--id", required=True)
    args = parser.parse_args(argv)
    environ, now = dict(os.environ), datetime.now(UTC)
    try:
        if args.command == "install-terraform":
            print(install_terraform(args.prefix, args.cache))
        elif args.command == "oidc-token":
            oidc_token(args.out, environ)
        elif args.command == "identity":
            tenant, subscription, client, principal = require(
                environ,
                "LAB_TENANT_ID",
                "LAB_SUBSCRIPTION_ID",
                "CI_CLIENT_ID",
                "CI_PRINCIPAL_ID",
            )
            expected = {
                "tenant": tenant,
                "subscription": subscription,
                "client": client,
                "principal": principal,
            }
            account = json.loads(args.account.read_text())
            print(identity(sys.stdin.read(), account, args.role, expected))
        elif args.command == "access-check":
            print(
                access_restrictions(
                    args.app,
                    json.loads(args.site.read_text()),
                    json.loads(args.web.read_text()),
                    json.loads(args.settings.read_text()),
                    json.loads(args.expected.read_text())[args.app],
                )
            )
        elif args.command == "preflight-inputs":
            print(json.dumps(preflight_inputs(args.kind, environ)))
        elif args.command == "preflight-cloud":
            print(
                json.dumps(
                    preflight_cloud(
                        json.loads(args.providers.read_text()),
                        json.loads(args.group.read_text()),
                        json.loads(args.runtimes.read_text()),
                    )
                )
            )
        elif args.command == "tfvars":
            tfvars(args.out, environ)
        elif args.command == "manifest":
            data = manifest(
                args.kind,
                args.plan,
                args.packages,
                args.summary,
                environ,
                now,
            )
            print(json.dumps(data, indent=1))
        elif args.command == "verify":
            print(
                verify(
                    json.loads(args.manifest.read_text()),
                    args.kind,
                    args.plan,
                    args.packages,
                    args.summary,
                    environ,
                    now,
                )
            )
        elif args.command == "summarize":
            print(summarize(json.load(sys.stdin), args.kind), end="")
        elif args.command == "plan-diff":
            print(plan_diff(json.load(sys.stdin), args.comparison), end="")
        elif args.command == "inventory":
            items = inventory(json.load(sys.stdin))
            print(
                json.dumps(
                    {"managed_resources": len(items), "addresses": items}, indent=1
                )
            )
        elif args.command == "generated-alerts":
            plan = json.loads(args.plan.read_text())
            resources = json.loads(args.resources.read_text())
            if not isinstance(resources, list) or not all(
                isinstance(item, str) for item in resources
            ):
                raise Refused("alertas gerados: inventário do RG inválido")
            if not has_insights(plan):
                print(
                    "Application Insights fora do destroy plan: alertas conferidos só na reconciliação.",
                    file=sys.stderr,
                )
            elif args.final:
                confirm_removed(plan, resources)
            else:
                for target in generated_alerts(
                    plan, resources, *alerts_inventory(plan, resources)
                ):
                    print(target)
        elif args.command == "remove-site":
            (subscription,) = require(environ, "ARM_SUBSCRIPTION_ID")
            print(remove_site(json.loads(args.plan.read_text()), subscription))
        elif args.command == "confirm-absent":
            if read_resource(args.id) is not None:
                raise Refused(f"{described(args.id)} continua existindo")
        elif args.command == "residuals":
            found = residuals(json.load(sys.stdin))
            print(json.dumps(found, indent=1))
            if found["residuals"]:
                raise Refused(
                    "recursos residuais do LAB: reconciliação humana obrigatória"
                )
    except Refused as error:
        print("REFUSED: " + str(error), file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
