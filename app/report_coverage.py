"""Build a standalone index from durable sources and their analysis attempts."""
from collections import defaultdict
from html import escape
import re

from app.intents import INTENTS
from app.models import ASSESSMENT_OUTCOMES


def summarize(records, attempts):
    by_source = defaultdict(list)
    successful_targets = set()
    successful_passes = 0
    for attempt in attempts:
        by_source[attempt["file_id"]].append(attempt)
        if attempt["details"].get("result_id"):
            successful_targets.add((attempt["file_id"], attempt["intent_id"]))
            successful_passes += 1

    sources = []
    for record in records:
        history = by_source[record.id]
        unknown = "subtree size unknown" in (record.error_message or "")
        sources.append({
            "file_id": record.id,
            "occurrence_id": record.occurrence_id,
            "source_archive_id": record.source_archive_id,
            "display_path": record.display_path,
            "size_bytes": None if unknown else record.size_bytes,
            "observed_sha256": record.observed_sha256,
            "digest_ranges": record.digest_ranges,
            "status": record.status,
            "read_status": record.read_status,
            "source_reason": record.error_message,
            "unknown_subtree_size": unknown,
            "coverage": record.coverage,
            "attempts": history,
        })
    counts = {
        "read_sources": sum(bool(source["observed_sha256"]) for source in sources),
        "assessed_sources": len({file_id for file_id, _ in successful_targets}),
        "assessed_targets": len(successful_targets),
        "successful_passes": successful_passes,
    }
    return sources, counts


def _literal(value):
    return "<code>" + escape(re.sub(r"[\r\n\t]", " ", str(value))) + "</code>"


def append_markdown(markdown, sources):
    """Include human-readable names and durable IDs for partial and missing scope."""
    lines = []
    for source in sources:
        attempts = source["attempts"]
        gaps = [attempt for attempt in attempts if attempt["outcome"] not in ASSESSMENT_OUTCOMES
                or attempt["details"].get("truncated")]
        if not gaps and not source["source_reason"] and attempts:
            continue
        attributes = [_literal(source["display_path"]), _literal(source["file_id"])]
        if source["unknown_subtree_size"]:
            attributes.append("subtree size unknown")
        lines.append("- " + " · ".join(attributes))
        if source["source_reason"]:
            lines.append("  - " + _literal(source["source_reason"]))
        if not attempts:
            lines.append("  - No analysis attempt was recorded for this entry.")
        for attempt in gaps:
            intent = INTENTS.get(attempt["intent_id"])
            label = intent.label if intent else attempt["intent_id"] or "Custom search"
            details = attempt["details"]
            values = [label, attempt["pass_type"], attempt["outcome"].replace("_", " ")]
            reason = details.get("reason") or details.get("unexamined")
            if reason:
                values.append(reason)
            lines.append("  - " + " · ".join(_literal(value) for value in values))
            for region in details.get("unexamined_ranges", []):
                fields = [region.get("component") or region.get("unit")]
                if region.get("start") is not None:
                    fields.append(f"{region['start']}–{region.get('end', 'unknown')}")
                fields.append(region.get("reason"))
                lines.append("    - Unexamined " + " · ".join(_literal(value) for value in fields if value))
    if not lines:
        return markdown
    return markdown + "\n## Coverage and source gaps\n\n" + "\n".join(lines) + "\n"
