"""RS-003 / ECEL-FND-013: o gate secrets fica DEFERRED e nenhum caminho executa o Gitleaks 8.24.3."""

import re
import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from secrets_gate import CLOUD_CREDENTIALS, SECRETS_EXCEPTION, main, secrets_deferred


def test_deferred_without_credentials_inside_the_window() -> None:
    record = secrets_deferred({}, today=date(2026, 12, 28))
    assert record["status"] == "DEFERRED" and record["status"] != "PASS"
    assert record["scanner_executed"] is False and record["exit_code"] is None
    assert record["finding"] == "ECEL-FND-013" and record["valid_until"] == "2026-12-28"


def test_blocked_after_the_window_without_renewal() -> None:
    assert SECRETS_EXCEPTION["valid_until"] == "2026-12-28"
    with pytest.raises(
        ValueError, match="expired on 2026-12-28; automatic renewal is forbidden"
    ):
        secrets_deferred({}, today=date(2026, 12, 29))


@pytest.mark.parametrize("name", CLOUD_CREDENTIALS)
def test_blocked_with_cloud_credentials(name: str) -> None:
    with pytest.raises(ValueError, match="without cloud credentials"):
        secrets_deferred({name: "x"}, today=date(2026, 12, 5))


def test_cli_reports_partial_conformance_and_blocks_out_of_scope(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in CLOUD_CREDENTIALS:
        monkeypatch.delenv(name, raising=False)
    if date.today() <= date(2026, 12, 28):
        assert main() == 0
        assert (
            "Conformidade integral: PARCIAL (secrets DEFERRED"
            in capsys.readouterr().out
        )
    monkeypatch.setenv("ARM_USE_OIDC", "true")
    assert main() == 3
    assert '"status": "BLOCKED"' in capsys.readouterr().out


def test_gitleaks_binary_is_never_invoked() -> None:
    """Nenhum alvo, workflow ou bootstrap executa o binário; o lock só mantém a verificação de integridade."""
    makefile = (ROOT / "Makefile").read_text()
    assert re.search(
        r"^secret-check:\n\t\$\(PYTHON\) -B scripts/secrets_gate\.py\n",
        makefile,
        re.MULTILINE,
    )
    assert "GITLEAKS" not in makefile and "gitleaks" not in makefile.lower()
    for path in [*(ROOT / ".github").rglob("*.y*ml"), ROOT / "scripts/bootstrap_ci.py"]:
        assert "gitleaks" not in path.read_text().lower(), path
    assert "GITLEAKS=" not in (ROOT / "README.md").read_text()
