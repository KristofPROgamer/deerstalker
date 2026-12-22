"""Bounded file preparation and parallel lead dispatch for approved GPU cases."""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack

from app.extractors.media_binary import extract_any
from app.pipeline.analysis import assess, run_bounded
from app.pipeline.coverage import sample_payload
from app.pipeline.detailed_pass import _build_detailed_settings, _qualifying_fast_results


# Do not multiply native parser load or full text extraction by the GPU count.
_preparing = threading.BoundedSemaphore(2)
_NUMERIC = frozenset({"size_bytes", "width", "height", "duration_seconds", "page_count",
                      "sheet_count", "slide_count", "frame_count", "mtime_age_days_at_case_start"})


def _prepare(store, record, job, settings, depth, client, targets, offline, cancelled, stack):
    empty = (None, [], {})
    with _preparing:
        if cancelled.is_set() or offline.is_set():
            return {False: empty, True: empty}
        try:
            raw = store.extract(record, settings, depth, extract_any, cancelled=cancelled)
        except (ValueError, OSError):
            return {False: empty, True: empty}
        if raw.metadata.get("error"):
            return {False: empty, True: empty}
        variants = {}
        for age in {lead in ("forgotten", "cleanup") for lead, _ in targets}:
            sample, ranges, coverage = sample_payload(
                raw, record, job.coverage_mode, depth, case_started_at=job.created_at if age else None)
            # Never render extractor-supplied strings, local paths, EXIF or source identifiers.
            sample.metadata = {k: v for k, v in sample.metadata.items()
                               if k in _NUMERIC and type(v) in (int, float)}
            variants[age] = sample, ranges, coverage
        del raw
        size = sum(len(img) for img in sample.images_b64)
        size += sum(len((part[0].text_excerpt or "").encode()) for part in variants.values())
        stack.enter_context(client.pool.prepared(size, cancelled))
        return variants


def run_agent_passes(job, records, settings, client, store, cancelled, offline, on_progress):
    """No pass-wide barrier. All leads for a source settle before its next pass."""
    fast = [(lead, None) for lead in job.intent_ids]
    if job.custom_query:
        fast.append((None, None))
    deeper = _build_detailed_settings(settings)
    slots = client.slot_count

    def run_source(record):
        targets = fast
        for depth, config in (("fast", settings), ("detailed", deeper)):
            if not targets or cancelled.is_set():
                break
            with ExitStack() as stack:
                try:
                    samples = _prepare(store, record, job, config, depth, client, targets,
                                       offline, cancelled, stack)
                except InterruptedError:
                    break
                futures = [dispatch.submit(assess, record, job, config, client, [target], depth,
                                           offline, store, cancelled,
                                           prepared=samples[target[0] in ("forgotten", "cleanup")])
                           for target in targets]
                results, gaps = [], set()
                for future in futures:
                    accepted, errors = future.result()
                    results.extend(accepted)
                    gaps.update(errors)
                del samples
            record.error_message = ", ".join(sorted(gaps)) or None
            record.status = depth + "_done" if results else "error"
            store.upsert_file(record)
            if depth == "fast":
                targets = [(r.intent_id, r) for r in _qualifying_fast_results(
                    results, .5, deepen_partial=job.coverage_mode == "deeper")]
        return record, None

    with ThreadPoolExecutor(max_workers=slots + 1, thread_name_prefix="agent-lead") as dispatch:
        run_bounded(records, run_source, on_progress, min(32, slots * 2), cancelled)
