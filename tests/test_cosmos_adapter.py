import sys
from types import ModuleType

import pytest

from azure_adapters import CosmosStore
from logistics import StoreError


class CosmosError(Exception):
    def __init__(self, status_code, headers=None):
        self.status_code = status_code
        self.headers = headers or {}


class BatchError(Exception):
    def __init__(self, status_code):
        self.status_code = 424
        self.operation_responses = [{"statusCode": 424}, {"statusCode": status_code}]
        self.error_index = 1
        self.headers = {}


@pytest.fixture(autouse=True)
def sdk(monkeypatch):
    core = ModuleType("azure.core.exceptions")
    core.ServiceRequestError = type("ServiceRequestError", (Exception,), {})
    core.ServiceResponseError = type("ServiceResponseError", (Exception,), {})
    cosmos = ModuleType("azure.cosmos.exceptions")
    cosmos.CosmosHttpResponseError = CosmosError
    cosmos.CosmosBatchOperationError = BatchError
    monkeypatch.setitem(sys.modules, "azure.core.exceptions", core)
    monkeypatch.setitem(sys.modules, "azure.cosmos.exceptions", cosmos)


@pytest.mark.parametrize("status", [409, 412])
def test_batch_reports_failed_operation_status(status):
    store = CosmosStore(None)

    def rejected():
        raise BatchError(status)

    with pytest.raises(StoreError) as error:
        store.call(rejected)
    assert error.value.status == status


def test_429_respects_retry_after_without_cloud_calls():
    waits = []
    calls = 0

    def throttled():
        nonlocal calls
        calls += 1
        if calls < 3:
            raise CosmosError(429, {"x-ms-retry-after-ms": "500"})
        return "ok"

    assert CosmosStore(None, pause=waits.append).call(throttled) == "ok"
    assert waits == [0.5, 0.5]


def test_long_server_retry_defers_to_broker():
    waits = []

    def throttled():
        raise CosmosError(429, {"x-ms-retry-after-ms": "5000"})

    with pytest.raises(StoreError) as error:
        CosmosStore(None, pause=waits.append).call(throttled)
    assert error.value.status == 429
    assert waits == []
