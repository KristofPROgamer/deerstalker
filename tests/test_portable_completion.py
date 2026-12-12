"""Verify that phone staging requires a completed Shell operation."""
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from app import portable_devices as phone
from tests.test_staging import Item


class PortableCompletionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_preallocated_length_without_copy_completion_is_rejected(self):
        target = self.root / "sample.txt"
        item = Item(target.name, bytes(24))

        def unfinished(source, destination, cancelled=None):
            destination.write_bytes(source.data)
            raise phone.PortableDeviceError("Shell did not complete copying the source")

        with patch.object(phone, "_copy_completed", unfinished, create=True):
            with self.assertRaisesRegex(phone.PortableDeviceError, "did not complete"):
                phone._copy_file(item, target)

    @unittest.skipUnless(os.name == "nt", "Windows Shell IFileOperation")
    def test_real_shell_copy_requires_successful_completion(self):
        source = self.root / "original.txt"
        source.write_bytes(b"synthetic Shell source\n")
        dest = self.root / "stage"
        dest.mkdir()
        item = Item(source.name, source.read_bytes())
        item.Path = str(source)
        copied = phone._copy_file(item, dest / "renamed.txt")
        self.assertEqual(copied.read_bytes(), source.read_bytes())
        self.assertEqual(copied.name, "renamed.txt")
        cancelled = threading.Event()
        cancelled.set()
        with self.assertRaisesRegex(phone.PortableDeviceError, "cancelled"):
            phone._copy_file(item, dest / "cancelled.txt", cancelled)
        self.assertFalse((dest / "cancelled.txt").exists())
