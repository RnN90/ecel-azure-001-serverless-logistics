"""AZ-CD-07: o override do actionlint não pode mascarar outros runners."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNNER = "ubuntu-26.04"


def test_actionlint_override_is_limited_to_hosted_label() -> None:
    text = (ROOT / ".github/actionlint.yaml").read_text()
    keys = [line for line in text.splitlines() if line and not line.startswith("#")]
    assert keys == ["self-hosted-runner:", "  labels:", f"    - {RUNNER}"]


def _jobs(text: str) -> list[str]:
    body = text.split("\njobs:\n", 1)[1]
    return re.split(r"\n(?=  [a-z][a-z0-9_-]*:\n)", "\n" + body)[1:]


def test_authenticated_jobs_run_on_github_hosted_runners() -> None:
    """id-token só em jobs com environment; todos os jobs em runner GitHub-hosted, sem self-hosted nem IP fixo."""
    files = sorted((ROOT / ".github/workflows").glob("*.yml"))
    authenticated = 0
    for path in files:
        text = path.read_text()
        assert "self-hosted" not in text and "RUNNER_EGRESS_IP" not in text, path.name
        for job in _jobs(text):
            labels = re.findall(r"^    runs-on:\s*(.+)$", job, re.MULTILINE)
            cloud = "id-token: write" in job
            assert cloud == ("    environment: lab-" in job), (path.name, job[:40])
            if cloud:
                authenticated += 1
                assert labels == [RUNNER], (path.name, job[:40])
                assert "persist-credentials: false" in job, (path.name, job[:40])
            else:
                assert labels in ([], [RUNNER]), (path.name, job[:40])
    assert authenticated == 8


def test_packages_are_published_only_by_arm_onedeploy_from_the_worm_bundle() -> None:
    text = (ROOT / ".github/workflows/deploy.yml").read_text()
    assert "config-zip" not in text and "publishxml" not in text
    assert text.count("scripts/onedeploy.py publish") == 1
    assert (
        '--name "azure-001/${GITHUB_RUN_ID}/${GITHUB_RUN_ATTEMPT}/$app-release.zip"'
        in text
    )
    assert "--overwrite false" in text


def test_pull_request_ci_stays_hosted_without_credentials() -> None:
    for name in ("ci.yml", "quality-gates.yml"):
        lines = (ROOT / ".github/workflows" / name).read_text().splitlines()
        text = "\n".join(line for line in lines if not line.lstrip().startswith("#"))
        assert (
            "self-hosted" not in text
            and "id-token" not in text
            and "secrets." not in text
        ), name


def test_provider_features_stay_inside_the_lab_resource_group() -> None:
    """Nenhum default do provider pode exigir permissões fora do RG do LAB nem criar recursos fora do state."""
    text = (ROOT / "terraform/environments/lab/versions.tf").read_text()
    normalized = re.sub(r"\s+", " ", text)
    for setting in (
        "purge_soft_delete_on_destroy = false",
        "recover_soft_deleted = false",
        "disable_generated_rule = true",
        "data_plane_available = false",
        'resource_provider_registrations = "none"',
    ):
        assert setting in normalized, setting
    assert "features {}" not in text
    assert not re.search(r"queue_properties|static_website", _terraform_sources())


def _terraform_sources() -> str:
    lines = (
        line
        for path in (ROOT / "terraform").rglob("*.tf")
        for line in path.read_text().splitlines()
    )
    return "\n".join(
        line for line in lines if not line.lstrip().startswith(("#", "//"))
    )


def test_deploy_has_the_same_interface_on_first_and_later_runs() -> None:
    """Deploy sem inputs (mesma interface do AWS-001); a publicação verifica a rota em toda execução."""
    text = (ROOT / ".github/workflows/deploy.yml").read_text()
    trigger = text.split("\non:\n", 1)[1].split("\npermissions:\n", 1)[0]
    code = [
        line
        for line in trigger.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    assert code == ["  workflow_dispatch:"]
    assert "inputs." not in text and "vars." not in text.replace("tfvars.", "")
    for gone in (
        "onedeploy-gate",
        "ONEDEPLOY_ROUTE_ACCEPTANCE_SHA256",
        "onedeploy_bootstrap",
        "--bootstrap",
        "diagnose",
    ):
        assert gone not in text, gone
    publish = text.split("Pacotes release via OneDeploy ARM", 1)[1].split(
        "\n      - name:", 1
    )[0]
    for check in (
        "pipeline.py access-check",
        'scm" == false && "$ftp" == false',
        "scripts/onedeploy.py publish",
    ):
        assert check in publish, check
