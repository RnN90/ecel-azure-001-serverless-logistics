"""isolation_probe.sh com um az simulado: só a negação de autorização confirmada passa."""

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PERMISSION = """
You do not have the required permissions needed to perform this operation.
Depending on your operation, you may need to be assigned one of the following roles:
"""
NETWORK = """
The request may be blocked by network rules of storage account. Please check network rule set using 'az storage account show -n accountname --query networkRuleSet'.
"""


def _run(tmp_path: Path, blob_error: str) -> subprocess.CompletedProcess[str]:
    fake = tmp_path / "bin"
    fake.mkdir()
    (tmp_path / "blob.txt").write_text(blob_error)
    az = fake / "az"
    az.write_text(
        "#!/usr/bin/env bash\n"
        'if [[ "$*" == *"storage blob show"* ]]; then cat "$BLOB_ERROR" >&2; exit 1; fi\n'
        'if [[ "$*" == *"group show"* ]]; then echo "(AuthorizationFailed) negado" >&2; exit 1; fi\n'
        "exit 0\n"
    )
    az.chmod(0o755)
    env = {
        "PATH": f"{fake}:{os.environ['PATH']}",
        "FOUNDATION_STATE_ACCOUNT": "conta",
        "ECEL_WORK": str(tmp_path),
        "BLOB_ERROR": str(tmp_path / "blob.txt"),
    }
    return subprocess.run(
        ["bash", str(ROOT / "scripts/isolation_probe.sh"), "deploy"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_cli_rewritten_permission_denial_is_classified(tmp_path: Path) -> None:
    result = _run(tmp_path, PERMISSION)
    assert result.returncode == 0, result.stdout
    assert (
        "| AuthorizationPermissionMismatch | Negação de autorização | PASS |"
        in result.stdout
    )


def test_foundation_firewall_denial_from_hosted_runner_is_accepted(
    tmp_path: Path,
) -> None:
    """Runner GitHub-hosted fora do firewall da Foundation: a negação de rede do serviço é aceita só nesta sonda."""
    result = _run(tmp_path, NETWORK)
    assert result.returncode == 0, result.stdout
    assert "| AuthorizationFailure | Negação de autorização | PASS |" in result.stdout


@pytest.mark.parametrize(
    "blob_error",
    [
        "ERROR: algo inesperado",
        "ErrorCode:BlobNotFound",
        "(InvalidAuthenticationToken)",
    ],
)
def test_unknown_or_non_denial_error_fails_closed(
    tmp_path: Path, blob_error: str
) -> None:
    result = _run(tmp_path, blob_error)
    assert result.returncode == 3
    assert "PASS |" not in result.stdout.splitlines()[3]
