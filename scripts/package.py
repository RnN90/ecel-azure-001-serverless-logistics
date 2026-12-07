"""Empacotamento determinístico de cada Function App.

Sem ``--site-packages`` gera o ZIP fonte. Com ``--site-packages`` gera o pacote
implantável no Flex sem remote build, com as dependências instaladas a partir
do lock com hashes em ``.python_packages/lib/site-packages``.
"""

import argparse
import inspect
from pathlib import Path
from typing import Any
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ".python_packages/lib/site-packages"


def shipped(path: Path) -> bytes:
    """Conteúdo do arquivo vendorizado, sem depender do host que instalou as wheels.

    Os scripts de console (``bin/``) não entram no pacote e têm shebang com o caminho absoluto do
    interpretador; suas linhas no RECORD tornariam o ZIP diferente em cada host.
    """
    content = path.read_bytes()
    if path.name != "RECORD" or not path.parent.name.endswith(".dist-info"):
        return content
    lines = content.decode().splitlines(keepends=True)
    return "".join(
        line for line in lines if not line.startswith(("bin/", "../"))
    ).encode()


def package(app: str, output: Path, site_packages: Path | None = None) -> None:
    source = ROOT / "functions" / app
    lock = source / "requirements.lock"
    if not lock.is_file():
        raise SystemExit(f"Lock transitivo ausente: {lock.relative_to(ROOT)}")
    files = {
        path.name: path for path in (source / "function_app.py", source / "host.json")
    }
    files.update({path.name: path for path in (ROOT / "src").glob("*.py")})
    files["requirements.txt"] = lock
    if site_packages is not None:
        for path in site_packages.rglob("*"):
            relative = path.relative_to(site_packages)
            if (
                path.is_file()
                and relative.parts[0] != "bin"
                and "__pycache__" not in relative.parts
                and path.suffix != ".pyc"
            ):
                files[f"{VENDOR}/{relative.as_posix()}"] = path
    output.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(output, "w") as bundle:
        for name, path in sorted(files.items()):
            entry = ZipInfo(name)
            entry.compress_type = ZIP_DEFLATED
            entry.external_attr = 0o100644 << 16
            bundle.writestr(entry, shipped(path))


def indexed(app: Any) -> list[str]:
    """Indexação do modelo v2 como o worker Python faz no host.

    Cada parâmetro da função precisa de um binding com o mesmo nome e cada binding, exceto ``$return``, precisa
    de um parâmetro; do contrário o host recusa com FunctionLoadError e o worker reinicia em loop.
    """
    names = []
    for function in app.get_functions():
        user = function.get_user_function()
        parameters = set(inspect.signature(user).parameters)
        bindings = {binding.name for binding in function.get_bindings()} - {"$return"}
        if parameters != bindings or not function.get_trigger():
            raise SystemExit(
                f"{function.get_function_name()}: parâmetros {sorted(parameters)} "
                f"diferentes dos bindings {sorted(bindings)}"
            )
        names.append(function.get_function_name())
    if not names:
        raise SystemExit("nenhuma função indexada")
    return names


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", choices=["ingestion", "consumer", "query"])
    parser.add_argument("output", type=Path)
    parser.add_argument("--site-packages", type=Path)
    args = parser.parse_args()
    package(args.app, args.output, args.site_packages)
