"""Read the isolated Hermes session via its native read API before returning its turn."""
from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import sys


NATIVE_SESSION = re.compile(r'(?:[0-9]{8}_[0-9]{6}_[a-f0-9]{6,12}|local-[a-f0-9]{64})')


# This module runs only in the project namespace, with the Hermes interpreter.
def main():
    session = None
    boot = "import sys;sys.path.insert(0,'/opt/hermes-source');from hermes_cli.main import main;sys.exit(main())"
    with subprocess.Popen([sys.executable, '-IB', '-c', boot, *sys.argv[1:]],
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as child:
        try:
            for line in child.stdout:
                if len(line) > 4 * 1024**2:
                    raise ValueError('Evento demasiado grande')
                sys.stdout.buffer.write(line)
                sys.stdout.buffer.flush()
                if line.startswith(b'{'):
                    event = json.loads(line)
                    if isinstance(event, dict) and event.get('type') == 'result':
                        session = event.get('session_id')
        finally:
            if child.poll() is None and not session:
                child.kill()
        if child.wait() or not isinstance(session, str) or not NATIVE_SESSION.fullmatch(session):
            return 1
    sys.path.insert(0, '/opt/hermes-source')
    from persistence_assembly import open_persistence_reader
    from persistence.conversation.messages import ConversationRequest
    with open_persistence_reader(Path('/run/hermes-home')) as reader:
        reader.ready()
        rows = reader.messages.read_conversation(session, ConversationRequest())
    delta = []
    for row in rows:
        message = {key: value for key, value in row.as_openai_message().items()
                   if key in {'role', 'content', 'name', 'tool_calls', 'tool_call_id', 'reasoning_content'}}
        if message.get('role') == 'user':
            delta = [message]
        elif delta:
            delta.append(message)
    if len(delta) < 2 or delta[-1].get('role') != 'assistant':
        return 1
    print(json.dumps({'type': 'transcript', 'session_id': session, 'messages': delta},
                     ensure_ascii=False, allow_nan=False), flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
