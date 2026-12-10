import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from synapsys_memory import harness


@unittest.skipUnless(os.name == "posix", "Harness owner bridge uses POSIX grants")
class HarnessRegistryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.registry = self.root / "private" / "registry.json"
        self.project = self.root / "Project A"
        self.project.mkdir()
        self.assertEqual(self.run_cli("init", "--socket", str(self.root / "data.sock"),
                                      "--admin-socket", str(self.root / "admin.sock"),
                                      "--admin-key-file", str(self.root / "key")), 0)
        self.assertEqual(self.register(), 0)

    def run_cli(self, command, *args):
        return harness.main([command, "--registry", str(self.registry), *map(str, args)])

    def register(self, rights="read"):
        return self.run_cli("register", "--workspace", self.project, "--space", "team",
                            "--project", "alpha", "--rights", rights)

    def probe(self, path):
        return self.run_cli("probe", "--workspace", path)

    def test_exact_binding_overlaps_and_unrelated(self):
        other = self.root / "Other"
        child = self.project / "child"
        alias = self.root / "alias"
        other.mkdir()
        child.mkdir()
        alias.symlink_to(self.project, target_is_directory=True)
        self.assertEqual([self.probe(p) for p in (self.project, child, self.root, alias, other)],
                         [0, 4, 4, 4, 3])
        self.assertEqual(self.registry.stat().st_mode & 0o777, 0o600)

    def test_directory_replaced_and_rights_cannot_silently_change(self):
        with self.assertRaises(ValueError):
            harness.configure(self.args_for_register("read,write"))
        self.project.rename(self.root / "old")
        self.project.mkdir()
        with self.assertRaises(PermissionError):
            harness.binding_for(harness.load(self.registry), str(self.project))

    def args_for_register(self, rights):
        return SimpleNamespace(command="register", registry=self.registry,
                               workspace=str(self.project), space="team", project="alpha", rights=rights)
