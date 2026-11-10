# SQLite persistence and OpenCode MCP pilots

The experimental persistence pilot exercises `src/synapsys_memory/broker.py` against
`~/.local/state/synapsys-memory/memory.sqlite3`. If an existing DB is private,
it is reused without replacing it. No user project is granted: only the
synthetic `symem-validation/persistence-pilot` scope is written.

The pilot creates a synthetic memory, revokes writer rights, stops the broker,
starts a fresh broker with a new admin secret, recovers the memory as a
different read-only client, checks FTS5 search, verifies another project
cannot read it, and proves the read-only client cannot write. It revokes the
new grants and stops the second broker. Both broker instances run in the
same Python process. The synthetic marker stays in SQLite for future
explicitly authorized validation.

The SQLite pilot runs offline with ephemeral tokens and synthetic data. It
writes a credential-free summary in
`~/.local/state/synapsys-memory/validaciones/`.
The test refuses symlinked/unsafe files, open directories, and a broker socket
in the default location. It does not chmod or replace existing databases.

## Directory permissions

The SQLite parent must have a canonical path, belong to the invoking UID, and
have mode `0700`. An existing SQLite file must be a regular file with a
single hard link, belong to that UID, and have mode `0600`. Both the pilot
and the broker reject mode `0775` on the SQLite parent.

Inspect existing paths with `namei -l` and `stat`. If the default SQLite
parent has a canonical path and the invoking UID owns it, tighten an overly
broad mode with `chmod 700 -- "$HOME/.local/state/synapsys-memory"`.

When saving evidence, apply the same directory checks to any existing
`validaciones/` before running. The pilot checks it after the write, so
inspect the synthetic scope for an existing record before retrying a failure
at that step.

## Run on the target computer

Run the pilot once per validation.

```bash
cd "$HOME/Documentos/SynapSyS-MemorY"
PYTHONPATH=src .venv/bin/python scripts/verify_persistent_memory.py
```

A local-only temporary test is available with `--db /path/to/private/test.sqlite3`.
Do not pass a DB path inside Git checkout. Source code and unit tests belong on
GitHub; the SQLite database and its markers belong only to the user's machine.

## Validation on Kubuntu

After the directory permission correction, the pilot saved and recovered one
synthetic record. A fresh OS process running `synapsys-memory-broker serve`
then reopened the same SQLite file. A trusted MCP SDK client called
`memory_get` and `memory_recall` over stdio with a read-only grant. Both calls
returned the record in the pilot scope and returned no match in the other
project. After grant revocation and a clean SIGTERM shutdown, SQLite passed
`integrity_check` and the file matched its bytes before the MCP check.

### Supervised broker restart (PASS)

A transient `systemd --user` unit restarted the broker once after `SIGKILL`.
The new PID was ready in 0.798 seconds. The broker recovered the committed
synthetic record from the WAL by ID and through FTS5. SQLite passed
`integrity_check`.

Both stale socket files were present after the crash and refused connections.
With `RuntimeDirectoryPreserve=no`, systemd removed the runtime directory and
the broker bound new sockets. Both old tokens were rejected before and after
reissuing grants for the same sessions. The unit and disposable database were
removed after the test.
[systemd runtime directory cleanup](https://www.freedesktop.org/software/systemd/man/latest/systemd.exec.html#RuntimeDirectoryPreserve=)

### OpenCode `memory_get` in Bubblewrap (PASS)

OpenCode 2.2.5's `Mcp.Service.callTool` issued one `memory_get` over MCP stdio.
The response matched the synthetic record's ID, content, scope, and revision.
The broker observed one read with a read-only grant. The test used a private
copy of the pilot database and verified that the original file stayed
byte-for-byte identical.
Bubblewrap isolated the network and kept SQLite and the admin socket on the
host. The test revoked the grant and closed the sandbox.
[OpenCode 2.2.5 MCP tool dispatch](https://github.com/anomalyco/opencode/blob/9bbb8ce18c80f099e0e448775f59d965ead40a21/packages/core/src/mcp/index.ts#L819)

### Reproduce the OpenCode read

From the checkout root, use the repository's `.venv` with the MCP extra,
Bubblewrap on Linux, and the native OpenCode 2.2.5 executable with bundled Bun
1.4.4.

```bash
PYTHONPATH=src .venv/bin/python -B scripts/verify_opencode_memory_get.py
```

Use `--opencode /path/to/opencode` for an executable outside
`~/.opencode/bin/opencode`. Preparation fetches the pinned OpenCode source
from GitHub and its locked dependencies from the package registry into a
temporary directory with install scripts disabled. The call runs in a
separate network namespace using Bun from the installed binary, without an
agent session or model.

The script seeds a fresh disposable SQLite database and grants only read
access to the sandbox. A successful run emits a JSON summary with
`"result": "PASS"` and `"tool": "memory_get"` after verifying the returned
record, one broker read, revocation, and cleanup. It exits nonzero if the
verification fails.

## Remaining v1 acceptance

**V1 stable is BLOCKED.**

- Validate the supported broker service with its deployment paths, credential
  provisioning, and operator procedures for startup, shutdown, and recovery.
- Exercise explicit owner approval and denial when switching projects with
  the deployed controller, including revocation and sandbox shutdown.
- Verify the deployment's OS identities and permissions for the data socket,
  admin socket, SQLite, and project files.
- Approve a restricted model-runtime bridge that preserves sandbox isolation,
  then verify an actual tool call from a normal OpenCode session using that
  runtime. This session-level acceptance remains untested.
