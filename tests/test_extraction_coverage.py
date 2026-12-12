"""Verify extracted evidence against known source regions and snapshot names."""

import base64
import builtins
import contextlib
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import os
import subprocess
import tarfile
import tempfile
import time
import unittest
import zipfile
from dataclasses import replace
from unittest.mock import patch

import docx
import openpyxl
from openpyxl.comments import Comment
from PIL import Image
import pymupdf
from pptx import Presentation
from pptx.util import Inches

from app.config import get_settings
from app.extractors.media_binary import extract_any
from app.models import ContentPayload, FileRecord
from app import portable_devices
from app.pipeline.coverage import MAX_ENCODED_IMAGE_BYTES, sample_payload
from app.pipeline.orchestrator import Orchestrator


MARKER = "TRACKING MARKER 8373"


class FixtureModel:
    def generate_text(self, *, system, prompt, model):
        found = MARKER in system + prompt
        return {
            "relevance_score": 0.9 if found else 0.0, "tags": [],
            "summary": "Synthetic marker lookup", "reasoning": "Checked supplied evidence.",
            "flagged_interesting": False, "relation": "supports" if found else "absent",
            "evidence": {"quote": MARKER} if found else {},
        }

    def generate_vision(self, *, system, prompt, images_b64, model):
        return self.generate_text(system=system, prompt=prompt, model=model)


class UsesAgeFact:
    def generate_text(self, *, system, prompt, model):
        metadata = json.loads(prompt.split("Metadata: ", 1)[1].splitlines()[0])
        age = metadata.get("mtime_age_days_at_case_start", -1)
        match = age >= 365
        return {"relevance_score": .9 if match else 0, "tags": [],
                "summary": "Check the synthetic modification-age threshold.",
                "reasoning": "A date-modified age of 365 days qualifies.",
                "flagged_interesting": False, "relation": "supports" if match else "absent",
                "evidence": {"metadata_key": "mtime_age_days_at_case_start", "metadata_value": age}
                if match else {}}


class ExtractionCoverageTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.sources = root / "source"
        self.sources.mkdir()
        self.settings = replace(get_settings(), app_data_dir=str(root / "state"), portable_stage_dir=None,
                                max_file_read_mb=1, ollama_max_concurrency=1)

    def observe(self, path):
        return FileRecord(id="fixture", path=str(path), display_path=str(path), source_archive_id=None,
                          ext=path.suffix.lower(), size_bytes=path.stat().st_size, mime_type=None,
                          mtime=path.stat().st_mtime, is_from_archive=False, status="pending", error_message=None)

    def run_case(self, mode="bounded", client=None, *, roots=None, leads=None):
        runner = Orchestrator(client=client or FixtureModel())
        job = runner.start_job(roots or [str(self.sources)], leads or ["financial"], None,
                               self.settings, coverage_mode=mode)
        handle = runner.store_for(job.id)
        thread = runner._jobs.get(job.id)
        if thread:
            thread.thread.join(90)
        self.assertIn(runner.get_progress(job.id)["status"], {"done", "complete_with_gaps"})
        return job, handle

    def test_logical_names_survive_snapshots_and_archive_staging(self):
        names = ["Dockerfile", "README", ".gitignore", ".env.example"]
        for name in names:
            (self.sources / name).write_text(MARKER, encoding="utf-8")
        with zipfile.ZipFile(self.sources / "nested.zip", "w") as archive:
            for name in names:
                archive.writestr(f"cfg/{name}", MARKER)
        job, handle = self.run_case()
        paths = {r.id: r.display_path for r in handle.get_files_for_job(job.id)}
        fast_matches = [paths[r.file_id] for r in handle.get_results(job.id)
                        if r.is_match and r.pass_type == "fast"]
        self.assertEqual(len(fast_matches), 8)
        for name in names:
            self.assertTrue(any(path.endswith(f"nested.zip/cfg/{name}") for path in fast_matches))

    def test_gif_frame_range_and_detailed_image_provenance(self):
        path = self.sources / "animation.gif"
        frames = [Image.new("RGB", (36, 36), color) for color in ("red", "blue")]
        frames[0].save(path, save_all=True, append_images=frames[1:], duration=100)
        record = self.observe(path)
        fast = extract_any(record, self.settings)
        self.assertTrue(fast.truncated)
        self.assertIn({"unit": "frame", "start": 2, "end": 2, "reason": "frame sample limit"},
                      fast.metadata["unexamined_ranges"])
        detailed = extract_any(record, self.settings, detail_level="detailed")
        self.assertEqual([entry["frame"] for entry in detailed.metadata["coverage"]["image_regions"]], [1, 2])
        with Image.open(io.BytesIO(base64.b64decode(detailed.images_b64[1]))) as image:
            self.assertGreater(image.getpixel((15, 15))[2], 200)

    def test_mixed_pdf_samples_the_image_page(self):
        path = self.sources / "mixed.pdf"
        with pymupdf.open() as pdf:
            first = pdf.new_page(width=400, height=400)
            for n in range(3):
                first.insert_text((30, 30 + 18*n), "A sufficiently long neutral sentence appears on this page.")
            image = io.BytesIO()
            Image.new("RGB", (64, 64), "blue").save(image, format="PNG")
            second = pdf.new_page(width=400, height=400)
            second.insert_image(second.rect, stream=image.getvalue())
            pdf.save(path)
        payload = extract_any(self.observe(path), self.settings)
        self.assertEqual(payload.kind, "mixed")
        self.assertEqual([entry["page"] for entry in payload.metadata["coverage"]["image_regions"]], [2])
        with Image.open(io.BytesIO(base64.b64decode(payload.images_b64[0]))) as image:
            self.assertGreater(image.getpixel((20, 20))[2], 200)
        self.assertIn("A sufficiently long neutral sentence", payload.text_excerpt)

    def test_word_parts_and_ignored_media_are_distinguished(self):
        image = io.BytesIO()
        Image.new("RGB", (24, 24), "blue").save(image, format="PNG")
        path = self.sources / "word.docx"
        document = docx.Document()
        document.add_paragraph("Neutral paragraph")
        document.sections[0].header.paragraphs[0].text = MARKER + " header"
        document.sections[0].footer.paragraphs[0].text = MARKER + " footer"
        document.add_picture(image)
        document.save(path)
        payload = extract_any(self.observe(path), self.settings)
        self.assertIn(MARKER + " header", payload.text_excerpt)
        self.assertIn(MARKER + " footer", payload.text_excerpt)
        self.assertTrue(payload.truncated)
        self.assertTrue(any(entry["component"] == "embedded media" for entry in payload.metadata["unexamined_ranges"]))

    def test_spreadsheet_formula_and_row_limit_with_comment(self):
        path = self.sources / "sheet.xlsx"
        workbook = openpyxl.Workbook()
        sheet = workbook.active
        sheet.title = "Fixture"
        sheet["A1"] = f'="{MARKER}"'
        sheet["A2"].comment = Comment("A note excluded by the current reader.", "fixture")
        sheet["A75"] = "Known omitted row"
        workbook.save(path)
        payload = extract_any(self.observe(path), self.settings)
        self.assertIn(MARKER, payload.text_excerpt)
        self.assertNotIn("Known omitted row", payload.text_excerpt)
        gaps = payload.metadata["unexamined_ranges"]
        self.assertTrue(any(g["unit"] == "row" and g["start"] == 51 and g["sheet"] == "Fixture" for g in gaps))
        self.assertTrue(any(g.get("component") == "comments" for g in gaps))
        self.assertIn("Known omitted row", extract_any(self.observe(path), self.settings, "detailed").text_excerpt)

    def test_partial_attempt_has_source_ranges_for_ignored_slide_content(self):
        path = self.sources / "slides.pptx"
        presentation = Presentation()
        slide = presentation.slides.add_slide(presentation.slide_layouts[6])
        image = io.BytesIO()
        Image.new("RGB", (24, 24), "blue").save(image, format="PNG")
        slide.shapes.add_picture(image, Inches(1), Inches(1))
        presentation.save(path)
        job, handle = self.run_case()
        [attempt] = handle.get_attempts()
        self.assertEqual(attempt["outcome"], "partial")
        self.assertTrue(any(g["unit"] == "shape" and g["slide"] == 1 for g in attempt["details"]["unexamined_ranges"]))
        [record] = handle.get_files_for_job(job.id)
        self.assertEqual(record.read_status, "partial")

    def test_bomless_utf16_and_exact_prompt_omission(self):
        path = self.sources / "wide.txt"
        text = "Head " + "middle " * 1660 + MARKER
        path.write_bytes(text.encode("utf-16-le"))
        record = self.observe(path)
        payload = extract_any(record, self.settings)
        self.assertEqual(payload.text_excerpt, text)
        self.assertEqual(payload.metadata["encoding"], "utf-16-le")
        self.assertTrue(payload.metadata["encoding_fallback"])
        _, ranges, details = sample_payload(payload, record, "deeper", "detailed")
        self.assertEqual(ranges[-1]["end"], len(text))
        self.assertIn({"unit": "extracted_char", "start": ranges[0]["end"], "end": ranges[-1]["start"],
                       "reason": "prompt text sample limit"}, details["unexamined_ranges"])

    def test_vision_request_limits_record_omitted_page(self):
        path = self.sources / "limits.pdf"
        path.touch()
        payload = ContentPayload(file_id="fixture", kind="mixed", text_excerpt="Small sample",
                                 images_b64=["A" * MAX_ENCODED_IMAGE_BYTES, "AAAA"], truncated=False,
                                 metadata={"coverage": {"image_regions": [{"image": 1, "page": 3},
                                                                           {"image": 2, "page": 8}]}})
        evidence, _, details = sample_payload(payload, self.observe(path), "deeper", "detailed")
        self.assertEqual(len(evidence.images_b64), 1)
        self.assertTrue(evidence.truncated)
        self.assertEqual(details["image_bytes_supplied"], MAX_ENCODED_IMAGE_BYTES)
        self.assertIn({"unit": "image_derivative", "start": 2, "end": 2, "page": 8,
                       "reason": "vision request byte limit"}, details["unexamined_ranges"])

    def test_text_read_boundary_is_visible_in_actual_prompts_and_attempts(self):
        cap = 1024**2
        prefix = (b"source text " * cap)[:cap]
        for name, body in (("empty.txt", b""), ("exact.txt", prefix), ("plus.txt", prefix + b"Y")):
            (self.sources / name).write_bytes(body)

        class Capture(FixtureModel):
            def __init__(self):
                self.prompts = []

            def generate_text(self, *, system, prompt, model):
                self.prompts.append(prompt)
                return super().generate_text(system=system, prompt=prompt, model=model)

        client = Capture()
        job, handle = self.run_case(client=client)
        paths = {r.id: Path(r.display_path).name for r in handle.get_files_for_job(job.id)}
        attempts = {paths[row["file_id"]]: row for row in handle.get_attempts()}
        self.assertEqual(len(client.prompts), 3)
        self.assertEqual(attempts["empty.txt"]["outcome"], "explicit_negative")
        for name in ("exact.txt", "plus.txt"):
            self.assertEqual(attempts[name]["outcome"], "partial")
        exact_gaps = attempts["exact.txt"]["details"]["unexamined_ranges"]
        plus_gaps = attempts["plus.txt"]["details"]["unexamined_ranges"]
        self.assertEqual([gap["unit"] for gap in exact_gaps], ["extracted_char"])
        self.assertIn({"unit": "byte", "start": cap, "end": cap+1, "reason": "file read byte limit"}, plus_gaps)
        prefixes = [prompt.split("File content (text):\n", 1)[-1] for prompt in client.prompts if "source text source text" in prompt]
        self.assertEqual(len(prefixes), 2)
        self.assertTrue(all(prefix.startswith("source text source text") for prefix in prefixes))

    def test_source_growing_during_snapshot_is_not_sent(self):
        path = self.sources / "growing.txt"
        path.write_bytes(b"synthetic " * 8000)
        opened = builtins.open

        class GrowingFile:
            def __init__(self, source):
                self.source = source
                self.grew = False

            def __enter__(self):
                return self

            def __exit__(self, *_):
                self.source.close()

            def fileno(self):
                return self.source.fileno()

            def read(self, size):
                data = self.source.read(size)
                if not self.grew:
                    with opened(path, "ab") as writer:
                        writer.write(b"more synthetic text")
                    self.grew = True
                return data

        def grow_on_read(name, mode="r", *args, **kwargs):
            source = opened(name, mode, *args, **kwargs)
            if isinstance(name, (str, Path)) and Path(name) == path and mode == "rb":
                return GrowingFile(source)
            return source

        with patch("app.case_store.open", grow_on_read, create=True):
            job, handle = self.run_case()
        [attempt] = handle.get_attempts()
        self.assertEqual(attempt["outcome"], "unreadable")
        self.assertEqual(attempt["details"]["reason"], "Source grew during snapshot")
        self.assertFalse(handle.get_results(job.id))

    @unittest.skipUnless(os.name == "nt", "Windows native decoder boundary")
    def test_parent_caps_bytes_read_from_decoder_pipe(self):
        from app.extractors import bounded_parser

        path = self.sources / "image.png"
        Image.new("RGB", (192, 192), "green").save(path)
        limits = []
        real_popen = subprocess.Popen

        class Reader:
            def __init__(self, source):
                self.source = source

            def read(self, size=-1):
                data = self.source.read(size)
                limits.append((size, len(data)))
                return data

            def __getattr__(self, key):
                return getattr(self.source, key)

        class SpyPopen(real_popen):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.stdout = Reader(self.stdout)

        with patch.object(bounded_parser, "REPLY_BYTES", 1024), patch.object(subprocess, "Popen", SpyPopen):
            observed = extract_any(self.observe(path), self.settings)
        self.assertEqual(observed.kind, "metadata_only")
        self.assertIn("resource limit", observed.metadata["error"])
        self.assertTrue(limits)
        self.assertLessEqual(sum(length for _, length in limits), 1025)
        self.assertTrue(all(0 < size <= 1025 for size, _ in limits))

    @unittest.skipUnless(os.name == "nt", "Windows portable sources")
    def test_age_threshold_uses_source_time_not_local_staging_time(self):
        body = b"same synthetic source bytes"
        local = self.sources / "local-old.txt"
        local.write_bytes(body)
        now = time.time()
        old = int(now - 370 * 86400)
        new = int(now - 7 * 86400)
        os.utime(local, (old, old))

        class PhoneItem:
            Size = len(body)

            def __init__(self, source_mtime):
                self.date_modified = source_mtime

            def ExtendedProperty(self, key):
                self.assert_key(key)
                return (datetime.fromtimestamp(self.date_modified, timezone.utc)
                        if self.date_modified is not None else None)

            @staticmethod
            def assert_key(key):
                if key != "System.DateModified":
                    raise AssertionError(f"Unexpected Shell property {key}")

        def copy_file(source, destination, cancelled=None):
            destination.write_bytes(body)
            os.utime(destination, (now, now))

        phone_files = [(PhoneItem(old), "phone-old.txt", "Phone/phone-old.txt"),
                       (PhoneItem(new), "phone-new.txt", "Phone/phone-new.txt"),
                       (PhoneItem(None), "phone-unknown.txt", "Phone/phone-unknown.txt")]
        with (patch.object(portable_devices, "_shell_session", return_value=contextlib.nullcontext(object())),
              patch.object(portable_devices, "_find_storage_folder", return_value=object()),
              patch.object(portable_devices, "_iter_source_files", return_value=iter(phone_files)),
              patch.object(portable_devices, "_copy_completed", side_effect=copy_file)):
            job, handle = self.run_case(client=UsesAgeFact(), leads=["forgotten"],
                                        roots=[str(self.sources), portable_devices.encode_root("fixture")])
        names = {record.id: Path(record.display_path).name for record in handle.get_files_for_job(job.id)}
        fast_attempts = {names[row["file_id"]]: row for row in handle.get_attempts() if row["pass_type"] == "fast"}
        self.assertEqual(fast_attempts["local-old.txt"]["details"]["source_metadata"]["mtime_source"], "filesystem")
        for name, age, outcome in (("phone-old.txt", 370, "candidate_match"),
                                   ("phone-new.txt", 7, "explicit_negative")):
            attempt = fast_attempts[name]
            self.assertEqual(attempt["outcome"], outcome)
            timestamp = attempt["details"]["source_metadata"]
            self.assertEqual(timestamp["mtime_age_days_at_case_start"], age)
            self.assertEqual(timestamp["mtime_source"], "device_shell_modified")
        self.assertEqual(fast_attempts["phone-unknown.txt"]["details"]["source_metadata"], {"mtime_source": "unavailable"})
        first_digest = handle.get_files_for_job(job.id)[0].observed_sha256
        self.assertEqual(handle.page_sources(sha256=first_digest)["total"], 4)

    def test_tar_mtime_provenance_and_unqualified_archive_times(self):
        body = b"synthetic archive age fixture"
        timestamp = int(time.time() - 370 * 86400)
        with tarfile.open(self.sources / "timed.tar", "w") as archive:
            for name, mtime in (("tar-old.txt", timestamp), ("tar-unknown.txt", 0)):
                entry = tarfile.TarInfo(name)
                entry.size = len(body)
                entry.mtime = mtime
                archive.addfile(entry, io.BytesIO(body))
        with zipfile.ZipFile(self.sources / "time-without-zone.zip", "w") as archive:
            archive.writestr(zipfile.ZipInfo("zip-unknown.txt", (2000, 1, 1, 12, 0, 0)), body)
        job, handle = self.run_case(client=UsesAgeFact(), leads=["forgotten"])
        names = {record.id: Path(record.display_path).name for record in handle.get_files_for_job(job.id)}
        fast_attempts = {names[row["file_id"]]: row for row in handle.get_attempts() if row["pass_type"] == "fast"}
        old = fast_attempts["tar-old.txt"]
        self.assertEqual(old["outcome"], "candidate_match")
        self.assertEqual(old["details"]["source_metadata"], {"mtime_source": "tar_member_header", "mtime": timestamp,
                                                              "mtime_age_days_at_case_start": 370})
        for name in ("tar-unknown.txt", "zip-unknown.txt"):
            self.assertEqual(fast_attempts[name]["details"]["source_metadata"], {"mtime_source": "unavailable"})


if __name__ == "__main__":
    unittest.main()
