# Findings and P0 release gate

The original register supplies the acceptance text, priority and dependency lists. Verification applies to the inputs and configuration in the cited receipts. A passing named test can coexist with a failed finding when another normal path violates its acceptance condition. Machine-readable rows also retain the original locations, dependencies and observations. [Original register · workspace receipt](EVIDENCE.md#r-991593fd8f5da5) · [Machine-readable matrix](requirements.json)

## P0 decision

| Finding | Disposition | Observation |
|---|---|---|
| ACC-01 | Verified on the stated scope | Windows ZIP collision, duplicate entry, sanitization and nested provenance cases pass. The 16 copied matched leaves agreed with their individual source hashes in both runs. |
| ACC-02 | Verified on the stated scope | Both original mutation tests detected a mismatch, including same size and timestamp. Copies in the independent corpus had verified content. This verifies the analyzed revision from the point of observation. |
| ACC-03 | Verified on the stated scope | Both passes reject invalid fields or fabricated locators. A failed detailed pass retained the good fast result. Real image abstention varied in reason. Semantic false confirmations are assessed separately under ACC-08. |
| ACC-04 | Incorrect or acceptance contradicted | The DB/API preserve several failures, but exported gaps for two files had only opaque IDs and no source table. Four omitted positive signals produced explicit negatives without coverage warnings. An investigator cannot reconcile all selected sources from the exports. |
| RUN-01 | Verified on the stated scope | Historical observations, digest, verdict and counts survived changed path, rescanning, deletion and reopening in the tested cases. Legacy sources are marked unverified. Distinct-case overlap and migration passed. |
| RUN-02 | Verified on the stated scope | Blocking the fast, detailed and copying phases, cancelling twice and reopening preserved the committed partial view. Native partial review passed. The separate post-publication crash failure is RUN-03. |
| RUN-03 | Incorrect or acceptance contradicted | Four original forced-exit checkpoints are recoverable. The previously untested window after results.json or Markdown publication leaves disk saying done and SQLite interrupted after two startups. |
| RUN-04 | Partially implemented | Five-file outage marked failed and produced zero assessed targets. An actual local HTTP 503 retried three times per file, 15 generations and 45 total requests. The global short circuit depends on exception type. File-level examined counts can be positive during a complete outage. |
| RUN-09 | Partially implemented | Generated content cannot set saved provider identity. The local adapter saves requested spelling and a preflight tag digest. The server-reported model alias is omitted. Distinct requested passes worked, but the record cannot establish dispatch-time model identity in general. |
| RUN-10 | Verified on the stated scope | Injected separate stores retained both jobs and counts under overlap. Legacy data reopened under the actual earlier code in a restored copy. |
| SEC-01 | Verified on the stated scope | Keys and proxy variables present, real local HTTP through retry and both passes reached the private listener alone. Intercepted opted-in commercial transports checked the named recipient. Live vendor behavior remains a separate gate. |
| SEC-02 | Verified on the stated scope | Non-elevated native case and folder picker passed. Independent API access denied in the owned-session tests. Actual batch-launched native library returned the authorized empty state. |
| UI-01 | Verified on the stated scope | Edge observed zero initial roots and exact one- and two-root request bodies for distinct inputs. Windows spelling aliases are separately tracked. |
| UI-02 | Verified on the stated scope | All five setup resources failed independently in injected browser scenarios. Retry stayed on live setup. Offline/retry also exercised in native window. |

## Individual findings

### ACC-01 · Distinct archive members share staged bytes on Windows

**P0 · WP-04 · Verified on the stated scope**

Original acceptance — Both case variants, duplicate entry names and sanitized-name collisions retain separate identities with correct bytes or explicit unsupported outcomes. Nested lineage survives cleanup.

Observed — Windows ZIP collision, duplicate entry, sanitization and nested provenance cases pass. The 16 copied matched leaves agreed with their individual source hashes in both runs.

Action — Maintain per-reader conformance when adding optional formats.

Implementation — [app/archives.py:239](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/archives.py#L239) · [app/output.py:25](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/output.py#L25)

Receipts — [control/integrated311.log](control/suite-results.json) · [control/integrated314.log](control/suite-results.json) · [quality/replay.json](quality/replay.json)

### ACC-02 · A source can change between analysis and export

**P0 · WP-03, WP-04 · Verified on the stated scope**

Original acceptance — Changed same-size/same-mtime and different-size sources are both detected. No exported match claims a digest or revision different from the one analyzed.

Observed — Both original mutation tests detected a mismatch, including same size and timestamp. Copies in the independent corpus had verified content. This verifies the analyzed revision from the point of observation.

Action — Keep same-size and changed-size controls across every copy path.

Implementation — [app/case_store.py:478](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/case_store.py#L478) · [app/output.py:150](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/output.py#L150)

Receipts — [control/integrated311.log](control/suite-results.json) · [control/integrated314.log](control/suite-results.json) · [quality/replay.json](quality/replay.json)

### ACC-03 · Malformed verdicts are persisted as successful findings or negatives

**P0 · WP-05 · Verified on the stated scope**

Original acceptance — Both passes reject nonfinite scores, missing required fields, textual booleans and parser-error envelopes. Invalid detailed attempts preserve visible preliminary evidence and failure history.

Observed — Both passes reject invalid fields or fabricated locators. A failed detailed pass retained the good fast result. Real image abstention varied in reason. Semantic false confirmations are assessed separately under ACC-08.

Action — Keep protocol and entailment tests separate.

Implementation — [app/pipeline/verdicts.py:57](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/pipeline/verdicts.py#L57) · [app/pipeline/analysis.py:48](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/pipeline/analysis.py#L48)

Receipts — [control/integrated311.log](control/suite-results.json) · [control/integrated314.log](control/suite-results.json) · [quality/semantic-checks.json](quality/semantic-checks.json) · [quality/live.json](quality/live.json)

### ACC-04 · Coverage omissions disappear from case outcomes

**P0 · WP-05 · Incorrect or acceptance contradicted**

Original acceptance — All sampled failure cases receive durable scoped outcomes in API and exports. Known skips reconcile with discovered counts. Unknown subtree counts stay unknown and a valid target remains visible.

Observed — The DB/API preserve several failures, but exported gaps for two files had only opaque IDs and no source table. Four omitted positive signals produced explicit negatives without coverage warnings. An investigator cannot reconcile all selected sources from the exports.

Action — Publish a complete ID-to-source index, emit source-component coverage, and reconcile absent, failed and assessed inputs across every view.

Implementation — [app/output.py:101](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/output.py#L101) · [app/case_store.py:478](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/case_store.py#L478) · [app/pipeline/analysis.py:48](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/pipeline/analysis.py#L48)

Receipts — [quality/standalone-export.json](quality/standalone-export.json) · [quality/replay.json](quality/replay.json) · [runtime/runtime-probes.json](runtime/runtime-probes.json)

### RUN-01 · A later scan changes an earlier case’s source record

**P0 · WP-03 · Verified on the stated scope**

Original acceptance — Reopening A before and after modifying, removing or rescanning its path in B yields the same A observation, digest if available, verdicts and counts. Concurrent jobs pass the same check.

Observed — Historical observations, digest, verdict and counts survived changed path, rescanning, deletion and reopening in the tested cases. Legacy sources are marked unverified. Distinct-case overlap and migration passed.

Action — Retain these controls alongside alias and restart regressions.

Implementation — [app/case_store.py:300](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/case_store.py#L300) · [app/case_store.py:554](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/case_store.py#L554)

Receipts — [control/integrated311.log](control/suite-results.json) · [control/integrated314.log](control/suite-results.json) · [runtime/runtime-probes.json](runtime/runtime-probes.json)

### RUN-02 · Cancellation is terminal before active writes finish

**P0 · WP-06 · Verified on the stated scope**

Original acceptance — Block calls in both passes, cancel twice, then release them. Terminal results and counters agree and never change. The UI can open the retained partial case.

Observed — Blocking the fast, detailed and copying phases, cancelling twice and reopening preserved the committed partial view. Native partial review passed. The separate post-publication crash failure is RUN-03.

Action — Keep repeated-cancel, drain and terminal immutability tests.

Implementation — [app/pipeline/orchestrator.py:216](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/pipeline/orchestrator.py#L216) · [app/case_store.py:228](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/case_store.py#L228)

Receipts — [control/integrated311.log](control/suite-results.json) · [control/integrated314.log](control/suite-results.json) · [runtime/native/native-views.json](runtime/native/native-views.json)

### RUN-03 · Interrupted jobs remain active after restart

**P0 · WP-06 · Incorrect or acceptance contradicted**

Original acceptance — Kill disposable workers during discovery, each pass and finalization. Restart twice. No abandoned job remains active, and no partial report becomes complete.

Observed — Four original forced-exit checkpoints are recoverable. The previously untested window after results.json or Markdown publication leaves disk saying done and SQLite interrupted after two startups.

Action — Add recoverable generation/commit state and kill at every file and DB publication boundary.

Implementation — [app/output.py:110](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/output.py#L110) · [app/pipeline/orchestrator.py:248](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/pipeline/orchestrator.py#L248) · [app/case_store.py:191](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/case_store.py#L191)

Receipts — [control/consistency.json](control/consistency.json) · [control/integrated311.log](control/suite-results.json) · [control/integrated314.log](control/suite-results.json)

### RUN-04 · Total inference outage produces a completed case

**P0 · WP-05 · Partially implemented**

Original acceptance — A complete outage yields zero assessed targets, a failed case and bounded attempts. A mid-run outage preserves successful verdicts and exposes all remaining targets with reasons.

Observed — Five-file outage marked failed and produced zero assessed targets. An actual local HTTP 503 retried three times per file, 15 generations and 45 total requests. The global short circuit depends on exception type. File-level examined counts can be positive during a complete outage.

Action — Define provider-wide outage semantics for transport/status failures, retain bounded backoff and truthful assessed counts; test a mid-run 503.

Implementation — [app/pipeline/analysis.py:48](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/pipeline/analysis.py#L48) · [app/output.py:92](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/output.py#L92)

Receipts — [control/integrated311.log](control/suite-results.json) · [control/integrated314.log](control/suite-results.json) · [supply/provider-check.json](supply/provider-check.json) · [runtime/runtime-probes.json](runtime/runtime-probes.json)

### RUN-09 · Recorded model identity can come from generated output or a mutable slot label

**P0 · WP-05 · Partially implemented**

Original acceptance — An extra response field cannot alter saved provider identity. Changing a model between passes is reflected in the results. Reordering credentials never changes identity shown for earlier verdicts.

Observed — Generated content cannot set saved provider identity. The local adapter saves requested spelling and a preflight tag digest. The server-reported model alias is omitted. Distinct requested passes worked, but the record cannot establish dispatch-time model identity in general.

Action — Persist requested, reported, and independently observed digest fields with their source and uncertainty; exercise alias change.

Implementation — [app/ollama_client.py:220](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/ollama_client.py#L220) · [app/pipeline/verdicts.py:57](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/pipeline/verdicts.py#L57)

Receipts — [supply/provider-check.json](supply/provider-check.json) · [quality/live.json](quality/live.json) · [control/integrated311.log](control/suite-results.json) · [control/integrated314.log](control/suite-results.json)

### RUN-10 · Overlapping jobs with different data directories write to the wrong store

**P0 · WP-03 · Verified on the stated scope**

Original acceptance — Two interleaved jobs with separate data dirs either retain complete isolated state or the second is explicitly refused before writing. Legacy single-store startup and multi-job access remain covered.

Observed — Injected separate stores retained both jobs and counts under overlap. Legacy data reopened under the actual earlier code in a restored copy.

Action — Keep default-store and explicit-store tests around all API entry points.

Implementation — [app/pipeline/orchestrator.py:65](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/pipeline/orchestrator.py#L65) · [app/case_store.py:215](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/case_store.py#L215)

Receipts — [control/integrated311.log](control/suite-results.json) · [control/integrated314.log](control/suite-results.json) · [runtime/runtime-probes.json](runtime/runtime-probes.json)

### SEC-01 · A local-looking investigation can dispatch content to a commercial provider

**P0 · WP-02 · Verified on the stated scope**

Original acceptance — Dummy credentials present, both passes and all retries in a local-only case produce zero external requests. A nonlocal destination or cloud model is refused. Opt-in case records actual recipient.

Observed — Keys and proxy variables present, real local HTTP through retry and both passes reached the private listener alone. Intercepted opted-in commercial transports checked the named recipient. Live vendor behavior remains a separate gate.

Action — Repeat these checks at each adapter change and keep live credentials outside routine tests.

Implementation — [app/destinations.py:19](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/destinations.py#L19) · [app/pipeline/orchestrator.py:88](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/pipeline/orchestrator.py#L88) · [app/ollama_client.py:220](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/ollama_client.py#L220)

Receipts — [supply/provider-check.json](supply/provider-check.json) · [control/integrated311.log](control/suite-results.json) · [control/integrated314.log](control/suite-results.json)

### SEC-02 · Normal launch gives a local HTTP service and its parsers administrator privileges

**P0 · WP-02 · Verified on the stated scope**

Original acceptance — Ordinary synthetic case and picker pass without elevation. Independent local session gets no case data/actions. Existing authorized desktop workflows pass.

Observed — Non-elevated native case and folder picker passed. Independent API access denied in the owned-session tests. Actual batch-launched native library returned the authorized empty state.

Action — Maintain non-elevated native smoke on qualified profiles.

Implementation — [main.py:31](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/main.py#L31) · [app/desktop_session.py:10](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/desktop_session.py#L10) · [starter.bat:1](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/starter.bat#L1)

Receipts — [control/integrated311.log](control/suite-results.json) · [control/integrated314.log](control/suite-results.json) · [runtime/picker.log · workspace receipt](EVIDENCE.md#r-af7cdbbd49a323) · [runtime/native/native-views.json](runtime/native/native-views.json) · [control/starter-prepared-uia.json](control/starter-prepared-uia.json)

### UI-01 · Setup silently includes Home when a folder is added

**P0 · WP-02, WP-10 · Verified on the stated scope**

Original acceptance — New setup contains zero selected roots. Adding just fixture/new posts exactly that one path. Explicitly selecting both posts both.

Observed — Edge observed zero initial roots and exact one- and two-root request bodies for distinct inputs. Windows spelling aliases are separately tracked.

Action — Retain these request-level checks and deduplicate aliases in the backend.

Implementation — [frontend/static/js/setup.js:99](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/frontend/static/js/setup.js#L99) · [frontend/static/js/setup.js:174](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/frontend/static/js/setup.js#L174)

Receipts — [runtime/browser/case-browser.json](runtime/browser/case-browser.json)

### UI-02 · A setup service failure opens a demonstration investigation

**P0 · WP-02, WP-10 · Verified on the stated scope**

Original acceptance — An injected error on each setup resource either permits the unaffected workflow or gives an actionable failure. It never implicitly activates sample mode.

Observed — All five setup resources failed independently in injected browser scenarios. Retry stayed on live setup. Offline/retry also exercised in native window.

Action — Retain per-resource faults alongside real backend checks.

Implementation — [frontend/static/js/setup.js:47](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/frontend/static/js/setup.js#L47)

Receipts — [runtime/browser/case-browser.json](runtime/browser/case-browser.json) · [runtime/native/native-views.json](runtime/native/native-views.json)

### ACC-05 · Fast sampling hides evidence beyond the first view

**P1 · WP-08 · Incorrect or acceptance contradicted**

Original acceptance — Recover the supported fixture evidence within documented budgets, or mark its regions unexamined. Submit zero over-budget requests. Measure case-level precision/recall and files/minute against the same corpus.

Observed — Bounded 16/24, deeper 19/24. Four known positives still had neither detection nor an adequate unexamined-region marker. The successful 18-file holdout uses narrower signals. Static byte limits do not establish token/visual budgeting for each model.

Action — Enumerate supported subcomponents, persist included and excluded ranges, and validate budgets on a blind stratified corpus.

Implementation — [app/pipeline/coverage.py:13](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/pipeline/coverage.py#L13) · [app/extractors/text_docs.py:557](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/extractors/text_docs.py#L557) · [app/extractors/media_binary.py:351](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/extractors/media_binary.py#L351)

Receipts — [quality/replay.json](quality/replay.json) · [quality/holdout-replay.json](quality/holdout-replay.json) · [quality/QUALITY.md](quality/QUALITY.md)

### ACC-07 · Phone staging accepts an incomplete copy of known size

**P1 · WP-04 · Partially implemented**

Original acceptance — Known short, oversized, delayed and disconnected transfers never enter inference as complete. Exact-size and multiple-batch paths still preserve the correct bytes. Verify representative physical hardware.

Observed — Short, oversized and stalled transfers are rejected and two synthetic batches preserve copied hashes. A delayed synthetic transfer that allocates its final size produced a pending file record with the wrong bytes. Physical completion semantics remain unknown.

Action — Require a reliable transfer-complete signal or verified immutable byte stream before release; complete the known-hash phone gate.

Implementation — [app/portable_devices.py:410](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/portable_devices.py#L410) · [app/portable_devices.py:440](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/portable_devices.py#L440)

Receipts — [control/transfer.json](control/transfer.json) · [control/integrated311.log](control/suite-results.json) · [control/integrated314.log](control/suite-results.json)

### ACC-08 · Findings lack source-local evidence anchors

**P1 · WP-03, WP-05, WP-08 · Incorrect or acceptance contradicted**

Original acceptance — A fact unsupported by its supplied source never appears as confirmed. Reviewers can reopen checked text spans and supplied visual context for each supported finding. A correct quote that explicitly negates the lead cannot establish an affirmative match.

Observed — Real model exported a prospective and a superseded observation as current evidence. A genuine positive was suppressed by an unrelated negation. An in-range quote, box or metadata field alone cannot certify the claim.

Action — Distinguish source-grounded citation from verified entailment in API/UI/reports and add independently labeled review cases.

Implementation — [app/pipeline/verdicts.py:17](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/pipeline/verdicts.py#L17) · [app/pipeline/verdicts.py:77](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/pipeline/verdicts.py#L77) · [app/evidence.py](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/evidence.py)

Receipts — [quality/semantic-checks.json](quality/semantic-checks.json) · [quality/live.json](quality/live.json)

### ACC-09 · Export completion and copy outcomes disagree with the final case

**P1 · WP-04, WP-06 · Incorrect or acceptance contradicted**

Original acceptance — DB/API and machine report agree on final outcome, artifact locations and copy counts. Repeated finalization creates no duplicate evidence. Interrupted publication is recoverable.

Observed — Normal and changed-source copy rows reconcile. Interruption between file publication and DB terminal commit produces contradictory exported status. Restart can also skip an originally copied match whose copy no longer exists.

Action — Journal finalization, reconcile on reopen, verify actual retained bytes before skipping, and repeat all interruption points.

Implementation — [app/output.py:50](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/output.py#L50) · [app/output.py:92](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/output.py#L92) · [app/pipeline/orchestrator.py:248](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/pipeline/orchestrator.py#L248)

Receipts — [control/consistency.json](control/consistency.json) · [control/integrated311.log](control/suite-results.json) · [control/integrated314.log](control/suite-results.json)

### ACC-10 · Scans include application-owned output inside a selected root

**P1 · WP-04 · Verified on the stated scope**

Original acceptance — Scanning a parent of state/output/staging yields zero generated case files. Relative and alias paths resolve to the same exclusion. Symlink and Windows junction outcomes have dedicated platform checks.

Observed — Owned state/staging exclusions, Windows junction diversion, and offline attributes pass on this host. Windows case-spelling duplicates of a genuine permitted path are a separate counting defect.

Action — Exercise both file and directory aliases again on supported filesystem variants.

Implementation — [app/scanner.py:201](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/scanner.py#L201)

Receipts — [control/integrated311.log](control/suite-results.json) · [control/integrated314.log](control/suite-results.json) · [runtime/runtime-probes.json](runtime/runtime-probes.json)

### DEP-02 · Both audited Python runtimes contain SQLite versions in an upstream WAL defect range

**P1 · WP-01 · Verified on the stated scope**

Original acceptance — Record vendor-fixed version/build, run concurrent writer/reader test and SQLite integrity_check on a disposable case database; preserve migration compatibility.

Observed — The two fresh private profiles report SQLite 3.54.1. Independent journal-mode stress and integrity checks passed, as did old-version backup restore. Version qualifies the named vendor WAL fix for those runtimes.

Action — Verify the loaded runtime on every supported launch, including fallback environments.

Implementation — [tools/prepare_windows_runtime.py:17](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/tools/prepare_windows_runtime.py#L17) · [app/case_store.py:74](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/case_store.py#L74)

Receipts — [supply/profile-311.json](supply/profile-311.json) · [supply/profile-314.json](supply/profile-314.json) · [runtime/runtime-probes.json](runtime/runtime-probes.json)

### RUN-05 · Scheduling caps and queue ownership stop at each job

**P1 · WP-07 · Partially implemented**

Original acceptance — Two jobs sharing cap one never exceed one call. A quick task can admit the next eligible file before an unrelated straggler ends. Bounded queue and cancellation checks pass under repeated submissions.

Observed — Shared provider admission peak stayed at one, including 90 short cases. Work is refilled after the first completed future. Every accepted case still gets a thread, per-case queues and retained handles, with no global case admission limit.

Action — Bound or explicitly reject excess cases and measure fairness/timeouts with slow and heterogeneous workloads.

Implementation — [app/pipeline/analysis.py:18](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/pipeline/analysis.py#L18) · [app/pipeline/analysis.py:132](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/pipeline/analysis.py#L132) · [app/pipeline/orchestrator.py:88](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/pipeline/orchestrator.py#L88)

Receipts — [runtime/bench-resumed.json](runtime/bench-resumed.json) · [control/soak.json](control/soak.json)

### RUN-06 · A busy healthy slot can be reported exhausted

**P1 · WP-07 · Verified on the stated scope**

Original acceptance — With one busy healthy slot and one cooling slot, the task succeeds after release or reports a timed-out/cancelled wait. There is no immediate all-failed result or spin.

Observed — A borrowed healthy slot and a cooling slot wait correctly, succeed on release and observe cancellation in the bounded fixture. Availability classification during repeated service failures is covered under RUN-04.

Action — Repeat selected-provider waits with realistic latency and explicit timeout accounting.

Implementation — [app/pipeline/worker_pool.py](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/pipeline/worker_pool.py) · [app/pipeline/analysis.py:18](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/pipeline/analysis.py#L18)

Receipts — [control/integrated311.log](control/suite-results.json) · [control/integrated314.log](control/suite-results.json)

### RUN-07 · Per-completion refresh repeatedly materializes the entire case

**P1 · WP-07, WP-09 · Verified on the stated scope**

Original acceptance — The 384-file diagnostic returns no whole-case result set in a per-file progress callback. Total rows transferred grow approximately with files across the matrix. Counts, report membership and cancellation snapshots match a full recount.

Observed — The measured per-file progress path no longer fetches whole-case results. Fixed text workloads show proportional row counts, consistent decisions/copies, lower first-commit time and RSS. Some finalization queries still load whole-case rows.

Action — Retain the read-count regression and measure large multi-lead and phone-batch finalization separately.

Implementation — [app/case_store.py:284](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/case_store.py#L284) · [app/case_store.py:400](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/case_store.py#L400) · [app/pipeline/orchestrator.py:567](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/pipeline/orchestrator.py#L567)

Receipts — [runtime/bench-resumed.json](runtime/bench-resumed.json) · [runtime/runtime-probes.json](runtime/runtime-probes.json) · [control/integrated311.log](control/suite-results.json) · [control/integrated314.log](control/suite-results.json)

### UI-03 · One failed status poll marks a job failed and stops observation

**P1 · WP-06, WP-10 · Verified on the stated scope**

Original acceptance — A transient failure and recovery on the same job preserves counts, shows reconnecting and advances naturally. An unknown job yields a distinct permanent state.

Observed — Injected transient poll failure kept last counts and recovered, and an unknown case followed its own path.

Action — Keep navigation and retry checks across releases.

Implementation — [frontend/static/js/workspace.js:99](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/frontend/static/js/workspace.js#L99)

Receipts — [runtime/browser/case-browser.json](runtime/browser/case-browser.json)

### UI-04 · Missing report suppresses durable results and cancelled-case review

**P1 · WP-06, WP-09, WP-10 · Verified on the stated scope**

Original acceptance — With 12 stored rows and report 404, review exposes persisted results and a separate report status. Both direct URL and cancellation action open partial review.

Observed — All 12 mixed fixture rows could be reviewed independently of a missing report, including navigation from partial/cancelled cases. Copy integrity after operator moves is a separate issue.

Action — Keep this check alongside interrupted publication tests.

Implementation — [app/api.py:209](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/api.py#L209) · [frontend/static/js/workspace.js:295](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/frontend/static/js/workspace.js#L295)

Receipts — [runtime/browser/case-browser.json](runtime/browser/case-browser.json) · [runtime/native/native-views.json](runtime/native/native-views.json)

### UI-07 · Findings omit source-level review and hide failed-file details in mixed cases

**P1 · WP-09, WP-10 · Verified on the stated scope**

Original acceptance — The mixed fixture shows one matched file, two matching leads and one inspectable failure. Each finding opens a source and displays available pass, model and evidence locator or an explicit unavailable state.

Observed — Mixed fixture showed one matched source, two matching leads and the failed attempt. Source and model details rendered. Semantic attribution limitations are recorded under ACC-08/RUN-09.

Action — Preserve mixed-state fixture and expand inaccessible-source review.

Implementation — [app/case_store.py:566](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/case_store.py#L566) · [frontend/static/js/workspace.js:152](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/frontend/static/js/workspace.js#L152)

Receipts — [runtime/browser/case-browser.json](runtime/browser/case-browser.json)

### ACC-06 · Text decoding silently changes complete input

**P1 · WP-05, WP-08 · Verified on the stated scope**

Original acceptance — Regression fixtures cover UTF-8, BOM UTF-16LE/BE, Latin-1 tail, and a multibyte character split by the configured limit. Only bounded reads indicate truncation.

Observed — Original UTF-8, BOM UTF-16LE/BE, Latin-1 tail and capped multibyte checks pass. An additional BOM-free UTF-16LE fixture produced a clean miss. The verified set is precisely the specified encoding set.

Action — Add BOM-free/NUL-heavy detection or explicitly surface uncertainty before a negative.

Implementation — [app/extractors/text_docs.py:325](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/extractors/text_docs.py#L325)

Receipts — [control/integrated311.log](control/suite-results.json) · [control/integrated314.log](control/suite-results.json) · [quality/replay.json](quality/replay.json)

### CFG-01 · Startup accepts invalid budgets and the credential template contradicts the published loader

**P1 · WP-02 · Verified on the stated scope**

Original acceptance — Test empty, invalid, negative and out-of-range values; errors identify fields without values of secrets. Standard setup works from .env.example and key policy is explicit.

Observed — Invalid/empty/range inputs identify fields without the secret value in the tested paths. Fresh startup consumed the example configuration. No unqualified input-space guarantee is implied.

Action — Keep validation and error-redaction tests with default startup.

Implementation — [app/config.py](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/config.py) · [app/destinations.py](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/destinations.py) · [starter.bat:4](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/starter.bat#L4)

Receipts — [control/integrated311.log](control/suite-results.json) · [control/integrated314.log](control/suite-results.json) · [control/starter-clean.json](control/starter-clean.json)

### DEP-01 · An unpinned dependency set blocks non-Windows installation and expands the PDF footprint

**P1 · WP-01 · Partially implemented**

Original acceptance — Clean Windows installation passes and another advertised target installs and runs its promised features. Lock hashes, optional format capabilities and distribution notices are verified.

Observed — Both exact Windows x64 interpreters installed offline with pip check. Python profiles share OS and hardware. Build-tool advisories, optional components and redistribution obligations remain. The starter can select an existing unqualified .venv.

Action — Constrain runtime selection, update/requalify tools and complete the release-specific bill of materials, licensing and target review.

Implementation — [requirements/windows-x64-py311.lock](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/requirements/windows-x64-py311.lock) · [requirements/windows-x64-py314.lock](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/requirements/windows-x64-py314.lock) · [tools/prepare_windows_runtime.py](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/tools/prepare_windows_runtime.py)

Receipts — [control/install311.log · workspace receipt](EVIDENCE.md#r-5868bf0b1e2f80) · [control/install314.log · workspace receipt](EVIDENCE.md#r-163e70103df866) · [supply/SUPPLY.md](supply/SUPPLY.md)

### QA-01 · Published tests miss integrity regressions and an embedded self-test fails on Windows

**P1 · WP-01 · Implemented, insufficiently verified**

Original acceptance — Current six pass with clean Git status, stock self-tests pass on supported Windows builds, and regression fixtures fail on this baseline for their documented reasons.

Observed — Six baseline smoke paths passed and the old archive assertion failed on the drive component. Both clean candidate profiles passed all 41 methods and eight module self-tests. Known additional gaps are itemized in the report. Baseline coverage establishes selected historical failures. A differential run of every subsequently authored regression against the original binary is absent.

Action — Keep pinned comparator and add targeted assertions for newly discovered failures.

Implementation — [tests/test_end_to_end.py:176](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/tests/test_end_to_end.py#L176) · [app/archives.py](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/archives.py)

Receipts — [control/integrated311.log](control/suite-results.json) · [control/integrated314.log](control/suite-results.json) · [control/baseline-stock311.log · workspace receipt](EVIDENCE.md#r-a22c066525763a) · [control/baseline-archive311.log · workspace receipt](EVIDENCE.md#r-b8429870b9a903)

### RUN-08 · Provider readiness does not establish model or modality support

**P1 · WP-05 · Verified on the stated scope**

Original acceptance — An empty tag list is reachable but incapable, an unavailable requested model is named, and a text-only worker never silently receives a vision requirement. Displayed effective models match outbound requests.

Observed — Empty tags, absent model and incompatible modality checked through synthetic transport. Pinned compatible local model actually completed text and vision. This finding covers local capability admission.

Action — Add separately scoped real service qualification before claiming a commercial model or quota.

Implementation — [app/ollama_client.py:210](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/ollama_client.py#L210) · [app/ollama_client.py:220](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/ollama_client.py#L220)

Receipts — [control/integrated311.log](control/suite-results.json) · [control/integrated314.log](control/suite-results.json) · [quality/live.json](quality/live.json)

### RUN-11 · Reading a tiny text file allocates up to the configured read limit

**P1 · WP-07 · Implemented, insufficiently verified**

Original acceptance — Under identical instrumentation the 512-byte fixture stays under 1 MiB traced peak at a 100 MiB cap. Prompts and truncation flags match for empty, exact-cap, cap-plus-one and growing fixtures.

Observed — A 512-byte input at a 100 MiB cap peaked at 76,028 traced bytes. Synchronized growth to 131,073 bytes yielded the correct first 131,072 bytes and a truncation flag. The component and edge checks do not compare every resulting end-to-end prompt.

Action — Freeze and compare the emitted prompts and truncation flags for all four size boundaries.

Implementation — [app/extractors/text_docs.py](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/extractors/text_docs.py) · [tests/test_case_lifecycle.py:119](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/tests/test_case_lifecycle.py#L119)

Receipts — [control/integrated311.log](control/suite-results.json) · [control/integrated314.log](control/suite-results.json) · [runtime/bench-resumed.json](runtime/bench-resumed.json) · [control/edges.json](control/edges.json)

### SEC-03 · Local case artifacts and debug logs have no defined retention or cleanup boundary

**P1 · WP-04, WP-09 · Incorrect or acceptance contradicted**

Original acceptance — Orphaned synthetic scratch is reconciled on startup, active cases survive, retention removal touches only the selected case, normal logs contain no fixture path or raw query.

Observed — Orphaned scratch and other-case protection pass. With a normal open reader, removal hid the case and returned pending cleanup while bytes remained. The UI ignores this response and gives no route back. Retrying directly with the saved revision worked.

Action — Retain visible cleanup state, surface remaining artifacts, retry on startup, and define historical backup retention.

Implementation — [app/scratch.py:78](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/scratch.py#L78) · [app/case_store.py:678](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/case_store.py#L678) · [frontend/static/js/workspace.js:295](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/frontend/static/js/workspace.js#L295)

Receipts — [control/consistency.json](control/consistency.json) · [control/integrated311.log](control/suite-results.json) · [control/integrated314.log](control/suite-results.json)

### SEC-04 · Parsers can consume resources before evidence-size limits apply

**P1 · WP-04 · Implemented, insufficiently verified**

Original acceptance — Bounded normal test fixtures cross each configured budget cleanly, produce a durable reason, release reservations after cancellation and allow another case to finish.

Observed — Windows parser job memory/time, two slots, archive byte/member budgets and pixel limits are present. Deadline/retry and small corrupt inputs passed. Evidence does not establish every cap, cancellation release, parent response memory or aggregate concurrent snapshot pressure.

Action — Verify ordinary fixtures at each configured boundary, enforce aggregate scratch/output limits, and measure child plus parent resource use.

Implementation — [app/archives.py:213](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/archives.py#L213) · [app/extractors/bounded_parser.py:18](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/extractors/bounded_parser.py#L18) · [app/case_store.py:478](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/case_store.py#L478)

Receipts — [control/integrated311.log](control/suite-results.json) · [control/integrated314.log](control/suite-results.json) · [quality/replay.json](quality/replay.json)

### UI-05 · Phase progress reaches 100% early and cancellation controls contradict status

**P1 · WP-06, WP-10 · Partially implemented**

Original acceptance — Every terminal status has an accurate label and no focusable or visible cancel action. Whole-case completion appears only after confirmed completion.

Observed — Terminal controls and phase labels improved. On a two-file complete outage the app recorded two scanned and zero assessed targets while UI/report call them examined. A successful two-pass subject can also count as two assessed targets.

Action — Expose distinct observed/read/assessed source and target counts, then check every terminal label and count against stored attempts.

Implementation — [frontend/static/js/workspace.js:99](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/frontend/static/js/workspace.js#L99) · [app/output.py:185](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/output.py#L185) · [app/case_store.py:322](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/case_store.py#L322)

Receipts — [runtime/runtime-probes.json](runtime/runtime-probes.json) · [runtime/browser/case-browser.json](runtime/browser/case-browser.json)

### UI-08 · Unbounded result loading and synchronous redraw block interaction on large cases

**P1 · WP-09, WP-10 · Verified on the stated scope**

Original acceptance — At 2,500 findings, an initial page uses ≤100 finding rows, a query against any row can succeed, and no card-filter task exceeds 100 ms in the same fixture on the reference host.

Observed — Initial rows 25/100/100 for sizes 25/250/2500. Last-ID query met 100 ms in the observed fixture. Reconciled all 2500 frozen IDs during 30 inserts and 30 changes. This is a sampled reference-host gate. Additional real SQLite search missed a Unicode name when only its capitalization changed.

Action — Add Unicode case folding with stable migration semantics and measure broad and empty searches.

Implementation — [app/case_store.py:566](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/case_store.py#L566) · [frontend/static/js/workspace.js:215](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/frontend/static/js/workspace.js#L215)

Receipts — [runtime/browser/case-browser.json](runtime/browser/case-browser.json) · [runtime/runtime-probes.json](runtime/runtime-probes.json) · [control/edges.json](control/edges.json)

### UI-10 · Validation and status text have insufficient contrast on their actual backgrounds

**P1 · WP-10 · Implemented, insufficiently verified**

Original acceptance — Every sampled normal text state reaches 4.5:1. State and validation remain identifiable with color removed.

Observed — Six normal-text samples measured 7.32–14.54 to one. Media emulation and a live region establish limited behavior. Manual speech, complete states/boundaries and the full assistive workflow remain open.

Action — Run scripted keyboard/reflow/forced-color tasks plus actual Narrator/NVDA speech and focus checks.

Implementation — [frontend/static/css/workspace.css](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/frontend/static/css/workspace.css) · [frontend/static/css/detective.css](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/frontend/static/css/detective.css)

Receipts — [runtime/browser/case-browser.json](runtime/browser/case-browser.json) · [runtime/RUNTIME.md](runtime/RUNTIME.md)

### UI-11 · Setup describes an additional custom lead as a refinement

**P1 · WP-02, WP-10 · Verified on the stated scope**

Original acceptance — With one card and one custom lead the review names two independent leads, and a fixture matching only one displays the matching lead.

Observed — The browser showed two independent leads and source-level detail exposes each lead. Mixed fixture showed two matches and separate errors.

Action — Retain an explicit one-of-two-leads case as ongoing regression coverage.

Implementation — [frontend/static/js/setup.js:149](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/frontend/static/js/setup.js#L149) · [frontend/static/js/workspace.js:152](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/frontend/static/js/workspace.js#L152)

Receipts — [runtime/browser/case-browser.json](runtime/browser/case-browser.json)

### ACC-11 · Duplicate and age-oriented leads lack cross-file facts

**P2 · WP-08 · Partially implemented**

Original acceptance — Identical content at two paths yields one content group with two visible origins. Different mtimes remain distinguishable for applicable leads. Name collisions alone never establish duplicates.

Observed — Whole-digest groups retain independent origins. Name alone does not group different content. Source time is rendered and passed as metadata; the phone staging record uses the staging file time. A validated age-oriented decision across input classes is missing.

Action — Record timestamp source and verify controlled age thresholds independently of the model, including MTP.

Implementation — [app/case_store.py:316](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/case_store.py#L316) · [app/case_store.py:566](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/case_store.py#L566) · [app/pipeline/coverage.py:29](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/pipeline/coverage.py#L29)

Receipts — [control/integrated311.log](control/suite-results.json) · [control/integrated314.log](control/suite-results.json) · [runtime/runtime-probes.json](runtime/runtime-probes.json) · [quality/QUALITY.md](quality/QUALITY.md)

### APP-01 · Desktop readiness relies on device enumeration and does not establish server ownership

**P2 · WP-02 · Verified on the stated scope**

Original acceptance — Busy-port fixture reports an actionable startup error or uses its own socket. Delayed root listing leaves the shell responsive; close stops the owned server.

Observed — Socket ownership, occupied-port failure, delayed listing and clean teardown passed. The authenticated library also loaded under the real batch entry and exited normally.

Action — Retain standard-user launcher and readiness checks.

Implementation — [main.py:31](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/main.py#L31) · [main.py:66](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/main.py#L66) · [main.py:93](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/main.py#L93)

Receipts — [control/integrated311.log](control/suite-results.json) · [control/integrated314.log](control/suite-results.json) · [control/starter-clean-uia.json](control/starter-clean-uia.json)

### UI-06 · A case cannot be rediscovered by navigating from the home screen

**P2 · WP-09, WP-10 · Verified on the stated scope**

Original acceptance — After restart, a completed and interrupted case can both be found from home. Two concurrent cases have distinct URLs and independent state.

Observed — Persistent library, interrupted-case reopen and distinct case links were exercised with independent activity and evidence views.

Action — Retest large libraries under active case insertion; the library itself uses offset pagination.

Implementation — [app/api.py:315](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/app/api.py#L315) · [frontend/static/js/workspace.js:72](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/frontend/static/js/workspace.js#L72)

Receipts — [runtime/browser/case-browser.json](runtime/browser/case-browser.json) · [runtime/native/native-views.json](runtime/native/native-views.json)

### UI-09 · The results toolbar overlaps the report and narrow setup changes the visual reading order

**P2 · WP-10 · Implemented, insufficiently verified**

Original acceptance — At all four widths toolbar controls stay within their pane. Focus follows visible section order while reaching every control.

Observed — Four widths, keyboard focus, target sizes, CSS zoom and geometry were sampled. Those observations cannot certify focus order through every control in every view or OS-level magnification.

Action — Walk all controls at four widths and on 200% Windows zoom; record focus/reading order.

Implementation — [frontend/static/css/workspace.css](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/frontend/static/css/workspace.css) · [frontend/static/js/workspace.js:215](https://github.com/KristofPROgamer/deerstalker/blob/cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb/frontend/static/js/workspace.js#L215)

Receipts — [runtime/browser/case-browser.json](runtime/browser/case-browser.json)
