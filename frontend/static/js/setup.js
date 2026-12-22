(() => {
  "use strict";

  const rootsList = document.querySelector("#roots-list");
  const intentGrid = document.querySelector("#intent-grid");
  const form = document.querySelector("#scan-form");
  const customQuery = document.querySelector("#custom-query");
  const beginButton = document.querySelector("#begin-button");
  const chooseRootButton = document.querySelector("#choose-root-button");
  const choosePortableStageButton = document.querySelector("#choose-portable-stage-button");
  const portableStageDirectory = document.querySelector("#portable-stage-directory");
  const portableStageNote = document.querySelector("#portable-stage-note");
  const alertBox = document.querySelector("#form-alert");
  const toast = document.querySelector("#toast");
  const moreLeads = document.querySelector("#more-leads");
  const coverageMode = document.querySelector("#coverage-mode");
  const counts = {
    roots: document.querySelector("#root-count"),
    intents: document.querySelector("#intent-count"),
  };

  const destination = document.querySelector("#destination");
  const destinationNames = { local: "This computer · Ollama", "ollama-cloud": "Ollama Cloud", gemini: "Google Gemini",
    agents: "Colab agents", hybrid: "Colab agents + this computer" };
  const usesAgents = value => value === "agents" || value === "hybrid";
  let pool = null;
  let confirmed = false;
  const poolReady = () => confirmed && pool?.connected && pool.id && pool.workers.some(w => w.ready);
  const approvedPool = policy => policy && poolReady() && policy.pool_id === pool.id &&
    policy.recipients?.length && policy.recipients.every(id => pool.workers.some(w => w.id === id));
  let reviewedPool, reviewedPolicy;
  let serviceReady = false;
  let submitting = false;
  let roots = [];
  let intents = [];
  let destinations = [];
  let portableStageSettings = null;
  const selectedRootPaths = new Set();
  const selectedIntentIds = new Set();
  const initialLeadCount = 4;
  const leadIcons = {sensitive_docs:"id-card", financial:"wallet", credentials:"key", people_photos:"users",
    legal:"scale", work_docs:"briefcase", memories:"image", cleanup:"copy", forgotten:"clock", interesting:"search"};
  let showAllLeads = false;
  let toastTimer;

  function node(tag, className, text) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (text !== undefined) element.textContent = text;
    return element;
  }

  function setIcon(target, name) {
    target.setAttribute("aria-hidden", "true");
    target.append(window.Desk.icon(name));
  }

  document.querySelectorAll("[data-setup-icon]").forEach(slot => setIcon(slot, slot.dataset.setupIcon));

  async function fetchJson(url) {
    const response = await fetch(url, { headers: { Accept: "application/json" }, signal: AbortSignal.timeout(10000) });
    if (!response.ok) throw new Error(await responseText(response));
    return response.json();
  }

  async function responseText(response) {
    try {
      const body = await response.json();
      return body.detail || `Request failed (${response.status})`;
    } catch {
      return `Request failed (${response.status})`;
    }
  }

  async function loadResource(id, url, label, apply) {
    const status = document.querySelector("#" + id + "-status");
    status.replaceChildren();
    try {
      apply(await fetchJson(url));
    } catch (error) {
      if (id === "roots" && !roots.length) rootsList.replaceChildren();
      if (id === "intents" && !intents.length) intentGrid.replaceChildren();
      if (id === "staging" && !portableStageSettings) renderPortableStageSettings();
      if (id === "destinations" && !destinations.length) destination.replaceChildren(new Option("Destinations unavailable", ""));
      status.textContent = label + " unavailable. " + (error.message || "");
      const retry = document.createElement("button");
      retry.type = "button";
      retry.className = "button button--secondary button--compact";
      retry.textContent = "Retry " + label.toLowerCase();
      retry.onclick = async () => {
        await loadResource(id, url, label, apply);
        if (!status.contains(document.activeElement)) {
          const target = {service:chooseRootButton, roots:chooseRootButton, intents:customQuery,
            staging:document.querySelector("#phone-options summary"), destinations:destination}[id];
          (status.querySelector("button") || target).focus();
        }
      };
      status.append(" ", retry);
    }
    updateSummary();
  }

  function loadChoices() {
    loadResource("service", "/api/health", "Desktop service", data => {
      if (!data.ready) throw new Error("Restart Deerstalker and retry.");
      serviceReady = true;
    });
    loadResource("roots", "/api/roots", "Suggested locations", data => {
      if (!Array.isArray(data.roots)) throw new Error("Invalid location list.");
      roots = [...roots, ...data.roots.filter(item => !roots.some(known => samePath(known.path, item.path)))];
      renderRoots();
    });
    loadResource("intents", "/api/intents", "Preset leads", data => {
      if (!Array.isArray(data.intents) || !data.intents.length) throw new Error("Use a custom lead or retry.");
      intents = data.intents;
      renderIntents();
    });
    loadResource("staging", "/api/portable-stage-settings", "Phone staging", data => {
      if (!data.directory || !data.batch_gib) throw new Error("Invalid staging settings.");
      portableStageSettings = data;
      renderPortableStageSettings();
    });
    loadDestinations();
    AgentDesk.load();
  }

  function loadDestinations() {
    loadResource("destinations", "/api/destinations", "Analysis destinations", data => {
      if (!Array.isArray(data.destinations) || !data.destinations.length) throw new Error("Check the configured models.");
      const previous = destination.value;
      const firstLoad = !destinations.length;
      destinations = data.destinations.map(policy => {
        if (!usesAgents(policy.destination)) return policy;
        // A temporarily unavailable, already bound worker may recover. Include
        // all recipients in the case policy, excluding failed pairing probes.
        return {...policy, recipients:JSON.parse(policy.agents).map(worker => worker.id)};
      });
      destination.replaceChildren(new Option("Choose a destination", ""));
      for (const policy of destinations) destination.add(new Option(destinationNames[policy.destination], policy.destination));
      if (destinations.some(p => p.destination === previous)) destination.value = previous;
      else if (firstLoad && destinations.every(p => p.destination === "local" || usesAgents(p.destination))) destination.value = "local";
      destination.disabled = false;
    });
  }

  function holdAgentScans(message) {
    confirmed = false;
    document.getElementById("agent-choice-info").textContent = message;
    updateSummary();
  }
  document.addEventListener("agents:pending", () => holdAgentScans("Checking the agent list…"));
  document.addEventListener("agents:unconfirmed", () => holdAgentScans("Could not confirm the agent list. Retry status before starting a Colab scan."));

  document.addEventListener("agents:status", event => {
    const data = event.detail;
    const changed = Boolean(pool?.connected) !== data.connected || (data.connected && pool?.id !== data.id);
    const pairedOptions = destinations.filter(p => usesAgents(p.destination));
    confirmed = true;
    pool = data;
    document.getElementById("manage-agents").textContent = pool.connected ? "Manage agents" : "Connect router";
    document.getElementById("agent-choice-info").textContent = pool.connected
      ? pool.name + " · " + pool.workers.filter(w => w.ready).length + " of " + pool.workers.length + " agents ready."
      : pool.reason || "Connect a router to use GPU agents for this investigation.";
    if (changed && usesAgents(destination.value)) {
      destination.value = "";
      showToast("Agent list changed. Review the destination again.");
    }
    if (destinations.length && (Boolean(poolReady()) !== Boolean(pairedOptions.length) ||
        pairedOptions.some(policy => policy.pool_id !== pool.id))) loadDestinations();
    updateSummary();
  });

  function renderRoots() {
    rootsList.replaceChildren();
    if (!roots.length) rootsList.append(node("p", "loading-note", "No suggested locations. Add a folder or drive to continue."));
    roots.forEach((root) => {
      const option = node("label", "root-option");
      const input = Object.assign(document.createElement("input"), {type:"checkbox", name:"roots",
        value:root.path, checked:selectedRootPaths.has(root.path)});
      const icon = node("span", "root-icon");
      setIcon(icon, {drive:"drive", removable:"drive", portable:"phone"}[root.kind] || "folder");
      const copy = node("span", "root-copy");
      copy.append(node("span", "root-label", root.label || root.path));
      const detail = root.kind === "portable" ? "Connected phone" : root.path;
      if (detail !== root.label) copy.append(node("span", "root-path", detail));
      option.append(input, icon, copy);
      rootsList.append(option);
    });
  }

  function renderIntents() {
    intentGrid.replaceChildren();
    intents.forEach((intent) => {
      const card = document.createElement("button");
      card.type = "button";
      card.className = "intent-card";
      card.dataset.intentId = intent.id;
      card.setAttribute("aria-pressed", String(selectedIntentIds.has(intent.id)));
      const heading = node("span", "intent-top");
      const icon = node("span", "intent-icon");
      setIcon(icon, leadIcons[intent.id] || "search");
      heading.append(icon, node("span", "intent-title", intent.label));
      const mark = node("span", "selection-mark");
      setIcon(mark, "check");
      card.append(heading, mark, node("span", "intent-description", intent.description));
      card.addEventListener("click", () => toggleIntent(intent.id, card));
      intentGrid.append(card);
    });
    updateLeadVisibility();
  }

  function updateLeadVisibility() {
    let remaining = 0;
    [...intentGrid.children].forEach((card, index) => {
      const optional = index >= initialLeadCount && !selectedIntentIds.has(card.dataset.intentId);
      if (optional) remaining++;
      card.hidden = !showAllLeads && optional;
    });
    moreLeads.hidden = remaining === 0;
    moreLeads.setAttribute("aria-expanded", String(showAllLeads));
    moreLeads.querySelector(".button-label").textContent = showAllLeads ? "Show fewer presets" :
      "Show " + remaining + " more preset" + (remaining === 1 ? "" : "s");
  }

  moreLeads.addEventListener("click", () => {
    showAllLeads = !showAllLeads;
    updateLeadVisibility();
    if (showAllLeads) intentGrid.children[initialLeadCount]?.focus();
  });

  function toggleIntent(intentId, card) {
    hideAlert();
    if (selectedIntentIds.has(intentId)) {
      selectedIntentIds.delete(intentId);
      card.setAttribute("aria-pressed", "false");
    } else {
      selectedIntentIds.add(intentId);
      card.setAttribute("aria-pressed", "true");
    }
    // Keep an extra preset visible while the user is changing its selection.
    if (!showAllLeads && intents.findIndex(i => i.id === intentId) >= initialLeadCount) showAllLeads = true;
    updateLeadVisibility();
    updateSummary();
  }

  function updateSummary() {
    const query = customQuery.value.trim();
    const leads = intents.filter(i => selectedIntentIds.has(i.id)).map(i => i.label);
    if (query) leads.push(query);
    const paths = selectedRoots();
    counts.roots.textContent = String(paths.length);
    counts.intents.textContent = String(leads.length);
    const rootLabels = paths.map(path => {
      const source = roots.find(root => root.path === path);
      return source?.kind === "portable" ? source.label : path;
    });
    document.getElementById("roots-empty").hidden = paths.length > 0;
    document.getElementById("leads-empty").hidden = leads.length > 0;
    for (const [id, values] of [["review-roots", rootLabels], ["review-leads", leads]]) {
      const list = document.getElementById(id);
      list.replaceChildren(...values.map(value => {
        const item = document.createElement("li");
        item.textContent = value;
        return item;
      }));
    }
    const policy = destinations.find(p => p.destination === destination.value);
    const remote = usesAgents(destination.value);
    const authorized = remote && approvedPool(policy);
    AgentDesk.showDestination(destination.value);
    document.getElementById("agent-approval").hidden = !authorized;
    if (!authorized && reviewedPool) {
      document.getElementById("approved-workers").replaceChildren();
      reviewedPool = null;
      reviewedPolicy = null;
    }
    document.getElementById("agent-approval-title").textContent = destination.value === "hybrid"
      ? "Run on these agents and this computer" : "Run on these agents";
    document.querySelector("#review-destination").textContent = policy ? destinationNames[policy.destination] : "Choose an analysis destination.";
    const policyDetails = document.querySelector("#review-policy");
    policyDetails.replaceChildren();
    if (policy) {
      const rows = [["Recipient", remote ? pool?.name || "Check router" : policy.recipient]];
      if (authorized) {
        const workers = pool.workers.filter(w => policy.recipients.includes(w.id));
        if (reviewedPool !== pool || reviewedPolicy !== policy) {
          AgentDesk.roster(document.getElementById("approved-workers"),{...pool, workers});
          reviewedPool = pool;
          reviewedPolicy = policy;
        }
        rows.push(["Agents",workers.map(w => w.name).join(", ")]);
      }
      if (policy.fast_model === policy.detailed_model) rows.push(["Both passes", policy.fast_model]);
      else rows.push(["Fast pass", policy.fast_model], ["Detailed pass", policy.detailed_model]);
      rows.forEach(([label, value]) => policyDetails.append(node("dt", null, label), node("dd", null, value)));
    }
    document.querySelector("#destination-description").textContent = !policy ? "" : policy.destination === "local"
      ? "Both passes use an installed model on this computer."
      : remote ? !authorized ? "Check the router and refresh the agent list before starting."
        : policy.destination === "hybrid" ? "This computer shares work with the connected GPU agents."
        : "The connected GPU agents run both passes."
      : "Both passes may send extracted text, images, file metadata and investigation leads to this recipient.";
    document.querySelector("#review-depth").textContent = coverageMode.selectedOptions[0].textContent;
    document.querySelector("#depth-description").textContent = coverageMode.value === "deeper"
      ? "Revisit partial text and include later passages when available."
      : "Read a bounded sample and revisit promising files.";
    const summary = paths.length + (paths.length === 1 ? " location" : " locations") + ", " +
      leads.length + (leads.length === 1 ? " lead." : " leads.");
    const scopeStatus = document.querySelector("#scope-status");
    if (scopeStatus.textContent !== summary) scopeStatus.textContent = summary;
    beginButton.disabled = submitting || !serviceReady || !policy || (remote && !authorized);
  }

  function selectedRoots() {
    return [...document.querySelectorAll('input[name="roots"]:checked')].map((input) => input.value);
  }

  rootsList.addEventListener("change", (event) => {
    const input = event.target;
    if (!(input instanceof HTMLInputElement) || input.name !== "roots") return;
    if (input.checked) selectedRootPaths.add(input.value);
    else selectedRootPaths.delete(input.value);
    if (input.checked && roots.some(root => root.path === input.value && root.kind === "portable")) {
      document.querySelector("#phone-options").open = true;
    }
    updateSummary();
  });

  chooseRootButton.addEventListener("click", chooseRoot);
  choosePortableStageButton.addEventListener("click", choosePortableStageFolder);

  async function chooseRoot() {
    hideAlert();
    const pickerStatus = document.querySelector("#folder-picker-status");
    pickerStatus.hidden = true;
    chooseRootButton.disabled = true;
    const label = chooseRootButton.querySelector(".button-label");
    label.textContent = "Opening folder picker…";
    try {
      const response = await fetch("/api/choose-folder", {
        method: "POST",
        headers: { Accept: "application/json" },
      });
      if (!response.ok) throw new Error(await responseText(response));
      const payload = await response.json();
      if (!payload.selected) {
        showToast("No location was added.");
        return;
      }
      const root = payload.root;
      if (!root || typeof root.path !== "string" || !root.path.trim()) {
        throw new Error("The folder picker did not return a usable location.");
      }
      const existing = roots.find((candidate) => samePath(candidate.path, root.path));
      if (!existing) roots.unshift(root);
      selectedRootPaths.add(existing ? existing.path : root.path);
      renderRoots();
      updateSummary();
      showToast(`${root.label || root.path} was added to this case.`);
    } catch (error) {
      const message = error instanceof Error ? error.message : "Could not open the folder picker.";
      pickerStatus.textContent = `${message} Choose a suggested location or retry the folder picker.`;
      pickerStatus.hidden = false;
    } finally {
      chooseRootButton.disabled = false;
      label.textContent = "Add a folder or drive";
    }
  }

  function renderPortableStageSettings() {
    if (!portableStageSettings) {
      portableStageDirectory.textContent = "Phone staging settings unavailable.";
      portableStageNote.textContent = "Retry phone staging before starting a connected-phone scan.";
      choosePortableStageButton.disabled = true;
      return;
    }
    const directory = portableStageSettings.directory || "the default local staging folder";
    const batchGiB = Number(portableStageSettings.batch_gib) || 5;
    portableStageDirectory.textContent = directory;
    portableStageNote.textContent = `Phone files are copied, examined, and cleared in ${batchGiB} GiB batches${portableStageSettings.uses_default ? " (default location)" : ""}.`;
    choosePortableStageButton.disabled = false;
  }

  async function choosePortableStageFolder() {
    hideAlert();
    const pickerStatus = document.querySelector("#stage-picker-status");
    pickerStatus.hidden = true;
    choosePortableStageButton.disabled = true;
    choosePortableStageButton.textContent = "Opening folder picker…";
    try {
      const response = await fetch("/api/choose-portable-stage-folder", {
        method: "POST",
        headers: { Accept: "application/json" },
      });
      if (!response.ok) throw new Error(await responseText(response));
      const payload = await response.json();
      if (!payload.selected) {
        showToast("The phone staging folder was not changed.");
        return;
      }
      portableStageSettings = payload;
      renderPortableStageSettings();
      showToast(payload.persisted ? "Phone staging folder saved." : "Phone staging folder set for this session.");
    } catch (error) {
      pickerStatus.textContent = error instanceof Error ? error.message : "Could not choose the phone staging folder.";
      pickerStatus.hidden = false;
    } finally {
      choosePortableStageButton.textContent = "Choose staging folder";
      if (portableStageSettings) choosePortableStageButton.disabled = false;
    }
  }

  function samePath(left, right) {
    return String(left).replace(/[\\/]+$/, "").toLocaleLowerCase() === String(right).replace(/[\\/]+$/, "").toLocaleLowerCase();
  }

  form.addEventListener("input", () => { hideAlert(); updateSummary(); });
  destination.addEventListener("change", () => { toast.hidden = true; });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    hideAlert();
    const rootsToScan = selectedRoots();
    const query = customQuery.value.trim();
    if (!rootsToScan.length) return showAlert("Select a folder, drive, or connected phone to start.", "locations", "Choose locations");
    if (!selectedIntentIds.size && !query) return showAlert("Add at least one investigation lead.", "leads", "Choose leads");

    if (!serviceReady || !destination.value) return showAlert("Restore the desktop service and select an analysis destination.", "analysis", "Review settings");
    if (usesAgents(destination.value) && !approvedPool(destinations.find(p => p.destination === destination.value))) {
      return showAlert("Check the router and refresh the agent list.", "analysis", "Review settings");
    }
    if (!portableStageSettings && roots.some(root => root.kind === "portable" && rootsToScan.includes(root.path))) {
      return showAlert("Retry phone staging before starting this connected-phone scan.", "staging-status", "Review phone settings");
    }
    if (submitting) return;
    submitting = true;
    beginButton.disabled = true;
    beginButton.querySelector(".button-label").textContent = "Starting investigation…";
    try {
      const response = await fetch("/api/scan", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ roots: rootsToScan, intent_ids: [...selectedIntentIds],
          custom_query: query || null, destination: destination.value,
          ...(usesAgents(destination.value) && {pool_id:pool.id}),
          coverage_mode: coverageMode.value }),
      });
      if (!response.ok) throw new Error(await responseText(response));
      const payload = await response.json();
      if (!payload.job_id) throw new Error("The investigation did not return a case number.");
      window.location.assign(`progress.html?job_id=${encodeURIComponent(payload.job_id)}`);
    } catch (error) {
      showAlert(error instanceof Error ? error.message : "Could not open the case.");
      submitting = false;
      updateSummary();
      beginButton.querySelector(".button-label").textContent = "Start investigation";
    }
  });

  function showAlert(message, section, label) {
    alertBox.textContent = message;
    if (section) {
      const action = node("a", null, label);
      action.href = "#" + section;
      alertBox.append(" ", action);
    }
    alertBox.hidden = false;
  }

  function hideAlert() {
    alertBox.hidden = true;
    alertBox.textContent = "";
  }

  function showToast(message) {
    toast.textContent = message;
    toast.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = window.setTimeout(() => { toast.hidden = true; }, 5500);
  }

  loadChoices();
})();
