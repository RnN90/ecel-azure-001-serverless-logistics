"""Frontend na Static Web Apps: site do ciclo, zipdeploy via ARM e SAS fora das mensagens."""

import json
import sys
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
URI = "https://acct.blob.core.windows.net/c/site.zip?sig=mock-signature"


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


def test_zipdeploy_follows_the_async_operation():
    monitor = {"azure-asyncoperation": "https://management.azure.com/op?x=1"}
    arm = Arm((202, monitor, b""), (200, {}, b'{"status": "Succeeded"}'))
    assert "Succeeded" in static_site.zipdeploy(arm, SITE, URI)
    assert arm.calls[0] == (
        "POST",
        f"{SITE}/zipdeploy?api-version=2024-11-01",
        {"properties": {"appZipUrl": URI}},
    )


@pytest.mark.parametrize(
    "replies",
    [
        [(403, {}, b'{"error": {"code": "AuthorizationFailed", "message": "sig="}}')],
        [(202, {}, b"")],
        [(202, {"location": "https://outro.example/op"}, b"")],
        [
            (202, {"azure-asyncoperation": "https://management.azure.com/op"}, b""),
            (200, {}, b'{"status": "Failed"}'),
        ],
    ],
)
def test_zipdeploy_failure_never_exposes_the_sas(replies):
    with pytest.raises((static_site.Refused, onedeploy.Refused)) as error:
        static_site.zipdeploy(Arm(*replies), SITE, URI)
    assert "sig" not in str(error.value)


def test_only_the_static_site_of_the_lab_is_published(tmp_path, capsys):
    web = tmp_path / "web.json"
    web.write_text(
        json.dumps({"id": SITE.replace("azure001-lab", "outro"), "config": CONFIG})
    )
    options = {"source": tmp_path, "web": web, "package": tmp_path / "site.zip"}
    names = ("sha256", "account", "container", "blob", "principal", "tenant")
    options |= dict.fromkeys(names, "x")
    argv = [part for key, value in options.items() for part in (f"--{key}", str(value))]
    assert static_site.main(argv) == 3
    assert "Static Web App" in capsys.readouterr().err


def test_deployment_token_is_never_read():
    sources = [
        *(ROOT / "terraform").rglob("*.tf"),
        *(ROOT / ".github").rglob("*.yml"),
        *(ROOT / "scripts").glob("*.py"),
    ]
    for path in sources:
        if ".terraform" not in path.parts:
            text = path.read_text().lower()
            assert "listsecrets" not in text and "staticwebapp secrets" not in text
            assert 'resource "azurerm_static_web_app"' not in text
