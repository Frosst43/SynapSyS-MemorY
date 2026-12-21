"""Transactional lifecycle of exact decision topics and shared handoffs.

Inactive rows have expires_ms=0 so older v2 readers also exclude them. The
original deadline is kept separately and is never extended by an owner choice.
"""
from __future__ import annotations

import hashlib
import json
import unicodedata

from . import handoff

HANDOFF = "handoff-v1"
TRACKED = ("decision", "preference")


def topic(kind, title, tags):
    if kind in TRACKED:
        key = " ".join(unicodedata.normalize("NFC", title).casefold().split())
        return kind + ":" + key
    if kind == "summary" and title == handoff.TITLE and tags == [handoff.TAG]:
        return HANDOFF
    return ""


def _move(db, uid, state, now, actor):
    # All callers hold the same write transaction as the original operation.
    db.execute("""UPDATE memories SET standing=?, revision=revision+1,
                  prior_expiry=CASE WHEN ?='active' THEN NULL
                                    WHEN standing='active' THEN expires_ms ELSE prior_expiry END,
                  expires_ms=CASE WHEN ?='active' THEN prior_expiry ELSE 0 END
                  WHERE uid=? AND standing<>?""", (state, state, state, uid, state))
    if db.execute("SELECT changes()").fetchone()[0]:
        db.execute("""INSERT INTO memory_events(uid,space,project,action,revision,actor,occurred_ms)
                      SELECT uid,space,project,'update',revision,?,? FROM memories WHERE uid=?""",
                   (actor, now, uid))


def reconcile(db, space, project, key, now, newest=None):
    if not key:
        return
    scope = (space, project, key)
    if key == HANDOFF:
        # A newer handoff supersedes the earlier one even if the new one has
        # expired. Never pick an older handoff just because it has more TTL.
        if newest is None:
            row = db.execute("""SELECT uid FROM memories WHERE space=? AND project=? AND topic=?
                                AND standing='active' ORDER BY updated_ms DESC,row_id DESC LIMIT 1""",
                             scope).fetchone()
            if not row:
                return
            newest = row[0]
        rows = db.execute("""SELECT uid FROM memories WHERE space=? AND project=? AND topic=?
                             AND standing='active' AND uid<>?""", (*scope, newest)).fetchall()
        for row in rows:
            _move(db, row[0], "superseded", now, "handoff-replaced")
        return
    if newest is None:
        # Legacy titles were case-sensitive. Identical texts are duplicates,
        # not competing choices. Keep the latest version and its own deadline.
        duplicates = db.execute("""SELECT uid FROM (
            SELECT uid, row_number() OVER (PARTITION BY body ORDER BY updated_ms DESC,row_id DESC) AS position
            FROM memories WHERE space=? AND project=? AND topic=? AND standing='active'
            AND (expires_ms IS NULL OR expires_ms>?)) WHERE position>1""", (*scope, now)).fetchall()
        for row in duplicates:
            _move(db, row[0], "superseded", now, "validity-duplicate")
    rows = db.execute("""SELECT uid,standing FROM memories WHERE space=? AND project=? AND topic=?
                         AND ((standing='active' AND (expires_ms IS NULL OR expires_ms>?))
                           OR (standing='conflict' AND (prior_expiry IS NULL OR prior_expiry>?)))""",
                      (*scope, now, now)).fetchall()
    if len(rows) > 1:
        for uid, state in rows:
            if state == "active":
                _move(db, uid, "conflict", now, "validity-conflict")


def prepare(db, now):
    """Additive v2 extension, including rows saved by an earlier release."""
    columns = {r[1] for r in db.execute("PRAGMA table_info(memories)")}
    for name, spec in (("topic", "TEXT"), ("standing", "TEXT NOT NULL DEFAULT 'active'"),
                       ("prior_expiry", "INTEGER")):
        if name not in columns:
            db.execute(f"ALTER TABLE memories ADD COLUMN {name} {spec}")
    db.execute("CREATE INDEX IF NOT EXISTS idx_validity ON memories(topic,space,project,standing)")
    while True:
        batch = db.execute("""SELECT uid,space,project,kind,title,tags_json FROM memories
                              WHERE topic IS NULL AND kind IN ('decision','preference','summary')
                              ORDER BY row_id LIMIT 128""").fetchall()
        if not batch:
            break
        groups = set()
        for uid, space, project, kind, title, tags in batch:
            key = topic(kind, title, json.loads(tags))
            db.execute("UPDATE memories SET topic=? WHERE uid=?", (key, uid))
            groups.add((space, project, key))
        for scope in groups:
            reconcile(db, *scope, now)


