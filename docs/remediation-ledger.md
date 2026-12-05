# Local remediation ledger

**December 5 independent review: WP-11 is open.** ACC-04 and RUN-03 failed acceptance. RUN-04 and RUN-09 have partial support. The rows below preserve the December 4 implementer's dispositions. [Current release verdict](audits/2026-12-05/AUDIT.md)

Branch `remediation/local-gate`. Audit comparator `8c39a5d8b1181506da3c4fd3dd2b8930101e7398`. Receipt names below are relative to the workspace's `audit-work/remediation-20261203`. Finding priority comes from `audit/04_ISSUE_REGISTER.json`. Pass refers to the controlled fixture described in the row.

| Package | Finding | Implementation | Baseline → current evidence and disposition |
|---|---|---|---|
| 01 | QA-01 · P1 | `tests/test_end_to_end.py`, archive self-test | Six passes and a separate Windows archive assertion failure → six smoke paths and eight embedded checks on both qualified runtimes. Native image calls and the actual copy bytes checked. `wp01/candidate/stock-suite-{311,314}.json`. Pass |
| 01 | DEP-01 · P1 | `requirements/windows-*.lock`, `tools/prepare_windows_runtime.py`, `WINDOWS_RUNTIME.md` | Unpinned install → clean hash-locked Windows x64 3.11.7 and 3.14.4 installs. Runtime manifest covers native packages. Windows desktop scope only. Maintainer owns any build-specific redistribution review. `wp01/candidate/install*.log`, `native-*.json`. Pass for local profiles |
| 01 | DEP-02 · P1 | Windows runtime installer and store qualification | SQLite 3.43.1 and 3.50.4 → vendor SQLite 3.54.1. Concurrent reads/writes reconcile 120 IDs per journal mode, integrity and foreign-key checks pass on both profiles. `wp01/candidate/runtime-suite-{311,314}.json`. Pass |
| 02 | SEC-01 · P0 | `app/destinations.py`, provider adapters, case policy | Keys changed effective recipient → dummy-key case uses loopback only through both passes and a forced retry; redirect, proxy and cloud weights refused, opt-in receipt shows approved origin. `wp02/policy-suite-fresh311-loopback.txt`. Pass |
| 02 | SEC-02 · P0 | `main.py`, `starter.bat`, `app/desktop_session.py` | Elevated launcher and unprotected API → standard-user native shell and picker, independent session denied reads/actions. `wp02/native-picker.txt`, policy suite, `wp10/native-views.json`. Pass |
| 02 | CFG-01 · P1 | `app/config.py`, `.env.example` | Invalid settings passed startup → field validation, range tests and redacted errors. Policy suite. Pass |
| 02 | APP-01 · P2 | `main.py`, desktop session and setup | Root enumeration blocked readiness → owned socket and independent readiness. Busy port, slow listing and teardown exercised. Policy suite. Pass |
| 02, 10 | UI-01 · P0 | `frontend/static/js/setup.js` | Home selected automatically → starts empty, one-folder and two-folder request bodies exact. `wp10/case-browser.json`. Pass |
| 02, 10 | UI-02 · P0 | Setup resource error paths, explicit demo link | Setup errors activated sample → five independent resource failures keep live setup and expose retry. `wp10/case-browser.json`. Pass |
| 02, 10 | UI-11 · P1 | Setup scope and case source review | Custom lead shown as refinement → two independent leads tested and attributed by source. Browser receipt. Pass |
| 03 | RUN-01 · P0 | `app/case_store.py` | A later rescan changed older case → changed-path rescan, deletion and reopen preserve earlier IDs, bytes and observations. `wp03/store-v2-local.log`, integrated suite. Pass |
| 03 | RUN-10 · P0 | Store handles in orchestrator, analysis and export | Process-global DB pointer redirected writes → interleaved jobs keep distinct case data and counts. Store and integrated suites. Pass |
| 03, 04 | ACC-02 · P0 | Snapshot digest, verified publication in `app/output.py` | Export could copy a changed original → same-size/same-mtime and different-size mutations produce a copy error in DB and both reports. `lifecycle-311.log`. Pass |
| 04 | ACC-01 · P0 | `app/archives.py`, `app/output.py` | Case variants shared staged bytes → case variants, duplicate names and Windows filename collisions retain independent IDs/bytes; nested parents recorded. Staging and mixed-corpus receipts. Pass for tested readers |
| 04 | ACC-07 · P1 | `app/portable_devices.py` | Paused 4/10-byte copy accepted → short, oversized and stalled transfers fail. Mixed local and two synthetic MTP batches retain three correct hashes. `wp01/candidate/staging-suite-{311,314}.json`. Physical test phone with authorized known bytes pending. Maintainer owns device certification |
| 04, 06 | ACC-09 · P1 | `app/output.py`, orchestrator lifecycle | Copy errors and report status diverged → copy-error status/counts reconcile and cancellation preserves verified artifacts. Lifecycle suite. Interrupted publication leaves committed evidence and a missing-report state; restart creates a linked case. Pass in controlled workload |
| 04 | ACC-10 · P1 | `app/scanner.py` | Application output/staging could be rescanned → data and configured stage paths excluded, Windows reparse points skipped with coverage reasons. Staging suite. Pass on verified Windows filesystem cases |
| 04, 09 | SEC-03 · P1 | `app/scratch.py`, `app/log.py`, store retention | Logs and scratch retained case paths → redacted rotating logs, lease-owned stale scratch cleanup and scoped removal preview. Staging and store suites. Legacy unknown scratch and backup retention remain an operator decision. Maintainer owns historical retention |
| 04 | SEC-04 · P1 | Archive counters, `app/extractors/bounded_parser.py` | Work could precede configured byte budgets → child parser time/memory caps, scope and queued parser limits, archive actual-byte accounting and decoder pixel cap. Staging suite. Maintainer owns wider format/resource qualification |
| 05 | ACC-03 · P0 | `app/pipeline/verdicts.py`, `analysis.py` | Malformed response became a successful result → both passes reject nonfinite, missing, textual boolean and fabricated locator replies. Detailed failure preserves valid fast result. Lifecycle suite. Pass |
| 05 | ACC-04 · P0 | Scoped discovery records and typed attempts | Skipped or unreadable inputs disappeared → missing root with unknown subtree size, Windows exclusive source handle, archive gaps and one valid target remain visible with scoped outcomes. Lifecycle/staging suites. Pass for mapped controlled cases |
| 05 | RUN-04 · P0 | Pass-wide outage state and attempt ledger | Full outage ended done → five-file outage makes one dispatched call, records five unavailable targets and fails. Mixed case preserves successes. Lifecycle suite. Pass |
| 05 | RUN-08 · P1 | Ollama installed model/capability probe | Reachability alone → requested model and local digest checked and incompatible modality refused before payload. Policy suite. Pass for qualified local adapter |
| 05 | RUN-09 · P0 | Adapter attestation outside generated JSON | Model/pool label could claim identity → forged content ignored, pass model/digest and actual recipient recorded. Policy, lifecycle and pinned model suites. Pass |
| 03, 05, 08 | ACC-08 · P1 | Locators, checked visual derivatives, negative relation review | No anchor and negation false positive → exact text spans, supplied image bytes and coordinate bounds verified. Pinned negation correctly rejected. One negative image abstains; semantic entailment beyond these fixtures remains a maintainer-owned quality gate. `qualification/live-final.json` |
| 05, 08 | ACC-06 · P1 | `app/extractors/text_docs.py` | Complete trailing bytes silently trimmed → BOM UTF-16, UTF-8, Latin-1 tail and capped multibyte boundary checked. Lifecycle suite. Pass |
| 06 | RUN-02 · P0 | Persistent cancel request, bounded draining, terminal write guard | Terminal publication preceded writes → fast/detailed/export blocks survive repeated cancel and re-open with stable counters/results. Lifecycle suite. Pass |
| 06 | RUN-03 · P0 | Owner lease, startup reconciliation and linked restart | Crashed jobs stayed active → disposable processes killed during discovery, both passes and export restore interrupted once with committed evidence where available. Lifecycle suite. Pass |
| 06, 10 | UI-03 · P1 | Activity polling and stale state | Poll 503 became job failure → retains last counts and reconnects. Separate unknown-case state. Browser receipt. Pass |
| 06, 09, 10 | UI-04 · P1 | Case source API and independent Report tab | Missing report hid evidence → direct and cancelled-case review tests preserve evidence. Browser and native receipts. Pass |
| 06, 10 | UI-05 · P1 | Activity phase controls and durable discovery flags | Premature completion and terminal cancel button → durable status labels, cancel hidden after request/terminal, incomplete discovery counts identified. Browser and lifecycle suites. Pass |
| 07 | RUN-05 · P1 | Recipient admission and bounded file scheduling | Caps were per job → two overlapping 24-file cases peak at one call with capacity one. `qualification/release-final-medians.json`. Pass for tested workload |
| 07 | RUN-06 · P1 | Bounded pool wait and cancellation | Healthy busy slot reported exhausted → waits and succeeds after release, or cancels within deadline. Policy suite. Pass |
| 07, 09 | RUN-07 · P1 | Incremental SQLite counters and indexed history | 137,488 rows at 384 files → 960 rows with same preferred decisions and export digests. Median 12-file elapsed fell 17%, and first commit came 46 ms earlier. `qualification/release-final-medians.json`. Pass on frozen benchmark |
| 07 | RUN-11 · P1 | Bounded chunks for capped text | Small file reserved full cap → 512 bytes at 100 MiB cap stays below 1 MiB traced peak. Lifecycle suite. Pass |
| 08 | ACC-05 · P1 | Bounded excerpts and opt-in head/tail review | Late evidence missed → separately labelled holdout recovers both late text positives in deeper mode. Non-exhaustive ranges remain visible. `qualification/holdout-final.json`. Pass for holdout, residual format coverage owned by maintainer |
| 08 | ACC-11 · P2 | Full digest groups, source mtime in prompt and review | Duplicate/age heuristics without measured identity → two identical origins visible in frozen revision, same name alone insufficient. Store suite. Pass |
| 09, 10 | UI-07 · P1 | Source-first detail and authoritative preferred result | Multiple finding cards hid source/error → mixed fixture shows one source, two matching leads and an inspectable failure. Browser receipt. Pass |
| 09, 10 | UI-08 · P1 | Revision pinned paging/search and bounded DOM | 2,500 initial rows, 226.8 ms synchronous clear → 100 initial rows and about 33 ms end-to-end search. Real API paged through all 2,500 IDs exactly once during writes. Store and browser receipts. Pass |
| 09, 10 | UI-06 · P2 | Cases list and stable job links | No durable navigation → reopened case after restart; active and historical cases have separate links. Browser/native receipts. Pass |
| 10 | UI-09 · P2 | Reflowing navigation and controls, semantic details | Narrow controls overlapped → measured 320, 390, 900 and 1280 px plus zoom/reflow and keyboard test. Browser receipt. Pass for sampled windows |
| 10 | UI-10 · P1 | Setup and workspace text/state styles | Contrast below 4.5:1 → 7.32:1 to 14.54:1 across six sampled text states, with forced colors and visible keyboard focus. Browser receipt. Maintainer owns manual screen-reader speech and wider assistive-technology qualification |

