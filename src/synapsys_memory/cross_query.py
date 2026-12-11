"""One-shot cross-project search authorization. Broker-internal, no AI.

All queue methods are called under BrokerDaemon._lock. Neither the queue nor
its decisions survive a broker restart. The only persisted configuration is
an owner-supplied policy; it never grants an individual search.

Two request kinds share one queue: ``single`` names one external destination
in the request, while ``multi`` carries no destination — the owner picks the
exact set of projects at approval time and may choose whether each extract
shows its origin label. Both kinds are consumed once, before SQLite opens.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import hashlib
import hmac
import json
import logging
from pathlib import Path
import re
import secrets
import time
from types import MappingProxyType
from typing import Callable, Mapping

from .secureio import read_private, strict_json_loads
from .store import _scope

PROTECTED_ROOTS = frozenset({"SynapSyS", "SynapSyS-MemorY", "SYPcoin", "SynapSyS-Lab"})
_PROTECTED = {name.casefold(): name for name in PROTECTED_ROOTS}
MAX_PENDING = 64  # pending AND approved, globally
MAX_PER_CREDENTIAL = 4
MAX_QUERY_CHARS = 500
MAX_EXTRACTS = 5
MAX_DESTINATIONS = 8
MAX_SUGGESTIONS = 8
MIN_RESPONSE_BYTES = 256
MAX_RESPONSE_BYTES = 8192
MAX_TTL_SECONDS = 300
_MAX_POLICY_ENTRIES = 512
_ID = re.compile(r"[0-9a-f]{32}")
_LOG = logging.getLogger(__name__)


def _audit(event: str, request_id: str) -> None:
    # WARNING ensures the stdlib's default stderr handler records these even
    # when the embedding program has no logging setup. No agent-supplied data,
    # secret, query, digest, body, or result count enters this log.
    _LOG.warning("cross_query event=%s request_id=%s", event, request_id)


def _fields(value: object, expected: set[str]) -> dict:
    if not isinstance(value, dict) or set(value) != expected:
        raise ValueError("Invalid cross-query fields")
    return value


def _bounded_int(value: object, low: int, high: int) -> int:
    if type(value) is not int or not low <= value <= high:
        raise ValueError("Invalid cross-query limit")
    return value


def _root_ok(project: str, root: str) -> bool:
    # The four reserved root identities cannot be renamed/reparented via case
    # variants. Other IDs are explicit registry entries, never inferred paths.
    canonical_root = _PROTECTED.get(root.casefold(), root)
    protected_project = _PROTECTED.get(project.casefold())
    return root == canonical_root and (
        protected_project is None or project == root == protected_project
    )


@dataclass(frozen=True)
class CrossQueryPolicy:
    roots: Mapping[tuple[str, str], str]
    allowed: frozenset[tuple[str, str, str]]
    mode: str = "registered"

    def __post_init__(self) -> None:
        # Embedded brokers and file-backed policies use the same validated snapshot.
        roots = dict(self.roots)
        allowed = frozenset(self.allowed)
        if self.mode not in ("registered", "owner-approved"):
            raise ValueError("Invalid cross-query mode")
        if self.mode == "owner-approved" and (roots or allowed):
            raise ValueError("Owner-approved mode requires no registry or explicit pairs")
        if len(roots) > _MAX_POLICY_ENTRIES or len(allowed) > _MAX_POLICY_ENTRIES:
            raise ValueError("Invalid cross-query policy size")
        for key, root in roots.items():
            if not isinstance(key, tuple) or len(key) != 2:
                raise ValueError("Invalid cross-query project key")
            space, project = key
            _scope(space, "space")
            _scope(project, "project")
            _scope(root, "root")
            if not _root_ok(project, root):
                raise ValueError("Invalid protected root")
        for pair in allowed:
            if not isinstance(pair, tuple) or len(pair) != 3:
                raise ValueError("Invalid cross-query pair")
            space, recipient, source = pair
            if (recipient == source or (space, recipient) not in roots or
                    (space, source) not in roots or roots[space, recipient] != roots[space, source]):
                raise ValueError("Cross-query pair must be explicit, distinct and within one root")
        object.__setattr__(self, "roots", MappingProxyType(roots))
        object.__setattr__(self, "allowed", allowed)

    @classmethod
    def from_dict(cls, data: object) -> "CrossQueryPolicy":
        data = _fields(data, {"version", "projects", "allow"})
        if type(data["version"]) is not int or data["version"] != 1:
            raise ValueError("Unsupported cross-query policy version")
        projects, pairs = data["projects"], data["allow"]
        if (not isinstance(projects, list) or not isinstance(pairs, list)
                or len(projects) > _MAX_POLICY_ENTRIES or len(pairs) > _MAX_POLICY_ENTRIES):
            raise ValueError("Invalid cross-query policy size")
        roots = {}
        for item in projects:
            item = _fields(item, {"space", "project", "root"})
            space = _scope(item["space"], "space")
            project = _scope(item["project"], "project")
            root = _scope(item["root"], "root")
            if (space, project) in roots:
                raise ValueError("Duplicate cross-query project")
            roots[space, project] = root
        allowed = set()
        for item in pairs:
            item = _fields(item, {"space", "from", "to"})
            space = _scope(item["space"], "space")
            origin = _scope(item["from"], "from")
            target = _scope(item["to"], "to")
            pair = (space, origin, target)
            if pair in allowed:
                raise ValueError("Duplicate cross-query pair")
            allowed.add(pair)
        return cls(roots, frozenset(allowed))

    @classmethod
    def from_file(cls, path: str | Path) -> "CrossQueryPolicy":
        # No symlinks, no group/other access, bounded size, no duplicate JSON keys.
        return cls.from_dict(strict_json_loads(read_private(path, limit=128 * 1024)))

    @classmethod
    def disabled(cls) -> "CrossQueryPolicy":
        return cls.from_dict({"version": 1, "projects": [], "allow": []})

    @classmethod
    def owner_approved(cls) -> "CrossQueryPolicy":
        """Accept requests for any other project; collection still needs an exact owner approval."""
        return cls({}, frozenset(), mode="owner-approved")

    def allows(self, space: str, recipient: str, source: str) -> bool:
        if self.mode == "owner-approved":
            # Only request eligibility. The authenticated recipient supplies
            # neither its own scope nor a second space for the source.
            return recipient != source
        return (space, recipient, source) in self.allowed


def extracts_text(result: dict) -> str:
    """The MCP tool returns this single text value, not duplicate structured data."""
    return json.dumps(result, ensure_ascii=True, separators=(",", ":"))


def response_size(extracts: list) -> int:
    """Conservative upper bound for complete broker JSON and MCP tool result.

    Includes ASCII escapes, MCP TextContent's second layer of JSON escaping,
    normal SDK serialization whitespace and a fixed margin. The surrounding
    JSON-RPC transport/request ID is outside the tool result's budget.
    """
    result = {"extracts": extracts}
    broker = json.dumps({"ok": True, "result": result}, ensure_ascii=True) + "\n"
    mcp = json.dumps({"content": [{"type": "text", "text": extracts_text(result)}],
                      "isError": False}, ensure_ascii=True)
    return max(len(broker.encode("ascii")), len(mcp.encode("ascii")) + 128)


def bounded_extracts(bodies: list[str], *, limit: int, max_bytes: int) -> dict:
    """Only body excerpts: no IDs, titles, tags, scores, counts or scope metadata."""
    result: list[str] = []
    for body in bodies[:limit]:
        # At most 2000 code points per body, as in ordinary recall.
        body = body[:2000]
        lo, hi = 0, len(body)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if response_size(result + [body[:mid]]) <= max_bytes:
                lo = mid
            else:
                hi = mid - 1
        if not lo:
            break
        result.append(body[:lo])
        if lo < len(body):
            break
    return {"extracts": result}


def _label_entry(destination: str, body: str, show_labels: bool):
    return {"project": destination, "text": body} if show_labels else body


def bounded_extracts_multi(bodies_by_destination: dict, *, limit: int, max_bytes: int,
                           show_origin_labels: bool) -> dict:
    """Round-robin merge of per-destination results under one single budget.

    Destinations are processed in alphabetical order and, inside each one, in
    the engine's deterministic order. Ties resolve reproducibly: the same
    approved set always yields the same result. Only body excerpts (optionally
    labeled with their project) cross the boundary; no IDs, titles, tags,
    scores, counts or scope metadata are included.
    """
    destinations = sorted(bodies_by_destination)
    merged: list[tuple[str, str]] = []
    rank = 0
    while len(merged) < limit:
        progressed = False
        for destination in destinations:
            bodies = bodies_by_destination[destination]
            if rank < len(bodies):
                merged.append((destination, bodies[rank]))
                progressed = True
                if len(merged) >= limit:
                    break
        if not progressed:
            break
        rank += 1
    result: list = []
    for destination, body in merged:
        # At most 2000 code points per body, as in ordinary recall.
        body = body[:2000]
        lo, hi = 0, len(body)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            probe = result + [_label_entry(destination, body[:mid], show_origin_labels)]
            if response_size(probe) <= max_bytes:
                lo = mid
            else:
                hi = mid - 1
        if not lo:
            break
        result.append(_label_entry(destination, body[:lo], show_origin_labels))
        if lo < len(body):
            break
    return {"extracts": result}


@dataclass(frozen=True)
class SearchRequest:
    request_id: str
    session: str
    token_hash: bytes
    client: str
    peer_uid: int
    space: str
    recipient: str
    source: str | None  # None for multi-destination requests
    kind: str  # "single" | "multi"
    suggestions: tuple[str, ...] | None  # multi only; agent hints, never validated for existence
    destinations: tuple[str, ...] | None  # multi; exact set fixed by the owner at approval
    show_origin_labels: bool  # multi; owner choice at approval
    policy_mode: str
    root: str | None
    query: str
    limit: int
    max_bytes: int
    expires_at: float
    deadline: float

    def expired(self) -> bool:
        return time.monotonic() >= self.deadline or time.time() >= self.expires_at

    def view(self, state: str) -> dict:
        view = {"request_id": self.request_id, "state": state, "kind": self.kind,
                "session": self.session, "client": self.client, "peer_uid": self.peer_uid,
                "space": self.space, "recipient_project": self.recipient,
                "policy_mode": self.policy_mode, "root": self.root, "query": self.query,
                "limit": self.limit, "max_bytes": self.max_bytes,
                "expires_at": self.expires_at}
        if self.kind == "single":
            view["source_project"] = self.source
        else:
            view["suggestions"] = list(self.suggestions or [])
            view["destinations"] = list(self.destinations) if self.destinations else None
            view["show_origin_labels"] = self.show_origin_labels
        return view

    def digest(self) -> str:
        # Bind the administrative decision to exactly what was reviewed. This
        # digest is only returned on the admin socket and is never logged.
        return hashlib.sha256(json.dumps(self.view("pending"), sort_keys=True,
                                         ensure_ascii=True).encode("ascii")).hexdigest()


class CrossQueryQueue:
    """Broker-lock-protected RAM queue. No terminal-state tombstones or replay cache."""

    def __init__(self, policy: CrossQueryPolicy | None):
        self.policy = policy if policy is not None else CrossQueryPolicy.disabled()
        self._active: dict[str, tuple[SearchRequest, str]] = {}

    def _remove(self, request_id: str, event: str) -> SearchRequest:
        item, _ = self._active.pop(request_id)
        _audit(event, request_id)
        return item

    def clear(self) -> None:
        for request_id in list(self._active):
            self._remove(request_id, "invalidated")

    def invalidate(self, session: str) -> None:
        for request_id, (item, _) in list(self._active.items()):
            if item.session == session:
                self._remove(request_id, "invalidated")

    @staticmethod
    def _same_credential(item: SearchRequest, grant: dict | None) -> bool:
        return (grant is not None and hmac.compare_digest(item.token_hash, grant["token_hash"])
                and item.space == grant["space"] and item.recipient == grant["project"]
                and item.peer_uid == grant["peer_uid"] and item.client == grant["client"]
                and "read" in grant["rights"]
                and time.monotonic() < grant["deadline"] and time.time() < grant["expires_at"])

    def prune(self, sessions: dict[str, dict]) -> None:
        for request_id, (item, _) in list(self._active.items()):
            if item.expired():
                self._remove(request_id, "expired")
            elif (not self._same_credential(item, sessions.get(item.session))
                  or not self._policy_ok(item)):
                self._remove(request_id, "invalidated")

    def _policy_ok(self, item: SearchRequest) -> bool:
        if item.kind == "single":
            return self.policy.allows(item.space, item.recipient, item.source)
        return all(self.policy.allows(item.space, item.recipient, destination)
                   for destination in (item.destinations or ()))

    def create(self, session: str, grant: dict, *, source_project: str, query: str,
               limit: int = 3, max_bytes: int = 4096, ttl_seconds: int = 120) -> dict:
        source = _scope(source_project, "source_project")
        self._validate_request_text(query, limit, max_bytes, ttl_seconds)
        space, recipient = grant["space"], grant["project"]
        if not self.policy.allows(space, recipient, source):
            raise PermissionError("Cross-query not permitted")
        item = self._new_request(session, grant, space, recipient, source, "single",
                                 None, query, limit, max_bytes, ttl_seconds)
        self._active[item.request_id] = (item, "pending")
        _audit("requested", item.request_id)
        # No store is opened, no DB lookup and no evidence about A's data.
        return {"request_id": item.request_id, "state": "pending",
                "expires_at": item.expires_at}

    def create_multi(self, session: str, grant: dict, *, query: str, limit: int = 3,
                     max_bytes: int = 4096, ttl_seconds: int = 120,
                     suggestions: list[str] | None = None) -> dict:
        """Request without a named destination; the owner picks the set at approval.

        Suggestions are formatting-validated hints for the owner screen. Their
        existence is never checked: acceptance must not reveal what exists.
        """
        self._validate_request_text(query, limit, max_bytes, ttl_seconds)
        space, recipient = grant["space"], grant["project"]
        cleaned: list[str] = []
        if suggestions is not None:
            if not isinstance(suggestions, list) or len(suggestions) > MAX_SUGGESTIONS:
                raise ValueError("Invalid suggestions")
            for item in suggestions:
                name = _scope(item, "suggestion")
                if name not in cleaned:
                    cleaned.append(name)
        if self.policy.mode == "registered":
            # Destinations are checked one by one at approval; the request is
            # only meaningful when the policy allows at least one source here.
            if not any(s == space and r == recipient for (s, r, _src) in self.policy.allowed):
                raise PermissionError("Cross-query not permitted")
        item = self._new_request(session, grant, space, recipient, None, "multi",
                                 tuple(cleaned), query, limit, max_bytes, ttl_seconds)
        self._active[item.request_id] = (item, "pending")
        _audit("requested", item.request_id)
        return {"request_id": item.request_id, "state": "pending",
                "expires_at": item.expires_at}

    def _validate_request_text(self, query: str, limit: int, max_bytes: int,
                               ttl_seconds: int) -> None:
        if (not isinstance(query, str) or not query.strip() or len(query) > MAX_QUERY_CHARS):
            raise ValueError("Invalid cross-query text")
        # Reject malformed Unicode before it can reach SQLite or response serialization.
        query.encode("utf-8", errors="strict")
        _bounded_int(limit, 1, MAX_EXTRACTS)
        _bounded_int(max_bytes, MIN_RESPONSE_BYTES, MAX_RESPONSE_BYTES)
        _bounded_int(ttl_seconds, 5, MAX_TTL_SECONDS)

    def _new_request(self, session: str, grant: dict, space: str, recipient: str,
                     source: str | None, kind: str, suggestions: tuple[str, ...] | None,
                     query: str, limit: int, max_bytes: int, ttl_seconds: int) -> SearchRequest:
        if (len(self._active) >= MAX_PENDING or
                sum(item.token_hash == grant["token_hash"]
                    for item, _ in self._active.values()) >= MAX_PER_CREDENTIAL):
            raise ValueError("Cross-query queue full")
        request_id = secrets.token_hex(16)
        while request_id in self._active:
            request_id = secrets.token_hex(16)
        item = SearchRequest(
            request_id, session, grant["token_hash"], grant["client"], grant["peer_uid"],
            space, recipient, source, kind, suggestions, None, False,
            self.policy.mode, self.policy.roots.get((space, recipient)),
            query, limit, max_bytes,
            min(time.time() + ttl_seconds, grant["expires_at"]),
            min(time.monotonic() + ttl_seconds, grant["deadline"]),
        )
        if item.expired():
            raise PermissionError("Cross-query not permitted")
        return item

    def _get(self, request_id: str) -> tuple[SearchRequest, str]:
        if not isinstance(request_id, str) or not _ID.fullmatch(request_id):
            raise PermissionError("Cross-query not available")
        value = self._active.get(request_id)
        if value is None:
            raise PermissionError("Cross-query not available")
        if value[0].expired():
            self._remove(request_id, "expired")
            raise PermissionError("Cross-query not available")
        return value

    def admin(self, action: str, args: dict) -> dict | list[dict]:
        if action == "cross_query_list":
            _fields(args, set())
            return [item.view(state) for item, state in self._active.values() if not item.expired()]
        if action not in ("cross_query_show", "cross_query_approve",
                          "cross_query_deny", "cross_query_cancel"):
            raise PermissionError("Cross-query not available")
        request_id = args.get("request_id")
        item, state = self._get(request_id)
        # El conjunto de campos depende del tipo de petición: una de un solo
        # destino no admite destinos elegidos por el propietario.
        if action == "cross_query_approve" and item.kind == "multi":
            _fields(args, {"request_id", "review_digest", "destinations",
                           "show_origin_labels"})
        elif action == "cross_query_approve":
            _fields(args, {"request_id", "review_digest"})
        else:
            _fields(args, {"request_id"})
        if action == "cross_query_show":
            return {**item.view(state), "review_digest": item.digest()}
        if action == "cross_query_approve":
            digest = args["review_digest"]
            if (state != "pending" or not isinstance(digest, str)
                    or not re.fullmatch(r"[0-9a-f]{64}", digest)
                    or not hmac.compare_digest(digest, item.digest())
                    or not self._policy_ok(item)):
                raise PermissionError("Cross-query not available")
            if item.kind == "multi":
                # La aprobación fija el conjunto exacto de destinos y la
                # etiqueta de origen que se compartirá, decisión del propietario.
                item = replace(
                    item,
                    destinations=self._validated_destinations(item, args["destinations"]),
                    show_origin_labels=self._validated_labels(args["show_origin_labels"]))
            self._active[request_id] = (item, "approved")
            _audit("approved", request_id)
            return {"request_id": request_id, "state": "approved"}
        if action == "cross_query_deny" and state == "pending":
            self._remove(request_id, "denied")
            return {"request_id": request_id, "state": "denied"}
        if action == "cross_query_cancel":
            self._remove(request_id, "cancelled")
            return {"request_id": request_id, "state": "cancelled"}
        raise PermissionError("Cross-query not available")

    def _validated_destinations(self, item: SearchRequest, destinations) -> tuple[str, ...]:
        if (not isinstance(destinations, list) or not destinations
                or len(destinations) > MAX_DESTINATIONS):
            raise ValueError("Invalid destinations")
        cleaned: list[str] = []
        for name in destinations:
            scope = _scope(name, "destination")
            if scope == item.recipient or scope in cleaned:
                raise ValueError("Invalid destination")
            if not self.policy.allows(item.space, item.recipient, scope):
                raise PermissionError("Cross-query not permitted")
            cleaned.append(scope)
        return tuple(cleaned)

    @staticmethod
    def _validated_labels(value) -> bool:
        if type(value) is not bool:
            raise ValueError("Invalid label choice")
        return value

    def collect(self, session: str, grant: dict, request_id: str,
                search: Callable[..., list[str]]) -> dict:
        # Same error for pending, denied, expired, used, foreign or unknown IDs.
        item, state = self._get(request_id)
        if (state != "approved" or session != item.session
                or not self._same_credential(item, grant)
                or not self._policy_ok(item)):
            raise PermissionError("Cross-query not available")
        # Linearization point: delete BEFORE SQLite, before serialization and
        # before any network/socket send. No automatic replay even on failure.
        self._remove(request_id, "consumed")
        if item.kind == "single":
            bodies = search(space=item.space, project=item.source,
                            query=item.query, limit=item.limit)
            result = bounded_extracts(bodies, limit=item.limit, max_bytes=item.max_bytes)
        else:
            # Un único presupuesto para el conjunto; el orden por destino es
            # alfabético y la mezcla por rondas es reproducible. Una fuente
            # retirada o sin filas no aporta nada ni deja indicio.
            by_destination = {
                destination: search(space=item.space, project=destination,
                                    query=item.query, limit=item.limit)
                for destination in sorted(item.destinations or ())
            }
            result = bounded_extracts_multi(
                by_destination, limit=item.limit, max_bytes=item.max_bytes,
                show_origin_labels=item.show_origin_labels)
        if item.expired() or not self._same_credential(item, grant):
            raise PermissionError("Cross-query not available")
        _audit("result_prepared", request_id)
        return result
