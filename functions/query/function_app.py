"""Endpoint Flex de consulta, somente leitura. A autenticação do backend é exigida pelo App Service."""

import azure.functions as func

from azure_adapters import read_projection
from logistics import LOGGER
from query import HEADERS, respond

app = func.FunctionApp()


@app.route(
    route="shipments/{shipment_id}",
    methods=["GET"],
    auth_level=func.AuthLevel.ANONYMOUS,
)
def query(req: func.HttpRequest) -> func.HttpResponse:
    answer = respond(req.route_params.get("shipment_id"), read_projection)
    LOGGER.info("%s", answer.log)
    return func.HttpResponse(answer.body, status_code=answer.status, headers=HEADERS)
