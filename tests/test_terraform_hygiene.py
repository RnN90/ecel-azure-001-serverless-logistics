"""AZ-CD-06: Trivy fixado e controle compensatório do TFLint (proposta b), sem rede nem credenciais.

Os módulos vêm do ecel-modules, fixados por SHA: os controles abaixo leem o conteúdo efetivamente consumido,
conferido por scripts/remote_modules.py contra HCL, manifest e commit (exige `make terraform-modules` antes).
"""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TERRAFORM = ROOT / "terraform"
sys.path.insert(0, str(ROOT / "scripts"))
from remote_modules import acquired_modules, declared_modules

MODULES = acquired_modules()
FLEX = [
    path for key, path in MODULES.items() if key in {"ingestion", "consumer", "query"}
]
DIRECTORIES = sorted(
    {
        path.parent
        for path in (TERRAFORM / "environments").rglob("*.tf")
        if ".terraform" not in path.parts
    }
)


def _source(directory: Path) -> str:
    lines = (
        line
        for path in sorted(directory.glob("*.tf"))
        for line in path.read_text().splitlines()
    )
    return "\n".join(
        line for line in lines if not line.lstrip().startswith(("#", "//"))
    )


def _locals(text: str) -> set[str]:
    names: set[str] = set()
    for block in re.finditer(r"^locals\s*\{", text, re.MULTILINE):
        depth = 0
        for line in text[block.end() :].splitlines():
            if depth == 0:
                match = re.match(r"\s*([A-Za-z_][A-Za-z0-9_]*)\s*=", line)
                if match:
                    names.add(match.group(1))
            depth += line.count("{") + line.count("[") + line.count("(")
            depth -= line.count("}") + line.count("]") + line.count(")")
            if depth < 0:
                break
    return names


def test_trivy_is_pinned_and_blocking() -> None:
    lock = json.loads((ROOT / "governance/quality-toolchain.lock.json").read_text())
    assert lock["tools"]["trivy"]["version"] == "0.77.0"
    assert lock["artifacts"]["trivy"]["sha256"] == (
        "c9504e6ff8184b91e8e7266c84ad8538f76347f1e5488e07cb083855883cd9a6"
    )
    makefile = (ROOT / "Makefile").read_text()
    quality = re.search(r"^quality:(.*)$", makefile, re.MULTILINE)
    assert quality and "terraform-security" in quality.group(1).split()
    assert "--skip-check-update --exit-code 1 --severity HIGH,CRITICAL" in makefile
    workflow = (ROOT / ".github/workflows/quality-gates.yml").read_text()
    assert 'TRIVY="$TOOLCHAIN/bin/trivy"' in workflow


def test_every_variable_and_local_is_used() -> None:
    for directory in DIRECTORIES:
        text = _source(directory)
        for name in re.findall(r'^variable\s+"([^"]+)"', text, re.MULTILINE):
            assert re.search(rf"\bvar\.{name}\b", text), f"{directory.name}: var.{name}"
        for name in _locals(text):
            assert re.search(rf"\blocal\.{name}\b", text), (
                f"{directory.name}: local.{name}"
            )


def test_versions_and_module_sources_are_pinned() -> None:
    """A root fixa versões exatas; módulos só do ecel-modules, fixados pelo SHA completo e todos o mesmo release."""
    for directory in DIRECTORIES:
        text = _source(directory)
        versions = re.findall(r'(?<!\w)version\s*=\s*"([=<>][^"]+)"', text)
        assert versions == ["= 5.14.0", "= 2.14.0"], directory
        assert re.findall(r'required_version\s*=\s*"([^"]+)"', text) == ["= 1.15.8"]
    sources = declared_modules()
    assert set(sources) == {
        "transport",
        "shipments",
        "monitoring",
        "ingestion",
        "consumer",
        "query",
        "api",
    }
    refs = {
        re.fullmatch(
            r"git::https://github\.com/RnN90/ecel-modules\.git//modules/azure/[a-z-]+\?ref=([0-9a-f]{40})",
            source,
        ).group(1)  # type: ignore[union-attr]
        for source in sources.values()
    }
    assert len(refs) == 1, refs
    assert set(MODULES) == set(sources)


def test_azapi_is_limited_to_the_flex_sites_and_static_web_app() -> None:
    """AzAPI só nos sites das Flex Functions e na Static Web App, com API version fixada; o resto segue AzureRM."""
    consumed = [path for path in MODULES.values()] + [TERRAFORM / "environments/lab"]
    found = [
        (key, kind, name)
        for key, directory in [
            *MODULES.items(),
            ("root", TERRAFORM / "environments/lab"),
        ]
        for path in sorted(directory.glob("*.tf"))
        for kind, name in re.findall(
            r'^resource\s+"(azapi_[a-z_]+)"\s+"([^"]+)"', path.read_text(), re.MULTILINE
        )
    ]
    assert ("root", "azapi_resource", "web") in found
    found.remove(("root", "azapi_resource", "web"))
    assert sorted(found) == sorted(
        (key, kind, name)
        for key in ("ingestion", "consumer", "query")
        for kind, name in [
            ("azapi_resource", "app"),
            ("azapi_update_resource", "basic_auth"),
            ("azapi_update_resource", "auth"),
        ]
    )
    text = (FLEX[0] / "main.tf").read_text()
    assert re.findall(r'type\s*=\s*"(Microsoft\.Web/[^"]+)"', text) == [
        "Microsoft.Web/sites@2024-11-01",
        "Microsoft.Web/sites/basicPublishingCredentialsPolicies@2024-11-01",
        "Microsoft.Web/sites/config@2024-11-01",
    ]
    assert "azurerm_function_app_flex_consumption" not in text
    # Única exceção: siteConfig volta nulo no GET do site (drift permanente no AzAPI 2.14.0); o access-check
    # compensa com a configuração efetiva de config/web e appsettings.
    assert re.findall(r"ignore_changes\s*=\s*\[([^\]]*)\]", text) == [
        "body.properties.siteConfig"
    ]
    others = [
        path
        for directory in consumed
        for path in directory.glob("*.tf")
        if not (path.name == "main.tf" and directory in FLEX)
        if re.search(r"ignore_changes\s*=", path.read_text())
    ]
    assert others == []
    lock = (TERRAFORM / "environments/lab/.terraform.lock.hcl").read_text()
    assert 'provider "registry.terraform.io/azure/azapi"' in lock
    assert 'version     = "2.14.0"' in lock


