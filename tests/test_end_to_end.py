"""Offline integration coverage for the complete Deerstalker scan flow.

The test deliberately uses a deterministic model stub: it validates the real
scanner, archive expansion, extractors, both analysis passes, SQLite storage,
output copying/reporting, API static mount, and local Uvicorn readiness
without requiring Ollama or a desktop GUI in CI.
"""

from __future__ import annotations

import base64
import io
import json
import socket
import sys
import tempfile
import time
import types
import urllib.parse
import urllib.request
import unittest
import zipfile
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import main
from app import api, portable_devices
from app.config import Settings
from app.pipeline.orchestrator import Orchestrator


class FixedModel:
    """Small duck-typed Ollama replacement for deterministic integration tests."""

    def __init__(self) -> None:
        self.vision_calls = []

    @staticmethod
    def _result(evidence: dict | None) -> dict[str, object]:
        return {
            "relation": "supports" if evidence else "absent",
            "evidence": evidence or {},
            "relevance_score": 0.92 if evidence else 0.0,
            "tags": ["integration-fixture"],
            "summary": "Fixture identified by the integration test model.",
            "reasoning": "The supplied fixture contains the test marker." if evidence else "No test marker.",
            "flagged_interesting": False,
        }

    def generate_text(self, system: str, prompt: str, json_mode: bool = True, model: str | None = None) -> dict[str, object]:
        for marker in ("local investigation note", "Deerstalker fixture", "Deerstalker DOCX fixture",
                       "top-level archive clue", "nested archive clue"):
            if marker in prompt:
                return self._result({"quote": marker})
        return self._result(None)

    def generate_vision(
        self,
        system: str,
        prompt: str,
        images_b64: list[str],
        json_mode: bool = True,
        model: str | None = None,
    ) -> dict[str, object]:
        for encoded in images_b64:
            with Image.open(io.BytesIO(base64.b64decode(encoded, validate=True))) as image:
                image.load()
                self.vision_calls.append((model, image.format, image.size))
        return self._result({"image": 1, "box": [0, 0, 1, 1]})


class _EventList(list):
    def __iadd__(self, callback: object):
        self.append(callback)
        return self


class _FakeWindow:
    def __init__(self) -> None:
        self.events = types.SimpleNamespace(closed=_EventList())


class _FakeWebview:
    def __init__(self) -> None:
        self.window = _FakeWindow()
        self.title: str | None = None
        self.url: str | None = None
        self.started = False

    def create_window(self, title: str, url: str, **_kwargs: object) -> _FakeWindow:
        self.title = title
        self.url = url
        return self.window

    def start(self) -> None:
        self.started = True


def _write_minimal_pdf(path: Path) -> None:
    """Create a standards-shaped single-page PDF without a fixture dependency."""
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length 48 >>\nstream\nBT /F1 12 Tf 30 120 Td (Deerstalker fixture) Tj ET\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    document = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for number, object_body in enumerate(objects, start=1):
        offsets.append(len(document))
        document.extend(f"{number} 0 obj\n".encode("ascii"))
        document.extend(object_body)
        document.extend(b"\nendobj\n")
    xref_offset = len(document)
    document.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    document.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        document.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    document.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode("ascii")
    )
    path.write_bytes(document)


def _write_minimal_docx(path: Path) -> None:
    """Create the smallest useful DOCX package using only the stdlib."""
    content_types = """<?xml version=\"1.0\" encoding=\"UTF-8\"?>
<Types xmlns=\"http://schemas.openxmlformats.org/package/2006/content-types\">
  <Default Extension=\"rels\" ContentType=\"application/vnd.openxmlformats-package.relationships+xml\"/>
  <Default Extension=\"xml\" ContentType=\"application/xml\"/>
  <Override PartName=\"/word/document.xml\" ContentType=\"application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml\"/>
</Types>"""
    relationships = """<?xml version=\"1.0\" encoding=\"UTF-8\"?>
<Relationships xmlns=\"http://schemas.openxmlformats.org/package/2006/relationships\">
  <Relationship Id=\"rId1\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument\" Target=\"word/document.xml\"/>
</Relationships>"""
    document = """<?xml version=\"1.0\" encoding=\"UTF-8\"?>
<w:document xmlns:w=\"http://schemas.openxmlformats.org/wordprocessingml/2006/main\">
  <w:body><w:p><w:r><w:t>Deerstalker DOCX fixture</w:t></w:r></w:p><w:sectPr/></w:body>
</w:document>"""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", relationships)
        archive.writestr("word/document.xml", document)


