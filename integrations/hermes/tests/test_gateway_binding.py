"""Run from the patched Hermes checkout with its Python: unittest discover -s <this directory>."""
import asyncio
from dataclasses import dataclass
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

# These tests target the patched Hermes runtime and its own persistence API.
# Memory's standalone suite can be collected without installing a Hermes checkout.
from importlib.util import find_spec
if find_spec('gateway') is None or find_spec('gateway.synapsys_projects') is None:
    raise unittest.SkipTest('Requires the Hermes checkout with the versioned project patch applied')

from gateway import synapsys_projects as projects, synapsys_catalog as catalog
from gateway.session_results import finish_result, prepare_result
from persistence.authority.admissions import CapturedResult, ProjectTurn
from persistence.core.context import ProfileScope
from persistence.core.errors import AuthorityRefusal
from persistence.conversation.sessions import NewSession
from persistence_assembly import open_persistence


def messages(prompt):
    return [{'role': 'user', 'content': prompt},
            {'role': 'assistant', 'content': '', 'tool_calls': [
                {'id': 'tool1', 'type': 'function', 'function': {'name': 'demo', 'arguments': '{}'}}]},
            {'role': 'tool', 'content': 'sample tool output', 'tool_call_id': 'tool1', 'tool_name': 'demo'},
            {'role': 'assistant', 'content': 'sample answer'}]


