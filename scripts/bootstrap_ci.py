"""Bootstrap com os mesmos artefatos pinados do Golden Path ECEL."""

import hashlib
import json
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def acquire(item: dict[str, str], scratch: Path) -> Path:
    path = scratch / item["filename"]
    with (
        urllib.request.urlopen(item["url"], timeout=60) as source,
        path.open("wb") as target,
    ):
        shutil.copyfileobj(source, target)
    if hashlib.sha256(path.read_bytes()).hexdigest() != item["sha256"]:
        raise ValueError(f"Artefato divergente: {path.name}")
    return path


def main(prefix: Path) -> None:
    lock = json.loads((ROOT / "governance/quality-toolchain.lock.json").read_text())
    requirements = ROOT / "governance/quality-requirements.lock"
    if (
        hashlib.sha256(requirements.read_bytes()).hexdigest()
        != lock["requirements_sha256"]
    ):
        raise ValueError("Lock de dependências de qualidade divergente.")
    prefix.mkdir()
    work = prefix / "downloads"
    work.mkdir()
    binary = prefix / "bin"
    binary.mkdir()

    artifacts = {name: acquire(item, work) for name, item in lock["artifacts"].items()}
    wheels = work / "wheels"
    wheels.mkdir()
    for item in lock["wheels"]:
        acquire(item, wheels)
    with tarfile.open(artifacts["python"]) as package:
        package.extractall(work, filter="data")
    python_home = prefix / lock["runtime_path"]
    python_home.parent.mkdir()
    (work / "python").rename(python_home)
    for name, item in lock["tools"].items():
        archive = artifacts[name]
        destination = binary / name
        if archive.suffix == ".zip":
            with zipfile.ZipFile(archive) as package:
                destination.write_bytes(package.read(item["member"]))
        else:
            with tarfile.open(archive) as package:
                content = package.extractfile(item["member"])
                if content is None:
                    raise ValueError(f"Executável ausente: {name}")
                with content, destination.open("wb") as output:
                    shutil.copyfileobj(content, output)
        destination.chmod(0o755)

    python = python_home / "bin/python3.13"
    subprocess.run(
        [
            str(binary / "uv"),
            "--no-config",
            "--cache-dir",
            str(work / "uv-cache"),
            "pip",
            "install",
            "--python",
            str(python),
            "--system",
            "--offline",
            "--no-index",
            "--find-links",
            str(wheels),
            "--require-hashes",
            "--no-deps",
            "--only-binary",
            ":all:",
            "-r",
            str(requirements),
        ],
        check=True,
    )
    (binary / "python3.13").symlink_to(python)


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
