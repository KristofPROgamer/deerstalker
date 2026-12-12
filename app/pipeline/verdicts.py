"""Validate a provider judgement against the exact payload sent for this attempt."""

import base64
import hashlib
import math
import time
import uuid

from app.models import AnalysisResult
from app.provider_reply import AdapterReply


class InvalidVerdict(ValueError):
    pass


def _locator(evidence, payload, ranges):
    if not isinstance(evidence, dict):
        raise InvalidVerdict("evidence must be an object")
    if quote := evidence.get("quote"):
        if not isinstance(quote, str) or not quote.strip() or len(quote) > 1024:
            raise InvalidVerdict("invalid quote")
        text = payload.text_excerpt or ""
        start = text.find(quote)
        if start < 0:
            raise InvalidVerdict("quote absent from supplied excerpt")
        for region in ranges:
            relative = start - region["prompt_start"]
            if 0 <= relative and relative + len(quote) <= region["end"] - region["start"]:
                source_start = region["start"] + relative
                return {"kind": "text", "start": source_start, "end": source_start + len(quote),
                        "quote": quote, "prompt_offset": start,
                        "excerpt_sha256": hashlib.sha256(text.encode()).hexdigest()}
        raise InvalidVerdict("quote crosses an unexamined region")
    if "image" in evidence:
        image, box = evidence["image"], evidence.get("box")
        if type(image) is not int or not 1 <= image <= len(payload.images_b64):
            raise InvalidVerdict("image index outside supplied images")
        if "box" in evidence and (not isinstance(box, list) or len(box) != 4
                or not all(type(v) in (float, int) and 0 <= v <= 1 for v in box)
                or box[0] >= box[2] or box[1] >= box[3]):
            raise InvalidVerdict("invalid normalized image region")
        return {"kind": "image", "image": image, "box": box, "scope": "region" if box else "whole_image",
                "sha256": hashlib.sha256(base64.b64decode(payload.images_b64[image-1])).hexdigest()}
    if "metadata_key" in evidence:
        key = evidence["metadata_key"]
        if (not isinstance(key, str) or key not in payload.metadata or "metadata_value" not in evidence
                or type(evidence["metadata_value"]) is not type(payload.metadata[key])
                or evidence["metadata_value"] != payload.metadata[key]):
            raise InvalidVerdict("metadata value absent from supplied metadata")
        return {"kind": "metadata", "key": key, "value": evidence["metadata_value"]}
    if evidence:
        raise InvalidVerdict("unknown evidence pointer")
    return {}


def _include_source_regions(locator, record, pass_type):
    coverage = record.coverage.get(pass_type, {}).get("coverage", {})
    if locator.get("kind") == "text":
        regions = [region for region in coverage.get("text_regions", [])
                   if region["start"] < locator["end"] and region["end"] > locator["start"]]
    elif locator.get("kind") == "image":
        regions = [region for region in coverage.get("image_regions", []) if region["image"] == locator["image"]]
    else:
        return
    if regions:
        locator["source_regions"] = regions


def parse_verdict(response, record, job, intent_id, pass_type, payload, model, client, ranges):
    attested = isinstance(response, AdapterReply)
    if attested and response.model_identity == "mismatch":
        raise InvalidVerdict("Provider reported a model inconsistent with the requested model")
    if not isinstance(response, dict) or "_parse_error" in response:
        raise InvalidVerdict("provider did not return valid JSON")
    score = response.get("relevance_score")
    tags = response.get("tags")
    relation = response.get("relation")
    if type(score) not in (int, float) or not math.isfinite(score) or not 0 <= score <= 1:
        raise InvalidVerdict("score outside the supported range")
    if type(response.get("flagged_interesting")) is not bool:
        raise InvalidVerdict("review flag must be boolean")
    if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
        raise InvalidVerdict("tags must be strings")
    if not all(isinstance(response.get(k), str) and response[k].strip() for k in ("reasoning", "summary")):
        raise InvalidVerdict("missing summary or reasoning")
    if relation not in ("supports", "contradicts", "mentions", "absent"):
        raise InvalidVerdict("missing or invalid relation")
    locator = _locator(response.get("evidence"), payload, ranges)
    if relation != "absent" and not locator:
        raise InvalidVerdict("missing evidence pointer")
    _include_source_regions(locator, record, pass_type)
    # A grounded pointer identifies the source material. The relation is still
    # a model assertion, including when a sentence has several entities or clauses.
    candidate = relation == "supports" and score >= 0.5
    review_status = "pending" if relation == "supports" or response["flagged_interesting"] else None
    provenance = response.provenance() if attested else {"provider": type(client).__name__}
    return AnalysisResult(
        id=str(uuid.uuid4()), file_id=record.id, job_id=job.id, intent_id=intent_id,
        pass_type=pass_type, tags=tags, relevance_score=score, summary=response["summary"],
        reasoning=response["reasoning"], flagged_interesting=response["flagged_interesting"],
        affirmative=candidate, relation=relation, model_relation=relation, review_status=review_status,
        locator=locator,
        input_partial=payload.truncated,
        model_used=response.model if attested else model,
        requested_model=(response.requested_model or model) if attested else model,
        created_at=time.time(), **provenance,
    )