class Ledger(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = open_persistence(ProfileScope(Path(tmp.name), 'demo'), eager=True)
        self.addCleanup(self.store.close)
        self.store.sessions.create(NewSession(session_id='s', source='tui'))
        self.epoch = self.store.runtime.begin_epoch(instance_id='local-owner')
        self.store.admissions.admit(epoch=self.epoch, session_id='s', request_id='r1',
                                    payload={'text': 'question'}, principal_id='p')
        claim = self.store.admissions.claim(epoch=self.epoch, session_id='s')
        self.record = claim
        self.row = {'admission_id': self.record.admission_id, 'generation': self.record.generation,
                    'payload': {'text': 'question'}}
        self.data = messages('question')
        self.captured = ProjectTurn({'result': {'final_response': 'sample answer', 'messages': self.data},
                                     'usage': {}}, self.data)

    def verify_history(self):
        rows = [r.as_openai_message() for r in self.store.messages.read_conversation('s')]
        self.assertEqual([r['role'] for r in rows], ['user', 'assistant', 'tool', 'assistant'])
        self.assertEqual(rows[1]['tool_calls'][0]['function']['name'], 'demo')
        self.assertEqual(rows[2]['content'], 'sample tool output')
        self.assertEqual(rows[-1]['content'], 'sample answer')

    def test_receipt_transcript_and_replayed_settlement(self):
        for _ in range(2):
            finish_result(self.store, epoch=self.epoch, row=self.row, response='sample answer',
                          outcome='completed', result=self.captured)
        self.verify_history()

    def test_recovery_with_captured_result_writes_transcript_once(self):
        self.store.admissions.mark_unknown(epoch=self.epoch, admission_id=self.record.admission_id,
                                           generation=self.record.generation)
        result = prepare_result(self.row, 'sample answer', 'completed', self.captured)
        for _ in range(2):
            self.store.admissions.resolve_unknown(epoch=self.epoch, admission_id=self.record.admission_id,
                    generation=self.record.generation, captured=CapturedResult(*result))
        self.verify_history()

    def test_uncaptured_failure_cannot_append_guest_rows(self):
        stored = dict(self.captured, project_transcript=self.data)
        self.store.admissions.settle(epoch=self.epoch, admission_id=self.record.admission_id,
                    generation=self.record.generation, outcome='failed', result=stored)
        self.assertEqual(list(self.store.messages.read_conversation('s')), [])


@dataclass
class Policy:
    cwd: str = '/owner/alpha'
    source: str = 'gui'
    toolsets: tuple = ('terminal',)
    synapsys_project: str = 'Alpha'
    synapsys_space: str = 'demo'


class Restart(RuntimeError):
    pass


class Revoked(PermissionError):
    pass


class FakeChat:
    made = []
    waiting = False
    fault = None

    def __init__(self):
        self._cfg = SimpleNamespace(ttl_seconds=90, model='demo', model_port=8080)
        self.closed = threading.Event()
        self.started = threading.Event()
        self.histories = []
        self.made.append(self)

    @classmethod
    def open(cls, settings, project, *, expected_workspace, expected_space, conversation):
        if conversation not in (('/profile', 'one'), ('/profile', 'two')):
            raise AssertionError('Identidad del chat inesperada')
        if (settings, project, expected_workspace, expected_space) != (
                '/checked/settings', 'Alpha', '/owner/alpha', 'demo'):
            raise ValueError
        return cls()

    def turn_result(self, prompt, *, history):
        self.started.set()
        self.histories.append(list(history))
        if self.fault:
            fault, type(self).fault = self.fault, None
            raise fault()
        if self.waiting:
            self.closed.wait(2)
        return {'text': 'sample answer', 'messages': messages(prompt), 'tokens': {'total': 4}}

    def close(self):
        self.closed.set()


class Route(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        FakeChat.made = []
        FakeChat.waiting = False
        FakeChat.fault = None
        self.meta = {}
        self.authority = SimpleNamespace(sessions={'one': SimpleNamespace(subscribers={'reader'}),
                                                  'two': SimpleNamespace(subscribers={'reader'})},
            persistence=SimpleNamespace(scope=SimpleNamespace(hermes_home_key='/profile'), state_meta=SimpleNamespace(get=self.meta.get, set=self.meta.__setitem__)),
            pending_stops={}, pending_results={})
        self.ref = SimpleNamespace(session_id='one')
        self.history = []
        for mock in (patch.object(projects, '_runtime', return_value=(SimpleNamespace(HermesChat=FakeChat, GrantRevoked=Revoked, BrokerRestarted=Restart), None, None)),
                     patch.object(projects, 'project_for_cwd', return_value=('/checked/settings', 'demo', 'Alpha')),
                     patch.object(projects, 'route_matches', return_value=('demo', 8080)),
                     patch.object(projects, '_history', side_effect=lambda a, sid: list(self.history))):
            mock.start()
            self.addCleanup(mock.stop)
        self.addAsyncCleanup(projects.drop_session, self.authority, 'one')
        self.addAsyncCleanup(projects.drop_session, self.authority, 'two')

    async def turn(self, generation=1, sid='one', policy=None):
        row = dict(generation=generation, admission_id=f'{sid}-{generation}', payload={'text': 'question'})
        return await projects.execute(self.authority, SimpleNamespace(session_id=sid), row, policy or Policy())

    async def test_same_sid_same_grant_separate_sid_separate_grant(self):
        self.assertEqual(await self.turn(), 'sample answer')
        self.history = messages('question')
        self.assertEqual(await self.turn(2), 'sample answer')
        await self.turn(1, 'two')
        self.assertEqual(len(FakeChat.made), 2)
        self.assertEqual(FakeChat.made[0].histories, [[], self.history])
        await projects.drop_session(self.authority, 'one')
        self.assertTrue(FakeChat.made[0].closed.is_set())
        self.assertFalse(FakeChat.made[1].closed.is_set())

    async def test_interruption_generation_and_revocation(self):
        FakeChat.waiting = True
        active = asyncio.create_task(self.turn(7))
        for _ in range(100):
            await asyncio.sleep(.005)
            if FakeChat.made and FakeChat.made[0].started.is_set():
                break
        with self.assertRaises(AuthorityRefusal):
            await projects.interrupt(self.authority, self.ref, 6)
        self.assertTrue(await projects.interrupt(self.authority, self.ref, 7))
        await active
        self.assertTrue(self.authority.pending_results['one-7']['result']['interrupted'])
        self.assertTrue(FakeChat.made[0].closed.is_set())

    async def test_partial_or_rebound_project_refused_before_open(self):
        for project in (None, '', 'Beta'):
            await self.turn(policy=Policy(synapsys_project=project))
            self.assertTrue(self.authority.pending_results['one-1']['result']['failed'])
        result = self.authority.pending_results['one-1']['result']
        self.assertEqual(result['error_surface']['layer'], 'gateway')
        self.assertIn('asignación', result['error_surface']['message'])
        self.assertFalse(FakeChat.made)

    async def test_prelaunch_restart_once_and_revoked_grant_not_reminted(self):
        FakeChat.fault = Restart
        self.assertEqual(await self.turn(), 'sample answer')
        self.assertEqual(len(FakeChat.made), 2)
        self.assertTrue(FakeChat.made[0].closed.is_set())
        FakeChat.fault = Revoked
        self.assertIn('retirado', await self.turn(2))
        self.assertIn('retirado', await self.turn(3))
        self.assertEqual(len(FakeChat.made), 2)

    async def test_failure_after_launch_not_replayed(self):
        FakeChat.fault = RuntimeError
        await self.turn()
        self.assertTrue(self.authority.pending_results['one-1']['result']['failed'])
        self.assertEqual(len(FakeChat.made), 1)
        self.assertEqual(len(FakeChat.made[0].histories), 1)

    async def test_attachments_and_side_operations_refused(self):
        projects.require_text({'text': 'Desktop', 'clarify_batch': True})
        projects.require_text({'text': 'Desktop', 'cli_turn_v1': {'clarify_batch': True}})
        with self.assertRaises(AuthorityRefusal):
            projects.require_text({'text': 'Desktop', 'cli_turn_v1': {'model_override': {'model': 'wrong'}}})
        with self.assertRaises(AuthorityRefusal):
            projects.require_text({'text': 'photo', 'attachments': [{'x': 1}]})
        with patch.object(projects, 'protected', return_value=True):
            for method in ('prompt.background', 'prompt.btw', 'session.mutate', 'llm.oneshot', 'shell.exec'):
                with self.assertRaises(AuthorityRefusal):
                    projects.guard_rpc(self.authority, self.ref, method)
            projects.guard_rpc(self.authority, self.ref, 'prompt.submit')
            projects.guard_rpc(self.authority, self.ref, 'session.control.read')
            with self.assertRaises(AuthorityRefusal):
                projects.guard_rpc(self.authority, self.ref, 'session.control')

    async def test_unbound_chat_preserves_the_native_tool_selection_and_prefill(self):
        from gateway.session_policy import LocalSessionPolicy
        from gateway.session_worker_construct import stage_session_prefill
        for selected in (('terminal', 'file'), ()):
            general = LocalSessionPolicy(source='gui', platform='cli', cwd='/owner/alpha',
                model='demo', toolsets=selected, config_json='{}', request_json='{}', terminal_json='{}')
            for params in ({}, {'cwd': general.cwd, 'cwd_explicit': False}):
                policy = projects.bind(general, params)
                self.assertIsNone(policy.synapsys_project)
                self.assertIsNone(policy.synapsys_space)
                self.assertEqual(policy.current_toolsets({}), selected)
                self.assertIsNotNone(stage_session_prefill(self.authority, policy, {'session_id': 'one'}).on_create)
            project = projects.bind(general, {'cwd': general.cwd, 'cwd_explicit': True})
            self.assertIsNone(stage_session_prefill(self.authority, project, {'session_id': 'one'}).on_create)

    async def test_general_turn_rechecks_the_local_route_before_native_execution(self):
        from gateway.config import Platform
        from gateway.session_ingress import execute_admission
        self.authority.runner = object()
        self.authority.sessions['one'].source = SimpleNamespace(platform=Platform.LOCAL)
        policy = Policy(synapsys_project=None, synapsys_space=None)
        with patch('gateway.session_ingress.busy_turn_started'), \
                patch('gateway.session_completion_notes.note_if_unviewed', return_value=None), \
                patch('gateway.session_policy.policy_for_source', return_value=policy), \
                patch.object(projects, 'route_matches', side_effect=AuthorityRefusal('permission_denied')) as route, \
                patch('gateway.session_managed_worker.managed_policy') as native:
            with self.assertRaises(AuthorityRefusal):
                await execute_admission(self.authority, self.ref, {'admission_id': 'general'})
            route.assert_called_once_with(policy, self.authority)
            native.assert_not_called()
        self.assertFalse(FakeChat.made)

    async def test_project_controls_require_a_restored_binding(self):
        from gateway.config import Platform
        self.authority.runner = object()
        self.authority.sessions['one'].source = SimpleNamespace(platform=Platform.LOCAL)
        with patch('gateway.session_policy.policy_for_source') as read:
            for project, space, protected in ((None, None, False), ('Alpha', 'demo', True),
                                              ('Alpha', None, True), (None, 'demo', True)):
                read.return_value = Policy(synapsys_project=project, synapsys_space=space)
                self.assertEqual(projects.protected(self.authority, self.ref), protected)
                if protected:
                    with self.assertRaises(AuthorityRefusal):
                        projects.guard_rpc(self.authority, self.ref, 'session.control')
                else:
                    projects.guard_rpc(self.authority, self.ref, 'session.control')
            read.return_value = None
            self.assertTrue(projects.protected(self.authority, self.ref))
        self.assertTrue(projects.protected(self.authority, SimpleNamespace(session_id='cold')))

    async def test_forged_project_ignored(self):
        policy = projects.bind(Policy(synapsys_project=None), dict(cwd='/owner/alpha', synapsys_project='Other'))
        self.assertEqual(policy.synapsys_project, 'Alpha')


class Desktop(unittest.TestCase):
    def test_sidebar_uses_registered_roots(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open_persistence(ProfileScope(Path(tmp), 'default'), eager=True) as db:
                authority = SimpleNamespace(persistence=db)
                definitions = {'Alpha': {'workspace': '/demo/alpha'}, 'Beta': {'workspace': '/demo/beta'}}
                with patch.object(projects, '_registry', return_value=(None, None, definitions)):
                    listed = catalog.read(authority, 'projects.list', {})
                    tree = catalog.read(authority, 'projects.tree', {})
                    self.assertEqual([p['id'] for p in listed['projects']], ['Alpha', 'Beta'])
                    self.assertEqual({p['path'] for p in tree['projects'] if p.get('path')},
                                     {'/demo/alpha', '/demo/beta'})
                    self.assertEqual(catalog.read(authority, 'projects.for_cwd',
                                                  {'cwd': '/outside'})['project'], None)

    def test_operator_registration_requires_verified_local_owner(self):
        from gateway.owner_identity import host_owner_subject
        ws = SimpleNamespace(client=SimpleNamespace(host='127.0.0.1'), headers={})
        conn = SimpleNamespace(_operator=True, transport=SimpleNamespace(_ws=ws),
                actor=SimpleNamespace(subject=host_owner_subject(), capabilities={'session:operator'}))
        self.assertTrue(catalog.is_local_owner(conn))
        ws.headers = {'x-forwarded-for': '127.0.0.1'}
        self.assertFalse(catalog.is_local_owner(conn))
        ws.headers, ws.client.host = {}, '192.0.2.1'
        self.assertFalse(catalog.is_local_owner(conn))
        ws.client.host, conn.actor.subject = '::1', 'another-person'
        self.assertFalse(catalog.is_local_owner(conn))

    def test_new_folder_uses_owners_default_and_retry_keeps_permissions(self):
        import sys
        from unittest.mock import Mock
        register = Mock()
        definitions = {}
        settings = SimpleNamespace(new_projects_writable=True)
        args = {'name': 'demo', 'primary_path': '/demo/sample', 'folders': ['/demo/sample']}
        fake = SimpleNamespace(register_project=register)
        with patch.dict(sys.modules, {'synapsys_memory.hermes_adapter': fake}), \
                patch.object(projects, '_runtime'), \
                patch.object(projects, '_registry', return_value=('/settings', settings, definitions)), \
                patch.object(catalog, 'read', return_value={'project': {'id': 'demo'}}):
            catalog.create(None, args)
            register.assert_called_once_with('/settings', 'demo', '/demo/sample', writable=True)
            definitions['demo'] = {'workspace': '/demo/sample', 'read_only': True, 'exclude': ['private']}
            catalog.create(None, args)
            self.assertEqual(register.call_count, 1)
            self.assertTrue(definitions['demo']['read_only'])
            with self.assertRaises(AuthorityRefusal):
                catalog.create(None, {**args, 'folders': ['/demo/other']})

    def test_owner_model_and_endpoint_checked(self):
        settings = SimpleNamespace(model='symem-test', model_port=18001)
        model = {'provider': 'custom', 'default': settings.model, 'base_url': 'http://127.0.0.1:18001/v1'}
        policy = SimpleNamespace(effective=lambda authority, secrets: ({'model': model}, model['default']))
        with patch.object(projects, '_settings', return_value=(None, settings)):
            self.assertEqual(projects.route_matches(policy, None), ('symem-test', 18001))
            for key, bad in [('provider', 'openai'), ('default', 'other-model'), ('base_url', 'http://127.0.0.1:99/v1')]:
                good, model[key] = model[key], bad
                with self.assertRaises(AuthorityRefusal):
                    projects.route_matches(policy, None)
                model[key] = good