## Release disposition

WP-11 passed the controlled local Windows checks for the two documented runtime profiles. All 14 P0 findings have controlled receipts above. The integrated suites and migration rollback passed. The application candidate is local to the implementation worktree.

The benchmark used 512-byte synthetic text files, a deterministic in-process provider, and five runs per size. The final candidate and baseline measurements used separate wall-clock windows on the same host and audit interpreter. Installation and concurrency qualification separately used vendor-fixed SQLite 3.54.1. Normalized source decisions and copy hashes agree across revisions. Within each candidate size, normalized reports agree across all five repeats.

| Files | Median elapsed baseline → candidate | Peak RSS baseline → candidate | First commit baseline → candidate |
|---:|---:|---:|---:|
| 12 | 0.423 → 0.350 s | 238.45 → 104.84 MiB | 0.132 → 0.086 s |
| 96 | 2.923 → 2.190 s | 294.88 → 106.59 MiB | 0.771 → 0.427 s |
| 384 | 12.673 → 8.939 s | 305.62 → 111.59 MiB | 3.106 → 1.756 s |

The 31-leaf corpus and the six-file local model run are independent checks. The final 31-leaf repeats retained eight known false negatives across formats and all 16 exported digests matched. The pinned model has one negative image abstention. Broad compatibility remains open pending a second hardware class, a representative physical MTP device, and a live, owner-authorized commercial-provider run if that scope is claimed. Manual screen-reader speech verification and binary redistribution notice review also remain open. These checks are owned by the project maintainer.

WP-12 is gated on local release sign-off and a trusted LAN worker with an approved synthetic workload. The worker experiment remains in the roadmap.
