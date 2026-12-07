import json
from dataclasses import replace
from pathlib import Path

import pytest
from test_logistics import CREATED, DELIVERED, IN_TRANSIT, Database
from test_query import Container, query  # noqa: F401 -- fixture.

import azure_adapters
from contract import ShipmentEvent
from logistics import ProjectionBlocked, ReceiptConflict, project

CONTRACTS = Path(__file__).parents[1] / "contracts"
CASES = json.loads((CONTRACTS / "collections-v1/cases.json").read_text())
FUNCTIONS = {"history": "history", "list": "listing"}


class Collection(Container):
    """Acrescenta a query da listagem, em páginas internas menores que o máximo pedido."""

    def __init__(self, database, stored=None, failure=None, internal_page=40):
        super().__init__(database, stored, failure)
        self.internal_page, self.queries = internal_page, []

    def query_items(self, **request):
        self.queries.append(request)
        hook = request["response_hook"]
        values = {item["name"]: item["value"] for item in request["parameters"]}
        assert request["query"] == azure_adapters.LIST_QUERY
        assert request["enable_cross_partition_query"] is True
        assert request["max_item_count"] == values["@count"]
        assert (request["timeout"], request["read_timeout"]) == (5, 3)
        found = sorted(
            (
                {key: item[key] for key in ("shipment_id", "status", "sequence")}
                for (_, name), item in self.database.documents.items()
                if name == values["@id"] and item["shipment_id"] > values["@after"]
            ),
            key=lambda item: item["shipment_id"],
        )[: values["@count"]]
        failure, size = self.failure, self.internal_page

        class Pages:
            def by_page(self):
                if failure:
                    raise RuntimeError("private detail: " + failure)
                for start in range(0, len(found), size):
                    hook({"x-ms-request-charge": "2.5"}, None)
                    yield iter(found[start : start + size])

        return Pages()


def deliver(database, items):
    for item in items:
        name, changes = (
            (item, {}) if isinstance(item, str) else (item["event"], item["with"])
        )
        event = json.loads((CONTRACTS / "v1" / name).read_text()) | changes
        try:
            project(database, ShipmentEvent.validate(event))
        except (ProjectionBlocked, ReceiptConflict):
            pass  # O broker reentrega ou leva à DLQ.


def shipments(ids):
    return [{"event": "example.json", "with": {"shipment_id": item}} for item in ids]


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["name"])
def test_shared_contract(case, query, caplog):  # noqa: F811
    caplog.set_level("INFO")
    database = Database()
    deliver(database, case.get("deliver", []))
    before = dict(database.documents)
    container = Collection(database, case.get("stored"), case.get("failure"))
    route = {"shipment_id": case["shipment_id"]} if "shipment_id" in case else {}

    answer = query(
        container, FUNCTIONS[case["operation"]], case.get("query", ""), **route
    )

    assert answer.status_code == case["expect"]["http"]
    assert json.loads(answer.body) == case["expect"]["body"]
    assert answer.headers == {
        "Content-Type": "application/json",
        "Cache-Control": "no-store",
    }
    assert database.documents == before
    calls = {"history": len(container.reads), "list": len(container.queries)}
    assert calls.pop(case["operation"]) == (1 if case["database"] else 0)
    assert list(calls.values()) == [0]
    outcome = json.loads(caplog.messages[-1])["outcome"]
    assert outcome.startswith(case["operation"] + "_")
    assert "private detail" not in caplog.text + answer.body
    for internal in ("digest", "_etag", "event:", "projection"):
        assert internal not in answer.body


@pytest.mark.parametrize("internal_page", [1, 2, 3, 100])
@pytest.mark.parametrize("limit", [1, 2, 7, 100])
def test_pages_cover_every_shipment_once(query, limit, internal_page):  # noqa: F811
    ids = ["b-1", "B_1", "b1", "a", "Z", "0", "a_b"]
    database = Database()
    deliver(database, shipments(ids))
    container = Collection(database, internal_page=internal_page)
    seen, raw = [], f"limit={limit}"
    for _ in ids:
        body = json.loads(query(container, "listing", raw).body)
        seen += [item["shipment_id"] for item in body["shipments"]]
        if body["next_token"] is None:
            break
        raw = f"limit={limit}&next_token={body['next_token']}"
    assert body["next_token"] is None
    assert seen == sorted(ids)


def test_internal_pagination_stops_at_the_budget(query, monkeypatch):  # noqa: F811
    database = Database()
    deliver(database, shipments("abc"))
    clock = iter([0.0, 1.0, 5.5])
    monkeypatch.setattr(azure_adapters, "monotonic", lambda: next(clock))
    container = Collection(database, internal_page=1)
    assert query(container, "listing").status_code == 503


def test_list_reports_request_charge(query, caplog):  # noqa: F811
    caplog.set_level("INFO")
    database = Database()
    deliver(database, shipments("abc"))
    query(Collection(database, internal_page=2), "listing")
    assert json.loads(caplog.messages[-2]) == {
        "outcome": "list_read",
        "requests": 2,
        "request_charge": 5.0,
    }


def test_history_is_written_with_the_receipt():
    """Recibo, estado e histórico no mesmo batch; um commit ambíguo não duplica o evento."""
    database = Database()
    database.commit_then_raise = True
    for number, event in enumerate((CREATED, IN_TRANSIT, DELIVERED), 1):
        assert project(database, event) == "duplicate"
        stored = database.read(event.shipment_id, "projection")
        assert [item["sequence"] for item in stored["events"]] == list(
            range(1, number + 1)
        )
        assert database.read(event.shipment_id, "event:" + event.event_id).keys() == {
            "id",
            "shipment_id",
            "digest",
            "_etag",
        }
    with pytest.raises(ProjectionBlocked):
        project(database, replace(CREATED, event_id="evt-other"))
    assert len(database.read(CREATED.shipment_id, "projection")["events"]) == 3
