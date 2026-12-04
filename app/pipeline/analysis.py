"""Execute a file's requested targets, preserving the outcome of every attempt."""

import threading
import time
from contextlib import contextmanager
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

from app import db
from app.evidence import preserve_image
from app.extractors.media_binary import extract_any
from app.ollama_client import OllamaUnavailableError
from app.pipeline.coverage import sample_payload
from app.pipeline.verdicts import InvalidVerdict, parse_verdict
from app.prompts import build_custom_prompt, build_detailed_prompt, build_fast_prompt


_condition = threading.Condition()
_active = {}


@contextmanager
def admission(key, capacity, timeout, cancelled):
    deadline = time.monotonic() + timeout
    with _condition:
        while _active.get(key, 0) >= capacity:
            remaining = deadline - time.monotonic()
            if cancelled.is_set() or remaining <= 0:
                raise TimeoutError("provider admission cancelled or expired")
            _condition.wait(min(remaining, 0.1))
        if cancelled.is_set():
            raise TimeoutError("provider admission cancelled")
        _active[key] = _active.get(key, 0) + 1
    try:
        yield
    finally:
        with _condition:
            _active[key] -= 1
            if not _active[key]:
                del _active[key]
            _condition.notify_all()


def _prompt(job, intent, previous, payload, depth):
    if intent is None:
        return build_custom_prompt(job.custom_query, payload, detailed=depth == "detailed")
    if depth == "detailed":
        return build_detailed_prompt(intent, payload, previous.to_dict())
    return build_fast_prompt(intent, payload)


def assess(record, job, settings, client, targets, depth, offline, store, cancelled):
    if not targets:
        return record, None
    model = job.destination_policy.get(depth + "_model") or (
        (settings.ollama_fast_model if depth == "fast" else settings.ollama_detailed_model) or settings.ollama_model)
    recipient = job.destination_policy.get("recipient", settings.ollama_host)
    results = []
    gaps = []
    payload = None
    if not offline.is_set() and not cancelled.is_set():
        try:
            payload = (extract_any(record, settings, detail_level=depth) if store is db
                       else store.extract(record, settings, depth, extract_any))
        except (ValueError, OSError):
            pass

    for intent, previous in targets:
        details = {"requested_model": model}
        if cancelled.is_set():
            outcome = "cancelled"
        elif offline.is_set():
            outcome = "provider_unavailable"
        elif payload is None or payload.metadata.get("error"):
            outcome = "unreadable"
        elif payload.kind == "metadata_only" and intent not in ("forgotten", "cleanup"):
            outcome = "unsupported"
        else:
            evidence, ranges, coverage = sample_payload(payload, record, job.coverage_mode, depth)
            details.update(coverage)
            system, prompt = _prompt(job, intent, previous, evidence, depth)
            try:
                if len((system + prompt).encode()) > 12000:
                    raise InvalidVerdict("prompt exceeds input budget")
                with admission(recipient, settings.ollama_max_concurrency, settings.ollama_timeout_seconds, cancelled):
                    if offline.is_set():
                        raise OllamaUnavailableError("provider unavailable")
                    if evidence.images_b64:
                        reply = client.generate_vision(system=system, prompt=prompt, images_b64=evidence.images_b64, model=model)
                    else:
                        reply = client.generate_text(system=system, prompt=prompt, model=model)
                result = parse_verdict(reply, record, job, intent, depth, evidence, model, client, ranges)
                if store is not db:
                    preserve_image(job, result, evidence)
            except OllamaUnavailableError:
                offline.set()
                outcome = "provider_unavailable"
            except InvalidVerdict as exc:
                outcome = "invalid_response"
                details["reason"] = str(exc)
            except Exception as exc:
                outcome = "provider_failure"
                details["reason"] = type(exc).__name__
            else:
                results.append(result)
                outcome = "verified_match" if result.is_match else "explicit_negative"
                if evidence.truncated and not result.is_match:
                    outcome = "partial"
                if store is db:
                    store.upsert_result(result)
                details["result_id"] = result.id
        if outcome not in ("verified_match", "explicit_negative"):
            gaps.append(outcome)
        if store is not db:
            result = results[-1] if results and details.get("result_id") == results[-1].id else None
            store.commit_attempt(record.id, intent, depth, outcome, details, result)

    record.error_message = ", ".join(sorted(set(gaps))) or None
    record.status = depth + "_done" if results else "error"
    store.upsert_file(record)
    return record, max(results, key=lambda r: r.relevance_score, default=None)


def run_bounded(records, process, on_progress, limit, cancelled):
    iterator = iter(records)
    pending = set()
    with ThreadPoolExecutor(max_workers=limit) as executor:
        while True:
            while len(pending) < limit and not cancelled.is_set():
                record = next(iterator, None)
                if record is None:
                    break
                pending.add(executor.submit(process, record))
            if not pending:
                return
            completed, pending = wait(pending, return_when=FIRST_COMPLETED)
            for future in completed:
                on_progress(*future.result())
