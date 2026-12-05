"""AZ-CD-06: Trivy fixado e controle compensatório do TFLint (proposta b), sem rede nem credenciais."""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TERRAFORM = ROOT / "terraform"
DIRECTORIES = sorted({path.parent for path in TERRAFORM.rglob("*.tf")})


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
    """A root fixa versões exatas; módulos declaram a faixa compatível; sources só locais."""
    for directory in DIRECTORIES:
        text = _source(directory)
        root = directory.parent.name == "environments"
        versions = re.findall(r'(?<!\w)version\s*=\s*"([=<>][^"]+)"', text)
        azapi = "flex-app" in directory.name or root
        expected = (["= 5.14.0"] if root else [">= 5.14.0, < 6.0"]) + (
            (["= 2.14.0"] if root else [">= 2.14.0, < 3.0"]) if azapi else []
        )
        assert versions == expected, directory
        required = re.findall(r'required_version\s*=\s*"([^"]+)"', text)
        assert required == (["= 1.15.8"] if root else []), directory
        for source in re.findall(r'^\s*source\s*=\s*"([^"]+)"', text, re.MULTILINE):
            assert source in {"hashicorp/azurerm", "Azure/azapi"} or source.startswith(
                "../"
            ), source


def test_azapi_is_limited_to_the_flex_sites() -> None:
    """AzAPI só nos Microsoft.Web/sites das Flex Functions, com API version fixada; o resto segue AzureRM."""
    found = [
        (path.relative_to(TERRAFORM).as_posix(), kind, name)
        for path in sorted(TERRAFORM.rglob("*.tf"))
        if ".terraform" not in path.parts
        for kind, name in re.findall(
            r'^resource\s+"(azapi_[a-z_]+)"\s+"([^"]+)"', path.read_text(), re.MULTILINE
        )
    ]
    assert found == [
        ("modules/flex-app/main.tf", "azapi_resource", "app"),
        ("modules/flex-app/main.tf", "azapi_update_resource", "basic_auth"),
        ("modules/flex-app/main.tf", "azapi_update_resource", "auth"),
    ]
    text = (TERRAFORM / "modules/flex-app/main.tf").read_text()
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
        for path in TERRAFORM.rglob("*.tf")
        if path.name != "main.tf" or path.parent.name != "flex-app"
        if re.search(r"ignore_changes\s*=", path.read_text())
    ]
    assert others == []
    lock = (TERRAFORM / "environments/lab/.terraform.lock.hcl").read_text()
    assert 'provider "registry.terraform.io/azure/azapi"' in lock
    assert 'version     = "2.14.0"' in lock


def test_trivy_exception_is_single_scoped_and_expiring() -> None:
    """AVD-AZU-0010: uma única supressão inline, no network_rules do runtime storage, com expiração."""
    found = [
        (path.relative_to(ROOT).as_posix(), number, line.strip())
        for path in sorted(ROOT.rglob("*"))
        if path.is_file()
        and ".git" not in path.parts
        and path.suffix in {".tf", ".hcl", ".yaml", ".yml", ""}
        for number, line in enumerate(path.read_text(errors="ignore").splitlines(), 1)
        if "trivy:ignore" in line
    ]
    assert [(p, l) for p, _, l in found] == [
        (
            "terraform/modules/flex-app/main.tf",
            "#trivy:ignore:AVD-AZU-0010:exp:2026-12-28",
        )
    ]
    lines = (ROOT / found[0][0]).read_text().splitlines()
    block = lines[found[0][1] : found[0][1] + 4]
    assert block[0].strip() == "network_rules {"
    assert 'bypass                     = ["None"]' in block[2]
    assert (
        not list(ROOT.glob(".trivyignore*"))
        and "trivyignore" not in (ROOT / "Makefile").read_text()
    )


def test_event_subscription_waits_for_both_delivery_assignments() -> None:
    """A subscription só é criada depois dos assignments de entrega e dead-letter (sem esperas fixas)."""
    text = _source(TERRAFORM / "modules/event-transport")
    block = text[text.index('resource "azurerm_eventgrid_event_subscription"') :]
    assert (
        "depends_on = [azurerm_role_assignment.queue_delivery, azurerm_role_assignment.deadletter_delivery]"
        in block
    )
    assert "time_sleep" not in _source(TERRAFORM / "modules/event-transport")


def test_api_children_are_serialized_behind_the_security_policy() -> None:
    """Operação e policy da mesma API nunca em paralelo: a operação depende da policy (sem retries nem esperas)."""
    text = _source(TERRAFORM / "environments/lab")
    block = text[
        text.index('resource "azurerm_api_management_api_operation" "submit"') :
    ]
    block = block[: block.index("\n}") + 2]
    assert "depends_on = [azurerm_api_management_api_policy.security]" in block
    policy = text[
        text.index('resource "azurerm_api_management_api_policy" "security"') :
    ]
    assert "azurerm_api_management_api_operation" not in policy[: policy.index("\n}")]


def test_generated_application_insights_rule_is_not_managed_by_provider() -> None:
    """disable_generated_rule = true exigiria smartDetectorAlertRules/write e /delete à ci-deploy."""
    text = _source(TERRAFORM / "environments/lab")
    assert re.search(r"disable_generated_rule\s*=\s*false", text)


def test_apim_name_is_stable_per_cycle_without_purge() -> None:
    """Nome do APIM por ciclo: UUID do terraform_data no create, sem input/triggers (nunca substituído no ciclo)."""
    text = (TERRAFORM / "environments/lab/api.tf").read_text()
    assert 'resource "terraform_data" "cycle" {}' in text
    assert re.search(
        r'name\s*=\s*"\$\{local\.prefix\}-api-\$\{substr\(replace\(terraform_data\.cycle\.id, "-", ""\), 0, 8\)\}"',
        text,
    )
    lab = _source(TERRAFORM / "environments/lab")
    assert re.search(r"purge_soft_delete_on_destroy\s*=\s*false", lab)
    assert re.search(r"recover_soft_deleted\s*=\s*false", lab)


def test_site_config_exception_matches_the_real_get_contract() -> None:
    """O GET real do site devolve cada campo de siteConfig como null; o access-check confere todos eles."""
    fixture = (
        ROOT / "tests" / "fixtures" / "azure-responses" / "site-get-siteconfig.json"
    )
    observed = json.loads(fixture.read_text())
    text = (TERRAFORM / "modules/flex-app/main.tf").read_text()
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
