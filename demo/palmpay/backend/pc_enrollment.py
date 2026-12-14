"""Operator-controlled enrollment through the existing local camera station."""
import hmac
import json
import time

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from typing import Literal
from starlette.concurrency import run_in_threadpool

from . import main as service
from .models import PalmEnrollment, User

router = APIRouter(prefix="/api/merchant/enrollments", dependencies=[Depends(service.merchant)])


@router.post("/customers", status_code=201)
def create_customer(data: service.Registration):
    return service.register(data, Response())


class EnrollmentStart(service.Credentials):
    hand: str
    capture_consent: bool


def pending(db, uid):
    palm = db.get(PalmEnrollment, uid)
    service.require(palm and palm.pending_identity and palm.pairing_code and palm.expires_at
                    and palm.expires_at > time.time(), 409, "Enrollment expired. Sign in again at the counter.")
    return palm


@router.post("")
def prepare(data: EnrollmentStart):
    service.require(data.capture_consent, 422, "Confirm the customer's capture consent.")
    return prepare_authorized(credential_uid(data), data.hand)


def credential_uid(data: service.Credentials):
    with service.Session() as db:
        user = db.scalar(service.select(User).where(User.email == data.email.lower()))
        salt, expected = user.password.split(':') if user else ('00' * 16, '0' * 128)
        valid = hmac.compare_digest(service.password_hash(data.password, salt), expected)
        service.require(user and valid, 401, 'Incorrect customer email or password.')
        return user.id


def prepare_authorized(uid, hand):
    """Only verified counter callers may bind the current consent and hand."""
    station = isinstance(service.provider, service.StationProvider)
    if station:
        service.station_provider()
    else:
        service.demo_enabled()
    service.require(hand in ('left', 'right'), 422, "Choose a hand.")
    with service.Session() as db:
        palm = db.get(PalmEnrollment, uid)
        service.require(not service.active_enrollment(palm, station), 409,
                        'This customer already has a registered palm.')
        expired_pending = bool(palm and palm.pending_identity and palm.pairing_code
                               and (not palm.expires_at or palm.expires_at <= time.time()))
    if expired_pending:
        state = cancel_capture(uid)
        service.require(not state.enrolled, 409, 'The saved palm is already linked to this wallet.')
    with service.write() as db:
        user = db.get(User, uid)
        palm = db.get(PalmEnrollment, uid)
        service.require(not service.active_enrollment(palm, station), 409,
                        'This customer already has a registered palm.')
        if not palm:
            palm = PalmEnrollment(user_id=uid, hand=hand)
            db.add(palm)
        if not (palm.pending_identity and palm.pairing_code and len(palm.pairing_code) == 32
                and palm.expires_at and palm.expires_at > time.time()):
            palm.pending_identity = 'pp_' + service.new_id()
            palm.pairing_code = service.new_id()
            palm.expires_at = int(time.time()) + 1800
            palm.hand = hand
        service.require(palm.hand == hand, 409, 'Resume the original hand or cancel that enrollment first.')
        user.consent = True
        service.audit(db, 'counter_capture_consent', uid)
        return {'id':uid, 'name':user.name, 'hand':palm.hand}


@router.post("/{uid}/simulate")
def simulated_counter_enrollment(uid: str):
    service.demo_enabled()
    with service.write() as db:
        palm = db.get(PalmEnrollment, uid)
        if service.active_enrollment(palm, False):
            return {"ok": True}
        palm = pending(db, uid)
        palm.identity = service.new_id()
        palm.pending_identity = palm.pairing_code = palm.expires_at = None
        service.audit(db, "simulated_counter_enrollment", uid)
    return {"ok": True}


class EnrollmentStatus(BaseModel):
    enrolled: bool
    state: Literal['pending', 'enrolled', 'expired', 'cancelled']


