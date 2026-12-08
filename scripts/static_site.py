"""Publicação do frontend na Static Web Apps com o cliente oficial da Microsoft (StaticSitesClient).

O Quality baixa o cliente, confere o SHA-256 fixado aqui e o executa sem credenciais cloud. O Apply usa esse mesmo
binário para enviar os arquivos já compilados. O deployment token só existe em memória e no ambiente do processo do
cliente, que roda como outro usuário, sem acesso à sessão Azure do job. O comando rotate invalida o token e roda em
uma etapa própria do workflow, também depois de falha ou cancelamento.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import frontend
import onedeploy
from pipeline import Refused

# Canal stable de https://aka.ms/swalocaldeploy em 08/12/2026, publicado em 29/10/2026. É o binário usado pelo SWA CLI.
CLIENT = "StaticSitesClient"
CLIENT_URL = (
    "https://swalocaldeployv2-bndtgugjgqc3dhdx.b01.azurefd.net/downloads/"
    "a58ffd5ddfced557500b295844f2490acc313951/linux/StaticSitesClient"
)
CLIENT_SHA256 = "0a3c8166b05fa427ed57386d9ba3d82d4f3f3e4f66fabc26c1f934fa705458fa"
# Exceção temporária só para este binário (.NET 8.0.32, fora de suporte). Sem renovação automática. Não afeta o Cleanup.
EXCEPTION_LAST_DAY = date(2026, 12, 27)
# Acesso do usuário do cliente: um caminho por linha na saída, só quando ele consegue ler ou escrever.
REACH = (
    "import os,sys\n"
    "for p in sys.argv[1:]:\n"
    " if os.access(p, os.R_OK) or os.access(p, os.W_OK): print(p)"
)
CONTROL = "/usr/bin/python3"
# Lê o ambiente pela entrada padrão: o token não passa por argumento, arquivo nem pelo ambiente do sudo.
LAUNCH = (
    "import json,os,sys; os.execve(sys.argv[1], sys.argv[1:2], json.load(sys.stdin))"
)
SANDBOX = ("sudo", "-n", "-u", "nobody", "timeout", "-k", "10", "480")
COMPLETE = "Deployment Complete"
INVALID_KEY = "deployment_token provided was invalid"
API = "2024-11-01"
KEY = re.compile(r"[A-Za-z0-9-]{20,300}")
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


def confined(private: list[Path], sandbox: tuple[str, ...] = SANDBOX) -> None:
    """Recusa se o usuário do cliente alcança a sessão Azure, o bundle, o ambiente do job ou sudo."""
    paths = [*map(str, private), f"/proc/{os.getpid()}/environ"]
    if not all(os.path.lexists(path) for path in paths):
        raise Refused("isolamento do cliente: caminho privado ausente")

    def run(*command: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [*sandbox, *command],
            capture_output=True,
            text=True,
            cwd="/",
            env={"PATH": "/usr/bin:/bin"},
            check=False,
        )

    reach = run(CONTROL, "-I", "-c", REACH, CONTROL, *paths)
    # O próprio interpretador é o controle positivo: sem ele na saída, a sonda não vale.
    if reach.returncode or reach.stdout.splitlines() != [CONTROL]:
        raise Refused("isolamento do cliente: acesso inesperado ou sonda inconclusiva")
    if run("sudo", "-n", "true").returncode == 0:
        raise Refused("isolamento do cliente: sudo disponível")


def verified(client: Path) -> bytes:
    if datetime.now(UTC).date() > EXCEPTION_LAST_DAY:
        raise Refused(
            f"exceção do cliente de publicação expirada em {EXCEPTION_LAST_DAY}"
        )
    data = client.read_bytes()
    if frontend.digest(data) != CLIENT_SHA256:
        raise Refused("cliente de publicação diverge do SHA-256 fixado")
    return data


def sanitized(output: str, key: str) -> str:
    """Saída do cliente para diagnóstico: sem token, query string, valor longo ou comando de workflow."""
    text = output.replace(key, "***")
    text = re.sub(r"\?[^\s\"']+", "?***", text)
    text = re.sub(r"[A-Za-z0-9+/=_-]{40,}", "***", text).replace("::", ": :")
    return "\n".join(text.splitlines()[-25:])


def upload(
    client: Path, files: dict[str, bytes], key: str, sandbox: tuple[str, ...] = SANDBOX
) -> tuple[int, str]:
    """Executa o cliente sobre os arquivos prontos, sem build, e devolve o código de saída e a saída."""
    data = verified(client)
    # Fora do diretório privado do job: o usuário do cliente lê o site e só escreve em run.
    with tempfile.TemporaryDirectory(
        prefix="ecel-site-", dir="/tmp", ignore_cleanup_errors=True
    ) as name:
        base = Path(name)
        site, run, binary = base / "site", base / "run", base / CLIENT
        for path, content in files.items():
            (site / path).parent.mkdir(parents=True, exist_ok=True)
            (site / path).write_bytes(content)
        binary.write_bytes(data)
        run.mkdir()
        for path in (base, binary, site, *(p for p in site.rglob("*") if p.is_dir())):
            path.chmod(0o755)
        for path in (p for p in site.rglob("*") if p.is_file()):
            path.chmod(0o644)
        run.chmod(0o1777)
        environ = {
            "PATH": "/usr/bin:/bin",
            "HOME": str(run),
            "TMPDIR": str(run),
            "LANG": "C.UTF-8",
            "DEPLOYMENT_ACTION": "upload",
            "DEPLOYMENT_PROVIDER": "SwaCli",
            "DEPLOYMENT_TOKEN": key,
            "REPOSITORY_BASE": str(site),
            "APP_LOCATION": str(site),
            "CONFIG_FILE_LOCATION": str(site),
            "SKIP_APP_BUILD": "true",
            "SKIP_API_BUILD": "true",
            "VERBOSE": "false",
        }
        try:
            result = subprocess.run(
                [*sandbox, "/usr/bin/python3", "-I", "-c", LAUNCH, str(binary)],
                input=json.dumps(environ).encode(),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                cwd=run,
                env={"PATH": "/usr/bin:/bin"},
                check=False,
            )
        finally:
            # O que o cliente deixou em run pertence a outro usuário.
            if sandbox:
                subprocess.run(
                    [*sandbox, "/usr/bin/find", str(run), "-mindepth", "1", "-delete"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                )
        return result.returncode, result.stdout.decode(errors="replace")


def prepare(out: Path) -> str:
    """Quality: baixa o cliente fixado e comprova que ele executa isolado e recusa uma chave inválida."""
    with urllib.request.urlopen(CLIENT_URL, timeout=120) as response:
        data = response.read()
    out.mkdir(mode=0o700)
    (out / CLIENT).write_bytes(data)
    confined([out, out / CLIENT])
    key = "0" * 64
    code, output = upload(out / CLIENT, {"index.html": b"<!doctype html>"}, key)
    if code == 0 or INVALID_KEY not in output:
        raise Refused(
            f"cliente sem a recusa esperada (exit {code})\n{sanitized(output, key)}"
        )
    return (
        f"PASS: {CLIENT} {CLIENT_SHA256} isolado como nobody, chave inválida recusada"
    )


def session() -> onedeploy.Arm:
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
    return onedeploy.Arm(bearer.decode().strip())


def site_id(web: dict[str, Any]) -> str:
    if not SITE_ID.fullmatch(web["id"]):
        raise Refused("ID da Static Web App fora do formato esperado")
    return web["id"]


def read_key(arm: onedeploy.Arm, site: str) -> str:
    status, _, payload = arm.call("POST", f"{site}/listSecrets?api-version={API}")
    if status != 200:
        raise Refused(f"deployment token: HTTP {status}{arm.error(payload)}")
    key = json.loads(payload)["properties"]["apiKey"]
    if not isinstance(key, str) or not KEY.fullmatch(key):
        raise Refused("deployment token em formato inesperado")
    # O runner consome esta linha e passa a ocultar o valor. Vai para stderr porque o stdout do comando é gravado.
    print(f"::add-mask::{key}", file=sys.stderr, flush=True)
    return key


def publish(args: argparse.Namespace) -> dict[str, Any]:
    web = json.loads(args.web.read_text())
    site = site_id(web)
    verified(args.client)
    files = render(
        frontend.read(args.source, args.sha256, dict(os.environ)), web["config"]
    )
    azure = Path(os.environ["AZURE_CONFIG_DIR"])
    confined([azure, args.source, *args.source.iterdir(), args.web, args.client.parent])
    key = read_key(session(), site)
    code, output = upload(args.client, files, key)
    if code or COMPLETE not in output:
        raise Refused(f"publicação do frontend (exit {code})\n{sanitized(output, key)}")
    return {
        "app": "web",
        "route": "StaticSitesClient, arquivos prontos, deployment token só no processo",
        "client_sha256": CLIENT_SHA256,
        "web_manifest_sha256": args.sha256,
        "files": {name: frontend.digest(data) for name, data in sorted(files.items())},
    }


def rotate(arm: onedeploy.Arm, site: str) -> str:
    """Invalida o token. Só passa se o valor lido depois for outro."""
    before = None
    try:
        before = read_key(arm, site)
    except (Refused, onedeploy.Refused, ValueError, KeyError, TypeError):
        pass  # Sem a leitura anterior, a rotação é tentada do mesmo jeito, mas não fica comprovada.
    for delay in (5, 15, None):
        try:
            status, _, _ = arm.call(
                "POST",
                f"{site}/resetapikey?api-version={API}",
                {"properties": {"shouldUpdateRepository": False}},
            )
        except onedeploy.Refused:
            status = 0
        if status == 200:
            break
        if delay is None:
            raise Refused(f"rotação do deployment token recusada (HTTP {status})")
        arm.sleep(delay)
    for delay in (5, 15, None):
        if before is not None and read_key(arm, site) != before:
            return "PASS: deployment token rotacionado, valor anterior substituído"
        if before is None or delay is None:
            break
        arm.sleep(delay)
    raise Refused("rotação do deployment token não comprovada")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("prepare").add_argument("--out", type=Path, required=True)
    send = sub.add_parser("publish")
    for name in ("source", "client"):
        send.add_argument(f"--{name}", type=Path, required=True)
    send.add_argument("--sha256", required=True)
    for item in (send, sub.add_parser("rotate")):
        item.add_argument("--web", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "prepare":
            print(prepare(args.out))
        elif args.command == "publish":
            print(json.dumps(publish(args), ensure_ascii=False, sort_keys=True))
        else:
            site = site_id(json.loads(args.web.read_text()))
            print(rotate(session(), site))
    except (Refused, onedeploy.Refused) as error:
        print(f"BLOCKED: {error}", file=sys.stderr)
        return 3
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(
            f"BLOCKED: resposta ou arquivo inconclusivo ({type(error).__name__})",
            file=sys.stderr,
        )
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
