"""Fast-Pass Engine — PLAN.md Segment 8.

Cheap first-pass triage across every scanned file: extract content once
per file (via Segment 6's `extract_any()`, the one pipeline-facing
extraction entry point — never `text_docs.extract()`/`media_binary.
extract()` directly), then for each target the user selected — a
registered `SearchIntent` id from `job.intent_ids` (this includes the
special `"interesting"` id with no special-casing needed, see
PROJECT_STATE.md's Segment 7 notes) and/or a free-text `job.
custom_query` — build a fast prompt via `app.prompts`, ask the model,
parse the response, and persist an `AnalysisResult(pass_type="fast")`.

Depends on Segments 1 (config/models/db/log), 2 (ollama_client), 5+6
(`extract_any()`), and 7 (intents/prompts) — see PLAN.md's Segment 8
spec and PROJECT_STATE.md's "Segment 8/9, read this before wiring
prompts.py in" note before changing anything here.

**Load-bearing contract inherited from Segment 7 (see PROJECT_STATE.md):**
the model is only ever asked for a 5-key subset of `AnalysisResult`
(`relevance_score`/`tags`/`summary`/`reasoning`/`flagged_interesting`).
This module fills in the rest (`id`/`file_id`/`job_id`/`pass_type`/
`intent_id`/`model_used`/`created_at`) itself from `job`/`record`/
context — see `_build_result()`. A `_parse_error` response (malformed
JSON from the model) is treated the same as a response simply missing
all five keys, not as a special case — see `_coerce_score`/
`_coerce_tags`/`_build_result`.

**FileRecord.status ownership:** nothing before this segment ever moves
a `FileRecord` off `status="pending"` (scanner/archives only ever set
`"pending"` or `"error"` for files they themselves couldn't read/stat).
This module is what actually introduces `"fast_done"` into a file's
life cycle — see `_process_file()`. Per PLAN.md's own wording ("One
file's exception never kills the pass (catch, mark status='error',
continue)"), an unrecoverable per-file failure is recorded the same way
Segment 3 already does: `status="error"` + `error_message` set, then
move on to the next file.
"""

from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed

from app import db
from app.pipeline.analysis import assess, run_bounded
from app.config import Settings
from app.extractors.media_binary import extract_any
from app.log import logger
from app.models import AnalysisResult, ContentPayload, FileRecord, ScanJob
from app.ollama_client import OllamaClient, OllamaUnavailableError
from app.prompts import build_custom_prompt, build_fast_prompt

# Sentinel appended to a job's per-file target list when `job.custom_query`
# is non-blank. Never collides with a real `SearchIntent.id` (those are
# all plain lower_snake_case words from `app.intents.INTENTS`) and is
# never itself written into `AnalysisResult.intent_id` — the resulting
# result's `intent_id` is `None` for this target, matching `models.py`'s
# own field comment ("None for ... free-text custom").
_CUSTOM_TARGET = "__custom__"


# --------------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------------


def run_fast_pass(
    job: ScanJob,
    files: list[FileRecord],
    settings: Settings,
    on_progress: Callable[[FileRecord, AnalysisResult | None], None],
    client: OllamaClient | None = None,
    *, store=db, cancelled=None, offline=None,
) -> None:
    """Analyze the selected sources with bounded work in flight."""
    if not files:
        return
    targets = [(None if lead == _CUSTOM_TARGET else lead, None) for lead in _targets_for_job(job)]
    if not targets:
        return
    client = client if client is not None else OllamaClient(settings)
    cancelled = cancelled if cancelled is not None else threading.Event()
    offline = offline if offline is not None else threading.Event()

    def process(record):
        return assess(record, job, settings, client, targets, "fast", offline, store, cancelled)

    run_bounded(files, process, on_progress, settings.ollama_max_concurrency, cancelled)


# --------------------------------------------------------------------------
# Per-job / per-file target selection
# --------------------------------------------------------------------------


def _targets_for_job(job: ScanJob) -> list[str]:
    """Every distinct thing the fast pass should check each file
    against, for this job: every `intent_id` in `job.intent_ids`
    (deduped, order preserved — this includes `"interesting"` if the
    user selected it, no special-casing needed, see PROJECT_STATE.md's
    Segment 7 notes), plus one extra sentinel target (`_CUSTOM_TARGET`)
    if `job.custom_query` is a non-blank free-text query. A blank/
    whitespace-only `custom_query` is treated as "no custom target at
    all" (skipped entirely) rather than run with `build_custom_prompt`'s
    own generic fallback text on every single file."""
    seen: set[str] = set()
    targets: list[str] = []
    for intent_id in job.intent_ids:
        if intent_id not in seen:
            seen.add(intent_id)
            targets.append(intent_id)
    if job.custom_query and job.custom_query.strip():
        targets.append(_CUSTOM_TARGET)
    return targets


