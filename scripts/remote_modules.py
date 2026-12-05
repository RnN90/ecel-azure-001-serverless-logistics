"""Módulos remotos do root do LAB: descoberta no HCL e verificação offline da aquisição.

A aquisição é a única etapa com rede (`make terraform-modules`, ou o passo do CI: `terraform get`). Os gates
seguintes conferem o que foi adquirido contra o HCL, o manifest e o SHA fixado e não acessam a rede. Sem
argumentos, imprime o diretório verificado de cada módulo remoto (um por linha) para os gates do Makefile.
"""

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LAB = ROOT / "terraform/environments/lab"
GIT_REF = re.compile(
    r"^git::https://github\.com/RnN90/ecel-modules\.git//([^?]+)\?ref=([0-9a-f]{40})$"
)
MODULE_BLOCK = re.compile(
    r'^module "([A-Za-z0-9_-]+)" \{\n(.*?)^\}', re.MULTILINE | re.DOTALL
)
SOURCE = re.compile(r'^\s+source\s*=\s*"([^"]+)"', re.MULTILINE)


def declared_modules(lab: Path = LAB) -> dict[str, str]:
    """Chamadas `module` do root (formatado pelo `terraform fmt`) e o source declarado de cada uma."""
    declared = {}
    for path in sorted(lab.glob("*.tf")):
        for name, body in MODULE_BLOCK.findall(path.read_text()):
            source = SOURCE.search(body)
            if source is None:
                raise SystemExit(f"Módulo {name} sem source em {path.name}.")
            declared[name] = source.group(1)
    return declared


def acquired_modules(lab: Path = LAB) -> dict[str, Path]:
    """Todos os módulos remotos do root, conferidos sem rede contra o manifest de `terraform get`.

    Para cada chamada com source Git declarada no HCL: a entrada do manifest tem a mesma key e o mesmo
    source, o diretório é `.terraform/modules/<key>/<subdiretório do source>`, o clone está no commit exato
    do `ref` e sem alteração local. Fonte fora do catálogo ou sem SHA completo, módulo não declarado no
    manifest ou entrada Git do manifest sem chamada no HCL recusam. Retorna o diretório consumido por key.
    """
    manifest = lab / ".terraform/modules/modules.json"
    if not manifest.is_file():
        raise SystemExit(
            "Módulos remotos não adquiridos: execute `make terraform-modules` antes."
        )
    declared = {
        name: source
        for name, source in declared_modules(lab).items()
        if not source.startswith(("./", "../"))
    }
    entries = {
        item["Key"]: item
        for item in json.loads(manifest.read_text())["Modules"]
        if item["Source"].startswith("git::")
    }
    if set(entries) - set(declared):
        raise SystemExit(
            "Manifest com módulos Git não declarados no root: "
            + ", ".join(sorted(set(entries) - set(declared)))
        )
    remote = {}
    packages: dict[str, list[str]] = {}
    for key, source in sorted(declared.items()):
        match = GIT_REF.fullmatch(source)
        if not match:
            raise SystemExit(
                f"Módulo {key}: fonte fora do catálogo ou sem SHA completo: {source}"
            )
        item = entries.get(key)
        if item is None or item["Source"] != source:
            raise SystemExit(
                f"Módulo {key} ausente do manifest ou adquirido de outra fonte: execute `make terraform-modules`."
            )
        expected = f".terraform/modules/{key}/{match.group(1)}"
        if item["Dir"] != expected or not (lab / expected).is_dir():
            raise SystemExit(f"Módulo {key}: diretório adquirido diverge do source.")
        packages.setdefault(
            source.split("//")[0] + "?ref=" + match.group(2), []
        ).append(key)
        remote[key] = lab / expected
    for package, keys in packages.items():
        verify_package(lab / ".terraform/modules", package.rsplit("=", 1)[1], keys)
    return remote


def tree(directory: Path) -> dict[str, str]:
    return {
        path.relative_to(directory).as_posix(): hashlib.sha256(
            path.read_bytes()
        ).hexdigest()
        for path in sorted(directory.rglob("*"))
        # O terraform get não copia entradas ocultas (.git, .github, lockfiles do catálogo) para as cópias.
        if path.is_file()
        and not any(part.startswith(".") for part in path.relative_to(directory).parts)
    }


def verify_package(modules: Path, sha: str, keys: list[str]) -> None:
    """O `terraform get` clona cada pacote (repositório + ref) uma vez e copia o conteúdo, sem `.git`, para
    as demais keys. Exige exatamente um clone no commit do ref e sem alteração, e cópias idênticas a ele."""
    clones = [key for key in keys if (modules / key / ".git").exists()]
    if len(clones) != 1:
        raise SystemExit(
            f"Pacote {sha}: esperado um clone Git entre {', '.join(keys)}."
        )
    git = ["git", "-C", str(modules / clones[0])]
    head = subprocess.run(
        [*git, "rev-parse", "HEAD"], check=False, capture_output=True, text=True
    )
    dirty = subprocess.run(
        [*git, "status", "--porcelain", "--ignored"],
        check=False,
        capture_output=True,
        text=True,
    )
    if head.returncode or head.stdout.strip() != sha:
        raise SystemExit(
            f"Módulo {clones[0]} adquirido em commit diferente do ref fixado."
        )
    if dirty.returncode or dirty.stdout.strip():
        raise SystemExit(f"Módulo {clones[0]} adquirido com alterações locais.")
    reference = tree(modules / clones[0])
    for key in keys:
        if key != clones[0] and tree(modules / key) != reference:
            raise SystemExit(f"Módulo {key} difere do clone verificado no ref fixado.")


if __name__ == "__main__":
    for path in acquired_modules().values():
        print(path.relative_to(ROOT))
    sys.exit(0)
