"""Publicação dos pacotes release por OneDeploy via ARM, a partir de runner GitHub-hosted.

Rota homologada na Hosted Proof (runs 47374707434 e 47378422491): o pacote fica em blob privado do container
WORM da Federation, a ci-deploy emite um User Delegation SAS de leitura do blob exato, com validade de 10 min,
e o ARM entrega o `packageUri` ao OneDeploy da Function. Não há SCM pela rede do runner, publishing credentials
nem Shared Key.

- Autorização permanente e proporcional, aprovada uma vez na Federation: Storage Blob Delegator na conta e a
  leitura de bundles que a ci-deploy já possui. Não há grant nem revoke por execução.
- Permissão efetiva no data plane: o download autenticado do blob, comparado ao pacote aprovado, e a emissão
  do SAS repetem somente `AuthorizationPermissionMismatch`, com backoff limitado (propagação RBAC). Qualquer
  outra recusa falha na hora.
- OneDeploy ARM é assíncrono: 202 segue `Azure-AsyncOperation` ou `Location` até um estado final.
- Mensagens sanitizadas: nunca incluem o SAS, o packageUri, o token ARM ou o stderr bruto do Azure CLI.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from http.client import HTTPException, HTTPSConnection
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

ARM_HOST = "management.azure.com"
ONEDEPLOY_API = "2022-09-01"
SITES_API = "2024-11-01"
SAS_MINUTES = 10
# Propagação de RBAC no data plane (lição do run 47359884765: 403 34 s após o grant verificado).
PERMISSION_BACKOFF = (10, 20, 40, 60, 90, 120)
ASYNC_TIMEOUT = 900
INDEXING_TRIES, INDEXING_DELAY = 30, 10
AZ_CODES = re.compile(
    r"AuthorizationPermissionMismatch|AuthorizationFailure|AuthenticationFailed|AuthorizationFailed"
    r"|ContainerNotFound|BlobNotFound|ResourceNotFound|InvalidAuthenticationToken|AADSTS[0-9]+"
)
# Azure CLI (storage) troca o 403 por textos fixos sem código; só estes viram o código original.
AZ_TEXTS = {
    "You do not have the required permissions needed to perform this operation.": "AuthorizationPermissionMismatch",
    "The request may be blocked by network rules of storage account.": "AuthorizationFailure",
}
PROPAGATION = "AuthorizationPermissionMismatch"


class Refused(Exception):
    """Recusa fail-closed com mensagem sanitizada."""


def az_code(stderr: str) -> str | None:
    match = AZ_CODES.search(stderr)
    if match:
        return match[0]
    return next((code for text, code in AZ_TEXTS.items() if text in stderr), None)


def az(*args: str, label: str, timeout: int = 180) -> bytes:
    try:
        result = subprocess.run(
            ["az", *args, "--only-show-errors"],
            capture_output=True,
            check=False,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        raise Refused(f"{label}: Azure CLI excedeu {timeout}s") from None
    if result.returncode:
        code = az_code(result.stderr.decode(errors="replace"))
        raise Refused(
            f"{label}: Azure CLI recusou (exit {result.returncode}, {code or 'sem código classificado'})"
        )
    return result.stdout


def with_permission_backoff(
    action: Callable[[], Any], label: str, sleep: Callable[[float], None] = time.sleep
) -> Any:
    """Repete só a negação de permissão do data plane, com backoff limitado; demais recusas falham na hora."""
    for delay in (*PERMISSION_BACKOFF, None):
        try:
            return action()
        except Refused as exc:
            if PROPAGATION not in str(exc) or delay is None:
                if PROPAGATION in str(exc):
                    total = sum(PERMISSION_BACKOFF)
                    raise Refused(
                        f"{label}: permissão no data plane ausente após {total}s de backoff ({PROPAGATION})"
                    ) from None
                raise
            sleep(delay)
    raise AssertionError("inalcançável")


def verify_blob(
    account: str, container: str, blob: str, package: Path, run=az, sleep=time.sleep
) -> str:
    """Leitura OAuth efetiva do blob (permissão real no data plane) e igualdade com o pacote aprovado."""
    expected = hashlib.sha256(package.read_bytes()).hexdigest()
    with tempfile.TemporaryDirectory(prefix="onedeploy-") as work:
        target = Path(work) / "blob.zip"

        def download() -> None:
            run(
                "storage",
                "blob",
                "download",
                "--auth-mode",
                "login",
                "--account-name",
                account,
                "--container-name",
                container,
                "--name",
                blob,
                "--file",
                str(target),
                "--validate-content",
                "--output",
                "none",
                label="Leitura OAuth do pacote",
            )

        with_permission_backoff(download, "Leitura OAuth do pacote", sleep)
        actual = hashlib.sha256(target.read_bytes()).hexdigest()
    if actual != expected:
        raise Refused("Pacote no blob diverge do pacote aprovado no bundle")
    return expected


def user_delegation_sas(
    account: str,
    container: str,
    blob: str,
    principal: str,
    tenant: str,
    run=az,
    sleep=time.sleep,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> str:
    window: dict[str, datetime] = {}

    def issue() -> str:
        moment = now().replace(microsecond=0)
        window["st"], window["se"] = (
            moment - timedelta(minutes=1),
            moment + timedelta(minutes=SAS_MINUTES),
        )
        return (
            run(
                "storage",
                "blob",
                "generate-sas",
                "--auth-mode",
                "login",
                "--as-user",
                "--account-name",
                account,
                "--container-name",
                container,
                "--name",
                blob,
                "--permissions",
                "r",
                "--https-only",
                "--start",
                window["st"].strftime("%Y-%m-%dT%H:%M:%SZ"),
                "--expiry",
                window["se"].strftime("%Y-%m-%dT%H:%M:%SZ"),
                "--output",
                "tsv",
                label="User Delegation SAS",
            )
            .decode()
            .strip()
        )

    sas = with_permission_backoff(issue, "User Delegation SAS", sleep)
    try:
        signed = parse_qs(sas, strict_parsing=True)
        times = {
            key: [datetime.fromisoformat(v) for v in signed.get(key, [])]
            for key in ("st", "se", "skt", "ske")
        }
    except ValueError:
        raise Refused("User Delegation SAS com formato inválido") from None
    if not (
        signed.get("sp") == ["r"]
        and signed.get("sr") == ["b"]
        and signed.get("spr") == ["https"]
        and signed.get("sks") == ["b"]
        and signed.get("skoid") == [principal]
        and signed.get("sktid") == [tenant]
        and times
        == {
            "st": [window["st"]],
            "se": [window["se"]],
            "skt": [window["st"]],
            "ske": [window["se"]],
        }
        and len(signed.get("sig", [])) == 1
    ):
        raise Refused("User Delegation SAS fora do escopo esperado")
    return sas


def storage_error_code(body: bytes) -> str | None:
    """Código do corpo de erro XML do Blob Storage (<Error><Code>…</Code>), ou None."""
    match = re.search(rb"<Code>([A-Za-z]{1,64})</Code>", body or b"")
    return match[1].decode() if match else None


def check_source_access(
    host: str, path: str, sas: str, connect=HTTPSConnection
) -> list[str]:
    """Sondas de 1 byte com pares (status, código) explícitos; o 409 do front-end não traz x-ms-error-code."""
    checks = (
        ("Leitura SAS do blob exato", f"{path}?{sas}", {(200, None), (206, None)}),
        (
            "Negativa SAS em outro blob",
            f"{path}.negative?{sas}",
            {(403, "AuthenticationFailed")},
        ),
        (
            "Negativa anônima",
            path,
            {
                (401, "NoAuthenticationInformation"),
                (403, "AuthorizationFailure"),
                (409, "PublicAccessNotPermitted"),
            },
        ),
    )
    results = []
    connection = connect(host, timeout=10)
    try:
        for label, target, accepted in checks:
            connection.request("GET", target, headers={"x-ms-range": "bytes=0-0"})
            response = connection.getresponse()
            body = response.read(8192)
            response.read()
            code = None
            if response.status >= 400:
                code = response.getheader("x-ms-error-code") or storage_error_code(body)
            if (response.status, code) not in accepted:
                raise Refused(
                    f"{label}: HTTP {response.status} {code or 'sem código de erro'} inconclusivo"
                )
            results.append(
                f"{label}: PASS (HTTP {response.status}{' ' + code if code else ''})"
            )
    except (OSError, HTTPException):
        raise Refused("Sondas da origem do OneDeploy inconclusivas") from None
    finally:
        connection.close()
    return results


class Arm:
    def __init__(
        self,
        bearer: str,
        connect=HTTPSConnection,
        sleep=time.sleep,
        clock=time.monotonic,
    ):
        self.bearer, self.connect, self.sleep, self.clock = (
            bearer,
            connect,
            sleep,
            clock,
        )

    def call(
        self, method: str, path: str, body: dict | None = None, timeout: int = 120
    ):
        connection = self.connect(ARM_HOST, timeout=timeout)
        try:
            connection.request(
                method,
                path,
                body=None if body is None else json.dumps(body).encode(),
                headers={
                    "Authorization": f"Bearer {self.bearer}",
                    "Content-Type": "application/json",
                },
            )
            response = connection.getresponse()
            payload = response.read()
            headers = {name.lower(): value for name, value in response.getheaders()}
            return response.status, headers, payload
        except (OSError, HTTPException):
            raise Refused(f"ARM {method}: resposta inconclusiva") from None
        finally:
            connection.close()

    @staticmethod
    def error(payload: bytes) -> str:
        try:
            code = json.loads(payload or b"{}").get("error", {}).get("code")
        except (ValueError, AttributeError):
            code = None
        return (
            f" {code}"
            if isinstance(code, str) and re.fullmatch(r"[A-Za-z0-9_.]{1,80}", code)
            else ""
        )

    def get(self, path: str) -> dict:
        status, _, payload = self.call("GET", path)
        if status != 200:
            raise Refused(f"ARM GET recusado (HTTP {status}{self.error(payload)})")
        return json.loads(payload)

    def onedeploy(self, site: str, package_uri: str, location: str) -> str:
        body = {
            "location": location,
            "properties": {"packageUri": package_uri, "remoteBuild": False},
        }
        status, headers, payload = self.call(
            "PUT",
            f"{site}/extensions/onedeploy?api-version={ONEDEPLOY_API}",
            body,
            timeout=480,
        )
        if status in (200, 201):
            return f"concluído de forma síncrona (HTTP {status})"
        if status != 202:
            raise Refused(
                f"OneDeploy ARM recusado (HTTP {status}{self.error(payload)})"
            )
        return self.wait(headers)

    def wait(self, headers: dict[str, str]) -> str:
        async_operation = headers.get("azure-asyncoperation")
        monitor = async_operation or headers.get("location")
        if not monitor:
            raise Refused("OneDeploy ARM 202 sem Azure-AsyncOperation nem Location")
        url = urlsplit(monitor)
        if url.scheme != "https" or url.hostname != ARM_HOST:
            raise Refused("OneDeploy ARM: monitor assíncrono fora do ARM")
        path = url.path + (f"?{url.query}" if url.query else "")
        deadline = self.clock() + ASYNC_TIMEOUT
        retry = headers.get("retry-after", "10")
        while True:
            if self.clock() >= deadline:
                raise Refused(f"OneDeploy ARM sem estado final em {ASYNC_TIMEOUT}s")
            self.sleep(min(max(int(retry) if retry.isdigit() else 10, 5), 60))
            status, polled, payload = self.call("GET", path)
            retry = polled.get("retry-after", "10")
            if status == 202:
                continue
            if status not in (200, 201, 204):
                raise Refused(
                    f"OneDeploy ARM: operação assíncrona falhou (HTTP {status}{self.error(payload)})"
                )
            if not async_operation:
                return f"concluído (Location, HTTP {status})"
            state = json.loads(payload or b"{}").get("status")
            if state == "Succeeded":
                return "concluído (Azure-AsyncOperation Succeeded)"
            if state in ("Failed", "Canceled"):
                raise Refused(f"OneDeploy ARM terminou em {state}{self.error(payload)}")
            if not isinstance(state, str):
                raise Refused("OneDeploy ARM: Azure-AsyncOperation sem status")

    def indexed(self, site: str, expected: set[str]) -> list[str]:
        for attempt in range(INDEXING_TRIES):
            listing = self.get(f"{site}/functions?api-version={SITES_API}")
            names = {
                item["name"].rsplit("/", 1)[-1] for item in listing.get("value", [])
            }
            if expected <= names:
                return sorted(names)
            if attempt < INDEXING_TRIES - 1:
                self.sleep(INDEXING_DELAY)
        raise Refused(
            f"Funções não indexadas em {INDEXING_TRIES * INDEXING_DELAY}s: {', '.join(sorted(expected))}"
        )


def publish(args: argparse.Namespace) -> dict[str, Any]:
    site = args.site_id
    if not re.fullmatch(
        r"/subscriptions/[0-9a-f-]{36}/resourceGroups/[\w.-]+/providers/Microsoft\.Web/sites/[\w-]+",
        site,
    ):
        raise Refused("ID do site fora do formato ARM esperado")
    package_sha = verify_blob(
        args.account, args.container, args.blob, Path(args.package)
    )
    sas = user_delegation_sas(
        args.account, args.container, args.blob, args.principal, args.tenant
    )
    host, path = (
        f"{args.account}.blob.core.windows.net",
        f"/{args.container}/{args.blob}",
    )
    probes = check_source_access(host, path, sas)
    bearer = (
        az(
            "account",
            "get-access-token",
            "--resource",
            f"https://{ARM_HOST}/",
            "--query",
            "accessToken",
            "--output",
            "tsv",
            label="Token ARM",
        )
        .decode()
        .strip()
    )
    if not bearer:
        raise Refused("Token ARM ausente")
    arm = Arm(bearer)
    location = arm.get(f"{site}?api-version={SITES_API}")["location"]
    outcome = arm.onedeploy(site, f"https://{host}{path}?{sas}", location)
    names = arm.indexed(site, set(args.functions.split(",")))
    return {
        "app": args.app,
        "route": "ARM OneDeploy, packageUri com User Delegation SAS (r, blob, https, 10 min)",
        "identity": "ci-deploy (OIDC)",
        "package_sha256": package_sha,
        "source_probes": probes,
        "onedeploy": outcome,
        "functions": names,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    command = sub.add_parser("publish")
    for name in (
        "app",
        "site-id",
        "account",
        "container",
        "blob",
        "package",
        "principal",
        "tenant",
        "functions",
    ):
        command.add_argument(f"--{name}", required=True)
    args = parser.parse_args(argv)
    try:
        print(json.dumps(publish(args), ensure_ascii=False, sort_keys=True))
    except Refused as exc:
        print(f"BLOCKED: {exc}", file=sys.stderr)
        return 3
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(
            f"BLOCKED: resposta ou arquivo inconclusivo ({type(exc).__name__})",
            file=sys.stderr,
        )
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
