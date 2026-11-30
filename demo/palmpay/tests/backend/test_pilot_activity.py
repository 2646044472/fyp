from fastapi.testclient import TestClient
from sqlalchemy import select

from backend import main
from backend.models import LedgerEntry, Wallet
from test_payments import setup, key, order_and_intent, approve


def test_capabilities_keep_simulated_funds_separate_from_authorization(setup, monkeypatch):
    operator, customer, _ = setup
    caps = customer.get('/api/capabilities')
    assert caps.status_code == 200
    assert caps.json() == {
        'product_mode': 'pilot', 'funds_mode': 'simulated', 'currency': 'MOP',
        'authorization': 'mock', 'initial_credit': 50000,
        'demo_topup': {'enabled': True, 'amount': 10000},
    }
    station = main.StationProvider('http://127.0.0.1:8080', 0.80)
    monkeypatch.setattr(main, 'provider', station)
    monkeypatch.setattr(main, 'DEMO', False)
    assert customer.get('/api/capabilities').json()['authorization'] == 'fpn'
    assert customer.post('/api/wallet/demo-topup', headers=key()).json()['balance'] == 60000
    station.client.close()


def test_activity_accounts_for_every_balance_movement_and_retries(setup):
    operator, customer, _ = setup
    _, intent = order_and_intent(operator)
    paid = approve(operator, intent)
    topup_key = key()
    for _ in range(2):
        assert customer.post('/api/wallet/demo-topup', headers=topup_key).status_code == 200
    response = customer.get('/api/wallet/activity')
    assert response.status_code == 200
    rows = response.json()
    assert [row['kind'] for row in rows] == ['demo_topup', 'purchase', 'opening_credit']
    assert [row['amount'] for row in rows] == [10000, -2500, 50000]
    assert len({row['id'] for row in rows}) == 3
    assert rows[1]['payment'] == paid
    assert rows[1]['reference'] == paid['reference']
    assert rows[0]['payment'] is None and rows[2]['payment'] is None
    assert sum(row['amount'] for row in rows) == customer.get('/api/wallet').json()['balance']
    assert customer.get('/api/wallet/activity').json() == rows


def test_activity_is_customer_scoped_and_keeps_unknown_adjustments(setup):
    _, customer, factory = setup
    with factory.begin() as db:
        wallet = db.scalar(select(Wallet).where(Wallet.user_id.is_not(None)))
        wallet.balance += 100
        db.add(LedgerEntry(wallet_id=wallet.id, reference='REVIEWED-CORRECTION', amount=100, created_at=main.now()))
    rows = customer.get('/api/wallet/activity').json()
    assert rows[0]['kind'] == 'adjustment' and rows[0]['amount'] == 100
    with TestClient(main.app) as other:
        assert other.post('/api/auth/register', json={'name':'Other', 'email':'other@example.test',
                          'password':'testing-password', 'consent':True}).status_code == 201
        activity = other.get('/api/wallet/activity').json()
        assert len(activity) == 1 and activity[0]['kind'] == 'opening_credit'
        assert all(row['reference'] != 'REVIEWED-CORRECTION' for row in activity)
    assert customer.get('/api/wallet/activity').json() == rows
