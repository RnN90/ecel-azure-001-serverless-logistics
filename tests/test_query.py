import json
import re
import sys
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import ModuleType, SimpleNamespace
from xml.etree import ElementTree

import pytest
from test_logistics import Database

import azure_adapters
from logistics import ProjectionBlocked, parse_event, project

ROOT = Path(__file__).parents[1]
CONTRACTS = ROOT / "contracts"
CASES = json.loads((CONTRACTS / "query-v1/cases.json").read_text())
LAB = ROOT / "terraform/environments/lab"


class NotFound(Exception):
    sub_status = 0


class Container:
    """Só o point read existe: query, feed e escrita falhariam com AttributeError."""

    def __init__(self, database, stored=None, failure=None):
        self.database, self.stored, self.failure = database, stored, failure
        self.reads = []

    def read_item(self, **request):
        self.reads.append(request)
        if self.failure:
            raise RuntimeError("private detail: " + self.failure)
        item = self.database.read(request["partition_key"], request["item"])
        if self.stored is not None:
            item = self.stored | {"id": "projection", "_etag": "1"}
        if item is None:
            raise NotFound
        return item


def deliver(database, names):
    for name in names:
        try:
            project(database, parse_event((CONTRACTS / "v1" / name).read_bytes()))
        except ProjectionBlocked:
            pass  # O broker reentrega.


@pytest.fixture
def query(monkeypatch):
    routes = {}

    class FunctionApp:
        def route(self, **values):
            def register(function):
                routes[function.__name__] = values
                return function

            return register

    functions = ModuleType("azure.functions")
    functions.FunctionApp = FunctionApp
    functions.HttpRequest = object
    functions.AuthLevel = SimpleNamespace(ANONYMOUS="anonymous")
    functions.HttpResponse = lambda body, status_code, headers: SimpleNamespace(
        body=body, status_code=status_code, headers=headers
    )
    azure = ModuleType("azure")
    azure.functions = functions
    exceptions = ModuleType("azure.cosmos.exceptions")
    exceptions.CosmosResourceNotFoundError = NotFound
    monkeypatch.setitem(sys.modules, "azure", azure)
    monkeypatch.setitem(sys.modules, "azure.functions", functions)
    monkeypatch.setitem(sys.modules, "azure.cosmos.exceptions", exceptions)
    spec = spec_from_file_location(
        "query_app", ROOT / "functions/query/function_app.py"
    )
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    assert {name: route["route"] for name, route in routes.items()} == {
        "query": "shipments/{shipment_id}",
        "history": "shipments/{shipment_id}/events",
        "listing": "shipments",
    }
    assert all(route["methods"] == ["GET"] for route in routes.values())

    def call(container, function="query", raw_query="", **route_params):
        monkeypatch.setattr(azure_adapters, "query_container", lambda: container)
        url = "https://example.invalid/api/shipments" + (raw_query and "?" + raw_query)
        request = SimpleNamespace(route_params=route_params, url=url)
        return getattr(module, function)(request)

    return call


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["name"])
def test_shared_contract(case, query, caplog):
    caplog.set_level("INFO")
    database = Database()
    deliver(database, case.get("deliver", []))
    before = dict(database.documents)
    container = Container(database, case.get("stored"), case.get("failure"))

    answer = query(container, shipment_id=case["shipment_id"])

    assert answer.status_code == case["expect"]["http"]
    assert json.loads(answer.body) == case["expect"]["body"]
    assert answer.headers == {
        "Content-Type": "application/json",
        "Cache-Control": "no-store",
    }
    assert database.documents == before
    assert container.reads == (
        [
            {
                "item": "projection",
                "partition_key": case["shipment_id"],
                "timeout": 5,
            }
        ]
        if case["database"]
        else []
    )
    assert json.loads(caplog.messages[-1])["outcome"].startswith("query_")
    assert "private detail" not in caplog.text + answer.body


