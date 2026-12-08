"""Controles dos jobs autenticados: identidade, preflight, gate OneDeploy, saved plan e resumo sanitizado."""

import base64
import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import pipeline

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "azure-responses"

TENANT = "11111111-1111-1111-1111-111111111111"
SUBSCRIPTION = "22222222-2222-2222-2222-222222222222"
CLIENT = "33333333-3333-3333-3333-333333333333"
PRINCIPAL = "44444444-4444-4444-4444-444444444444"
NOW = datetime(2026, 12, 2, 15, 0, tzinfo=UTC)
ENV = {
    "GITHUB_REPOSITORY": "RnN90/ecel-azure-001-serverless-logistics",
    "GITHUB_REPOSITORY_ID": "1",
    "GITHUB_SHA": "a" * 40,
    "GITHUB_WORKFLOW_REF": "RnN90/ecel-azure-001-serverless-logistics/.github/workflows/deploy.yml@refs/heads/main",
    "GITHUB_RUN_ID": "42",
    "GITHUB_RUN_ATTEMPT": "1",
    "TF_STATE_ACCOUNT": "stecelfedexample",
}
EXPECTED = {
    "tenant": TENANT,
    "subscription": SUBSCRIPTION,
    "client": CLIENT,
    "principal": PRINCIPAL,
}
MIRID = (
    f"/subscriptions/{SUBSCRIPTION}/resourcegroups/rg-ecel-azure001-platform"
    "/providers/Microsoft.ManagedIdentity/userAssignedIdentities/id-ecel-azure001-ci-plan"
)


def token(**overrides: str) -> str:
    claims = {
        "tid": TENANT,
        "oid": PRINCIPAL,
        "appid": CLIENT,
        "xms_mirid": MIRID,
    } | overrides
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=")
    return f"header.{payload.decode()}.signature"


def account(**overrides: Any) -> dict[str, Any]:
    value = {
        "id": SUBSCRIPTION,
        "tenantId": TENANT,
        "user": {"type": "servicePrincipal", "name": CLIENT},
    }
    return value | overrides


def change(address: str, actions: list[str], **after: Any) -> dict[str, Any]:
    kind = address.split(".")[-2]
    return {
        "address": address,
        "type": kind,
        "change": {"actions": actions, "after": after, "after_unknown": {}},
    }


def test_identity_requires_exact_managed_identity_tenant_and_subscription() -> None:
    assert pipeline.identity(token(), account(), "plan", EXPECTED).startswith("PASS")
    for bad_token, bad_account, role in (
        (token(tid=SUBSCRIPTION), account(), "plan"),
        (token(oid=CLIENT), account(), "plan"),
        (token(appid=PRINCIPAL), account(), "plan"),
        (token(xms_mirid=MIRID.replace("ci-plan", "ci-deploy")), account(), "plan"),
        (token(), account(), "deploy"),
        (token(), account(id=TENANT), "plan"),
        (token(), account(user={"type": "user", "name": CLIENT}), "plan"),
        ("not-a-jwt", account(), "plan"),
    ):
        with pytest.raises(pipeline.Refused):
            pipeline.identity(bad_token, bad_account, role, EXPECTED)


def test_preflight_inputs_requires_platform_and_capacity_not_route() -> None:
    environ = {
        "LAB_SUBSCRIPTION_ID": SUBSCRIPTION,
        "WORKLOAD_SUBNET_ID": f"/subscriptions/{SUBSCRIPTION}/resourceGroups/net/providers/Microsoft.Network/virtualNetworks/v/subnets/s",
        "PLATFORM_ACCEPTANCE_SHA256": "c" * 64,
        "CAPACITY_ACCEPTANCE_SHA256": "d" * 64,
    }
    assert pipeline.preflight_inputs("destroy", environ)["verdict"] == "PASS"
    # A rota de publicação depende da infraestrutura: não bloqueia o plan nem o apply de criação.
    assert "onedeploy_route" not in pipeline.preflight_inputs("apply", environ)
    routed = environ
    for name, value in (
        ("PLATFORM_ACCEPTANCE_SHA256", ""),
        ("CAPACITY_ACCEPTANCE_SHA256", "x" * 64),
        ("WORKLOAD_SUBNET_ID", "/subscriptions/other/subnets/s"),
    ):
        with pytest.raises(pipeline.Refused):
            pipeline.preflight_inputs("apply", routed | {name: value})


RUNTIMES = json.loads(
    (Path(__file__).parent / "fixtures/flex-runtimes-python.json").read_text()
)
RUNTIME_NOW = datetime(2026, 12, 2, tzinfo=UTC)


def test_preflight_cloud_checks_region_providers_and_flex_runtime() -> None:
    providers = [
        {"namespace": name, "state": "Registered"} for name in pipeline.PROVIDERS
    ]
    group = {"name": "rg-ecel-azure001-lab", "location": "eastus2"}
    assert (
        pipeline.preflight_cloud(providers, group, RUNTIMES, RUNTIME_NOW)["verdict"]
        == "PASS"
    )
    with pytest.raises(pipeline.Refused, match="Microsoft.Web"):
        pipeline.preflight_cloud(providers[:-1], group, RUNTIMES, RUNTIME_NOW)
    with pytest.raises(pipeline.Refused):
        pipeline.preflight_cloud(
            providers, group | {"location": "eastus"}, RUNTIMES, RUNTIME_NOW
        )
    with pytest.raises(pipeline.Refused):
        pipeline.preflight_cloud(providers, group, RUNTIMES[:1], RUNTIME_NOW)


