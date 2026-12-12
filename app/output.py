"""Human- and machine-readable scan output (PLAN.md Segment 11)."""

from __future__ import annotations

import json
import os
import re
import hashlib
import tempfile
from pathlib import Path
import time
from collections import defaultdict
from typing import Any

from app import db
from app.config import Settings
from app.intents import INTENTS
from app.models import ASSESSMENT_OUTCOMES, AnalysisResult, ScanJob
from app.report_coverage import append_markdown, summarize
from app.scanner import _is_windows_cloud_placeholder


_WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
REPORT_FILES = ("manifest.json", "coverage.json", "results.json", "REPORT.md")
ABANDONED_PUBLICATION = ".abandoned-publication"
_COPY_BUDGET_EXCEEDED = "case copy budget exceeded"


def _copy_entries(job, settings, store, verdicts, check):
    entries = []
    budget = settings.max_case_copy_mb * 1024**2
    spent = job.counts.get("copy_bytes", 0)
    for result in verdicts:
        if not result.is_match:
            continue
        check()
        record = store.get_file(result.file_id)
        label = _intent_label(result.intent_id)
        directory = Path(job.output_folder) / _safe_directory_name(label)
        if record and record.size_bytes > budget - spent:
            copied_path, error = None, _COPY_BUDGET_EXCEEDED
        else:
            copied_path, error = _copy_match(record, directory, check)
        digest = record.observed_sha256 if copied_path else None
        size = record.size_bytes if copied_path else 0
        if store is not db:
            spent = store.record_export(result.file_id, result.intent_id, copied_path, digest, error, size_bytes=size)
        else:
            spent += size
        entries.append({"analysis": result.to_dict(), "file": record.to_dict() if record else None,
                        "intent_label": label, "copied_path": copied_path, "copy_error": error, "sha256": digest})
    job.counts["copy_bytes"] = spent
    return entries


def preserve_staged_matches(job, settings, file_ids, *, store=db, check=lambda: None):
    if not file_ids:
        return 0
    selected = (r for r in _preferred_results(store.get_results(job.id)) if r.file_id in file_ids)
    entries = _copy_entries(job, settings, store, selected, check)
    return sum(bool(entry["copied_path"]) for entry in entries)


def _publish(path, content):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8", newline="\n",
                                     prefix=".publishing-", delete=False) as handle:
        scratch = Path(handle.name)
        try:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        except BaseException:
            handle.close()
            scratch.unlink(missing_ok=True)
            raise
    try:
        os.replace(scratch, path)
    finally:
        scratch.unlink(missing_ok=True)


def _output_folder(job):
    folder = Path(job.output_folder).absolute()
    if folder.resolve() != folder or folder.name != job.id:
        raise ValueError("Report folder crosses a link boundary")
    return folder


def _preparation_folder(folder):
    staging = folder.parent / ".prepared-reports" / folder.name
    if staging.resolve() != staging:
        raise ValueError("Report staging crosses a link boundary")
    return staging


def _flush_directory(folder):
    if os.name == "nt":
        return
    descriptor = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def prepare_publication(job, documents, check):
    """Write all report bytes privately before committing a publishable generation."""
    staging = _preparation_folder(_output_folder(job))
    staging.mkdir(parents=True)
    digests = {}
    for name, content in documents:
        check()
        _publish(staging / name, content)
        digests[name] = hashlib.sha256(content.encode("utf-8")).hexdigest()
    _flush_directory(staging)
    _flush_directory(staging.parent)
    return digests


def _promote_file(staged, destination):
    os.replace(staged, destination)


def promote_publication(job, digests):
    """Replay the committed publication using verified staged or promoted bytes."""
    if set(digests) != set(REPORT_FILES):
        raise ValueError("Incomplete report publication journal")
    folder = _output_folder(job)
    staging = _preparation_folder(folder)
    pending = []
    for name in REPORT_FILES:
        staged, destination = staging / name, folder / name
        if _has_digest(staged, digests[name]):
            pending.append((staged, destination))
        elif not _has_digest(destination, digests[name]):
            raise OSError("Prepared report bytes are unavailable")
    for staged, destination in pending:
        _promote_file(staged, destination)
    _flush_directory(folder)
    if staging.is_dir():
        staging.rmdir()
        _flush_directory(staging.parent)


