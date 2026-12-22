// Only the desktop can redeem a private router invitation. The browser receives
// a public roster and uses it to show which runtimes may examine the next case.
(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const node = (tag, cls, text = "") => Object.assign(document.createElement(tag), {className:cls, textContent:text});
  const number = new Intl.NumberFormat(undefined, {maximumFractionDigits:1});
  const count = (n, singular, plural) => number.format(n || 0) + " " + (n === 1 ? singular : plural);
  function showDestination(mode) {
    const label = document.querySelector(".desktop-label");
    const caption = {agents:"Colab agents", hybrid:"Hybrid scan"}[mode];
    label.textContent = caption || "Local desktop";
    label.classList.toggle("remote",Boolean(caption));
  }
  function size(bytes) {
    const n = Number(bytes || 0);
    if (n >= 1024**2) return number.format(n / 1024**2) + " MiB";
    if (n >= 1024) return number.format(n / 1024) + " KiB";
    return n + " B";
  }

  // Keep the summary elements in place so live updates preserve keyboard
  // focus, expanded runtime details and scroll position.
  function roster(target, pool, metrics = false) {
    const heading = pool.name || "Colab router";
    let title = target.querySelector(".agent-router");
    if (!title) {
      title = node("div", "agent-router");
      title.append(Desk.icon("network"), node("strong",""), node("span",""));
      target.append(title);
    }
    title.querySelector("strong").textContent = heading;
    const ready = pool.workers.filter(w => w.ready).length;
    title.querySelector("span").textContent = ready + " of " + pool.workers.length + " ready";
    const keep = new Set();
    const rows = new Map(Array.from(target.querySelectorAll("details"), item => [item.dataset.id, item]));
    for (const worker of pool.workers) {
      let row = rows.get(worker.id);
      if (!row) {
        row = node("details","agent-node");
        row.dataset.id = worker.id;
        const summary = node("summary","");
        summary.append(node("strong","agent-label"), node("span","agent-state"), Desk.icon("chevron-down"),
          node("span","agent-hardware"), node("span","agent-traffic"));
        row.append(summary, node("dl","agent-facts"));
        target.append(row);
      }
      keep.add(row);
      row.querySelector(".agent-label").textContent = worker.name;
      const state = !worker.ready ? "Unavailable" : worker.busy ? "Busy" : "Ready";
      row.dataset.state = state;
      row.querySelector(".agent-state").textContent = state;
      row.querySelector(".agent-hardware").textContent = worker.model ?
        [worker.gpu, worker.model, worker.vision ? "Text and images" : "Text only"].filter(Boolean).join(" · ") :
        "Check the worker notebook and refresh.";
      const latency = worker.elapsed_ms > 0 ? number.format(worker.elapsed_ms/1000) + " s avg." : "";
      row.querySelector(".agent-traffic").textContent = metrics ?
        [number.format(worker.completed || 0) + " completed", latency, size(worker.bytes_sent) + " sent",
          count(worker.errors,"error","errors")].filter(Boolean).join(" · ") : "";
      const facts = row.querySelector(".agent-facts");
      facts.replaceChildren();
      for (const [label, value] of [["Runtime ID",worker.id], ["Model digest", worker.digest],
          ["Context",worker.context ? number.format(worker.context) + " tokens" : null]]) {
        facts.append(node("dt","",label),node("dd","",value || "Unavailable"));
      }
    }
    for (const row of rows.values()) if (!keep.has(row)) row.remove();
  }

  function activity(data) {
    const panel = $("agent-activity");
    const pool = data.agent_stats;
    panel.hidden = !Array.isArray(pool?.workers);
    showDestination(panel.hidden ? null : pool.workers.some(w => w.id.startsWith("local-")) ? "hybrid" : "agents");
    if (panel.hidden) return;
    const seconds = Date.now()/1000 - (pool.created_at ?? data.created_at);
    $("case-rate").textContent = seconds >= 1 && data.counts.assessed_sources != null ?
      number.format(60 * data.counts.assessed_sources / seconds) + " sources assessed/min in this case" : "";
    $("agent-scope").textContent = ["Router session across all cases",
      pool.queued == null ? "" : pool.queued + " waiting",
      size(pool.bytes_sent) + " sent", count(pool.retries,"retry","retries")].filter(Boolean).join(" · ");
    roster($("agent-live"), pool, true);
  }

  const dialog = node("dialog","desk-guide agent-dialog");
  dialog.setAttribute("aria-labelledby","agents-title");
  // Static template only. All values from the API are assigned via textContent.
  dialog.innerHTML = `
    <div class="guide-head">
      <h2 id="agents-title">Colab agents</h2>
      <button type="button" class="guide-close" aria-label="Close agents"></button>
    </div>
    <p id="agents-note" role="status"></p>
    <button id="agents-retry" type="button" class="button button--secondary button--compact" hidden>Retry status</button>
    <form id="pair-form" autocomplete="off" hidden>
      <ol class="agent-how">
        <li>Open the notebooks from your Deerstalker folder in Colab. In each, set the <code>NGROK_AUTHTOKEN</code> secret or enter it when prompted.</li>
        <li>On each GPU runtime, select <strong>Run all</strong> in <code>DEERSTALKER_AGENT_COLAB.ipynb</code>. Copy the worker code after the model checks pass.</li>
        <li>Run <code>DEERSTALKER_ROUTER_COLAB.ipynb</code> on a separate CPU runtime. Enter the worker codes there, then paste the router code below.</li>
      </ol>
      <label for="router-code">Private router code</label>
      <input id="router-code" type="password" placeholder="Paste the one-time code" autocomplete="off"
        required maxlength="8192" spellcheck="false" aria-describedby="pair-help">
      <p id="pair-help">Connect only to a router you trust. Pairing checks the agents. It leaves your investigation settings unchanged.</p>
      <button class="button button--primary" type="submit" id="pair-agents">Connect router</button>
    </form>
    <div id="paired-agents" hidden>
      <div class="agent-tree" id="router-workers"></div>
      <p id="router-id"></p>
      <p id="router-usage"></p>
      <div class="agent-controls">
        <button id="refresh-agents" class="button button--secondary" type="button">Refresh agents</button>
        <button id="disconnect-agents" class="button button--secondary" type="button">Disconnect</button>
      </div>
    </div>`;
  document.body.append(dialog);
  const close = dialog.querySelector(".guide-close");
  close.append(Desk.icon("close"));
  const code = $("router-code");
  const note = $("agents-note");
  const disconnect = $("disconnect-agents");
  let pending = false;
  let snapshot = null;
  function showState(data) {
    snapshot = data;
    $("pair-form").hidden = !data.available || data.connected;
    $("paired-agents").hidden = !data.connected;
    $("agents-retry").hidden = data.available;
    note.textContent = data.reason || "";
    if (!data.connected) {
      $("router-workers").replaceChildren();
      $("router-id").textContent = "";
      return;
    }
    roster($("router-workers"), data, true);
    $("router-id").textContent = "Pool ID · " + data.id;
    $("router-usage").textContent = data.active_cases ?
      "Finish or cancel the active investigations before disconnecting. Agent changes apply to new cases." :
      data.workers.some(w => w.ready) ?
        "Under Analysis settings, choose Colab agents. If your local models match, you can also choose Colab agents + this computer." :
        "No agents are ready. Check the notebooks, then refresh agents.";
    disconnect.disabled = Boolean(data.active_cases);
  }

  async function request(action = "") {
    if (pending) return;
    pending = true;
    if (action) document.dispatchEvent(new CustomEvent("agents:pending"));
    const isConnect = action === "connect";
    const args = isConnect ? {code:code.value.trim()} : {};
    code.value = "";
    note.textContent = {connect:"Checking router and GPU agents…",refresh:"Checking agents…",
      disconnect:"Disconnecting…"}[action] || "Checking desktop connection…";
    note.removeAttribute("data-error");
    const controls = [$("agents-retry"),$("refresh-agents"),disconnect,$("pair-agents"),code];
    controls.forEach(control => { control.disabled = true; });
    try {
      const response = await fetch("/api/agents" + (action ? "/" + action : ""), {
        signal: AbortSignal.timeout(action ? 90000 : 10000),
        ...(action && {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(args)})
      });
      const data = await response.json();
      if (!response.ok) {
        const detail = isConnect ? "Pairing failed. Check the router and request a fresh code." :
          typeof data.detail === "string" ? data.detail : "Check the router status and try again.";
        throw Object.assign(new Error(), {detail});
      }
      if (typeof data.connected !== "boolean" || typeof data.available !== "boolean" ||
          (data.connected && (!data.id || !Array.isArray(data.workers)))) throw new Error();
      showState(data);
      if (!note.textContent && action) {
        note.textContent = {connect:"Router connected.",refresh:"Agent status updated.",disconnect:"Router disconnected."}[action];
      }
      document.dispatchEvent(new CustomEvent("agents:status",{detail:data}));
    } catch (error) {
      // A one-use invitation may already have been redeemed. Resolve an
      // uncertain result by reading desktop state before retrying pairing.
      note.dataset.error = "true";
      note.textContent = error.detail || "Could not confirm the router status. Check the desktop connection and retry status.";
      $("agents-retry").hidden = false;
      document.dispatchEvent(new CustomEvent("agents:unconfirmed"));
    } finally {
      pending = false;
      controls.forEach(control => { control.disabled = false; });
      disconnect.disabled = Boolean(snapshot?.active_cases);
      if (dialog.open && dialog.contains(document.activeElement) &&
          (document.activeElement === dialog || document.activeElement === close)) {
        if (!$("pair-form").hidden) code.focus();
        else if (!$("paired-agents").hidden) $("refresh-agents").focus();
      }
    }
  }

  function open() {
    dialog.showModal();
    request();
  }
  $("show-agents").addEventListener("click",open);
  $("manage-agents")?.addEventListener("click",open);
  close.addEventListener("click",()=>dialog.close());
  dialog.addEventListener("close",()=>{ code.value = ""; });
  window.addEventListener("pagehide",()=>{ code.value = ""; });
  $("pair-form").addEventListener("submit",event=>{
    event.preventDefault();
    if (code.value.trim()) request("connect");
  });
  $("refresh-agents").addEventListener("click",()=>request("refresh"));
  $("agents-retry").addEventListener("click",()=>request());
  disconnect.addEventListener("click",()=>request("disconnect"));
  window.AgentDesk = {load:request, roster, activity, showDestination};
})();