def bind_saved(uid, identity):
    with service.write() as db:
        palm = db.get(PalmEnrollment, uid)
        service.require(palm and db.get(User, uid).consent, 409, 'Capture consent was revoked.')
        if palm.identity == identity and service.active_enrollment(palm, True):
            return EnrollmentStatus(enrolled=True, state='enrolled')
        service.require(palm.pending_identity == identity, 409,
                        'Enrollment changed. Refresh the counter.')
        palm.identity = identity
        palm.pending_identity = palm.pairing_code = palm.expires_at = None
        service.audit(db, 'counter_enrollment_recovered', uid)
    return EnrollmentStatus(enrolled=True, state='enrolled')


def capture_snapshot(uid):
    with service.Session() as db:
        service.require(db.get(User, uid), 404, 'Customer not found.')
        palm = db.get(PalmEnrollment, uid)
        return (bool(service.active_enrollment(palm, isinstance(service.provider, service.StationProvider))),
                palm.pending_identity if palm else None, palm.pairing_code if palm else None,
                palm.expires_at if palm else None)


def station_saved(uid, identity):
    try:
        if service.provider.enrolled(identity):
            return bind_saved(uid, identity)
    except service.StationUnavailable:
        raise HTTPException(503, 'Cannot confirm the saved enrollment. Reconnect to the camera station.')


@router.get('/{uid}', response_model=EnrollmentStatus)
def enrollment_status(uid: str):
    enrolled, identity, token, expires_at = capture_snapshot(uid)
    if enrolled:
        return EnrollmentStatus(enrolled=True, state='enrolled')
    station = isinstance(service.provider, service.StationProvider)
    if identity and station:
        recovered = station_saved(uid, identity)
        if recovered:
            return recovered
    if not identity or not token:
        return EnrollmentStatus(enrolled=False, state='cancelled')
    if not expires_at or expires_at <= time.time():
        return EnrollmentStatus(enrolled=False, state='expired')
    if station:
        try:
            result = service.provider.request('/api/demo/enroll/status', {'token':token})
        except service.StationUnavailable:
            raise HTTPException(503, 'Camera station unavailable. Reconnect and check the enrollment again.')
        state = result.get('status')
        if state in {'EXPIRED', 'CANCELLED'}:
            with service.write() as db:
                palm = db.get(PalmEnrollment, uid)
                if palm and palm.pending_identity == identity and palm.pairing_code == token:
                    palm.expires_at = int(time.time()) - 1
            return EnrollmentStatus(enrolled=False, state='expired' if state == 'EXPIRED' else 'cancelled')
        if state == 'COMPLETED':
            raise HTTPException(503, 'The station finished capture but its saved template is not confirmed. Check again.')
    return EnrollmentStatus(enrolled=False, state='pending')


@router.post('/{uid}/cancel', response_model=EnrollmentStatus)
def cancel_capture(uid: str):
    enrolled, identity, token, _ = capture_snapshot(uid)
    if enrolled:
        return EnrollmentStatus(enrolled=True, state='enrolled')
    if identity and token and isinstance(service.provider, service.StationProvider):
        recovered = station_saved(uid, identity)
        if recovered:
            return recovered
        try:
            result = service.provider.request('/api/demo/enroll/cancel', {'token':token})
        except service.StationUnavailable:
            raise HTTPException(503, 'Capture could not be stopped. Reconnect to the camera station and retry.')
        if result.get('status') == 'COMPLETED':
            recovered = station_saved(uid, identity)
            if recovered:
                return recovered
            raise HTTPException(503, 'The saved template is not confirmed. Check enrollment before leaving.')
        service.require(result.get('status') in {'CANCELLED', 'EXPIRED'}, 503,
                        'The station has not confirmed cancellation. Retry before leaving.')
    with service.write() as db:
        palm = db.get(PalmEnrollment, uid)
        if palm and palm.pending_identity == identity and palm.pairing_code == token:
            palm.pending_identity = palm.pairing_code = palm.expires_at = None
            service.audit(db, 'counter_enrollment_cancelled', uid)
    return EnrollmentStatus(enrolled=False, state='cancelled')