def _stamp(db, space, project, key, now):
    digest = hashlib.sha256()
    for row in db.execute("""SELECT uid,revision FROM memories WHERE space=? AND project=?
                             AND topic=? AND standing='conflict'
                             AND (prior_expiry IS NULL OR prior_expiry>?) ORDER BY uid""",
                          (space, project, key, now)):
        digest.update(json.dumps(tuple(row)).encode())
    return digest.hexdigest()


def _state(row, now):
    expiry = row["expires_ms"] if row["standing"] == "active" else row["prior_expiry"]
    return "expired" if expiry is not None and expiry <= now else row["standing"]


def _page(db, now, offset=0):
    if type(offset) is not int or not 0 <= offset < 2**60:
        raise ValueError("Invalid history page")
    rows = db.execute("""SELECT uid AS id,space,project,kind,title,updated_ms,revision,
                         expires_ms,prior_expiry,standing FROM memories
                         WHERE standing<>'active' OR expires_ms<=?
                         ORDER BY (standing='conflict' AND (prior_expiry IS NULL OR prior_expiry>?)) DESC,
                                  space,project,topic,updated_ms DESC,row_id DESC LIMIT 31 OFFSET ?""",
                      (now, now, offset)).fetchall()
    return dict(rows=[dict(r, status=_state(r, now)) for r in rows[:30]], more=len(rows)>30)


def manage(path, command, **args):
    """Authenticated owner only. Never exposed as an MCP operation."""
    from .store import MemoryStore, MemoryConflictError, _now_ms, _text
    if not path.exists():
        if command == "list":
            return {"rows": [], "more": False}
        raise ValueError("Missing database")
    with MemoryStore(path, actor="panel-validity") as store, store._transaction():
        db, now = store._db, _now_ms()
        if command == "list":
            return _page(db, now, **args)
        keys = {"space", "project", "uid", "revision"}
        if command == "resolve":
            keys.add("stamp")
        if set(args) != keys or type(args["revision"]) is not int:
            raise ValueError("Unexpected history fields")
        uid = _text(args["uid"], "id", 100)
        space, project = args["space"], args["project"]
        row = db.execute("""SELECT * FROM memories WHERE uid=? AND space=? AND project=? AND revision=?""",
                         (uid, space, project, args["revision"])).fetchone()
        if not row:
            raise MemoryConflictError("El recuerdo ha cambiado")
        state = _state(row, now)
        if command == "archive" and state == "active":
            _move(db, uid, "superseded", now, "panel-archive")
            return True
        if state == "active":
            raise MemoryConflictError("Revisa el estado")
        if command == "delete":
            db.execute("DELETE FROM memories WHERE uid=?", (uid,))
            db.execute("""INSERT INTO memory_events(uid,space,project,action,revision,actor,occurred_ms)
                          VALUES(?,?,?,'delete',?,'panel-validity',?)""",
                       (uid, space, project, row["revision"], now))
            return True
        key = row["topic"]
        if command == "detail":
            info = dict(status=state, body=row["body"], source=row["source"])
            if state == "conflict":
                where = """FROM memories WHERE space=? AND project=? AND topic=? AND standing='conflict'
                           AND uid<>? AND (prior_expiry IS NULL OR prior_expiry>?)"""
                params = (space, project, key, uid, now)
                info["others"] = db.execute("SELECT COUNT(*) " + where, params).fetchone()[0]
                info["alternatives"] = [s[0] for s in db.execute(
                    "SELECT substr(body,1,240) " + where + " ORDER BY updated_ms DESC,row_id DESC LIMIT 4", params)]
                info["stamp"] = _stamp(db, space, project, key, now)
            return info
        if (command != "resolve" or state != "conflict" or not key or key == HANDOFF
                or args["stamp"] != _stamp(db, space, project, key, now)):
            raise MemoryConflictError("Las alternativas han cambiado")
        others = db.execute("""SELECT uid FROM memories WHERE space=? AND project=? AND topic=?
                               AND standing='conflict' AND uid<>?""", (space, project, key, uid)).fetchall()
        for other in others:
            _move(db, other[0], "superseded", now, "panel-choice")
        _move(db, uid, "active", now, "panel-choice")
        return True
