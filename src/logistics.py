"""Projeção por remessa e idempotência transacional, independentes do SDK."""

import json
import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from contract import STATUSES, ShipmentEvent, unique_fields
from shipment_collections import entry

SOURCE = "ecel.logistics"
PROJECTION = "projection"
MAX_EVENT_BYTES = 4096
MAX_ENVELOPE_BYTES = 8192
LOGGER = logging.getLogger(__name__)
Document = dict[str, Any]
Operation = tuple[str, tuple[Any, ...], dict[str, Any]]


class ReceiptConflict(ValueError):
    """O ID já representa outro conteúdo na mesma remessa."""


class ProjectionBlocked(ValueError):
    """A transição exige outra sequência ou estado anterior."""


class WriteUnconfirmed(RuntimeError):
    """O consumidor deve abandonar a entrega para reprocessamento."""


@dataclass(frozen=True)
class StoreError(RuntimeError):
    status: int | None
    retry_after_ms: int | None = None


class Store(Protocol):
    def read(self, shipment_id: str, item_id: str) -> Document | None: ...
    def write(self, shipment_id: str, operations: list[Operation]) -> None: ...


def parse_document(raw: bytes, limit: int) -> Document:
    if len(raw) > limit:
        raise ValueError("size")
    value = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_fields)
    if not isinstance(value, dict):
        raise ValueError("object")  # noqa: TRY004 -- payload inválido.
    return value


def parse_event(raw: bytes) -> ShipmentEvent:
    return ShipmentEvent.validate(parse_document(raw, MAX_EVENT_BYTES))


def envelope(event: ShipmentEvent) -> Document:
    return {
        "specversion": "1.0",
        "id": f"{event.shipment_id}:{event.event_id}",
        "source": SOURCE,
        "type": event.event_type,
        "time": event.occurred_at,
        "datacontenttype": "application/json",
        "data": json.loads(event.canonical()),
    }


def parse_message(raw: bytes) -> ShipmentEvent:
    cloud_event = parse_document(raw, MAX_ENVELOPE_BYTES)
    event = ShipmentEvent.validate(cloud_event.get("data"))
    if any(
        cloud_event.get(key) != value
        for key, value in envelope(event).items()
        if key not in {"data", "time"}
    ):
        raise ValueError("envelope")
    time = cloud_event.get("time")
    if not isinstance(time, str) or datetime.fromisoformat(
        time
    ) != datetime.fromisoformat(event.occurred_at):
        raise ValueError("envelope_time")
    if "data_base64" in cloud_event:
        raise ValueError("envelope")
    return event


def log(outcome: str, event: ShipmentEvent | None = None) -> None:
    fields = {"outcome": outcome}
    if event is not None:
        fields.update(
            event_id=event.event_id,
            shipment_id=event.shipment_id,
            correlation_id=event.correlation_id,
        )
    LOGGER.info("%s", json.dumps(fields, separators=(",", ":")))


def known_receipt(record: Document, digest: str) -> str:
    if record.get("digest") != digest:
        raise ReceiptConflict("event_id_reused")
    return "duplicate"


def project(store: Store, event: ShipmentEvent, *, attempts: int = 3) -> str:
    receipt_id = "event:" + event.event_id
    digest = event.digest()
    partition = event.shipment_id

    for _ in range(attempts):
        receipt = store.read(partition, receipt_id)
        if receipt is not None:
            return known_receipt(receipt, digest)
        current = store.read(partition, PROJECTION)
        next_projection = {
            "id": PROJECTION,
            "shipment_id": partition,
            "sequence": event.sequence,
            "status": event.status,
            "events": [*(current or {}).get("events", []), entry(event)],
        }
        if current is None and event.sequence == 1:
            advance: Operation = ("create", (next_projection,), {})
        elif (
            current is not None
            and event.sequence > 1
            and current.get("sequence") == event.sequence - 1
            and current.get("status") == STATUSES[event.sequence - 2]
            and isinstance(current.get("_etag"), str)
        ):
            advance = (
                "replace",
                (PROJECTION, next_projection),
                {"if_match_etag": current["_etag"]},
            )
        else:
            # Um consumidor concorrente pode ter avançado entre as duas leituras.
            receipt = store.read(partition, receipt_id)
            if receipt is not None:
                return known_receipt(receipt, digest)
            raise ProjectionBlocked("sequence_or_transition")

        try:
            store.write(
                partition,
                [
                    (
                        "create",
                        (
                            {
                                "id": receipt_id,
                                "shipment_id": partition,
                                "digest": digest,
                            },
                        ),
                        {},
                    ),
                    advance,
                ],
            )
        except StoreError as error:
            receipt = store.read(partition, receipt_id)
            if receipt is not None:
                return known_receipt(receipt, digest)
            if error.status not in {None, 409, 412, 500, 502, 503, 504}:
                # O adaptador SDK aplica o Retry-After de 429. O broker retém a entrega após esgotá-lo.
                raise
        else:
            return "applied"

    raise WriteUnconfirmed("write_unconfirmed")
