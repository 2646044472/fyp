"""Restricted Pi tablet controls: a single trusted operator and a local camera.

No relay to arbitrary station methods. Only this operator's current, consented
capture can receive small previews. The browser never gets a template or token.
"""
from dataclasses import dataclass
import hmac
import json
import os
import secrets
import threading
import time
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
import httpx
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import func, select

from . import main as service
from . import pc_enrollment as counter
from .authorization.provider import Challenge
from .kiosk import COOKIE as KIOSK_COOKIE, SHOP, require_kiosk_origin
from .models import LedgerEntry, LoginSession, Order, OrderItem, PalmEnrollment, User, Wallet

router = APIRouter(prefix="/api/pad", tags=["Pi controls"], dependencies=[Depends(require_kiosk_origin)])
COOKIE = "palm_pad"
SESSION_SECONDS = 3600
WALLET_SECONDS = 300
# The reader has one camera. Serialize commands on a single local ASGI worker.
capture_lock = threading.RLock()
verify_lock = threading.Lock()
attempts = {}


def enabled(request):
    service.require(isinstance(service.provider, service.StationProvider)
                    and len(service.OPERATOR_KEY.strip()) >= 24
                    and os.environ.get("PALMPAY_KIOSK_KEY") != service.OPERATOR_KEY,
                    503, "Use a configured FPN reader and a separate operator key.")
    with service.Session() as db:
        for role, cookie in {**service.COOKIES, "kiosk": KIOSK_COOKIE}.items():
            service.require(not service.session_subject(db, request.cookies.get(cookie), role),
                            403, "Lock the other counter session before opening the reader.")


def operator(request: Request):
    enabled(request)
    token = request.cookies.get(COOKIE)
    with service.Session() as db:
        subject = service.session_subject(db, token, "pad")
    service.require(subject and hmac.compare_digest(subject, service.digest(service.OPERATOR_KEY)),
                    401, "Unlock the reader to continue.")
    return service.digest(token)


def still_signed_in(scope):
    with service.Session() as db:
        entry = db.get(LoginSession, scope)
        return (entry and entry.role == "pad" and entry.expires_at > time.time()
                and hmac.compare_digest(entry.subject, service.digest(service.OPERATOR_KEY)))


@router.post("/session")
def unlock(data: service.Operator, request: Request, response: Response):
    enabled(request)
    secret = service.digest(service.OPERATOR_KEY)
    service.require(hmac.compare_digest(secret, service.digest(data.key)), 401, "Incorrect operator key.")
    token = secrets.token_urlsafe(32)
    with service.write() as db:
        previous = request.cookies.get(COOKIE)
        old = db.get(LoginSession, service.digest(previous)) if previous else None
        if old and old.role == "pad":
            service.require(old.expires_at <= time.time() or old.subject != secret,
                            409, "Reader already unlocked. Refresh this tab.")
            db.delete(old)
        db.add(LoginSession(token_hash=service.digest(token), role="pad", subject=secret,
                            expires_at=int(time.time()) + SESSION_SECONDS))
    response.set_cookie(COOKIE, token, path="/", httponly=True, samesite="strict",
                        secure=True, max_age=SESSION_SECONDS)
    return {"ok": True}


@dataclass(frozen=True)
class Capture:
    uid: str
    identity: str
    hand: str
    run: str


def capture_key(scope):
    return service.digest("capture:" + scope)


def get_capture(scope, run=None):
    with service.Session() as db:
        row = db.get(LoginSession, capture_key(scope))
        cap = Capture(**json.loads(row.subject)) if row and row.role == "pad-capture" else None
    if run is not None:
        service.require(cap and cap.run == run, 409, "The capture changed. Refresh this tab.")
    return cap


def capture_token(cap):
    with service.Session() as db:
        user = db.get(User, cap.uid)
        palm = db.get(PalmEnrollment, cap.uid)
        service.require(user and user.consent and palm and palm.hand == cap.hand
                        and palm.pending_identity == cap.identity and palm.pairing_code
                        and palm.expires_at and palm.expires_at > time.time(),
                        409, "This capture is no longer active.")
        return palm.pairing_code