@pytest.mark.parametrize(
    "change",
    [
        {"sku": {"skuCode": "Y1"}},
        {"name": "node"},
        {"version": "3.13.0"},
        {"sku": None},
        {"endOfLifeDate": "2026-11-30T00:00:00Z"},
    ],
)
def test_flex_runtime_contract_fails_closed(change: dict[str, object]) -> None:
    assert not pipeline.flex_python_313([RUNTIMES[1] | change], RUNTIME_NOW)


def test_flex_runtime_accepts_real_eastus2_response() -> None:
    """Resposta real de 03/12/2026 (CLI 2.88.0): endOfLifeDate como Date JavaScript em UTC."""
    real = json.loads(
        (
            Path(__file__).parent
            / "fixtures/flex-runtimes-python-eastus2-20261203.json"
        ).read_text()
    )
    assert pipeline.flex_python_313(real, RUNTIME_NOW)
    expired = datetime(2029, 10, 31, tzinfo=UTC)
    assert not pipeline.flex_python_313(real, expired)


def test_flex_runtime_rejects_unknown_date_format() -> None:
    for value in (
        "31/10/2029",
        "2029-10-31T00:00:00",
        "Wed Oct 31 2029 00:00:00 GMT-0300 (Brasilia Standard Time)",
        "Wed Oct 31 2029 00:00:00 GMT+0000",
    ):
        with pytest.raises(pipeline.Refused):
            pipeline.flex_python_313(
                [RUNTIMES[1] | {"endOfLifeDate": value}], RUNTIME_NOW
            )
    assert pipeline.flex_python_313(
        [RUNTIMES[1] | {"endOfLifeDate": None}], RUNTIME_NOW
    )


def bundle(tmp_path: Path) -> tuple[Path, Path, Path]:
    plan = tmp_path / "tfplan"
    plan.write_bytes(b"plan")
    summary = tmp_path / "summary.md"
    summary.write_text("### Terraform plan (apply)\n")
    for app in pipeline.APPS:
        (tmp_path / f"{app}-release.zip").write_bytes(app.encode())
    for name in pipeline.WEB_FILES:
        (tmp_path / name).write_bytes(name.encode())
    return plan, tmp_path, summary


def test_manifest_binds_run_commit_backend_dependencies_and_packages(
    tmp_path: Path,
) -> None:
    plan, packages, summary = bundle(tmp_path)
    record = pipeline.manifest("apply", plan, packages, summary, ENV, NOW)
    assert set(record["packages_sha256"]) == {
        "ingestion-release.zip",
        "consumer-release.zip",
        "query-release.zip",
        "web.zip",
        "web-manifest.json",
    }
    assert set(record["requirements_sha256"]) == set(pipeline.APPS)
    assert record["backend"]["key"] == "labs/azure-001/lab/terraform.tfstate"
    assert "stecelfedexample" not in json.dumps(record)
    later = NOW + timedelta(hours=1)
    assert pipeline.verify(
        record, "apply", plan, packages, summary, ENV, later
    ).startswith("PASS")

    for environ in (
        ENV | {"GITHUB_RUN_ID": "43"},
        ENV | {"GITHUB_SHA": "b" * 40},
        ENV | {"TF_STATE_ACCOUNT": "other"},
    ):
        with pytest.raises(pipeline.Refused):
            pipeline.verify(record, "apply", plan, packages, summary, environ, later)
    with pytest.raises(pipeline.Refused, match="expirado"):
        pipeline.verify(
            record, "apply", plan, packages, summary, ENV, NOW + timedelta(hours=5)
        )
    with pytest.raises(pipeline.Refused):
        pipeline.verify(record, "destroy", plan, packages, summary, ENV, later)
    for name in ("consumer-release.zip", "web-manifest.json"):
        original = (packages / name).read_bytes()
        (packages / name).write_bytes(b"tampered")
        with pytest.raises(pipeline.Refused, match="packages_sha256"):
            pipeline.verify(record, "apply", plan, packages, summary, ENV, later)
        (packages / name).write_bytes(original)


def test_destroy_manifest_does_not_require_packages(tmp_path: Path) -> None:
    plan = tmp_path / "tfplan"
    plan.write_bytes(b"plan")
    summary = tmp_path / "summary.md"
    summary.write_text("destroy\n")
    record = pipeline.manifest("destroy", plan, tmp_path, summary, ENV, NOW)
    assert record["packages_sha256"] == {}
    assert pipeline.verify(
        record, "destroy", plan, tmp_path, summary, ENV, NOW + timedelta(hours=3)
    )


def test_summarize_refuses_out_of_kind_plans() -> None:
    create = {
        "resource_changes": [
            change("module.transport.azurerm_eventgrid_topic.events", ["create"])
        ]
    }
    replace = {
        "resource_changes": [
            change("azurerm_api_management.gateway", ["delete", "create"])
        ]
    }
    delete = {
        "resource_changes": [change("azurerm_api_management.gateway", ["delete"])]
    }
    assert "1 to add" in pipeline.summarize(create, "apply")
    assert "1 to destroy" in pipeline.summarize(delete, "destroy")
    for show, kind in (
        (replace, "apply"),
        (create, "destroy"),
        ({}, "destroy"),
    ):
        with pytest.raises(pipeline.Refused):
            pipeline.summarize(show, kind)


