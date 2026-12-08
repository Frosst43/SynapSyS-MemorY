from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from synapsys_memory import hermes_adapter
from synapsys_memory.hermes_guide import set_profile_guide


@unittest.skipUnless(os.name == "posix", "Hermes integration on Linux")
class ProfileGuideTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.profile = Path(tmp.name).resolve()
        self.soul = self.profile / "SOUL.md"
        self.original = "Reglas personales\r\nAuditoría".encode()
        self.soul.write_bytes(self.original)
        self.soul.chmod(0o640)

    def test_opt_in_and_removal_preserve_owner_text_and_mode(self):
        with patch.object(hermes_adapter, "inspect_installation") as inspect, redirect_stdout(io.StringIO()):
            hermes_adapter.main(["install", "--hermes", "checkout"])
            self.assertEqual(self.soul.read_bytes(), self.original)
            hermes_adapter.main(["install", "--hermes", "checkout", "--guide-profile", str(self.profile)])
            inspect.assert_called_with(Path("checkout"), install=True)
            content = self.soul.read_bytes()
            self.assertIn(b"synapsys-memory-hermes register", content)
            self.assertEqual(content.count(b"project-guide:start"), 1)
            self.assertNotIn(b"\n", content.replace(b"\r\n", b""))
            with self.soul.open("ab") as out:
                out.write(b"\r\nOtra regla.")
            self.assertEqual(0, hermes_adapter.main(["guide", "--profile", str(self.profile), "--remove"]))
            self.assertEqual(self.soul.read_bytes(), self.original + b"\r\nOtra regla.")
            self.assertEqual(self.soul.stat().st_mode & 0o777, 0o640)

    def test_concurrent_activation_has_one_block_and_leaves_other_profile_alone(self):
        other = self.profile / "profiles" / "otro"
        other.mkdir(parents=True)
        other_soul = other / "SOUL.md"
        other_soul.write_bytes(b"Otro perfil")
        with ThreadPoolExecutor(2) as pool:
            changes = list(pool.map(lambda _: set_profile_guide(self.profile, enable=True), range(2)))
        self.assertEqual(sorted(changes), [False, True])
        self.assertEqual(self.soul.read_bytes().count(b"project-guide:start"), 1)
        self.assertEqual(other_soul.read_bytes(), b"Otro perfil")
        self.assertTrue(set_profile_guide(self.profile, enable=False))
        self.assertFalse(set_profile_guide(self.profile, enable=False))

    def test_refuses_to_replace_edited_blocks_or_symlinks(self):
        set_profile_guide(self.profile, enable=True)
        edited = self.soul.read_bytes().replace(b"memory_recall", b"nota_personal")
        self.soul.write_bytes(edited)
        for enable in (True, False):
            with self.assertRaises(ValueError):
                set_profile_guide(self.profile, enable=enable)
        target = self.profile / "personal.md"
        self.soul.rename(target)
        self.soul.symlink_to(target)
        with self.assertRaises(OSError):
            set_profile_guide(self.profile, enable=False)
        self.assertEqual(target.read_bytes(), edited)
