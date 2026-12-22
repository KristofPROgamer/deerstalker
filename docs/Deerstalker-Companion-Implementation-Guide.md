# Deerstalker Companion implementation guide

**Planning only · Windows 10/11 x64 · M00 is the starting point.** The desktop owns the investigation. A visibly paired laptop reads approved files, prepares evidence and returns approved originals. The operator controls the investigation from the PC and can stop access on either device.

Use the [module index](#module-index) to choose one package. Read its build steps and checks, then use the [handoff template](#module-handoff). [Part II](#product-plan) preserves the 25-section product plan, interface sketches and longer roadmap. The implementation decisions in Part I resolve differences with the earlier proposals.

## Module index

| Module | Deliverable | Start after | Focused test module to add or extend |
| --- | --- | --- | --- |
| [M00](#m00) | Local baseline and comparison fixture | Current checkout | `tests.test_end_to_end` |
| [M01](#m01) | Typed records and message validation | M00 | `tests.test_companion_protocol` |
| [M02](#m02) | Laptop identity, folder grants and stop control | M01 | `tests.test_companion_permissions` |
| [M03](#m03) | Manual pairing and authenticated private LAN sessions | M02 | `tests.test_companion_pairing` |
| [M04](#m04) | Approved locations, remote-only cases and inventory | M03 | `tests.test_companion_inventory` |
| [M05](#m05) | Stable observations and bounded evidence | M04 | `tests.test_companion_extraction` |
| [M06](#m06) | Desktop ingestion, transaction and receipt | M05 | `tests.test_companion_ingestion` |
| [M07](#m07) | Shared local, remote and hybrid assessment | M06 | `tests.test_distributed_cases` |
| [M08](#m08) | Collection and report publication | M07 | `tests.test_companion_transfers` |
| [M09](#m09) | Reconnect, cancel, restart and reconciliation | M08 | `tests.test_companion_recovery` |
| [M10](#m10) | Fair scheduling and measurement | M09 | `tests.test_companion_scheduler` |
| [M11](#m11) | Incremental index and compatible reuse | M10 | `tests.test_companion_index` |
| [M12](#m12) | Device controls, live progress and review | M11 | `tests.test_companion_api` and browser checks |
| [M13](#m13) | Portable package and hardware qualification | M12 | `tests.test_companion_package` and physical trials |

Read each row as a dependency, never as a pass result. The test names after M00 describe work to create. A single implementer can complete the sequence in order. Part II's development streams identify responsibilities and do not require delegation.

### How to make decisions during a build

- **First usable path.** One manually paired laptop, one owner-selected synthetic folder, one custom lead, desktop-local inference and one expressly approved original. Prove this through M08. Exercise disconnection and rollback in M09 before expanding scale.
- **Scope.** Default off on the desktop, no authorized storage at first launch, manual pairing first, explicit approval for each investigation. Remembering a device never grants access to a new case. Whole-drive presets are shortcuts to review eligible locations. Always show inaccessible or excluded areas. Start with ordinary user-readable files on local volumes.
- **Collection.** For companion sources the default is reviewed originals. Automatic candidate collection requires separate approval. The existing behavior for local folders and staged phone items stays unchanged. After publication, a later collection belongs to a linked supplemental record.
- **Routing.** Source devices and model recipients are independent selections. Desktop-local inference still transfers authorized evidence from the laptop to the desktop. It sends nothing to an external model. Keep the case database and credentials on their respective owners. Use the existing Colab integration only through its explicit recipient policy. Laptop GPU service, internet relaying and unprompted indexing are outside the first storage release.
- **Recovery.** Continue an active case after a brief link interruption if its grant remains valid. An interrupted terminal case gets an explicitly reviewed successor. Historical evidence stays immutable.
- **Release.** Follow the [current project state](../PROJECT_STATE.md), [finding matrix](audits/2026-12-05/REQUIREMENTS.md) and [external gates](audits/2026-12-05/COMPLETION.md). This guide does not clear WP-11, authorize a live pilot or establish T4 speed. WP-12 remains conditional on local sign-off, a trusted worker and an approved synthetic workload.

## Part I — Build guide and module contracts

### 0. Start every coding session here

The code references below use the [GPU integration snapshot](https://github.com/KristofPROgamer/deerstalker/commit/d712670c0c31fe4dcd41ea83965ccac867ce2f17). Its 130 tests passed on Windows CPython 3.11.7 and 3.14.4 with SQLite 3.54.1. Recheck the live branch for changes before M00. Those results cover the existing application and establish no companion or physical LAN qualification.

1. Read the workspace instructions and [Windows runtime guide](../WINDOWS_RUNTIME.md). Verify the implementation worktree, branch, revision and pending edits. Leave the reference checkout and historical audit artifacts intact.
2. Review [desktop behavior](desktop.md), [agent behavior](colab-agents.md) and the most recent module completion record. Compare the functions named in the chosen package against the checkout. Retain the single existing case database and analysis pipeline.
3. Establish the baseline with disposable data. Keep receipts outside the repository. Set the test module from the index after adding its tests. The following PowerShell block starts in the implementation checkout. It never needs a real investigation or a public endpoint.

```powershell
git status --short --branch
git rev-parse HEAD
git worktree list
$py = (Resolve-Path .\.runtime\venv\Scripts\python.exe).Path
$run = Join-Path (Split-Path (Get-Location).Path) ("audit-work\companion\" + [guid]::NewGuid())
New-Item -ItemType Directory -Path $run -ErrorAction Stop | Out-Null
$env:PYTHON_DOTENV_DISABLED = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:APP_DATA_DIR = Join-Path $run 'synthetic-data'
$env:PORTABLE_STAGE_DIR = Join-Path $run 'phone-stage'
$env:GOOGLE_API_KEYS = ''
$env:OLLAMA_API_KEYS = ''
$env:OLLAMA_HOST = 'http://127.0.0.1:1'
& $py -B -c "import sys, sqlite3; print(sys.executable, sqlite3.sqlite_version)"
& .\starter.bat --check-runtime
if ($LASTEXITCODE) { throw 'Private runtime verification failed' }
& $py -B -m tools.build_colab_notebooks --check
if ($LASTEXITCODE) { throw 'Notebook sources differ from the build' }
& $py -B -m unittest discover -v *> "$run\baseline.log"
$baselineExit = $LASTEXITCODE
Get-Content "$run\baseline.log" -Tail 8
if ($baselineExit) { throw 'Inspect baseline failures before attributing regressions' }
```

4. Work on one module. Add the positive fixture and a failure fixture first. Record the observed failure before fixing it. Avoid using the companion and a model provider on the same live trial until their independent checks pass.
5. Run the focused suite, the adjacent regression suites listed below and full discovery again with a fresh data directory. Compare outputs and coverage, review `git diff --check` and inspect new files. A skipped physical or network check remains open.
6. Write the completion record. Leave unrelated edits untouched. Only advance once the chosen module's acceptance evidence is available.

### Reference fixture and acceptance oracle

Create a deterministic 24-leaf corpus in M00. Include 12 plain text files, four generated images, two documents, two nested archive leaves with identical display names and different bytes, two unsupported binary leaves, an empty text file and a second occurrence of one text file. Use two ordinary temporary directories to represent the PC and laptop in M00. Later, expose the second directory through the companion. Give each expected occurrence a fixture ID. Track the archive container and directories separately. Never add those to the 24-leaf denominator.

Define a literal marker in three of the twelve text files, including the one with a second occurrence. Put it in one archive leaf. Give exactly one of the four images the target color. Use a deterministic detector with a checked quote or one-based image pointer, no positive result for the other readable items and no review flag. For one bounded custom lead, expect six distinct positive occurrences over five unique source digests. Declare any expected gaps in the manifest before running. The empty and unsupported items must follow observed local extraction behavior. Test time-sensitive metadata, deeper coverage, inaccessible subtrees and mid-scan mutations in separate variants.

The fixture manifest owns expected bytes, hashes, source lineage, readable status, valid locators, pass promotions, permitted recipients and collected bytes. Compare outcomes by fixture occurrence and lead, excluding volatile IDs and clocks. Verify result counts against the case database, the paginated API, all four report files and the actual bytes of retained originals. A different digest or an unexpected network recipient fails the test even if the UI looks correct.

### 1. Architecture decisions and privacy invariants

- Desktop is the authoritative case owner. Companion is an interactive, user-mode read-only source provider running on a physically owned or otherwise explicitly authorized machine. GPU workers are inference-only and have no storage access. Keep the existing desktop UI/API loopback-only.
- Version one uses an authenticated, encrypted transport on a trusted private network. Keep internet relays, remote shells, privilege changes and hidden services out of scope. Exclude account credential stores, OS-protected data and unapproved shares from discovery. Manual pairing comes first. Optional advertisements expose only availability.
- Each investigation needs visible local approval on the laptop, covering roots, permitted file types, destinations, collection policy, expiry and byte limits. Start with selected test folders. Denial or revocation blocks further evidence release. A remembered pairing grants no ongoing scan access.
- Keep the original file unchanged, identify an observed snapshot by SHA-256, and make all derived evidence traceable to that observation. No content outside approved roots, including through links, junctions or removable-media substitution. Never request elevation or bypass file-system permissions. Disable following reparse points by default. Fail closed if safe identity checks cannot be performed.
- Credentials use OS-protected storage where available. Never log invitations, tokens, file contents or unredacted authorization details. Record bounded diagnostics only. Remote inference must be separately approved on the device and cannot receive original file bodies, credentials, or unrestricted paths. Local-only means zero external inference traffic.
- Enforce limits on both ends for files, expanded archive bytes, extracted text, media dimensions, operation duration, concurrency, queues and transfer budgets. Treat the contents of every scanned file as untrusted data.
- Record every omission as a coverage state. An unreadable, filtered, changed, offline or unsupported source can never count as a negative assessment. Label simulations separately from hardware measurements.

### 2. Shared data contracts — freeze before parallel work

Adapt names to the existing codebase, but keep these meanings. Use typed records, schema validation and explicit serialization; do not pass arbitrary dictionaries between modules.

| Record | Required data | Ownership and checks |
|---|---|---|
| DeviceDescriptor | device_id, display_name, protocol range, capabilities, last_seen | Desktop registry; only approved peers may receive detailed identity. |
| AuthorizedLocation | location_id, volume_identity, display_label, owner-approved scope, available flag | Companion authority. Drive letter is a display value; volume identity is checked before work. |
| CaseGrant | case_id, permitted location IDs, content filters, permitted destinations, allowed collection mode, byte ceilings, expiry, generation | Companion creates it after local consent; desktop narrows but cannot widen it. |
| SourceOccurrence | case_id, device_id, location_id, occurrence_id, safe relative display path, size, mtime, observed identity, coverage_state | Path is descriptive metadata; remote requests reference registered opaque IDs. |
| Observation | occurrence_id, observed_version, content_digest, byte_count, snapshot status, extractor version, coverage | Digest refers to exact bytes read. Never claim equality from size/mtime alone. |
| PreparedEvidence | operation_id, observation reference, evidence_digest, bounded text/derivatives, locator map, extraction coverage, timings | Desktop validates all input sizes, types, declared digests, locator bounds and case association. |
| AssessmentKey | content & evidence digests, lead fingerprint, prompt/model/extractor versions, generation settings, pass, metadata dependency, privacy policy | Reuse only on exact compatibility; occurrence association retained. |
| CandidateCopy | case/occurrence/observation IDs, expected digest and size, received bytes, verification state | Promote only after full digest and size match. |
| OperationRecord | operation_id, case_id, input fingerprint, generation, state, result reference, retry count, timestamps | Durable and monotonic; duplicate acknowledgement cannot produce duplicate result. |

**State conventions:** use explicit enums. Suggested operation lifecycle: REQUESTED → RUNNING → AWAITING_RECEIPT → ACCEPTED, with terminal DENIED, FAILED, CANCELLED, or STALE. Paused/offline is recoverable, not successful. On restart, reconcile existing operation IDs before issuing new work. An accepted operation must retain the exact observation and scope generation; late responses for revoked/cancelled grants never enter a published result.

**Failure codes** (map into current app types): authorization_required, authorization_revoked, scope_outside_root, volume_changed, unsupported_type, access_denied, source_changed, file_missing, invalid_payload, checksum_mismatch, size_limit, parser_timeout, budget_exhausted, stale_operation, disconnected, protocol_incompatible, inference_unavailable, cancelled. Decide which states can retry; permissions, source change, budget, cancellation and incompatible protocol are not blindly retried.

### Implementation contracts for this checkout

The records below describe proposed behavior. Existing function names refer to the implementation worktree. Keep extensions additive so a case created before companion support still opens offline.

#### Remote-only scan admission

Extend `POST /api/scan` with a separate `device_sources` list. For example, after a device is paired a draft request could look like this. Symbolic IDs stand for identities returned by the desktop.

```json
{
  "roots": [],
  "device_sources": [
    {
      "device_id": "device-a",
      "location_id": "location-a",
      "location_revision": 4,
      "volume_id": "volume-a"
    }
  ],
  "custom_query": "Find the project marker in these approved samples.",
  "coverage_mode": "bounded",
  "destination": "local",
  "collection": "reviewed"
}
```

Keep the existing `{"job_id":"..."}` receipt. Reserve a case ID, validate a nonempty union of sources and at least one lead, freeze the selected policy, then ask each laptop for its own grant. A pending case may display a request for approval. It must not enumerate or dispatch evidence from that device before approval. A denial records an explicit gap or cancellation. Never silently widen scope or choose another recipient.

The desktop session guard runs before the handler. Use 422 for malformed selections, 409 for stale selection or changed scope and 429 for the existing active case limit. After a successful start, device failures are durable per-case events visible through progress. Device pause, disconnect and forget are independent from cancelling the entire investigation. Disabling companion support hides admission and listener controls while preserving offline report access.

#### Durable keys and writers

| Data | Unique key or invariant | Writer and lifetime |
| --- | --- | --- |
| Trusted peer | Device identity plus public key fingerprint. Re-pair on identity change. | Desktop and laptop trust stores, separate from scan grants |
| Location | Device, volume, owner selection and revision | Laptop owns its private path mapping. Send only an opaque ID and display label. |
| Case grant | Case, device, grant generation, scope and recipient fingerprint, expiry | Owner approval creates the authority. Desktop stores an audit snapshot without transferable credentials. |
| Source | Desktop `(case_id, file_id)`, derived from device, volume, registered occurrence and archive member ordinals | `CaseStore._write_source` owns versioning and coverage counts. A content digest is never the file ID. |
| Observation | Occurrence, version, byte count and observed whole-file digest | Bind immutable source identity before accepting evidence. A failed partial read has no whole-file identity. |
| Preparation | Case, device, file, observation, pass and sampling policy | Reuse the same prepared bytes for compatible leads. Record the derivative digests and locator map. |
| Operation | Unique operation ID plus input fingerprint and monotonic generation | Desktop journal and laptop receipt log. Same ID with different inputs is a conflict. |
| Assessment | One settled outcome per logical source, lead and pass | Existing attempt, winner and dispatch machinery. Preserve failed attempts separately. |
| Transfer | Case, source version, collection approval, transfer ID and expected SHA-256 | Desktop owns destination names, verified range checkpoints, budget reservation and promotion. |

For M04, M06 and M08 add a versioned schema extension at the existing store boundary. Use foreign keys back to cases and sources, uniqueness constraints on accepted operations, and indexes for case, device and pending state. Run creation and upgrades twice against disposable legacy and current databases. Verify counts, history, `PRAGMA integrity_check` and `PRAGMA foreign_key_check` before and after a deliberately failed upgrade. Keep a restorable copy of the pre-upgrade database. Feature disablement must not delete existing observations.

#### Wire and failure rules

- Every operation carries a negotiated version, kind, message ID, peer/session identity and operation ID. Case work additionally binds the case, scope generation and deadline. Evidence and original requests carry the registered occurrence and expected observation once known. Authenticate the peer before accepting its advertised identity.
- Use explicit message types and length-delimited binary bodies. Initially cap control JSON at 64 KiB, each discovery batch at the smaller of 128 records or its encoded byte cap, and original chunks at 1 MiB. Negotiate the smaller supported limit. Enforce counts, byte lengths and decompressed bounds before allocating or decoding. Split batches at record boundaries. An oversized individual record yields a visible gap.
- Persist a contiguous discovery cursor for each location and a receipt for each completed operation. A repeated accepted ID returns the same receipt. A different fingerprint or stale generation cannot change the prior outcome. Only the authenticated device that owns a location can send its data.
- A disconnect pauses new requests. Send status queries for uncertain operations. Retry confirmed unaccepted work within a finite deadline. Revalidate device, volume, source, grant and budget before each retry. Never blindly replay a model generation, allocation or file promotion.
- Local pause prevents new admissions. Cancellation fences accepted-result writes and releases work. Revocation also invalidates the grant generation and prevents further use of pending evidence. A lost connection cannot guarantee instantaneous notice of revocation, so stop new remote dispatch from that device until authority is revalidated. Retain the audit history of already completed operations.
- A digest supplied by a trusted laptop is its report of the source. The desktop independently verifies the evidence bytes received. It can verify the original file against the reported digest only after receiving the complete file. Display these distinctions in the result and manifest.

### 3. Work packages — one independently checkable increment each

The named files to create are proposals. Verify the surrounding code before editing. A focused test module should include fixtures for rejection and interrupted execution as well as a successful run. Each package must leave the feature safe to disable.

<a id="m00"></a>

#### M00 — Baseline and capability map (no functional change)

**Inputs:** repo and existing local/Colab code.

**Deliverables:** `docs/companion-baseline.md`, test log, existing contract map, rollback plan and work-package ledger. Record supported formats and extractor versions, model destinations, and underlying source/evidence data types. List precise modules that own file discovery, observations, case writes, report export, cancellation and inference.

**Tests:** existing suite, one local fixture through actual UI/API entry, benchmark baseline.

**Gate:** reproducible results, no new application behavior. If repo is unavailable, stop and label planning-only.

**Build sequence**

1. Map [scan admission](../app/api.py), [source discovery](../app/scanner.py), [orchestration](../app/pipeline/orchestrator.py), [case writes](../app/case_store.py), [evidence](../app/evidence.py) and [publication](../app/output.py). Record the real entry points, model destinations, fixture runner, runtime versions and all existing locks.
2. Run the fixture locally before adding any remote code. Save the four report files, counts and independent copy hashes. Record the first durable assessment time and final publication time separately. Use the same frozen manifest for the later SMB and companion comparisons.
3. Establish a disabled-path regression check. With no companion enabled, opening setup or a historical case must bind no new network listener, emit no discovery traffic and create no device credentials.

**Stop point** — Only the fixture, baseline, ledger and design contracts belong in this module. Record any unavailable comparison separately.

<a id="m01"></a>

#### M01 — devicekit contracts and fixtures

**Depends:** M00.

**Owns:** `devicekit/{version,protocol,capabilities,messages,validation}.py`, protocol tests and fixture schemas.

**Implement:** typed contract records; version negotiation; canonical identifiers; bounded message schemas and payload lengths; enumerate supported command types explicitly and reject all others. Model control messages, source observations and evidence separately. Make schema validators deterministic and accessible without networking or Windows-only dependencies. Introduce grant/session generation and idempotency fields at this level.

**Tests:** malformed JSON/types, missing/extra required identifiers, oversized data, wrong case/generation, replayed IDs, unsupported protocol versions, deterministic fingerprint, forward-compatible optional fields.

**Gate:** both sides use the same validated contracts and no ad hoc alternative message path exists.

**Build sequence**

1. Define an envelope plus a closed catalog of typed requests and replies. Keep health, location description, grant, inventory, evidence and original transfer schemas separate. Reject unknown operations before any dispatch.
2. Specify normalized serialization for fingerprints and test vectors shared by both peers. Include the operation type, case, grant generation, source version, relevant policy and ordered binary digests. Exclude retry counters and transmission timestamps.
3. Round-trip a minimal valid example for every message in Part II §20.2. Add invalid variants with unknown required fields, repeated JSON keys, negative lengths, inconsistent body sizes and mismatched identities. A newer optional capability may be ignored only when negotiated.

**Check** — Run the protocol tests without a Windows desktop or listening sockets. Both endpoints must produce identical fingerprints for equivalent records.

<a id="m02"></a>

#### M02 — Companion local identity, configuration and permissions

**Depends:** M01.

**Owns:** `companion/{main,config,identity,permissions,resources}.py`.

**Implement:** interactive startup, explicit device display name, owner-chosen folder picker, readonly access, private local config with bounded schema and migrations, OS-protected identity storage, visible pause/revoke/exit. Use separate device and case authorization records; do not expose roots until authenticated and approved. Default denied, including special locations, system/account credential data, reparse points, and placeholders. Provide a narrow capability interface to the rest of the companion, not general filesystem control.

**Tests:** fresh config no authorized locations; explicit grant/deny; expiry, revocation, different removable volume, config corruption, restart with no active case consent.

**Gate:** no remote operation can run yet; local owner can inspect and remove every permission.

**Build sequence**

1. Build a minimal interactive window before tray work. It needs a visible machine name, authorization list, remove action, pause, revoke and exit. On a new profile the list is empty. Restart preserves trusted identities and chosen locations while invalidating active case approval.
2. Bind every selection to the local volume and root identity. Recheck authorization when opening a source. Validate the final opened object against the approved boundary and reject a directory replaced with a junction during selection. Keep the companion's data, protected stores and scratch directory out of the scan.
3. Save settings atomically with a version field. Isolate keys in the operating system's user-protected credential facility. A corrupt file must disable access and offer configuration repair without erasing the user's sources.

**Check** — Replace a removable volume while keeping its drive letter. No new file may be opened until that volume has its own approval.

<a id="m03"></a>

#### M03 — Authenticated LAN transport and pairing

**Depends:** M01–M02.

**Owns:** `devicekit/transport.py`, `companion/{pairing,connection}.py`, `app/devices/{manager,registry,sessions}.py`.

**Implement:** use vetted networking and TLS primitives; no bespoke crypto. Keep manual pairing first, confirm identity visibly on both machines, expire invitations, store trusted peers, refuse unknown/revoked peers, negotiate compatible versions. Keep transport separate from desktop's loopback API and limit it to opted-in private interfaces. Define connection health, graceful disconnect, user-visible errors and revocation. No arbitrary commands or arbitrary read endpoint. Begin with only identity/capability/health exchanges; file operations are not enabled in this package.

**Tests:** valid pairing, invalid/expired/reused invitation, wrong peer identity, unknown/revoked peer, bad schema, version mismatch, network loss and reconnect; verify no exposure of case API and no file access.

**Gate:** two consenting test instances pair and reconnect without expanding permissions. Record actual binding, certificate trust and firewall behavior; no production claim from localhost alone.

**Build sequence**

1. In the desktop Devices screen create a short-lived single-use invitation. The laptop joins explicitly, both screens display the same peer verification information, and both owners confirm. Keep the laptop as the outbound initiator. Display endpoint and permission failures to the operator.
2. Preserve [OwnedDesktop and authorize_desktop](../app/desktop_session.py) and [start_backend](../main.py). The case HTTP API stays on loopback. A separate device listener runs only on a selected private interface when enabled. Integrate its startup and shutdown with `app.api.lifespan`. Stop admissions, drain work and close sessions before releasing the desktop store.
3. Review [the agent wire protocol](../agentkit/wire.py) for framing and bounded I/O. Its current roles are router and worker, its listener is loopback-only and its public endpoint checks reject LAN addresses. Leave those contracts intact. The companion uses separate credentials, trust, addresses and protocol roles. Reserve independent control capacity so a stalled binary transfer cannot block stop or health.
4. Start with capabilities and health only. Test two processes on loopback with ephemeral test trust. Verify that an agent invitation fails at the device endpoint and a device invitation fails at the agent endpoint.

**Check** — Repeat pairing, expiry, revocation and connection recovery with the existing `tests.test_desktop_policy` and `tests.test_agent_wire` suites passing. Disable discovery to demonstrate manual operation.

<a id="m04"></a>

#### M04 — Cases, device inventory and scope enforcement

**Depends:** M03.

**Owns:** `companion/{discovery,inventory}.py`, `app/devices/inventory.py`, `app/sources/{base,companion}.py`; controlled case-store migration.

**Implement:** explicit local approval UI showing selected root IDs and processing scope. A narrow discovery operation only after approval enumerates ordinary readable files in approved folders; preserve safe relative labels and occurrence IDs, record exclusions, process in bounded batches. Never follow unapproved links/junctions or network shares. Recheck volume and root authorization at operation time. The desktop may enumerate only granted locations and persists source occurrences incrementally without requiring all discovery to finish.

**Tests:** synthetic directory corpus, path traversal attempts rejected, symlink/junction crossing rejected on Windows, changed volume, denied case, revoked grant, inaccessible folders, canceled batch, duplicate occurrence, restart and reconciliation.

**Gate:** exact manifest equals ground truth, omissions recorded; zero unauthorized file access. Do not use a real personal filesystem for security tests.

**Build sequence**

1. Replace the single-list minimum in `ScanRequest` with cross-field validation. Keep ordinary roots and MTP root syntax unchanged. Carry typed device selections through `start_scan`, `Orchestrator.start_job` and `ScanJob`. Freeze them, coverage and collection policy in `CaseStore._update_job`. Allow legacy records to deserialize with empty device selections.
2. Keep remote IDs out of `_normalize_roots`, `Path`, `os.walk` on the desktop, native folder actions and archive detection by local path. Establish an explicit source kind, with legacy records defaulting to the current behavior. A remote record has a display label and no local filesystem path. Audit every caller of `FileRecord.path` before allowing that.
3. Introduce the provider boundary in Part II §18.3. Adapt local and portable behavior incrementally. Preserve `_run_portable_batched_job` and its obligation to retain matching bytes before advancing the staging generator.
4. Register approved batches transactionally. Persist device-specific sequence numbers with source rows and gaps. Duplicate batches return the original cursor. A missing sequence cannot mark a device complete. Track each root independently and declare discovery complete only when each has closed or has an explicit terminal gap.

**Check** — Start a remote-only case, a mixed PC/laptop case and a mixed phone/laptop case. Simulate two devices with the same display name, path and bytes. The two occurrences must remain independently addressable.

<a id="m05"></a>

#### M05 — Observation and local preparation

**Depends:** M04.

**Owns:** `companion/{observation,extraction}.py`, shared extraction interface extracted from existing desktop implementation only if necessary.

**Implement:** local consistent observation, strong content digest, extraction against the observed bytes, safe metadata and bounded provenance. Start with ordinary text and images only; expand to existing proven document/office/media/archive support via capability flags rather than new parsers. Isolate unsafe parsers, close resources, reject nested archives or limits exceeded, and preserve explicit coverage. Do not write to source files.

**Tests:** same fixture processed by local and companion adapters returns equivalent digest, prepared evidence and coverage; empty, malformed, huge, unsupported and changing files; timeouts and cancellation.

**Gate:** the shared extractor produces equivalent output on the same bytes; unsupported file types are not silently marked complete.

**Build sequence**

1. Extract the read, snapshot and digest logic around `CaseStore.extract` into a reusable local observation routine. It must run on the laptop without importing the desktop API, opening its database or loading provider credentials. Keep the desktop's existing scratch limits and read-only snapshot behavior.
2. Compare identity, size and timestamps across the open handle and observation. Stream through a bounded snapshot, compute its digest, then parse only the observed bytes. A detailed request must reproduce the fast digest. Never replace a previously observed version in place.
3. Start with plain text and images. Then add documents, media and archives using [bounded parser](../app/extractors/bounded_parser.py) and [archive budgets](../app/archives.py). Include parent digest and nested member ordinals. Keep extracted leaves available until needed bytes are retained, or reproduce them from the same verified parent. Reject ambiguous reconstruction.
4. Use [sample_payload](../app/pipeline/coverage.py) to preserve head and tail ranges, omission markers and derivative indices. Carry the original source time for age-based leads. Never infer age from a staging file. Keep unsupported and metadata-only outputs distinct.

**Check** — Compare sampled bytes, whole-file digest, text mappings, image ordinals, detailed omissions and source metadata with the M00 oracle. Run `tests.test_extraction_coverage` and `tests.test_staging`.

<a id="m06"></a>

#### M06 — Prepared evidence ingestion and case-store transaction

**Depends:** M04–M05.

**Owns:** `app/devices/scheduler.py`, relevant case store persistence, `app/pipeline/distributed_pass.py` adapter.

**Implement:** gate payloads on active case, current scope and correct observation; bound aggregate bytes and in-flight work. Persist operation state and accepted evidence once within a transaction; acknowledgement only after successful durable write. Persist reference to the original source occurrence rather than creating duplicate logical files. Keep GUI progress based on persisted counts.

**Tests:** duplicate or reordered responses, altered content digest, incorrect source, cross-case data, corrupt payload, database transaction failure, restart after commit/before ack.

**Gate:** one accepted result per operation; no partial or duplicated case results.

**Build sequence**

1. Reserve capacity before receiving evidence. Reject an item larger than the total permitted budget immediately. Verify scope, deadline, operation, source, pass, extractor version, exact binary sizes, content hashes, range ordering and locator bounds.
2. Stage required evidence privately under the desktop case. Promote validated bytes to immutable case-controlled names. Commit the operation receipt, observation reference, source version and count changes together. Reconcile unreferenced staged bytes after a crash. Optional samples that cannot be persisted under the policy must be reacquired after restart.
3. Send an acknowledgement only after the durable commit. For identical receipts return the stored result without another write. Inject a failure after filesystem staging, before commit and after commit but before the reply.
4. Reuse `CaseStore._write_source` and `_save_count_changes`. Register whole-file content identity only with a full digest range. Keep device-reported identity and desktop verification separately attributable. Never count an observation as an assessment.

**Check** — Assert exactly one accepted receipt, version and counter change after replay. Reopen the store and inspect `page_sources` along with `tests.test_case_store` and `tests.test_case_lifecycle`.

<a id="m07"></a>

#### M07 — Local/remote source orchestration and inference bridge

**Depends:** M06.

**Owns:** existing `app/pipeline/analysis.py`, source adapter registration, destination adapter integration and orchestrator tests.

**Implement:** let local and companion sources share the same analysis pipeline. Desktop must use existing model destinations; keep local inference default. Integrate approved remote inference through the existing adapter and its genuine qualification rules. Never send new evidence types, raw originals, source credentials or unrestricted paths to GPU workers. Carry provenance through fast/detailed passes and distinguish incompatible observations from negative results. Cancel on both ends; a failed provider cannot turn into a silently accepted result.

**Tests:** same synthetic case local versus companion with deterministic stub; equivalent decision and coverage; local-only network isolation, remote destination consent denial, mixed sources, worker unavailable, incorrect returned metadata, stale generation and cancellation.

**Gate:** end-to-end synthetic case appears in the existing desktop case view via its actual API/UI; do not claim that simulated latency establishes real Colab throughput.

**Build sequence**

1. Separate prepared input from provider selection in [assess](../app/pipeline/analysis.py). Today `prepared is not None` also bypasses admission and selects `dispatch` and `acknowledge`. Introduce explicit provider handling. Only an agent case uses those methods. A laptop sample sent to desktop Ollama still acquires the shared local gate and calls `generate_text` or `generate_vision`.
2. Keep [agent scheduling](../app/agent_pool.py) authoritative for paired slots, and honor the existing local cap in hybrid mode. Freeze both the case's recipient policy and the device grant. Check their intersection before sending each task. A refused remote destination cannot trigger an unapproved fallback. Filter metadata before rendering prompts and exclude private display paths.
3. Reuse the current 12,000-byte prompt cap, 4 MiB encoded-image cap, model context checks, [verdict validator](../app/pipeline/verdicts.py) and `preserve_image`. Check returned locators against the exact submitted sample. Preserve the existing typed gap for an input that does not fit.
4. Share one compatible preparation across leads for a source and pass. After its fast leads settle, call `_qualifying_fast_results` with threshold 0.5, review flags and the existing deeper-coverage rule. Request detailed evidence only for qualifying leads. Preserve the checked fast result if the detailed pass fails.
5. Keep device operation receipts separate from inference receipts. `reserve_dispatch` and `commit_attempt` retain the existing winner and retry semantics. Acknowledge the model worker only after committing its corresponding attempt.

**Check** — With one synthetic laptop source run local, paired and hybrid cases against isolated adapters. Verify exact recipient calls, checked quotes, image indices and the absence of outbound model requests for local cases. Add concurrent local and hybrid cases with a local cap of one. Run `tests.test_agent_cases`, `tests.test_provider_recovery` and `tests.test_end_to_end`.

<a id="m08"></a>

#### M08 — User-approved collection and report provenance

**Depends:** M07.

**Owns:** `companion/transfers.py`, `app/devices/transfers.py`, case-store collection adapters, report rendering.

**Implement:** transparent original collection only for locally approved occurrences under the case policy and collection budget; default to reviewed originals for the initial release. Files remain read-only. Track expected digest/size, stage the destination in case-controlled local storage, verify whole-file hash before publishing a copy, and record failure if it changed. Make cancellation and collection progress visible. Preserve provenance in report and export, including coverage gaps and unavailable originals. No implicit external transfer of originals.

**Tests:** approved original exact digest and length; unapproved request rejected; changed original, interruption, corrupt transfer, insufficient disk, repeated request, cancellation, invalid source label and report reconciliation.

**Gate:** fixture copies match recomputed hashes, and reports show failures instead of a misleading complete result.

**Build sequence**

1. Add a collection decision for each candidate and review it against both the laptop grant and case policy. Keep separate outcomes for pending review, intentionally omitted, requested, downloading, verified, changed, unavailable, over budget and failed. A deliberate evidence-only decision is distinct from a failed promised copy.
2. Reserve the shared case copy budget before accepting bytes. Allow at most one active transfer for the same approved operation. Validate offsets, lengths and declared size. Resume only from a contiguous verified prefix after confirming source identity. Recompute the final digest over actual stored bytes, then atomically promote under the desktop's generated filename.
3. In [output.py](../app/output.py), adapt `_copy_entries` and `finalize_output` so every remote state bypasses the local `_copy_match` path. Use `verified_retained_copy` where appropriate and account for successful bytes once through `record_export`. A malicious display name must never be treated as an output path.
4. Carry device identity, safe label, archive lineage, collection decision, digest source and gaps into `REPORT.md`, `coverage.json`, `results.json` and `manifest.json` where applicable. Keep `commit_publication` and `finish_publication` ordering. A published case is never reopened to append a late download. Later manual retrieval uses a new, authorized, linked collection record.

**Check** — Test a remote candidate when a different local file has the same displayed name. Verify no local open occurred. Recompute all retained copy hashes and check missing and changed copies remain visible. Run `tests.test_publication_recovery` and `tests.test_staging`.

<a id="m09"></a>

#### M09 — Recovery and durable state

**Depends:** M06–M08.

**Owns:** `companion/journal.py`, `app/devices/recovery.py`, existing case-store transaction helpers.

**Implement:** persist scopes and operation state; keep short-lived active grants distinct from remembered pairing; reapprove when a case grant expires or changes. When the device goes offline, pause new requests, keep processing already accepted evidence where consent permits, and reconcile before resuming on the same trusted connection. Recovered records must not create new permission. Existing publish logic stays authoritative.

**Tests:** laptop sleep/reconnect, process kill before and after commit/ack, desktop restart, disk exhaustion, expiry, revoke during transfer, cancel during every phase. Use simulated interruption first and actual Windows sleep in release tests.

**Gate:** no silent coverage loss, duplicate accepted operation or work after revocation.

**Build sequence**

1. Reconcile the device identity, scope generation, inventory cursor, operation IDs, unconfirmed receipts, and verified transfer offsets on reconnect. Keep link status separate from the current `ScanJob.status` enum. A disconnected device does not halt other approved sources.
2. For an active case, resume only still-approved operations. After desktop restart, honor `Store.reconcile_interrupted` and the terminal write guard in `CaseStore._advance`. Build a `restart_of` successor through `Orchestrator.restart`. Require a fresh grant. Verify the current version and any retained copy before treating an occurrence as reusable. Never skip a source solely because `_completed_sources` knows its old ID.
3. Serialize cancel and revocation against admissions and result commits. Reject late generations inside the transaction. Apply cleanup idempotently and return the prior terminal result on repeated cancel. A pending committed publication follows the existing publication retry path.
4. Offer wait, continue other devices, finish with explicit gaps and cancel. Record unenumerated subtrees as unknown coverage. Do not invent a count for missing files.

**Check** — Inject link loss after a batch, after snapshot, after model acceptance, during original transfer and immediately after publication commit. Terminate each side independently. Compare the reopened source and attempt pages, winner counts, reports and copy bytes with the fixture. Run `tests.test_case_lifecycle` and `tests.test_publication_recovery`.

<a id="m10"></a>

#### M10 — Performance and scheduler

**Depends:** M07–M09.

**Owns:** `app/devices/scheduler.py`, `companion/resources.py`, performance harness.

**Implement:** start simple, bounded pipeline; overlap discovery, preparation, transfer and inference. Schedule according to measured capacity, with bounded byte queues and backpressure. Prioritize user control/cancel over data work. Start with original proposal's conservative concurrency (1 discovery per active approved volume, 2 observation, 2 document, 1 heavy-media, 2 evidence transfers, 1 original transfer, 1 generation per inference slot); adjust based on real bottlenecks and laptop power/thermals. No uncontrolled background work.

**Tests:** synthetic workloads of text/images/mixed types; fast/slow providers, queue saturation, fairness, throttled connection, large file, memory caps, cancellation under load.

**Gate:** raw timing and resource reports compared to the same baseline; no accuracy/coverage regression hidden by caching. Performance targets are goals, not release claims.

**Build sequence**

1. Start with the limits in Part II §10.3. Apply per-device CPU and transfer limits plus a global desktop queue. Charge prepared samples against the same 32 MiB budget used by `AgentPool.prepared` across cases. Charge once per allocation, release on all exit paths and avoid waiting for a second reservation while holding the first.
2. Dispatch fairly across devices and cases. Keep at most two ready assessments per available inference slot initially. Reserve independent control capacity, prioritize payloads for idle slots and give large transfers a minimum opportunity to advance. Pause production when downstream work is saturated.
3. Instrument monotonic durations for discovery, snapshot, parsing, transfer, queue, model, verification, collection and publication. Track bytes separately for laptop-to-PC, original downloads and PC-to-model traffic. Compare snapshots of occupied slots, outstanding bytes and CPU/disk saturation before recommending extra workers.

**Check** — With a throttled laptop, one large original, two cases and a delayed model, verify a small text task on the other device completes before the large file finishes. Cancel during saturation and assert no leaked permits, byte reservations or child processes.

<a id="m11"></a>

#### M11 — Incremental indexing and compatible reuse

**Depends:** M04–M10.

**Owns:** `companion/index.py`, desktop reuse/metadata adapters, schema migration.

**Implement:** metadata and content hashes per approved root; cache only if locally authorized, with bounded encrypted-at-rest storage where feasible, expiry and deletion controls. Use size/mtime as hints only, never sole proof of equivalence; revalidate content and scope before reusing prior evidence. Preserve occurrences even when identical bytes share computation. Reassess whenever the lead, model/prompt/settings, extractor, coverage, relevant metadata or privacy policy differs.

**Tests:** changed content with same size/mtime; rename/move, delete, replaced drive, different lead and model, cache corruption, scope change, fresh case, duplicate occurrences across devices.

**Gate:** same semantic outcomes as full scan, independently verified coverage; cached data never widens scope.

**Build sequence**

1. Store only owner-approved index records, scoped by device, volume, location and identity. Metadata hints can prioritize reconciliation. Confirm the current file digest before high-assurance reuse. No persisted content cache is enabled by default.
2. Separate extraction reuse from assessment reuse. Changing a lead can reuse compatible extraction but must trigger assessment. Require equality of every field in `AssessmentKey` including current time-dependent facts. Missing or unstable model identity means reassess. Carry checked locators forward only when they correspond to the same evidence.
3. On a hit, write a new occurrence-specific result with explicit reuse provenance and the source of the prior decision. Never count that as a fresh provider call. Recheck current policy, collection rights, retained copy integrity and case isolation. Previous cases remain unchanged.
4. Make a missing location different from a deleted file. Mark absence only after a complete authorized enumeration. Expose bounded cache expiry, deletion and revocation behavior. Fall back to a full scan on a damaged index.

**Check** — Compare full and incremental results after changing one file without changing length or timestamp, renaming another, deleting a third, replacing the volume, changing a lead, changing the model and revoking a grant. Count exact fresh versus reused observations, calls and copies.

<a id="m12"></a>

#### M12 — Desktop and companion UX

**Depends:** M03–M11 progressively; use synthetic mocks during early development.

**Owns:** `frontend/devices.html`, `frontend/static/{js/devices.js,css/devices.css}`, companion UI/tray, existing New Investigation / Activity / Results integration.

**Implement:** persistent Devices navigation separated from Agents; local/remote location selector; compare granted versus requested roots; clear offline, approval, revoked and error states; preflight summary; visible controls for pause, disconnect, revoke, cancel and original review. Show actual counts from backend, not invented numbers. Respect existing design system and keyboard access. On laptop, show peer identity, exact scope and destination, progress and stop button; any optional tray behavior remains visible and explicitly enabled.

**Tests:** successful pairing and selection, declined consent, local-only operation, offline/partial/changed state, cancellation, wrong source attribution, accessible controls, screenshots at target window widths.

**Gate:** a non-developer can pair two test instances, approve a fixture and see a correct result, or refuse a scan, without CLI.

**Build sequence**

1. Register authenticated device routes before the static mount in [app/api.py](../app/api.py). Device list and progress reads use local snapshots. Unauthorized callers cannot list peers or trigger discovery. Mutations use POST. Test invalid IDs, stale revisions, repeated actions and denied consent.
2. Add Devices to [shell.js](../frontend/static/js/shell.js). In [setup.js](../frontend/static/js/setup.js) keep device selections separate from `selectedRootPaths`. Allow remote-only submission, show approval per device, and invalidate stale recipient or location reviews. Include source, recipients, exposure, collection mode and budgets in the brief.
3. Extend Activity through [workspace.js](../frontend/static/js/workspace.js). Differentiate discovered, read, assessed, reused and retained counts. Use provisional totals until discovery closes. Show a cause for each waiting or partial state. Disable local file-opening actions for remote-only labels and preserve historical display when a peer is offline.
4. Show the laptop owner the proposed PC, authorized scope, destination, transfer ceiling, expiry and stop action. Provide clear revoke and disconnect controls. Remembered trust and optional tray startup remain independently configurable.

**Check** — Extend the patterns in `tools/check_case_browser.py` and `tools/check_agents_browser.py`. Test at widths 320, 390, 900 and 1280, keyboard-only, 200% zoom, and a real native window. Include paired, denied, offline, resumed and historical cases. Record manual screen-reader verification separately.

<a id="m13"></a>

#### M13 — Windows packaging, documentation and release qualification

**Depends:** all above.

**Owns:** `tools/build_companion.py`, packaging config, setup troubleshooting and test runbook.

**Implement:** reproducible Windows x64 build from pinned, reviewed dependencies. Bundle only qualified extractors, no admin service, no auto-start by default. Verify offline startup and docs for local pairing/revocation. State whether artifact is signed; no disabling Windows security features or firewall overrides. Record build hashes and clean uninstall/cleanup path.

**Tests:** fresh Windows 10/11 VM or physical machine, no preinstalled runtime, explicit owner approval, private network pairing, actual Wi-Fi/Ethernet, disk replacement, sleep, cancellation, local/remote mixed case, large-file budgets, real approved GPU workers if available.

**Gate:** real two-machine validation, existing test suite intact, documented evidence and limitations. Package does not ship as production-ready on mock tests alone.

**Build sequence**

1. Choose a portable distribution with a pinned Windows x64 runtime. Verify an unpacked build before a single-file wrapper. Audit native dependency notices, licenses, signing status, installer behavior and offline startup. Do not bundle the desktop database, user config, credentials or model weights.
2. [bounded_parser._run](../app/extractors/bounded_parser.py) currently launches `sys.executable -m app.extractors.bounded_parser`. A frozen launcher must route an explicit parser-child mode before UI startup. Preserve the Windows Job Object limits before providing any input. The child receives only its bounded request and scratch access. Test recursion, timeout, cancellation and parent exit.
3. [Runtime verification](../tools/prepare_windows_runtime.py) expects a private interpreter layout. Qualify the packaged layout separately, retaining the actual loaded SQLite path, hash, version and source identity checks. Test on a clean Windows machine without Python or Ollama.
4. Run the approved two-computer scenario over Ethernet and Wi-Fi, then repeat with sleep, a replaced drive and a stopped desktop. Verify the original hashes, report coverage, first-run consent, uninstall and rollback. Record exact package hashes, OS and hardware, deployment limitations and each external gate separately.
5. Roll back by stopping admissions, draining or cancelling work, revoking trust, closing listeners and disabling the feature. Retain historical case data. Test any database restoration on a disposable copy using its matching application version.

**Check** — Run `tests.test_windows_runtime` and the full qualification matrix. Report separately whether simulated, native, two-machine, commercial and hosted tests ran. An unavailable physical trial remains open even if the package builds.

### 4. Integration boundaries and merge order

```
M00 baseline
  ↓
M01 contracts → M02 local authorization → M03 pairing → M04 inventory
                                                        ↓
M05 extraction → M06 ingestion → M07 inference → M08 collection
                                                        ↓
M09 recovery → M10 performance → M11 incremental → M12 UX → M13 release
```

Use the sequence in the module index. Prototypes may consume frozen fixtures early. Integrate changes to the store, orchestrator and scanner sequentially, then verify the combined behavior in a fresh test directory.

### 5. Data and API integration checklist

- [ ] Existing local scanner and report producer remain usable with Companion disabled.
- [ ] Desktop device registry stores trusted-device IDs and current state, not unapproved filesystem paths or arbitrary command strings.
- [ ] Grants stay device-side authoritative; case-store persists the approved snapshot/generation for evidence audits.
- [ ] Unique constraints prevent duplicate case occurrences and operation acceptance. Migration is transactional, versioned, backed up and tested against a copy, never directly against the only case database.
- [ ] Desktop UI calls the authenticated loopback API only. Companion network surface is separate and strictly scoped.
- [ ] Device health data carries brief bounded metrics; rate limit and avoid exposing private filenames.
- [ ] Local search and remote investigation results share models and UI filters without losing origin.
- [ ] Consumer APIs never confuse file discovery with assessed coverage or locally cached results with current observations.
- [ ] Original output and logs remain local unless deliberately exported; external analysis requires a separate explicit permission and compatible policy.
- [ ] Revocation/cancellation prevents future access, rejects late results, closes active work and cleans temporary data according to policy.
- [ ] For all new API endpoints, contract test success, denial, invalid input, wrong case, and stale peer states.

### 6. Benchmarks and hard release gates

Use the original 10,000-source fixture plan as a goal, plus a small (20–50 files) deterministic fixture for each PR. Use synthetic data for verification. Distinguish files from archive members, duplicates and total source occurrences; define the exact denominator in the manifest. Each mixed test holds constant inputs, extraction policy, model version, inference settings, and privacy scope. Repeat at least five measured runs with alternating order and cold/warm runs separately. Report median and dispersion, network bytes, peak RAM, source coverage, hashes and end-to-end time. Compare local, SMB and companion sources, plus authorized local/hybrid/remote inference where available. No claimed throughput from mock providers without a clear simulation label.

Stop release for any of the following issues — unauthorized root/volume access, identity mismatch, denied grant ignored, cross-case leakage, unexpected external traffic, changed-source attribution, duplicate accepted operation, incorrect original hash, lost coverage, private data/credentials in logs, old local workflow regression, or uncontrolled resource use. Physical Windows tests distinguish observed behavior from simulations. Require actual performance evidence before claiming any of the original targets.

<a id="module-handoff"></a>

### 7. Module handoff

Replace `Mxx` with the next module eligible for implementation. Begin with `M00` on a fresh checkout.

```text
Implement Mxx only from docs/Deerstalker-Companion-Implementation-Guide.md.
Work directly in one session without subagents.
Start with the project instructions, current branch and uncommitted changes.
Check the dependency receipts, shared contracts and relevant implementation.
Keep the companion disabled by default and sources read-only. Use disposable
synthetic inputs with isolated providers. Do not send private content externally.
Add the module's tests, implement its deliverable and run adjacent regressions.
Check the applicable UI or API entry point and verify durable outputs.
If blocked, finish independent checks and record precisely what remains.
Return the completion record, open gates and next eligible module. Stop there.
```

For example, after M07 tests exist, use the same test environment as the baseline with a fresh data folder.

```powershell
$env:APP_DATA_DIR = Join-Path $run 'after-M07'
& $py -B -m unittest -v tests.test_distributed_cases tests.test_agent_cases tests.test_provider_recovery tests.test_end_to_end
if ($LASTEXITCODE) { throw 'Investigate the M07 regression' }
& $py -B -m unittest discover -v *> "$run\after-M07.log"
$afterExit = $LASTEXITCODE
Get-Content "$run\after-M07.log" -Tail 8
if ($afterExit) { throw 'Inspect the full regression log' }
git diff --check
```

### 8. Module completion record

For each module, keep one short artifact or entry in the project work log:

- Module ID / owner / base commit / working tree snapshot
- Requirements implemented and deviations with reasons
- Files changed and public interface names
- Commands executed, pass/fail counts and fixture outputs
- Security/authorization checks and negative cases
- Measured performance versus baseline, or not measured
- Windows/physical validation status and unresolved limitations
- Review result, merge state, next package and dependencies

### Dependency and rollback checklist

| Milestone | Evidence required to proceed | Safe fallback |
| --- | --- | --- |
| M00–M03 | Reproducible local baseline, strict schemas, local owner approval controls, authenticated health only | Close the device listener and revoke test trust |
| M04–M06 | Inventory matches the manifest, observation remains immutable, replay produces one receipt | Disable device admission, retain committed history, discard only unreferenced private staging |
| M07–M09 | Same decisions and verified bytes, explicit gaps, isolation and restart recovery | Drain or cancel work and return new jobs to local sources |
| M10–M11 | Measured bottlenecks and reproducible fresh versus reused results | Restore bounded defaults, disable reuse and reconcile from scratch |
| M12–M13 | Keyboard and native walkthrough, clean installation, physical trials and a recorded release decision | Stop the companion, undo its opt-in startup setting and remove its trust, retaining cases |

---

<a id="product-plan"></a>

## Part II — Product plan and roadmap

The following 25 sections capture the intended experience and longer-term goals. The module index defines implementation order. All interface statistics and throughput examples are illustrative.

**Project:** Deerstalker\
**Component:** Windows Remote Device Companion\
**Target version:** v1.0\
**Status:** Planning only\
**Primary objective:** Allow one central PC to investigate files across multiple personal computers efficiently, with centralized control, distributed extraction and optional GPU-accelerated analysis.

---

### 1. Vision

You should be able to sit at your desktop PC, open Deerstalker, select your laptop from a list of connected devices, and investigate its entire accessible filesystem as easily as selecting a local drive.

The laptop runs a lightweight companion application responsible for interacting with its own filesystem. Your desktop manages everything else.

For example, you could launch an investigation involving:

- Your desktop's `C:`, `D:` and `E:` drives.
- Your laptop's internal SSD.
- An external HDD connected to your laptop.
- A connected phone through Deerstalker's existing MTP integration.
- Multiple GPU agents performing inference.

Everything belongs to one investigation, with one progress interface, one evidence collection and one final report.

#### 1.1 Core design principles

- **One central control interface.**
- Minimal setup on secondary devices.
- Minimal network traffic.
- Parallel processing across devices.
- Read-only access to original files.
- Explicit authorization of accessible storage.
- Automatic reconnection and recovery.
- Incremental scanning.
- Compatibility with existing Deerstalker functionality.
- No dependency on commercial inference APIs.

---

### 2. System architecture

```
                       DEERSTALKER DESKTOP
                     Central control computer
                  ┌─────────────────────────────┐
                  │ Investigation management    │
                  │ Device management           │
                  │ Task scheduling             │
                  │ Evidence verification       │
                  │ Case database               │
                  │ Reports and exports         │
                  └──────────────┬──────────────┘
                                 │
             ┌───────────────────┼────────────────────┐
             │                   │                    │
             ▼                   ▼                    ▼
      LOCAL STORAGE       REMOTE STORAGE       INFERENCE SYSTEM
      ┌───────────┐      ┌──────────────┐      ┌──────────────┐
      │ PC drives │      │ Laptop       │      │ Desktop GPU  │
      │ USB drives│      │ Companion    │      │ Local Ollama │
      │ MTP phone │      ├──────────────┤      ├──────────────┤
      └───────────┘      │ Second PC    │      │ Colab Router │
                         │ Companion    │      ├──────────────┤
                         ├──────────────┤      │ GPU Agent 1  │
                         │ Other device │      │ GPU Agent 2  │
                         │ Companion    │      │ GPU Agent 3  │
                         └──────────────┘      └──────────────┘
```

The architecture separates three responsibilities.

| Component  | Responsibility                                                |
| ---------- | ------------------------------------------------------------- |
| Desktop    | Controls investigations and owns their results                |
| Companion  | Discovers, reads and extracts content from authorized storage |
| GPU agents | Analyze prepared content using AI models                      |

A computer could eventually perform multiple roles simultaneously.

For example, your laptop could contribute both storage and inference capacity if it has suitable hardware.

---

### 3. Companion application

#### 3.1 Distribution

The intended experience is a single portable Windows application.

```
DeerstalkerCompanion.exe
```

The user should be able to download it, launch it, pair it and begin scanning.

The companion should eventually bundle its own qualified runtime and required extraction dependencies.

##### Installation requirements

- Windows 10 or Windows 11 x64.
- No separate Python installation.
- No Ollama installation required for storage functionality.
- No Google account.
- No ngrok installation.
- No administrator privileges for ordinary user-readable files.
- No manual dependency installation.

Initial development can use the existing qualified Python environment. Standalone packaging follows functional validation and dependency licensing review.

#### 3.2 Operating modes

| Mode           | Function                                                        |
| -------------- | --------------------------------------------------------------- |
| Storage only   | Provides authorized filesystem access and extraction            |
| Storage + CPU  | Uses additional CPU capacity for document and media preparation |
| Storage + GPU  | Also contributes compatible local inference capacity            |
| Inference only | Contributes inference without exposing storage                  |
| Paused         | Retains pairing while suspending new work                       |

**Version 1.0 should prioritize Storage only and Storage + CPU.**

GPU contribution should follow once the storage pipeline is stable.

---

### 4. Companion interface

The companion should feel like a small utility belonging to the existing Deerstalker ecosystem.

It should remain lightweight and require little interaction after setup.

#### 4.1 Main window

```
┌──────────────────────────────────────────────┐
│  DEERSTALKER                  Companion      │
├──────────────────────────────────────────────┤
│                                              │
│  ● Connected to Desktop-PC                   │
│                                              │
│  Device name        Personal Laptop         │
│  Connection         Local network            │
│  Status             Preparing files          │
│                                              │
│  AUTHORIZED STORAGE                          │
│                                              │
│  ☑ C:\Users\Example                          │
│  ☑ D:\                                       │
│  ☐ External USB Drive                        │
│                                              │
│  + Add location                              │
│                                              │
│  CURRENT INVESTIGATION                       │
│                                              │
│  Files discovered       148,293              │
│  Files prepared          32,814              │
│  Data transferred        842 MB              │
│                                              │
│  ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━           │
│                                              │
│  [ Pause ]     [ Settings ]    [ Disconnect ]│
└──────────────────────────────────────────────┘
```

#### 4.2 System tray

Closing the main window should optionally minimize the companion to the Windows system tray.

Tray menu:

- Open Companion
- Current investigation
- Pause transfers
- Resume transfers
- Manage authorized folders
- Resource usage
- Disconnect
- Exit

An explicit setting should control whether the companion starts when the user signs into Windows.

#### 4.3 Local visibility

The laptop should always make its activity visible.

The owner should be able to see:

- Which desktop is connected.
- Which investigation is running.
- Which folders are authorized.
- Whether files are being processed locally or shared with remote inference workers.
- Current transfer volume.
- Current resource usage.
- When the investigation started.

A local stop control should remain available throughout an investigation.

---

### 5. Device discovery and pairing

The pairing experience should borrow heavily from Phone Studio and the newly implemented Colab Agents system.

#### 5.1 Automatic discovery

When Deerstalker and a companion are running on the same trusted local network, they should be able to discover each other through an opt-in local service advertisement.

The desktop should display something like:

```
Available devices

┌───────────────────────────────────────────┐
│ 💻  Personal Laptop                     │
│     Windows 11 · Local network            │
│                              [ Pair ]     │
└───────────────────────────────────────────┘
```

Discovery should advertise minimal information until pairing is confirmed.

Manual invitations are the initial pairing method. Discovery can be enabled later.

#### 5.2 Pairing workflow

##### On the desktop

1. Open **Devices → Add device**.
2. Select the trusted private network interface.
3. Generate a temporary private invitation and display the desktop identity.

##### On the laptop

1. Launch Deerstalker Companion and choose a recognizable display name.
2. Select **Pair with desktop** and enter the invitation.
3. Check that the verification details agree on both screens.
4. Confirm the pairing on both computers, then select authorized locations on the laptop.

The devices can remember each other for future sessions. Approve each investigation separately.

#### 5.3 Connection design

The companion should use a dedicated encrypted connection, reusing suitable parts of the existing agent transport.

Proposed characteristics:

- Persistent secure WebSocket connection.
- Mutual device authentication.
- Short-lived, single-use pairing invitations.
- Persistent trusted-device identities.
- Windows-protected credential storage.
- Automatic reconnection.
- Explicit device revocation.
- Protocol version negotiation.
- Connection health monitoring.

The existing desktop application API should retain its exclusive loopback binding. Companion communication should use a separate, narrowly scoped transport.

Where practical, the laptop should initiate the connection to the desktop, minimizing inbound access requirements on secondary devices.

#### 5.4 Network support

| Connection type            | Priority             |
| -------------------------- | -------------------- |
| Home Ethernet              | P0                   |
| Home Wi-Fi                 | P0                   |
| Direct Ethernet connection | P1                   |
| Private VPN connection     | P2                   |
| Internet relay             | Future consideration |

The initial release should operate entirely within an authorized private network.

The existing Colab ngrok tunnels remain dedicated to inference workers.

---

### 6. Storage authorization

#### 6.1 Available scope presets

The companion should provide convenient configuration presets.

| Preset                | Included locations                                        |
| --------------------- | --------------------------------------------------------- |
| Personal files        | Desktop, Documents, Downloads, Pictures, Videos and Music |
| All personal storage  | Accessible user profile and selected personal data drives |
| All accessible drives | Explicitly approved readable storage volumes              |
| Custom                | Individually selected folders and drives                  |

The desktop should receive the resulting authorized locations and their available capabilities.

#### 6.2 Drive management

Each storage location should expose:

- Device identity.
- Volume identity.
- Drive letter.
- Volume label.
- Filesystem type.
- Total capacity.
- Available capacity.
- Removable status.
- Availability.
- Authorized scope.
- Last successful investigation.

Volume identity must be independent of the drive letter. This prevents a different external disk inserted later from silently inheriting authorization.

#### 6.3 Exclusions

The companion should exclude unsafe or unsuitable locations by default.

Examples:

- Deerstalker application data.
- Companion working directories.
- Existing investigation output.
- Filesystem links that cross approved boundaries.
- Offline cloud placeholders.
- Inaccessible protected storage.
- Active application temporary files.
- Explicitly excluded folders.

Optional exclusions should cover:

- Windows system directories.
- Installed program directories.
- Browser caches.
- Development dependency folders.
- Build artifacts.
- Temporary directories.
- Recycle bins.

Every exclusion should be distinguishable from an ordinary negative search result.

A whole-laptop investigation means the approved, accessible filesystem. It does not imply raw-disk acquisition, deleted-file recovery or bypassing Windows permissions.

---

### 7. Desktop integration

#### 7.1 New Devices section

Add a permanent **Devices** section to the current Deerstalker sidebar.

```
WORKSPACE

  Case library
  New investigation
  Devices
  Agents

REFERENCE

  Sample case
  Workspace guide
```

The distinction should remain clear.

- **Devices** are places where files exist.
- **Agents** are machines that perform inference.

A device may eventually belong to both categories.

#### 7.2 Devices dashboard

```
Devices                                      + Add device

3 connected                                  1 offline

┌────────────────────────────────────────────────────────┐
│ 🖥 Desktop PC                               THIS PC     │
│ Windows 11                                             │
│ 3 drives · 4.2 TB                                      │
│ ● Available                                            │
├────────────────────────────────────────────────────────┤
│ 💻 Personal Laptop                         CONNECTED   │
│ Windows 11 · Ethernet                                  │
│ 2 authorized locations · 952 GB                        │
│ ● Available                    [ Manage ] [ Scan ]     │
├────────────────────────────────────────────────────────┤
│ 💻 Secondary Laptop                         OFFLINE     │
│ Last connected 2 days ago                              │
│                                 [ Manage ]             │
└────────────────────────────────────────────────────────┘
```

#### 7.3 New investigation interface

Extend the existing Search locations panel.

```
SEARCH LOCATIONS

▼ This computer
  ☐ C:\                  Windows
  ☑ D:\                  Personal
  ☐ E:\                  Archive

▼ Personal Laptop                         ● Online
  ☑ Personal files
  ☑ D:\                  Storage
  ☐ External SSD

▼ Connected phone
  ☐ Internal storage

+ Add a folder or drive
+ Connect another device
```

The user should be able to select multiple computers within the same investigation.

##### Additional controls

- Select all authorized locations on a device.
- Exclude selected subfolders.
- Choose file categories.
- Specify date ranges.
- Specify file size ranges.
- Choose whether previous extraction results may be reused.
- Choose whether matching originals should be collected.
- Choose the inference destination.

#### 7.4 Investigation review

Before starting, Deerstalker should summarize:

| Property                   | Example                      |
| -------------------------- | ---------------------------- |
| Source devices             | Desktop PC, Personal Laptop |
| Selected locations         | 5                            |
| Estimated files            | 284,000                      |
| Estimated source size      | 1.2 TB                       |
| Estimated network transfer | Calculating                  |
| Analysis destination       | Colab agents + this computer |
| Active inference slots     | 4                            |
| Original file collection   | Candidate matches only       |
| Coverage                   | Standard                     |
| Incremental scanning       | Enabled                      |

Estimates should remain explicitly provisional until sufficient information is available.

---

### 8. Distributed investigation pipeline

This is the most important technical component of the companion.

The primary performance improvement comes from doing filesystem-intensive work on the machine where the files physically exist.

#### 8.1 Existing shared-folder approach

```
Laptop storage
      │
      │ Original file contents
      ▼
Desktop PC
      │
      ├── Read file
      ├── Hash file
      ├── Extract text
      ├── Decode media
      ├── Generate derivatives
      │
      ▼
AI inference
```

Large files and repeated analysis passes can generate considerable network traffic.

#### 8.2 Companion approach

```
Laptop storage
      │
      ▼
Laptop Companion
      │
      ├── Discover files
      ├── Read files locally
      ├── Calculate hashes
      ├── Extract text
      ├── Decode media
      ├── Generate image derivatives
      └── Prepare coverage information
      │
      │ Bounded evidence payload
      ▼
Desktop PC
      │
      ├── Validate incoming payload
      ├── Register source
      ├── Construct investigation prompts
      ├── Schedule analysis
      └── Validate responses
      │
      ▼
GPU inference
```

When an investigation identifies a candidate, the desktop can request the corresponding original file separately.

#### 8.3 Pipeline stages

##### Stage 1 — Discovery

The companion enumerates files under the selected authorized locations.

It streams discovery records to the desktop in batches.

Each record contains:

- Stable device ID.
- Authorized location ID.
- File occurrence ID.
- Relative display path.
- File extension.
- File size.
- Modification timestamp.
- File type.
- Availability.
- Applicable restrictions.

The desktop can begin processing discovered files immediately.

There should be no requirement to finish enumerating the entire laptop first.

##### Stage 2 — Initial filtering

The companion applies investigation-specific filters:

- Included file types.
- Excluded file types.
- Modification dates.
- File sizes.
- Authorized directory boundaries.
- Existing indexing information.

Every filtered source should retain an appropriate coverage classification.

##### Stage 3 — Local file observation

For an eligible file, the companion:

1. Opens the file locally.
2. Verifies that its identity still matches the discovery record.
3. Reads a consistent snapshot.
4. Calculates its SHA-256 digest.
5. Extracts content from the observed bytes.
6. Verifies that the source remained stable during observation.
7. Records extraction coverage and omissions.

The same observed bytes must underpin the extracted material and reported source identity.

##### Stage 4 — Content preparation

The companion generates the minimum evidence required for the selected pass.

| File type        | Prepared payload                                            |
| ---------------- | ----------------------------------------------------------- |
| TXT              | Bounded text excerpts                                       |
| PDF              | Extracted text, page references and relevant rendered pages |
| DOCX             | Extracted document text and source offsets                  |
| XLSX             | Selected cell content and worksheet references              |
| PPTX             | Slide text and relevant image derivatives                   |
| JPG, PNG, HEIC   | Resized image derivatives                                   |
| Video            | Sampled frames and applicable metadata                      |
| Audio            | Supported metadata and available extraction results         |
| Archive          | Authorized extracted members with archive lineage           |
| Unsupported file | Available metadata and explicit coverage limitation         |

The companion should share the desktop's extraction library to prevent inconsistent behavior between devices.

##### Stage 5 — Transfer

Prepared evidence travels over the encrypted companion connection.

The desktop receives:

- Source identity.
- Content fingerprint.
- Prepared text.
- Image derivatives.
- Evidence locator mapping.
- Extraction version.
- Coverage information.
- Processing timings.

The desktop validates all incoming structures and enforces its own payload limits.

##### Stage 6 — AI analysis

The desktop distributes assessments through the existing inference infrastructure.

Compatible destinations eventually include:

- Desktop Ollama.
- Colab agents.
- Hybrid desktop and Colab inference.
- Existing commercial providers where explicitly selected.
- Future compatible companion GPUs.

The existing agent scheduler should continue controlling inference capacity.

The companion should receive no commercial API credentials or Colab pairing secrets.

##### Stage 7 — Detailed analysis

When a preliminary assessment qualifies for deeper analysis, the desktop requests a detailed extraction from the originating companion.

The companion verifies that the observed source digest still matches the fast-pass observation.

If the source changed:

- Reject the inconsistent detailed observation.
- Preserve the original preliminary assessment.
- Mark the source as changed.
- Offer controlled reanalysis of the new version.

##### Stage 8 — Evidence collection

An approved original file is transferred according to the investigation's collection policy.

The desktop verifies the received bytes against the original observation.

##### Stage 9 — Publication

The desktop finalizes the investigation using its existing report pipeline.

All source provenance, extraction coverage, attempts, candidate matches, errors and collected files remain associated with the central case.

---

### 9. Network optimization

#### 9.1 Transfer only necessary content

Consider an illustrative investigation involving 10,000 photographs.

| Metric                     | Shared-folder approach  | Companion approach |
| -------------------------- | ----------------------- | ------------------ |
| Average original           | 5 MB                    | 5 MB               |
| Average initial derivative | —                       | 150 KB             |
| Original collection        | All files read remotely | 100 candidates     |
| Initial image transfer     | 50 GB                   | 1.5 GB             |
| Candidate originals        | Already read or reread  | 500 MB             |
| Approximate total          | 50 GB or more           | 2 GB               |

Under those assumptions, the companion would reduce laptop-to-desktop traffic by approximately **96%**.

Actual savings depend on file types, derivative sizes, detailed analysis, retries and candidate frequency.

#### 9.2 Persistent connections

Keep device connections open for the duration of a session.

Use separate logical channels for:

1. Device control and health.
2. Discovery records.
3. Prepared content.
4. Original file transfers.
5. Progress and acknowledgements.

Large transfers must never prevent cancellation or health messages from being processed promptly.

#### 9.3 Binary transfer

Use binary frames for:

- JPEG derivatives.
- Video frames.
- Document previews.
- Original file chunks.

Convert images into any provider-required representation only at the inference adapter boundary.

#### 9.4 Compression

Apply compression selectively.

| Content       | Strategy                            |
| ------------- | ----------------------------------- |
| Text excerpts | Compress when worthwhile            |
| JSON metadata | Compress larger batches             |
| JPEG          | Transfer directly                   |
| PNG           | Usually transfer directly           |
| Video frames  | Transfer prepared compressed frames |
| ZIP archives  | Avoid redundant compression         |

#### 9.5 Transfer prioritization

Default priorities:

1. Cancellation and control messages.
2. Health checks and acknowledgements.
3. Payloads required by available inference slots.
4. Detailed analysis requests.
5. Discovery and metadata batches.
6. Original candidate collection.
7. Background indexing.

Introduce fairness so large candidate transfers and lower-priority devices continue making progress.

---

### 10. Performance and scheduling

#### 10.1 Parallel execution architecture

All major stages should overlap.

```
Time ───────────────────────────────────────────────►

Discovery     ██████████████████████████████████
Extraction       ██████████████████████████████████
Transfer            ████████████████████████████████
GPU 1                  █████████████████████████████
GPU 2                  █████████████████████████████
GPU 3                  █████████████████████████████
Detailed pass                ███████████████████████
Collection                       ███████████████████
Reporting                                           ███
```

A slow PDF should not stall unrelated image analysis. A large video should not prevent a text file from reaching an available GPU.

#### 10.2 Device-aware scheduling

Each companion periodically reports:

- CPU utilization.
- Available memory.
- Disk activity.
- Available temporary storage.
- Network throughput.
- Extraction queue length.
- Average preparation time by file type.
- Battery state.
- Power connection.
- Active transfer count.

The desktop adjusts the requested workload according to observed capacity.

#### 10.3 Initial concurrency settings

These are proposed starting values to benchmark.

| Resource                        | Initial setting                               |
| ------------------------------- | --------------------------------------------- |
| Discovery workers               | 1 per active volume, subject to device limits |
| File observation workers        | 2                                             |
| Document extraction workers     | 2                                             |
| Heavy media extraction workers  | 1                                             |
| Simultaneous evidence transfers | 2                                             |
| Simultaneous original transfers | 1                                             |
| GPU generations                 | 1 per GPU                                     |
| Prepared evidence memory        | 32 MiB shared desktop budget                  |
| Discovery batch                 | Up to 128 records                             |

Concurrency should increase only when measurements demonstrate a meaningful gain without excessive memory, disk contention or thermal impact.

#### 10.4 Backpressure

The desktop controls how much work it requests ahead of time.

Proposed initial target:

**Two prepared assessments per available inference slot**, subject to byte and memory budgets.

With five available GPUs, the desktop would aim to keep approximately ten assessments ready.

If the inference queue becomes full:

- Slow extraction.
- Reduce outstanding payload requests.
- Continue lightweight discovery within bounded limits.
- Avoid accumulating thousands of prepared files in memory.

When the queue empties, permit more preparation capacity where resources allow.

#### 10.5 Adaptive device profiles

| Profile       | Intended usage                            |
| ------------- | ----------------------------------------- |
| Quiet         | Laptop being actively used                |
| Balanced      | Ordinary background investigation         |
| Performance   | Laptop plugged in and available           |
| Battery saver | Restricted CPU, disk and network activity |
| Custom        | User-selected resource limits             |

The default should be Balanced.

The companion should respect explicit power settings and provide an optional, visible keep-awake setting during approved investigations.

---

### 11. Incremental scanning

This should become one of the companion's biggest long-term advantages.

Running an investigation against 500,000 files should become substantially cheaper after the initial index has been created.

#### 11.1 Local device index

The companion maintains a local SQLite index containing:

- Device identity.
- Volume identity.
- Stable file identity when available.
- Current relative path.
- File size.
- Modification time.
- Last observed content digest.
- Extraction version.
- Last observation time.
- Previous extraction availability.
- Index validity state.

The index should default to metadata and content fingerprints.

Persistent plaintext document excerpts and image caches should require explicit user authorization.

#### 11.2 Scan modes

##### Full scan

Enumerate and examine every eligible source according to the configured investigation coverage.

##### Incremental scan

Use the previous index to establish which files are likely unchanged.

Process:

- New files.
- Modified files.
- Previously unreadable files.
- Previously incomplete files.
- Files affected by changed extraction rules.
- Files requiring different investigation coverage.

##### Verify changes

Recheck file identity and content fingerprints before relying on previous observations.

##### New lead against existing storage

Reuse compatible extraction results where authorized and valid.

Run fresh model assessments for the new investigation lead.

#### 11.3 Cache invalidation

Previous results must be invalidated when relevant inputs change.

| Change                            | Required action                                                   |
| --------------------------------- | ----------------------------------------------------------------- |
| File content changed              | Re-extract and reassess                                           |
| File renamed                      | Update occurrence information and recheck path-dependent analysis |
| File moved                        | Revalidate identity and authorized location                       |
| File deleted                      | Record absence                                                    |
| Search lead changed               | Reassess                                                          |
| AI model changed                  | Reassess                                                          |
| Prompt changed                    | Reassess                                                          |
| Extraction implementation changed | Re-extract affected content                                       |
| Coverage mode changed             | Reuse only compatible observations                                |
| Time-dependent lead changed       | Recalculate time-sensitive metadata                               |

File size and modification timestamps should be treated as change indicators. High-assurance reuse requires stronger identity verification.

#### 11.4 Future filesystem change tracking

Later versions should evaluate Windows filesystem change notifications and NTFS change journals to accelerate repeat investigations.

If change history becomes incomplete or unavailable, the companion should fall back to a normal reconciliation scan.

---

### 12. Duplicate detection

The desktop may encounter the same file across multiple devices.

For example:

```
Desktop
  D:\Photos\Summer\IMG_2048.jpg

Laptop
  C:\Users\Example\Pictures\IMG_2048.jpg

External drive
  E:\Backup\Photos\IMG_2048.jpg
```

All three could contain identical content.

#### 12.1 Content-level optimization

When a source digest matches an existing observation, Deerstalker should determine whether previous extraction or assessment work is compatible.

Potential savings:

- Avoid repeated content extraction.
- Avoid transferring identical derivatives.
- Avoid identical model requests.
- Avoid storing redundant original bytes when appropriate.

#### 12.2 Preserve individual occurrences

Even when computational work is reused, the investigation must retain each occurrence separately.

Every occurrence should preserve:

- Device.
- Volume.
- Location.
- Filename.
- Modification information.
- Source identity.
- Applicable metadata.
- Investigation outcome.

#### 12.3 Assessment reuse requirements

An assessment can be reused only when every result-affecting input matches, including:

- Content digest.
- Prepared evidence digest.
- Investigation lead.
- Prompt version.
- Model identity and digest.
- Generation settings.
- Analysis pass.
- Relevant metadata.
- Coverage configuration.

Cross-device reuse should respect the investigation's privacy policy and authorization boundaries.

---

### 13. Evidence collection and original files

#### 13.1 Collection modes

| Mode                | Behavior                                     |
| ------------------- | -------------------------------------------- |
| Candidate originals | Automatically download matching source files |
| Reviewed originals  | Download candidates approved by the user     |
| Evidence only       | Retain approved excerpts and derivatives     |
| Manual collection   | Request individual originals when needed     |

Companion sources default to **Reviewed originals**. Automatic collection requires explicit approval for that investigation. Existing local and phone collection policies remain unchanged.

#### 13.2 Verified original transfer

For each requested original:

1. Desktop requests the specific authorized source occurrence.
2. Companion confirms its current identity.
3. Companion verifies that the source remains within the authorized location.
4. Transfer begins in bounded chunks.
5. Desktop writes to temporary case-controlled storage.
6. Desktop calculates the complete SHA-256 digest.
7. Desktop compares it against the original observation.
8. The verified temporary file is promoted into the evidence collection.
9. The case database records its verified location.

If the digest differs, the transferred file must not be published as the original analyzed evidence.

#### 13.3 Large file handling

Large video files and archives require:

- Chunked transfers.
- Resumable downloads.
- Transfer speed limits.
- Available disk space checks.
- Maximum case collection budgets.
- File version validation before resuming.
- Independent transfer cancellation.

#### 13.4 Evidence availability

Every candidate should show its collection state.

```
✓ Original collected and verified
✓ Evidence retained
↻ Original transfer in progress
◷ Waiting for laptop
! Source changed since analysis
! Original exceeds collection budget
! Original unavailable
```

A model assessment can remain visible even if the original cannot subsequently be collected.

---

### 14. Reliability and automatic recovery

#### 14.1 Laptop temporarily disconnects

Examples:

- Wi-Fi interruption.
- Laptop enters sleep mode.
- Laptop lid closes.
- Companion restarts.
- Router restarts.
- Laptop changes its network address.

The desktop follows this sequence when a device drops offline.

1. Mark the device temporarily unavailable.
2. Stop issuing new source requests to that device.
3. Hold new dispatch from the disconnected device until its grant is revalidated. Reconcile results already in flight.
4. Continue investigating other available devices.
5. Preserve outstanding task records.
6. Reconnect automatically when the trusted companion returns.
7. Reconcile outstanding work.
8. Resume eligible operations.

#### 14.2 Durable checkpoints

The desktop should persist checkpoints for:

- Investigation identity.
- Approved source devices.
- Authorized locations.
- Discovery progress.
- Registered source occurrences.
- Completed observations.
- Extraction requests.
- Received evidence.
- Model attempts.
- Accepted results.
- Original collection progress.
- Publication state.

The companion maintains a smaller device-side journal for outstanding operations and resumable transfers.

#### 14.3 Duplicate prevention

Every operation should have a unique identity and an associated input fingerprint.

Repeated communication must be safe.

If the desktop loses an acknowledgement, it should query the operation's status before repeating work.

The desktop should accept a result only when its operation ID, generation, source version and expected fingerprint agree with the durable case record.

#### 14.4 Investigation completion choices

If one device remains unavailable, the user should be able to choose:

- Keep waiting.
- Pause the investigation.
- Continue with available devices.
- Finish with recorded coverage gaps.
- Cancel the investigation.

A disconnected laptop must never silently become a successfully scanned laptop.

---

### 15. Privacy and security

#### 15.1 Device permissions

Each paired device receives a specific permission profile.

| Permission                        | Default                             |
| --------------------------------- | ----------------------------------- |
| Discover authorized folders       | Allowed                             |
| Read authorized files             | Allowed                             |
| Extract supported content         | Allowed                             |
| Transfer prepared evidence        | Allowed for approved investigations |
| Transfer original candidates      | Requires collection permission      |
| Send content to remote AI workers | Requires explicit approval          |
| Modify source files               | Denied                              |
| Delete source files               | Denied                              |
| Execute arbitrary commands        | Denied                              |
| Access unapproved locations       | Denied                              |
| Change device security settings   | Denied                              |

#### 15.2 Investigation approval

Pairing establishes trust between devices.

Each investigation additionally defines:

- Approved source locations.
- Permitted content categories.
- Approved inference destinations.
- Original collection policy.
- Maximum transfer budget.
- Applicable privacy restrictions.

The laptop displays these details and requests a fresh approval before each investigation. A saved preset can prefill the review.

#### 15.3 Data boundaries

##### Stored on the laptop

- Companion configuration.
- Trusted device identities.
- Local index.
- Temporary extraction files.
- Outstanding operation journal.
- Optional authorized extraction cache.

##### Stored on the desktop

- Investigation configuration.
- Source inventory.
- Case database.
- Assessment results.
- Evidence.
- Verified original copies.
- Reports.

##### Available to GPU agents

- Approved investigation prompts.
- Bounded text excerpts.
- Prepared image derivatives.
- Selected metadata.

The GPU agents should have no direct filesystem access to either computer.

#### 15.4 Additional protections

- Encrypted transport.
- Protected credential storage.
- Short-lived investigation permissions.
- Immediate device revocation.
- Bounded message sizes.
- Strict payload validation.
- Parser isolation.
- Resource limits.
- Temporary-file cleanup.
- Sensitive log redaction.
- Version compatibility checks.
- Explicit expiration of disconnected sessions.

---

### 16. Live investigation dashboard

The existing Activity interface should expand to display the entire distributed investigation.

```
INVESTIGATION IN PROGRESS

Files discovered          428,503
Files prepared            186,392
Sources assessed          175,291
Candidates                    483
Coverage gaps                 137

Overall throughput        1,842 sources/min
Network transfer          42.8 MB/s
Estimated remaining       2h 17m

SOURCE DEVICES
─────────────────────────────────────────────────────
Desktop PC       Preparing files      48%    940/min
Laptop           Extracting PDFs      39%    702/min
External SSD     Discovering files    61%    200/min

INFERENCE
─────────────────────────────────────────────────────
Local RTX 2060   Busy                 312/min
Colab GPU 1      Busy                 521/min
Colab GPU 2      Busy                 508/min
Colab GPU 3      Busy                 501/min

COLLECTION
─────────────────────────────────────────────────────
Verified originals         442
Pending transfers           32
Unavailable originals        9
```

All values above are illustrative.

#### 16.1 Performance diagnostics

Deerstalker should identify the current limiting resource.

Examples:

- Laptop storage is limiting file preparation.
- Document extraction is limiting throughput.
- Network upload is saturated.
- GPU agents are waiting for prepared work.
- Model inference is limiting throughput.
- Desktop case storage is limiting result publication.

These diagnostics should derive from measured queue depths, service times and utilization.

---

### 17. Results and case library

#### 17.1 Device-aware evidence

Every result should display its source device prominently.

```
Employment Contract.pdf

Source device       Personal Laptop
Location            Documents\Work
Original size       1.8 MB
Content identity    SHA-256 verified
Analysis worker     Colab GPU 2
Review status       Pending
Original copy       Collected and verified
```

#### 17.2 New filters

- Source device.
- Volume.
- Authorized location.
- Local or remote origin.
- Online or offline source.
- Original collection status.
- Extraction status.
- Duplicate group.
- Newly discovered files.
- Modified files.
- Reused assessments.

#### 17.3 Device comparison

An investigation should eventually support questions such as:

- Which files exist only on my laptop?
- Which documents are duplicated on both computers?
- Which version of a document is newer?
- Which photographs have already been backed up?
- Which files changed since my previous investigation?
- Which files are missing from my desktop?

These capabilities can build on the device index and content identity system.

---

### 18. Integration into the existing codebase

#### 18.1 Proposed directory structure

```
deerstalker-implementation/
│
├── companion/
│   ├── main.py
│   ├── config.py
│   ├── identity.py
│   ├── pairing.py
│   ├── connection.py
│   ├── discovery.py
│   ├── permissions.py
│   ├── inventory.py
│   ├── observation.py
│   ├── extraction.py
│   ├── transfers.py
│   ├── index.py
│   ├── journal.py
│   ├── resources.py
│   ├── tray.py
│   └── ui/
│
├── devicekit/
│   ├── protocol.py
│   ├── transport.py
│   ├── capabilities.py
│   ├── messages.py
│   ├── validation.py
│   └── version.py
│
├── app/
│   ├── devices/
│   │   ├── manager.py
│   │   ├── registry.py
│   │   ├── sessions.py
│   │   ├── scheduler.py
│   │   ├── inventory.py
│   │   ├── transfers.py
│   │   └── recovery.py
│   │
│   ├── sources/
│   │   ├── base.py
│   │   ├── local.py
│   │   ├── portable.py
│   │   └── companion.py
│   │
│   └── pipeline/
│       └── distributed_pass.py
│
├── agentkit/
│   └── Existing GPU transport and services
│
├── frontend/
│   ├── devices.html
│   └── static/
│       ├── js/devices.js
│       └── css/devices.css
│
├── tests/
│   ├── test_companion_protocol.py
│   ├── test_companion_pairing.py
│   ├── test_companion_permissions.py
│   ├── test_companion_inventory.py
│   ├── test_companion_extraction.py
│   ├── test_companion_transfers.py
│   ├── test_companion_recovery.py
│   └── test_distributed_cases.py
│
└── tools/
    ├── build_companion.py
    └── check_companion_pipeline.py
```

#### 18.2 Existing modules requiring integration

| Existing module                   | Planned modification                                         |
| --------------------------------- | ------------------------------------------------------------ |
| `app/scanner.py`                  | Share discovery rules with the companion                     |
| `app/models.py`                   | Add device identity, source occurrence and remote provenance |
| `app/config.py`                   | Add companion configuration and resource limits              |
| `app/api.py`                      | Add authenticated desktop device-management routes           |
| `app/case_store.py`               | Store remote observations, checkpoints and transfer records  |
| `app/pipeline/orchestrator.py`    | Coordinate multiple source devices                           |
| `app/pipeline/analysis.py`        | Accept validated prepared remote evidence                    |
| `app/pipeline/agent_pass.py`      | Schedule remote-prepared sources alongside local sources     |
| `app/pipeline/coverage.py`        | Preserve consistent sampling and coverage                    |
| `app/agent_pool.py`               | Integrate preparation availability with inference demand     |
| `app/output.py`                   | Collect and verify originals from companion devices          |
| `app/evidence.py`                 | Preserve remote evidence provenance                          |
| `agentkit/wire.py`                | Evaluate reusable authenticated transport components         |
| `frontend/static/js/setup.js`     | Add device-aware location selection                          |
| `frontend/static/js/workspace.js` | Add distributed progress and diagnostics                     |

#### 18.3 Source abstraction

Introduce a common interface for different source types.

```
SourceProvider
    ├── LocalSourceProvider
    ├── PortableSourceProvider
    └── CompanionSourceProvider
```

Each provider should support equivalent operations.

| Operation     | Purpose                                        |
| ------------- | ---------------------------------------------- |
| Discover      | Enumerate authorized sources                   |
| Observe       | Establish source identity and content digest   |
| Prepare       | Generate evidence for a specific analysis pass |
| Read original | Retrieve authorized original bytes             |
| Verify        | Check source stability and identity            |
| Cancel        | Stop outstanding operations                    |
| Release       | Free temporary resources                       |
| Resume        | Reconcile interrupted work                     |

This would reduce the number of source-specific exceptions inside the investigation pipeline and simplify future integrations.

---

### 19. Database extensions

Use additive, versioned schema changes that preserve existing cases.

#### 19.1 Device registry

##### `paired_devices`

- Device ID.
- Display name.
- Platform.
- Public identity fingerprint.
- Trust state.
- Pairing timestamp.
- Last connection.
- Supported capabilities.
- Protocol version.

Private credentials should remain outside the case database.

#### 19.2 Storage registry

##### `device_locations`

- Device ID.
- Location ID.
- Volume identity.
- Display label.
- Authorized scope.
- Availability.
- Permission revision.

#### 19.3 Investigation sources

##### `case_device_sources`

- Case ID.
- Device ID.
- Location ID.
- Approved scope.
- Permission revision.
- Discovery state.
- Discovery checkpoint.
- Coverage counts.

#### 19.4 Remote observations

##### `source_observations`

- Case ID.
- Source occurrence ID.
- Device ID.
- Source version.
- Observed SHA-256.
- Observation timestamp.
- Extraction version.
- Prepared evidence fingerprint.
- Coverage information.

#### 19.5 Operation journal

##### `device_operations`

- Operation ID.
- Case ID.
- Source occurrence ID.
- Operation type.
- Generation.
- Input fingerprint.
- State.
- Retry count.
- Creation timestamp.
- Last acknowledgement.

#### 19.6 Original transfers

##### `device_transfers`

- Transfer ID.
- Case ID.
- Source occurrence ID.
- Expected digest.
- Expected size.
- Verified transferred bytes.
- Temporary storage reference.
- Transfer state.
- Final verified destination.

Existing attempts, winners, exports and publication records should remain authoritative for investigation results.

---

### 20. Proposed API and communication contract

#### 20.1 Desktop API

These endpoints would be available through the existing authenticated local desktop session.

| Endpoint                            | Purpose                             |
| ----------------------------------- | ----------------------------------- |
| `GET /api/devices`                  | List registered devices             |
| `GET /api/devices/discovered`       | List recently discovered companions |
| `POST /api/devices/pair`            | Begin pairing                       |
| `POST /api/devices/confirm`         | Confirm device identity             |
| `GET /api/devices/{id}`             | Device information                  |
| `GET /api/devices/{id}/locations`   | Authorized storage                  |
| `GET /api/devices/{id}/health`      | Current resource information        |
| `POST /api/devices/{id}/pause`      | Suspend device work                 |
| `POST /api/devices/{id}/resume`     | Resume device work                  |
| `POST /api/devices/{id}/disconnect` | End current connection              |
| `POST /api/devices/{id}/forget`     | Revoke pairing                      |
| `GET /api/devices/{id}/index`       | Index status                        |

#### 20.2 Companion protocol

The companion connection should expose only narrowly defined operations.

| Message          | Purpose                                  |
| ---------------- | ---------------------------------------- |
| `HELLO`          | Protocol negotiation                     |
| `PAIR`           | Initial authorization                    |
| `CAPABILITIES`   | Report supported functions               |
| `HEALTH`         | Report availability and resources        |
| `LOCATIONS`      | Advertise authorized storage             |
| `CASE_APPROVAL`  | Confirm investigation scope              |
| `DISCOVER`       | Begin enumeration                        |
| `SOURCE_BATCH`   | Return source records                    |
| `PREPARE`        | Request evidence preparation             |
| `EVIDENCE`       | Return prepared content                  |
| `FETCH_ORIGINAL` | Request a previously registered original |
| `TRANSFER_CHUNK` | Transfer bounded original bytes          |
| `ACK`            | Acknowledge durable receipt              |
| `STATUS`         | Query an existing operation              |
| `CANCEL`         | Cancel a specific operation              |
| `RELEASE`        | Release temporary resources              |
| `RESUME`         | Reconcile interrupted work               |
| `DISCONNECT`     | Close the session                        |

File operations should reference authorized source IDs and registered observations. The protocol should provide no arbitrary command execution or unrestricted filesystem interface.

---

### 21. Testing and qualification

#### 21.1 Functional test matrix

| Test                           | Required outcome                     |
| ------------------------------ | ------------------------------------ |
| Pair laptop                    | Successful mutual authorization      |
| Invalid invitation             | Rejected                             |
| Expired invitation             | Rejected                             |
| Revoked device                 | Access denied                        |
| Authorized folder              | Correctly enumerated                 |
| Unauthorized folder            | Never accessible                     |
| External drive replacement     | Requires appropriate authorization   |
| Local and remote investigation | Correct combined results             |
| Multiple companions            | Independent discovery and scheduling |
| Matching original transfer     | Verified digest                      |
| Changed source                 | Explicit coverage gap                |
| Duplicate content              | Correct occurrence attribution       |
| Corrupted transfer             | Rejected                             |
| Repeated acknowledgement       | No duplicate result                  |
| Connection interrupted         | Correct recovery                     |
| Laptop sleeps                  | Investigation remains recoverable    |
| Desktop restarts               | Durable state recovered              |
| Companion restarted            | Outstanding operations reconciled    |
| Storage exhausted              | Controlled failure                   |
| Investigation cancelled        | No additional accepted results       |
| Colab agents unavailable       | Correct provider failure handling    |
| Local-only destination         | No remote inference traffic          |

#### 21.2 Synthetic investigation corpus

Create a dedicated benchmark corpus containing:

| Category                        | Proposed quantity |
| ------------------------------- | ----------------- |
| Text documents                  | 3,000             |
| Images                          | 2,500             |
| PDF documents                   | 1,000             |
| Office documents                | 1,000             |
| Audio files                     | 500               |
| Videos                          | 200               |
| Archive members                 | 800               |
| Duplicate occurrences           | 500               |
| Unsupported and malformed files | 500               |
| **Total**                       | **10,000**        |

Each corpus should have known expected outcomes, source hashes and deliberately introduced edge cases.

#### 21.3 Performance comparisons

Test the same corpus through:

1. Direct local scanning.
2. Windows SMB scanning.
3. Companion scanning with local inference.
4. Companion scanning with one GPU agent.
5. Companion scanning with three GPU agents.
6. Companion scanning with five GPU agents.
7. Companion scanning with hybrid inference.
8. Incremental companion rescanning.

Measure:

- Time to first assessment.
- Total discovery duration.
- Time to publication.
- Files prepared per minute.
- Sources assessed per minute.
- Individual assessments per minute.
- Network bytes transferred.
- CPU utilization.
- GPU utilization.
- Peak memory.
- Temporary storage.
- Queue waiting times.
- Recovery duration.
- Accuracy and coverage.
- Verified original collection.

Run repeated comparisons in alternating order and separate initial setup from warm execution.

#### 21.4 Proposed performance targets

These are engineering objectives requiring measurement.

| Metric                                     | Target                                       |
| ------------------------------------------ | -------------------------------------------- |
| Initial LAN pairing                        | Under 30 seconds excluding user interaction  |
| Device reconnection                        | Under 10 seconds on a healthy LAN            |
| First prepared source                      | Under 5 seconds for ordinary supported files |
| Network reduction on image-heavy workloads | At least 80%                                 |
| Repeated unchanged investigation           | At least 5× faster where reuse is valid      |
| Mixed workload improvement vs. SMB         | At least 1.5× when network-bound             |
| Duplicate accepted operations              | Zero                                         |
| Incorrect original attribution             | Zero                                         |
| Unauthorized source access                 | Zero                                         |
| Original copy verification                 | 100% of successfully collected originals     |
| Existing local performance regression      | Under 10%                                    |

The performance targets should never be met by reducing investigation coverage or weakening evidence validation.

---

### 22. Implementation roadmap

#### Phase 0 — Baseline and compatibility

**Priority:** P0

- Freeze the current implementation baseline.
- Revalidate existing local and Colab agent tests.
- Establish an SMB comparison benchmark.
- Document source and evidence contracts.
- Identify reusable transport components.
- Define database migration and rollback procedures.
- Review existing release and trusted-worker qualification requirements.

**Exit criterion:** Reproducible baseline with existing investigation behavior documented and protected.

---

#### Phase 1 — Companion foundation

**Priority:** P0

- Create companion application structure.
- Implement device identity.
- Implement protected configuration.
- Implement local authorization management.
- Build initial companion window.
- Add system tray integration.
- Add device capability reporting.

**Exit criterion:** Companion launches independently and accurately identifies approved storage.

---

#### Phase 2 — Pairing and communication

**Priority:** P0

- Implement manual one-time pairing.
- Implement encrypted transport.
- Implement trusted-device persistence.
- Implement session management.
- Implement health monitoring.
- Implement reconnection.
- Implement revocation.
- Add optional local discovery.

**Exit criterion:** Two authorized computers establish and recover a trusted connection without exposing the desktop case API.

---

#### Phase 3 — Remote storage discovery

**Priority:** P0

- Introduce the common source provider interface.
- Implement companion storage enumeration.
- Implement volume and location identities.
- Implement batched discovery.
- Register remote sources in the desktop case database.
- Track unavailable and excluded sources.
- Integrate remote locations into investigation setup.

**Exit criterion:** The desktop can enumerate authorized laptop storage and display accurate discovery coverage.

---

#### Phase 4 — Distributed extraction

**Priority:** P0

- Reuse existing file extractors.
- Implement consistent device-side snapshots.
- Implement source hashing.
- Support text and common image formats first.
- Add PDF and Office documents.
- Add media and archive support.
- Transfer prepared evidence.
- Validate extraction and coverage metadata on the desktop.

**Exit criterion:** Equivalent local and companion test inputs produce compatible evidence and source identities.

---

#### Phase 5 — Investigation integration

**Priority:** P0

- Integrate companion sources into the orchestrator.
- Support local Ollama inference.
- Support existing Colab Agents inference.
- Support hybrid inference.
- Implement fast and detailed pass coordination.
- Preserve evidence validation.
- Add distributed cancellation.
- Ensure investigation isolation.

**Exit criterion:** A complete laptop investigation can run from desktop setup through verified AI assessment.

---

#### Phase 6 — Evidence collection and reporting

**Priority:** P0

- Implement original retrieval.
- Implement chunked transfer.
- Verify original digests.
- Support collection budgets.
- Add remote provenance to results.
- Add device-specific coverage reports.
- Integrate existing report publication recovery.

**Exit criterion:** A completed case contains accurate remote source records, checked evidence and verified candidate copies.

---

#### Phase 7 — Reliability and recovery

**Priority:** P0

- Implement durable operation journals.
- Implement automatic reconnection.
- Implement resumable transfers.
- Handle device sleep.
- Handle application restarts.
- Handle changed and deleted sources.
- Handle incomplete investigations.
- Test cancellation during every processing stage.

**Exit criterion:** Controlled interruption testing produces no duplicate accepted outcomes, incorrect evidence attribution or silent coverage loss.

---

#### Phase 8 — Performance optimization

**Priority:** P1

- Implement adaptive scheduling.
- Tune concurrency.
- Add transfer prioritization.
- Add bounded preparation queues.
- Optimize binary frames.
- Introduce selective compression.
- Optimize multi-device fairness.
- Add performance diagnostics.

**Exit criterion:** Demonstrable improvements against SMB on relevant workloads, with equivalent assessment quality and coverage.

---

#### Phase 9 — Incremental indexing and duplicate reuse

**Priority:** P1

- Implement persistent local metadata index.
- Implement content fingerprint reconciliation.
- Implement extraction cache.
- Implement duplicate detection.
- Implement compatible assessment reuse.
- Add incremental investigation modes.
- Add changed-file reporting.

**Exit criterion:** Repeat investigations avoid redundant work while correctly identifying modified, missing and newly created files.

---

#### Phase 10 — User experience and packaging

**Priority:** P1

- Complete the Devices dashboard.
- Complete the companion interface.
- Add device management.
- Add resource profiles.
- Add connection troubleshooting.
- Integrate distributed progress into Activity.
- Build the portable Windows companion.
- Review dependencies, distribution rights and signing.
- Write setup and recovery documentation.

**Exit criterion:** A user can connect a second computer and perform an investigation without developer tools.

---

#### Phase 11 — Real hardware qualification

**Priority:** P0 before release

- Test on a physical desktop and laptop.
- Test Ethernet.
- Test Wi-Fi.
- Test multiple storage volumes.
- Test removable drives.
- Test realistic large-file workloads.
- Test physical sleep and reconnection.
- Test simultaneous local and remote investigations.
- Test qualified GPU agent integration.
- Execute the performance comparison matrix.
- Complete the independent release review.

**Exit criterion:** Verified end-to-end operation on separate physical computers, with documented limitations and reproducible performance results.

---

### 23. Parallel development strategy

Use these streams as a checklist of responsibilities within the module sequence. One implementer can work through all of them.

| Stream                 | Responsibility                                                      |
| ---------------------- | ------------------------------------------------------------------- |
| A — Transport          | Pairing, connections, protocol and authentication                   |
| B — Companion          | Windows application, permissions, tray and resource management      |
| C — Extraction         | Shared extractors, observations and remote evidence                 |
| D — Desktop            | Source providers, orchestration and scheduling                      |
| E — Storage            | Database extensions, journaling and verified transfers              |
| F — Frontend           | Devices dashboard, investigation setup and Activity                 |
| G — Validation         | Synthetic fixtures, reliability tests and benchmarking              |
| H — Integration review | Cross-component contracts, regression analysis and release evidence |

The protocol, source identity model and database contracts should be agreed upon before parallel implementation begins.

```
                Architecture and contracts
                            │
          ┌─────────────────┼────────────────┐
          ▼                 ▼                ▼
      Transport         Companion         Desktop
          │                 │                │
          ├─────────── Extraction ───────────┤
          │                 │                │
          └─────────── Case storage ─────────┘
                            │
                    Full integration
                            │
                Reliability and recovery
                            │
                 Performance optimization
                            │
                   Hardware qualification
```

Testing should progress alongside each stream.

---

### 24. Future expansion

Once the Windows companion is stable, the same source-provider architecture could support additional capabilities.

#### v1.1 — Intelligent indexing

- Background indexing during idle periods.
- Filesystem change tracking.
- Search across previously indexed devices.
- Device comparison.
- Backup verification.
- Duplicate storage analysis.

#### v1.2 — Distributed compute

- Laptop GPU contribution.
- Secondary desktop GPU contribution.
- CPU-based preprocessing workers.
- Hardware-aware model selection.
- Shared compute capacity across trusted devices.

#### v1.3 — Additional platforms

- Linux companion.
- macOS companion.
- NAS integration.
- Android companion using explicitly granted storage access.
- Additional removable storage providers.

#### v2.0 — Unified personal investigation workspace

A single searchable workspace spanning authorized personal devices.

Possible capabilities include:

- Cross-device natural-language search.
- Historical file discovery.
- File version comparison.
- Semantic duplicate detection.
- Personal document indexing.
- Timeline reconstruction from available file metadata.
- Cross-device evidence correlation.
- Incremental scheduled investigations.

---

### 25. Definition of completion

Deerstalker Companion v1.0 is complete when the following workflow succeeds reliably:

1. Launch the companion on your laptop.
2. Pair it with your desktop.
3. Authorize the desired laptop storage.
4. Open Deerstalker on the desktop.
5. Select the laptop alongside any desired local drives.
6. Enter an investigation lead.
7. Select desktop, Colab or hybrid inference.
8. Start the investigation.
9. Observe discovery, extraction, transfer and inference progressing simultaneously.
10. Temporarily disconnect the laptop.
11. Reconnect it and continue the investigation.
12. Collect matching originals with verified hashes.
13. Review combined results from all participating devices.
14. Generate the final investigation report.
15. Repeat the investigation and reuse compatible previous work.

**The final objective is a centralized Deerstalker installation that can investigate your entire authorized personal computing environment, using the storage, CPU and GPU capacity available across your devices while keeping control, evidence and results on your primary PC.**
