import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import quote

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import onedeploy

FIXTURES = ROOT / "tests" / "fixtures" / "azure-responses"
PRINCIPAL = "00000000-0000-0000-0000-0000000000d1"
TENANT = "00000000-0000-0000-0000-0000000000d2"
NOW = datetime(2026, 12, 5, 12, 0, 0, tzinfo=UTC)
SECRET = "mock-signature"


def az_403():
    stderr = (FIXTURES / "az-storage-403.txt").read_text()
    return onedeploy.Refused(
        f"x: Azure CLI recusou (exit 1, {onedeploy.az_code(stderr)})"
    )


def sas(**override):
    fields = {
        "st": "2026-12-05T11:59:00Z",
        "se": "2026-12-05T12:10:00Z",
        "skt": "2026-12-05T11:59:00Z",
        "ske": "2026-12-05T12:10:00Z",
        "sks": "b",
        "skoid": PRINCIPAL,
        "sktid": TENANT,
        "sp": "r",
        "sr": "b",
        "spr": "https",
        "sv": "2025-11-05",
        "sig": SECRET,
    } | override
    return "&".join(
        f"{k}={quote(v, safe='')}" for k, v in fields.items() if v is not None
    ).encode()


def runner(*results):
    calls = []

    def run(*args, label):
        calls.append(args)
        item = results[min(len(calls), len(results)) - 1]
        if isinstance(item, Exception):
            raise item
        return item

    return run, calls


def issue(run):
    sleeps = []
    value = onedeploy.user_delegation_sas(
        "acct",
        "c",
        "b.zip",
        PRINCIPAL,
        TENANT,
        run=run,
        sleep=sleeps.append,
        now=lambda: NOW,
    )
    return value, sleeps


def test_real_cli_403_text_is_classified_as_propagation():
    assert (
        onedeploy.az_code((FIXTURES / "az-storage-403.txt").read_text())
        == "AuthorizationPermissionMismatch"
    )


def test_sas_waits_for_rbac_propagation_with_bounded_backoff():
    run, calls = runner(az_403(), az_403(), sas())
    value, sleeps = issue(run)
    assert "sig=" in value and sleeps == [10, 20] and len(calls) == 3
    assert (
        "--as-user" in calls[0]
        and ("--permissions", "r") == calls[0][calls[0].index("--permissions") :][:2]
    )


def test_sas_propagation_never_resolving_fails_closed_after_backoff():
    run, calls = runner(az_403())
    with pytest.raises(
        onedeploy.Refused,
        match=r"após 340s de backoff \(AuthorizationPermissionMismatch\)",
    ):
        issue(run)
    assert len(calls) == len(onedeploy.PERMISSION_BACKOFF) + 1


@pytest.mark.parametrize(
    "code", ["AuthorizationFailure", "AuthenticationFailed", "sem código classificado"]
)
def test_other_refusals_are_not_retried(code):
    run, calls = runner(onedeploy.Refused(f"x: Azure CLI recusou (exit 1, {code})"))
    with pytest.raises(onedeploy.Refused, match=code):
        issue(run)
    assert len(calls) == 1


@pytest.mark.parametrize(
    "override",
    [
        {"sp": "rw"},
        {"sr": "c"},
        {"spr": "https,http"},
        {"skoid": "00000000-0000-0000-0000-0000000000ff"},
        {"sktid": "00000000-0000-0000-0000-0000000000ff"},
        {"se": "2026-12-05T13:00:00Z"},
        {"ske": "2026-12-06T12:10:00Z"},
    ],
)
def test_sas_out_of_scope_is_refused_without_leaking_signature(override):
    run, _ = runner(sas(**override))
    with pytest.raises(onedeploy.Refused, match="fora do escopo") as error:
        issue(run)
    assert SECRET not in str(error.value)


def test_blob_must_match_approved_package(tmp_path):
    package = tmp_path / "ingestion-release.zip"
    package.write_bytes(b"approved")

    def run(*args, label):
        Path(args[args.index("--file") + 1]).write_bytes(blob)
        return b""

    blob = b"approved"
    assert (
        onedeploy.verify_blob("a", "c", "b", package, run=run)
        == onedeploy.hashlib.sha256(b"approved").hexdigest()
    )
    blob = b"tampered"
    with pytest.raises(onedeploy.Refused, match="diverge"):
        onedeploy.verify_blob("a", "c", "b", package, run=run)


def reply(status, header=None, body=b""):
    chunks = [body, b""]
    return SimpleNamespace(
        status=status,
        getheader=lambda n: header if n == "x-ms-error-code" else None,
        read=lambda *_: chunks.pop(0) if chunks else b"",
    )


def probes(anonymous):
    with patch.object(onedeploy, "HTTPSConnection") as https:
        https.return_value.getresponse.side_effect = [
            reply(206),
            reply(403, "AuthenticationFailed"),
            anonymous,
        ]
        return onedeploy.check_source_access(
            "st.blob.core.windows.net", "/c/b.zip", f"sig={SECRET}", connect=https
        )


