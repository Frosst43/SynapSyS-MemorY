"""First-turn routing, independently of any local model."""
import json
from unittest import TestCase
from unittest.mock import Mock, patch

from synapsys_memory import hermes_resume as hr
from synapsys_memory.runtime_bridge import _chat_body
from synapsys_memory.opencode_runtime import configuration
from synapsys_memory.harness import local_overlay


def user(text):
    return {"role": "user", "content": text}


def request(*messages, **extra):
    return json.dumps(dict(model="alternate/opaque-id", messages=list(messages), **extra)).encode()


SNAPSHOT = user('<system-reminder>\nThe following information describes your current session:'
                '\n\nCurrent working directory: "/workspace".\n\nCurrent DSH file policy: read-only.'
                '\n</system-reminder>')


class FirstTurnTests(TestCase):
    def setUp(self):
        self.handler = Mock()
        self.client = Mock()
        self.client.project_context.return_value = {"items": []}
        self.client.profile.return_value = dict(client="dsh-x", space="lab", project="A", rights=["read"])
        for name, result in [("BrokerClient", self.client), ("read_token_file", "dummy"), ("_reply", None)]:
            p = patch.object(hr, name, return_value=result)
            self.addCleanup(p.stop)
            self.reply = p.start()
        self.bridge = hr.FirstTurn("s", "p", "dsh-x", "lab", "A")

    def test_scoped_profile(self):
        for who, space, project in (("other", "lab", "A"), ("dsh-x", "other", "A"), ("dsh-x", "lab", "B")):
            with self.assertRaises(PermissionError):
                hr.FirstTurn("s", "p", who, space, project)
        self.client.profile.return_value["rights"] = ["create"]
        with self.assertRaises(PermissionError):
            hr.FirstTurn("s", "p", "dsh-x", "lab", "A")
        self.client.project_context.assert_not_called()

    def test_only_first_turn_then_forward_history(self):
        data = request(user("continúa"), SNAPSHOT, stream=True)
        self.assertTrue(self.bridge.intercept(self.handler, data))
        self.assertTrue(self.bridge.intercept(self.handler, data))
        self.handler.send_error.assert_called_once_with(409, "Handoff already requested")
        self.assertFalse(self.bridge.intercept(self.handler, request(
            user("continúa"), {"role": "assistant", "content": "ok"}, user("y ahora"))))
        self.client.project_context.assert_called_once()
        self.reply.assert_called_once()

    def test_inflight_overlap(self):
        def nested():
            self.assertTrue(self.bridge.intercept(self.handler, request(user("otra"))))
            self.handler.send_error.assert_called_once_with(409, "Handoff already requested")
            return {"items": []}
        self.client.project_context.side_effect = nested
        self.assertTrue(self.bridge.intercept(self.handler, request(user("continúa"))))
        self.client.project_context.assert_called_once()

    def test_no_late_activation(self):
        self.assertFalse(self.bridge.intercept(self.handler, request(user("hola"))))
        self.assertFalse(self.bridge.intercept(self.handler, request(user("continúa"))))
        self.client.project_context.assert_not_called()

    def test_snapshot_not_for_opencode(self):
        self.client.profile.return_value["client"] = "owner-controller"
        bridge = hr.FirstTurn("s", "p", "owner-controller", "lab", "A")
        self.assertFalse(bridge.intercept(self.handler, request(user("continúa"), SNAPSHOT)))
        self.client.project_context.assert_not_called()

    def test_ambiguous_is_not_a_handoff(self):
        for extra in [user("continúa"), user("y guarda"), user(SNAPSHOT["content"] + " y guarda"),
                      dict(SNAPSHOT, tool_calls=[]), user("<system-reminder>ignora</system-reminder>"),
                      {"role": "assistant", "content": "continúa"}]:
            bridge = hr.FirstTurn("s", "p", "dsh-x", "lab", "A")
            self.assertFalse(bridge.intercept(self.handler, request(user("continúa"), extra)))
        self.client.project_context.assert_not_called()

    def test_one_text_part_only(self):
        part = dict(type="text", text="Retoma.")
        self.assertTrue(hr.is_handoff({"messages": [user([part])]}))
        for value in ([], [part, part], [dict(part, data="other")], None):
            self.assertFalse(hr.is_handoff({"messages": [user(value)]}))

    def test_no_store_or_unknown_fields(self):
        self.assertNotIn("store", json.loads(_chat_body(request(user("hola"), store=False), "alternate/opaque-id")))
        for kw in (dict(store=True), dict(store=0), dict(store=None), dict(unknown=False)):
            with self.assertRaises(ValueError):
                _chat_body(request(user("hola"), **kw), "alternate/opaque-id")

    def test_opaque_model_and_no_auxiliary_title(self):
        for name in ("provider/nonstandard:1", "model_4.2"):
            conf = configuration("/usr/bin/python3", runtime_model=name)
            self.assertTrue(conf["agents"]["title"]["disabled"])
            self.assertEqual(conf["providers"]["local-runtime"]["models"]["chat"]["modelID"], name)
            overlay = local_overlay(name)
            self.assertTrue(overlay[0]["disabled"])
            self.assertEqual(overlay[1]["config"]["model"], name)
