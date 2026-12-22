# Deerstalker | Colab GPU agents

**Implementation plan · 13 December 2026 · Proposed**

Based on `remediation/local-gate` at `4b394a1bfbab3ed3038c2d17664712c6d5a0e6a5`. This is a design for the distributed inference item in the [roadmap](../README.md). The application and release status are unchanged.

## What you would run

Start **one lightweight Colab router and one copy of the same agent notebook per GPU**. Give the worker codes to the router. Paste one router code into Deerstalker. From then on, start investigations on Windows as usual. Each available GPU takes a different piece of the investigation. The desktop can contribute its own GPU when explicitly selected.

Keep Phone Studio's pairing flow. Change how the work travels. **The router allocates slots. Windows sends the evidence straight to the assigned GPU through its ngrok tunnel.** This avoids forwarding large images through a central notebook. The router needs no model or GPU.

```text
 Coordination    Windows  ◄── ngrok ──► CPU router ◄── ngrok ──► each agent

 Inference       Windows  ◄── ngrok ──► GPU A · agent + private Ollama
                          ◄── ngrok ──► GPU B · agent + private Ollama
                          ◄── ngrok ──► GPU C · agent + private Ollama
                          ◄─ loopback ► optional local RTX 2060 SUPER
```

Three agents illustrate the target. Start with one. Every connection from Windows is outbound. The desktop API, file picker, case database and Ollama ports stay private. The only public services are the narrowly scoped router and agent interfaces.

