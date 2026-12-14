"""Single-shop tablet: FPN only, no operator privileges or biometric payloads."""
import hmac
import os
import secrets
import time

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from . import main as service
from .models import LoginSession, PaymentIntent
from .security import pilot_same_origin, secure_pilot_transport

SHOP = "cklc"
COOKIE = "palm_kiosk"
PATH = "/api/kiosk"
SESSION_SECONDS = 12 * 60 * 60


def require_kiosk_origin(request: Request):
    origin = service.pilot_settings.public_origin
    service.require(secure_pilot_transport(request, origin) and pilot_same_origin(request, origin),
                    403, "Use the trusted HTTPS address at this counter.")


router = APIRouter(prefix=PATH, tags=["Tablet"], dependencies=[Depends(require_kiosk_origin)])


def configured_key():
    service.require(isinstance(service.provider, service.StationProvider), 503,
                    "This tablet requires the FPN + C E10 station. Mock checkout is disabled.")
    secret = os.getenv("PALMPAY_KIOSK_KEY", "")
    service.require(service.OPERATOR_KEY and 24 <= len(secret.strip()) <= 256
                    and secret != service.OPERATOR_KEY, 503,
                    "Ask staff to configure a separate tablet key.")
    return service.digest(secret)


def clean_profile(request):
    with service.Session() as db:
        for role in ("merchant", "wallet", "pad"):
            service.require(not service.session_subject(db, request.cookies.get(service.COOKIES.get(role, "palm_pad")), role),
                            403, "Use a dedicated browser without a wallet or operator login.")


@router.post("/session")
def pair(data: service.Operator, request: Request, response: Response):
    secret = configured_key()
    clean_profile(request)
    service.require(hmac.compare_digest(secret, service.digest(data.key)), 401, "Incorrect tablet key.")
    token = secrets.token_urlsafe(32)
    with service.write() as db:
        previous = request.cookies.get(COOKIE)
        old = db.get(LoginSession, service.digest(previous)) if previous else None
        if old and old.role == "kiosk":
            db.delete(old)
        db.add(LoginSession(token_hash=service.digest(token), role="kiosk", subject=secret,
                            expires_at=int(time.time()) + SESSION_SECONDS))
    response.set_cookie(COOKIE, token, path="/", httponly=True, samesite="strict",
                        secure=os.getenv("PALMPAY_SECURE_COOKIES") == "1", max_age=SESSION_SECONDS)
    return {"ok": True}


@router.delete("/session")
def lock(request: Request, response: Response):
    token = request.cookies.get(COOKIE)
    if token:
        with service.write() as db:
            entry = db.get(LoginSession, service.digest(token))
            if entry and entry.role == "kiosk":
                db.delete(entry)
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


def tablet(request: Request):
    secret = configured_key()
    clean_profile(request)
    token = request.cookies.get(COOKIE)
    with service.Session() as db:
        subject = service.session_subject(db, token, "kiosk")
    service.require(subject and hmac.compare_digest(subject, secret), 401, "Ask staff to unlock this tablet.")
    # Use a different request-key namespace for every pairing. Neither a payment
    # ID nor the pairing secret alone grants access to another tablet's receipt.
    return "kiosk:" + service.digest(token) + ":"


@router.get("/menu", response_model=list[service.ProductView])
def menu(_: str = Depends(tablet)):
    return [p for p in service.products(SHOP) if p.available]


class KioskItem(service.Item):
    model_config = ConfigDict(extra="forbid")


class KioskOrder(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[KioskItem] = Field(min_length=1, max_length=50)


@router.post("/orders", response_model=service.PaymentView)
def checkout(data: KioskOrder, request_key: str = Depends(service.key), scope: str = Depends(tablet)):
    # Both writes are independently idempotent. Replaying an interrupted pair
    # completes the missing step without creating a new challenge or order.
    ticket = scope + service.digest(request_key)
    order = service.create_order(service.OrderInput(items=data.items), ticket, SHOP)
    intent = service.create_payment(service.IntentInput(order_id=order.id), ticket, SHOP)
    check_ticket(intent.id, scope)
    return intent


def check_ticket(intent_id, scope):
    with service.Session() as db:
        intent = db.get(PaymentIntent, intent_id)
        service.require(intent and intent.merchant_id == SHOP
                        and intent.request_key.startswith(f"{SHOP}:{scope}"), 404, "Payment not found.")


@router.get("/payments/{intent_id}", response_model=service.PaymentView)
def status(intent_id: str, scope: str = Depends(tablet)):
    check_ticket(intent_id, scope)
    return service.payment(intent_id, SHOP)


@router.post("/payments/{intent_id}/authorize", response_model=service.PaymentView)
def authorize(intent_id: str, scope: str = Depends(tablet)):
    check_ticket(intent_id, scope)
    # Reuse the existing lock, fresh-frame capture and atomic settlement. No
    # customer name, image, threshold, score or approval is read from the client.
    return service.station_authorize(intent_id, SHOP)


@router.post("/payments/{intent_id}/cancel", response_model=service.PaymentView)
def cancel(intent_id: str, scope: str = Depends(tablet)):
    check_ticket(intent_id, scope)
    return service.cancel(intent_id, SHOP)
