"""Exercise the owner UI against a private in-memory double, including real Qt dialogs."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

QT = importlib.util.find_spec('PySide6') is not None
if QT:
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QMessageBox
    from synapsys_memory.admin_panel import AdminPanel
from synapsys_memory.store import MemoryConflictError


def _memory(project, index=0):
    return dict(space='prueba', project=project, id=f'{project}-{index}', title=f'Nota {index:02} de {project}',
                body=f'Contenido {index:02} para {project}', revision=2, updated_ms=123456000,
                created_ms=123400000, expires_ms=None, kind='fact', source='fixture', tags=['local'], importance=3)


class FakeClient:
    def __init__(self):
        self.mode = 'online'
        self.error = ''
        self.rows = [_memory('a', i) for i in range(32)] + [_memory('b')]
        self.request = dict(request_id='synthetic-request-id', state='pending', session='demo-session',
                            peer_uid=1000, client='fixture', space='prueba', source_project='a',
                            recipient_project='b', policy_mode='owner-approved', root=None,
                            query='  <b>texto</b>\n\x1b\u202e  ', limit=2, max_bytes=1024, expires_at=1_900_000_000)
        self.digest = 'fixture-digest'
        self.actions = []
        self.closed = False

    def refresh(self):
        return self.mode

    def projects(self, offset, limit):
        return [dict(space='prueba', project=p, count=sum(r['project'] == p for r in self.rows)) for p in ('a', 'b')][offset:offset+limit]

    def memories(self, space, project, query, offset, limit):
        return [dict(row, preview=row['body']) for row in self.rows
                if row['space'] == space and row['project'] == project and query in row['body']][offset:offset+limit]

    def get(self, space, project, uid):
        return next((row.copy() for row in self.rows if (row['space'], row['project'], row['id']) == (space, project, uid)), None)

    def forget(self, space, project, uid, expected_revision):
        self.actions.append(('forget', space, project, uid, expected_revision))
        row = next(r for r in self.rows if r['id'] == uid)
        if row['revision'] != expected_revision:
            raise MemoryConflictError('revision')
        self.rows.remove(row)
        return True

    def requests(self):
        return [self.request.copy()] if self.request else []

    def review(self, request_id):
        return dict(self.request, review_digest=self.digest)

    def approve(self, request_id, review_digest, destinations=None, show_origin_labels=False):
        if destinations is None:
            self.actions.append(('approve', request_id, review_digest))
        else:
            self.actions.append(('approve', request_id, review_digest,
                                 destinations, show_origin_labels))
        self.request['state'] = 'approved'

    def cancel(self, request_id):
        self.actions.append(('cancel', request_id))
        self.request = None

    def deny(self, request_id):
        self.actions.append(('deny', request_id))
        self.request = None

    def close(self):
        self.closed = True


@unittest.skipUnless(QT, 'requiere el extra panel (PySide6-Essentials)')
class AdminPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(['panel-test'])
        cls.was_quit_on_close = cls.app.quitOnLastWindowClosed()
        cls.app.setQuitOnLastWindowClosed(False)

    @classmethod
    def tearDownClass(cls):
        cls.app.setQuitOnLastWindowClosed(cls.was_quit_on_close)

    def wait(self, condition):
        until = time.monotonic() + 4
        while time.monotonic() < until:
            self.app.processEvents()
            if condition():
                return
            time.sleep(.005)
        self.fail('La interfaz no llegó al estado esperado')

    def setUp(self):
        self.client = FakeClient()
        self.panel = AdminPanel(lambda: self.client, poll_ms=0)
        self.panel.show()
        self.addCleanup(self.close_panel)
        self.wait(lambda: self.panel.memory_list.count() == 30)

    def close_panel(self):
        self.panel.close()
        self.wait(lambda: self.client.closed and not self.panel._thread.isRunning())
        self.app.processEvents()

    def test_validity_refresh_does_not_request_a_stale_alternative(self):
        rows = [dict(_memory('a', i), status='conflict') for i in range(2)]
        calls = []

        def history(command, **args):
            calls.append(command)
            if command == 'list':
                return dict(rows=rows.copy(), more=False)
            if command == 'resolve':
                rows.pop(0)
                rows[0]['status'] = 'superseded'
                return True
            return dict(status=rows[0]['status'], body='ejemplo', source='fixture',
                        stamp='example', others=1)

        self.client.validity = history
        tab = self.panel.validity
        self.panel.tabs.setCurrentWidget(tab)
        self.wait(lambda: tab.resolve.isEnabled())
        with patch.object(self.panel, '_confirm', return_value=True):
            tab.resolve.click()
        self.wait(lambda: tab.detail and tab.detail['status'] == 'superseded')
        self.assertEqual(calls, ['list', 'detail', 'resolve', 'list', 'detail'])
        self.assertEqual(tab.listing.count(), 1)
        self.assertFalse(tab.resolve.isEnabled())

    def select_record(self):
        self.panel.memory_list.setCurrentRow(0)
        self.wait(lambda: self.panel._record is not None)

    def select_request(self):
        self.panel.tabs.setCurrentIndex(1)
        self.wait(lambda: self.panel.request_list.count() == 1)
        self.panel.request_list.setCurrentRow(0)
        self.wait(lambda: self.panel._review is not None)

    def test_guide_button_activates_and_removes_only_in_selected_profile(self):
        from PySide6.QtWidgets import QPushButton
        from synapsys_memory.hermes_guide_dialog import HermesGuideDialog
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            other = root / 'profiles' / 'auditoria'
            other.mkdir(parents=True)
            for profile in (root, other):
                (profile / 'SOUL.md').write_bytes(b'Mi perfil')
            changes = []
            def interact(dialog):
                dialog.profiles.setCurrentIndex(dialog.profiles.findData(str(other)))
                dialog.enable.click()
                changes.append((other / 'SOUL.md').read_bytes())
                dialog.disable.click()
                changes.append((other / 'SOUL.md').read_bytes())
            with patch.dict(os.environ, HERMES_HOME=str(root)), patch.object(HermesGuideDialog, 'exec', interact):
                self.panel.findChild(QPushButton, 'hermesGuide').click()
            self.assertEqual(len(changes), 2)
            self.assertIn(b'synapsys-memory-hermes register', changes[0])
            self.assertEqual(changes[1], b'Mi perfil')
            self.assertEqual((root / 'SOUL.md').read_bytes(), b'Mi perfil')
            self.assertFalse(self.client.actions)

    def test_project_paging_search_and_detail(self):
        self.select_record()
        self.assertIn('Contenido 00 para a', self.panel.memory_detail.toPlainText())
        self.panel.next.click()
        self.wait(lambda: self.panel.memory_list.count() == 2)
        self.assertIsNone(self.panel._record)
        self.panel.search.setText('Contenido 09')
        self.wait(lambda: self.panel.memory_list.count() == 1)
        self.assertIn('Nota 09', self.panel.memory_list.item(0).text())
        self.select_record()
        self.panel.projects.setCurrentIndex(1)
        self.assertIsNone(self.panel._record)
        self.assertFalse(self.panel.delete.isEnabled())
        self.panel.search.clear()
        self.wait(lambda: self.panel.memory_list.count() == 1)
        self.select_record()
        self.assertIn('Contenido 00 para b', self.panel.memory_detail.toPlainText())

    def test_delete_cancel_is_default_and_conflict_requires_new_selection(self):
        self.select_record()
        observed = {}
        def dismiss():
            box = self.app.activeModalWidget()
            if isinstance(box, QMessageBox):
                observed['text'] = box.text()
                observed['default'] = box.defaultButton().text()
                box.defaultButton().click()
        QTimer.singleShot(0, dismiss)
        self.panel.delete.click()
        self.assertEqual('Cancelar', observed['default'])
        self.assertIn('Nota 00 de a', observed['text'])
        self.assertIn('de a', observed['text'])
        self.assertEqual([], self.client.actions)
        self.client.rows[0]['revision'] = 3
        with patch.object(self.panel, '_confirm', return_value=True):
            self.panel.delete.click()
        self.wait(lambda: not self.panel._busy and len(self.client.actions) == 1 and self.panel.memory_list.count() == 30)
        self.assertEqual(('forget', 'prueba', 'a', 'a-0', 2), self.client.actions[0])
        self.assertFalse(self.panel.delete.isEnabled())
        self.assertIn('cambió', self.panel.notice.text())

    def test_manual_refresh_discards_an_earlier_request_list_before_selection(self):
        self.select_request()
        self.panel._send('requests')
        previous = self.panel._latest['requests']
        self.panel._refresh()
        self.panel._done(previous, 'requests', [self.client.request], '')
        self.assertEqual(self.panel.request_list.count(), 0)
        self.assertFalse(self.panel.approve.isEnabled())
        self.select_request()
        self.assertEqual(self.panel._review['request_id'], self.client.request['request_id'])

    def test_review_escapes_question_and_uses_digest_from_display(self):
        self.select_request()
        question = self.client.request['query']
        review = self.panel.request_detail.toPlainText()
        self.assertIn(json.dumps(question, ensure_ascii=True), review)
        self.assertNotIn('\x1b', review)
        self.assertNotIn('\u202e', review)
        self.assertIn('puede cruzar raíces', review)
        self.client.digest = 'different-later'
        with patch.object(self.panel, '_confirm', return_value=True):
            self.panel.approve.click()
        self.wait(lambda: self.client.actions == [('approve', 'synthetic-request-id', 'fixture-digest')]
                  and self.panel.request_list.count() == 1 and not self.panel._busy)
        self.select_request()
        self.assertFalse(self.panel.approve.isEnabled())
        self.assertFalse(self.panel.deny.isEnabled())
        with patch.object(self.panel, '_confirm', return_value=True):
            self.panel.cancel.click()
        self.wait(lambda: self.client.actions[-1] == ('cancel', 'synthetic-request-id') and not self.panel._busy)

    def test_multi_request_asks_destinations_and_labels_before_approving(self):
        from synapsys_memory.admin_panel import _MultiDestinationDialog
        self.client.request = dict(request_id='multi-request', state='pending',
                                   session='demo-session', peer_uid=1000, client='fixture',
                                   space='prueba', recipient_project='b',
                                   policy_mode='owner-approved', root=None,
                                   query='¿qué formato?', limit=3, max_bytes=4096,
                                   expires_at=1_900_000_000, kind='multi', suggestions=['a'],
                                   destinations=None, show_origin_labels=False,
                                   candidate_projects=['a', 'c'])
        self.select_request()
        self.assertIn('Varios destinos', self.panel.request_list.item(0).text())
        review = self.panel.request_detail.toPlainText()
        self.assertIn('Consulta a varios destinos', review)
        self.assertIn('Sugerencias del agente', review)
        self.assertIn('Candidatos del espacio', review)
        self.assertIn('a, c', review)
        # Volver en el diálogo de destinos no aprueba ni pregunta la confirmación.
        with patch.object(_MultiDestinationDialog, 'choice', return_value=None), \
             patch.object(self.panel, '_confirm', return_value=True) as confirm:
            self.panel.approve.click()
        self.assertEqual([], self.client.actions)
        confirm.assert_not_called()
        with patch.object(_MultiDestinationDialog, 'choice',
                          return_value=(['a', 'c'], True)), \
             patch.object(self.panel, '_confirm', return_value=True) as confirm:
            self.panel.approve.click()
        self.assertIn('Destinos elegidos', confirm.call_args[0][1])
        self.wait(lambda: self.client.actions and not self.panel._busy)
        self.assertEqual(('approve', 'multi-request', 'fixture-digest', ['a', 'c'], True),
                         self.client.actions[0])

    def test_multi_dialog_prechecks_suggestions_and_requires_a_choice(self):
        from PySide6.QtWidgets import QDialog
        from synapsys_memory.admin_panel import _MultiDestinationDialog
        dialog = _MultiDestinationDialog(self.panel, ['a', 'b', 'c'], ['b'])
        self.assertTrue(dialog.boxes['b'].isChecked())
        self.assertFalse(dialog.boxes['a'].isChecked())

        def accept_with():
            dialog.boxes['a'].setChecked(True)
            return QDialog.DialogCode.Accepted

        with patch.object(dialog, 'exec', accept_with):
            self.assertEqual((['a', 'b'], False), dialog.choice())
        empty = _MultiDestinationDialog(self.panel, [], [])
        self.assertEqual({}, empty.boxes)
        with patch.object(empty, 'exec', lambda: QDialog.DialogCode.Accepted):
            self.assertIsNone(empty.choice())

    def test_offline_transition_hides_requests_and_errors_clear_content(self):
        self.select_request()
        self.client.mode = 'offline'
        self.panel._poll_status()
        self.wait(lambda: self.panel.mode == 'offline' and self.panel.memory_list.count() == 30)
        self.assertFalse(self.panel.tabs.isTabEnabled(1))
        self.assertFalse(self.panel.approve.isEnabled())
        self.assertTrue(self.panel.start_button.isHidden())
        self.select_record()
        self.assertFalse(self.panel.delete.isEnabled())
        self.assertIn('Contenido 00', self.panel.memory_detail.toPlainText())
        self.client.mode = 'error'
        self.client.error = 'No disponible'
        self.panel._poll_status()
        self.wait(lambda: self.panel.mode == 'error')
        self.assertEqual('', self.panel.memory_detail.toPlainText())
        self.assertEqual(0, self.panel.projects.count())
        self.client.mode = 'online'
        self.panel._poll_status()
        self.wait(lambda: self.panel.mode == 'online' and self.panel.memory_list.count() == 30)
        self.assertTrue(self.panel.tabs.isTabEnabled(1))
        self.assertEqual([], self.client.actions)

    def test_service_start_only_after_explicit_confirmation(self):
        self.panel.allow_start = True
        self.client.mode = 'offline'
        with patch('synapsys_memory.admin_panel.QProcess') as process:
            self.panel._poll_status()
            self.wait(lambda: self.panel.mode == 'offline')
            self.assertTrue(self.panel.start_button.isVisible())
            process.assert_not_called()
            with patch.object(self.panel, '_confirm', return_value=False):
                self.panel.start_button.click()
            process.assert_not_called()
            with patch.object(self.panel, '_confirm', return_value=True):
                self.panel.start_button.click()
            process.return_value.start.assert_called_once_with(
                '/usr/bin/systemctl', ['--user', 'start', 'synapsys-memory-broker.service'])
