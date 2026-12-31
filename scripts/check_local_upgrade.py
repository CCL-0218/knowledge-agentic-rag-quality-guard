"""Verify an idle local database before restarting the local service."""
import sqlite3
from datetime import datetime
from pathlib import Path

root=Path(__file__).resolve().parents[1]
dbfile=root/'data/quality.db'
with sqlite3.connect(dbfile) as db:
    active=[r for r in db.execute('SELECT id,status FROM evaluations') if r[1] in {'queued','running'}]
    if active:
        raise SystemExit('Cannot restart while evaluations are active: '+str(active))
    folder=root/'data/backups'
    folder.mkdir(exist_ok=True)
    backup=folder/('before-corpus-upgrade-'+datetime.now().strftime('%Y%m%d-%H%M%S')+'.db')
    with sqlite3.connect(backup) as target:
        db.backup(target)
print('No active evaluations; database backup created.')
