from pathlib import Path
import sqlite3
import subprocess
import sys
import os

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.operations import mount_operations
from scripts.database import check_database, backup_database, restore_database

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def database(tmp_path):
    path = tmp_path / "pilot.db"
    env = dict(os.environ, PALMPAY_DATABASE_URL="sqlite:///" + path.as_posix())
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, env=env, check=True, capture_output=True)
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO merchants(id,name) VALUES('shop','Synthetic shop')")
        db.execute("INSERT INTO users(id,email,name,password,consent,locale) VALUES('customer','synthetic@example.test','Synthetic customer','fixture',1,'en')")
        db.execute("INSERT INTO wallets(id,user_id,merchant_id,balance) VALUES('customer','customer',NULL,47500),('shop',NULL,'shop',2500)")
        db.execute("INSERT INTO orders(id,merchant_id,total,status,created_at,request_key) VALUES('order','shop',2500,'paid','2026-01-01T00:00:00Z','order-key')")
        db.execute("INSERT INTO payment_intents(id,order_id,merchant_id,amount,currency,expires_at,created_at,status,reason,user_id,reference,paid_at,request_key) VALUES('payment','order','shop',2500,'MOP',1,'2026-01-01T00:00:00Z','paid',NULL,'customer','synthetic-receipt','2026-01-01T00:00:00Z','intent-key')")
        db.execute("INSERT INTO ledger_entries(wallet_id,reference,amount,created_at) VALUES('customer','WELCOME',50000,'2026-01-01T00:00:00Z'),('customer','synthetic-receipt',-2500,'2026-01-01T00:00:00Z'),('shop','synthetic-receipt',2500,'2026-01-01T00:00:00Z')")
    return path


def client_for(path, configured=True):
    app = FastAPI()
    engine = create_engine("sqlite:///" + path.as_posix())
    factory = sessionmaker(engine)
    mount_operations(app, factory, configured=lambda: configured)
    return TestClient(app), engine


def test_health_distinguishes_process_from_schema_readiness(tmp_path):
    path = tmp_path / 'empty.db'
    path.touch()
    client, engine = client_for(path)
    try:
        assert client.get('/api/health').json() == {'status': 'ok'}
        response = client.get('/api/ready')
        assert response.status_code == 503
        assert str(path) not in response.text
    finally:
        engine.dispose()


def test_ready_requires_current_schema_and_operator(database):
    client, engine = client_for(database)
    try:
        assert client.get('/api/ready').status_code == 200
        assert client.get('/api/ready').headers['cache-control'] == 'no-store'
    finally:
        engine.dispose()
    client, engine = client_for(database, False)
    try:
        assert client.get('/api/ready').status_code == 503
    finally:
        engine.dispose()
    with sqlite3.connect(database) as db:
        db.execute("UPDATE alembic_version SET version_num='outdated'")
    client, engine = client_for(database)
    try:
        assert client.get('/api/ready').status_code == 503
    finally:
        engine.dispose()


def test_backup_restore_preserves_migrated_ledger_and_refuses_overwrite(database, tmp_path):
    before = check_database(database)
    assert before['status'] == 'ok'
    backup = tmp_path / 'snapshots' / 'backup.db'
    backup_database(database, backup)
    restored = tmp_path / 'restored.db'
    restore_database(backup, restored)
    assert check_database(restored) == before
    for target in (backup, database):
        with pytest.raises(ValueError):
            backup_database(database, target)
    with pytest.raises(ValueError):
        restore_database(backup, restored)
    env = dict(os.environ, PALMPAY_DATABASE_URL='sqlite:///' + restored.as_posix())
    subprocess.run([sys.executable, '-m', 'alembic', 'upgrade', 'head'], cwd=ROOT, env=env, check=True, capture_output=True)
    assert check_database(restored) == before


def test_check_detects_balance_and_payment_pair_drift_without_exposing_ids(database):
    with sqlite3.connect(database) as db:
        db.execute("UPDATE wallets SET balance=48000 WHERE id='customer'")
        db.execute("DELETE FROM ledger_entries WHERE wallet_id='shop'")
    report = check_database(database)
    assert report['status'] == 'issues'
    assert report['issues']['wallet_balance_mismatches'] == 2
    assert report['issues']['invalid_payment_pairs'] == 1
    assert 'customer' not in str(report)
    assert 'synthetic-receipt' not in str(report)


def test_missing_source_is_not_created_and_invalid_backup_is_not_restored(tmp_path):
    missing = tmp_path / 'missing.db'
    with pytest.raises(ValueError):
        check_database(missing)
    assert not missing.exists()
    invalid = tmp_path / 'invalid.db'
    sqlite3.connect(invalid).close()
    output = tmp_path / 'new.db'
    with pytest.raises(ValueError):
        restore_database(invalid, output)
    assert not output.exists()


def test_ready_rejects_read_only_database_and_does_not_change_balances(database):
    before = check_database(database)
    app = FastAPI()
    engine = create_engine('sqlite://', creator=lambda: sqlite3.connect(database.as_uri() + '?mode=ro', uri=True, check_same_thread=False))
    mount_operations(app, sessionmaker(engine))
    try:
        response = TestClient(app).get('/api/ready')
        assert response.status_code == 503
        assert str(database) not in response.text
    finally:
        engine.dispose()
    client, engine = client_for(database)
    try:
        assert client.get('/api/ready').status_code == 200
        assert client.get('/api/ready').status_code == 200
    finally:
        engine.dispose()
    assert check_database(database) == before


def test_online_backup_includes_committed_wal_data(database, tmp_path):
    with sqlite3.connect(database) as writer:
        assert writer.execute('PRAGMA journal_mode=WAL').fetchone()[0] == 'wal'
        writer.execute('PRAGMA wal_autocheckpoint=0')
        writer.execute("UPDATE wallets SET balance=balance+10000 WHERE id='customer'")
        writer.execute("INSERT INTO ledger_entries(wallet_id,reference,amount,created_at) VALUES('customer','TOPUP-synthetic-wal',10000,'2026-01-01T00:00:00Z')")
        writer.commit()
        assert Path(str(database) + '-wal').exists()
        destination = tmp_path / 'wal-snapshot.db'
        report = backup_database(database, destination)
        assert report['total_balance'] == 60000
        assert report['ledger_entry_count'] == 4
        assert report == check_database(database)
