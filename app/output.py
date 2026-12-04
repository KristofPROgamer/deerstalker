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
from app.models import AnalysisResult, ScanJob
from app.scanner import _is_windows_cloud_placeholder


_WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def _copy_entries(job, store, verdicts, check):
    entries = []
    for result in verdicts:
        if not result.is_match:
            continue
        check()
        record = store.get_file(result.file_id)
        label = _intent_label(result.intent_id)
        directory = Path(job.output_folder) / _safe_directory_name(label)
        copied_path, error = _copy_match(record, directory, check)
        digest = record.observed_sha256 if copied_path else None
        if store is not db:
            store.record_export(result.file_id, result.intent_id, copied_path, digest, error)
        entries.append({"analysis": result.to_dict(), "file": record.to_dict() if record else None,
                        "intent_label": label, "copied_path": copied_path, "copy_error": error, "sha256": digest})
    return entries


def preserve_staged_matches(job, file_ids, *, store=db, check=lambda: None):
    if not file_ids:
        return 0
    selected = (r for r in _preferred_results(store.get_results(job.id)) if r.file_id in file_ids)
    entries = _copy_entries(job, store, selected, check)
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


def finalize_output(job, settings, *, store=db, check=lambda: None, publish=None):
    """Prepare verified copies, then publish the terminal view while the owner holds its lifecycle lock."""
    if store is not db:
        committed = store.get_job(job.id)
        if committed.report_path and Path(committed.report_path).is_file():
            return committed.report_path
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
        if previous and previous["path"] and previous["sha256"] and _has_digest(previous["path"], previous["sha256"]):
            record = store.get_file(result.file_id)
            entries.append({"analysis": result.to_dict(), "file": record.to_dict(),
                            "intent_label": _intent_label(result.intent_id), "copied_path": previous["path"],
                            "copy_error": None, "sha256": previous["sha256"]})
        else:
            entries.extend(_copy_entries(job, store, [result], check))
    attempts = store.get_attempts() if store is not db else []
    gaps = [a for a in attempts if a["outcome"] not in {"explicit_negative", "verified_match"} or a["details"].get("truncated")]
    copy_errors = sum(entry["copy_error"] is not None for entry in entries)
    job.counts.update(copy_errors=copy_errors, copied=len(entries)-copy_errors, attempt_gaps=len(gaps),
                      assessed_targets=sum("result_id" in a["details"] for a in attempts))
    status = "complete_with_gaps" if gaps or copy_errors or job.counts.get("errored") else "done"
    if attempts and not verdicts and all(a["outcome"] in ("provider_failure", "provider_unavailable") for a in attempts):
        status = "failed"
    report = folder / "REPORT.md"
    final_job = job.model_copy(update={"status": status, "report_path": str(report)})
    machine = {"job": final_job.to_dict(), "generated_at": time.time(), "matches": entries,
               "preferred": [r.to_dict() for r in verdicts], "attempts": attempts}
    markdown = _render_report(final_job, entries)
    if gaps:
        markdown += "\n## Coverage gaps\n\n" + "\n".join(
            f"- Source {a['file_id']}, {a['intent_id'] or 'Custom Search'}, {a['pass_type']}: {a['outcome']}"
            for a in gaps)
    def commit_files():
        _publish(folder / "manifest.json", json.dumps(entries, ensure_ascii=False, indent=2))
        _publish(folder / "results.json", json.dumps(machine, ensure_ascii=False, indent=2))
        _publish(report, markdown)
    if publish:
        publish(final_job, commit_files)
    else:
        check()
        commit_files()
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
    except OSError:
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
        f"- Observed sources: {job.counts.get('total', 0)}",
        f"- Subtrees of unknown size: {job.counts.get('unknown_subtrees', 0)}",
        f"- Files examined: {job.counts.get('scanned', 0)}",
        f"- Matched files: {len(unique_files)}",
        f"- Matching verdicts: {len(entries)}",
        f"- File errors: {job.counts.get('errored', 0)}",
        "",
    ]

    if not entries:
        lines.extend(["No files met the match threshold.", ""])
    else:
        for label in sorted(by_intent, key=str.casefold):
            lines.extend([f"## {label}", ""])
            lines.extend(_render_entries(by_intent[label]))

    lines.extend(["## Interesting Things", ""])
    if interesting:
        lines.extend(_render_entries(interesting))
    else:
        lines.extend(["No files were specifically flagged as interesting.", ""])

    lines.extend(["## Machine-readable results", "", "See `results.json` in this folder for the complete structured output.", ""])
    return "\n".join(lines)


def _render_entries(entries: list[dict[str, Any]]) -> list[str]:
    lines: list[str] = []
    for entry in entries:
        analysis = entry["analysis"]
        record = entry["file"]
        display_path = record["display_path"] if record is not None else f"[missing file record: {analysis['file_id']}]"
        lines.append(f"- `{display_path}`")
        lines.append(f"  - Score: {analysis['relevance_score']:.2f} ({analysis['pass_type']} pass)")
        if analysis["tags"]:
            lines.append(f"  - Tags: {', '.join(str(tag) for tag in analysis['tags'])}")
        if analysis["reasoning"]:
            lines.append(f"  - Why: {analysis['reasoning']}")
        elif analysis["summary"]:
            lines.append(f"  - Summary: {analysis['summary']}")
        if entry["copied_path"]:
            lines.append(f"  - Copy: `{entry['copied_path']}`")
        elif entry["copy_error"]:
            lines.append(f"  - Copy note: {entry['copy_error']}")
    lines.append("")
    return lines
