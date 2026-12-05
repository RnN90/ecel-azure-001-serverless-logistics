"""Um evento por entrega PeekLock. O host conclui a mensagem após retorno normal."""

import azure.functions as func

from azure_adapters import shipment_store
from logistics import ProjectionBlocked, ReceiptConflict, log, parse_message, project

app = func.FunctionApp()


@app.service_bus_queue_trigger(
    arg_name="message", queue_name="%SHIPMENT_QUEUE%", connection="ShipmentBus"
)
def consume(message: func.ServiceBusMessage) -> None:
    try:
        event = parse_message(message.get_body())
    except (ValueError, RecursionError):
        log("invalid")
        raise ValueError("invalid_envelope") from None
    try:
        outcome = project(shipment_store(), event)
    except ReceiptConflict:
        log("event_id_conflict", event)
        raise ValueError("event_id_conflict") from None
    except ProjectionBlocked:
        log("projection_blocked", event)
        raise RuntimeError("projection_blocked") from None
    except Exception:  # noqa: BLE001 -- O broker retém a mensagem para reprocessamento.
        log("write_unconfirmed", event)
        raise RuntimeError("write_unconfirmed") from None
    log(outcome, event)
