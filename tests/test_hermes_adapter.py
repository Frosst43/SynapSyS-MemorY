from contextlib import ExitStack
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from synapsys_memory import hermes_adapter


@unittest.skipUnless(shutil.which("git"), "requires Git")
class GatewayInstallationTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.git("init", "--quiet")
        self.git("config", "user.name", "Integration test")
        self.git("config", "user.email", "test@example.invalid")
        self.entry = self.root / "gateway.py"
        self.entry.write_text("before\n")
        self.git("add", "gateway.py")
        self.git("commit", "-qm", "Synthetic gateway")
        self.entry.write_text("after\n")
        (self.root / "binding.py").write_text("binding\n")
        self.git("add", ".")
        delta = self.git("diff", "--cached", "--full-index")
        self.git("reset", "--hard", "HEAD")
        stack.enter_context(patch.object(hermes_adapter, "HERMES_REVISION",
                                         self.git("rev-parse", "HEAD").decode().strip()))
        stack.enter_context(patch.object(hermes_adapter, "_packaged_patch", return_value=delta))

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.root), *args],
                                       stderr=subprocess.DEVNULL)

    def test_requires_gateway_patch_and_survives_repeat_install(self):
        with self.assertRaises(ValueError):
            hermes_adapter.inspect_installation(self.root)
        hermes_adapter.inspect_installation(self.root, install=True)
        hermes_adapter.inspect_installation(self.root)
        hermes_adapter.inspect_installation(self.root, install=True)
        self.assertEqual(self.entry.read_text(), "after\n")
        self.entry.write_text("later local edit\n")
        for install in (False, True):
            with self.assertRaises(ValueError):
                hermes_adapter.inspect_installation(self.root, install=install)
        self.assertEqual(self.entry.read_text(), "later local edit\n")

    def test_unknown_gateway_revision_blocks_start(self):
        hermes_adapter.inspect_installation(self.root, install=True)
        self.git("commit", "--allow-empty", "-qm", "Simulated Hermes update")
        with self.assertRaises(ValueError):
            hermes_adapter.inspect_installation(self.root)


@unittest.skipUnless(hasattr(__import__("os"), "geteuid"), "Linux project registry")
class WorkspaceRegistryTests(unittest.TestCase):
    def test_owner_registration_preserves_existing_bindings_and_rejects_overlap(self):
        import json
        from concurrent.futures import ThreadPoolExecutor
        from types import SimpleNamespace
        from synapsys_memory.hermes_chat import HermesChatSettings
        with tempfile.TemporaryDirectory() as dirname:
            root = Path(dirname)
            owner, projects = root / "owner", root / "work"
            owner.mkdir(mode=0o700)
            projects.mkdir(mode=0o700)
            paths = [projects / name for name in ("Alfa", "Beta")]
            for workspace in paths:
                workspace.mkdir(mode=0o700)
            policy = owner / "projects.json"
            cfg = SimpleNamespace(policy=policy, admin_socket=owner/"admin", data_socket=owner/"data",
                                  database=owner/"db", admin_key_file=owner/"key", runtime_dir=owner/"run",
                                  hermes_source=owner/"src", hermes_install=owner/"h"/"installs"/"abc",
                                  memory_venv=owner/"venv")
            with patch.object(HermesChatSettings, "from_file") as read_settings:
                read_settings.return_value.checked.return_value = cfg
                def add(path):
                    hermes_adapter.register_project(owner/"settings.json", path.name, path)
                with ThreadPoolExecutor(2) as pool:
                    list(pool.map(add, paths))
                snapshot = policy.read_bytes()
                add(paths[0])
                self.assertEqual(policy.read_bytes(), snapshot)
                self.assertEqual(set(json.loads(snapshot)["projects"]), {"Alfa", "Beta"})
                with self.assertRaises((ValueError, RuntimeError)):
                    hermes_adapter.register_project(owner/"settings.json", "Otro", projects)
                with self.assertRaises(ValueError):
                    hermes_adapter.register_project(owner/"settings.json", "Alfa", paths[1])
                self.assertEqual(policy.read_bytes(), snapshot)
