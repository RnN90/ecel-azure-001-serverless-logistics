"""O pacote de release não pode depender do host que instalou as wheels."""

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import package


def test_record_drops_unshipped_console_scripts(tmp_path: Path) -> None:
    info = tmp_path / "idna-3.20.dist-info"
    info.mkdir()
    record = info / "RECORD"
    record.write_text(
        "idna/__init__.py,sha256=abc,10\n"
        "bin/idna,sha256=host-specific,446\n"
        "../../bin/idna,sha256=host-specific,446\n"
        "idna-3.20.dist-info/RECORD,,\n"
    )
    assert package.shipped(record) == (
        b"idna/__init__.py,sha256=abc,10\nidna-3.20.dist-info/RECORD,,\n"
    )


def test_other_files_are_shipped_verbatim(tmp_path: Path) -> None:
    source = tmp_path / "bin"
    source.write_text("bin/idna,sha256=x,1\n")
    other = tmp_path / "pkg" / "RECORD"
    other.parent.mkdir()
    other.write_text("bin/x,sha256=y,1\n")
    assert package.shipped(source) == source.read_bytes()
    assert package.shipped(other) == other.read_bytes()


class _Function:
    """Mesma interface do azure.functions 2.4.0 consultada pelo worker na indexação v2."""

    def __init__(self, user, bindings, trigger=True):
        self.user, self.bindings, self.trigger = user, bindings, trigger

    def get_function_name(self):
        return self.user.__name__

    def get_user_function(self):
        return self.user

    def get_bindings(self):
        return [SimpleNamespace(name=name) for name in self.bindings]

    def get_trigger(self):
        return self.trigger


def _app(*functions):
    return SimpleNamespace(get_functions=lambda: list(functions))


def test_indexing_requires_parameters_equal_to_bindings() -> None:
    def ingest(req):
        return req

    def consume(message):
        return message

    app = _app(_Function(ingest, ["req", "$return"]), _Function(consume, ["message"]))
    assert package.indexed(app) == ["ingest", "consume"]

    def renamed(
        request,
    ):  # Regressão do deploy 47227937507: FunctionLoadError {'request'}.
        return request

    for broken in (
        _Function(renamed, ["req", "$return"]),
        _Function(ingest, ["req", "extra"]),
        _Function(ingest, ["req"], trigger=None),
    ):
        with pytest.raises(SystemExit):
            package.indexed(_app(broken))
    with pytest.raises(SystemExit, match="nenhuma"):
        package.indexed(_app())
