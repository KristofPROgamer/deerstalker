"""Execute a file's requested targets, preserving the outcome of every attempt."""

import threading
import time
from contextlib import contextmanager, nullcontext
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

from app import db
from app.evidence import preserve_image
from app.extractors.media_binary import extract_any
from app.models import ASSESSMENT_OUTCOMES
from app.pipeline.coverage import sample_payload
from app.pipeline.verdicts import InvalidVerdict, parse_verdict
from app.prompts import build_custom_prompt, build_detailed_prompt, build_fast_prompt
from app.provider_errors import AgentInputTooLarge, ProviderOutageError
from app.provider_reply import AdapterReply


_condition = threading.Condition()
_active = {}
_PROMPT_BYTES = 12_000


class PromptBudgetExceeded(ValueError):
    """The assembled prompt would exceed the application dispatch limit."""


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


def assess(record, job, settings, client, targets, depth, offline, store, cancelled, *, prepared=None):
    if not targets:
        return record, None
    model = job.destination_policy.get(depth + "_model") or (
        (settings.ollama_fast_model if depth == "fast" else settings.ollama_detailed_model) or settings.ollama_model)
    recipient = job.destination_policy.get("recipient", settings.ollama_host)
    results = []
    gaps = []
    payload = None
    if prepared is not None:
        payload = prepared[0]
    elif not offline.is_set() and not cancelled.is_set():
        try:
            payload = (extract_any(record, settings, detail_level=depth) if store is db
                       else store.extract(record, settings, depth, extract_any, cancelled=cancelled))
        except (ValueError, OSError):
            pass

    for intent, previous in targets:
        details = {"requested_model": model, "provider_invoked": False}
        if cancelled.is_set():
            outcome = "cancelled"
        elif offline.is_set():
            outcome = "provider_unavailable"
            details["reason"] = "Selected provider is unavailable for this case"
        elif payload is None or payload.metadata.get("error"):
            outcome = "unreadable"
            details.update(record.coverage.get(depth, {}))
        elif payload.kind == "metadata_only" and intent not in ("forgotten", "cleanup"):
            outcome = "unsupported"
            details.update(record.coverage.get(depth, {}))
        else:
            age_reference = job.created_at if intent in ("forgotten", "cleanup") else None
            evidence, ranges, coverage = prepared if prepared is not None else sample_payload(
                payload, record, job.coverage_mode, depth, case_started_at=age_reference,
            )
            details.update(coverage)
            system, prompt = _prompt(job, intent, previous, evidence, depth)
            try:
                if len((system + prompt).encode()) > _PROMPT_BYTES:
                    raise PromptBudgetExceeded
                # AgentPool owns remote admission across all cases. Hybrid calls
                # separately acquire the same local gate as local-only cases.
                gate = nullcontext() if prepared is not None else admission(
                    recipient, settings.ollama_max_concurrency, settings.ollama_timeout_seconds, cancelled)
                with gate:
                    if offline.is_set():
                        raise ProviderOutageError("Selected provider is unavailable for this case")
                    try:
                        if prepared is not None:
                            reply = client.dispatch(store, record, intent, depth, details, system,
                                                    prompt, model, evidence.images_b64)
                        elif evidence.images_b64:
                            details["provider_invoked"] = True
                            reply = client.generate_vision(system=system, prompt=prompt, images_b64=evidence.images_b64, model=model)
                        else:
                            details["provider_invoked"] = True
                            reply = client.generate_text(system=system, prompt=prompt, model=model)
                    except ProviderOutageError:
                        # Latch before releasing the slot so queued work sees the outage.
                        offline.set()
                        raise
                if isinstance(reply, AdapterReply):
                    details.update({key: value for key, value in reply.provenance().items() if value is not None})
                    details["requested_model"] = reply.requested_model or model
                result = parse_verdict(reply, record, job, intent, depth, evidence, model, client, ranges)
                if store is not db:
                    preserve_image(job, result, evidence)
            except (AgentInputTooLarge, PromptBudgetExceeded) as exc:
                outcome = "partial"
                details["truncated"] = True
                details["reason"] = ("Input exceeds the approved worker context limit"
                                     if isinstance(exc, AgentInputTooLarge)
                                     else f"Assembled prompt exceeds the {_PROMPT_BYTES:,}-byte dispatch limit")
                details.setdefault("unexamined_ranges", []).append({
                    "unit": "prompt", "component": "Entire model input", "reason": details["reason"],
                })
            except ProviderOutageError as exc:
                outcome = "provider_unavailable"
                details["reason"] = "Selected provider exhausted its available requests"
                if exc.status_code is not None:
                    details["http_status"] = exc.status_code
            except InvalidVerdict as exc:
                outcome = "invalid_response"
                details["reason"] = str(exc)
            except InterruptedError:
                outcome = "cancelled" if cancelled.is_set() else "provider_failure"
            except Exception as exc:
                outcome = "provider_failure"
                details["reason"] = type(exc).__name__
            else:
                results.append(result)
                outcome = "candidate_match" if result.is_match else "explicit_negative"
                if evidence.truncated and not result.is_match:
                    outcome = "partial"
                if store is db:
                    store.upsert_result(result)
                details["result_id"] = result.id
                details["model_relation"] = result.model_relation
                if result.review_status:
                    details["review_status"] = result.review_status
        if outcome not in ASSESSMENT_OUTCOMES:
            gaps.append(outcome)
        if store is not db:
            result = results[-1] if results and details.get("result_id") == results[-1].id else None
            store.commit_attempt(record.id, intent, depth, outcome, details, result)
            if prepared is not None:
                client.acknowledge(details)

    if prepared is not None:
        return results, gaps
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
