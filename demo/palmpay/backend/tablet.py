"""Dedicated LAN entry point. Keep the full merchant app off the tablet network."""
import re

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import main as service
from .security import secure_pilot_transport

app = FastAPI(title="PalmPay Reader", lifespan=service.lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(service.pad_router)
app.include_router(service.kiosk_router)
app.middleware("http")(service.pilot_security)


@app.exception_handler(RequestValidationError)
async def invalid_input(_request, _error):
    # Do not reflect credentials, off-contract fields, or order bodies.
    return JSONResponse({"detail": "Check the supplied values and try again."}, 422)


@app.middleware("http")
async def closed_network(request: Request, call_next):
    if not secure_pilot_transport(request, service.pilot_settings.public_origin):
        return JSONResponse({"detail": "Use the trusted local HTTPS address."}, 403,
                            headers={"Cache-Control": "no-store"})
    response = await call_next(request)
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' blob: data:; object-src 'none'; "
        "frame-ancestors 'none'; base-uri 'none'; form-action 'self'; worker-src 'none'"
    )
    return response


if service.dist.is_dir():
    app.mount("/assets", StaticFiles(directory=service.dist / "assets"), name="assets")
    if (service.dist / "drinks").is_dir():
        app.mount("/drinks", StaticFiles(directory=service.dist / "drinks"), name="drinks")

    @app.get("/pad")
    @app.get("/kiosk")
    def tablet():
        # The shared build also serves a wallet PWA on other hosts. Do not
        # install its manifest, worker or offline fallback on the Pi origin.
        html = (service.dist / "index.html").read_text(encoding="utf-8")
        html = re.sub(r'<link\b[^>]*\brel="manifest"[^>]*>', "", html)
        html = re.sub(r'<script\b[^>]*\bsrc="/registerSW.js"[^>]*></script>', "", html)
        return HTMLResponse(html, headers={"Cache-Control": "no-store"})
