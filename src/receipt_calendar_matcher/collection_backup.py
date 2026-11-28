"""Bounded, change-driven SQLite backups. Never prunes legacy timestamp copies."""
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
import sqlite3
import uuid

SLOTS = 14


def fingerprint(connection):
    """Ignore polling telemetry, include persisted source and review metadata."""
    if connection.in_transaction:
        raise ValueError('Commit pending changes before creating a backup')
    hasher = hashlib.sha256()
    connection.execute('BEGIN')
    try:
        tables = connection.execute("SELECT name,sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name!='runs' ORDER BY name").fetchall()
        hasher.update(str(connection.execute('PRAGMA user_version').fetchone()[0]).encode())
        for table, schema in tables:
            quote = lambda name: '"' + name.replace('"', '""') + '"'
            columns = [row[1] for row in connection.execute('PRAGMA table_info('+quote(table)+')')]
            if table == 'origins': columns.remove('last_seen')
            if table == 'channels': columns = [c for c in columns if c not in {'checked_at','detail'}]
            hasher.update(json.dumps([table,schema,columns],ensure_ascii=False).encode())
            selection = ','.join(quote(c) for c in columns)
            ordering = ','.join(str(i+1) for i in range(len(columns)))
            for row in connection.execute('SELECT '+selection+' FROM '+quote(table)+' ORDER BY '+ordering):
                hasher.update(json.dumps(list(row),ensure_ascii=False,separators=(',',':')).encode())
                hasher.update(b'\n')
        return hasher.hexdigest()
    finally:
        connection.rollback()  # read transaction only


def file_hash(path):
    h=hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda:handle.read(1024*1024),b''):h.update(chunk)
    return h.hexdigest()


def backup(collection):
    from .collection import atomic_json
    folder=collection.data/'backups'/'managed'
    folder.mkdir(parents=True,exist_ok=True)
    if folder.resolve()!=folder or folder.parent.is_symlink():raise ValueError('Backup directory must not be a symlink')
    lock_path=folder/'backup.lock';state_path=folder/'state.json'
    if lock_path.is_symlink() or state_path.is_symlink():raise ValueError('Backup metadata must not be a symlink')
    with lock_path.open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        state=json.loads(state_path.read_text()) if state_path.exists() else None
        if state:
            if state.get('version')!=1 or type(state.get('generation')) is not int or state['generation']<0:raise ValueError('Invalid backup state; preserve existing copies')
            latest=folder/f"collection-{state['generation']%SLOTS:02d}.sqlite3"
            if latest.is_symlink():raise ValueError('Backup must not be a symlink')
            unchanged=fingerprint(collection.db)==state['fingerprint']
            if unchanged and latest.is_file() and file_hash(latest)==state['sha256']:return latest
            generation=state['generation']+1
        else:
            if any(folder.glob('collection-*.sqlite3')):raise ValueError('Backup state missing; preserve orphan snapshots for recovery')
            generation=0
        target=folder/f'collection-{generation%SLOTS:02d}.sqlite3'
        if target.is_symlink():raise ValueError('Backup must not be a symlink')
        temporary=folder/('.pending-'+uuid.uuid4().hex+'.sqlite3')
        try:
            dest=sqlite3.connect(temporary)
            try:
                if collection.db.in_transaction:raise ValueError('Commit pending changes before backup')
                collection.db.backup(dest)
                if dest.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('Backup integrity check failed')
                saved_fingerprint=fingerprint(dest)
            finally:dest.close()
            with temporary.open('rb') as handle:os.fsync(handle.fileno())
            sha=file_hash(temporary)
            os.replace(temporary,target)
            atomic_json(state_path,{'version':1,'slots':SLOTS,'generation':generation,'latest':target.name,
                                   'at':datetime.now(timezone.utc).isoformat(),'fingerprint':saved_fingerprint,'sha256':sha})
            return target
        finally:
            if temporary.exists():temporary.unlink()  # only this invocation's incomplete file
