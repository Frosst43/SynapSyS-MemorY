"""Administrative review is displayed and confirmed on the same terminal."""
from argparse import Namespace
from contextlib import redirect_stderr
import io
import os
import unittest
from unittest.mock import Mock, patch

from synapsys_memory import broker_cli


class AdminReviewTests(unittest.TestCase):
    def test_owner_approved_starts_without_a_registry(self):
        with (
            patch.dict(os.environ, {"SYMEM_ADMIN_KEY": "k" * 64}),
            patch.object(broker_cli, "BrokerDaemon") as daemon,
            patch.object(broker_cli.threading, "Event"),
            patch.object(broker_cli.signal, "signal"),
            redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(0, broker_cli.main(["serve", "--cross-query-mode", "owner-approved"]))
        policy = daemon.call_args.kwargs["cross_query_policy"]
        self.assertEqual("owner-approved", policy.mode)
        self.assertTrue(policy.allows("lab", "demo-b", "demo-a"))

    def test_owner_approved_and_registry_are_incompatible(self):
        with patch.object(broker_cli, "BrokerDaemon") as daemon, redirect_stderr(io.StringIO()) as errors:
            with self.assertRaises(SystemExit) as failure:
                broker_cli.main(["serve", "--cross-query-mode", "owner-approved", "--cross-query-policy", "unused"])
        self.assertEqual(2, failure.exception.code)
        self.assertIn("incompatible", errors.getvalue())
        daemon.assert_not_called()

    def test_owner_approved_screen_identifies_scope_and_cross_root_disclosure(self):
        args = Namespace(command="cross-query-approve", request_id="synthetic-id", admin_socket="unused")
        review = dict(state="pending", request_id=args.request_id, policy_mode="owner-approved",
                      space="lab", source_project="demo-a", recipient_project="demo-b",
                      root=None, query="formato", review_digest="test-digest")
        output = io.StringIO()
        with (
            patch.object(broker_cli.sys, "stdin") as reader,
            patch.object(broker_cli.sys, "stdout", Mock(wraps=output)) as writer,
            patch.object(broker_cli.os.path, "sameopenfile", return_value=True),
            patch("builtins.input", return_value=""),
            patch.object(broker_cli, "admin_request", return_value=review) as request,
        ):
            reader.isatty.return_value = writer.isatty.return_value = True
            writer.fileno.return_value = 1
            self.assertEqual(1, broker_cli._cross_command(args, ""))
        request.assert_called_once_with("unused", "", "cross_query_show", request_id=args.request_id)
        screen = output.getvalue()
        self.assertIn("puede cruzar raices", screen)
        self.assertIn('"source_project": "demo-a"', screen)
        self.assertIn('"recipient_project": "demo-b"', screen)
        self.assertIn('"root": null', screen)

    def test_distinct_terminals_refused_before_fetching_review(self):
        args = Namespace(command="cross-query-approve", request_id="unused")
        with (
            patch.object(broker_cli.sys, "stdin") as reader,
            patch.object(broker_cli.sys, "stdout") as writer,
            patch.object(broker_cli.os.path, "sameopenfile", return_value=False) as same_device,
            patch.object(broker_cli, "admin_request") as request,
        ):
            reader.isatty.return_value = writer.isatty.return_value = True
            reader.fileno.return_value = 10
            writer.fileno.return_value = 11
            with self.assertRaises(PermissionError):
                broker_cli._cross_command(args, "")
            same_device.assert_called_once_with(10, 11)
            request.assert_not_called()
