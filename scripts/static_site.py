"""Publicação do frontend na Static Web Apps por zipdeploy via ARM, com a identidade federada da ci-deploy.

Mesma origem temporária do OneDeploy: blob no container WORM e User Delegation SAS de leitura do blob exato, HTTPS,
10 min. O SAS só existe em memória e no corpo da chamada ARM. Nenhum deployment token é lido.
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import frontend
import onedeploy
from pipeline import Refused

ZIPDEPLOY_API = "2024-11-01"
LOGIN = "https://login.microsoftonline.com"
SITE_ID = re.compile(
    r"/subscriptions/[0-9a-f-]{36}/resourceGroups/rg-ecel-azure001-lab/providers/Microsoft\.Web/staticSites/[\w-]+"
)


def render(files: dict[str, bytes], config: dict[str, Any]) -> dict[str, bytes]:
    """Arquivos do artifact, com a configuração deste ciclo e os headers do site."""
    api = urlsplit(config["api_url"])
    if api.scheme != "https" or not re.fullmatch(r"[a-z0-9.-]+", api.netloc):
        raise Refused("URL da API inválida")
    connect = f"connect-src 'self' https://{api.netloc} {LOGIN}"
    settings = {
        "globalHeaders": {
            "Cache-Control": "no-cache",
            "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
            f"{connect}; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
            "Referrer-Policy": "no-referrer",
            "Strict-Transport-Security": "max-age=31536000",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
        },
        "routes": [
            # O login é do Entra ID pela aplicação; a autenticação embutida do serviço fica desligada.
            {"route": "/.auth/*", "statusCode": 404},
            {"route": "/config.json", "headers": {"Cache-Control": "no-store"}},
            {
                "route": "/assets/*",
                "headers": {"Cache-Control": "public, max-age=31536000, immutable"},
            },
        ],
    }
    return {
        **files,
        "index.html": files["index.html"].replace(
            frontend.SELF.encode(), connect.encode()
        ),
        "config.json": json.dumps(config).encode(),
        "staticwebapp.config.json": json.dumps(settings).encode(),
    }


def zipdeploy(arm: onedeploy.Arm, site: str, package_uri: str) -> str:
    status, headers, payload = arm.call(
        "POST",
        f"{site}/zipdeploy?api-version={ZIPDEPLOY_API}",
        {"properties": {"appZipUrl": package_uri}},
        timeout=480,
    )
    if status == 200:
        return "concluído de forma síncrona (HTTP 200)"
    if status != 202:
        raise Refused(f"zipdeploy ARM recusado (HTTP {status}{arm.error(payload)})")
    return arm.wait(headers)


def publish(args: argparse.Namespace) -> dict[str, Any]:
    web = json.loads(args.web.read_text())
    if not SITE_ID.fullmatch(web["id"]):
        raise Refused("ID da Static Web App fora do formato esperado")
    files = frontend.read(args.source, args.sha256, dict(os.environ))
    frontend.archive(render(files, web["config"]), args.package)
    onedeploy.az(
        "storage",
        "blob",
        "upload",
        "--auth-mode",
        "login",
        "--account-name",
        args.account,
        "--container-name",
        args.container,
        "--name",
        args.blob,
        "--file",
        str(args.package),
        "--overwrite",
        "false",
        "--output",
        "none",
        label="Envio do site ao container WORM",
    )
    package_sha = onedeploy.verify_blob(
        args.account, args.container, args.blob, args.package
    )
    sas = onedeploy.user_delegation_sas(
        args.account, args.container, args.blob, args.principal, args.tenant
    )
    host = f"{args.account}.blob.core.windows.net"
    path = f"/{args.container}/{args.blob}"
    probes = onedeploy.check_source_access(host, path, sas)
    bearer = onedeploy.az(
        "account",
        "get-access-token",
        "--resource",
        f"https://{onedeploy.ARM_HOST}/",
        "--query",
        "accessToken",
        "--output",
        "tsv",
        label="Token ARM",
    )
    arm = onedeploy.Arm(bearer.decode().strip())
    return {
        "app": "web",
        "route": "ARM zipdeploy, appZipUrl com User Delegation SAS (r, blob, https, 10 min)",
        "web_manifest_sha256": args.sha256,
        "package_sha256": package_sha,
        "source_probes": probes,
        "zipdeploy": zipdeploy(arm, web["id"], f"https://{host}{path}?{sas}"),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for name in ("source", "web", "package"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    for name in ("sha256", "account", "container", "blob", "principal", "tenant"):
        parser.add_argument(f"--{name}", required=True)
    try:
        result = publish(parser.parse_args(argv))
    except (Refused, onedeploy.Refused) as error:
        print(f"BLOCKED: {error}", file=sys.stderr)
        return 3
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(
            f"BLOCKED: resposta ou arquivo inconclusivo ({type(error).__name__})",
            file=sys.stderr,
        )
        return 3
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
