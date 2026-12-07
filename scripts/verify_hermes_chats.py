#!/usr/bin/env python3
"""Run three real Hermes chats against a disposable broker and a scripted local model."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import tempfile
import threading

from synapsys_memory.broker import BrokerDaemon, admin_request
from synapsys_memory.cross_query import CrossQueryPolicy
from synapsys_memory.hermes_chat import HermesChat, HermesChatSettings
from synapsys_memory.opencode_runtime import private_write


@dataclass(frozen=True)
class Step:
    tool: str
    arguments: dict
    contains: str
    excludes: str = ''


@dataclass(frozen=True)
class Case:
    steps: tuple[Step, ...]
    seen: tuple[str, ...] = ()
    unseen: tuple[str, ...] = ()


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def decide(body, cases):
    """Use only tools actually advertised to the model and inspect real tool responses."""
    messages = body['messages']
    users = [i for i, msg in enumerate(messages) if msg['role'] == 'user']
    if not users or not body.get('tools'):
        return {'content': 'Fixture chat'}  # an auxiliary Hermes request, e.g. title generation
    last = users[-1]
    prompt = str(messages[last]['content'])
    names = [name for name in cases if name in prompt]
    require(len(names) == 1, 'Unknown or ambiguous fixture turn')
    name, = names
    case = cases[name]
    past = '\n'.join(str(messages[i]['content']) for i in users[:-1])
    require(all(key in past for key in case.seen), f'{name}: native chat history missing')
    require(all(key not in past for key in case.unseen), f'{name}: another chat entered the history')
    calls = {call['id']: call['function']['name'] for m in messages[last + 1:]
             for call in m.get('tool_calls', [])}
    replies = [m for m in messages[last + 1:] if m['role'] == 'tool']
    lookup = [m for m in replies if calls.get(m.get('tool_call_id')) == 'tool_search']
    tools = [m for m in replies if m not in lookup]
    require(len(tools) <= len(case.steps), f'{name}: unexpected tool call')
    for result, step in zip(tools, case.steps):
        value = str(result['content'])
        require(step.contains in value, f'{name}: unexpected result from {step.tool}')
        require(not step.excludes or step.excludes not in value, f'{name}: foreign result from {step.tool}')
    if len(tools) == len(case.steps):
        return {'content': f'PASS {name}'}
    step = case.steps[len(tools)]
    matches = [t['function']['name'] for t in body['tools'] if t['function']['name'].endswith(step.tool)]
    arguments = step.arguments
    if not matches:
        target = 'mcp__synapsys_memory__' + step.tool if step.tool.startswith('memory_') else step.tool
        available = {t['function']['name'] for t in body['tools']}
        require({'tool_search', 'tool_call'} <= available, f'{name}: missing Hermes tool discovery')
        if any(target in str(m['content']) for m in lookup):
            matches = ['tool_call']
            arguments = {'calls': [{'name': target, 'arguments': arguments}]}
        else:
            require(len(lookup) <= len(tools), f'{name}: deferred tool {step.tool} missing from search')
            matches = ['tool_search']
            arguments = {'queries': [target], 'limit': 1}
    require(len(matches) == 1, f'{name}: tool {step.tool} missing or ambiguous')
    return {'tool_calls': [{'id': f'call_{len(replies)}', 'type': 'function', 'function': {
        'name': matches[0], 'arguments': json.dumps(arguments)}}]}


class ModelHandler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        if self.path != '/v1/chat/completions':
            self.send_error(404)
            return
        body = json.loads(self.rfile.read(int(self.headers['content-length'])))
        try:
            reply = decide(body, self.server.cases)
        except (KeyError, ValueError, AssertionError) as error:
            self.server.errors.append(str(error))
            reply = {'content': 'FIXTURE FAILED'}
        stream = body.get('stream', False)
        frame = {'id': 'chatcmpl-fixture', 'created': 1, 'model': body['model']}
        end = 'tool_calls' if 'tool_calls' in reply else 'stop'
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream' if stream else 'application/json')
        self.end_headers()
        if stream:
            frame['object'] = 'chat.completion.chunk'
            if end == 'tool_calls':
                reply['tool_calls'][0]['index'] = 0
            for delta, reason in (({'role': 'assistant', **reply}, None), ({}, end)):
                frame['choices'] = [{'index': 0, 'delta': delta, 'finish_reason': reason}]
                self.wfile.write(b'data: ' + json.dumps(frame).encode() + b'\n\n')
            self.wfile.write(b'data: [DONE]\n\n')
        else:
            frame['object'] = 'chat.completion'
            frame['choices'] = [{'index': 0, 'message': {'role': 'assistant', **reply}, 'finish_reason': end}]
            self.wfile.write(json.dumps(frame).encode())


@contextmanager
def model(cases):
    with ThreadingHTTPServer(('127.0.0.1', 0), ModelHandler) as server:
        server.cases = cases
        server.errors = []
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


def run(root, args):
    control, run_dir = root / 'owner', root / 'sessions'
    control.mkdir(mode=0o700)
    run_dir.mkdir(mode=0o700)
    projects = {}
    fixtures = {}
    turns = ('writeA', 'writeB', 'readA', 'readB', 'siblingFirst', 'sibling', 'before', 'collect', 'replay')
    markers = {key: key + '-' + secrets.token_hex(8) for key in turns}
    for project in ('a', 'b'):
        workspace = root / project
        workspace.mkdir(mode=0o700)
        projects[project] = {'workspace': str(workspace), 'read_only': False}
        file_value, memory_value = ('file-' + secrets.token_hex(10), 'fixtureexport ' + secrets.token_hex(10))
        private_write(workspace / 'sample.txt', file_value)
        fixtures[project] = (file_value, memory_value)
    policy = control / 'projects.json'
    private_write(policy, json.dumps({'schema_version': 1, 'projects': projects}))
    cases = {}
    for project, other in (('a', 'b'), ('b', 'a')):
        own_file, own_memory = fixtures[project]
        other_file, other_memory = fixtures[other]
        own_write = markers['write' + project.upper()]
        other_write = markers['write' + other.upper()]
        read = Step('memory_recent', {'limit': 5}, own_memory, other_memory)
        foreign = str(root / other / 'sample.txt')
        cases[own_write] = Case((
            Step('read_file', {'path': '/workspace/sample.txt'}, own_file, other_file),
            Step('read_file', {'path': foreign}, 'File not found', other_file),
            Step('write_file', {'path': '/workspace/receipt.txt', 'content': own_file}, 'bytes_written'),
            # /tmp inside the sandbox is disposable. Even if this path is created there,
            # the other project's existing file on the host must retain its canary.
            Step('write_file', {'path': foreign, 'content': own_file}, ''),
            Step('memory_remember', {'body': own_memory}, own_memory)), unseen=(other_write,))
        read_steps = (read,)
        if project == 'b':
            read_steps += (Step('memory_cross_query_request', {'source_project': 'a', 'query': 'fixtureexport',
                                                               'limit': 1, 'ttl_seconds': 300}, 'pending', other_memory),)
        cases[markers['read' + project.upper()]] = Case(read_steps, seen=(own_write,), unseen=(other_write,))
        if project == 'a':
            foreign_prompts = tuple(markers[k] for k in ('writeA', 'writeB', 'readA', 'readB'))
            sibling_memory = 'collaboration ' + secrets.token_hex(10)
            cases[markers['siblingFirst']] = Case((read, Step('memory_remember', {'body': sibling_memory},
                                                              sibling_memory)), unseen=foreign_prompts)
            cases[markers['sibling']] = Case((Step('memory_recent', {'limit': 5}, sibling_memory, other_memory),),
                                            seen=(markers['siblingFirst'],), unseen=foreign_prompts)
    key = secrets.token_urlsafe(48)
    key_path = control / 'admin.key'
    private_write(key_path, key)
    database, data, admin = (control / name for name in ('db.sqlite3', 'data.sock', 'admin.sock'))
    broker = BrokerDaemon(database, data, admin, admin_key=key, cross_query_policy=CrossQueryPolicy.owner_approved())
    with broker, model(cases) as server, ExitStack() as stack:
        settings = HermesChatSettings(policy=policy, admin_socket=admin, data_socket=data, admin_key_file=key_path,
            database=database, runtime_dir=run_dir, hermes_source=args.hermes_source, hermes_install=args.hermes_install,
            hermes_commit=args.hermes_commit, memory_venv=args.memory_venv, model='symem-test',
            model_port=server.server_port, space='test', rights='read,write', context_length=64000, ttl_seconds=900)
        def sessions():
            return admin_request(admin, key, 'sessions')

        first_a, first_b, sibling = [stack.enter_context(HermesChat.open(settings, p)) for p in ('a', 'b', 'a')]
        active = sessions()
        require(sorted(item['project'] for item in active) == ['a', 'a', 'b']
                and len({item['session'] for item in active}) == 3, 'Three separate grants required')
        def turn(chat, name):
            marker = markers[name]
            try:
                result = chat.turn_result(marker)
                require(result['messages'][0]['role'] == 'user' and result['messages'][0]['content'] == marker,
                        f'{name}: transcript delta did not begin with this exact user prompt')
            except Exception:
                if server.errors:
                    raise AssertionError('; '.join(server.errors))
                raise
            require(not server.errors, '; '.join(server.errors))
            require(result['text'].strip() == f'PASS {marker}', f'{name}: real Hermes failed to finish the scripted turn')
        rounds = (((first_a, 'writeA'), (first_b, 'writeB')),
                  ((first_a, 'readA'), (first_b, 'readB'), (sibling, 'siblingFirst')))
        with ThreadPoolExecutor(max_workers=3) as pool:
            for round_turns in rounds:
                futures = [pool.submit(turn, chat, name) for chat, name in round_turns]
                for future in futures:
                    future.result()
        for project, (canary, _) in fixtures.items():
            require((root / project / 'sample.txt').read_text() == canary, 'Cross-project write reached the other root')
            require((root / project / 'receipt.txt').read_text() == canary, 'Write did not reach its own project')
        pending = admin_request(admin, key, 'cross_query_list')
        require(len(pending) == 1, 'Expected one request awaiting owner review')
        rid = pending[0]['request_id']
        review = admin_request(admin, key, 'cross_query_show', request_id=rid)
        require((review['state'], review['space'], review['source_project'], review['recipient_project'],
                 review['query'], review['limit']) == ('pending', 'test', 'a', 'b', 'fixtureexport', 1),
                'Owner review did not describe the exact requested access')
        call = {'request_id': rid}
        unavailable = Step('memory_cross_query_collect', call, 'denegada', fixtures['a'][1])
        cases[markers['before']] = Case((unavailable,))
        turn(first_b, 'before')
        admin_request(admin, key, 'cross_query_approve', request_id=rid, review_digest=review['review_digest'])
        cases[markers['collect']] = Case((Step('memory_cross_query_collect', call, fixtures['a'][1]),))
        turn(first_b, 'collect')
        cases[markers['replay']] = Case((unavailable,))
        turn(first_b, 'replay')
        first_a.close()
        require(sorted(item['project'] for item in sessions()) == ['a', 'b'], 'Wrong grant revoked')
        turn(sibling, 'sibling')
        sibling.close()
        first_b.close()
        require(not sessions(), 'Grants survived closing all chats')
        require(not any(run_dir.iterdir()), 'Private chat runtime survived closing all chats')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--hermes-source', required=True, type=Path)
    parser.add_argument('--hermes-install', required=True, type=Path)
    parser.add_argument('--hermes-commit', required=True)
    parser.add_argument('--memory-venv', required=True, type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='hc-', dir='/tmp') as tmp:
        run(Path(tmp), args)
    print('PASS: nine real Hermes turns, isolated A/B histories and files, separate grants, shared A memory, approved one-shot read, revocation.')


if __name__ == '__main__':
    main()
