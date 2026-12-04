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
  const counts = {
    roots: document.querySelector("#root-count"),
    intents: document.querySelector("#intent-count"),

  };

  const destination = document.querySelector("#destination");
  const destinationNames = { local: "This computer · Ollama", "ollama-cloud": "Ollama Cloud", gemini: "Google Gemini" };
  let serviceReady = false;
  let submitting = false;
  let roots = [];
  let intents = [];
  let destinations = [];
  let portableStageSettings = null;
  const selectedRootPaths = new Set();
  const selectedIntentIds = new Set();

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
      status.textContent = label + " unavailable. " + (error.message || "");
      const retry = document.createElement("button");
      retry.type = "button";
      retry.className = "button button--secondary button--compact";
      retry.textContent = "Retry " + label.toLowerCase();
      retry.onclick = async () => {
        await loadResource(id, url, label, apply);
        if (!status.contains(document.activeElement)) {
          (status.querySelector("button") || chooseRootButton).focus();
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
    loadResource("destinations", "/api/destinations", "Analysis destinations", data => {
      if (!Array.isArray(data.destinations) || !data.destinations.length) throw new Error("Check the configured models.");
      destinations = data.destinations;
      destination.replaceChildren(new Option("Choose a destination", ""));
      for (const policy of destinations) destination.add(new Option(destinationNames[policy.destination], policy.destination));
      if (destinations.length === 1 && destinations[0].destination === "local") destination.value = "local";
      destination.disabled = false;
    });
  }

  function renderRoots() {
    rootsList.replaceChildren();
    roots.forEach((root) => {
      const rootMark = root.kind === "drive" ? "DRV"
        : root.kind === "removable" ? "USB"
          : root.kind === "portable" ? "MTP"
            : "DIR";
      const option = document.createElement("label");
      option.className = "root-option";
      option.innerHTML = `
        <input type="checkbox" name="roots" value="${escapeAttribute(root.path)}" ${selectedRootPaths.has(root.path) ? "checked" : ""}>
        <span class="root-icon" aria-hidden="true">${rootMark}</span>
        <span class="root-copy">
          <span class="root-label">${escapeHtml(root.label || root.path)}</span>
          <span class="root-path">${escapeHtml(root.path)}</span>
        </span>`;
      rootsList.append(option);
    });
  }

  function renderIntents() {
    intentGrid.replaceChildren();
    intents.forEach((intent) => {
      const card = document.createElement("button");
      const isInteresting = intent.id === "interesting";
      card.type = "button";
      card.className = `intent-card${isInteresting ? " intent-card--interesting" : ""}`;
      card.dataset.intentId = intent.id;
      card.setAttribute("aria-pressed", String(selectedIntentIds.has(intent.id)));
      card.innerHTML = `
        <span class="intent-icon" aria-hidden="true">${escapeHtml(intent.icon || "•")}</span>
        <span class="selection-mark" aria-hidden="true">✓</span>
        <span class="intent-title">${escapeHtml(intent.label)}</span>
        <span class="intent-description">${escapeHtml(intent.description)}</span>`;
      card.addEventListener("click", () => toggleIntent(intent.id, card));
      intentGrid.append(card);
    });
  }

  function toggleIntent(intentId, card) {
    if (selectedIntentIds.has(intentId)) {
      selectedIntentIds.delete(intentId);
      card.setAttribute("aria-pressed", "false");
    } else {
      selectedIntentIds.add(intentId);
      card.setAttribute("aria-pressed", "true");
    }
    updateSummary();
  }

  function updateSummary() {
    const query = customQuery.value.trim();
    const leads = intents.filter(i => selectedIntentIds.has(i.id)).map(i => i.label);
    if (query) leads.push(query);
    const paths = selectedRoots();
    counts.roots.textContent = String(paths.length);
    counts.intents.textContent = String(leads.length);
    for (const [id, values] of [["review-roots", paths], ["review-leads", leads]]) {
      const list = document.getElementById(id);
      list.replaceChildren(...values.map(value => {
        const item = document.createElement("li");
        item.textContent = value;
        return item;
      }));
    }
    const policy = destinations.find(p => p.destination === destination.value);
    const description = policy ? destinationNames[policy.destination] + " · " + policy.recipient +
      " · Fast: " + policy.fast_model + " · Detailed: " + policy.detailed_model : "Choose the destination for this case.";
    document.querySelector("#review-destination").textContent = description;
    document.querySelector("#destination-description").textContent = !policy ? "" : policy.destination === "local"
      ? "Both passes use an installed model on this computer."
      : "Both passes may send extracted text, images, file metadata and investigation leads to this recipient.";
    beginButton.disabled = submitting || !serviceReady || !policy;
  }

  function selectedRoots() {
    return [...document.querySelectorAll('input[name="roots"]:checked')].map((input) => input.value);
  }

  rootsList.addEventListener("change", (event) => {
    const input = event.target;
    if (!(input instanceof HTMLInputElement) || input.name !== "roots") return;
    if (input.checked) selectedRootPaths.add(input.value);
    else selectedRootPaths.delete(input.value);
    updateSummary();
  });

  chooseRootButton.addEventListener("click", chooseRoot);
  choosePortableStageButton.addEventListener("click", choosePortableStageFolder);

  async function chooseRoot() {
    hideAlert();
    chooseRootButton.disabled = true;
    chooseRootButton.textContent = "Opening folder picker...";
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
      showAlert(`${message} Choose a suggested location, or start the local app server and try again.`);
    } finally {
      chooseRootButton.disabled = false;
      chooseRootButton.innerHTML = '<span aria-hidden="true">+</span> Add a folder or drive';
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
    choosePortableStageButton.disabled = true;
    choosePortableStageButton.textContent = "Opening folder picker...";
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
      showAlert(error instanceof Error ? error.message : "Could not choose the phone staging folder.");
    } finally {
      choosePortableStageButton.textContent = "Choose staging folder";
      if (portableStageSettings) choosePortableStageButton.disabled = false;
    }
  }

  function samePath(left, right) {
    return String(left).replace(/[\\/]+$/, "").toLocaleLowerCase() === String(right).replace(/[\\/]+$/, "").toLocaleLowerCase();
  }

  form.addEventListener("input", updateSummary);

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    hideAlert();
    const rootsToScan = selectedRoots();
    const query = customQuery.value.trim();
    if (!rootsToScan.length) return showAlert("Mark at least one location before opening the case.");
    if (!selectedIntentIds.size && !query) return showAlert("Mark an investigation lead or write your own description.");

    if (!serviceReady || !destination.value) return showAlert("Restore the desktop service and select an analysis destination.");
    if (!portableStageSettings && roots.some(root => root.kind === "portable" && rootsToScan.includes(root.path))) {
      return showAlert("Retry phone staging before starting this connected-phone scan.");
    }
    if (submitting) return;
    submitting = true;
    beginButton.disabled = true;
    beginButton.textContent = "Opening the case…";
    try {
      const response = await fetch("/api/scan", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ roots: rootsToScan, intent_ids: [...selectedIntentIds],
          custom_query: query || null, destination: destination.value,
          coverage_mode: document.querySelector("#coverage-mode").value }),
      });
      if (!response.ok) throw new Error(await responseText(response));
      const payload = await response.json();
      if (!payload.job_id) throw new Error("The investigation did not return a case number.");
      window.location.assign(`progress.html?job_id=${encodeURIComponent(payload.job_id)}`);
    } catch (error) {
      showAlert(error instanceof Error ? error.message : "Could not open the case.");
      submitting = false;
      updateSummary();
      beginButton.innerHTML = '<span aria-hidden="true">⌕</span> Begin the investigation';
    }
  });

  function showAlert(message) {
    alertBox.textContent = message;
    alertBox.hidden = false;
  }

  function hideAlert() {
    alertBox.hidden = true;
    alertBox.textContent = "";
  }

  function showToast(message) {
    toast.textContent = message;
    toast.hidden = false;
    window.setTimeout(() => { toast.hidden = true; }, 5500);
  }

  function escapeHtml(value) {
    const element = document.createElement("span");
    element.textContent = String(value ?? "");
    return element.innerHTML;
  }

  function escapeAttribute(value) {
    return escapeHtml(value).replaceAll('"', "&quot;");
  }

  renderRoots();
  renderIntents();
  renderPortableStageSettings();
  loadChoices();
})();
