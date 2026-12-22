# Deerstalker

A local file-investigation workspace: scan folders you choose, extract file content, ask a vision/language model about investigation leads, and collect matching evidence.

**Remediation branch release status, December 5, 2026.** The independent audit withheld controlled Windows release approval. Both qualified Python profiles passed their test suites. Coverage, interrupted publication, outage handling and model attribution remain open. [Read the audit](docs/audits/2026-12-05/AUDIT.md).

**Status:** Working application with further improvements planned. The original author confirms that local investigation works well, but local LLM inference can be slow on average hardware. Live scans and model calls were not repeated for the October 2026 publication checks.

## What is here

- `app/`: discovery, extraction, model clients, orchestration and API.
- `frontend/`: investigation interface.
- `tests/` and `test_assets/`: retained source checks and fixture guidance.
- `DEERSTALKER_PLAN*.md`: earlier design and cloud-worker expansion plans.

## Getting started

Run from the application checkout. Relative .env, data and phone staging paths resolve there. Prepare a qualified Windows x64 interpreter and hashed dependency set using the [Windows runtime guide](WINDOWS_RUNTIME.md).

```powershell
Set-Location -LiteralPath 'D:\AI\Deepstalker\deerstalker-implementation'
py -3.11 tools\prepare_windows_runtime.py .runtime
.runtime\venv\Scripts\python.exe main.py
```

Install Ollama and configure a compatible model as described in [the original setup guide](README.original.md). Local-only use needs no cloud credentials. For an optional commercial destination, supply comma-separated `GOOGLE_API_KEYS` or `OLLAMA_API_KEYS` and select that recipient during setup. Keep values in the untracked `.env` file or process environment.

## Experimental GPU agents

The [GPU agent](DEERSTALKER_AGENT_COLAB.ipynb) and [CPU router](DEERSTALKER_ROUTER_COLAB.ipynb) notebooks work with the desktop's **Agents** panel. Follow [Connect GPU agents](docs/colab-agents.md) to pair, review the recipients, try a synthetic investigation and disconnect. The default destination stays local. Each notebook needs its own reachable ngrok address.

The desktop schedules assessments directly across approved workers. Hybrid mode also uses a matching model on this computer. The hosted deployment and trusted worker pilot still need qualification.

## Companion roadmap

The [Windows Companion implementation guide](docs/Deerstalker-Companion-Implementation-Guide.md) describes how a paired laptop could prepare files for investigations controlled from this desktop. Start with M00 and follow the 14 modules through packaging and hardware checks. Companion is still in planning.

## Development roadmap — 2026-11-29

The [Colab GPU agent plan](docs/colab-agent-plan.md) records the design, tradeoffs and qualification targets.

Original development objectives

- **UI overhaul:** redesign the investigation interface for a clearer, more polished workflow, including parallel-job progress and evidence review.
- **Self-managed distributed inference:** adapt the router/worker architecture developed in [Phone Studio](https://github.com/KristofPROgamer/phone-studio) and [Colab Swarm](https://github.com/KristofPROgamer/colab-swarm) for Deerstalker's file-analysis workloads. Run compatible open-weight vision/language models on user-controlled GPU workers (including Colab where permitted), avoiding dependence on commercial model-inference APIs or per-request API charges.
- Reuse the existing provider interface and shared job queue from the v1.5 multi-provider pool. Add a dedicated remote-worker backend, capability registration, authenticated transport, bounded scheduling, health checks, retries, cancellation and result provenance. Benchmark a single remote worker against local Ollama before scaling to multiple independent workers.
- Keep discovery, extraction, case storage, deduplication and reports local. Send only the minimum relevant text/image payload to authorized workers, disable unnecessary persistence, and retain a strictly local-only mode for confidential investigations. Cloud notebook execution is not equivalent to local privacy: assess provider access, retention, terms of service and the suitability of each case before sending evidence remotely. Self-hosted or trusted LAN GPU workers should also be supported.
- Compare end-to-end files/minute, latency, analysis quality, failure recovery and data exposure against local Ollama and existing API backends. Preserve the working application and optional existing providers until the new backend is validated.

Throughput depends on model speed, extraction, upload bandwidth and the available runtimes. Check coverage and evidence alongside timing before using a new configuration.

## Current boundaries

Real investigation cases, copied matches, cached documents, logs and credentials were excluded. Start with a disposable test folder. Historical plans still describe the earlier key-file setup; the publication copy uses environment variables.

## Preservation and checks

This repository preserves a development snapshot, including incomplete work. See [PUBLICATION.md](PUBLICATION.md) for what was retained or excluded and [VALIDATION.md](VALIDATION.md) for the checks actually run. Original copyright and license notices take precedence over the repository’s display name.

See [desktop access, scope and inference destinations](docs/desktop.md) for the API and session contract.