def test_trivy_exception_is_single_scoped_and_expiring() -> None:
    """AVD-AZU-0010: uma única supressão inline, no network_rules do runtime storage do Function App, com expiração."""
    repository = [
        path.relative_to(ROOT).as_posix()
        for path in sorted(ROOT.rglob("*"))
        if path.is_file()
        and ".git" not in path.parts
        and ".terraform" not in path.parts
        and path.suffix in {".tf", ".hcl", ".yaml", ".yml", ""}
        and "trivy:ignore" in path.read_text(errors="ignore")
    ]
    assert repository == []
    found = [
        (key, path.name, number, line.strip())
        for key, directory in MODULES.items()
        for path in sorted(directory.rglob("*"))
        if path.is_file() and path.suffix in {".tf", ".hcl"}
        for number, line in enumerate(path.read_text().splitlines(), 1)
        if "trivy:ignore" in line
    ]
    assert sorted((key, name, line) for key, name, _, line in found) == [
        (key, "main.tf", "#trivy:ignore:AVD-AZU-0010:exp:2026-12-28")
        for key in ("consumer", "ingestion", "query")
    ]
    for key, name, number, _ in found:
        lines = (MODULES[key] / name).read_text().splitlines()
        block = lines[number : number + 4]
        assert block[0].strip() == "network_rules {"
        assert 'bypass                     = ["None"]' in block[2]
    assert (
        not list(ROOT.glob(".trivyignore*"))
        and "trivyignore" not in (ROOT / "Makefile").read_text()
    )


def test_event_subscription_waits_for_both_delivery_assignments() -> None:
    """A subscription só é criada depois dos assignments de entrega e dead-letter (sem esperas fixas)."""
    text = _source(MODULES["transport"])
    block = text[text.index('resource "azurerm_eventgrid_event_subscription"') :]
    assert (
        "depends_on = [azurerm_role_assignment.queue_delivery, azurerm_role_assignment.deadletter_delivery]"
        in block
    )
    assert "time_sleep" not in _source(MODULES["transport"])


def test_api_children_are_serialized_behind_the_security_policy() -> None:
    """Operação e policy da mesma API nunca em paralelo: a operação depende da policy (sem retries nem esperas)."""
    text = _source(MODULES["api"])
    block = text[text.index('resource "azurerm_api_management_api_operation" "this"') :]
    block = block[: block.index("\n}") + 2]
    assert "depends_on = [azurerm_api_management_api_policy.this]" in block
    policy = text[text.index('resource "azurerm_api_management_api_policy" "this"') :]
    assert "azurerm_api_management_api_operation" not in policy[: policy.index("\n}")]


def test_generated_application_insights_rule_is_not_managed_by_provider() -> None:
    """disable_generated_rule = true exigiria smartDetectorAlertRules/write e /delete à ci-deploy."""
    text = _source(TERRAFORM / "environments/lab")
    assert re.search(r"disable_generated_rule\s*=\s*false", text)


def test_apim_name_is_stable_per_cycle_without_purge() -> None:
    """Nome do APIM por ciclo: UUID do terraform_data no create, sem input/triggers (nunca substituído no ciclo)."""
    text = (MODULES["api"] / "main.tf").read_text()
    assert 'resource "terraform_data" "cycle" {}' in text
    assert re.search(
        r'name\s*=\s*"\$\{var\.name_prefix\}-api-\$\{substr\(replace\(terraform_data\.cycle\.id, "-", ""\), 0, 8\)\}"',
        text,
    )
    assert "triggers" not in text and "terraform_data.cycle" in text
    lab = _source(TERRAFORM / "environments/lab")
    assert re.search(r"purge_soft_delete_on_destroy\s*=\s*false", lab)
    assert re.search(r"recover_soft_deleted\s*=\s*false", lab)


def test_site_config_exception_matches_the_real_get_contract() -> None:
    """O GET real do site devolve cada campo de siteConfig como null; o access-check confere todos eles."""
    fixture = (
        ROOT / "tests" / "fixtures" / "azure-responses" / "site-get-siteconfig.json"
    )
    observed = json.loads(fixture.read_text())
    text = (FLEX[0] / "main.tf").read_text()
    block = text[
        text.index("site_config = merge({") + len("site_config = merge({") : text.index(
            "}, local.scm_restrictions...)"
        )
    ]
    declared = set(re.findall(r"^\s*(\w+)\s*=", block, re.MULTILINE))
    assert declared == {
        "minTlsVersion",
        "scmMinTlsVersion",
        "ftpsState",
        "remoteDebuggingEnabled",
        "scmIpSecurityRestrictionsUseMain",
        "appSettings",
    }
    assert {key: observed[key] for key in declared} == dict.fromkeys(declared)
    pipeline = (ROOT / "scripts" / "pipeline.py").read_text()
    checked = pipeline[
        pipeline.index("def access_restrictions(") : pipeline.index(
            "def preflight_inputs("
        )
    ]
    for key in declared - {"appSettings"}:
        assert f'"{key}"' in checked, key
    assert "HOST_STORAGE <= names" in checked