def test_real_headerless_409_is_a_valid_anonymous_denial():
    result = probes(
        reply(409, None, (FIXTURES / "storage-anonymous-409.xml").read_bytes())
    )
    assert result[-1] == "Negativa anônima: PASS (HTTP 409 PublicAccessNotPermitted)"
    assert SECRET not in " ".join(result)


@pytest.mark.parametrize(
    "anonymous", [reply(409), reply(404, "ResourceNotFound"), reply(206), reply(200)]
)
def test_other_anonymous_outcomes_fail_closed(anonymous):
    with pytest.raises(onedeploy.Refused, match="Negativa anônima"):
        probes(anonymous)


class FakeArm(onedeploy.Arm):
    def __init__(self, responses):
        super().__init__("token", sleep=self.record_sleep, clock=self.tick)
        self.responses, self.requests, self.sleeps, self.now = (
            list(responses),
            [],
            [],
            0.0,
        )

    def record_sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds

    def tick(self):
        return self.now

    def call(self, method, path, body=None, timeout=120):
        self.requests.append((method, path, body))
        return self.responses.pop(0)


SITE = "/subscriptions/00000000-0000-0000-0000-00000000000c/resourceGroups/rg/providers/Microsoft.Web/sites/fn"
MONITOR = {
    "azure-asyncoperation": "https://management.azure.com/subscriptions/x/operations/1?api-version=1",
    "retry-after": "15",
}


def fixture(name):
    return (FIXTURES / name).read_bytes()


def test_async_onedeploy_polls_until_succeeded_without_exposing_package_uri():
    arm = FakeArm(
        [
            (202, MONITOR, b""),
            (200, {}, fixture("arm-async-inprogress.json")),
            (200, {}, fixture("arm-async-succeeded.json")),
        ]
    )
    uri = f"https://st.blob.core.windows.net/c/b.zip?sig={SECRET}"
    assert (
        arm.onedeploy(SITE, uri, "eastus2")
        == "concluído (Azure-AsyncOperation Succeeded)"
    )
    assert arm.sleeps == [15, 10]
    assert arm.requests[0][2]["properties"] == {"packageUri": uri, "remoteBuild": False}
    assert arm.requests[1][1] == "/subscriptions/x/operations/1?api-version=1"


def test_async_failure_and_timeout_and_foreign_monitor_fail_closed():
    arm = FakeArm([(202, MONITOR, b""), (200, {}, fixture("arm-async-failed.json"))])
    with pytest.raises(onedeploy.Refused, match="terminou em Failed DeploymentFailed"):
        arm.onedeploy(SITE, "uri", "eastus2")
    arm = FakeArm(
        [(202, MONITOR, b"")] + [(200, {}, fixture("arm-async-inprogress.json"))] * 200
    )
    with pytest.raises(onedeploy.Refused, match="sem estado final"):
        arm.onedeploy(SITE, "uri", "eastus2")
    arm = FakeArm([(202, {"location": "https://evil.example/op"}, b"")])
    with pytest.raises(onedeploy.Refused, match="fora do ARM"):
        arm.onedeploy(SITE, "uri", "eastus2")
    arm = FakeArm(
        [
            (
                403,
                {},
                b'{"error":{"code":"AuthorizationFailed","message":"secret detail"}}',
            )
        ]
    )
    with pytest.raises(onedeploy.Refused, match=r"HTTP 403 AuthorizationFailed\)$"):
        arm.onedeploy(SITE, "uri", "eastus2")


def test_location_monitor_completes_on_200():
    arm = FakeArm(
        [
            (202, {"location": "https://management.azure.com/op/2"}, b""),
            (202, {}, b""),
            (200, {}, b""),
        ]
    )
    assert arm.onedeploy(SITE, "uri", "eastus2") == "concluído (Location, HTTP 200)"


def test_indexing_waits_bounded_for_expected_functions():
    empty = (200, {}, json.dumps({"value": []}).encode())
    ready = (200, {}, json.dumps({"value": [{"name": "fn/ingest"}]}).encode())
    arm = FakeArm([empty, empty, ready])
    assert arm.indexed(SITE, {"ingest"}) == ["ingest"]
    arm = FakeArm([empty] * onedeploy.INDEXING_TRIES)
    with pytest.raises(onedeploy.Refused, match="não indexadas em 300s: ingest"):
        arm.indexed(SITE, {"ingest"})


def test_cli_returns_3_with_sanitized_message(capsys):
    assert (
        onedeploy.main(
            [
                "publish",
                "--app",
                "a",
                "--site-id",
                "invalid",
                "--account",
                "a",
                "--container",
                "c",
                "--blob",
                "b",
                "--package",
                "p",
                "--principal",
                PRINCIPAL,
                "--tenant",
                TENANT,
                "--functions",
                "ingest",
            ]
        )
        == 3
    )
    assert "BLOCKED: ID do site fora do formato ARM esperado" in capsys.readouterr().err
