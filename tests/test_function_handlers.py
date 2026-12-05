from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from logistics import envelope, parse_event

ROOT = Path(__file__).parents[1]
RAW = (ROOT / "contracts/v1/example.json").read_bytes()


class FunctionApp:
    def route(self, **options):
        return lambda function: function

    service_bus_queue_trigger = route


@pytest.fixture
def app(monkeypatch):
    azure = ModuleType("azure")
    functions = ModuleType("azure.functions")
    functions.FunctionApp = FunctionApp
    functions.HttpRequest = functions.ServiceBusMessage = object
    functions.AuthLevel = SimpleNamespace(ANONYMOUS="anonymous")
    functions.HttpResponse = lambda status_code: SimpleNamespace(
        status_code=status_code
    )
    azure.functions = functions
    monkeypatch.setitem(__import__("sys").modules, "azure", azure)
    monkeypatch.setitem(__import__("sys").modules, "azure.functions", functions)

    def load(kind):
        spec = spec_from_file_location(
            kind, ROOT / "functions" / kind / "function_app.py"
        )
        module = module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    return load


def test_ingestion_status_codes(app, monkeypatch, caplog):
    ingest = app("ingestion")
    received = []
    monkeypatch.setattr(ingest, "publish", received.append)
    assert ingest.ingest(SimpleNamespace(get_body=lambda: RAW)).status_code == 202
    assert received == [parse_event(RAW)]
    assert (
        ingest.ingest(SimpleNamespace(get_body=lambda: b"invalid")).status_code == 400
    )

    def unavailable(event):
        raise RuntimeError("private payload")

    monkeypatch.setattr(ingest, "publish", unavailable)
    assert ingest.ingest(SimpleNamespace(get_body=lambda: RAW)).status_code == 503
    assert "private payload" not in caplog.text


def test_consumer_ack_and_abandon(app, monkeypatch):
    import json

    consumer = app("consumer")
    raw = json.dumps(envelope(parse_event(RAW))).encode()
    msg = SimpleNamespace(get_body=lambda: raw)
    monkeypatch.setattr(consumer, "shipment_store", object)
    monkeypatch.setattr(consumer, "project", lambda store, event: "duplicate")
    assert consumer.consume(msg) is None

    def unavailable(store, event):
        raise RuntimeError("private detail")

    monkeypatch.setattr(consumer, "project", unavailable)
    with pytest.raises(RuntimeError, match="^write_unconfirmed$"):
        consumer.consume(msg)
