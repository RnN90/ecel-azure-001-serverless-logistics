"""Gate secrets sob a RS-003 (ECEL-FND-013): DEFERRED sem executar o Gitleaks, BLOCKED fora do escopo ou do prazo.

Mesmo comportamento homologado no AWS-001 e no ecel-modules (`quality_gates.secrets_deferred`). O Gitleaks 8.24.3
do lock tem vulnerabilidades CRITICAL e HIGH sem release corrigida: o bootstrap só verifica a integridade do
artefato, e nenhum alvo executa o binário. DEFERRED nunca conta como PASS: a conformidade integral fica PARCIAL.
"""

import json
import os
import sys
from collections.abc import Mapping
from datetime import UTC, date, datetime

# Exceção temporária aprovada (RS-003), estendida ao AZURE-001 pelo owner em 05/12/2026 sem alterar escopo ou prazo:
# somente execução local e de CI sem credenciais cloud; após valid_until o gate bloqueia, sem renovação automática.
SECRETS_EXCEPTION = {
    "finding": "ECEL-FND-013",
    "approved_on": "2026-11-29",
    "valid_until": "2026-12-28",
    "reason": "Gitleaks suspenso (ECEL-FND-013): scanner completo adiado até versão corrigida ou alternativa aprovada. "
    "Controles compensatórios: GitHub Secret Scanning, Push Protection e revisão humana do diff",
}
CLOUD_CREDENTIALS = (
    "AWS_ACCESS_KEY_ID",
    "AWS_SECRET_ACCESS_KEY",
    "AWS_SESSION_TOKEN",
    "AWS_PROFILE",
    "AWS_ROLE_ARN",
    "AWS_WEB_IDENTITY_TOKEN_FILE",
    "AZURE_CLIENT_ID",
    "AZURE_CLIENT_SECRET",
    "AZURE_FEDERATED_TOKEN_FILE",
    "ARM_CLIENT_ID",
    "ARM_CLIENT_SECRET",
    "ARM_USE_OIDC",
    "ACTIONS_ID_TOKEN_REQUEST_TOKEN",
)


def secrets_deferred(
    environment: Mapping[str, str], today: date | None = None
) -> dict[str, object]:
    """Retorna o registro DEFERRED do gate secrets ou recusa (BLOCKED) fora do escopo e do prazo da exceção."""
    today = today or datetime.now(UTC).date()
    if today > date.fromisoformat(SECRETS_EXCEPTION["valid_until"]):
        raise ValueError(
            "secrets gate exception expired on "
            + SECRETS_EXCEPTION["valid_until"]
            + "; automatic renewal is forbidden and the affected scanner is never executed"
        )
    if any(environment.get(name) for name in CLOUD_CREDENTIALS):
        raise ValueError(
            "secrets gate exception covers only runs without cloud credentials"
        )
    return {
        "gate": "secrets",
        "status": "DEFERRED",
        "reason": SECRETS_EXCEPTION["reason"],
        "finding": SECRETS_EXCEPTION["finding"],
        "valid_until": SECRETS_EXCEPTION["valid_until"],
        "scanner_executed": False,
        "exit_code": None,
    }


def main() -> int:
    try:
        record = secrets_deferred(os.environ)
    except ValueError as error:
        print(
            json.dumps(
                {"gate": "secrets", "status": "BLOCKED", "reason": str(error)},
                ensure_ascii=False,
            )
        )
        print("Conformidade integral: NÃO ATINGIDA (gates com FAIL ou BLOCKED)")
        return 3
    print(json.dumps(record, ensure_ascii=False))
    print(
        f"Conformidade integral: PARCIAL (secrets DEFERRED; ver {SECRETS_EXCEPTION['finding']})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