def station_json(path, token, **fields):
    try:
        response = service.station_provider().client.post(path, json={"token": token, **fields}, timeout=30)
        if response.status_code in (400, 409):
            raise HTTPException(409, "Reader not ready. Check this capture before retrying.")
        response.raise_for_status()
        result = response.json()
        if isinstance(result, dict):
            return result
    except (ValueError, httpx.HTTPError):
        pass
    raise HTTPException(503, "Reader not responding. Reconnect to check the current capture.")


def capture_view(cap):
    if not cap:
        return {"state": "idle"}
    result = {"hand": cap.hand, "run": cap.run}
    with service.Session() as db:
        user = db.get(User, cap.uid)
        palm = db.get(PalmEnrollment, cap.uid)
        if not user or not user.consent or not palm or palm.hand != cap.hand:
            return {"state": "expired"}
        if palm.identity == cap.identity:
            return {"state": "enrolled", **result}
        if palm.pending_identity != cap.identity:
            return {"state": "cancelled"}
    # A dropped commit response is not proof that saving failed. Reconcile
    # against the station and the precise pending record before any retry.
    status = counter.enrollment_status(cap.uid)
    if status.state != "pending":
        if status.enrolled:
            with service.Session() as db:
                palm = db.get(PalmEnrollment, cap.uid)
                service.require(palm and palm.identity == cap.identity and db.get(User, cap.uid).consent,
                                409, "Capture changed. Refresh this tab.")
        return {**result, "state": status.state}
    return review(cap, capture_token(cap))


def review(cap, token, snapshot=None):
    data = snapshot or station_json("/api/station/enroll-review", token)
    state = data.get("state") if data.get("status") == "REVIEW" else "prepared"
    service.require(state in {"prepared", "collecting", "partial", "ready"},
                    503, "Reader state unavailable. Check your connection.")
    slots = [i["frame"] for i in data.get("items", []) if type(i.get("frame")) is int]
    return {"run": cap.run, "hand": cap.hand, "state": state, "selected": slots,
            "required": data.get("required", 10), "eligible": data.get("eligible_count", 0),
            "preview_ms": data.get("preview_ms_remaining", 0),
            "warming": bool(data.get("preview_waiting_camera")),
            "remaining_ms": data.get("station_capture_ms_remaining", 0),
            "can_select": bool(data.get("minimumComplete") and not data.get("inFlight")
                               and data.get("eligible_count", 0) >= data.get("required", 10))}


class OpenWallet(service.Credentials):
    model_config = ConfigDict(extra="forbid")
    action: Literal["open", "create"]
    name: str = Field(default="", max_length=80)
    accept_simulated: StrictBool = False


class Entry(BaseModel):
    label: str
    amount: int
    created_at: str


class WalletSnapshot(BaseModel):
    label: str
    balance: int
    palm: Literal["unregistered", "capture_pending", "installed", "missing_template",
                  "reader_offline", "consent_revoked"]
    hand: Literal["left", "right"] | None
    activity: list[Entry]


class PadWalletView(BaseModel):
    wallet: WalletSnapshot | None
    starting_credit: int


def wallet_key(scope):
    return service.digest("wallet-view:" + scope)


def selected_wallet(scope):
    with service.Session() as db:
        row = db.get(LoginSession, wallet_key(scope))
        if row and row.role == "pad-wallet" and row.expires_at > time.time():
            return row.subject


def no_active_capture(scope):
    current = get_capture(scope)
    if current:
        service.require(capture_view(current)["state"] in {"enrolled", "cancelled", "expired"},
                        409, "Finish the active capture first.")


