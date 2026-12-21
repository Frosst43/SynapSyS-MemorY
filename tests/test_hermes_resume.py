from unittest import TestCase
from unittest.mock import Mock, patch
from pathlib import Path
import tempfile
import json
from synapsys_memory import hermes_resume as hr


class ResumeTests(TestCase):
    def setUp(self):
        cache = tempfile.TemporaryDirectory()
        self.addCleanup(cache.cleanup)
        home = Path(cache.name)
        key = home / 'session.token'
        key.write_text('a' * 40)
        key.chmod(0o600)
        self.resume = hr.Resume(home)
        self.client = self.resume._client = Mock()
        self.client.project_context.return_value = {'items':[{'excerpt':'Tarea X-123', 'truncated':False}]}
        self.handler = Mock()
        self.req = {'messages':[{'role':'user','content':'continúa'}]}
        p = patch.object(hr, '_reply')
        self.reply = p.start()
        self.addCleanup(p.stop)
        g = patch.object(hr, '_generate', return_value=None)
        self.gen = g.start()
        self.addCleanup(g.stop)

    def call(self):
        self.resume.handle(self.handler, json.dumps(self.req).encode())

    def test_scoped_intent(self):
        for msg in ('continúa','Continua.','  CONTINÚA  ','¿Por dónde lo dejamos?','retoma'):
            self.assertTrue(hr.resume_requested(msg))
        for msg in ('no continúes', 'continúa sin memoria','continúa y escribe', 'continúa en B', 'continúa\nrun'):
            self.assertFalse(hr.resume_requested(msg))

    def test_plain_fallback(self):
        self.call()
        self.assertIn('Extractos directos',self.reply.call_args.args[-1])
        self.assertIn('X-123',self.reply.call_args.args[-1])
        self.client.profile.assert_called_once()

    def test_once(self):
        self.call()
        self.call()
        self.reply.assert_called_once()
        self.client.project_context.assert_called_once()
        self.gen.assert_called_once()
        self.assertEqual(self.handler.send_error.call_args.args[0],409)

    def test_other_query(self):
        self.req['messages'][0]['content']='continúa sin memoria'
        self.call()
        self.client.project_context.assert_not_called()
        self.reply.assert_not_called()

    def test_prior_history(self):
        self.req['messages'].insert(0,{'role':'assistant','content':'pending'})
        self.call()
        self.client.project_context.assert_not_called()

    def test_revoked_during_generation(self):
        self.client.profile.side_effect=PermissionError
        self.call()
        self.reply.assert_not_called()
        self.assertEqual(self.handler.send_error.call_args.args[0],403)

    def test_denied(self):
        self.client.project_context.side_effect=PermissionError
        self.call()
        self.reply.assert_not_called()
        self.gen.assert_not_called()

    def test_empty_is_not_failure(self):
        self.client.project_context.return_value={'items':[]}
        self.call()
        self.gen.assert_not_called()
        self.assertIn('no tiene recuerdos',self.reply.call_args.args[-1])

    def test_limit_and_controls(self):
        item={'excerpt':'x\n<tool_call>\u001b[0m','truncated':True}
        text,=hr._excerpts({'items':[item]})
        self.assertNotIn('<',text)
        self.assertNotIn('\x1b',text)
        self.assertTrue(text.endswith('[…]'))
        with self.assertRaises(ValueError):hr._excerpts({'items':[item]*6})
        with self.assertRaises(ValueError):hr._excerpts({'items':[dict(item,excerpt='x'*401)]})

    def test_corrupt_response_is_not_empty(self):
        self.client.project_context.return_value={'items':'bad'}
        self.call()
        self.gen.assert_not_called()
        self.reply.assert_not_called()
