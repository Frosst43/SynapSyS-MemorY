"""Bounded connector reports, local to the authenticated grant, never persisted."""
FEATURE = "desktop-diagnostics-v1"
TOOLS = frozenset({
    "memory_context", "memory_get", "memory_recall", "memory_recent", "memory_propose",
    "memory_linked_recall", "memory_project_note", "memory_resume", "memory_remember",
    "memory_autosave", "memory_handoff",
})
OUTCOMES = ("ok", "empty", "review", "cancelled", "expired", "error")


def supported(session, grant):
    return (session.startswith(("desktop-", "review-")) and "read" in grant["rights"]
            and grant["client"] in ("harness", "hermes", "opencode", "opencode-flat"))


def outcome(tool, result):
    if isinstance(result, dict):
        if result.get("state") in ("cancelled", "expired"):
            return result["state"]
        if result.get("current") is False or result.get("status") == "invalid":
            return "review"
        if result.get("status") == "empty" or (tool == "memory_context" and not result.get("items")):
            return "empty"
    if result is None or result == []:
        return "empty"
    return "ok"


def report(store, tool, status):
    if tool not in TOOLS:
        return
    try:
        store._op("desktop_event", tool=tool, status=status)
    except (OSError, ValueError, RuntimeError, KeyError):
        # A concurrent revocation or service restart must not replay a write.
        pass
