"""End-to-end scan-job coordination (PLAN.md Segment 10).

``Orchestrator`` is the single boundary between the HTTP API and the
individual pipeline stages.  It owns job lifecycle/status updates and the
small amount of in-memory state needed for live progress; durable state
continues to live in ``app.db``.

Archive extraction deserves special care.  ``extract_archive()`` yields
records whose paths live in a temporary directory.  This module keeps every
archive context open in an ``ExitStack`` until fast analysis, detailed
analysis, *and* output copying finish, so no later stage attempts to reopen a
deleted extracted file.
"""

from __future__ import annotations

import os
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from dataclasses import dataclass, field, replace

from app import archives, db, portable_devices, scanner
from app.agent_pool import AgentPool
from app.config import Settings, get_settings
from app.log import logger
from app.models import ASSESSMENT_OUTCOMES, AnalysisResult, FileRecord, ScanJob
from app.output import discard_preparation, finalize_output, preserve_staged_matches, verified_retained_copy
from app.pipeline.detailed_pass import run_detailed_pass, select_candidates
from app.pipeline.fast_pass import run_fast_pass
from app.destinations import AGENT_DESTINATIONS, Destination, case_policy
from app.pipeline.worker_pool import MultiProviderClient, build_client


_MATCH_THRESHOLD = 0.5
_TERMINAL_STATUSES = {"done", "cancelled", "error", "interrupted", "complete_with_gaps", "failed"}


class _JobCancelled(Exception):
    """Internal control-flow signal; cancellation is an expected outcome."""


class CaseCapacityError(RuntimeError):
    """The desktop has reached its configured active case limit."""


@dataclass
class _LiveJob:
    """Non-persistent details for a job currently owned by this process."""

    cancel_event: threading.Event = field(default_factory=threading.Event)
    offline: threading.Event = field(default_factory=threading.Event)
    completed_sources: set[str] = field(default_factory=set)
    archive_budget: archives.ExtractionBudget | None = None
    current_file: str | None = None
    thread: threading.Thread | None = None
    agent_client: object | None = None


