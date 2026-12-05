"""Adaptadores de serviço. Credenciais limitadas às Managed Identities do workload."""

import os
from collections.abc import Callable
from datetime import datetime
from functools import lru_cache
from time import sleep
from typing import Any

from contract import ShipmentEvent
from logistics import Document, Operation, StoreError, envelope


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
