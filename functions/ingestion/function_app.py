"""Endpoint Flex de ingestão. A autenticação do backend é exigida pelo App Service."""

import azure.functions as func

from azure_adapters import publish
from logistics import log, parse_event

app = func.FunctionApp()


@app.route(
    route="shipments/events", methods=["POST"], auth_level=func.AuthLevel.ANONYMOUS
)
def ingest(req: func.HttpRequest) -> func.HttpResponse:
    try:
        event = parse_event(req.get_body())
    except (ValueError, RecursionError):
        log("invalid")
        return func.HttpResponse(status_code=400)
    try:
        publish(event)
    except Exception:  # noqa: BLE001 -- Erros ambíguos exigem reenvio com o mesmo event_id.
        log("publish_unconfirmed", event)
        return func.HttpResponse(status_code=503)
    log("accepted", event)
    return func.HttpResponse(status_code=202)
