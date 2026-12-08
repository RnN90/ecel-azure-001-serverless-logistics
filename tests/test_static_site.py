"""Frontend na Static Web Apps: site do ciclo, cliente oficial e deployment token transitório."""

import json
import subprocess
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import frontend
import onedeploy
import static_site

INDEX = b"<meta content=\"connect-src 'self'\">"
CONFIG = {"api_url": "https://apim.example.net/logistics", "auth": {"client_id": "x"}}
SITE = (
    "/subscriptions/00000000-0000-0000-0000-00000000000c/resourceGroups/rg-ecel-azure001-lab"
    "/providers/Microsoft.Web/staticSites/web"
)
KEY, NEW = "a1" * 30, "b2" * 30
FILES = {"index.html": b"<html>", "assets/a.js": b"js"}


def test_render_only_adds_the_cycle_configuration():
    files = {"index.html": INDEX, "assets/a.js": b"js"}
    site = static_site.render(files, CONFIG)
    assert set(site) == {*files, "config.json", "staticwebapp.config.json"}
    assert site["assets/a.js"] == b"js" and json.loads(site["config.json"]) == CONFIG
    connect = (
        "connect-src 'self' https://apim.example.net https://login.microsoftonline.com"
    )
    assert site["index.html"] == INDEX.replace(b"connect-src 'self'", connect.encode())
    settings = json.loads(site["staticwebapp.config.json"])
    policy = settings["globalHeaders"]["Content-Security-Policy"]
    assert f"{connect};" in policy and "default-src 'none'" in policy
    assert "unsafe" not in policy and "*" not in policy
    assert {"route": "/.auth/*", "statusCode": 404} in settings["routes"]
    for name, value in frontend.HEADERS.items():
        headers = {k.lower(): v for k, v in settings["globalHeaders"].items()}
        assert headers[name] == value
    with pytest.raises(static_site.Refused):
        static_site.render(files, {"api_url": "https://a.example; script-src *"})


class Arm(onedeploy.Arm):
    def __init__(self, *replies):
        super().__init__("token", sleep=lambda _: None)
        self.replies, self.calls = list(replies), []

    def call(self, method, path, body=None, timeout=120):
        self.calls.append((method, path, body))
        return self.replies.pop(0)


@pytest.fixture(autouse=True)
def exception_in_force(monkeypatch):
    monkeypatch.setattr(static_site, "EXCEPTION_LAST_DAY", date.max)


def test_client_exception_is_bound_to_the_hash_and_to_the_last_day(client, monkeypatch):
    fake = client("")
    assert static_site.verified(fake)
    yesterday = datetime.now(UTC).date() - timedelta(days=1)
    monkeypatch.setattr(static_site, "EXCEPTION_LAST_DAY", yesterday)
    with pytest.raises(static_site.Refused, match="expirada"):
        static_site.verified(fake)
    source = (ROOT / "scripts/static_site.py").read_text()
    assert "EXCEPTION_LAST_DAY = date(2026, 12, 27)" in source


@pytest.mark.parametrize(
    ("reach", "sudo", "message"),
    [
        ((0, "/usr/bin/python3\n"), 1, None),
        ((0, "/usr/bin/python3\n/az\n"), 1, "acesso"),
        ((0, ""), 1, "inconclusiva"),
        ((1, "/usr/bin/python3\n"), 1, "inconclusiva"),
        ((0, "/usr/bin/python3\n"), 0, "sudo"),
    ],
)
def test_client_user_must_not_reach_the_job(
    tmp_path, monkeypatch, reach, sudo, message
):
    def run(command, **_):
        code, out = (sudo, "") if command[-1] == "true" else reach
        return subprocess.CompletedProcess(command, code, out, "")

    monkeypatch.setattr(static_site.subprocess, "run", run)
    if message is None:
        static_site.confined([tmp_path])
        with pytest.raises(static_site.Refused, match="ausente"):
            static_site.confined([tmp_path / "ausente"])
    else:
        with pytest.raises(static_site.Refused, match=message):
            static_site.confined([tmp_path])


def secret(key):
    return 200, {}, json.dumps({"properties": {"apiKey": key}}).encode()


@pytest.fixture
def client(tmp_path, monkeypatch):
    """Cliente simulado, com o SHA-256 dele no lugar do fixado. Registra o que recebeu."""

    def make(body):
        path = tmp_path / "client"
        path.write_text("#!/usr/bin/python3 -I\nimport json, os, pathlib, sys\n" + body)
        monkeypatch.setattr(
            static_site, "CLIENT_SHA256", frontend.digest(path.read_bytes())
        )
        return path

    return make


def test_client_receives_only_ready_files_and_the_token_by_environment(
    client, monkeypatch
):
    monkeypatch.setenv("ACTIONS_ID_TOKEN_REQUEST_TOKEN", "oidc")
    monkeypatch.setenv("AZURE_CONFIG_DIR", "/az")
    fake = client(
        "root = pathlib.Path(os.environ['APP_LOCATION'])\n"
        "files = {str(p.relative_to(root)): p.read_text() for p in root.rglob('*') if p.is_file()}\n"
        "on_disk = [str(p) for p in root.parent.rglob('*') if p.is_file() and os.environ['DEPLOYMENT_TOKEN'].encode() in p.read_bytes()]\n"
        "print(json.dumps([sys.argv[1:], dict(os.environ), files, on_disk]))\n"
    )
    code, output = static_site.upload(fake, FILES, KEY, sandbox=())
    argv, environ, files, on_disk = json.loads(output)
    assert (code, argv, on_disk) == (0, [], [])
    assert files == {name: data.decode() for name, data in FILES.items()}
    assert environ["DEPLOYMENT_TOKEN"] == KEY
    assert environ["SKIP_APP_BUILD"] == environ["SKIP_API_BUILD"] == "true"
    assert not {"ACTIONS_ID_TOKEN_REQUEST_TOKEN", "AZURE_CONFIG_DIR"} & set(environ)
    assert not Path(environ["APP_LOCATION"]).exists()


