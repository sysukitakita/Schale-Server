from mitmproxy import http, ctx

SERVER_HOST = "127.0.0.1"
SERVER_PORT = 5000

OVERWRITE_HOSTS = [
    "prod-gateway.bluearchiveyostar.com",
    "prod-game.bluearchiveyostar.com",
    "jp-sdk-api.yostarplat.com"
]

INCLUDE_PATHS = [
    "/api/gateway"
]

def request(flow: http.HTTPFlow) -> None:
    if flow.request.pretty_host in OVERWRITE_HOSTS:
        if not flow.request.path in INCLUDE_PATHS:
            return

        flow.request.scheme = "http"
        flow.request.host = SERVER_HOST
        flow.request.port = SERVER_PORT
        return