def discard_preparation(job):
    """Remove uncommitted report temporary files while retaining completed evidence."""
    staging = _preparation_folder(_output_folder(job))
    if not staging.is_dir():
        return
    for child in staging.iterdir():
        if child.name in REPORT_FILES or child.name.startswith(".publishing-"):
            child.unlink(missing_ok=True)
    staging.rmdir()


def archive_legacy_partial_publication(job):
    """Keep recognized legacy report bytes under an uncommitted-publication name."""
    folder = _output_folder(job)
    results = folder / "results.json"
    if not results.is_file() or results.resolve() != results:
        return
    with results.open(encoding="utf-8") as file:
        document = json.load(file)
    if not isinstance(document, dict) or not isinstance(document.get("job"), dict):
        return
    saved_job = document["job"]
    if (saved_job.get("id") != job.id or saved_job.get("output_folder") != job.output_folder
            or saved_job.get("report_path") != str(folder / "REPORT.md")
            or saved_job.get("status") not in {"done", "complete_with_gaps", "failed"}):
        return
    abandoned = folder / ABANDONED_PUBLICATION
    if abandoned.resolve() != abandoned:
        raise ValueError("Uncommitted report archive crosses a link boundary")
    abandoned.mkdir(exist_ok=True)

    def archive_file(file):
        destination = abandoned / file.name
        if destination.exists():
            raise FileExistsError("An archived uncommitted report already uses this name")
        # A sharing error leaves results.json in place as the retry marker.
        os.rename(file, destination)

    report = folder / "REPORT.md"
    if report.is_file() and report.resolve() == report:
        with report.open(encoding="utf-8") as file:
            header = [file.readline(512).strip() for _ in range(3)]
        if header == ["# Deerstalker Investigation Report", "", f"- Job ID: `{job.id}`"]:
            archive_file(report)
    manifest = folder / "manifest.json"
    if manifest.is_file() and manifest.resolve() == manifest:
        with manifest.open(encoding="utf-8") as file:
            owned_manifest = json.load(file) == document.get("matches")
        if owned_manifest:
            archive_file(manifest)
    archive_file(results)
    _flush_directory(abandoned)
    _flush_directory(folder)


def verified_retained_copy(job, record, export):
    if not record or not export or export.get("error") or not record.observed_sha256:
        return False
    if export.get("sha256") != record.observed_sha256 or not export.get("path"):
        return False
    path = Path(export["path"])
    folder = Path(job.output_folder).absolute()
    return path.is_absolute() and path.is_relative_to(folder) and _has_digest(path, record.observed_sha256)


