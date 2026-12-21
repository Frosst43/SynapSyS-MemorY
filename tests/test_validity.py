"""Private databases only. No clients, system services, network or real profiles."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from synapsys_memory import validity, handoff
from synapsys_memory.admin_panel_client import PanelClient
from synapsys_memory.backups import Backups
from synapsys_memory.broker import BrokerClient, BrokerDaemon
from synapsys_memory.store import MemoryConflictError, MemoryStore, read_approved_bodies


class ValidityTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.home / "db"
        self.s = self.enterContext(MemoryStore(self.path, space="lab", project="atlas"))

    def write(self, text, title="Formato", kind="decision", **kw):
        return self.s.remember(text, title=title, kind=kind, **kw)

    def history(self):
        return validity.manage(self.path, "list")["rows"]

    def key(self, uid):
        row = next(r for r in self.history() if r["id"]==uid)
        return dict(space=row["space"], project=row["project"], uid=uid, revision=row["revision"])

    def preview(self, uid):
        key = self.key(uid)
        item = validity.manage(self.path, "detail", **key)
        return dict(key, stamp=item.get("stamp"))

    def choose(self, uid):
        return validity.manage(self.path, "resolve", **self.preview(uid))

    def test_conflict_hidden_everywhere_then_owner_resolves(self):
        a = self.write("naranja")["memory"]["id"]
        b = self.write("violeta", "  FORMATO  ")
        self.assertFalse(b["current"])
        self.assertNotIn("body", b["memory"])
        self.assertEqual(self.s.stats()["count"], 0)
        self.assertIsNone(self.s.get(a))
        self.assertIsNone(self.s.update(a,body="override"))
        self.assertEqual(self.s.recall("naranja"), [])
        self.assertEqual(self.s.list_recent(), [])
        self.assertEqual(self.s.project_context(), {"items":[]})
        def cross():
            return read_approved_bodies(self.path,space="lab",project="atlas",query="naranja",limit=3)
        self.assertEqual(cross(), [])
        self.assertTrue(self.choose(a))
        self.assertEqual(cross(), ["naranja"])
        self.assertEqual(self.s.list_recent()[0]["body"], "naranja")
        self.assertEqual(self.history()[0]["status"], "superseded")
        self.assertEqual(self.s.audit(a)[0]["actor"], "panel-choice")
        self.assertRaises(MemoryConflictError,self.s.forget,a,expected_revision=1)

    def test_dedup_never_promotes_or_leaks_history(self):
        a = self.write("naranja")["memory"]["id"]
        self.assertFalse(self.write("naranja", "FORMATO")["created"])
        b = self.write("violeta")["memory"]["id"]
        self.choose(b)
        for _ in range(3):
            old = self.write("naranja")
            self.assertFalse(old["created"])
            self.assertEqual(old["status"],"superseded")
            self.assertNotIn("naranja", str(old))
        self.assertIsNone(self.s.get(a))
        self.s.forget(b)
        self.assertEqual(self.s.list_recent(), [])
        self.assertRaises(MemoryConflictError,self.choose,a)

    def test_no_implicit_winner_on_delete_or_expiration(self):
        with patch("synapsys_memory.store._now_ms",return_value=1000):
            a = self.write("naranja", ttl_days=1)["memory"]["id"]
            b = self.write("violeta")["memory"]["id"]
            preview = self.preview(b)
        with patch("synapsys_memory.store._now_ms",return_value=86401000):
            self.assertRaises(MemoryConflictError,validity.manage,self.path,"resolve",**preview)
            self.assertRaises(MemoryConflictError,self.choose,a)
            self.assertEqual(self.s.list_recent(), [])
            self.assertEqual({r["status"] for r in self.history()},{"expired","conflict"})
            self.choose(b)
            self.assertEqual(self.s.get(b)["body"],"violeta")
        self.write("nuevo formato")
        validity.manage(self.path,"delete",**self.key(b))
        self.assertEqual(self.s.list_recent(), [])

    def test_choice_preserves_original_expiry(self):
        with patch("synapsys_memory.store._now_ms",return_value=1000):
            a=self.write("naranja",ttl_days=1)["memory"]["id"]
            self.write("violeta")
            self.choose(a)
            self.assertEqual(self.s.get(a)["expires_ms"],86401000)
        with patch("synapsys_memory.store._now_ms",return_value=86401000):
            self.assertEqual(self.s.recall("violeta"),[])
            self.assertEqual(self.s.list_recent(),[])

    def test_racing_alternative_rejects_stale_preview(self):
        a=self.write("naranja")["memory"]["id"]
        self.write("violeta")
        before=self.preview(a)
        self.write("cereza")
        self.assertRaises(MemoryConflictError,validity.manage,self.path,"resolve",**before)
        self.assertEqual(self.s.list_recent(),[])
        self.choose(a)
        self.assertEqual(len(self.s.list_recent()),1)

    def test_kinds_spaces_projects_and_titles_are_independent(self):
        self.write("naranja")
        self.write("violeta")
        self.write("verde", kind="preference")
        self.write("rojo", title="Otra decisión")
        self.write("gris", kind="fact")
        self.write("blanco", kind="fact")
        self.assertEqual(self.s.stats()["count"],4)
        for space,project in [("lab","boreal"),("other","atlas")]:
            with MemoryStore(self.path,space=space,project=project) as other:
                other.remember("naranja",title="Formato",kind="decision")
                self.assertEqual(other.stats()["count"],1)

    def test_two_writers_cannot_silently_win(self):
        def worker(text):
            with MemoryStore(self.path,space="lab",project="atlas") as handle:
                return handle.remember(text,title="Idioma",kind="preference")
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes=list(pool.map(worker,["español","inglés"]))
        self.assertTrue(all(i["created"] for i in outcomes))
        self.assertEqual(len(self.history()),2)
        self.assertFalse(self.s.list_recent())

    def test_archived_fact_not_recalled_or_auto_promoted(self):
        uid=self.write("ejemplo",kind="fact")["memory"]["id"]
        validity.manage(self.path,"archive",uid=uid,space="lab",project="atlas",revision=1)
        self.assertEqual(self.write("ejemplo",kind="fact")["status"],"superseded")
        self.assertFalse(self.s.get(uid))
        self.assertTrue(validity.manage(self.path,"delete",**self.key(uid)))
        self.assertFalse(self.history())

    def test_scoped_backup_restore_is_conservative(self):
        b=Backups(self.path)
        uid=self.write("naranja")["memory"]["id"]
        self.write("violeta")
        name=b.run("create")["created"]
        self.choose(uid)
        undo=b.run("restore",name=name)["undo"]
        self.assertEqual(len(self.history()),2)
        self.assertEqual(self.s.list_recent(),[])
        b.run("restore", name=undo)
        self.assertEqual(self.s.get(uid)["body"],"naranja")
        self.assertEqual(self.history()[0]["status"],"superseded")

    def test_handoff_does_not_fall_back_after_expiry(self):
        with patch("synapsys_memory.store._now_ms",return_value=1000):
            for i,ttl in enumerate((None,1)):
                self.s.remember(json.dumps(dict(decision=str(i),done="dos",next_step="tres")),
                       title=handoff.TITLE,kind="summary",tags=[handoff.TAG],ttl_days=ttl)
            self.assertEqual(len(self.s.list_recent()),1)
        self.assertEqual(self.s.list_recent(),[])
        self.assertEqual(self.s.project_context()["items"],[])

    def test_handoff_restart_deletion_and_admin_authority(self):
        data,admin,key=self.home/"data.sock",self.home/"admin.sock",self.home/"key"
        key.write_text("z"*60)
        key.chmod(0o600)
        owner=PanelClient(self.path,admin,key)
        self.addCleanup(owner.close)
        for phase in range(2):
            with BrokerDaemon(self.path,data,admin,admin_key=key.read_text()):
                self.assertEqual(owner.refresh(),"online")
                token=owner._rpc("grant",session="h",client="test",space="memory-general",
                    project="general",rights="read,write",ttl_seconds=60)["token"]
                client=BrokerClient(data,token)
                self.assertRaises(PermissionError,client._op,"panel_validity",command="list")
                if not phase:
                    a=dict(decision="naranja",done="dos",next_step="tres")
                    handoff.save(client,a)
                    b=handoff.save(client,dict(a,decision="violeta"))
                    self.assertFalse(handoff.save(client,a)["current"])
                    self.assertTrue(owner.forget("memory-general","general",b["id"],1))
                self.assertEqual(handoff.resume(client)["status"],"empty")
                self.assertFalse(client.recall("naranja"))
                self.assertEqual(owner.validity("list")["rows"][0]["status"],"superseded")