def test_summarize_refusal_names_blocked_addresses_and_reason() -> None:
    tainted = change(
        "module.monitoring.azurerm_application_insights.this", ["delete", "create"]
    )
    tainted["action_reason"] = "replace_because_tainted"
    with pytest.raises(pipeline.Refused) as error:
        pipeline.summarize({"resource_changes": [tainted]}, "apply")
    message = str(error.value)
    assert (
        "module.monitoring.azurerm_application_insights.this (delete, create; replace_because_tainted)"
        in message
    )
    assert "<uuid>" not in message and SUBSCRIPTION not in message


def test_plan_diff_exposes_paths_without_plan_values_or_dynamic_keys() -> None:
    app = change("module.ingestion.azapi_resource.app", ["update"])
    app["change"].update(
        before={
            "body": {
                "properties": {
                    "serverFarmId": "/subscriptions/privateTenant/resourceGroups/privateGroup/providers/Microsoft.Web/serverFarms/privatePlan",
                    "siteConfig": {"minTlsVersion": "old", "opaqueKey": "old"},
                }
            },
            "protocols": ["https"],
            "tags": {"privateKey": "old"},
            "output": {"properties": {"defaultHostName": "old"}},
        },
        after={
            "body": {
                "properties": {
                    "serverFarmId": "/subscriptions/privateTenant/resourceGroups/privateGroup/providers/Microsoft.Web/serverfarms/privatePlan",
                    "siteConfig": {"minTlsVersion": "new", "opaqueKey": "new"},
                }
            },
            "protocols": ["https"],
            "tags": {"privateKey": "new"},
        },
        after_unknown={"output": True, "protocols": [False]},
    )
    refresh = change(
        'module.consumer.azapi_update_resource.basic_auth["opaqueIndex"]', ["update"]
    )
    refresh["change"].update(
        before={"body": {"properties": {"allow": True}}},
        after={"body": {"properties": {"allow": False}}},
    )
    output = {"actions": ["update"], "before": "old", "after": "new"}
    result = pipeline.plan_diff(
        {
            "resource_changes": [app],
            "resource_drift": [refresh],
            "output_changes": {"shipment_api": output},
        },
        "live",
    )
    assert "body.properties.siteConfig.minTlsVersion" in result
    assert "serverFarms → serverfarms" in result
    assert "leitura do provider" in result and "body.properties.allow" in result
    assert "`output` | desconhecido até o apply" in result
    assert "`tags` | mudança de valor" in result and "`output.shipment_api`" in result
    for value in (
        "old",
        "new",
        "privateKey",
        "opaqueKey",
        "opaqueIndex",
        "privatePlan",
        "privateTenant",
        "privateGroup",
        "protocols",
    ):
        assert value not in result


def test_summarize_publishes_rbac_grants_and_enforces_allowlist_and_scope() -> None:
    scope = f"/subscriptions/{SUBSCRIPTION}/resourceGroups/rg-ecel-azure001-lab/providers/Microsoft.ServiceBus/namespaces/n/queues/q"
    grant = change(
        "azurerm_role_assignment.receiver",
        ["create"],
        role_definition_name="Azure Service Bus Data Receiver",
        scope=scope,
    )
    text = pipeline.summarize({"resource_changes": [grant]}, "apply")
    assert "Azure Service Bus Data Receiver" in text
    assert SUBSCRIPTION not in text and "<uuid>" in text
    unknown = change(
        "azurerm_role_assignment.publisher",
        ["create"],
        role_definition_name="EventGrid Data Sender",
    )
    unknown["change"]["after_unknown"] = {"scope": True}
    assert "conhecido somente após o apply" in pipeline.summarize(
        {"resource_changes": [unknown]}, "apply"
    )
    for role, target in (
        ("Owner", scope),
        ("Contributor", scope),
        ("User Access Administrator", scope),
        ("Azure Service Bus Data Receiver", f"/subscriptions/{SUBSCRIPTION}"),
        (
            "Azure Service Bus Data Receiver",
            scope.replace("rg-ecel-azure001-lab", "rg-ecel-azure001-platform"),
        ),
    ):
        bad = change(
            "azurerm_role_assignment.x",
            ["create"],
            role_definition_name=role,
            scope=target,
        )
        with pytest.raises(pipeline.Refused):
            pipeline.summarize({"resource_changes": [bad]}, "apply")


def test_inventory_walks_nested_modules_and_residuals_fail_closed() -> None:
    state = {
        "values": {
            "root_module": {
                "resources": [
                    {"address": "azurerm_api_management.gateway", "mode": "managed"}
                ],
                "child_modules": [
                    {
                        "resources": [
                            {
                                "address": "module.consumer.azurerm_service_plan.flex",
                                "mode": "managed",
                            },
                            {"address": "module.consumer.data.x", "mode": "data"},
                        ]
                    }
                ],
            }
        }
    }
    assert pipeline.inventory(state) == [
        "azurerm_api_management.gateway",
        "module.consumer.azurerm_service_plan.flex",
    ]
    assert pipeline.inventory({}) == []
    assert pipeline.residuals([])["verdict"] == "PASS"