def finalize_output(job, settings, *, store=db, check=lambda: None, publish=None):
    """Prepare verified copies, then publish the terminal view while the owner holds its lifecycle lock."""
    if store is not db:
        committed = store.get_job(job.id)
        if committed.report_path and Path(committed.report_path).is_file():
            return committed.report_path
        job.counts["copy_bytes"] = committed.counts.get("copy_bytes", 0)
    folder = Path(job.output_folder)
    folder.mkdir(parents=True, exist_ok=True)
    verdicts = _preferred_results(store.get_results(job.id))
    prior = {(x["file_id"], x["intent_id"]): x for x in store.get_exports()} if store is not db else {}
    entries = []
    for result in verdicts:
        if not result.is_match:
            continue
        check()
        previous = prior.get((result.file_id, result.intent_id))
        record = store.get_file(result.file_id) if previous else None
        if verified_retained_copy(job, record, previous):
            entries.append({"analysis": result.to_dict(), "file": record.to_dict(),
                            "intent_label": _intent_label(result.intent_id), "copied_path": previous["path"],
                            "copy_error": None, "sha256": previous["sha256"]})
        elif previous and previous.get("error") == _COPY_BUDGET_EXCEEDED:
            entries.append({"analysis": result.to_dict(), "file": record.to_dict(),
                            "intent_label": _intent_label(result.intent_id), "copied_path": None,
                            "copy_error": _COPY_BUDGET_EXCEEDED, "sha256": None})
        else:
            entries.extend(_copy_entries(job, settings, store, [result], check))
    attempts = store.get_attempts() if store is not db else []
    sources, coverage_counts = summarize(store.get_files_for_job(job.id), attempts)
    gaps = [a for a in attempts if a["outcome"] not in ASSESSMENT_OUTCOMES or a["details"].get("truncated")]
    copy_errors = sum(entry["copy_error"] is not None for entry in entries)
    job.counts.update(copy_errors=copy_errors, copied=len(entries)-copy_errors, attempt_gaps=len(gaps),
                      copy_limit_bytes=settings.max_case_copy_mb * 1024**2, **coverage_counts)
    status = "complete_with_gaps" if gaps or copy_errors or job.counts.get("errored") else "done"
    if attempts and not verdicts and all(a["outcome"] in ("provider_failure", "provider_unavailable") for a in attempts):
        status = "failed"
    report = folder / "REPORT.md"
    final_job = job.model_copy(update={"status": status, "report_path": str(report)})
    coverage = {"job": final_job.to_dict(), "sources": sources}
    machine = {**coverage, "generated_at": time.time(), "matches": entries,
               "preferred": [r.to_dict() for r in verdicts], "attempts": attempts}
    markdown = append_markdown(_render_report(final_job, entries), sources)
    def documents():
        yield "manifest.json", json.dumps(entries, ensure_ascii=False, indent=2)
        yield "coverage.json", json.dumps(coverage, ensure_ascii=False, indent=2)
        yield "results.json", json.dumps(machine, ensure_ascii=False, indent=2)
        yield "REPORT.md", markdown

    if publish:
        publish(final_job, prepare_publication(job, documents(), check))
    else:
        for name, content in documents():
            check()
            _publish(folder / name, content)
    return str(report)


def _preferred_results(results: list[AnalysisResult]) -> list[AnalysisResult]:
    """Keep the final result for every (file, intent) pair."""
    selected: dict[tuple[str, str | None], AnalysisResult] = {}
    for result in results:
        key = (result.file_id, result.intent_id)
        current = selected.get(key)
        if current is None or _result_rank(result) > _result_rank(current):
            selected[key] = result
    return list(selected.values())


def _result_rank(result: AnalysisResult) -> tuple[int, float, str]:
    return (1 if result.pass_type == "detailed" else 0, result.created_at, result.id)


def _intent_label(intent_id: str | None) -> str:
    if intent_id is None:
        return "Custom Search"
    intent = INTENTS.get(intent_id)
    return intent.label if intent is not None else f"Unknown Intent ({intent_id})"