**Speed target.** Aim to double the number of sources assessed per minute on a mixed scan with the models already loaded, while preserving the same evidence and coverage. Measure setup time separately. The [comparison below](#how-to-decide-whether-it-worked) defines when to add another GPU.

### The setup experience

1. **Run `DEERSTALKER_AGENT_COLAB.ipynb` on a GPU.** Set a friendly ID such as `gpu-a`. Check the actual GPU, free VRAM, RAM and disk. Verify the pinned agent bundle, start a private, cloud-disabled Ollama process and load the chosen weights once. Warm the exact context used for scans. Run one known text case and one tiny image through the real adapter. Check their expected answers and evidence pointers. Only then open the agent's ngrok tunnel and reveal its private setup code. Repeat for more GPUs as available.
2. **Run `DEERSTALKER_ROUTER_COLAB.ipynb` on a CPU runtime.** Paste the worker codes, one per line, into a private input. Validate the codes, contact the agents in parallel and show which are ready, warming, busy, incompatible or offline. A slow agent cannot delay healthy ones. Open the router tunnel and reveal one router code.
3. **In Deerstalker, choose Agents → Connect router.** Paste the code once. Review the router identity and each GPU's runtime, model, observed digest, modalities, available slots and measured speed. Run a synthetic round trip through the actual tunnels. A responding health endpoint alone cannot turn the indicator green.
4. **Choose the recipient for this investigation.** Keep `This computer` as the default. Offer `Colab agents` and an explicit `Colab agents + this computer` option after pairing. Preview participating machines, data categories, estimated upload and whether local execution is allowed. Freeze this selection per case. Show individual GPU activity, assessed sources/minute, queued tasks, upload volume, retries and coverage gaps in Activity.
5. **Replace just one disconnected agent.** Keep the same friendly name, issue a fresh runtime identity and replace its code on the router. Healthy workers continue. Recheck the new runtime. Approval creates a new immutable policy revision for unassigned or safely reissued work. Keep prior attempts tied to the old revision. Closing the session revokes grants and clears temporary payloads.

Use notebook secrets for ngrok credentials. Pairing codes contain a role, version, final HTTPS origin, identity fingerprint and short-lived single-use invitation. Keep them out of notebook output saved for sharing, logs and case reports. Never distribute ngrok account credentials to the desktop.

## Why this should be fast

The largest opportunity is running **independent model calls at the same time**. For 100 files and three leads, the fast pass can produce 300 separate assessments before detailed review. Sending each request to every GPU would multiply cost. Sending different tasks to each GPU increases the number of files that can finish per minute.

| Design choice | How it works here |
|---|---|
| Keep each model warm | Start with the configured `gemma3:4b` for both passes. Match the actual local digest, runtime, context and generation settings. Start at one generation per GPU. Test two only if memory, throughput and tail latency support it. Record CPU spill and model reloads. Never substitute weights silently. |
| Keep work ready | The desktop scans, snapshots, hashes and extracts locally. Prepare each source once per pass and share sampled evidence across its leads. Start with two ready tasks per slot and 32 MiB total queued payloads, subject to existing stricter budgets. Limit raw extraction memory, parser processes and scratch separately. |
| Avoid a round trip per decision | The router sends short-lived, worker-bound slot grants ahead of demand over one persistent connection. Windows keeps a secure WebSocket open to each granted agent. Replenish grants asynchronously. Keep one task executing and at most one prefetched per slot. Never allocate a slot twice across cases. |
| Transfer evidence once | Send text excerpts and the exact approved derivative bytes in binary frames. Recreate base64 only at the Ollama boundary. Use case-scoped, bounded in-memory reuse for identical derivatives on the same worker. Reuse an upload across several leads when beneficial. Keep independent judgments and source identities. |
| Avoid slow-worker stalls | Assign the next eligible task as soon as a slot frees up. Use observed performance for each worker, modality and pass. Favor an agent that already has the image when this saves time. An idle GPU can take unassigned work immediately. No fixed thirds, voting or whole-pool synchronization. |
| Use the PC where it helps | In hybrid mode, include the local GPU in the same comparison with zero upload time. A large image may finish faster locally while three remote GPUs process short text. Reserve CPU and memory for parsing, evidence checks and the desktop. |

### Scheduling rule

Filter first by approved destination, runtime identity, health, exact model, modality, remaining context and capacity. Then choose the **earliest predicted finish** among eligible slots.

```text
predicted time = outstanding work on that slot
               + uncached bytes / measured available upload rate
               + measured round-trip delay
               + model load if cold
               + estimated input processing and output generation
```

Use the smoke calls to initialize estimates. Update each service estimate with 25% of the newest observation and 75% of the previous estimate. Separate queue time from generation time. Account for the shared PC uplink across all sockets. Rotate between cases and age waiting tasks so long documents and detailed work make progress. When the remaining queue is small, stop assigning to a slow agent if a faster slot will finish sooner.

**Example of the bandwidth limit.** With an illustrative 20 Mbit/s usable uplink, sending 1 MiB per assessment caps uploads at about 143 assessments/minute. At 3 MiB it falls to about 48, before retries and protocol overhead. Adding GPUs cannot fix an exhausted uplink. Measure actual wire bytes, send each derivative once when possible and use local vision in hybrid mode when transfer dominates. Never reduce resolution, skip leads or shorten coverage silently to improve the numbers.

**A critical change for this checkout.** Deerstalker currently uses `ollama_max_concurrency` for both file threads and provider admission. The configured value of two would leave a third GPU idle. Derive remote concurrency from the sum of unique, healthy slot grants across the pool. Share those slots across investigations. Hybrid local calls must acquire the same loopback capacity as local-only jobs. Test three busy remote GPUs alongside two cases sharing a local cap of one.

## Where this fits in Deerstalker

| Existing code | Planned change |
|---|---|
| [Destinations](../app/destinations.py), [API](../app/api.py), [setup](../frontend/static/js/setup.js) | Add an explicit paired destination and a versioned policy for router identity, approved worker keys, models, modalities and optional local participation. Store credentials separately. Keep loopback-only origin validation intact. Opening a local case never contacts a router. |
| [Provider factory](../app/pipeline/worker_pool.py), [analysis](../app/pipeline/analysis.py), [adapter replies](../app/provider_reply.py) | Add a dedicated agent client. The existing pool retries commercial keys within one recipient. Leave it intact. Give the new adapter source-scoped task context, cancellation and deadlines alongside the current text/vision operations. Preserve requested, reported and observed model fields and distinguish worker reports from independent observations. |
| [Orchestration](../app/pipeline/orchestrator.py), [fast](../app/pipeline/fast_pass.py) and [detailed](../app/pipeline/detailed_pass.py) passes | Initially keep pass order to isolate network effects. Then decouple file preparation from the current shared file/model limit. Stream registered ordinary sources into fast analysis during discovery. After a source's fast attempts settle, enqueue qualifying detailed leads without waiting for unrelated files. Keep a barrier for any global top-K selection. |
| [Coverage](../app/pipeline/coverage.py), [prompts](../app/prompts.py), [verdicts](../app/pipeline/verdicts.py) | Build remote prompts from a strict metadata allowlist before rendering. Keep the 12,000-byte prompt and 4 MiB encoded-image limits plus a context and output allowance. Check the returned quote, image or field against the exact material sent. Preserve omissions, partial negatives and candidate review. |
| [Store](../app/case_store.py), [evidence](../app/evidence.py), [export](../app/output.py), [Activity](../frontend/static/js/workspace.js) | Journal dispatch locally and accept each task once in the same transaction as the result, attempt, counters and revision. Keep copy verification and publication on Windows. Show discovery and analysis as overlapping work with provisional totals until discovery finishes. |

Keep the current detailed rule for each lead, including the custom query. Promote a score of at least 0.5, a review flag, or partial input in deeper mode. Use the same rule during restart. Re-extract detailed material under its existing limits and verify the source digest again. A failed detailed call must leave valid preliminary evidence visible.

Keep archive contexts alive through verified copying. For [phone storage](../app/portable_devices.py), finish analysis and preserve matching bytes **before advancing the staging generator**, which can delete the previous batch. Start with regular files, then archives and simulated phone batches. Physical phone qualification remains separate.

## What crosses the network

The router sees the paired peers, their capabilities, free slots, lease identifiers, health and aggregate timings. Both the router and desktop use the same agent endpoint for their respective roles. Each agent accepts only a small versioned set of operations. It cannot browse a PC, choose a file, run an arbitrary command or forward arbitrary Ollama requests.

| Exchange | Contents |
|---|---|
| Pair and register | Protocol version, stable agent ID, fresh runtime ID, identity key, model tag and observed digest, modality, limits, GPU, slot count and smoke outcome. Bind the approved key to the endpoint. Refuse redirects, duplicates, unknown roles and unapproved replacements. |
| Grant and submit | A router grant reserves capacity for one desktop and runtime. Windows binds it to an opaque task ID, attempt number, generation and deadline. Send just the lead, pass, required prior context, approved excerpt or derivative and allowed metadata. Exclude system-added filenames, paths, source IDs, whole-file hashes, originals, case records and reports. Warn that the excerpts, images and custom lead can themselves reveal private details. |
| Accept, result and acknowledge | The worker confirms acceptance, returns a bounded structured verdict or typed failure with separate runtime/model attribution and timings, then retains that response in memory until acknowledgement or expiry. Windows checks identity, generation, payload fingerprint and evidence, commits, then acknowledges. |
| Status, cancel and drain | Query a known task, revoke work or stop new assignments. Use heartbeats on the existing channel during an active run. Stop dispatch when authorization expires. End the notebook session explicitly when finished. |

Use maintained authenticated encryption between paired peers for sensitive messages, including invitations redeemed over the network. Bind channels to the identities exchanged at pairing. Ordinary ngrok HTTPS [terminates at ngrok](https://ngrok.com/docs/gateway/endpoints/http), so protect payloads inside that connection. Keep model inputs out of Drive, request inspection, notebook prints and persistent router storage. The selected GPU runtime necessarily sees plaintext. The user must be able to keep confidential cases entirely local.

**Deployment check.** A standalone router plus three workers needs **four independently addressable endpoints**. [ngrok's documented free limits](https://ngrok.com/docs/pricing-limits/free-plan-limits) list one development domain and at most three online endpoints per account. Check distinct routing and bandwidth before counting a worker.

- With three distinct URLs, the router can share GPU A's runtime and tunnel on separate role-restricted routes. This preserves direct transfer and saves one session, but losing A also interrupts new grants.
- With one URL, benchmark one router tunnel with outbound agent connections and encrypted forwarding. This adds router traffic.

The design assumes eligible compute. [Colab's runtime rules](https://research.google.com/colaboratory/faq.html) exclude distributed workers on managed free runtimes without a positive compute-unit balance. Runtime availability alone does not establish eligibility.

### Recover without losing or double-counting work

Windows owns the durable queue. One logical task identifies the case, occurrence, lead (including custom), pass and input revision. A separate fingerprint binds the actual model input, settings, prompt version, previous result and recipient policy. A repeated ID with different content is a conflict. Enforce uniqueness and the current generation inside the transaction that updates evidence and counters. Multiple transport attempts can yield **one accepted outcome**.

| Event | Required behavior |
|---|---|
| A worker is slow or busy | Keep other GPUs busy. Wait to a deadline before declaring a capacity failure. Never treat a full queue as a verdict. |
| The request or reply disappears | Query the same authenticated runtime and task ID. Retrieve accepted output without running the model again. After confirmed rejection or a fenced, expired lease, allow one replacement attempt on an approved slot. Reject old replies. Ambiguity at the deadline becomes a visible gap. |
| The router restarts | Stop new grants. Finish still-authorized work within its lease. Reconnect, reconcile outstanding reservations against Windows and agents, then reissue capacity. A changed identity needs approval. |
| The pool goes offline | Isolate a lost worker. Trigger the existing case-wide outage state only when the approved pool is exhausted. Bound retries across all layers. Mark undispatched work unavailable. Fail a total outage, preserve earlier results after a partial outage and never switch to a different recipient silently. |
| Cancel, crash or restart | Persist cancellation, stop admission, revoke grants, drain or fence late writers, settle once. On restart preserve committed results, recover prepared reports and use the existing linked restart flow with rechecked policy and verified copies. |

## Build order and decision points

| Step | Deliverable | Evidence required to continue |
|---|---|---|
| 1 · Freeze the comparison | Capture the current Windows baseline and a synthetic task trace. Define shared message types, canonical task identity and golden text/image requests. | Repeatable local decisions, coverage, copies, timing and memory. Reconcile all 14 P0 findings and residual P1 owners, installation, rollback, model scope and local privacy for WP-11. |
| 2 · Prove the connection | Build a transport-independent desktop adapter, a minimal CPU router and a single GPU agent from shared, versioned Python sources. Run disconnected contract tests with simulated loss first. | After WP-11 sign-off, pass the roadmap's trusted single-worker LAN trial on approved synthetic inputs. Exercise identity, loss, replays, cancellation, licensing and dependency locks before hosted testing. |
| 3 · Deliver the notebook pair | Generate the two cleared notebooks from the tested sources. Bring up one router, one T4 and the Windows pairing screen. Run text, image, multi-lead and detailed cases through ngrok. | Compare direct agent transfer with router forwarding under identical settings. Record cold setup, warm throughput, bytes and recovery. Test the T4 alone and alongside the RTX. Only expand after a single remote worker adds measurable value. |
| 4 · Fill the GPUs | Add the bounded preparation queue and per-source promotion. Then test two and three GPU runtimes, then hybrid mode. Enable each change separately. | Prove two agents actually overlap generation on distinct tasks. Drop one mid-scan, replace it, and verify complete accounting without duplicate commitments. Measure whether each extra agent helps. |
| 5 · Qualify and ship opt-in | Finish Activity, recipient review, revocation, startup recovery and diagnostics. Package notebook checksums, setup instructions and reproducible receipts. | Repeat desktop, store, staging, publication and provider regressions on both Windows profiles. Keep the optional backend disabled where qualification or economics fail. |

**First useful demonstration.** Pair once, run a synthetic folder, watch different files finish on different GPU cards, disconnect one worker and reopen the same case with every source accounted for. The first implementation milestone is the smaller one-agent vertical slice through both model passes and verified local export.

### How to decide whether it worked

The current PC has a Ryzen 7 5700G, about 16 GiB system memory and an 8 GiB RTX 2060 SUPER. The checkout requests two concurrent calls. The archived real-model trial explicitly used **one**. Benchmark the current configuration as well as a one-slot control. [Ollama's concurrency guide](https://docs.ollama.com/faq) explains the memory cost of additional slots.

| Historical evidence from 6 December | What it tells us |
|---|---|
| Six synthetic files, ten Gemma calls, 28.938 s then 17.796 s | The second run processed about 20.2 files/min. Its ten serial generation durations totalled 13.005 s. Inference is worth accelerating. These two observations cannot predict T4 throughput. |
| 384 tiny text files, zero-delay detector, 12.6485 s median, 2.295 s to first commit | Discovery, storage and publication have a measurable cost even with instant replies. Repeat this separately from GPU measurements. |
| Eight difficult language examples, four true candidates and three false candidates | Compare quality alongside speed and retain human review. A faster wrong answer cannot pass. |

**Why overlapping preparation matters.** In that second six-file run, 4.791 s fell outside the recorded generation calls. If this stayed fixed and three equally fast devices divided the other 13.005 s perfectly, the run would take about 9.13 s (1.95×), before any network overhead. This illustrative calculation assumes divisible work and unchanged per-device speed. It explains why we should overlap preparation, minimize transfers and measure the entire case. T4 performance remains unmeasured.

1. **Freeze the workload.** Use disposable stores and synthetic data. Alternate baseline and candidate for five repeats on the same host. Run the existing 12/96/384-file deterministic matrix, the 31-source mixed corpus, 15-source extension, six-file vision set and eight-example language set. Add a fixed 96-source mixed run with 48 texts, 24 images, 12 documents and 12 archive members. Test one and three leads, both coverage modes and two concurrent cases. Track cold provisioning separately from warm scans.
2. **Compare like with like.** Keep an unchanged local baseline. Also run the exact metadata-filtered prompts locally, then on one, two and three workers and in hybrid mode. Hold input bytes, model digest, context, output limits, leads and coverage constant. Compare cold total time including setup, warm scan-to-publication time, first durable assessment, unique assessed sources/minute, targets/minute, p50/p95 wait and service latency, model load, input/output tokens, GPU use, memory, tunnel bytes, failed attempts, recovery time and cost. Use [Ollama generation counters](https://docs.ollama.com/api/generate) alongside desktop wall time.
3. **Choose by measured benefit.** Proposed targets are **2× warm end-to-end throughput** for the pool on the mixed run versus the fastest qualified local baseline and **at least 15% incremental gain** to retain another GPU. Require a consistent gain in at least four of five paired runs. These are engineering targets. Keep the existing small-case 10% regression limit. Estimate the break-even source count as extra setup seconds divided by warm seconds saved per source for that workload. If savings are zero or negative, or the case is too small, recommend local execution before the case starts.
4. **Protect correctness.** Require exact deterministic source/lead coverage, preferred results, normalized reports and copy hashes. For live runs report precision, recall, false candidates, gaps and abstentions by modality. Investigate every change and withhold promotion on quality regression. Require zero unauthorized payloads, duplicate accepted tasks or post-terminal writes. Inject lost acknowledgements, stale replies, mismatched model, revoked runtime, slow parser, blocked publication and repeated cancel. Check the actual DB, UI, reports and retained bytes after restart.

Save fresh receipts under `audit-work/colab-agents/<run-id>/` from the workspace root with commit, interpreter, model and fixture digests, hardware, notebook hashes, commands and raw measurements. Use the qualified checkout interpreter. Keep application launches in the checkout. Roll back by disabling new remote admissions, draining or revoking work and returning new cases to local mode. Preserve historical attempts. Test any schema restoration on a backup copy with the matching earlier application.

## Design references

- **Phone Studio `03b7d6c`** — `research-phone/PHONE_STUDIO_COLAB.ipynb` checks instance identity and warm-up before pairing. `PHONE_STUDIO_ROUTER_COLAB.ipynb` imports worker codes, verifies embedded sources and exercises the real adapter. See `tools/connection_pairing.py`, `router/workers.py`, `router/journal.py` and `router/service.py` for probes, request fingerprints and recovery of accepted work. Deerstalker keeps the durable journal on Windows.
- **Swarm `288dfb1`** — `research-swarm/swarm_uncensored_4_colab_phase9_rc3.ipynb`, cells titled 3, 4, 7 and 7b. Reuse loopback model serving, exact-context warm-up, health and rate-based assignment. Replace the build workflow's wave waits with continuous dispatch.
- **Project gates** — [Project state](../PROJECT_STATE.md), [finding matrix](audits/2026-12-05/REQUIREMENTS.md), [external gates](audits/2026-12-05/COMPLETION.md) and [desktop contracts](desktop.md). WP-12 covers RUN-02–09, SEC-01–04 and ACC-08. The repair evidence and subsequent desktop redesign do not establish independent release sign-off.
- **Archived measurements** — `E:\Deerstalker-audit-2026-12-06.zip`, entries `audit/12_REMEDIATION_PLAN.md`, `audit/13_REVISED_ROADMAP.md` and `audit-work/post-audit-fixes/{RESULTS.md,performance.json,quality-final/live.py,quality-final/live.json}`. Restore only necessary paths to disposable storage for replay. The numbers above predate the current UI commit.