def test_client_with_another_hash_never_runs(tmp_path, monkeypatch):
    (tmp_path / "client").write_bytes(b"outro")
    monkeypatch.setattr(static_site.subprocess, "run", lambda *a, **k: pytest.fail())
    with pytest.raises(static_site.Refused, match="SHA-256"):
        static_site.upload(tmp_path / "client", FILES, KEY)


@pytest.mark.parametrize(
    ("code", "output", "ok"),
    [
        (0, "Deployment Complete :)", True),
        (0, "deployment_token was not provided.", False),
        (1, f"falha {KEY} https://blob.example/app.zip?sig=abc ::set-output::x", False),
    ],
)
def test_publication_result_never_exposes_the_token(
    tmp_path, monkeypatch, capsys, code, output, ok
):
    web = tmp_path / "web.json"
    web.write_text(json.dumps({"id": SITE, "config": CONFIG}))
    monkeypatch.setattr(static_site, "verified", lambda _: b"")
    monkeypatch.setattr(static_site, "confined", lambda _: None)
    monkeypatch.setenv("AZURE_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(frontend, "read", lambda *_: {"index.html": INDEX})
    monkeypatch.setattr(static_site, "session", lambda: Arm(secret(KEY)))
    monkeypatch.setattr(static_site, "upload", lambda *_: (code, output))
    argv = ["publish", "--source", str(tmp_path), "--client", "x", "--sha256", "x"]
    assert static_site.main([*argv, "--web", str(web)]) == (0 if ok else 3)
    printed = capsys.readouterr()
    mask, _, rest = printed.err.partition("\n")
    # A única linha com o token é a máscara, emitida antes de executar o cliente e consumida pelo runner.
    assert mask == f"::add-mask::{KEY}"
    assert KEY not in printed.out + rest
    assert "sig=" not in rest and "::" not in rest
    assert ok == ("client_sha256" in printed.out)


def test_rotation_passes_only_when_the_key_changes():
    arm = Arm(secret(KEY), (500, {}, b""), (200, {}, b""), secret(KEY), secret(NEW))
    assert "rotacionado" in static_site.rotate(arm, SITE)
    assert arm.calls[1] == (
        "POST",
        f"{SITE}/resetapikey?api-version=2024-11-01",
        {"properties": {"shouldUpdateRepository": False}},
    )


@pytest.mark.parametrize(
    "replies",
    [
        [secret(KEY), *[(403, {}, b"")] * 3],
        [secret(KEY), (200, {}, b""), *[secret(KEY)] * 3],
        [(403, {}, b""), (200, {}, b"")],
    ],
)
def test_rotation_failure_blocks(replies):
    arm = Arm(*replies)
    with pytest.raises(static_site.Refused, match="rotação") as error:
        static_site.rotate(arm, SITE)
    assert KEY not in str(error.value)
    assert any("resetapikey" in path for _, path, _ in arm.calls)


@pytest.mark.parametrize("command", ["publish", "rotate"])
def test_only_the_static_site_of_the_lab_is_used(tmp_path, capsys, command):
    web = tmp_path / "web.json"
    web.write_text(
        json.dumps({"id": SITE.replace("azure001-lab", "outro"), "config": CONFIG})
    )
    argv = [command, "--web", str(web)]
    if command == "publish":
        argv += ["--source", "x", "--client", "x", "--sha256", "x"]
    assert static_site.main(argv) == 3
    assert "Static Web App" in capsys.readouterr().err


def test_rotation_step_always_follows_the_publication():
    deploy = (ROOT / ".github/workflows/deploy.yml").read_text()
    apply = deploy[deploy.index("\n  apply:") : deploy.index("\n  acceptance:")]
    publish, rotation = (
        apply.index("static_site.py publish"),
        apply.index("static_site.py rotate"),
    )
    assert publish < rotation and deploy.count("static_site.py") == 2
    condition = "if: ${{ always() && steps.site.outcome != 'skipped' }}"
    assert publish < apply.index(condition) < rotation
    # O Cleanup não baixa nem executa o cliente.
    quality = (ROOT / ".github/workflows/quality-gates.yml").read_text()
    step = quality[quality.index("- name: Cliente de publicação") :]
    assert "if: ${{ github.workflow != 'Cleanup' }}" in step.split("run:")[0]
    assert "static_site" not in (ROOT / ".github/workflows/cleanup.yml").read_text()


def test_deployment_token_stays_out_of_terraform_and_secrets():
    for path in (ROOT / "terraform").rglob("*.tf"):
        if ".terraform" not in path.parts:
            text = path.read_text().lower()
            assert "listsecrets" not in text and "apikey" not in text
            assert 'resource "azurerm_static_web_app"' not in text
    for path in (ROOT / ".github").rglob("*.yml"):
        text = path.read_text().lower()
        assert "deployment_token" not in text and "listsecrets" not in text
