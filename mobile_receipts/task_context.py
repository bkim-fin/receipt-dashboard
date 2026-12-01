"""Temporary conversation turns for a receipt or monthly review."""
import sqlite3
import uuid
from contextlib import contextmanager


@contextmanager
def database(root):
    db = sqlite3.connect(root / "data/mobile_context.sqlite3", timeout=10)
    try:
        with db:
            db.execute("CREATE TABLE IF NOT EXISTS tasks (month TEXT, receipt TEXT, token TEXT UNIQUE, PRIMARY KEY(month, receipt))")
            db.execute("CREATE TABLE IF NOT EXISTS turns (token TEXT, question TEXT, answer TEXT)")
            yield db
    finally:
        db.close()


def begin(root, month, receipt, question):
    with database(root) as db:
        db.execute("INSERT OR IGNORE INTO tasks VALUES (?,?,?)", (month, receipt, uuid.uuid4().hex))
        token = db.execute("SELECT token FROM tasks WHERE month=? AND receipt=?", (month, receipt)).fetchone()[0]
        db.execute("DELETE FROM turns WHERE token=? AND answer IS NULL", (token,))
        entry = db.execute("INSERT INTO turns VALUES(?,?,NULL)", (token, question))
        return token, entry.lastrowid


def history(root, month, receipt):
    with database(root) as db:
        rows = db.execute("""SELECT question, answer FROM turns JOIN tasks USING(token)
            WHERE month=? AND receipt=? ORDER BY turns.rowid DESC LIMIT 8""", (month, receipt)).fetchall()
    return [dict(question=q, answer=a) for q, a in reversed(rows)]


def append(root, token, entry, answer):
    with database(root) as db:
        db.execute("UPDATE turns SET answer=? WHERE token=? AND rowid=? AND answer IS NULL", (answer, token, entry))
        db.execute("DELETE FROM turns WHERE token=? AND rowid NOT IN (SELECT rowid FROM turns WHERE token=? ORDER BY rowid DESC LIMIT 8)", (token, token))


def finish(root, month, receipt):
    with database(root) as db:
        db.execute("DELETE FROM turns WHERE token IN (SELECT token FROM tasks WHERE month=? AND receipt=?)", (month, receipt))
        db.execute("DELETE FROM tasks WHERE month=? AND receipt=?", (month, receipt))


def active(root):
    with database(root) as db:
        return db.execute("SELECT month,receipt FROM tasks").fetchall()