def test_async_processing_is_visible_to_the_client(query):
    """404 enquanto a fila não foi processada; depois cada estado, na ordem."""
    database = Database()
    container = Container(database)
    seen = [query(container, shipment_id="shipment-001")]
    for name in ("example.json", "in-transit.json", "delivered.json"):
        deliver(database, [name])
        seen.append(query(container, shipment_id="shipment-001"))
    assert [answer.status_code for answer in seen] == [404, 200, 200, 200]
    assert [json.loads(answer.body)["sequence"] for answer in seen[1:]] == [1, 2, 3]


def test_missing_container_is_a_failure_not_an_unknown_shipment(query, monkeypatch):
    monkeypatch.setattr(NotFound, "sub_status", 1003)
    assert query(Container(Database()), shipment_id="shipment-001").status_code == 503


def policy() -> ElementTree.Element:
    """O APIM aceita aspas cruas nas expressões (rawxml); aqui elas viram entidade para o parser."""
    text = (LAB / "policy.xml.tftpl").read_text()
    text = re.sub(
        r'condition="(@\(.*?\))"',
        lambda match: f'condition="{match[1].replace(chr(34), "&quot;")}"',
        text,
    )
    return ElementTree.fromstring(text)


def test_policy_authorizes_each_operation_by_its_own_role():
    inbound = policy().find("inbound")
    assert [item.tag for item in inbound] == [
        "cors",
        "base",
        "choose",
        "authentication-managed-identity",
    ]
    branches = {}
    for when in inbound.findall("choose/when"):
        token = when[0]
        assert token.tag == "validate-azure-ad-token"
        assert token.attrib == {
            "tenant-id": "${tenant_id}",
            "failed-validation-httpcode": "401",
        }
        assert [item.text for item in token.iter("audience")] == ["${ingress_audience}"]
        assert [item.attrib for item in token.iter("claim")] == [
            {"name": "roles", "match": "any"}
        ]
        branches[when.get("condition")] = (
            [item.text for item in token.iter("value")],
            [item.attrib for item in when[1:]],
        )
    assert branches == {
        '@(context.Operation.Id == "${submit_operation}")': (["Shipment.Submit"], []),
        '@(context.Operation.Id == "${query_operation}" || '
        'context.Operation.Id == "${history_operation}" || '
        'context.Operation.Id == "${list_operation}")': (
            ["Shipment.Read"],
            [{"base-url": "${query_backend_url}"}],
        ),
    }


def test_cors_comes_first_and_accepts_only_the_frontend():
    """No preflight só o cors executa: sem token, sem backend e só para a origem exata do site."""
    cors = policy().find("inbound")[0]
    assert (cors.tag, cors.attrib) == ("cors", {"allow-credentials": "false"})
    assert [item.text for item in cors.iter("origin")] == ["${web_origin}"]
    assert [item.text for item in cors.iter("method")] == ["GET", "POST"]
    assert [item.text for item in cors.iter("header")] == [
        "authorization",
        "content-type",
    ]


def test_policy_refuses_unknown_operations():
    otherwise = policy().find("inbound/choose/otherwise")
    assert [item.tag for item in otherwise] == ["return-response"]
    assert otherwise.find("return-response/set-status").get("code") == "403"


def test_query_composition_is_isolated_and_serialized():
    text = re.sub(r"[ \t]+", " ", (LAB / "query.tf").read_text())
    for expected in (
        # Mesma subnet, em sequência; Easy Auth só para a identidade do APIM existente.
        "depends_on = [module.consumer]",
        "apim_principal = module.api.principal_id",
        # Leitura de itens só no container; metadata na conta.
        "metadata = { scope = module.shipments.account_id, role = module.shipments.metadata_role_id }",
        "reader = { scope = module.shipments.data_scope, role = azurerm_cosmosdb_sql_role_definition.reader.id }",
        "principal_id = module.query.principal_id",
        # Operação depois da policy e da operação de envio; no destroy, antes delas.
        "depends_on = [module.api]",
        # As demais operações, uma por vez.
        "depends_on = [azurerm_api_management_api_operation.query]",
        "depends_on = [azurerm_api_management_api_operation.history]",
    ):
        assert text.count(expected) == 1, expected
    for forbidden in ("writer_role_id", "azurerm_role_assignment", "scm_allowed_ip"):
        assert forbidden not in text
