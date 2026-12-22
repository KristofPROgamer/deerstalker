# Connect GPU agents to Deerstalker

This experimental path runs independent assessments on multiple GPU runtimes. Your Windows desktop chooses which task to send to each available agent, verifies returned evidence, and writes the case and report. The CPU router pairs the machines and renews access. Model inputs go directly from the desktop to the selected GPU over its encrypted tunnel.

Start with synthetic data. Hosted use still requires the project's local release review and trusted worker pilot. A local test cannot establish T4 throughput, tunnel reliability or permission to process private files remotely.

## What you need

- Start [starter.bat](../starter.bat) from the application checkout. This checkout's private Windows runtime has the paired transport packages. For a fresh install follow the [Windows runtime guide](../WINDOWS_RUNTIME.md). Keep your desktop running during the investigation.
- Use one Linux GPU runtime per agent and one separate Linux CPU runtime for the router. Each needs its own reachable ngrok HTTPS address. Three GPUs plus a router need four distinct addresses. Check the [runtime eligibility](https://research.google.com/colaboratory/faq.html) and [ngrok limits](https://ngrok.com/docs/pricing-limits/free-plan-limits) for your setup.
- Both notebooks are self-contained. They install pinned dependencies into temporary runtime storage. Neither needs Drive access, a copy of the desktop repository or an API key for a model provider. Keep notebooks private and saved outputs disabled.
- In each notebook, add the **NGROK_AUTHTOKEN** Colab secret and grant that notebook access, or use its hidden prompt. Never put the token into the code, a router invitation or the desktop. Leave **DOMAIN** blank for the assigned endpoint, or set a distinct authorized hostname without a scheme or path.

## Pair in this order

1. **Start the GPUs.** Upload [DEERSTALKER_AGENT_COLAB.ipynb](../DEERSTALKER_AGENT_COLAB.ipynb) to each GPU runtime. Choose GPU hardware and give each agent a distinct **NAME** such as `gpu-a` or `gpu-b`. Choose **Run all**. Allow at least 6 GiB free GPU memory and 10 GiB of runtime storage. The first run downloads Ollama and Gemma 3 4B, checks the model digest, warms the model, and checks known text and image answers. Once ready, use **Copy code**. Each code works once for ten minutes. If a code expires, rerun cell 6 with **New invitation**.
2. **Start the router.** Upload [DEERSTALKER_ROUTER_COLAB.ipynb](../DEERSTALKER_ROUTER_COLAB.ipynb) on the CPU runtime. Select **Run all**. Enter the number of GPU agents, then one worker code at each hidden prompt. Check the names and hardware listed as ready. Copy the router code and clear the private fields after use.
3. **Pair Windows.** Open **Agents** in the sidebar. Paste the router code in **Private router code** and select **Connect router**. Expand each worker to review its runtime ID, model digest, context and capabilities. Pairing leaves the current investigation settings alone.
4. **Choose the participants.** Under **New investigation → Analysis settings**, choose **Colab agents** or **Colab agents + this computer**. Check the listed recipients before **Start investigation**. A local-only case still uses **This computer · Ollama** even while paired.
5. **Watch Activity.** Check the case's assessed sources per minute, waiting work, worker utilization, errors, retries and upload volume. Worker counters are shared across the session. Uploads count application payload bytes and exclude protocol overhead. Inspect gaps and the checked evidence in the report.

For a first synthetic case, put two text files in an otherwise empty test folder. Write “The shipping label says QUILL-582.” in one and “A plain cardboard box.” in the other. Search for files confirming that the shipping label says QUILL-582. Verify the candidate quotation and the absence of a match in the second file. Use a larger folder to see concurrent work.

## Choosing a mode

| Destination | Use it when |
| --- | --- |
| This computer · Ollama | Files must stay on the PC, or the job is too small to justify setup. |
| Colab agents | GPU agents should handle both passes. The notebook pins `gemma3:4b`. This mode needs no local model server. |
| Colab agents + this computer | The installed local weights match the workers. Both effective pass model names must match, including any `OLLAMA_FAST_MODEL` and `OLLAMA_DETAILED_MODEL` overrides. Set `OLLAMA_MODEL=gemma3:4b` and restart the desktop if needed. The desktop checks the local digest before generation. |

Start with one worker. Add capacity when GPUs stay busy. Measure the same inputs and leads before and after each change. An idle GPU can indicate that file parsing or your uplink limits throughput. A single assessment runs on one device. More agents help when files or leads are independent.

## Recovery and shutdown

- **An agent is unavailable.** Check **Status** in its notebook and the router notebook. Use **Refresh agents** on Windows. The desktop refreshes short-lived grants during use. Disconnected agents cannot accept new work after grant expiry.
- **A worker restarts.** Start it again with its old name, obtain a fresh worker code and choose **Add or replace workers** in router cell 6. Run that cell, then **Refresh agents** on Windows. A new runtime is a new recipient. Start a newly reviewed investigation to use it. A running case keeps its approved roster.
- **An invitation or tunnel fails.** Check that every endpoint has a different reachable address. If the service is still running, retry cell 5 for a tunnel startup failure or cell 6 for a code. Do not redeem new invitations for a busy session. A new pairing replaces the previous session.
- **A reply is lost.** The desktop queries the same task's status. An unconfirmed execution becomes a visible gap. Confirmed failures can move once to a different approved slot. Review gaps before relying on any negative result. Cancelling leaves completed evidence on the desktop and can take time while an in-flight generation unwinds.
- **Finish.** Complete or cancel active agent cases, select **Agents → Disconnect**, then select **Stop** and run cell 6 on the router and each agent. Release the runtimes. To reuse downloaded packages in the same runtime after stopping, rerun from cell 4 and reset **ACTION** to **New invitation**.
- **Return to local operation.** Disconnect and choose **This computer · Ollama**. Prior cases retain their public worker provenance. Closing the desktop drops session credentials. Reconnect with a new router invitation on the next launch.

## Data and trust

Only pair machines you control and trust. The router controls authorizations. The agent sees the lead, sampled text, image derivatives, model instructions and selected numeric metadata. Excerpts or images can contain private information. The worker does not need a directory listing, original file path, case database or report. The tunnel provider can observe connection metadata and traffic volume. The worker host can access plaintext during execution.

Invitations authenticate an inner TLS 1.3 connection through the WebSocket tunnel. The Ollama port stays on loopback. Grants expire after two minutes without renewal. Each agent can cache up to 16 MiB of sampled images in memory, scoped to one investigation per entry. Acknowledgements release successful result bodies after the desktop commits. Case cleanup requests image eviction and timeouts bound retention if a connection drops. These safeguards cannot guarantee erasure by a third-party host.

## Reproduce the local checks

Run from the application checkout with disposable data and the qualified interpreter. The benchmark requires a fresh output directory for each run. Its default detector simulates latency over actual loopback router and worker connections.

```powershell
$py = (Resolve-Path .\.runtime\venv\Scripts\python.exe).Path
$env:PYTHON_DOTENV_DISABLED = '1'
$env:APP_DATA_DIR = Join-Path $env:TEMP ([guid]::NewGuid().ToString())
& $py -m tools.build_colab_notebooks --check
& $py -m unittest discover -v
& $py -m tools.check_agent_pipeline --out "$env:APP_DATA_DIR\throughput" --size 24 --repeat 5 --workers 0 1 3 5 --delay .12
& $py -m tools.check_agent_pipeline --out "$env:APP_DATA_DIR\mixed" --size 96 --mixed --workers 0 3 --delay .25
```

Zero workers selects the existing local pipeline with two simulated model slots. For real model checks, `--real-model --repeat 2` uses installed, digest-verified Gemma weights and an isolated local Ollama process. It compares a one-slot local baseline with one loopback agent on the same GPU. No benchmark opens an ngrok tunnel. Review `samples.json` for decision differences, gaps and timing before comparing throughput.

The [design and remaining qualification plan](colab-agent-plan.md) covers the longer benchmark matrix. This implementation uses direct per-worker tunnels, a separate router, one generation per GPU and a fixed approved roster for each active case. Single-tunnel relaying, adding new recipients to an active case and automatic cost recommendations remain outside this build.