def summary(scope):
    response = {"wallet": None, "starting_credit": service.STARTING_DEMO_FUNDS}
    uid = selected_wallet(scope)
    if not uid:
        return response
    with service.Session() as db:
        user = db.get(User, uid)
        wallet = db.scalar(select(Wallet).where(Wallet.user_id == uid))
        if not user or not wallet:
            return response
        palm = db.get(PalmEnrollment, uid)
        identity, state, hand = None, "unregistered", None
        if service.active_enrollment(palm, True):
            identity, hand = palm.identity, palm.hand
            if not user.consent:
                state, identity = "consent_revoked", None
        elif palm and palm.pending_identity and palm.expires_at and palm.expires_at > time.time():
            state, hand = "capture_pending", palm.hand
        activity = []
        for entry in db.scalars(select(LedgerEntry).where(LedgerEntry.wallet_id == wallet.id)
                                .order_by(LedgerEntry.id.desc()).limit(10)):
            label = ("Purchase" if entry.amount < 0 else "Opening credit" if entry.reference == "WELCOME"
                     else "Demo top-up" if entry.reference.startswith("TOPUP-") else "Balance entry")
            activity.append({"label": label, "amount": entry.amount, "created_at": entry.created_at})
        snapshot = {"label": user.email[:1] + "•••", "balance": wallet.balance,
                    "palm": state, "hand": hand, "activity": activity}
    if identity:
        try:
            exists = service.station_provider().enrolled(identity)
            snapshot["palm"] = "installed" if exists else "missing_template"
        except service.StationUnavailable:
            snapshot["palm"] = "reader_offline"
    # A slow Pi response must not revive an expired or closed wallet view.
    if still_signed_in(scope) and selected_wallet(scope) == uid:
        response["wallet"] = snapshot
    return response


@router.get("/wallet", response_model=PadWalletView)
def wallet_view(scope: str = Depends(operator)):
    return summary(scope)


@router.post("/wallet", response_model=PadWalletView)
def open_wallet(data: OpenWallet, scope: str = Depends(operator)):
    with capture_lock:
        service.require(still_signed_in(scope), 401, "Session ended.")
        no_active_capture(scope)
        if data.action == "create":
            service.require(data.accept_simulated and data.name.strip(), 422,
                            "Enter a name and accept simulated funds.")
            uid = service.register_account(service.Registration(name=data.name, email=data.email,
                                                                password=data.password, consent=True),
                                           consent=False)
        else:
            uid = counter.credential_uid(data)
        with service.write() as db:
            login = db.get(LoginSession, scope)
            service.require(login and login.expires_at > time.time(), 401, "Session ended.")
            db.merge(LoginSession(token_hash=wallet_key(scope), role="pad-wallet", subject=uid,
                                  expires_at=min(login.expires_at, int(time.time()) + WALLET_SECONDS)))
            prior = db.get(LoginSession, capture_key(scope))
            if (prior and prior.role == "pad-capture"
                    and json.loads(prior.subject)["uid"] != uid):
                db.delete(prior)
    return summary(scope)


@router.delete("/wallet")
def close_wallet(scope: str = Depends(operator)):
    with capture_lock:
        no_active_capture(scope)
        with service.write() as db:
            for key, role in ((wallet_key(scope), "pad-wallet"), (capture_key(scope), "pad-capture")):
                row = db.get(LoginSession, key)
                if row and row.role == role:
                    db.delete(row)
    return {"ok": True}