# --------------------------------------------------------------------------
# Per-file processing
# --------------------------------------------------------------------------


class _FakeOllamaClient:
    """Fixed-response fake standing in for a real `OllamaClient` — PLAN.
    md's own "Watch out for" note on Segment 8: "dependency injection
    for the client is required for this segment's own test, not
    optional polish." Duck-typed (matches `generate_text`/
    `generate_vision`'s call shape) rather than subclassing the real
    class, since no network/Settings should be needed just to construct
    one.

    Dispatch is marker-based and deliberately simple:
      - `unavailable_on`: if any marker string is found in the file's
        rendered content (the `prompt`/`user` text — i.e. this is a
        per-*file* trigger, the same regardless of which target is
        being asked about), raises `OllamaUnavailableError`.
      - `fail_on`: same per-file matching, raises a plain `RuntimeError`
        (simulating an ordinary per-call failure, e.g. an HTTP error).
      - `responses`: matched against `system` instead (which is where a
        target's label/template text lives — e.g. "Financial Records"
        or "Target (user-defined)") — a per-*target* canned response.
      - Anything matching neither falls back to a low-relevance default
        response rather than raising, so untouched combinations degrade
        harmlessly.
    """

    def __init__(
        self,
        responses: dict[str, dict] | None = None,
        fail_on: set[str] | None = None,
        unavailable_on: set[str] | None = None,
    ) -> None:
        self.responses = responses or {}
        self.fail_on = fail_on or set()
        self.unavailable_on = unavailable_on or set()
        self.calls: list[tuple[str, str | None]] = []  # (transport, model)

    def generate_text(self, system: str, prompt: str, json_mode: bool = True, model: str | None = None):
        return self._respond("text", system, prompt, model)

    def generate_vision(
        self, system: str, prompt: str, images_b64: list[str], json_mode: bool = True, model: str | None = None
    ):
        return self._respond("vision", system, prompt, model)

    def _respond(self, transport: str, system: str, prompt: str, model: str | None) -> dict:
        self.calls.append((transport, model))
        for marker in self.unavailable_on:
            if marker in prompt:
                raise OllamaUnavailableError(f"simulated Ollama outage (marker={marker!r})")
        for marker in self.fail_on:
            if marker in prompt:
                raise RuntimeError(f"simulated per-call failure (marker={marker!r})")
        for marker, response in self.responses.items():
            if marker in system:
                if transport == "vision":
                    pointer = {"image": 1, "box": [0, 0, 1, 1]}
                else:
                    pointer = {"quote": prompt.split("File content (text):\n", 1)[-1].splitlines()[0]}
                return dict(response, relation="supports", evidence=pointer)
        return {
            "relation": "absent", "evidence": {},
            "relevance_score": 0.1,
            "tags": [],
            "summary": "nothing notable",
            "reasoning": "no marker matched in self-test fake",
            "flagged_interesting": False,
        }


