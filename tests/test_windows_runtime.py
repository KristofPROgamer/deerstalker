"""Verify that the batch launcher refuses ordinary, unqualified environments."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.name == "nt", "Windows batch and DLL validation")
class WindowsRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.checkout = Path(self.enterContext(tempfile.TemporaryDirectory()))
        shutil.copyfile(ROOT / "starter.bat", self.checkout / "starter.bat")
        (self.checkout / "tools").mkdir()
        shutil.copyfile(ROOT / "tools/prepare_windows_runtime.py",
                        self.checkout / "tools/prepare_windows_runtime.py")
        (self.checkout / ".env.example").write_text("", encoding="utf-8")
        (self.checkout / "main.py").write_text(
            "from pathlib import Path\nPath('desktop-ran').touch()\n", encoding="utf-8"
        )

    def make_venv(self, relative):
        subprocess.run(
            [sys.executable, "-I", "-B", "-m", "venv", "--without-pip", self.checkout / relative],
            timeout=30, check=True, capture_output=True,
        )

    def check_runtime(self):
        return subprocess.run(
            [os.environ["COMSPEC"], "/d", "/c", "starter.bat", "--check-runtime"],
            cwd=self.checkout, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30,
        )

    def test_check_refuses_an_unqualified_fallback_venv(self):
        self.make_venv(".venv")
        result = self.check_runtime()
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.checkout / "desktop-ran").exists())

    def test_check_refuses_a_venv_without_the_private_runtime_base(self):
        self.make_venv(".runtime/venv")
        result = self.check_runtime()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("prepared private runtime", result.stderr)
        self.assertFalse((self.checkout / "desktop-ran").exists())
