import hashlib
import hmac
import os
import secrets
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, generate_latest
from prometheus_client.core import GaugeMetricFamily
from starlette.responses import Response

STATIC = Path(__file__).parent / "static"


def token():
    return secrets.token_urlsafe(32)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def bearer(request):
    scheme, _, value = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not 1 <= len(value) <= 128 or not value.isascii():
        raise HTTPException(401, "Authentication required")
    return value


def private_write(path, data):
    temporary = path.with_suffix(".tmp")
    with temporary.open("w") as stream:
        os.chmod(temporary, 0o600)
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(path)
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


class Snapshot:
    def __init__(self, values):
        self.values = values

    def collect(self):
        for name, description, value in self.values:
            yield GaugeMetricFamily(name, description, value=value)


def application(service, lifespan, snapshot=None):
    app = FastAPI(
        title=f"MediaRelay {service}", lifespan=lifespan, docs_url=None, redoc_url=None
    )
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.middleware("http")
    async def protect(request: Request, call_next):
        if request.method in {"POST", "PUT", "PATCH"}:
            size = request.headers.get("content-length", "")
            if not size.isdecimal() or int(size) > 131_072:
                return JSONResponse(
                    {"detail": "Request length is required and limited"}, 413
                )
            if (
                request.headers.get("content-type", "").split(";")[0]
                != "application/json"
            ):
                return JSONResponse({"detail": "JSON required"}, 415)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' blob:; frame-ancestors 'none'; "
            "form-action 'self'; base-uri 'none'"
        )
        return response

    @app.exception_handler(422)
    async def invalid(request, exc):
        return JSONResponse({"detail": "Invalid request fields"}, 422)

    @app.get("/")
    def index():
        return FileResponse(STATIC / f"{service.lower()}.html")

    @app.get("/healthz")
    def health():
        return {"status": "ok"}

    @app.get("/metrics")
    def metrics(request: Request):
        expected = os.environ.get("MEDIARELAY_METRICS_TOKEN")
        if not expected or not hmac.compare_digest(bearer(request), expected):
            raise HTTPException(404)
        metrics = generate_latest()
        if snapshot:
            registry = CollectorRegistry()
            registry.register(Snapshot(snapshot(request)))
            metrics += generate_latest(registry)
        return Response(metrics, media_type=CONTENT_TYPE_LATEST)

    return app