def build_test_assets(asset_dir: Path) -> None:
    """Create the mixed fixture set described by the Segment 17 contract."""
    asset_dir.mkdir(exist_ok=True)
    (asset_dir / "case_notes.txt").write_text("A short local investigation note.", encoding="utf-8")
    Image.new("RGB", (19, 13), (35, 75, 120)).save(asset_dir / "sample_image.png")
    _write_minimal_pdf(asset_dir / "sample_document.pdf")
    _write_minimal_docx(asset_dir / "sample_document.docx")
    (asset_dir / "unknown.evidence").write_bytes(b"\x00\x01unknown fixture bytes")
    (asset_dir / "empty_file.dat").write_bytes(b"")
    nested_zip = asset_dir / "nested_case.zip"
    with zipfile.ZipFile(nested_zip, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("nested_note.txt", "A nested archive clue.")
    with zipfile.ZipFile(asset_dir / "case_bundle.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("archive_note.txt", "A top-level archive clue.")
        archive.write(nested_zip, arcname="nested_case.zip")
    nested_zip.unlink(missing_ok=True)


class EndToEndTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.asset_dir = Path(cls.enterClassContext(tempfile.TemporaryDirectory())) / "inputs"
        build_test_assets(cls.asset_dir)
        cls.enterClassContext(patch.object(api.scanner, "list_roots", return_value=[]))

    def test_complete_scan_produces_report(self) -> None:
        expected_assets = {
            "case_notes.txt",
            "sample_image.png",
            "sample_document.pdf",
            "sample_document.docx",
            "case_bundle.zip",
            "unknown.evidence",
            "empty_file.dat",
        }
        self.assertTrue(expected_assets.issubset({path.name for path in self.asset_dir.iterdir()}))

        with tempfile.TemporaryDirectory(prefix="deerstalker-e2e-") as temporary_directory:
            settings = Settings(
                ollama_host="http://127.0.0.1:11434",
                ollama_model="test-vision-model",
                ollama_fast_model="fast-fixture",
                ollama_detailed_model="detailed-fixture",
                ollama_timeout_seconds=5,
                ollama_max_concurrency=1,
                app_data_dir=temporary_directory,
                max_archive_depth=3,
                max_archive_total_mb=50,
                max_file_read_mb=2,
                app_port=8731,
            )
            model = FixedModel()
            orchestrator = Orchestrator(client=model)
            job = orchestrator.start_job(
                roots=[str(self.asset_dir)],
                intent_ids=["work_docs", "interesting"],
                custom_query=None,
                settings=settings,
            )

            deadline = time.monotonic() + 30.0
            progress = orchestrator.get_progress(job.id)
            while progress["status"] not in {"done", "complete_with_gaps", "error", "cancelled", "failed"} and time.monotonic() < deadline:
                time.sleep(0.05)
                progress = orchestrator.get_progress(job.id)

            self.assertIn(progress["status"], {"done", "complete_with_gaps"}, progress)
            self.assertGreaterEqual(progress["counts"]["total"], len(expected_assets))
            self.assertGreater(progress["counts"]["matched"], 0)
            for pass_model in ("fast-fixture", "detailed-fixture"):
                self.assertIn((pass_model, "JPEG", (19, 13)), model.vision_calls)
            report_path = Path(progress["report_path"])
            self.assertTrue(report_path.is_file())
            matches = json.loads(report_path.with_name("results.json").read_text(encoding="utf-8"))["matches"]
            expected = {p.name: p.read_bytes() for p in self.asset_dir.iterdir() if p.suffix in {".txt", ".pdf", ".docx", ".png"}}
            expected.update({"archive_note.txt": b"A top-level archive clue.", "nested_note.txt": b"A nested archive clue."})
            found = set()
            for match in matches:
                name = Path(match["file"]["display_path"]).name
                self.assertIsNone(match["copy_error"])
                self.assertEqual(Path(match["copied_path"]).read_bytes(), expected[name], name)
                found.add(name)
            self.assertEqual(found, set(expected))
            self.assertIn("Deerstalker Investigation Report", report_path.read_text(encoding="utf-8"))

    def test_local_backend_reaches_readiness_endpoint(self) -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as socket_probe:
            socket_probe.bind(("127.0.0.1", 0))
            port = socket_probe.getsockname()[1]
        settings = replace(
            Settings.load(env_file=None),
            app_port=port,
        )
        server, thread = main.start_backend(settings)
        try:
            self.assertTrue(main.wait_for_backend(port, timeout_seconds=10.0))
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2.0) as response:
                self.assertEqual(response.status, 200)
                self.assertIn(b"DEERSTALKER", response.read())
        finally:
            main.stop_backend(server, thread)

    def test_desktop_shell_opens_local_url_and_stops_cleanly(self) -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as socket_probe:
            socket_probe.bind(("127.0.0.1", 0))
            port = socket_probe.getsockname()[1]
        settings = replace(Settings.load(env_file=None), app_port=port)
        fake_webview = _FakeWebview()
        with patch.object(main, "get_settings", return_value=settings), patch.dict(
            sys.modules, {"webview": fake_webview}
        ):
            main.run()

        self.assertTrue(fake_webview.started)
        self.assertEqual(fake_webview.title, "Deerstalker - Local File Investigation")
        url = urllib.parse.urlsplit(fake_webview.url)
        self.assertEqual(url.hostname, "127.0.0.1")
        self.assertTrue(url.fragment.startswith("session="))
        self.assertEqual((url.scheme, url.port), ("http", port))
        self.assertEqual(len(fake_webview.window.events.closed), 1)

    def test_native_folder_picker_route_returns_a_scan_root(self) -> None:
        with patch.object(api, "_choose_local_folder", return_value=str(self.asset_dir)):
            selected = api.choose_folder()
        self.assertTrue(selected["selected"])
        self.assertEqual(Path(selected["root"]["path"]), self.asset_dir.resolve())
        self.assertEqual(selected["root"]["kind"], "folder")
        with patch.object(api, "_choose_local_folder", return_value=None):
            self.assertEqual(api.choose_folder(), {"selected": False})

    def test_portable_device_root_identifier_round_trips(self) -> None:
        shell_parsing_path = r"::{20D04FE0-3AEA-1069-A2D8-08002B30309D}\\?\usb#vid_2717&pid_ff40#phone"
        root = portable_devices.encode_root(shell_parsing_path)
        self.assertTrue(portable_devices.is_portable_root(root))
        self.assertEqual(portable_devices.decode_root(root), shell_parsing_path)

    def test_portable_storage_reopens_through_its_explorer_item(self) -> None:
        class Item:
            def __init__(self, name: str, path: str, is_folder: bool = True) -> None:
                self.Name = name
                self.Path = path
                self.IsFolder = is_folder

        class Folder:
            def __init__(self, items: list[Item]) -> None:
                self._items = items

            def Items(self) -> list[Item]:
                return self._items

        class Shell:
            def __init__(self, device: Item, storage: Item, device_folder: Folder, storage_folder: Folder) -> None:
                self._device = device
                self._storage = storage
                self._device_folder = device_folder
                self._storage_folder = storage_folder
                self._this_pc = Folder([device])

            def NameSpace(self, value: object) -> Folder | None:
                if value == 17:
                    return self._this_pc
                if value is self._device:
                    return self._device_folder
                if value is self._storage:
                    return self._storage_folder
                return None

        parsing_path = r"::{20D04FE0-3AEA-1069-A2D8-08002B30309D}\\?\usb#vid_2717&pid_ff40#phone\SID-{storage}"
        device = Item("Phone", r"::{20D04FE0-3AEA-1069-A2D8-08002B30309D}\\?\usb#vid_2717&pid_ff40#phone")
        storage = Item("Internal storage", parsing_path)
        storage_folder = Folder([])
        shell = Shell(device, storage, Folder([storage]), storage_folder)

        self.assertIs(portable_devices._find_storage_folder(shell, parsing_path), storage_folder)


if __name__ == "__main__":
    unittest.main(verbosity=2)