def _run_selftest() -> None:  # noqa: C901 - linear fixture-building test, not worth splitting up
    import os
    import tempfile

    with tempfile.TemporaryDirectory() as work_dir:
        app_data_dir = os.path.join(work_dir, "data")
        os.makedirs(app_data_dir, exist_ok=True)
        settings = Settings(
            ollama_host="http://localhost:11434",
            ollama_model="llama3.2-vision",
            ollama_fast_model=None,
            ollama_detailed_model=None,
            ollama_timeout_seconds=5,
            ollama_max_concurrency=2,
            app_data_dir=app_data_dir,
            max_archive_depth=3,
            max_archive_total_mb=2000,
            max_file_read_mb=1,
            app_port=8731,
        )
        db.init_db(os.path.join(app_data_dir, "selftest.db"))

        def make_record(path: str, file_id: str) -> FileRecord:
            ext = os.path.splitext(path)[1].lower()
            return FileRecord(
                id=file_id,
                path=path,
                display_path=path,
                source_archive_id=None,
                ext=ext,
                size_bytes=os.path.getsize(path),
                mime_type=None,
                mtime=time.time(),
                is_from_archive=False,
                status="pending",
                error_message=None,
            )

        print("Segment 8 self-test — building throwaway fixtures...")

        # --- Scenario 1: happy path + one fully-failing file, multiple
        # targets (two intents, incl. "interesting", + a custom query),
        # default concurrency. -------------------------------------------
        bank_path = os.path.join(work_dir, "statement.txt")
        with open(bank_path, "w", encoding="utf-8") as f:
            f.write("Bank of Example -- March statement. Balance: $2,481.09.\n")

        boring_path = os.path.join(work_dir, "notes.txt")
        with open(boring_path, "w", encoding="utf-8") as f:
            f.write("Grocery list: eggs, milk, bread.\n")

        flaky_path = os.path.join(work_dir, "flaky.txt")
        with open(flaky_path, "w", encoding="utf-8") as f:
            f.write("marker:simulate-per-call-failure for every target on this file.\n")

        bank_record = make_record(bank_path, "file-bank")
        boring_record = make_record(boring_path, "file-boring")
        flaky_record = make_record(flaky_path, "file-flaky")

        job1 = ScanJob(
            id="job-selftest-1",
            roots=[work_dir],
            intent_ids=["financial", "interesting"],
            custom_query="anything about my old startup codename Falcon",
            status="fast_pass",
            counts={},
            output_folder=os.path.join(work_dir, "output-1"),
            report_path=None,
            created_at=time.time(),
        )

        client1 = _FakeOllamaClient(
            responses={
                "Financial Records": {
                    "relevance_score": 0.9,
                    "tags": ["bank_statement"],
                    "summary": "Bank statement.",
                    "reasoning": "Mentions balance and bank name.",
                    "flagged_interesting": False,
                },
                "Interesting Things": {
                    "relevance_score": 0.2,
                    "tags": [],
                    "summary": "Nothing unusual.",
                    "reasoning": "Ordinary file.",
                    "flagged_interesting": False,
                },
                "user-defined": {
                    "relevance_score": 0.05,
                    "tags": [],
                    "summary": "No mention of Falcon.",
                    "reasoning": "No match found.",
                    "flagged_interesting": False,
                },
            },
            fail_on={"simulate-per-call-failure"},
        )

        progress_calls: list[tuple[str, str | None]] = []

        def on_progress(record: FileRecord, result: AnalysisResult | None) -> None:
            progress_calls.append((record.id, result.id if result else None))

        run_fast_pass(job1, [bank_record, boring_record, flaky_record], settings, on_progress, client=client1)

        assert len(progress_calls) == 3, f"expected 1 on_progress call per file, got {len(progress_calls)}"
        assert {c[0] for c in progress_calls} == {"file-bank", "file-boring", "file-flaky"}

        bank_results = db.get_results("job-selftest-1")
        by_file: dict[str, list[AnalysisResult]] = {}
        for r in bank_results:
            by_file.setdefault(r.file_id, []).append(r)

        assert len(by_file.get("file-bank", [])) == 3, "bank file should have 3 results (2 intents + custom)"
        assert len(by_file.get("file-boring", [])) == 3, "boring file should have 3 results"
        assert "file-flaky" not in by_file, "flaky file's every target failed -> zero persisted results"

        bank_best = max(by_file["file-bank"], key=lambda r: r.relevance_score)
        assert bank_best.intent_id == "financial" and bank_best.relevance_score == 0.9

        # intent_id shape: "interesting" is a real intent_id, custom is None.
        bank_intent_ids = {r.intent_id for r in by_file["file-bank"]}
        assert bank_intent_ids == {"financial", "interesting", None}, bank_intent_ids

        stored_bank = db.get_file("file-bank")
        stored_boring = db.get_file("file-boring")
        stored_flaky = db.get_file("file-flaky")
        assert stored_bank is not None and stored_bank.status == "fast_done"
        assert stored_boring is not None and stored_boring.status == "fast_done"
        assert stored_flaky is not None and stored_flaky.status == "error"
        assert stored_flaky.error_message, "flaky file should have an error_message explaining the failure"

        # best_result passed to on_progress for the bank file must be its
        # single highest-scoring result (financial, 0.9).
        progress_by_id = dict(progress_calls)
        assert progress_by_id["file-bank"] == bank_best.id
        assert progress_by_id["file-flaky"] is None

        print("  [scenario 1] multi-target/multi-file happy path + one fully-failing file: OK")

        # --- Scenario 2: total-outage short-circuit, single-threaded so
        # ordering is deterministic. --------------------------------------
        settings_seq = Settings(**{**settings.__dict__, "ollama_max_concurrency": 1})

        normal1_path = os.path.join(work_dir, "normal1.txt")
        with open(normal1_path, "w", encoding="utf-8") as f:
            f.write("An entirely ordinary file, processed before the outage.\n")
        outage_path = os.path.join(work_dir, "outage.txt")
        with open(outage_path, "w", encoding="utf-8") as f:
            f.write("marker:simulate-ollama-outage triggers here.\n")
        normal2_path = os.path.join(work_dir, "normal2.txt")
        with open(normal2_path, "w", encoding="utf-8") as f:
            f.write("Another ordinary file, submitted after the outage file.\n")

        normal1_record = make_record(normal1_path, "file-normal1")
        outage_record = make_record(outage_path, "file-outage")
        normal2_record = make_record(normal2_path, "file-normal2")

        job2 = ScanJob(
            id="job-selftest-2",
            roots=[work_dir],
            intent_ids=["cleanup"],
            custom_query=None,
            status="fast_pass",
            counts={},
            output_folder=os.path.join(work_dir, "output-2"),
            report_path=None,
            created_at=time.time(),
        )

        client2 = _FakeOllamaClient(
            responses={
                "Duplicates & Reclaimable Space": {
                    "relevance_score": 0.3,
                    "tags": [],
                    "summary": "Ordinary file.",
                    "reasoning": "Nothing to reclaim.",
                    "flagged_interesting": False,
                },
            },
            unavailable_on={"simulate-ollama-outage"},
        )

        progress_calls_2: dict[str, tuple[FileRecord, AnalysisResult | None]] = {}

        def on_progress_2(record: FileRecord, result: AnalysisResult | None) -> None:
            progress_calls_2[record.id] = (record, result)

        run_fast_pass(
            job2,
            [normal1_record, outage_record, normal2_record],
            settings_seq,
            on_progress_2,
            client=client2,
        )

        assert len(progress_calls_2) == 3, "on_progress must still fire once per file, even skipped ones"
        assert progress_calls_2["file-normal1"][1] is not None, "file before the outage should have succeeded"
        assert progress_calls_2["file-outage"][1] is None
        assert progress_calls_2["file-normal2"][1] is None, "file submitted after the outage should be skipped"

        assert len(client2.calls) == 2, f"expected exactly 2 calls (normal1 + outage), got {len(client2.calls)}"

        stored_normal1 = db.get_file("file-normal1")
        stored_outage = db.get_file("file-outage")
        assert stored_normal1 is not None and stored_normal1.status == "fast_done"
        assert stored_outage is not None and stored_outage.status == "error"
        assert "provider_unavailable" in (stored_outage.error_message or "")
        # After the first outage the engine records the unavailable target
        # on each remaining source without issuing another provider request.
        stored_after_outage = db.get_file("file-normal2")
        assert stored_after_outage is not None and stored_after_outage.status == "error"
        assert stored_after_outage.error_message == "provider_unavailable"
        assert db.get_results("job-selftest-2", intent_id="cleanup") and len(
            db.get_results("job-selftest-2")
        ) == 1, "only file-normal1 should have produced a result"

        print("  [scenario 2] total-outage short-circuit skips not-yet-started files: OK")

        # --- Scenario 3: a job with no intents and no custom query is a
        # no-op (nothing to check files against). --------------------------
        job3 = ScanJob(
            id="job-selftest-3",
            roots=[work_dir],
            intent_ids=[],
            custom_query="   ",
            status="fast_pass",
            counts={},
            output_folder=os.path.join(work_dir, "output-3"),
            report_path=None,
            created_at=time.time(),
        )
        noop_calls: list[str] = []
        run_fast_pass(job3, [normal1_record], settings, lambda r, res: noop_calls.append(r.id), client=client2)
        assert noop_calls == [], "job with no intents and a blank custom_query should do nothing"
        print("  [scenario 3] job with zero targets is a no-op: OK")

    print("\nOK")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Deerstalker fast-pass engine utility")
    parser.add_argument(
        "--selftest",
        action="store_true",
        help="run the fast pass against throwaway fixtures with a fake OllamaClient",
    )
    args = parser.parse_args()

    if args.selftest:
        _run_selftest()
    else:
        parser.print_help()
