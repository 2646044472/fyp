"""Tablet isolation, failure handling and order idempotency. No camera or data."""
import time
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend import main
from backend.models import LoginSession, PaymentIntent
from test_payments import key, order_and_intent, setup
from test_station import station_client

ROUTE = "/api/kiosk"
CART = {"items": [{"product_id": "iced-latte", "quantity": 1}]}


ORIGIN = "https://tablet.example.test"


def authorized_tablet(monkeypatch):
    monkeypatch.setattr(main, "pilot_settings", main.PilotSettings(public_origin=ORIGIN))
    monkeypatch.setenv("PALMPAY_SECURE_COOKIES", "1")
    return TestClient(main.app, base_url=ORIGIN, headers={"Origin": ORIGIN}, client=("127.0.0.1", 9000))


@pytest.fixture
def tablet(setup, monkeypatch):
    station, calls = station_client({"id": "pp_synthetic"})
    monkeypatch.setattr(main, "provider", station)
    secret = uuid4().hex
    monkeypatch.setenv("PALMPAY_KIOSK_KEY", secret)
    kiosk = authorized_tablet(monkeypatch)
    assert kiosk.post(ROUTE + "/session", json={"key": secret}).status_code == 200
    try:
        yield kiosk, secret, calls
    finally:
        station.client.close()
        kiosk.close()


def test_pairing_is_separate_fpn_only_and_limited(setup, monkeypatch):
    operator, wallet, _ = setup
    kiosk = authorized_tablet(monkeypatch)
    secret = uuid4().hex
    monkeypatch.setenv("PALMPAY_KIOSK_KEY", secret)
    path = ROUTE + "/session"
    assert kiosk.post(path, json={"key": secret}).status_code == 503
    station, _ = station_client({"id": "pp_synthetic"})
    monkeypatch.setattr(main, "provider", station)
    monkeypatch.setattr(main, "OPERATOR_KEY", secret)
    assert kiosk.post(path, json={"key": secret}).status_code == 503
    monkeypatch.setattr(main, "OPERATOR_KEY", "test-operator")
    assert operator.post(path, json={"key": secret}).status_code == 403
    assert wallet.post(path, json={"key": secret}).status_code == 403
    assert kiosk.post(path, json={"key": secret}, headers={"Origin": "https://other.example"}).status_code == 403
    monkeypatch.setattr(main, "login_limiter", main.LoginLimiter(limit=1))
    assert kiosk.post(path, json={"key": "test-operator"}).status_code == 401
    assert kiosk.post(path, json={"key": secret}).status_code == 429
    station.client.close()


def test_tablet_has_no_admin_wallet_or_camera_access(tablet, setup, monkeypatch):
    kiosk, secret, _ = tablet
    operator, _, db_factory = setup
    assert kiosk.get(ROUTE + "/menu").status_code == 200
    for path in ("/api/merchant/session", "/api/merchant/orders", "/api/merchant/products",
                 "/api/wallet", "/api/wallet/activity", "/api/station/status",
                 "/api/merchant/enrollments/example/station/frame.jpg"):
        assert kiosk.get(path).status_code == 401
    _, foreign = order_and_intent(operator)
    assert kiosk.post(f"/api/station/payments/{foreign['id']}/authorize").status_code == 401
    assert kiosk.post(f"/api/dev/payments/{foreign['id']}/simulate", json={}).status_code == 401
    assert kiosk.post(ROUTE + "/orders", headers=key(), json={**CART, "amount": 1}).status_code == 422
    assert kiosk.post(ROUTE + "/orders", headers=key(),
                      json={"items": [{**CART["items"][0], "price": 1}]}).status_code == 422
    assert kiosk.post(ROUTE + "/orders", headers=key(),
                      json={"items": CART["items"] * 2}).status_code == 422
    assert kiosk.post(ROUTE + "/orders", json=CART).status_code == 422
    assert kiosk.get(ROUTE + "/payments/" + foreign["id"]).status_code == 404
    cookie = kiosk.cookies["palm_kiosk"]
    with db_factory.begin() as db:
        db.get(LoginSession, main.digest(cookie)).expires_at = int(time.time()) - 1
    assert kiosk.get(ROUTE + "/menu").status_code == 401
    assert kiosk.post(ROUTE + "/session", json={"key": secret}).status_code == 200
    monkeypatch.setenv("PALMPAY_KIOSK_KEY", uuid4().hex)
    assert kiosk.get(ROUTE + "/menu").status_code == 401


