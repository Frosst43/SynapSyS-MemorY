"""Owner-reviewed operations. All methods run under the broker's existing lock."""
from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path
import secrets
import stat
import subprocess
import time

from . import reviewed_file as files
from .secureio import canonical_path, _sqlite_directory
from .store import MemoryStore

FEATURE = "owner-review-v1"
TTL = 45
DATA = {"propose": {"destination", "operation", "text", "filename", "memory_id"},
        "proposal_poll": {"request_id"}, "proposal_cancel": {"request_id"}}
ADMIN = {"review_link", "review_unlink", "review_next", "review_decide"}


def require(condition):
    if not condition:
        raise PermissionError("Operación de proyecto no disponible")


def folder_id(path):
    if path is None:
        return None
    require(path.is_absolute() and canonical_path(path) == path and path != Path("/"))
    _sqlite_directory(path, create=False)
    info = path.stat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid()
            and stat.S_IMODE(info.st_mode) == 0o700 and str(path).isprintable())
    return info.st_dev, info.st_ino


@dataclass(frozen=True)
class Link:
    source: str
    target: str
    origin: dict = field(repr=False)
    destination: dict = field(repr=False)
    folder: Path | None
    identity: tuple | None


@dataclass
class Pending:
    link: Link
    view: dict = field(repr=False)
    detail: object = field(repr=False)
    deadline: float
    decision: bool | None = None


class Reviews:
    def __init__(self, sessions, db):
        self.sessions, self.db = sessions, db
        self.links = {}
        self.pending = {}

    def prune(self):
        for sid, pair in list(self.links.items()):
            if (self.sessions.get(sid) is not pair.origin
                    or self.sessions.get(pair.target) is not pair.destination):
                del self.links[sid]
        for sid, item in list(self.pending.items()):
            if (self.links.get(sid) is not item.link or time.monotonic() >= item.deadline
                    or time.time() >= item.view["expires_at"]):
                del self.pending[sid]

    def admin(self, action, args):
        self.prune()
        if action == "review_link":
            require(set(args) in ({"session", "target_session"},
                                  {"session", "target_session", "folder"}))
            sid, target = args["session"], args["target_session"]
            a, b = self.sessions[sid], self.sessions[target]
            require(sid not in self.links and a["project"] != b["project"]
                    and a["space"] == b["space"] and a["rights"] == b["rights"] == {"read"})
            folder = Path(args["folder"]) if "folder" in args else None
            self.links[sid] = Link(sid, target, a, b, folder, folder_id(folder))
            return {"source": a["project"], "destination": b["project"], "files": folder is not None}
        if action == "review_unlink":
            require(set(args) == {"session"})
            removed = self.links.pop(args["session"], None)
            self.prune()
            return {"removed": removed is not None}
        if action == "review_next":
            require(not args)
            return next((dict(item.view) for item in self.pending.values()
                         if item.decision is None), None)
        require(action == "review_decide" and set(args) == {"request_id", "review_key", "accept"}
                and type(args["accept"]) is bool)
        item = next((p for p in self.pending.values() if p.view["request_id"] == args["request_id"]), None)
        require(item is not None and item.decision is None
                and item.view["review_key"] == args["review_key"])
        # The owner can only decide on the immutable preview, never replace its fields.
        item.decision = args["accept"]
        return {"accepted": item.decision}

    def client(self, sid, action, args):
        self.prune()
        require(sid in self.links)
        if action == "propose":
            require(sid not in self.pending and len(self.pending) < 32)
            item = self._prepare(self.links[sid], **args)
            self.pending[sid] = item
            return {"state": "pending", "request_id": item.view["request_id"]}
        item = self.pending.get(sid)
        require(item is not None and set(args) == {"request_id"}
                and item.view["request_id"] == args["request_id"])
        if action == "proposal_poll" and item.decision is None:
            return {"state": "pending"}
        # Consume before doing any IO. A lost response cannot be retried.
        del self.pending[sid]
        if action == "proposal_cancel" or not item.decision:
            return {"state": "cancelled"}
        return self._apply(item)

    def _prepare(self, link, destination, operation, text="", filename="", memory_id=""):
        a, b = link.origin, link.destination
        require(all(type(s) is str for s in (destination, operation, text, filename, memory_id)))
        require(destination == b["project"] and operation in ("note", "update", "edit", "count_lines"))
        files.validate_text(text)
        if operation != "count_lines":
            require(text.strip() and (operation == "edit" or text.strip() == text))
        else:
            require(not text)
        view = dict(space=a["space"], source=a["project"], destination=destination,
                    client=a["client"], session=link.source, target_session=link.target,
                    operation=operation, text=text, filename=filename, memory_id=memory_id,
                    request_id=secrets.token_hex(20), review_key=secrets.token_hex(24))
        detail = None
        if operation in ("note", "update"):
            require(not filename and bool(memory_id) == (operation == "update"))
            if operation == "update":
                require(memory_id.isascii() and memory_id.isprintable() and len(memory_id) <= 100)
                with self._store(link) as store:
                    record = store.get(memory_id)
                require(record and record["body"] != text)
                files.validate_text(record["body"])
                files.validate_text(record["title"])
                detail = record["revision"]
                view.update(before=record["body"], title=record["title"], revision=detail)
            else:
                view["title"] = "Nota compartida"
        else:
            require(not memory_id and link.folder and folder_id(link.folder) == link.identity)
            detail = files.preparar(link.folder, filename, text)
            require(operation == "count_lines" or detail.antes != text)
            view.update(folder=str(link.folder), before=detail.antes)
        view["expires_at"] = min(time.time()+TTL, a["expires_at"], b["expires_at"])
        return Pending(link, view, detail, min(time.monotonic()+TTL, a["deadline"], b["deadline"]))

    def _store(self, link):
        return MemoryStore(self.db, space=link.origin["space"], project=link.destination["project"],
                           actor="owner-review")

    def _apply(self, item):
        view, link, detail = item.view, item.link, item.detail
        op = view["operation"]
        if op in ("note", "update"):
            with self._store(link) as store:
                if op == "note":
                    result = store.remember(view["text"], title=view["title"], source="owner-review")
                    return {"state": "created" if result["created"] else "unchanged"}
                require(store.update(view["memory_id"], body=view["text"], expected_revision=detail))
                return {"state": "updated"}
        require(folder_id(link.folder) == link.identity)
        if op == "edit":
            files.aplicar(link.folder, detail)
            return {"state": "edited"}
        require(op == "count_lines" and files.preparar(link.folder, detail.ruta, "") == detail)
        # A fixed executable gets only the reviewed bytes, never a pathname or user-supplied argv.
        try:
            result = subprocess.run(["/usr/bin/wc", "-l"], input=detail.antes.encode(), cwd="/",
                                    env={"LC_ALL": "C"}, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, timeout=1, check=True)
        except subprocess.SubprocessError:
            raise RuntimeError("No se pudo contar las líneas") from None
        return {"state": "counted", "lines": int(result.stdout)}
