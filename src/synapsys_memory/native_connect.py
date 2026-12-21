"""Synchronous binary stdio works with inherited pipes on all three platforms."""
import argparse
from pathlib import Path
import sys

from PySide6.QtCore import QCoreApplication

from . import __version__, handoff
from .native_wire import LIMIT, encode, exchange
from .secureio import strict_json_loads
from .tool_contract import VERSIONS


def serve(path, source, output):
    stage = 0
    while raw := source.readline(LIMIT + 1):
        if len(raw) > LIMIT or not raw.endswith(b"\n"):
            return 1
        uid = None
        try:
            request = strict_json_loads(raw.decode("utf-8"))
            if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
                raise ValueError
            method = request["method"]
            params = request.get("params", {})
            if not isinstance(method, str) or not isinstance(params, dict):
                raise ValueError
            if "id" not in request:
                if method == "notifications/initialized" and stage == 1:
                    stage = 2
                continue
            if type(request["id"]) not in (str, int):
                raise ValueError
            uid = request["id"]
            if isinstance(uid, str) and not uid.isprintable():
                uid = None
                raise ValueError
            if method == "initialize" and stage == 0 and isinstance(params.get("protocolVersion"), str):
                version = params["protocolVersion"]
                result = dict(protocolVersion=version if version in VERSIONS else VERSIONS[-1],
                              capabilities={"tools": {}}, serverInfo=dict(name="SynapSyS-MemorY", version=__version__),
                              instructions="Cuaderno general compartido. Evita datos privados. " + handoff.SAFETY + " " + handoff.RESUME)
                stage = 1
            elif method == "ping":
                result = {}
            elif stage == 2 and method in ("tools/list", "tools/call"):
                result = exchange(path, {"method": method, "params": params})
            else:
                raise LookupError
            reply = {"result": result}
        except LookupError:
            reply = {"error": {"code": -32601, "message": "Method unavailable"}}
        except (ValueError, TypeError, RecursionError):
            reply = {"error": {"code": -32600, "message": "Invalid request"}}
        except Exception:
            reply = {"error": {"code": -32000, "message": "Connection unavailable"}}
        output.write(encode(dict(jsonrpc="2.0", id=uid, **reply)) + b"\n")
        output.flush()
    return 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--link", type=Path, required=True)
    args = parser.parse_args()
    app = QCoreApplication.instance() or QCoreApplication([])
    return serve(args.link, sys.stdin.buffer, sys.stdout.buffer)


if __name__ == "__main__":
    sys.exit(main())