def test_ticket_is_bound_to_one_pairing_and_cannot_fall_back(tablet, setup, monkeypatch):
    kiosk, secret, calls = tablet
    operator, _, db_factory = setup
    headers = key()
    ticket = kiosk.post(ROUTE + "/orders", json=CART, headers=headers).json()
    assert ticket["amount"] == 2500 and ticket["currency"] == "MOP"
    assert kiosk.post(ROUTE + "/orders", json=CART, headers=headers).json() == ticket
    changed = {"items": [{"product_id": "iced-latte", "quantity": 2}]}
    assert kiosk.post(ROUTE + "/orders", json=changed, headers=headers).status_code == 409
    path = ROUTE + "/payments/" + ticket["id"]
    other = authorized_tablet(monkeypatch)
    assert other.post(ROUTE + "/session", json={"key": secret}).status_code == 200
    assert other.get(path).status_code == 404
    for action in ("authorize", "cancel"):
        assert other.post(path + "/" + action).status_code == 404
    assert kiosk.get(path).headers["cache-control"] == "no-store"
    assert not calls
    monkeypatch.setattr(main, "provider", main.MockAuthorizationProvider())
    assert kiosk.post(path + "/authorize").status_code == 503
    assert operator.post("/api/dev/payments/" + ticket["id"] + "/simulate",
                         json={"email": "lena@example.test"}).status_code == 409
    with db_factory() as db:
        assert db.scalar(select(PaymentIntent)).status == "awaiting_authorization"


def test_terminal_cancel_expiry_and_session_lock_do_not_capture(tablet, monkeypatch):
    kiosk, _, calls = tablet
    ticket = kiosk.post(ROUTE + "/orders", json=CART, headers=key()).json()
    path = ROUTE + "/payments/" + ticket["id"]
    assert kiosk.post(path + "/cancel").json()["status"] == "cancelled"
    assert kiosk.post(path + "/authorize").json()["status"] == "cancelled"
    monkeypatch.setattr(main, "TTL", 0)
    ticket = kiosk.post(ROUTE + "/orders", json=CART, headers=key()).json()
    assert kiosk.post(ROUTE + "/payments/" + ticket["id"] + "/authorize").json()["status"] == "expired"
    assert not calls
    cookie = kiosk.cookies["palm_kiosk"]
    assert kiosk.delete(ROUTE + "/session").status_code == 200
    kiosk.cookies.set("palm_kiosk", cookie)
    assert kiosk.get(ROUTE + "/menu").status_code == 401


def test_kiosk_requires_private_https_and_separate_credentials(tablet, setup, monkeypatch):
    kiosk, secret, _ = tablet
    path = ROUTE + "/session"
    data = {"key":secret}
    for host, url, headers in [
        ("198.51.100.15", ORIGIN, {"Origin":ORIGIN}),
        ("127.0.0.1", "http://tablet.example.test", {"Origin":ORIGIN}),
        ("127.0.0.1", "https://unexpected.example.test", {"Origin":ORIGIN}),
        ("127.0.0.1", ORIGIN, {}),
        ("127.0.0.1", ORIGIN, {"Origin":ORIGIN, "Sec-Fetch-Site":"same-site"}),
    ]:
        with TestClient(main.app, base_url=url, client=(host, 9000), headers=headers) as unsafe:
            assert unsafe.post(path, json=data).status_code == 403
    for role in setup[:2]:
        with authorized_tablet(monkeypatch) as shared:
            shared.cookies.update({k:v for k,v in role.cookies.items()})
            assert shared.post(path, json=data).status_code == 403
    monkeypatch.setenv("PALMPAY_SECURE_COOKIES", "0")
    assert kiosk.get(ROUTE + "/menu").status_code == 403


def test_numeric_hotspot_origin_on_dedicated_app(tablet, monkeypatch):
    from backend.tablet import app

    _, secret, _ = tablet
    origin = "https://192.168.50.1:8443"
    monkeypatch.setattr(main, "OPERATOR_KEY", uuid4().hex)
    monkeypatch.setattr(main, "pilot_settings", main.PilotSettings(public_origin=origin))
    with TestClient(app, base_url=origin, client=("192.168.50.23", 19735)) as hotspot:
        assert hotspot.post(ROUTE + "/session", headers={"Origin": origin}, json={"key": secret}).status_code == 200
        assert hotspot.get(ROUTE + "/menu").status_code == 200
        assert hotspot.get("/api/pad/wallet").status_code == 403
        assert hotspot.get("/wallet").status_code == 404
        assert hotspot.get(ROUTE + "/menu", headers={"Host": "192.168.50.2:8443"}).status_code == 403
