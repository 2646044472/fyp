from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi.responses import JSONResponse
from sqlalchemy import text


def mount_operations(app, get_session, configured=lambda: True):
    root = Path(__file__).resolve().parents[1]
    config = Config(str(root / 'alembic.ini'))
    config.set_main_option('script_location', str(root / 'backend/migrations'))
    expected = set(ScriptDirectory.from_config(config).get_heads())

    @app.get('/api/health', include_in_schema=False)
    def health():
        return JSONResponse({'status': 'ok'}, headers={'Cache-Control': 'no-store'})

    @app.get('/api/ready', include_in_schema=False)
    def ready():
        reason = None
        if not configured():
            reason = 'Configure the operator access key before opening the counter.'
        else:
            try:
                with get_session() as db:
                    revisions = set(db.scalars(text('SELECT version_num FROM alembic_version')))
                    db.execute(text('SELECT id, balance FROM wallets LIMIT 1')).all()
                    db.execute(text('UPDATE wallets SET balance=balance WHERE 0'))
                    db.rollback()
                    if revisions != expected:
                        reason = 'Apply the current database migrations before opening the counter.'
            except Exception:
                reason = 'Check the database location and apply the current migrations.'
        if reason:
            return JSONResponse({'status': 'not_ready', 'message': reason}, status_code=503,
                                headers={'Cache-Control': 'no-store'})
        return JSONResponse({'status': 'ready'}, headers={'Cache-Control': 'no-store'})
