"""Choose bounded evidence excerpts while retaining offsets into extracted text."""

import json


_DIVIDER = "\n[Omitted region]\n"


def _encoded_prefix(text, budget):
    return text[:budget].encode()[:budget].decode("utf-8", errors="ignore")


def sample_payload(payload, record, mode, depth):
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
            ranges.append({"start": len(text)-len(tail), "end": len(text),
                           "prompt_start": len(head)+len(_DIVIDER)})
            supplied = head + _DIVIDER + tail
    evidence.text_excerpt = supplied or None
    supplied_chars = sum(r["end"]-r["start"] for r in ranges)
    evidence.truncated = payload.truncated or supplied_chars < len(text)
    metadata = {"size_bytes": record.size_bytes, "mtime": record.mtime}
    for key, value in payload.metadata.items():
        if isinstance(value, (int, float, bool, str)) and key not in metadata:
            proposed = {**metadata, key: value}
            if len(json.dumps(proposed, ensure_ascii=False)) <= 400:
                metadata = proposed
    evidence.metadata = metadata
    details = {"kind": evidence.kind, "text_ranges": ranges, "extracted_chars": len(text),
               "truncated": evidence.truncated, "images_supplied": len(evidence.images_b64)}
    if payload.truncated:
        details["unexamined"] = "Source exceeds extractor coverage"
    elif supplied_chars < len(text):
        details["unexamined"] = "Extracted text exceeds the prompt budget"
    return evidence, ranges, details
