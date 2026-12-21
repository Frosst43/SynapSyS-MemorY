"""Synthetic Hermes interface exercising real broker grants, namespaces and multi-turn resume."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from synapsys_memory.broker import BrokerClient, BrokerDaemon, admin_request, request
from synapsys_memory.cross_query import CrossQueryPolicy
from synapsys_memory.hermes_chat import HermesChat, HermesChatSettings, BrokerRestarted, GrantRevoked, _guest_config
from synapsys_memory.runtime_bridge import _chat_body
from synapsys_memory.sandbox import SandboxError

CLI = '''
import datetime, json, os, sys, time, uuid
from pathlib import Path
sys.path.insert(0, '/opt/memory-dev')
from synapsys_memory.broker import BrokerClient

def main():
    p = Path(os.environ['HERMES_HOME'])
    args = sys.argv[1:]
    query = Path(args[args.index('--query-file')+1]).read_text()
    if args[args.index('--toolsets')+1] == 'skills':
        import urllib.request
        config = json.loads((p/'config.yaml').read_text())
        assert not config['mcp_servers'] and not config['auxiliary']['title_generation']['enabled']
        assert not any(name.startswith('SYMEM_') for name in os.environ)
        assert not Path('/run/synapsys-memory/session.token').exists()
        assert not Path('/run/synapsys-memory/data.sock').exists()
        for folder in ('/workspace', '/artifacts'):
            assert os.statvfs(folder).f_flag & os.ST_RDONLY and not list(Path(folder).iterdir())
        model = config['model']
        body = json.dumps({'model':model['default'],'messages':[{'role':'user','content':query}]}).encode()
        with urllib.request.urlopen(urllib.request.Request(model['base_url']+'/chat/completions',
                data=body,headers={'Content-Type':'application/json'})) as response:
            reply = json.load(response)['choices'][0]['message']['content']
        session = datetime.datetime.now().strftime('%Y%m%d_%H%M%S_')+uuid.uuid4().hex[:6]
        messages = [{'role':'user','content':query},{'role':'assistant','content':reply}]
        (p/'history.json').write_text(json.dumps({'id':session,'messages':messages}))
        print(json.dumps(dict(type='result',session_id=session,exit_code=0,text=reply,tokens={})),flush=True)
        return 0
    client = BrokerClient(os.environ['SYMEM_BROKER_SOCKET'], Path(os.environ['SYMEM_SESSION_TOKEN_FILE']).read_text())
    profile = client.profile()
    config = json.loads((p/'config.yaml').read_text())
    state = p/'history.json'
    data = json.loads(state.read_text()) if '--resume' in args else {'id':datetime.datetime.now().strftime('%Y%m%d_%H%M%S_')+uuid.uuid4().hex[:6], 'messages':[]}
    if data['messages']:
        assert args[args.index('--resume')+1] == data['id']
    if query == 'long-local-response':
        import urllib.request
        model = config['model']
        body = json.dumps({'model':model['default'],'messages':[{'role':'user','content':'sample'}]}).encode()
        with urllib.request.urlopen(urllib.request.Request(model['base_url']+'/chat/completions',
                data=body,headers={'Content-Type':'application/json'})) as response:
            assert response.read() == b'abcdef'
    artifact = Path('/artifacts/plan.md')
    if query == 'save-and-stall':
        assert os.statvfs('/workspace').f_flag & os.ST_RDONLY
        artifact.write_text('saved progress')
        print(json.dumps({'type':'tool_result','name':'write_file','is_error':False}),flush=True)
        time.sleep(120)
    if query == 'read-artifact':
        assert artifact.read_text() == 'saved progress'
    if query == 'separate-artifacts':
        assert not artifact.exists()
    if query == 'slow':
        Path('/workspace/alive').touch(); time.sleep(120)
    if query == 'fail':
        return 2
    if query in ('handoff', 'failed-with-text', 'unconfirmed-summary'):
        from hermes_cli.stream_json import StreamJsonEmitter
        messages = [{'role':'user','content':query}, {'role':'assistant','tool_calls':[{'id':'one'}]},
                    {'role':'tool','tool_call_id':'one','content':'/workspace'},
                    {'role':'user','content':'synthetic summary request'}, {'role':'assistant','content':'progress'}]
        data['messages'] += messages
        state.write_text(json.dumps(data))
        text = 'different' if query == 'unconfirmed-summary' else 'progress'
        return StreamJsonEmitter().emit_result({'final_response':text, 'failed':query=='failed-with-text'},
                                                session_id=data['id'], exit_code=1)
    if query.startswith('absent:'):
        assert all(not Path(n).exists() for n in query[7:].split(';'))
    history = json.loads(Path(config['prefill_messages_file']).read_text()) if 'prefill_messages_file' in config else []
    prev = [x['content'] for x in history + data['messages'] if x['role']=='user']
    reply = json.dumps([profile['project'],prev, Path('/workspace/canary').read_text()])
    data['messages'] += [{'role':'user','content':query},{'role':'assistant','content':reply}]
    state.write_text(json.dumps(data))
    print(json.dumps({'type':'result','session_id':data['id'],'exit_code':0,'text':reply,'tokens':{'input':3,'output':2}}), flush=True)
'''
EMITTER = '''
import json
class StreamJsonEmitter:
    def _emit(self, data):
        print(json.dumps(data), flush=True)
    def emit_result(self, result, session_id='', exit_code=0):
        self._emit(dict(type='result',session_id=session_id,exit_code=exit_code,
                        text=result['final_response'],tokens={}))
        return exit_code
'''
READER = '''
import json
from types import SimpleNamespace
class Reader:
    def __init__(self, path): self.home = path; self.messages = self
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def ready(self): pass
    def read_conversation(self, session, options):
        obj=json.loads((self.home/'history.json').read_text()); assert obj['id']==session
        return [SimpleNamespace(as_openai_message=lambda val=val:val) for val in obj['messages']]
open_persistence_reader=Reader
'''


@unittest.skipUnless(sys.platform == 'linux' and shutil.which('git') and Path('/usr/bin/bwrap').is_file(),
                     'Requires Linux Bubblewrap and git')
class HermesChatTests(unittest.TestCase):
    def setUp(self):
        old_mask = os.umask(0o077)
        self.addCleanup(os.umask, old_mask)
        self.tmp = tempfile.TemporaryDirectory(prefix='hc-')
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        for name in ('sessions', 'owner', 'source', 'alpha', 'beta', 'memory-venv', 'data'):
            (root/name).mkdir(mode=0o700)
        source = root/'source'
        for name, content in {'agent/__init__.py':'', 'hermes_cli/main.py':CLI, 'pyproject.toml':'',
                              'hermes_cli/stream_json.py':EMITTER,
                              'agent/turn_failure_copy.py':"def is_max_iteration_handoff(result): return not result['failed']",
                              'agent/context_compressor.py':"MAX_ITERATIONS_SUMMARY_REQUEST = 'synthetic summary request'",
                              'cli.py':'', 'persistence_assembly.py':READER,
                              'persistence/conversation/messages.py':'class ConversationRequest: pass\n'}.items():
            target = source/name
            target.parent.mkdir(exist_ok=True, parents=True)
            target.write_text(content)
        git = ['/usr/bin/git', '-C', str(source)]
        git = [*git, '-c', 'core.hooksPath=/dev/null']
        git_env = {'PATH': os.defpath, 'HOME': str(root), 'GIT_CONFIG_NOSYSTEM': '1'}
        subprocess.run([*git,'init','-q'], check=True, env=git_env)
        subprocess.run([*git,'add','.'], check=True, env=git_env)
        subprocess.run([*git,'-c','user.name=Fixture','-c','user.email=fixture@example.invalid',
                        '-c','commit.gpgsign=false','commit','-qm','Fixture'], check=True, env=git_env)
        commit = subprocess.check_output([*git,'rev-parse','HEAD'], text=True, env=git_env).strip()
        (source/'hermes_cli/private-local.py').write_text('private fixture')
        install = root/'profile/installs/fixture'
        deps = install/'environments/gen/venv'
        for env in (deps, root/'memory-venv'):
            subprocess.run(['/usr/bin/python3', '-m', 'venv', '--without-pip', str(env)], check=True)
        (install/'facts.json').write_text(json.dumps({'packages': {'venv': {'environment':str(deps)}}}))
        policy = root/'owner/policy'
        policy.write_text(json.dumps({'schema_version':1,'projects':{p:{'workspace':str(root/p),'read_only':False}
                                                                     for p in ('alpha','beta')}}))
        policy.chmod(0o600)
        for p in ('alpha','beta'):
            (root/p/'canary').write_text('file-'+p)
        key_file = root/'owner/key'
        key_file.write_text('x'*64); key_file.chmod(0o600)
        broker = BrokerDaemon(root/'data/db',root/'data/data.sock',root/'data/admin.sock',admin_key='x'*64,
                              cross_query_policy=CrossQueryPolicy.owner_approved())
        broker.start(); self.broker = broker; self.addCleanup(broker.stop)
        self.cfg = HermesChatSettings(policy,'space',broker.admin_socket,broker.client_socket,key_file,broker.db,
                                      root/'sessions', source,commit,install,root/'memory-venv','model',12345,4096)
        self.root = root

    def sessions(self):
        return admin_request(self.cfg.admin_socket, 'x'*64, 'sessions')

    def test_resume_once_then_restore_tools_and_binding(self):
        with HermesChat.open(self.cfg, 'alpha') as chat:
            first = chat.turn_result('continúa')
            self.assertIn('no tiene recuerdos seleccionados', first['text'])
            self.assertFalse((chat._private / 'resume.sock').exists())
            self.assertFalse((chat._private / 'resume.json').exists())
            second = chat.turn_result('continúa')
            self.assertEqual(second['session_id'], first['session_id'])
            self.assertEqual(json.loads(second['text']), ['alpha', ['continúa'], 'file-alpha'])
            self.assertEqual(len(self.sessions()), 1)
        self.assertEqual(self.sessions(), [])

    def test_resume_keeps_existing_owner_history(self):
        with HermesChat.open(self.cfg, 'alpha', history=[{'role':'user','content':'anterior'}]) as chat:
            self.assertEqual(json.loads(chat.turn('continúa')), ['alpha', ['anterior'], 'file-alpha'])
            self.assertEqual(json.loads(chat.turn('continúa sin memoria'))[0], 'alpha')

    def test_two_projects_native_resume_transcript_seed_and_cleanup(self):
        with HermesChat.open(self.cfg, 'alpha', history=[{'role':'user','content':'seeded'}]) as a, \
             HermesChat.open(self.cfg, 'beta') as b, ThreadPoolExecutor(2) as pool:
            self.assertEqual(len(self.sessions()),2)
            ask = 'absent:' + ';'.join(map(str,[self.root/'beta',self.cfg.admin_key_file,self.cfg.database,
                                              self.cfg.admin_socket,'/opt/hermes-source/hermes_cli/private-local.py']))
            fa, fb = pool.submit(a.turn_result, ask), pool.submit(b.turn, 'hello')
            first = fa.result(); self.assertEqual(json.loads(first['text']),['alpha',['seeded'],'file-alpha'])
            self.assertEqual(json.loads(fb.result()),['beta',[],'file-beta'])
            second = a.turn_result('again')
            self.assertEqual(second['session_id'], first['session_id'])
            self.assertEqual(second['messages'][0],{'role':'user','content':'again'})
            self.assertEqual(json.loads(second['text'])[1],['seeded',ask])
            token = a._token.read_text()
            revised = a.turn_result('rewound', history=[{'role':'user','content':'replacement'}])
            self.assertNotEqual(second['session_id'], revised['session_id'])
            self.assertEqual(json.loads(revised['text'])[1], ['replacement'])
            self.assertEqual(a._token.read_text(), token)
            # A copied guest secret cannot authenticate to the host broker or to the other chat.
            self.assertEqual(BrokerClient(a._data.path, token).profile()['project'], 'alpha')
            for endpoint in (self.cfg.data_socket, b._data.path):
                with self.assertRaises(PermissionError):
                    BrokerClient(endpoint, token).profile()
            with self.assertRaises(PermissionError):
                request(a._data.path, {'admin_key':'x'*64,'action':'sessions','args':{}})
            old = BrokerClient(self.cfg.data_socket, token)
            a.close()
            self.assertFalse(a._data.path.exists())
            with self.assertRaises(PermissionError): old.profile()
            self.assertEqual(len(self.sessions()),1)
        self.assertEqual(self.sessions(),[])
        self.assertEqual(list(self.cfg.runtime_dir.iterdir()),[])

    def test_revokes_on_failure_and_rechecks_policy(self):
        chat = HermesChat.open(self.cfg, 'alpha')
        with self.assertRaises(RuntimeError): chat.turn('fail')
        self.assertEqual(self.sessions(),[])
        chat = HermesChat.open(self.cfg, 'alpha')
        original = json.loads(self.cfg.policy.read_text()); original['projects']['alpha']['read_only'] = True
        self.cfg.policy.write_text(json.dumps(original))
        with self.assertRaises(SandboxError): chat.turn('hello')
        self.assertEqual(self.sessions(),[])

    def test_iteration_handoff_requires_native_verdict_and_matching_transcript(self):
        with HermesChat.open(self.cfg, 'alpha') as chat:
            result = chat.turn_result('handoff')
            messages = result['messages']
            self.assertEqual([m['role'] for m in messages], ['user', 'assistant', 'tool', 'assistant'])
            self.assertEqual(messages[0]['content'], 'handoff')
            self.assertTrue(result['text'].startswith('Resumen parcial'))
            self.assertEqual(messages[-1]['content'], result['text'])
        for prompt in ('failed-with-text', 'unconfirmed-summary'):
            with self.subTest(prompt=prompt), HermesChat.open(self.cfg, 'alpha') as chat:
                with self.assertRaises(RuntimeError):
                    chat.turn_result(prompt)

    def test_active_model_outlives_idle_window(self):
        class LocalModel(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers['Content-Length']))
                self.send_response(200)
                self.end_headers()
                for byte in b'abcdef':
                    self.wfile.write(bytes([byte]))
                    self.wfile.flush()
                    time.sleep(.8)

        with HTTPServer(('127.0.0.1', 0), LocalModel) as server:
            thread = threading.Thread(target=server.handle_request, daemon=True)
            server.timeout = 12
            thread.start()
            cfg = replace(self.cfg, model_port=server.server_port)
            with HermesChat.open(cfg, 'alpha') as chat, patch('synapsys_memory.hermes_chat._TURN_IDLE_SECONDS', 3):
                self.assertIn('file-alpha', chat.turn('long-local-response'))
            thread.join(12)

    def test_artifacts_survive_idle_stop_only_in_same_authorized_chat(self):
        policy = json.loads(self.cfg.policy.read_bytes())
        policy['projects']['alpha']['read_only'] = True
        self.cfg.policy.write_text(json.dumps(policy))
        identity = ('profile', 'one')
        with HermesChat.open(self.cfg, 'alpha', conversation=identity) as chat:
            with patch('synapsys_memory.hermes_chat._TURN_IDLE_SECONDS', 2):
                with self.assertRaisesRegex(TimeoutError, 'recibido: 1'):
                    chat.turn('save-and-stall')
        with HermesChat.open(self.cfg, 'alpha', conversation=identity) as chat:
            self.assertIn('file-alpha', chat.turn('read-artifact'))
        for project, owner in [('alpha', ('profile', 'two')), ('alpha', ('another-profile', 'one')),
                               ('beta', identity)]:
            with self.subTest(project=project, owner=owner), HermesChat.open(self.cfg, project, conversation=owner) as chat:
                self.assertIn('file-', chat.turn('separate-artifacts'))

    def test_close_cancels_running_turn(self):
        chat = HermesChat.open(self.cfg, 'alpha')
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(chat.turn, 'slow')
            for _ in range(120):
                if (self.root/'alpha/alive').exists() or future.done(): break
                time.sleep(0.05)
            self.assertTrue((self.root/'alpha/alive').exists())
            chat.close()
            with self.assertRaises(RuntimeError): future.result(timeout=3)
        self.assertEqual(self.sessions(),[])

    def test_fail_closed_before_disclosing_privates_or_starting_runtime(self):
        with self.assertRaises(SandboxError): HermesChat.open(self.cfg, 'unknown')
        with self.assertRaises(ValueError): HermesChat.open(replace(self.cfg,rights='read,delete'), 'alpha')
        with self.assertRaises(ValueError): HermesChat.open(replace(self.cfg,database=self.cfg.memory_venv/'lib/db'), 'alpha')
        with patch('synapsys_memory.hermes_chat.RuntimeBridge.start', side_effect=RuntimeError('fixture')):
            with self.assertRaises(RuntimeError): HermesChat.open(self.cfg, 'alpha')
        self.assertEqual(self.sessions(),[])
        self.assertEqual(list(self.cfg.runtime_dir.iterdir()),[])

    def test_revoked_authority_and_mismatched_canonical_chat_fail_closed(self):
        for fields in ({'expected_workspace': self.root/'beta'}, {'expected_space': 'other'}):
            with self.subTest(fields=fields), self.assertRaises(SandboxError):
                HermesChat.open(self.cfg, 'alpha', **fields)
        chat = HermesChat.open(self.cfg, 'alpha')
        admin_request(self.cfg.admin_socket, 'x'*64, 'revoke', session=self.sessions()[0]['session'])
        with self.assertRaises(GrantRevoked):
            chat.turn('hello')
        self.assertEqual(list(self.cfg.runtime_dir.iterdir()), [])

    def test_restarted_broker_is_reported_before_running_any_turn(self):
        chat = HermesChat.open(self.cfg, 'alpha')
        self.broker.stop()
        self.broker.start()
        with patch.object(chat, '_command') as launch, self.assertRaises(BrokerRestarted):
            chat.turn('hello')
        launch.assert_not_called()
        self.assertEqual(list(self.cfg.runtime_dir.iterdir()), [])

    def test_one_shot_approval_cannot_move_between_same_project_chats(self):
        with HermesChat.open(self.cfg, 'alpha') as first, HermesChat.open(self.cfg, 'alpha') as sibling:
            a = BrokerClient(first._data.path, first._token.read_text())
            b = BrokerClient(sibling._data.path, sibling._token.read_text())
            rid = a.cross_query_request('beta', 'topic-fixture')['request_id']
            review = admin_request(self.cfg.admin_socket, 'x'*64, 'cross_query_show', request_id=rid)
            admin_request(self.cfg.admin_socket, 'x'*64, 'cross_query_approve', request_id=rid,
                          review_digest=review['review_digest'])
            with self.assertRaises(PermissionError):
                b.cross_query_collect(rid)
            with self.assertRaises(PermissionError):
                BrokerClient(sibling._data.path, first._token.read_text()).cross_query_collect(rid)
            a.cross_query_collect(rid)
            with self.assertRaises(PermissionError):
                a.cross_query_collect(rid)

    def test_openai_config_has_only_memory_and_strict_reasoning_alias(self):
        tools = 'synapsys-memory'
        server = _guest_config(self.cfg)['mcp_servers']
        self.assertEqual(set(server),{tools})
        self.assertNotIn('include',server[tools]['tools'])
        self.assertEqual(server[tools]['args'], ['-IB', '-m', 'synapsys_memory.mcp_server'])
        message = dict(role='assistant',content='ok',reasoning='x',reasoning_content='x')
        body = lambda: json.dumps(dict(model='model',messages=[message])).encode()
        self.assertNotIn('reasoning',json.loads(_chat_body(body(),'model'))['messages'][0])
        message['reasoning']='other'
        with self.assertRaises(ValueError): _chat_body(body(),'model')
