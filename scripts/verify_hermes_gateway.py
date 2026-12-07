#!/usr/bin/env python3
"""Exercise the native Desktop/TUI session RPCs on a disposable, patched Hermes gateway."""
import argparse
import asyncio
from contextlib import contextmanager
import json
import os
from pathlib import Path
import secrets
import signal
import socket
import subprocess
import sys
import tempfile
import time

from websockets.asyncio.client import connect

from synapsys_memory.broker import BrokerDaemon, admin_request
from synapsys_memory.cross_query import CrossQueryPolicy
from synapsys_memory.hermes_adapter import HERMES_REVISION, inspect_installation
from synapsys_memory.opencode_runtime import private_write
from verify_hermes_chats import Case, Step, model, require


def control(home, verb, **params):
    pointer = home / "gateway.sock.path"
    target = pointer.read_text().strip() if pointer.is_file() else str(home / "gateway.sock")
    with socket.socket(socket.AF_UNIX) as peer:
        peer.settimeout(3)
        peer.connect(target)
        peer.sendall(json.dumps(dict(protocol=1, id=1, verb=verb, params=params)).encode() + b"\n")
        with peer.makefile("rb") as stream:
            reply = json.loads(stream.readline(65536))
    require(reply.get("ok"), f"Synthetic gateway rejected {verb}")
    return reply["result"]


@contextmanager
def gateway(root, home, settings, env):
    with (home / "gateway.log").open("wb") as log:
        command = [sys.executable, "-B", "-m", "synapsys_memory.hermes_adapter",
                   "serve", "--hermes", str(root), "--settings", str(settings)]
        proc = subprocess.Popen(command, cwd=root, env=env,
                                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                start_new_session=True)
        try:
            until = time.monotonic() + 100
            while proc.poll() is None and time.monotonic() < until:
                try:
                    descriptor = control(home, "identify")
                except (FileNotFoundError, ConnectionError):
                    descriptor = {}
                if descriptor.get("state") == "ready":
                    yield descriptor
                    return
                time.sleep(.15)
            raise RuntimeError("The synthetic gateway did not become ready")
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGTERM)
                try:
                    proc.wait(10)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait(5)


def socket_for(home, descriptor):
    ticket = control(home, "session-ticket", profile_id=str(home),
                     instance_id=descriptor["instance_id"], purpose="interactive")["ticket"]
    return connect(descriptor["api_origin"].replace("http:", "ws:") + "/api/ws",
                   subprotocols=["hermes-gateway-v1", "hermes-gateway-ticket." + ticket])


async def rpc(ws, method, **params):
    await ws.send(json.dumps(dict(jsonrpc="2.0", id=method, method=method, params=params)))
    async with asyncio.timeout(60):
        while True:
            result = json.loads(await ws.recv())
            if result.get("id") == method:
                return result


async def exercise(home, descriptor, projects, broker, admin, key, cases):
    def sessions():
        return admin_request(admin, key, "sessions")

    async with socket_for(home, descriptor) as desktop, socket_for(home, descriptor) as web:
        outside = await rpc(web, "session.create", request_id="unassigned", source="tui", cwd=str(home))
        require("error" in outside, "An unregistered workspace was accepted")
        entries = [(desktop, "gui", "Alfa"), (web, "tui", "Beta")]
        async def open_chat(ws, source, project):
            params = dict(request_id="create-" + project, source=source, cwd=projects[project]["workspace"])
            result = await rpc(ws, "session.create", **params)
            require("result" in result, f"{source} creation failed: {result.get('error')}")
            sid = result["result"]["session_id"]
            repeated = await rpc(ws, "session.create", **params)
            require(repeated["result"]["session_id"] == sid, "Retry created another chat")
            return sid
        sids = await asyncio.gather(*(open_chat(*entry) for entry in entries))
        require(sids[0] != sids[1], "Different chats have the same Hermes session")

        async def turn(ws, sid, prompt, *, failed=False):
            submitted = await rpc(ws, "prompt.submit", session_id=sid, input_id=prompt, text=prompt)
            require("result" in submitted, f"Submission failed: {submitted.get('error')}")
            admission = submitted["result"]["admission_id"]
            async with asyncio.timeout(360):
                while True:
                    receipt = await rpc(ws, "prompt.receipt", session_id=sid, admission_id=admission,
                                        include_result=True)
                    current = receipt.get("result") or {}
                    if current.get("status") in {"terminal", "unknown"} or current.get("result"):
                        break
                    await asyncio.sleep(.2)
            result = current.get("result") or {}
            if failed:
                require(result.get("failed"), "A chat ran with an incompatible Memory broker")
                return
            require(result.get("final_response") == "PASS " + prompt and not result.get("failed"),
                    f"{prompt}: turn did not complete successfully ({result.get('error')})")
            resumed = await rpc(ws, "session.resume", session_id=sid)
            messages = resumed.get("result", {}).get("messages", [])
            saved = json.dumps(messages)
            require("PASS " + prompt in saved and cases[prompt].steps[0].contains in saved,
                    f"{prompt}: transcript not confirmed, roles {[m.get('role') for m in messages]}, "
                    f"final={'PASS ' + prompt in saved}, tool={cases[prompt].steps[0].contains in saved}, "
                    f"resume={resumed.get('error')}")
        general = await rpc(desktop, "session.create", request_id="general", source="gui", toolsets=["file"])
        require("result" in general, f"General chat creation failed: {general.get('error')}")
        general_sid = general["result"]["session_id"]
        await turn(desktop, general_sid, "general-read")
        resumed = await rpc(web, "session.resume", session_id=general_sid)
        require("PASS general-read" in json.dumps(resumed.get("result", {}).get("messages", [])),
                "General chat transcript missing on second connection")
        require(not sessions(), "General chat received a project grant")
        await asyncio.gather(*(turn(entry[0], sid, "query-" + entry[2]) for entry, sid in zip(entries, sids)))
        records = sessions()
        require(sorted(r["project"] for r in records) == ["Alfa", "Beta"]
                and len({r["session"] for r in records}) == 2, "Wrong per-chat grants")
        await turn(desktop, sids[0], "again-Alfa")
        require({r["session"] for r in sessions()} == {r["session"] for r in records},
                "Normal second turn replaced a chat grant")
        broker.stop()
        broker.start()
        require(not sessions(), "Old broker grants survived restart")
        await turn(desktop, sids[0], "updated-Alfa")
        require([r["project"] for r in sessions()] == ["Alfa"], "Wrong source after broker update")
        broker.protocol = 2
        await turn(desktop, sids[0], "incompatible", failed=True)


