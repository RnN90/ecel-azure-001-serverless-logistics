"""Adaptadores de serviço. Credenciais limitadas às Managed Identities do workload."""

import os
from collections.abc import Callable
from datetime import datetime
from functools import lru_cache
from time import monotonic, sleep
from typing import Any

from contract import ShipmentEvent
from logistics import (
    LOGGER,
    PROJECTION,
    Document,
    Operation,
    StoreError,
    envelope,
)

# Só as projeções, sem histórico. Recibos têm outro id.
LIST_QUERY = (
    "SELECT TOP @count c.shipment_id, c.status, c.sequence FROM c "
    "WHERE c.id = @id AND c.shipment_id > @after ORDER BY c.shipment_id"
)
LIST_BUDGET = 5


@lru_cache
def event_grid() -> Any:
    from azure.eventgrid import EventGridPublisherClient
    from azure.identity import ManagedIdentityCredential

    return EventGridPublisherClient(
        os.environ["EVENT_GRID_ENDPOINT"],
        ManagedIdentityCredential(),
        retry_total=0,
    )


def publish(event: ShipmentEvent) -> None:
    from azure.core.messaging import CloudEvent

    message = envelope(event)
    event_grid().send(
        CloudEvent(
            source=message["source"],
            type=message["type"],
            data=message["data"],
            id=message["id"],
            time=datetime.fromisoformat(message["time"]),
            datacontenttype=message["datacontenttype"],
        )
    )


class CosmosStore:
    def __init__(self, container: Any, *, pause: Callable[[float], None] = sleep):
        self.container = container
        self.pause = pause

    def call(self, operation: Callable[[], Any]) -> Any:
        from azure.core.exceptions import ServiceRequestError, ServiceResponseError
        from azure.cosmos.exceptions import (
            CosmosBatchOperationError,
            CosmosHttpResponseError,
        )

        for attempt in range(3):
            try:
                return operation()
            except (CosmosBatchOperationError, CosmosHttpResponseError) as exc:
                status = exc.status_code
                if (
                    isinstance(exc, CosmosBatchOperationError)
                    and exc.operation_responses
                    and isinstance(exc.error_index, int)
                    and 0 <= exc.error_index < len(exc.operation_responses)
                ):
                    status = exc.operation_responses[exc.error_index].get(
                        "statusCode", status
                    )
                raw_delay = (exc.headers or {}).get("x-ms-retry-after-ms")
                try:
                    delay = int(raw_delay) if raw_delay is not None else None
                except ValueError:
                    delay = None
                if (
                    status == 429
                    and attempt < 2
                    and delay is not None
                    and 0 <= delay <= 2000
                ):
                    self.pause(delay / 1000)
                    continue
                raise StoreError(status, delay) from None
            except (ServiceRequestError, ServiceResponseError, TimeoutError):
                raise StoreError(None) from None
        raise StoreError(429)

    def read(self, shipment_id: str, item_id: str) -> Document | None:
        try:
            value: Document = self.call(
                lambda: self.container.read_item(
                    item=item_id, partition_key=shipment_id
                )
            )
        except StoreError as exc:
            if exc.status == 404:
                return None
            raise
        return value

    def write(self, shipment_id: str, operations: list[Operation]) -> None:
        self.call(
            lambda: self.container.execute_item_batch(
                batch_operations=operations,
                partition_key=shipment_id,
            )
        )


@lru_cache
def shipment_store() -> CosmosStore:
    from azure.cosmos import CosmosClient
    from azure.identity import ManagedIdentityCredential

    client = CosmosClient(
        os.environ["COSMOS_ENDPOINT"],
        ManagedIdentityCredential(),
        retry_total=0,
        consistency_level="Session",
    )
    return CosmosStore(
        client.get_database_client(os.environ["COSMOS_DATABASE"]).get_container_client(
            os.environ["COSMOS_CONTAINER"],
        )
    )


@lru_cache
def query_container() -> Any:
    """Cliente da consulta: timeouts curtos e um retry de 429, para o 503 do contrato sair em segundos."""
    from azure.cosmos import CosmosClient
    from azure.identity import ManagedIdentityCredential

    client = CosmosClient(
        os.environ["COSMOS_ENDPOINT"],
        ManagedIdentityCredential(retry_total=1, connection_timeout=2, read_timeout=5),
        connection_timeout=2,
        read_timeout=3,
        retry_total=0,
        retry_throttle_total=1,
        retry_throttle_backoff_max=2,
        consistency_level="Session",
    )
    return client.get_database_client(
        os.environ["COSMOS_DATABASE"]
    ).get_container_client(os.environ["COSMOS_CONTAINER"])


def read_projection(shipment_id: str) -> Document | None:
    """Point read da projeção. Só o item ausente é None: database ou container ausente (substatus) é falha."""
    from azure.cosmos.exceptions import CosmosResourceNotFoundError

    try:
        value: Document = query_container().read_item(
            item=PROJECTION, partition_key=shipment_id, timeout=5
        )
    except CosmosResourceNotFoundError as error:
        if error.sub_status:
            raise
        return None
    return value


def read_page(after: str | None, count: int) -> list[Document]:
    """Consulta cross-partition ordenada. O timeout do SDK recomeça a cada página: o prazo total fica aqui."""
    charges: list[float] = []

    def charge(headers: Any, *_: Any) -> None:
        charges.append(float(headers.get("x-ms-request-charge", 0)))

    started = monotonic()
    pages = (
        query_container()
        .query_items(
            query=LIST_QUERY,
            parameters=[
                {"name": "@count", "value": count},
                {"name": "@id", "value": PROJECTION},
                {"name": "@after", "value": after or ""},
            ],
            enable_cross_partition_query=True,
            max_item_count=count,
            timeout=LIST_BUDGET,
            read_timeout=3,  # O query plan ignora o read_timeout do cliente.
            response_hook=charge,
        )
        .by_page()
    )
    rows: list[Document] = []
    for page in pages:
        rows.extend(page)
        if len(rows) >= count:
            break
        if monotonic() - started > LIST_BUDGET:
            raise TimeoutError("list_budget")
    LOGGER.info(
        '{"outcome":"list_read","requests":%d,"request_charge":%.2f}',
        len(charges),
        sum(charges),
    )
    return rows
