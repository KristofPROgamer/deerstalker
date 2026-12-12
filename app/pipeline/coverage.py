"""Choose bounded evidence excerpts while retaining offsets and omissions.

Byte and extracted character ranges are zero-based and half-open. Structural
indices (page, frame, line, worksheet row, block, slide) are one-based and
inclusive. A missing end means that the reader did not establish the bound.
"""

import json
import math


_DIVIDER = "\n[Omitted region]\n"
MAX_ENCODED_IMAGE_BYTES = 4 * 1024**2


def _encoded_prefix(text, budget):
    return text[:budget].encode()[:budget].decode("utf-8", errors="ignore")


def _modification_facts(record, case_started_at):
    source = record.coverage.get("source_metadata")
    if source is not None:
        timestamp, origin = source.get("source_mtime"), source.get("mtime_source")
    elif record.is_from_archive:
        # A legacy archive observation can contain the temporary file timestamp.
        timestamp, origin = None, None
    else:
        timestamp, origin = record.mtime, "filesystem"
    if type(timestamp) not in (int, float) or not math.isfinite(timestamp) or not origin:
        return {"mtime_source": "unavailable"}
    facts = {"mtime_source": origin, "mtime": timestamp}
    if case_started_at is not None and timestamp <= case_started_at:
        facts["mtime_age_days_at_case_start"] = int((case_started_at - timestamp) // 86400)
    return facts


def sample_payload(payload, record, mode, depth, *, case_started_at=None):
    evidence = payload.model_copy(deep=False)
    text = evidence.text_excerpt or ""
    head = _encoded_prefix(text, 3072)
    ranges = [{"start": 0, "end": len(head), "prompt_start": 0}]
    supplied = head
    if mode == "deeper" and depth == "detailed":
        head = _encoded_prefix(text, 4096)
        ranges[0]["end"] = len(head)
        supplied = head
        if len(head) < len(text):
            # The tail stays anchored to the end of the extracted text. The
            # gap marker keeps unrelated fragments from forming a fake quote.
            remaining = text[max(len(head), len(text) - 3840):]
            tail = remaining.encode()[-3840:].decode("utf-8", errors="ignore")
            start = len(text) - len(tail)
            if tail:
                # Only insert a divider for an actual discontinuity.
                joiner = _DIVIDER if start > len(head) else ""
                ranges.append({"start": start, "end": len(text), "prompt_start": len(head) + len(joiner)})
                supplied = head + joiner + tail
                if not joiner:
                    ranges[:] = [{"start": 0, "end": len(text), "prompt_start": 0}]
    evidence.text_excerpt = supplied or None
    unexamined = list(payload.metadata.get("unexamined_ranges", []))
    start = 0
    for covered in [*ranges, {"start": len(text), "end": len(text)}]:
        if start < covered["start"]:
            unexamined.append({"unit": "extracted_char", "start": start, "end": covered["start"],
                               "reason": "prompt text sample limit"})
        start = covered["end"]
    image_origins = {region["image"]: region for region in payload.metadata.get("coverage", {}).get("image_regions", [])}
    encoded_bytes = 0
    kept_images = 0
    for image in payload.images_b64:
        if encoded_bytes + len(image) > MAX_ENCODED_IMAGE_BYTES:
            break
        encoded_bytes += len(image)
        kept_images += 1
    evidence.images_b64 = payload.images_b64[:kept_images]
    for index in range(kept_images + 1, len(payload.images_b64) + 1):
        source = image_origins.get(index, {})
        unexamined.append({"unit": "image_derivative", "start": index, "end": index,
                           "reason": "vision request byte limit",
                           **{key: source[key] for key in ("page", "frame") if key in source}})
    evidence.truncated = payload.truncated or bool(unexamined)

    source_metadata = _modification_facts(record, case_started_at)
    metadata = {"size_bytes": record.size_bytes, **source_metadata}
    for key, value in payload.metadata.items():
        if isinstance(value, (int, float, bool, str)) and key not in metadata:
            if key in {"mtime", "mtime_age_days_at_case_start"}:
                # Only the source observation can establish these facts.
                continue
            proposed = {**metadata, key: value}
            if len(json.dumps(proposed, ensure_ascii=False)) <= 400:
                metadata = proposed
    evidence.metadata = metadata
    details = {"kind": evidence.kind, "text_ranges": ranges, "extracted_chars": len(text),
               "truncated": evidence.truncated, "images_supplied": len(evidence.images_b64),
               "image_bytes_supplied": encoded_bytes, "unexamined_ranges": unexamined,
               "source_metadata": source_metadata}
    if payload.truncated:
        details["unexamined"] = "Source exceeds extractor coverage"
    elif unexamined:
        details["unexamined"] = "Extracted content exceeds the request budget"
    return evidence, ranges, details
