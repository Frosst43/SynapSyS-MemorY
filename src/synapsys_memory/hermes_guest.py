"""Read the isolated Hermes session via its native read API before returning its turn."""
from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import sys


NATIVE_SESSION = re.compile(r'(?:[0-9]{8}_[0-9]{6}_[a-f0-9]{6,12}|local-[a-f0-9]{64})')


def _run_cli():
    sys.path.insert(0, '/opt/hermes-source')
    from agent.turn_failure_copy import is_max_iteration_handoff
    from hermes_cli import stream_json
    from hermes_cli.main import main as cli_main

    # Hermes stream-json strips the native stop reason. Carry its own verdict
    # across this guest-only pipe before it is lost, retaining the CLI exit code.
    class GuestEmitter(stream_json.StreamJsonEmitter):
        def emit_result(self, result, session_id='', exit_code=0):
            if (exit_code == 1 and is_max_iteration_handoff(result) and not result.get('error')
                    and isinstance(result.get('final_response'), str) and result['final_response'].strip()):
                self._emit({'type': 'iteration_handoff', 'session_id': session_id})
            return super().emit_result(result, session_id=session_id, exit_code=exit_code)

    stream_json.StreamJsonEmitter = GuestEmitter
    return cli_main()


# This module runs only in the project namespace, with the Hermes interpreter.
def main():
    result = handoff_session = None
    with subprocess.Popen([sys.executable, '-IB', __file__, '--guest-cli', *sys.argv[1:]],
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as child:
        try:
            for line in child.stdout:
                if len(line) > 4 * 1024**2:
                    raise ValueError('Evento demasiado grande')
                event = json.loads(line) if line.startswith(b'{') else None
                if isinstance(event, dict) and event.get('type') == 'result':
                    if result is not None:
                        return 1
                    result = event
                elif isinstance(event, dict) and event.get('type') == 'iteration_handoff':
                    if handoff_session is not None or not isinstance(event.get('session_id'), str):
                        return 1
                    handoff_session = event['session_id']
                else:
                    sys.stdout.buffer.write(line)
                    sys.stdout.buffer.flush()
        finally:
            if child.poll() is None and result is None:
                child.kill()
        status = child.wait()
    if not result or status != result.get('exit_code') or result.get('error'):
        return 1
    session = result.get('session_id')
    if not isinstance(session, str) or not NATIVE_SESSION.fullmatch(session):
        return 1
    partial = status == 1 and handoff_session == session
    if status and not partial:
        return 1
    sys.path.insert(0, '/opt/hermes-source')
    from persistence_assembly import open_persistence_reader
    from persistence.conversation.messages import ConversationRequest
    with open_persistence_reader(Path('/run/hermes-home')) as reader:
        reader.ready()
        rows = reader.messages.read_conversation(session, ConversationRequest())
    summary_request = None
    if partial:
        from agent.context_compressor import MAX_ITERATIONS_SUMMARY_REQUEST
        summary_request = MAX_ITERATIONS_SUMMARY_REQUEST
    delta = []
    for row in rows:
        message = {key: value for key, value in row.as_openai_message().items()
                   if key in {'role', 'content', 'name', 'tool_calls', 'tool_call_id', 'reasoning_content'}}
        if message.get('role') == 'user':
            if partial and delta and message.get('content') == summary_request:
                continue
            delta = [message]
        elif delta:
            delta.append(message)
    if len(delta) < 2 or delta[-1].get('role') != 'assistant':
        return 1
    if partial:
        if (delta[-1].get('tool_calls') or not isinstance(result.get('text'), str)
                or not result['text'].strip() or delta[-1].get('content') != result['text']):
            return 1
        text = 'Resumen parcial — se alcanzó el límite de pasos de este turno. Puedes continuar en este chat.\n\n' + result['text']
        delta[-1]['content'] = text
        result.update(text=text, exit_code=0, partial=True)
    print(json.dumps(result, ensure_ascii=False, allow_nan=False), flush=True)
    print(json.dumps({'type': 'transcript', 'session_id': session, 'messages': delta},
                     ensure_ascii=False, allow_nan=False), flush=True)
    return 0


if __name__ == '__main__':
    if sys.argv[1:2] == ['--guest-cli']:
        del sys.argv[1]
        raise SystemExit(_run_cli())
    raise SystemExit(main())
