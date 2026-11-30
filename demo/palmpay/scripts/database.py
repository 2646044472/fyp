import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3


def read_database(path):
    path = Path(path).resolve()
    if not path.is_file():
        raise ValueError('The source database must already exist.')
    db = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=10)
    db.execute('PRAGMA query_only=ON')
    return db


def check_database(path):
    try:
        with closing(read_database(path)) as db:
            integrity = db.execute('PRAGMA integrity_check').fetchall() == [('ok',)]
            foreign_keys = len(db.execute('PRAGMA foreign_key_check').fetchall())
            versions = [row[0] for row in db.execute('SELECT version_num FROM alembic_version')]
            mismatches = db.execute("""
                SELECT COUNT(*) FROM wallets w
                WHERE w.balance != COALESCE((SELECT SUM(e.amount) FROM ledger_entries e WHERE e.wallet_id=w.id),0)
            """).fetchone()[0]
            invalid_pairs = db.execute("""
                SELECT COUNT(*) FROM payment_intents p
                WHERE p.status='paid' AND (
                    p.reference IS NULL OR
                    (SELECT COUNT(*) FROM ledger_entries e WHERE e.reference=p.reference) != 2 OR
                    (SELECT COUNT(*) FROM ledger_entries e JOIN wallets w ON w.id=e.wallet_id
                     WHERE e.reference=p.reference AND w.user_id=p.user_id AND e.amount=-p.amount) != 1 OR
                    (SELECT COUNT(*) FROM ledger_entries e JOIN wallets w ON w.id=e.wallet_id
                     WHERE e.reference=p.reference AND w.merchant_id=p.merchant_id AND e.amount=p.amount) != 1
                )
            """).fetchone()[0]
            negative = db.execute('SELECT COUNT(*) FROM wallets WHERE balance<0').fetchone()[0]
            issues = {'integrity_failures': int(not integrity), 'foreign_key_failures': foreign_keys,
                      'wallet_balance_mismatches': mismatches, 'invalid_payment_pairs': invalid_pairs,
                      'negative_balances': negative}
            return {'status': 'issues' if any(issues.values()) else 'ok',
                    'schema_revisions': versions,
                    'wallet_count': db.execute('SELECT COUNT(*) FROM wallets').fetchone()[0],
                    'ledger_entry_count': db.execute('SELECT COUNT(*) FROM ledger_entries').fetchone()[0],
                    'paid_payment_count': db.execute("SELECT COUNT(*) FROM payment_intents WHERE status='paid'").fetchone()[0],
                    'total_balance': db.execute('SELECT COALESCE(SUM(balance),0) FROM wallets').fetchone()[0],
                    'issues': issues}
    except sqlite3.Error as error:
        raise ValueError('The file is not a readable PalmPay database.') from error


def backup_database(source, destination):
    source, destination = Path(source).resolve(), Path(destination).resolve()
    if source == destination or destination.exists():
        raise ValueError('Choose a new backup file. Existing files are never overwritten.')
    if check_database(source)['status'] != 'ok':
        raise ValueError('The database failed its ledger checks. Investigate before making a recovery snapshot.')
    destination.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    os.close(descriptor)
    try:
        with closing(read_database(source)) as original, closing(sqlite3.connect(destination)) as snapshot:
            original.backup(snapshot)
        report = check_database(destination)
        if report['status'] != 'ok':
            raise ValueError('The snapshot failed its ledger checks.')
        return report
    except Exception:
        destination.unlink(missing_ok=True)
        raise


def restore_database(source, destination):
    return backup_database(source, destination)


def main():
    parser = argparse.ArgumentParser(description='Check or snapshot a local PalmPay SQLite database. Output contains aggregate counts only.')
    commands = parser.add_subparsers(dest='command', required=True)
    check = commands.add_parser('check')
    check.add_argument('--database', type=Path, required=True)
    for name in ('backup', 'restore'):
        command = commands.add_parser(name)
        command.add_argument('--database', type=Path, required=True, help='Existing source database or backup')
        command.add_argument('--output', type=Path, required=True, help='New destination file; never overwritten')
    args = parser.parse_args()
    try:
        if args.command == 'check':
            report = check_database(args.database)
        else:
            action = backup_database if args.command == 'backup' else restore_database
            report = action(args.database, args.output)
        print(json.dumps(report, sort_keys=True))
        return 0 if report['status'] == 'ok' else 1
    except ValueError as error:
        parser.exit(2, 'Database operation failed: ' + str(error) + '\n')
    except OSError:
        parser.exit(2, 'Database operation failed: Check local file permissions and the destination directory.\n')


if __name__ == '__main__':
    raise SystemExit(main())