@router.get("/{uid}/station/{path:path}", include_in_schema=False)
@router.post("/{uid}/station/{path:path}", include_in_schema=False)
async def station_proxy(uid: str, path: str, request: Request):
    station = service.station_provider()
    if path == 'api/demo/enroll/cancel' and request.method == 'POST':
        result = await run_in_threadpool(cancel_capture, uid)
        return Response(json.dumps({**result.model_dump(), 'status':'COMPLETED' if result.enrolled else 'CANCELLED'}),
                        media_type='application/json', headers={'Cache-Control':'no-store'})
    allowed_get = {"", "frame.jpg", "api/station/enroll-status"}
    allowed_post = {"api/demo/enroll/" + action for action in ("start", "status", "step", "commit", "cancel")}
    allowed_post |= {"api/station/" + action for action in (
        "enroll-review", "enroll-remove", "enroll-refill", "enroll-stop", "enroll-select", "enroll-image", "camera-sleep")}
    service.require(path in (allowed_get if request.method == "GET" else allowed_post), 404, "Unknown enrollment action.")
    with service.Session() as db:
        palm = pending(db, uid)
        token, identity, hand = palm.pairing_code, palm.pending_identity, palm.hand
    payload = None
    if request.method == "POST":
        body = await request.body()
        service.require(len(body) <= 4096, 413, "Request too large.")
        try:
            payload = json.loads(body)
        except ValueError:
            raise HTTPException(422, "Invalid enrollment request.")
        service.require(isinstance(payload, dict), 422, "Invalid enrollment request.")
        payload["token"] = token
        if path.endswith("/start"):
            payload.update(user_id=identity, display_name=identity, hand=hand)
        if path.endswith("/commit"):
            payload["confirm_hand"] = hand
    try:
        async with httpx.AsyncClient(base_url=str(station.client.base_url), timeout=45, trust_env=False) as client:
            result = await client.request(request.method, "/enroll" if not path else "/" + path, json=payload)
            if path.endswith("/commit") and result.is_success:
                # Saving may have completed even if the previous HTTP reply was lost.
                users = await client.get("/api/demo/users")
                users.raise_for_status()
                exists = any(user.get("user_id") == identity and not user.get("needs_reenrollment")
                             for user in users.json().get("users", []))
                service.require(exists, 409, "The station has not saved a valid template yet.")
                await run_in_threadpool(bind_saved, uid, identity)
    except httpx.HTTPError:
        raise HTTPException(503, "Camera station unavailable. Check the connection and retry.")
    if not path and result.is_success:
        prefix = f"/api/merchant/enrollments/{uid}/station"
        html = result.text.replace("'/api/", "'" + prefix + "/api/")
        html = html.replace("'/frame.jpg'", "'" + prefix + "/frame.jpg'")
        html = html.replace("'fypFpnEnrollment'", json.dumps("counterPalm_" + uid))
        setup = """<style>
nav{display:none!important}#form label:has(input),#form label:has(select[name="hand"]){display:none!important}
body{margin:0;background:#f7f8f5!important;color:#111513!important;font-family:Arial,sans-serif!important}
button{background:#08734f!important;border-color:#08734f!important;border-radius:10px!important}
button.secondary{background:white!important;color:#08734f!important}
.panel,.card{border-color:#dde4dc!important}
</style>
<script>window.addEventListener('DOMContentLoaded',()=>{const f=document.getElementById('form');
const values=VALUES;for(const [key,value] of Object.entries(values)){f.elements[key].value=value;}
f.elements.hand.disabled=true;
});</script>""".replace("VALUES", json.dumps({"user_id": identity, "display_name": identity, "hand": hand}))
        fixed_hand = 'Left hand' if hand == 'left' else 'Right hand'
        html = html.replace('<form id="form">', '<form id="form"><p id="counter-assigned-hand" role="note">Capture hand: '
                            + fixed_hand + '. Assigned at the counter.</p>', 1)
        html = html.replace("</head>", setup + "</head>")
        return Response(html, media_type="text/html", headers={"Cache-Control": "no-store"})
    return Response(result.content, status_code=result.status_code,
                    media_type=result.headers.get("content-type", "application/json"),
                    headers={"Cache-Control": "no-store"})