def test_tfvars_requires_every_input_and_is_private(tmp_path: Path) -> None:
    environ = {
        "LAB_SUBSCRIPTION_ID": SUBSCRIPTION,
        "LAB_TENANT_ID": TENANT,
        "WORKLOAD_SUBNET_ID": "/subscriptions/x/subnets/s",
        "LAB_OWNER_EMAIL": "owner@example.invalid",
        "BACKEND_CLIENT_ID": CLIENT,
        "INGRESS_CLIENT_ID": PRINCIPAL,
        "WEB_CLIENT_ID": PRINCIPAL,
        "PLATFORM_ACCEPTANCE_SHA256": "c" * 64,
        "CAPACITY_ACCEPTANCE_SHA256": "d" * 64,
    }
    out = tmp_path / "lab.tfvars.json"
    pipeline.tfvars(out, environ)
    assert out.stat().st_mode & 0o777 == 0o600
    written = json.loads(out.read_text())
    assert "workload_start_utc" not in written
    assert "runner_egress_ip" not in written
    with pytest.raises(pipeline.Refused, match="LAB_OWNER_EMAIL"):
        pipeline.tfvars(
            tmp_path / "other.json",
            environ | {"LAB_OWNER_EMAIL": ""},
        )


def test_main_returns_3_on_refusal(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("LAB_SUBSCRIPTION_ID", "WORKLOAD_SUBNET_ID"):
        monkeypatch.delenv(name, raising=False)
    assert pipeline.main(["preflight-inputs", "--kind", "apply"]) == 3
    assert "entradas ausentes" in capsys.readouterr().err


HOST = {
    "client_id": "00000000-0000-0000-0000-0000000000c1",
    "account_name": "ecelaz001xrt",
}
SETTINGS = {
    "names": sorted(pipeline.HOST_STORAGE | {"APPLICATIONINSIGHTS_CONNECTION_STRING"}),
    "credential": "managedidentity",
    "clientId": HOST["client_id"],
    "accountName": HOST["account_name"],
}
BASELINE = {
    "minTlsVersion": "1.2",
    "scmMinTlsVersion": "1.2",
    "ftpsState": "Disabled",
    "remoteDebuggingEnabled": False,
}


def effective(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text())


def test_real_consumer_config_after_apply_passes() -> None:
    """Configuração devolvida pelo Azure para a consumer do deploy 47394911674 (PR #19: PNA Disabled, sem regras)."""
    site, web = effective("consumer-site.json"), effective("consumer-web-config.json")
    assert site["publicNetworkAccess"] == "Disabled"
    assert pipeline.access_restrictions("consumer", site, web, SETTINGS, HOST) == (
        "PASS: consumer publicNetworkAccess=Disabled, regras principal=0, scm=0"
    )


def test_consumer_refuses_public_access_and_any_configured_rule() -> None:
    site, web = effective("consumer-site.json"), effective("consumer-web-config.json")
    runner = {
        "ipAddress": "203.0.113.10/32",
        "action": "Allow",
        "priority": 100,
        "name": "ci-runner-egress",
    }
    with pytest.raises(pipeline.Refused, match="acesso público"):
        pipeline.access_restrictions(
            "consumer", site | {"publicNetworkAccess": "Enabled"}, web, SETTINGS, HOST
        )
    for change in (
        {"scmIpSecurityRestrictions": [runner, *web["scmIpSecurityRestrictions"]]},
        {
            "ipSecurityRestrictions": [
                {"ipAddress": "0.0.0.0/0", "action": "Allow", "priority": 100}
            ]
        },
        {
            "scmIpSecurityRestrictions": [
                {"ipAddress": "Any", "action": "Allow", "priority": 100}
            ]
        },
    ):
        with pytest.raises(pipeline.Refused, match="regra de acesso"):
            pipeline.access_restrictions("consumer", site, web | change, SETTINGS, HOST)
    with pytest.raises(pipeline.Refused, match="herda"):
        pipeline.access_restrictions(
            "consumer",
            site,
            web | {"scmIpSecurityRestrictionsUseMain": True},
            SETTINGS,
            HOST,
        )


def test_site_baseline_and_identity_host_storage_are_required() -> None:
    """Controles do site que o Trivy não analisa e que o GET do AzAPI não devolve."""
    site = {"publicNetworkAccess": "Enabled", "httpsOnly": True}
    web = BASELINE | {"scmIpSecurityRestrictionsUseMain": False}
    assert pipeline.access_restrictions(
        "ingestion", site, web, SETTINGS, HOST
    ).startswith("PASS")
    for change in (
        {"minTlsVersion": "1.0"},
        {"scmMinTlsVersion": "1.1"},
        {"ftpsState": "AllAllowed"},
        {"remoteDebuggingEnabled": True},
    ):
        with pytest.raises(pipeline.Refused, match="baseline"):
            pipeline.access_restrictions(
                "ingestion", site, web | change, SETTINGS, HOST
            )
    with pytest.raises(pipeline.Refused, match="baseline"):
        pipeline.access_restrictions(
            "ingestion", site | {"httpsOnly": False}, web, SETTINGS, HOST
        )
    # Regressão do deploy 47227937507: AzureWebJobsStorage com chave ao lado das settings de identidade.
    names = SETTINGS["names"]
    for settings in (
        SETTINGS | {"names": [*names, "AzureWebJobsStorage"]},
        SETTINGS
        | {"names": [n for n in names if n != "AzureWebJobsStorage__clientId"]},
        SETTINGS | {"names": []},
        {},
        SETTINGS | {"credential": None},
        SETTINGS | {"credential": "connectionstring"},
        SETTINGS | {"clientId": "00000000-0000-0000-0000-0000000000ff"},
        SETTINGS | {"clientId": None},
        SETTINGS | {"accountName": "outraconta"},
        SETTINGS | {"accountName": None},
    ):
        with pytest.raises(pipeline.Refused, match="identidade") as refused:
            pipeline.access_restrictions("ingestion", site, web, settings, HOST)
        assert HOST["client_id"] not in str(refused.value)
        assert HOST["account_name"] not in str(refused.value)
    # Sem valores esperados (output ausente), recusa em vez de aceitar qualquer valor.
    for expected in ({}, {"client_id": None, "account_name": None}):
        with pytest.raises(pipeline.Refused, match="identidade"):
            pipeline.access_restrictions("ingestion", site, web, SETTINGS, expected)


SUB = "/subscriptions/00000000-0000-0000-0000-00000000000c"
LAB_RG = f"{SUB}/resourceGroups/rg-ecel-azure001-lab"
COMPONENT = f"{LAB_RG}/providers/Microsoft.Insights/components/ecelaz001-x-monitor"
RULE = (
    f"{LAB_RG}/providers/Microsoft.AlertsManagement/smartDetectorAlertRules/"
    "Failure Anomalies - ecelaz001-x-monitor"
)
GROUP = f"{LAB_RG}/providers/Microsoft.Insights/actionGroups/Application Insights Smart Detection"


def _destroy_plan(component: str = COMPONENT) -> dict[str, Any]:
    return {
        "resource_changes": [
            {
                "address": "module.monitoring.azurerm_application_insights.this",
                "change": {"actions": ["delete"], "before": {"id": component}},
            }
        ]
    }


def _found() -> dict[str, Any]:
    return {
        "rule": {
            "id": RULE.lower(),
            "properties": {
                "scope": [COMPONENT.lower()],
                "detector": {"id": "FailureAnomaliesDetector"},
                "actionGroups": {"groupIds": [GROUP.lower()]},
            },
        },
        "group": {
            "id": GROUP,
            "tags": None,
            "properties": {
                "emailReceivers": [],
                "webhookReceivers": [],
                "armRoleReceivers": [
                    {"roleId": role} for role in sorted(pipeline.SMART_ROLES)
                ],
            },
        },
    }


def test_generated_alerts_removes_rule_before_group_and_tolerates_absence() -> None:
    plan = _destroy_plan()
    assert pipeline.generated_alerts(plan, [RULE.lower(), GROUP], _found()) == [
        RULE,
        GROUP,
    ]
    # NotFound: já removidos (por exemplo, numa nova execução) não são alvo.
    assert pipeline.generated_alerts(plan, [GROUP], _found() | {"rule": None}) == [
        GROUP
    ]
    assert pipeline.generated_alerts(plan, [], {"rule": None, "group": None}) == []


def test_generated_alerts_fails_closed_on_divergence() -> None:
    plan = _destroy_plan()
    other = f"{LAB_RG}/providers/Microsoft.Storage/storageAccounts/x"
    with pytest.raises(pipeline.Refused, match=r"outro\(s\) recurso\(s\)"):
        pipeline.generated_alerts(plan, [RULE, GROUP, other], _found())
    with pytest.raises(pipeline.Refused, match="ausente"):
        pipeline.generated_alerts({"resource_changes": []}, [RULE], _found())
    with pytest.raises(pipeline.Refused, match="ausente"):
        outside = COMPONENT.replace("rg-ecel-azure001-lab", "rg-ecel-foundation")
        pipeline.generated_alerts(_destroy_plan(outside), [RULE], _found())
    mutations = [
        (
            "rule",
            {"scope": [f"{LAB_RG}/providers/Microsoft.Insights/components/other"]},
        ),
        ("rule", {"detector": {"id": "OtherDetector"}}),
        ("rule", {"actionGroups": {"groupIds": [f"{GROUP}-external"]}}),
        ("group", {"emailReceivers": [{"emailAddress": "x@example.invalid"}]}),
        ("group", {"armRoleReceivers": [{"roleId": "owner-role"}]}),
    ]
    for name, change in mutations:
        found = _found()
        found[name]["properties"] |= change
        with pytest.raises(pipeline.Refused, match="divergente"):
            pipeline.generated_alerts(plan, [RULE, GROUP], found)
    # Correspondência exata (revisão independente de 04/12/2026).
    exact = [
        ("rule", "lista de groupIds vazia", {"actionGroups": {"groupIds": []}}),
        ("rule", "sem actionGroups", {"actionGroups": None}),
        (
            "rule",
            "referência adicional",
            {"actionGroups": {"groupIds": [GROUP, f"{GROUP}-external"]}},
        ),
        ("group", "receivers vazios", {"armRoleReceivers": []}),
        (
            "group",
            "receiver esperado ausente",
            {"armRoleReceivers": [{"roleId": min(pipeline.SMART_ROLES)}]},
        ),
        (
            "group",
            "receiver duplicado",
            {
                "armRoleReceivers": [
                    {"roleId": r} for r in [*sorted(pipeline.SMART_ROLES)] * 2
                ]
            },
        ),
    ]
    for name, _case, change in exact:
        found = _found()
        found[name]["properties"] |= change
        with pytest.raises(pipeline.Refused, match="divergente"):
            pipeline.generated_alerts(plan, [RULE, GROUP], found)
    tagged = _found()
    tagged["group"]["tags"] = {"owner": "someone"}
    with pytest.raises(pipeline.Refused, match="divergente"):
        pipeline.generated_alerts(plan, [RULE, GROUP], tagged)


def test_generated_alerts_ignores_only_destroyed_and_confirmed_absent_ids() -> None:
    """Cleanup 47459992623: o índice do ARM ainda listava recurso já destruído pelo destroy plan."""
    cosmos = f"{LAB_RG}/providers/Microsoft.DocumentDB/databaseAccounts/ecelaz001-x-db"
    plan = _destroy_plan()
    plan["resource_changes"].append(
        {
            "address": "azurerm_cosmosdb_account.lab",
            "change": {"actions": ["delete"], "before": {"id": cosmos}},
        }
    )
    # No destroy plan e NotFound na leitura direta: entrada desatualizada do índice.
    assert pipeline.generated_alerts(
        plan, [RULE, GROUP, cosmos.lower()], _found(), [cosmos]
    ) == [RULE, GROUP]
    # No destroy plan, mas a leitura direta ainda o encontra: recusa e nomeia.
    with pytest.raises(
        pipeline.Refused,
        match=r"1 outro\(s\).*Microsoft\.DocumentDB/databaseAccounts/ecelaz001-x-db \(ainda existe após o destroy\)",
    ):
        pipeline.generated_alerts(plan, [RULE, GROUP, cosmos], _found())
    # NotFound não basta fora do destroy plan aprovado (sem allowlist por ausência).
    other = f"{LAB_RG}/providers/Microsoft.Storage/storageAccounts/x"
    with pytest.raises(
        pipeline.Refused,
        match=r"Microsoft\.Storage/storageAccounts/x \(fora do destroy plan\)",
    ):
        pipeline.generated_alerts(plan, [RULE, GROUP, other], _found(), [other])


def test_generated_alerts_refusal_is_sanitized() -> None:
    nested = f"{LAB_RG}/providers/Microsoft.Web/sites/app/slots/00000000-0000-0000-0000-000000000001"
    with pytest.raises(pipeline.Refused) as refused:
        pipeline.generated_alerts(_destroy_plan(), [nested], _found())
    message = str(refused.value)
    assert "Microsoft.Web/sites/slots/<uuid>" in message
    assert "/subscriptions/" not in message and "resourceGroups" not in message


def _az_error(code: str) -> tuple[int, str, str]:
    """Formato real do az CLI 2.93 para erros ARM (stderr)."""
    return (
        3 if code.endswith("NotFound") else 1,
        "",
        (
            f"ERROR: ({code}) The Resource '{SUB}/x' was not found or the client "
            f"'00000000-0000-0000-0000-00000000abcd' has no access.\nCode: {code}\nMessage: secret detail\n"
        ),
    )


NOT_FOUND = _az_error("ResourceNotFound")


def _runner(responses: dict[str, tuple[int, str, str]]) -> Any:
    calls: list[str] = []

    def run(command: list[str], **_: Any) -> Any:
        assert command[:4] == ["az", "resource", "show", "--ids"]
        calls.append(command[4])
        code, out, err = responses[command[4].lower()]
        return subprocess.CompletedProcess(command, code, out, err)

    run.calls = calls  # type: ignore[attr-defined]
    return run


def _body(
    resource_id: str, extra: dict[str, Any] | None = None
) -> tuple[int, str, str]:
    return 0, json.dumps({"id": resource_id, **(extra or {})}), ""


def test_read_resource_classifies_only_azure_not_found_codes() -> None:
    item = f"{LAB_RG}/providers/Microsoft.DocumentDB/databaseAccounts/ecelaz001-x-db"
    assert pipeline.read_resource(item, _runner({item.lower(): NOT_FOUND})) is None
    assert (
        pipeline.read_resource(item, _runner({item.lower(): _az_error("NotFound")}))
        is None
    )
    assert pipeline.read_resource(item, _runner({item.lower(): _body(item)})) == {
        "id": item
    }
    refusals = {
        "AuthorizationFailed": _az_error("AuthorizationFailed"),
        "ResourceGroupNotFound": _az_error("ResourceGroupNotFound"),
        "TooManyRequests": _az_error("TooManyRequests"),
        "sem código": (1, "", "ERROR: connection reset by peer"),
        # "not found" no texto não basta: vale só o código.
        "sem código ": (
            1,
            "",
            "ERROR: resource not found (ResourceNotFound mentioned in text)",
        ),
        "AuthorizationFailed,ResourceNotFound": (
            1,
            "",
            "ERROR: (ResourceNotFound) x\nCode: AuthorizationFailed\n",
        ),
    }
    for code, response in refusals.items():
        with pytest.raises(pipeline.Refused) as refused:
            pipeline.read_resource(item, _runner({item.lower(): response}))
        message = str(refused.value)
        assert f"código {code.strip()})" in message
        assert "Microsoft.DocumentDB/databaseAccounts/ecelaz001-x-db" in message
        # stderr do az nunca é publicado: sem assinatura, principal nem detalhe.
        for leaked in ("/subscriptions/", "abcd", "secret detail", "client"):
            assert leaked not in message


def test_read_resource_refuses_invalid_responses() -> None:
    item = f"{LAB_RG}/providers/Microsoft.Storage/storageAccounts/x"
    for response in (
        (0, "not json", ""),
        (0, "[]", ""),
        (0, "", ""),
        _body(f"{LAB_RG}/providers/Microsoft.Storage/storageAccounts/other"),
    ):
        with pytest.raises(pipeline.Refused, match="resposta inválida"):
            pipeline.read_resource(item, _runner({item.lower(): response}))


def test_alerts_inventory_matches_expected_ids_exactly() -> None:
    plan = _destroy_plan()
    found = _found()
    rule_body = (0, json.dumps(found["rule"]), "")
    group_body = (0, json.dumps(found["group"]), "")
    cosmos = f"{LAB_RG}/providers/Microsoft.DocumentDB/databaseAccounts/ecelaz001-x-db"
    run = _runner(
        {RULE.lower(): rule_body, GROUP.lower(): group_body, cosmos.lower(): NOT_FOUND}
    )
    assert pipeline.alerts_inventory(plan, [RULE, GROUP, cosmos], run) == (
        found,
        [cosmos],
    )
    # Outra regra do mesmo tipo não ocupa o lugar da esperada.
    decoy = f"{LAB_RG}/providers/Microsoft.AlertsManagement/smartDetectorAlertRules/Failure Anomalies - other"
    run = _runner({decoy.lower(): _body(decoy), GROUP.lower(): group_body})
    inventory = pipeline.alerts_inventory(plan, [decoy, GROUP], run)
    assert inventory[0]["rule"] is None
    with pytest.raises(pipeline.Refused, match="fora do destroy plan"):
        pipeline.generated_alerts(plan, [decoy, GROUP], *inventory)
    with pytest.raises(pipeline.Refused, match="duplicados"):
        pipeline.alerts_inventory(plan, [RULE, RULE.lower()], run)


def test_confirm_removed_reads_expected_ids_directly() -> None:
    plan = _destroy_plan()
    cosmos = f"{LAB_RG}/providers/Microsoft.DocumentDB/databaseAccounts/ecelaz001-x-db"
    gone = {
        RULE.lower(): NOT_FOUND,
        GROUP.lower(): NOT_FOUND,
        cosmos.lower(): NOT_FOUND,
    }
    run = _runner(gone)
    # Ausentes da listagem ainda assim são lidos diretamente.
    pipeline.confirm_removed(plan, [], run)
    assert run.calls == [RULE, GROUP]
    # Índice desatualizado com IDs já inexistentes: aceito só para IDs do destroy plan.
    with pytest.raises(pipeline.Refused, match="fora do destroy plan"):
        pipeline.confirm_removed(plan, [RULE.lower(), cosmos], _runner(gone))
    destroyed = _destroy_plan()
    destroyed["resource_changes"].append(
        {
            "address": "azurerm_cosmosdb_account.lab",
            "change": {"actions": ["delete"], "before": {"id": cosmos}},
        }
    )
    pipeline.confirm_removed(destroyed, [RULE.lower(), cosmos], _runner(gone))
    # Não listado, mas a leitura direta ainda encontra: recusa.
    with pytest.raises(pipeline.Refused, match="ainda existem.*actionGroups"):
        pipeline.confirm_removed(
            plan, [], _runner(gone | {GROUP.lower(): _body(GROUP)})
        )
    # Resposta inválida ou erro de autorização nunca vale como inexistência.
    for response in ((0, "", ""), _az_error("AuthorizationFailed")):
        with pytest.raises(pipeline.Refused, match="leitura direta"):
            pipeline.confirm_removed(plan, [], _runner(gone | {RULE.lower(): response}))


def test_confirm_absent_cli(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    responses = {
        RULE.lower(): NOT_FOUND,
        GROUP.lower(): _az_error("AuthorizationFailed"),
    }
    monkeypatch.setattr(pipeline.subprocess, "run", _runner(responses))
    assert pipeline.main(["confirm-absent", "--id", RULE]) == 0
    assert pipeline.main(["confirm-absent", "--id", GROUP]) == 3
    assert "código AuthorizationFailed" in capsys.readouterr().err


SITE = f"{LAB_RG}/providers/Microsoft.Web/staticSites/ecelaz001-0a1b-web"
SITE_GONE = _az_error("NotFound")


def _site_plan(**before: Any) -> dict[str, Any]:
    values = {
        "id": SITE,
        "name": "ecelaz001-0a1b-web",
        "type": "Microsoft.Web/staticSites@2024-11-01",
    }
    plan = _destroy_plan()
    plan["resource_changes"].append(
        {
            "address": "azapi_resource.web",
            "change": {"actions": ["delete"], "before": values | before},
        }
    )
    return plan


def _site_runner(reads: list[tuple[int, str, str]], delete: int = 0) -> Any:
    """Leituras em sequência; a última se repete. O DELETE aceito (202) sai com exit 0 no az rest."""
    calls: list[str] = []

    def run(command: list[str], **_: Any) -> Any:
        if command[1] == "rest":
            assert command[2:6] == [
                "--method",
                "delete",
                "--url",
                f"https://management.azure.com{SITE}?api-version=2024-11-01",
            ]
            calls.append("delete")
            return subprocess.CompletedProcess(command, delete, "", "")
        assert command[:5] == ["az", "resource", "show", "--ids", SITE]
        calls.append("read")
        code, out, err = reads.pop(0) if len(reads) > 1 else reads[0]
        return subprocess.CompletedProcess(command, code, out, err)

    run.calls = calls  # type: ignore[attr-defined]
    return run


def _remove(plan: dict[str, Any], run: Any) -> str:
    return pipeline.remove_site(plan, SUB.split("/")[-1], run, lambda _: None)


def test_remove_site_waits_for_not_found_after_the_accepted_delete() -> None:
    run = _site_runner([_body(SITE), _body(SITE), SITE_GONE])
    assert "excluída" in _remove(_site_plan(), run)
    assert run.calls == ["read", "delete", "read", "read"]


def test_remove_site_sends_nothing_when_absent_or_outside_the_plan() -> None:
    run = _site_runner([SITE_GONE])
    assert "já ausente" in _remove(_site_plan(), run)
    assert run.calls == ["read"]
    run = _site_runner([_body(SITE)])
    assert "nada a excluir" in _remove(_destroy_plan(), run)
    assert run.calls == []


def test_remove_site_never_takes_denial_or_timeout_as_absence() -> None:
    denied = _az_error("AuthorizationFailed")
    run = _site_runner([denied])
    with pytest.raises(pipeline.Refused, match="AuthorizationFailed"):
        _remove(_site_plan(), run)
    assert run.calls == ["read"]
    with pytest.raises(pipeline.Refused, match="AuthorizationFailed"):
        _remove(_site_plan(), _site_runner([_body(SITE), denied]))
    run = _site_runner([_body(SITE)])
    with pytest.raises(pipeline.Refused, match="prazo"):
        _remove(_site_plan(), run)
    assert run.calls == ["read", "delete", *["read"] * 60]
    with pytest.raises(pipeline.Refused, match="recusada"):
        _remove(_site_plan(), _site_runner([_body(SITE)], delete=1))


@pytest.mark.parametrize(
    "before",
    [
        {"id": SITE.replace("azure001-lab", "azure001-platform")},
        {"id": SITE.replace("00000000000c", "00000000000d")},
        {"id": SITE.replace("staticSites", "sites")},
        {"id": SITE + "/builds/default"},
        {"name": "outro"},
        {"type": "Microsoft.Web/sites@2024-11-01"},
    ],
)
def test_remove_site_refuses_any_other_resource(before: dict[str, Any]) -> None:
    run = _site_runner([_body(SITE)])
    with pytest.raises(pipeline.Refused, match="fora do escopo"):
        _remove(_site_plan(**before), run)
    assert run.calls == []


def test_remove_site_refuses_another_action_or_a_second_site() -> None:
    other, second = _site_plan(), _site_plan()
    other["resource_changes"][-1]["change"]["actions"] = ["no-op"]
    second["resource_changes"].append(
        second["resource_changes"][-1] | {"address": "azapi_resource.extra"}
    )
    for plan in (other, second):
        run = _site_runner([_body(SITE)])
        with pytest.raises(pipeline.Refused, match="fora do escopo"):
            _remove(plan, run)
        assert run.calls == []


def test_partial_cleanup_without_insights_leaves_alerts_to_reconciliation(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan, resources = tmp_path / "plan.json", tmp_path / "rg.json"
    readiness = {
        "address": "terraform_data.readiness",
        "change": {"actions": ["delete"]},
    }
    plan.write_text(json.dumps({"resource_changes": [readiness]}))
    resources.write_text(json.dumps([RULE, GROUP]))
    argv = ["generated-alerts", "--plan", str(plan), "--resources", str(resources)]
    for extra in ([], ["--final"]):
        assert pipeline.main(argv + extra) == 0
        assert capsys.readouterr().out == ""
    # Os alertas que restaram reprovam a reconciliação.
    listed = [{"id": RULE, "type": "rule", "name": "r"}]
    found = pipeline.residuals(listed, _runner({RULE.lower(): _body(RULE)}))
    assert found["verdict"] == "FAIL"


def test_complete_cleanup_still_removes_the_generated_alerts(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Destroy completo: site já excluído, mas ainda no índice, e os dois alertas presentes."""
    plan, resources = tmp_path / "plan.json", tmp_path / "rg.json"
    plan.write_text(json.dumps(_site_plan()))
    resources.write_text(json.dumps([SITE, RULE, GROUP]))
    found = _found()
    responses = {
        SITE.lower(): SITE_GONE,
        RULE.lower(): (0, json.dumps(found["rule"]), ""),
        GROUP.lower(): (0, json.dumps(found["group"]), ""),
    }
    monkeypatch.setattr(pipeline.subprocess, "run", _runner(responses))
    argv = ["generated-alerts", "--plan", str(plan), "--resources", str(resources)]
    assert pipeline.main(argv) == 0
    assert capsys.readouterr().out.splitlines() == [RULE, GROUP]


def test_residuals_ignore_only_what_the_direct_read_proves_absent() -> None:
    listed = [{"id": SITE, "type": "Microsoft.Web/staticSites", "name": "web"}]
    ghost = pipeline.residuals(listed, _runner({SITE.lower(): SITE_GONE}))
    assert ghost["verdict"] == "PASS" and ghost["residuals"] == []
    assert ghost["listed_but_absent"] == ["Microsoft.Web/staticSites/web"]
    active = pipeline.residuals(listed, _runner({SITE.lower(): _body(SITE)}))
    assert active["verdict"] == "FAIL"
    assert active["residuals"] == ["Microsoft.Web/staticSites/web"]
    with pytest.raises(pipeline.Refused, match="AuthorizationFailed"):
        pipeline.residuals(
            listed, _runner({SITE.lower(): _az_error("AuthorizationFailed")})
        )


def test_cleanup_order_and_state_gate() -> None:
    root = Path(__file__).resolve().parents[1]
    cleanup = (root / ".github/workflows/cleanup.yml").read_text()
    destroy = cleanup[cleanup.index("\n  destroy:") : cleanup.index("\n  reconcile:")]
    assert "environment: lab-cleanup" in destroy
    steps = ("pipeline.py verify", "cmp -s", "remove-site", "apply -lock=true")
    positions = [destroy.index(step) for step in steps]
    assert positions == sorted(positions) and cleanup.count("remove-site") == 1
    # State não vazio reprova a reconciliação antes do inventário do resource group.
    reconcile = cleanup[cleanup.index("\n  reconcile:") :]
    gate = reconcile.index('["managed_resources"] == 0 else 3')
    assert gate < reconcile.index("pipeline.py residuals")
    for forbidden in ("state rm", "state push", "refresh=false"):
        assert forbidden not in cleanup