class Start(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hand: Literal["left", "right"]
    capture_consent: StrictBool


@router.post("/capture")
def begin(data: Start, scope: str = Depends(operator)):
    service.require(data.capture_consent, 422, "Confirm consent to capture and save on this Pi.")
    with capture_lock:
        service.require(still_signed_in(scope), 401, "Session ended.")
        no_active_capture(scope)
        uid = selected_wallet(scope)
        service.require(uid, 409, "Open the visitor's wallet before using the camera.")
        try:
            station = service.station_provider()
            service.require(station.health().get("pad_preview") is True, 503, "Update the local Pi reader first.")
        except service.StationUnavailable:
            raise HTTPException(503, "Reader unavailable. Check the Pi before starting.")
        with service.Session() as db:
            palm = db.get(PalmEnrollment, uid)
            if palm and palm.pending_identity:
                for candidate in db.scalars(select(LoginSession).where(
                        LoginSession.role == "pad-capture", LoginSession.expires_at > time.time(),
                        LoginSession.token_hash != capture_key(scope))):
                    service.require(json.loads(candidate.subject)["identity"] != palm.pending_identity,
                                    409, "This capture is already open on another operator tablet.")
        counter.prepare_authorized(uid, data.hand)
        with service.write() as db:
            palm = counter.pending(db, uid)
            cap = Capture(uid, palm.pending_identity, data.hand, secrets.token_hex(16))
            # Only one operator session may drive this pending enrollment.
            for candidate in db.scalars(select(LoginSession).where(
                    LoginSession.role == "pad-capture", LoginSession.expires_at > time.time())):
                service.require(json.loads(candidate.subject)["identity"] != cap.identity,
                                409, "This capture is already open on another operator tablet.")
            db.merge(LoginSession(token_hash=capture_key(scope), role="pad-capture",
                                  subject=json.dumps(vars(cap)), expires_at=db.get(LoginSession, scope).expires_at))
        return start_camera(cap)


def start_camera(cap):
    token = capture_token(cap)
    station_json("/api/demo/enroll/start", token, user_id=cap.identity, display_name=cap.identity, hand=cap.hand)
    return review(cap, token)


@router.get("/capture")
def resume_capture(scope: str = Depends(operator)):
    with capture_lock:
        return capture_view(get_capture(scope))


@router.post("/capture/{run}/{action}")
def perform(run: str, action: Literal["step", "select", "pause", "resume", "cancel", "commit", "remove", "start"],
            frame: int | None = None, hand: Literal["left", "right"] | None = None, scope: str = Depends(operator)):
    with capture_lock:
        service.require(still_signed_in(scope), 401, "Session ended.")
        cap = get_capture(scope, run)
        token = capture_token(cap)
        if action == "cancel":
            return {"state": counter.cancel_capture(cap.uid).state}
        if action == "start":
            service.require(capture_view(cap)["state"] == "prepared", 409, "Check the active capture.")
            return start_camera(cap)
        if action == "commit":
            service.require(hand == cap.hand, 409, "Confirm the enrolled hand.")
            service.require(review(cap, token)["state"] == "ready", 409, "Review the selection first.")
            station_json("/api/demo/enroll/commit", token, confirm_hand=cap.hand)
            return capture_view(cap)
        if action == "step":
            station_json("/api/demo/enroll/step", token)
        else:
            command = {"select": "select", "pause": "stop", "resume": "refill", "remove": "remove"}[action]
            if action == "remove":
                service.require(frame is not None, 422, "Choose a preview.")
            response = station_json("/api/station/enroll-" + command, token,
                                    **({"frame": frame} if action == "remove" else {}))
            if response.get("status") == "REVIEW":
                return review(cap, token, response)
        return review(cap, token)


@router.get("/preview/{run}")
def preview(run: str, frame: int | None = None, scope: str = Depends(operator)):
    cap = get_capture(scope, run)
    token = capture_token(cap)
    try:
        raw = service.station_provider().client.post("/api/station/pad-preview", json={"token": token, "frame": frame})
        service.require(raw.status_code == 200 and raw.headers.get("content-type") == "image/jpeg"
                        and 0 < len(raw.content) <= 256 * 1024, 409, "Preview not available.")
    except httpx.HTTPError:
        raise HTTPException(503, "Preview interrupted.")
    service.require(still_signed_in(scope) and capture_token(get_capture(scope, run)) == token, 409, "Preview ended.")
    return Response(raw.content, media_type="image/jpeg", headers={"Cross-Origin-Resource-Policy": "same-origin",
                                                                 "Cache-Control": "no-store"})


@router.get("/records")
def records(scope: str = Depends(operator)):
    with service.Session() as db:
        wallets = db.scalar(select(func.count()).select_from(Wallet).where(Wallet.user_id.is_not(None)))
        active = set(db.scalars(select(PalmEnrollment.identity).join(User, User.id == PalmEnrollment.user_id)
                     .where(User.consent.is_(True), PalmEnrollment.identity.startswith("pp_", autoescape=True))))
        orders = []
        for order in db.scalars(select(Order).where(Order.merchant_id == SHOP).order_by(Order.created_at.desc()).limit(12)):
            lines = db.scalars(select(OrderItem).where(OrderItem.order_id == order.id))
            intent = service.latest(db, order.id)
            status = order.status
            if intent and (intent.status == "expired" or
                           service.active(intent) and intent.expires_at <= time.time()):
                status = "expired"
            orders.append({"ref": order.id[:8].upper(), "amount": order.total, "created_at": order.created_at,
                           "status": status, "items": [f"{item.quantity} × {item.name}" for item in lines]})
    present = None
    try:
        station = service.station_provider()
        station.health()
        users = station.request("/api/demo/users").get("users")
        if isinstance(users, list):
            present = len(active & {r.get("user_id") for r in users if isinstance(r, dict)
                                    and not r.get("needs_reenrollment")})
    except service.StationUnavailable:
        pass
    return {"wallets": wallets, "linked": len(active), "installed": present, "orders": orders}


def verify_view(scope):
    with verify_lock:
        entry = attempts.get(scope)
        if not entry or entry["until"] <= time.monotonic():
            return {"state": "idle"}
        return {"state": entry["state"]}


@router.get("/session")
def session(scope: str = Depends(operator)):
    return {"verify": verify_view(scope)}


@router.post("/verify")
def verify(scope: str = Depends(operator)):
    stop = threading.Event()
    with verify_lock:
        for key in [k for k, v in attempts.items() if v["until"] <= time.monotonic()]:
            attempts.pop(key)
        service.require(scope not in attempts or attempts[scope]["state"] != "scanning",
                        409, "A scan is already in progress.")
        current = attempts[scope] = {"stop": stop, "state": "scanning", "until": time.monotonic() + 60}
    challenge = Challenge("reader:" + secrets.token_hex(16), SHOP, 0, "MOP", int(time.time()) + 25)
    state = "unavailable"
    try:
        match = service.station_provider().authorize(challenge, lambda: stop.is_set() or not still_signed_in(scope))
        with service.Session() as db:
            palm = db.scalar(select(PalmEnrollment).where(PalmEnrollment.identity == match.identity))
            valid = (service.active_enrollment(palm, True) and palm.hand == match.hand
                     and db.get(User, palm.user_id).consent and match.challenge == challenge
                     and time.time() < challenge.expires_at)
        state = "matched" if valid else "not_matched"
    except service.StationNoMatch:
        state = "not_matched"
    except service.StationUnavailable:
        state = "unavailable"
    finally:
        with verify_lock:
            if stop.is_set() or not still_signed_in(scope):
                state = "cancelled"
            current.update(state=state, until=time.monotonic() + 15)
    return {"state": state}


@router.post("/verify/cancel")
def stop_verification(scope: str = Depends(operator)):
    with verify_lock:
        current = attempts.get(scope)
        if current and current["state"] == "scanning":
            current["stop"].set()
    return verify_view(scope)


@router.delete("/session")
def lock(response: Response, request: Request):
    token = request.cookies.get(COOKIE)
    if token:
        scope = service.digest(token)
        stop_verification(scope)
        with capture_lock:
            cap = get_capture(scope)
            if cap and still_signed_in(scope):
                try:
                    capture_token(cap)
                    counter.cancel_capture(cap.uid)
                except HTTPException:
                    # Do not leave an operator login open because a reader is
                    # offline. An unresolved save is reconciled on next sign-in.
                    pass
            with service.write() as db:
                for key, role in ((scope, "pad"), (capture_key(scope), "pad-capture"),
                                  (wallet_key(scope), "pad-wallet")):
                    row = db.get(LoginSession, key)
                    if row and row.role == role:
                        db.delete(row)
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}
