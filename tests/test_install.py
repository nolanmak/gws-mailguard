import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BEGIN = "# >>> gws-mailguard >>>"


@unittest.skipUnless(shutil.which("bash"), "needs bash")
class InstallTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        (self.home / ".bashrc").write_text('case $- in *i*) ;; *) return;; esac\nexport FOO=1\n')
        (self.home / ".zshrc").write_text("export BAR=1\n")
        self.env = {
            "HOME": str(self.home),
            "PATH": os.environ.get("PATH", ""),
            "SHELL": "/bin/bash",
        }

    def tearDown(self):
        self.tmp.cleanup()

    def run_install(self, *args):
        return subprocess.run(
            ["bash", str(ROOT / "install.sh"), *args],
            env=self.env, capture_output=True, text=True, timeout=60,
        )

    def count(self, name):
        p = self.home / name
        return p.read_text().count(BEGIN) if p.exists() else 0

    def test_install_copies_shim_and_adds_path_blocks(self):
        p = self.run_install()
        self.assertEqual(p.returncode, 0, p.stderr)
        dest = self.home / ".local/share/gws-mailguard"
        self.assertTrue(os.access(dest / "bin/gws", os.X_OK))
        self.assertTrue((dest / "gws_mailguard.py").exists())
        self.assertEqual(self.count(".zshenv"), 1)
        self.assertEqual(self.count(".zshrc"), 1)
        self.assertEqual(self.count(".bashrc"), 2)  # top and end
        self.assertTrue((self.home / ".bashrc").read_text().startswith(BEGIN))
        self.assertIn("export FOO=1", (self.home / ".bashrc").read_text())
        self.assertEqual(self.count(".profile"), 0)  # not created when absent

    def test_install_records_real_gws(self):
        fake_dir = self.home / "npm-bin"
        fake_dir.mkdir()
        fake = fake_dir / "gws"
        fake.write_text("#!/bin/sh\necho fake\n")
        fake.chmod(0o755)
        env = dict(self.env)
        env["PATH"] = str(fake_dir) + os.pathsep + env["PATH"]
        p = subprocess.run(
            ["bash", str(ROOT / "install.sh")], env=env, capture_output=True, text=True, timeout=60
        )
        self.assertEqual(p.returncode, 0, p.stderr)
        record = self.home / ".local/share/gws-mailguard/real-gws"
        self.assertEqual(record.read_text().strip(), str(fake))
        self.assertNotIn("could not run the real gws", p.stderr)

    def test_install_is_idempotent(self):
        self.run_install()
        self.run_install()
        self.assertEqual(self.count(".zshenv"), 1)
        self.assertEqual(self.count(".zshrc"), 1)
        self.assertEqual(self.count(".bashrc"), 2)

    def test_non_interactive_bash_gets_shim_first(self):
        self.run_install()
        p = subprocess.run(
            ["bash", "-c", "source ~/.bashrc; echo $PATH"],
            env=self.env, capture_output=True, text=True,
        )
        first = p.stdout.strip().split(":")[0]
        self.assertEqual(first, str(self.home / ".local/share/gws-mailguard/bin"))

    def test_block_moves_shim_to_front_without_duplicates(self):
        self.run_install()
        shim = str(self.home / ".local/share/gws-mailguard/bin")
        env = dict(self.env)
        env["PATH"] = "/usr/bin:" + shim + ":/bin"
        p = subprocess.run(
            ["bash", "-c", "source ~/.zshenv; echo $PATH"],
            env=env, capture_output=True, text=True,
        )
        self.assertEqual(p.stdout.strip(), shim + ":/usr/bin:/bin")

    def test_uninstall_removes_everything(self):
        self.run_install()
        p = self.run_install("--uninstall")
        self.assertEqual(p.returncode, 0, p.stderr)
        for name in (".zshenv", ".zshrc", ".bashrc"):
            self.assertEqual(self.count(name), 0, name)
        self.assertIn("export FOO=1", (self.home / ".bashrc").read_text())
        self.assertFalse((self.home / ".local/share/gws-mailguard").exists())


if __name__ == "__main__":
    unittest.main()
