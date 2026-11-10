# Real persistent SQLite pilot (no AI)

Status: experimental. Not v1 stable, and not an OpenCode tool-call test.

One trusted, offline command exercises `src/synapsys_memory/broker.py` against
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

No LLM, Strata, Ollama, AI client, model, network, sudo, installation, or
real workspace access. Tokens remain only in the test process; the evidence
file in `~/.local/state/synapsys-memory/validaciones/` contains no credentials.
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

## Next integration check

For an OpenCode acceptance test, use the managed sandbox and a read-only
grant for the pilot scope. Require an actual `tools/call` and verify the
returned record ID. Keep the database and admin socket outside the sandbox
and record the outcome and grant revocation without logging credentials.
[OpenCode 2.2.5 MCP tool dispatch](https://github.com/anomalyco/opencode/blob/v2.2.5/packages/core/src/mcp/index.ts)

Test supervised restart on a disposable database with a process crash after
a committed write. Verify SQLite recovery, stale socket handling, and
rejection of credentials from the prior instance. A supported service,
operator approval for project changes, OS identities for deployed clients,
and an approved model-runtime bridge remain stable release requirements.