class Orchestrator:
    """Start and observe asynchronous local scan jobs.

    The three public methods are the Segment 10 contract.  ``client`` is an
    optional constructor-only dependency-injection seam for tests; production
    callers omit it and the existing pass engines instantiate ``OllamaClient``
    as documented.
    """

    def __init__(self, client: object | None = None, store: db.Store | None = None) -> None:
        self._default_store = store
        self._case_stores: dict[str, db.CaseStore] = {}
        self._stores: dict[str, db.Store] = {}
        self._client = client
        self._jobs: dict[str, _LiveJob] = {}
        self._lock = threading.RLock()
        self.agents = AgentPool()

    def store_for_settings(self, settings: Settings) -> db.Store:
        if self._default_store is not None:
            return self._default_store
        path = os.path.abspath(os.path.join(settings.app_data_dir, "deerstalker.db"))
        with self._lock:
            if path not in self._stores:
                self._stores[path] = db.Store(path)
            return self._stores[path]

    def store_for(self, job_id: str) -> db.CaseStore:
        with self._lock:
            if job_id in self._case_stores:
                return self._case_stores[job_id]
            known_stores = tuple(self._stores.values())
        if self._default_store is not None:
            return self._default_store.for_case(job_id)
        if len(known_stores) == 1:
            return known_stores[0].for_case(job_id)
        for store in known_stores:
            if store.contains_case(job_id):
                return store.for_case(job_id)
        return self.store_for_settings(get_settings()).for_case(job_id)

    def start_job(
        self,
        roots: list[str],
        intent_ids: list[str],
        custom_query: str | None,
        settings: Settings,
        destination: Destination = "local",
        coverage_mode: str = "bounded",
        *, restart_of: str | None = None, pool_id: str | None = None,
    ) -> ScanJob:
        """Create a durable job and begin its pipeline in a background thread.

        This method intentionally returns immediately with a ``ScanJob``.  The
        returned status is normally ``"pending"``; callers should use
        :meth:`get_progress` for subsequent state.
        """
        settings = replace(settings, google_api_keys=list(settings.google_api_keys),
                           ollama_cloud_api_keys=list(settings.ollama_cloud_api_keys))
        policy = (self.agents.policy(settings, destination, pool_id) if destination in AGENT_DESTINATIONS
                  else case_policy(settings, destination).to_dict())
        normalized_roots = self._normalize_roots(roots)
        normalized_intents = self._dedupe_strings(intent_ids)
        normalized_query = custom_query.strip() if isinstance(custom_query, str) and custom_query.strip() else None
        job_id = str(uuid.uuid4())
        output_folder = os.path.abspath(os.path.join(settings.app_data_dir, "output", job_id))
        job = ScanJob(
            id=job_id,
            roots=normalized_roots,
            coverage_mode=coverage_mode,
            restart_of=restart_of,
            destination_policy=policy,
            intent_ids=normalized_intents,
            custom_query=normalized_query,
            status="pending",
            counts={"total": 0, "scanned": 0, "matched": 0, "errored": 0, "read_sources": 0,
                    "assessed_sources": 0, "assessed_targets": 0, "successful_passes": 0},
            output_folder=output_folder,
            report_path=None,
            created_at=time.time(),
        )

        store = self.store_for_settings(settings).for_case(job.id)
        exclusions = self._completed_sources(restart_of) if restart_of else set()
        live = _LiveJob(completed_sources=exclusions,
                        archive_budget=archives.ExtractionBudget(settings.max_archive_total_mb * 1024**2))
        thread = threading.Thread(
            target=self._run_job,
            args=(job, settings, live),
            daemon=True,
            name=f"deerstalker-scan-{job_id[:8]}",
        )
        live.thread = thread
        receipt = job.model_copy(deep=True)
        if destination in AGENT_DESTINATIONS:
            live.agent_client = self.agents.bind(job, settings, live.cancel_event)
        try:
            with self._lock:
                if len(self._jobs) >= settings.max_active_cases:
                    raise CaseCapacityError("The active case limit has been reached. Try again after a case finishes.")
                store.create_job(job)
                self._case_stores[job.id] = store
                self._jobs[job_id] = live
                thread.start()
        except Exception:
            if live.agent_client:
                live.agent_client.close()
            raise
        return receipt

    def _completed_sources(self, job_id):
        """Only skip occurrences with a final, fully examined outcome for every lead."""
        case = self.store_for(job_id)
        prior = case.get_job(job_id)
        if prior.status not in {"interrupted", "cancelled", "error", "failed", "complete_with_gaps"}:
            raise ValueError("This case has no restartable terminal state")
        leads = set(prior.intent_ids)
        if prior.custom_query:
            leads.add(None)
        attempts = {(a["file_id"], a["intent_id"], a["pass_type"]): a for a in case.get_attempts()}
        exports = {(x["file_id"], x["intent_id"]): x for x in case.get_exports()}
        results = {(r.file_id, r.intent_id, r.pass_type): r for r in case.get_results(job_id)}

        def finished(record, lead):
            fid = record.id
            fast = results.get((fid, lead, "fast"))
            if not fast:
                return False
            deepen = fast.relevance_score >= 0.5 or fast.flagged_interesting or (
                prior.coverage_mode == "deeper" and fast.input_partial)
            stage = "detailed" if deepen else "fast"
            result = results.get((fid, lead, stage))
            attempt = attempts.get((fid, lead, stage), {})
            if not result or attempt.get("outcome") not in ASSESSMENT_OUTCOMES:
                return False
            if attempt.get("details", {}).get("truncated"):
                return False
            return not result.is_match or verified_retained_copy(prior, record, exports.get((fid, lead)))

        return {record.id for record in case.get_files_for_job(job_id)
                if leads and all(finished(record, lead) for lead in leads)}

    def restart(self, job_id, settings):
        old = self.store_for(job_id).get_job(job_id)
        if old is None:
            raise KeyError(job_id)
        destination = old.destination_policy.get("destination", "local")
        pool_id = old.destination_policy.get("pool_id")
        current = (self.agents.policy(settings, destination, pool_id) if destination in AGENT_DESTINATIONS
                   else case_policy(settings, destination).to_dict())
        if old.destination_policy and current != old.destination_policy:
            raise ValueError("Destination or model changed. Review the current settings in New investigation.")
        return self.start_job(old.roots, old.intent_ids, old.custom_query, settings, destination,
                              old.coverage_mode, restart_of=job_id, pool_id=pool_id)

    def shutdown(self):
        """Drain active workers before the desktop releases its exclusive store lock."""
        with self._lock:
            active = [(key, live.thread) for key, live in self._jobs.items() if live.thread is not None]
        for key, thread in active:
            self.cancel(key)
        for key, thread in active:
            if thread is not threading.current_thread():
                thread.join()
        self.agents.disconnect()

    def get_progress(self, job_id: str) -> dict:
        """Return durable progress plus the active item's label when available."""
        store = self.store_for(job_id)
        job = store.get_job(job_id)
        if job is None:
            raise KeyError(job_id)
        with self._lock:
            live = self._jobs.get(job_id)
            current_file = live.current_file if live is not None and job.status not in _TERMINAL_STATUSES else None
        return {
            "job_id": job.id,
            **({"agent_stats": dict(self.agents.status(live.agent_client), created_at=job.created_at)}
               if live and live.agent_client else {}),
            "status": job.status,
            "roots": job.roots,
            "counts": self._complete_counts(job.counts),
            "current_file": current_file,
            "output_folder": job.output_folder,
            "report_path": job.report_path,
            "publication_pending": live is None and job.status == "exporting" and store.has_committed_publication(),
            "cancel_requested": job.status in {"cancel_requested", "cancelled"},
            "discovery_complete": bool(job.counts.get("discovery_complete")),
            "unknown_subtrees": int(job.counts.get("unknown_subtrees", 0)),
        }

    def cancel(self, job_id: str) -> None:
        """Persist the cancellation request and let the owner settle in-flight work."""
        with self._lock:
            store = self.store_for(job_id)
            job = store.get_job(job_id)
            if job is None:
                raise KeyError(job_id)
            if job.status in _TERMINAL_STATUSES or job.status == "cancel_requested":
                return
            if job.status == "exporting" and store.has_committed_publication():
                return
            live = self._jobs.get(job_id)
            if live is None:
                return
            live.cancel_event.set()
            job.status = "cancel_requested"
            store.update_job(job)

    def retry_publication(self, job_id: str) -> dict:
        """Complete a committed report generation after a transient publish error."""
        with self._lock:
            store = self.store_for(job_id)
            job = store.get_job(job_id)
            if job is None:
                raise KeyError(job_id)
            if job.status in _TERMINAL_STATUSES and job.report_path is not None:
                return self.get_progress(job_id)
            if job_id in self._jobs or not store.has_committed_publication():
                raise ValueError("No report publication is awaiting retry")
            store.finish_publication()
            return self.get_progress(job_id)

    # ------------------------------------------------------------------
    # Worker-pool resolution (PLAN_v1_5.md §7 Segment 22)
    # ------------------------------------------------------------------

    def _resolve_effective_client(self, settings: Settings, destination: Destination = "local") -> tuple[object, Settings]:
        """Build a provider restricted to the immutable recipient selected at admission."""
        effective_client = self._client if self._client is not None else build_client(settings, destination)
        effective_concurrency = (
            effective_client.slot_count
            if isinstance(effective_client, MultiProviderClient)
            else settings.ollama_max_concurrency
        )
        effective_settings = replace(settings, ollama_max_concurrency=effective_concurrency)
        return effective_client, effective_settings

    # ------------------------------------------------------------------
    # Background pipeline
    # ------------------------------------------------------------------

    def _run_job(self, job: ScanJob, settings: Settings, live: _LiveJob) -> None:
        """Run scan -> fast -> detailed -> output, persisting each transition."""
        store = self.store_for(job.id)
        try:
            with ExitStack() as resources:
                resources.enter_context(store.analysis_workspace(settings))
                self._set_status(job, live, "scanning")
                if live.agent_client:
                    client = live.agent_client
                    effective = replace(settings, ollama_max_concurrency=client.slot_count)
                else:
                    client, effective = self._resolve_effective_client(settings, job.destination_policy["destination"])
                if isinstance(client, MultiProviderClient):
                    client.cancelled = live.cancel_event
                if any(portable_devices.is_portable_root(root) for root in job.roots):
                    final_job, report_digests = self._run_portable_batched_job(job, effective, live, client)
                elif live.agent_client:
                    records = self._stream_sources(job, settings, live, resources)
                    self._analyze_batch(job, effective, live, records, client=client)
                    self._raise_if_cancelled(live)
                    final_job, report_digests = self._prepare_export(job, settings, live)
                else:
                    records, gaps = self._discover_files(job, settings, live, resources)
                    job.counts.update(total=len(records)+len(gaps), errored=len(gaps), discovery_complete=1)
                    self._analyze_batch(job, effective, live, records, client=client)
                    final_job, report_digests = self._prepare_export(job, settings, live)
            with self._lock:
                self._raise_if_cancelled(live)
                store.commit_publication(final_job, report_digests)
            store.finish_publication()
            self._set_current_file(job.id, live, None)
            logger.info("scan job %s completed", job.id)
        except _JobCancelled:
            self._set_current_file(job.id, live, None)
            self._discard_report_preparation(job)
            self._mark_cancelled(job, live)
            logger.info("scan job %s cancelled", job.id)
        except Exception as exc:
            self._set_current_file(job.id, live, None)
            logger.exception("scan job %s failed: %s", job.id, exc)
            if job.status == "exporting" and store.has_committed_publication():
                # The durable outcome owns these bytes. Startup can replay a
                # failed rename without downgrading an already visible report.
                return
            self._discard_report_preparation(job)
            # A concurrent cancellation wins over an unrelated late failure.
            if live.cancel_event.is_set():
                self._mark_cancelled(job, live)
            else:
                job.status = "error"
                job.counts = self._complete_counts(job.counts)
                job.counts["errored"] += 1
                self._persist(job, live, allow_cancelled=True)
        finally:
            if live.agent_client:
                live.agent_client.close()
            with self._lock:
                self._jobs.pop(job.id, None)
                self._case_stores.pop(job.id, None)

    @staticmethod
    def _discard_report_preparation(job):
        if job.status == "exporting":
            try:
                discard_preparation(job)
            except (OSError, ValueError):
                logger.warning("Uncommitted report staging could not be removed")

    def _stream_sources(self, job, settings, live, resources):
        """Register before dispatch, and keep each archive open through export."""
        seen = set(live.completed_sources)
        for root in job.roots:
            for record in scanner.walk(root, settings):
                sources, errors = self._prepare_source_records(
                    job, [record], settings, live, resources, seen)
                job.counts["errored"] += len(errors)
                job.counts["total"] += len(sources) + len(errors)
                yield from sources
        job.counts["discovery_complete"] = 1
        self._persist(job, live)

    def _discover_files(
        self,
        job: ScanJob,
        settings: Settings,
        live: _LiveJob,
        archive_contexts: ExitStack,
    ) -> tuple[list[FileRecord], list[FileRecord]]:
        """Walk ordinary roots and resolve archives while contexts remain open.

        `scanner.walk()` can take a long time on a large root (a whole drive,
        not just a subfolder) with nothing else happening yet — fast/detailed
        pass haven't started, so without this the progress UI has nothing to
        show ("0 of 0") for the entire duration of the walk. `on_discovered`
        gives it a live, if provisional, count: every record `_prepare_source_records`
        pulls off the walk generator bumps `total` and updates `current_file`,
        persisted every few files rather than every single one so a fast local
        walk isn't bottlenecked on SQLite writes. This count is provisional —
        `_run_job` overwrites `job.counts["total"]` with the authoritative
        figure the moment discovery finishes, before fast pass begins.
        """
        to_analyze: list[FileRecord] = []
        errors: list[FileRecord] = []
        seen_ids: set[str] = set(live.completed_sources)
        discovered = 0
        _PERSIST_EVERY = 25

        def on_discovered(record: FileRecord) -> None:
            nonlocal discovered
            discovered += 1
            counts = self._complete_counts(job.counts)
            counts["total"] = discovered
            job.counts = counts
            self._set_current_file(job.id, live, record.display_path)
            if discovered % _PERSIST_EVERY == 0:
                self._persist(job, live)

        for root in job.roots:
            self._raise_if_cancelled(live)
            records, root_errors = self._prepare_source_records(
                job,
                scanner.walk(root, settings),
                settings,
                live,
                archive_contexts,
                seen_ids,
                on_discovered=on_discovered,
            )
            to_analyze.extend(records)
            errors.extend(root_errors)

        if discovered % _PERSIST_EVERY != 0:
            self._persist(job, live)
        return to_analyze, errors

    def _run_portable_batched_job(
        self, job: ScanJob, settings: Settings, live: _LiveJob, client: object | None
    ):
        """Process phone storage batch-by-batch so temporary space stays bounded.

        ``settings`` here is already the concurrency-adjusted copy from
        ``_resolve_effective_client`` (see ``_run_job``) -- every other field
        is identical to the caller's original ``Settings``, so it is also
        the right object for the ordinary scanner/staging calls below, not
        just the pass-engine calls inside ``_analyze_batch``.
        """
        seen_ids: set[str] = set(live.completed_sources)
        with ExitStack() as regular_contexts:
            for root in (item for item in job.roots if not portable_devices.is_portable_root(item)):
                records, errors = self._prepare_source_records(
                    job, scanner.walk(root, settings), settings, live, regular_contexts, seen_ids
                )
                self._register_discovered(job, live, records, errors)
                self._analyze_batch(job, settings, live, records, client=client)

            for root in (item for item in job.roots if portable_devices.is_portable_root(item)):
                self._set_status(job, live, "scanning")

                def on_stage_progress(event: str, display_path: str, batch_bytes: int, batch_limit: int) -> None:
                    self._raise_if_cancelled(live)
                    job.counts["portable_" + event] = job.counts.get("portable_" + event, 0) + 1
                    if event != "indexed":
                        self._persist(job, live)
                    if event == "indexed":
                        counts = self._complete_counts(job.counts)
                        counts["total"] += 1
                        job.counts = counts
                        self._persist(job, live)
                    if event == "copying":
                        self._set_current_file(
                            job.id,
                            live,
                            f"Copying phone file ({batch_bytes / 1024**3:.2f} / {batch_limit / 1024**3:.2f} GiB): {display_path}",
                        )
                    elif event == "staged":
                        self._set_current_file(
                            job.id,
                            live,
                            f"Copied phone file ({batch_bytes / 1024**3:.2f} / {batch_limit / 1024**3:.2f} GiB): {display_path}",
                        )
                    elif event == "error":
                        self._set_current_file(job.id, live, f"Could not copy phone file: {display_path}")

                try:
                    with portable_devices.staged_batches(
                        root, settings, on_progress=on_stage_progress, cancelled=live.cancel_event,
                    ) as batches:
                        for batch in batches:
                            self._raise_if_cancelled(live)
                            logger.info(
                                "portable batch %d ready for analysis: %d record(s), %0.2f GiB",
                                batch.index,
                                len(batch.records),
                                batch.bytes_staged / 1024**3,
                            )
                            with ExitStack() as batch_contexts:
                                records, errors = self._prepare_source_records(
                                    job, batch.records, settings, live, batch_contexts, seen_ids
                                )
                                self._register_discovered(
                                    job,
                                    live,
                                    records,
                                    errors,
                                    indexed_source_count=len(batch.records),
                                )
                                self._analyze_batch(job, settings, live, records, client=client)
                                self._raise_if_cancelled(live)
                                preserved = preserve_staged_matches(
                                    job, settings, {record.id for record in records}, store=self.store_for(job.id),
                                    check=lambda: self._raise_if_cancelled(live))
                                logger.info("portable batch %d: preserved %d matching file(s)", batch.index, preserved)
                                self._refresh_match_count(job)
                                self._persist(job, live)
                            self._set_status(job, live, "scanning")
                except portable_devices.PortableDeviceError as exc:
                    error = portable_devices.error_record(root, str(exc))
                    records, errors = self._prepare_source_records(
                        job, [error], settings, live, regular_contexts, seen_ids
                    )
                    self._register_discovered(job, live, records, errors)

            self._set_current_file(job.id, live, None)
            self._refresh_match_count(job)
            self._persist(job, live)
            self._raise_if_cancelled(live)
            job.counts["discovery_complete"] = 1
            return self._prepare_export(job, settings, live)

    def _prepare_export(self, job, settings, live):
        saved = self.store_for(job.id).get_job(job.id)
        for key in ("matched", "scanned", "errored", "source_errors", "observed_sources"):
            if key in saved.counts:
                job.counts[key] = saved.counts[key]
        job.counts["total"] = max(job.counts["total"], saved.counts["total"])
        self._set_status(job, live, "exporting")
        store = self.store_for(job.id)
        publication = None

        def capture(final_job, report_digests):
            nonlocal publication
            publication = final_job, report_digests

        finalize_output(job, settings, store=store, check=lambda: self._raise_if_cancelled(live), publish=capture)
        return publication

    def _record_discovery_gap(self, job, record):
        store = self.store_for(job.id)
        if "subtree size unknown" in (record.error_message or ""):
            job.counts["unknown_subtrees"] = job.counts.get("unknown_subtrees", 0) + 1
        leads = job.intent_ids + ([None] if job.custom_query else [])
        for lead in leads:
            store.record_attempt(record.id, lead, "fast", "unreadable",
                                 {"reason": record.error_message or "source unavailable", "dispatched": False})

    def _prepare_source_records(
        self,
        job: ScanJob,
        source_records: Iterator[FileRecord] | list[FileRecord],
        settings: Settings,
        live: _LiveJob,
        archive_contexts: ExitStack,
        seen_ids: set[str],
        on_discovered: Callable[[FileRecord], None] | None = None,
    ) -> tuple[list[FileRecord], list[FileRecord]]:
        """Persist, associate, and archive-expand one discovered source stream.

        `on_discovered`, when given, fires once per record pulled off
        `source_records` — before the dedup check, so it reflects "how far
        the walk has gotten" rather than "how many new files it found".
        Only the ordinary (non-portable) discovery path passes this; the
        portable/MTP call sites leave it `None` and keep using
        `_register_discovered()`'s own counting, unchanged.
        """
        to_analyze: list[FileRecord] = []
        errors: list[FileRecord] = []
        for record in source_records:
            self._raise_if_cancelled(live)
            if on_discovered is not None:
                on_discovered(record)
            if record.id in seen_ids:
                continue
            seen_ids.add(record.id)
            self.store_for(job.id).upsert_file(record)
            if record.status == "error":
                self._record_discovery_gap(job, record)
                errors.append(record)
                continue
            if archives.is_archive(record.path):
                contents = archive_contexts.enter_context(archives.extract_archive(record, settings, budget=live.archive_budget))
                if contents:
                    record.status = "skipped"
                    record.error_message = f"archive expanded into {len(contents)} file(s)"
                    self.store_for(job.id).upsert_file(record)
                    for inner in contents:
                        if inner.id in seen_ids:
                            continue
                        seen_ids.add(inner.id)
                        self.store_for(job.id).upsert_file(inner)
                        if inner.status == "error":
                            self._record_discovery_gap(job, inner)
                            errors.append(inner)
                        elif inner.status != "skipped":
                            to_analyze.append(inner)
                    continue
            to_analyze.append(record)
        return to_analyze, errors

    def _register_discovered(
        self,
        job: ScanJob,
        live: _LiveJob,
        records: list[FileRecord],
        errors: list[FileRecord],
        *,
        indexed_source_count: int = 0,
    ) -> None:
        """Update live discovery counts without resetting earlier phone batches."""
        counts = self._complete_counts(job.counts)
        counts["total"] += max(0, len(records) + len(errors) - indexed_source_count)
        counts["errored"] += len(errors)
        job.counts = counts
        self._persist(job, live)

    def _analyze_batch(
        self,
        job: ScanJob,
        settings: Settings,
        live: _LiveJob,
        records: list[FileRecord],
        *,
        client: object | None,
    ) -> None:
        """Run both model passes only for one independently staged batch.

        ``settings`` is expected to already be the concurrency-adjusted copy
        from ``_resolve_effective_client``; ``client`` is that same call's
        resolved client, passed explicitly by every caller rather than read
        off ``self._client`` here, so a portable job's several batches all
        share the one pool object built once for the whole job (PLAN_v1_5.md
        §7 Segment 21/22) instead of each batch re-deriving it.
        """
        if not records:
            return
        self._set_status(job, live, "fast_pass")
        store = self.store_for(job.id)
        if live.agent_client:
            from app.pipeline.agent_pass import run_agent_passes
            run_agent_passes(job, records, settings, client, store, live.cancel_event, live.offline,
                             lambda source, result: self._on_fast_progress(job, live, source, result))
            self._set_current_file(job.id, live, None)
            return
        self._set_current_file(job.id, live, self._chunk_display(records))
        run_fast_pass(job, records, settings, lambda source, result: self._on_fast_progress(job, live, source, result),
                      client=client, store=store, cancelled=live.cancel_event, offline=live.offline)
        self._set_status(job, live, "detailed_pass")
        candidates = select_candidates(job.id, threshold=_MATCH_THRESHOLD, store=store,
                                       file_ids={r.id for r in records}, deepen_partial=job.coverage_mode == "deeper")
        run_detailed_pass(job, candidates, settings, lambda source, result: self._on_detailed_progress(job, live, source, result),
                          client=client, store=store, cancelled=live.cancel_event, offline=live.offline)
        self._set_current_file(job.id, live, None)

    # ------------------------------------------------------------------
    # Progress accounting and cancellation-safe persistence
    # ------------------------------------------------------------------

    def _on_fast_progress(
        self,
        job: ScanJob,
        live: _LiveJob,
        record: FileRecord,
        _result: AnalysisResult | None,
    ) -> None:
        self._set_current_file(job.id, live, record.display_path)

    def _on_detailed_progress(
        self,
        job: ScanJob,
        live: _LiveJob,
        record: FileRecord,
        _result: AnalysisResult | None,
    ) -> None:
        self._set_current_file(job.id, live, record.display_path)

    def _refresh_match_count(self, job: ScanJob) -> None:
        """Use the latest result for each (file, intent) pair as the verdict."""
        counts = self._complete_counts(job.counts)
        counts["matched"] = self.store_for(job.id).matched_count()
        job.counts = counts

    def _set_status(self, job: ScanJob, live: _LiveJob, status: str) -> None:
        self._raise_if_cancelled(live)
        job.status = status
        self._persist(job, live)

    def _mark_cancelled(self, job: ScanJob, live: _LiveJob) -> None:
        live.cancel_event.set()
        job.status = "cancelled"
        self._persist(job, live, allow_cancelled=True)

    def _persist(self, job: ScanJob, live: _LiveJob, *, allow_cancelled: bool = False) -> None:
        """Persist without letting a late worker overwrite ``cancelled``."""
        if live.cancel_event.is_set() and not allow_cancelled:
            raise _JobCancelled()
        with self._lock:
            if live.cancel_event.is_set() and not allow_cancelled:
                raise _JobCancelled()
            self.store_for(job.id).update_job(job)

    @staticmethod
    def _chunk_display(chunk: list[FileRecord]) -> str:
        """Progress-UI label for one in-flight chunk (PLAN_v1_5.md §7
        Segment 22: "a single filename string isn't meaningful" once
        several files are genuinely in flight at once). A single-file
        chunk -- the common case whenever no pool is active and
        ``ollama_max_concurrency`` is left at a small default, or simply a
        trailing partial chunk -- keeps showing that file's own path,
        unchanged from pre-Segment-22 behavior; a multi-file chunk shows a
        count instead, per the plan's own "{n} files (parallel)"
        suggestion. Flagged in PROJECT_STATE.md: if a frontend file reads
        ``current_file`` expecting a path specifically, this format change
        needs a matching frontend update outside this segment's file list.
        """
        if len(chunk) == 1:
            return chunk[0].display_path
        return f"{len(chunk)} files (parallel)"

    @staticmethod
    def _complete_counts(counts: dict) -> dict:
        return {
            **counts,
            "total": int(counts.get("total", 0)),
            "scanned": int(counts.get("scanned", 0)),
            "matched": int(counts.get("matched", 0)),
            "errored": int(counts.get("errored", 0)),
        }

    @staticmethod
    def _normalize_roots(roots: list[str]) -> list[str]:
        return Orchestrator._dedupe_strings(
            [
                root if portable_devices.is_portable_root(root) else os.path.abspath(root)
                for root in roots
                if isinstance(root, str) and root
            ]
        )

    @staticmethod
    def _dedupe_strings(values: list[str]) -> list[str]:
        seen: set[str] = set()
        output: list[str] = []
        for value in values:
            if value not in seen:
                seen.add(value)
                output.append(value)
        return output

    @staticmethod
    def _raise_if_cancelled(live: _LiveJob) -> None:
        if live.cancel_event.is_set():
            raise _JobCancelled()

    def _set_current_file(self, job_id: str, live: _LiveJob, path: str | None) -> None:
        with self._lock:
            if self._jobs.get(job_id) is live:
                live.current_file = path
