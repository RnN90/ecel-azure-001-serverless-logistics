"""Endpoints Flex de consulta, somente leitura. A autenticação do backend é exigida pelo App Service."""

from urllib.parse import urlsplit

import azure.functions as func

from azure_adapters import read_page, read_projection
from logistics import LOGGER
from query import HEADERS, Reply, respond
from shipment_collections import respond_history, respond_list

app = func.FunctionApp()


def answered(answer: Reply) -> func.HttpResponse:
    LOGGER.info("%s", answer.log)
    return func.HttpResponse(answer.body, status_code=answer.status, headers=HEADERS)


@app.route(
    route="shipments/{shipment_id}",
    methods=["GET"],
    auth_level=func.AuthLevel.ANONYMOUS,
)
def query(req: func.HttpRequest) -> func.HttpResponse:
    return answered(respond(req.route_params.get("shipment_id"), read_projection))


@app.route(
    route="shipments/{shipment_id}/events",
    methods=["GET"],
    auth_level=func.AuthLevel.ANONYMOUS,
)
def history(req: func.HttpRequest) -> func.HttpResponse:
    return answered(
        respond_history(
            req.route_params.get("shipment_id"),
            urlsplit(req.url).query,
            read_projection,
        )
    )


@app.route(route="shipments", methods=["GET"], auth_level=func.AuthLevel.ANONYMOUS)
def listing(req: func.HttpRequest) -> func.HttpResponse:
    return answered(respond_list(urlsplit(req.url).query, read_page))