def _safe_directory_name(label: str) -> str:
    """Preserve readable labels while ensuring one safe path component."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", label).strip(" .")
    if not name or name.upper() in _WINDOWS_RESERVED:
        return "Uncategorized"
    return name


def _has_digest(path, expected):
    try:
        candidate = Path(path)
        if candidate.absolute() != candidate.resolve():
            return False
        with open(path, "rb") as handle:
            return hashlib.file_digest(handle, "sha256").hexdigest() == expected
    except (OSError, RuntimeError):
        return False


def _copy_match(record, destination_folder, check=lambda: None):
    if not record or not record.observed_sha256:
        return None, "analyzed revision has no verified full digest"
    name = _safe_directory_name(os.path.basename(record.display_path))[:96]
    destination = Path(destination_folder) / (record.id[:24] + "-" + name)
    expected = record.observed_sha256
    scratch = None
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists():
            if _has_digest(destination, expected):
                return str(destination), None
            return None, "existing output differs from analyzed revision"
        source_path = Path(record.path)
        if (_is_windows_cloud_placeholder(source_path.lstat())
                or source_path.absolute() != source_path.resolve() or not source_path.is_file()):
            return None, "source path is no longer a regular in-scope file"
        digest = hashlib.sha256()
        with open(record.path, "rb") as source, tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as target:
            scratch = Path(target.name)
            size = 0
            while chunk := source.read(65536):
                check()
                size += len(chunk)
                if size > record.size_bytes:
                    return None, "source grew since analysis"
                target.write(chunk)
                digest.update(chunk)
        if digest.hexdigest() != expected or not _has_digest(scratch, expected):
            return None, "source or copied bytes differ from analyzed revision"
        os.replace(scratch, destination)
        return str(destination), None
    except OSError as exc:
        return None, "copy unavailable (" + type(exc).__name__ + ")"
    finally:
        if scratch is not None:
            scratch.unlink(missing_ok=True)


def _render_report(job: ScanJob, entries: list[dict[str, Any]]) -> str:
    by_intent: dict[str, list[dict[str, Any]]] = defaultdict(list)
    interesting: list[dict[str, Any]] = []
    for entry in entries:
        by_intent[entry["intent_label"]].append(entry)
        analysis = entry["analysis"]
        if analysis["intent_id"] == "interesting" or analysis["flagged_interesting"]:
            interesting.append(entry)

    unique_files = {entry["analysis"]["file_id"] for entry in entries}
    lines = [
        "# Deerstalker Investigation Report",
        "",
        f"- Job ID: `{job.id}`",
        f"- Generated: {time.strftime('%Y-%m-%d %H:%M:%S %z')}",
        f"- Roots: {', '.join(f'`{root}`' for root in job.roots) or '(none)'}",
        "",
        "## Summary",
        "",
        f"- Status: {job.status}",
        f"- Copy errors: {job.counts.get('copy_errors', 0)}",
        f"- Candidate copy bytes: {job.counts.get('copy_bytes', 0)} of {job.counts['copy_limit_bytes']}",
        f"- Observed sources: {job.counts.get('total', 0)}",
        f"- Subtrees of unknown size: {job.counts.get('unknown_subtrees', 0)}",
        f"- Sources visited: {job.counts.get('scanned', 0)}",
        f"- Sources assessed: {job.counts.get('assessed_sources', 0)}",
        f"- Candidate files: {len(unique_files)}",
        f"- Candidate verdicts: {len(entries)}",
        f"- File errors: {job.counts.get('errored', 0)}",
        "",
    ]

    if not entries:
        lines.extend(["No model-suggested candidates.", ""])
    else:
        for label in sorted(by_intent, key=str.casefold):
            lines.extend([f"## {label}", ""])
            lines.extend(_render_entries(by_intent[label]))

    lines.extend(["## Interesting Things", ""])
    if interesting:
        lines.extend(_render_entries(interesting))
    else:
        lines.extend(["No files were specifically flagged as interesting.", ""])

    lines.extend(["## Machine-readable results", "",
                  "See `results.json` for the complete structured output and `coverage.json` for the source inventory.", ""])
    return "\n".join(lines)


def _render_entries(entries: list[dict[str, Any]]) -> list[str]:
    lines: list[str] = []
    for entry in entries:
        analysis = entry["analysis"]
        record = entry["file"]
        display_path = record["display_path"] if record is not None else f"[missing file record: {analysis['file_id']}]"
        lines.append(f"- `{display_path}`")
        lines.append(f"  - Score: {analysis['relevance_score']:.2f} ({analysis['pass_type']} pass)")
        if analysis.get("review_status") == "pending":
            lines.append("  - Pending human review")
        if analysis["tags"]:
            lines.append(f"  - Tags: {', '.join(str(tag) for tag in analysis['tags'])}")
        if analysis["reasoning"]:
            lines.append(f"  - Model reasoning: {analysis['reasoning']}")
        elif analysis["summary"]:
            lines.append(f"  - Model summary: {analysis['summary']}")
        if entry["copied_path"]:
            lines.append(f"  - Copy: `{entry['copied_path']}`")
        elif entry["copy_error"]:
            lines.append(f"  - Copy note: {entry['copy_error']}")
    lines.append("")
    return lines