class VersionedTestBroker(BrokerDaemon):
    protocol = 1

    def _admin(self, msg):
        result = super()._admin(msg)
        if msg.get("action") == "capabilities":
            return {**result, "protocol": self.protocol, "future": True}
        return result


def run(base, args):
    root, install = args.hermes.resolve(), args.hermes_install.resolve()
    inspect_installation(root)
    owner, home, user, runtime, chats = (base / x for x in ("owner", "profile", "user", "runtime", "chats"))
    for directory in (owner, home, user, runtime, chats):
        directory.mkdir(mode=0o700)
    projects = {}
    general_marker = secrets.token_hex(18)
    general_file = user / "general.txt"
    private_write(general_file, general_marker)
    cases = {"general-read": Case((Step("read_file", {"path": str(general_file)}, general_marker),))}
    for project in ("Alfa", "Beta"):
        workspace = base / project
        workspace.mkdir(mode=0o700)
        marker = secrets.token_hex(18)
        private_write(workspace / "marker.txt", marker)
        projects[project] = dict(workspace=str(workspace), read_only=False)
        cases["query-" + project] = Case((Step("read_file", {"path": "/workspace/marker.txt"}, marker),))
    for marker, seen in (("again-Alfa", ("query-Alfa",)),
                         ("updated-Alfa", ("query-Alfa", "again-Alfa"))):
        cases[marker] = Case(cases["query-Alfa"].steps, seen=seen, unseen=("query-Beta",))
    policy, settings, db = (owner / x for x in ("projects.json", "settings.json", "db.sqlite3"))
    admin, data, keyfile = (owner / x for x in ("admin.sock", "data.sock", "owner.key"))
    key = secrets.token_urlsafe(48)
    private_write(keyfile, key)
    private_write(policy, json.dumps(dict(schema_version=1, projects=projects)))
    with VersionedTestBroker(db, data, admin, admin_key=key,
                             cross_query_policy=CrossQueryPolicy.owner_approved()) as broker, model(cases) as server:
        config = dict(model="symem-test", model_port=server.server_port, space="test", rights="read,write",
                      context_length=64000, ttl_seconds=900, hermes_commit=HERMES_REVISION)
        config.update({k: str(v) for k, v in dict(policy=policy, admin_socket=admin, data_socket=data,
                      admin_key_file=keyfile, database=db, runtime_dir=chats, hermes_source=args.hermes_source,
                      hermes_install=install, memory_venv=args.memory_venv.resolve()).items()})
        private_write(settings, json.dumps(config))
        url = f"http://127.0.0.1:{server.server_port}/v1"
        private_write(home / "config.yaml", json.dumps({
            "gateway": {"multiplex_profiles": False},
            "model": {"provider": "custom", "default": "symem-test", "base_url": url},
            "auxiliary": {"title_generation": {"enabled": False}}}))
        private_write(home / "models_dev_cache.json", '{"test":{"models":{},"id":"test","env":[]}}')
        import synapsys_memory
        site = str(Path(synapsys_memory.__file__).resolve().parents[1])
        env = dict(PATH=os.defpath, LANG="C.UTF-8", HOME=str(user), HERMES_HOME=str(home),
                   XDG_RUNTIME_DIR=str(runtime), PYTHONPATH=os.pathsep.join([str(root), site]),
                   SYNAPSYS_HERMES_SETTINGS=str(settings), SYNAPSYS_HERMES_MEMORY_SITE=site,
                   OPENAI_API_KEY="fixture", OPENAI_BASE_URL=url)
        with gateway(root, home, settings, env) as descriptor:
            asyncio.run(exercise(home, descriptor, projects, broker, admin, key, cases))
        require(not server.errors, str(server.errors))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hermes", type=Path, required=True, help="Patched disposable Hermes checkout")
    parser.add_argument("--hermes-source", type=Path, required=True, help="Read-only Hermes commit source")
    parser.add_argument("--hermes-install", type=Path, required=True)
    parser.add_argument("--memory-venv", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="hg-", dir="/tmp") as tmp:
        run(Path(tmp), args)
    print("PASS: native Desktop and browser session RPCs, general and isolated project tool turns, resume and broker upgrades.")
