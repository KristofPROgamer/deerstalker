(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const el = (tag, text) => {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    return node;
  };
  const button = (text, fn) => {
    const b = el("button", text);
    b.type = "button";
    b.addEventListener("click", fn);
    return b;
  };
  const link = (text, href) => Object.assign(el("a", text), { href });
  const params = new URLSearchParams(location.search);
  const id = params.get("job_id");
  const demo = params.get("demo") === "1" && id === "demo-case";
  const key = "review:" + id;
  const url = new URL(location.href);
  const terminal = new Set(["done","complete_with_gaps","failed","error","interrupted","cancelled"]);
  const names = {done:"Complete", complete_with_gaps:"Complete with gaps", failed:"Failed",
    error:"Failed", interrupted:"Interrupted", cancelled:"Cancelled", cancel_requested:"Cancellation requested",
    exporting:"Preparing exports", fast_pass:"Fast analysis", detailed_pass:"Detailed analysis",
    pending:"Waiting to start", scanning:"Discovering sources"};
  const name = status => names[status] || status;
  const notice = text => { $("notice").textContent = text; };
  const sample = {id:"demo-case", status:"done", roots:["Sample field notes"], intent_ids:["work_docs"],
    created_at:0, counts:{total:1,scanned:1,matched:1,errored:0,read_sources:1,assessed_sources:1,
      assessed_targets:1,successful_passes:1,source_errors:0}, report_status:"available",
    destination_policy:{recipient:"Sample case"}};
  const sampleItem = {file:{id:"sample-notes",display_path:"Sample field notes / meeting.txt",read_status:"read"},
    preferred:[{intent_id:"work_docs",summary:"Meeting notes record an agreed delivery date.",pass_type:"detailed",
      model_used:"Sample model",relation:"supports",affirmative:true,review_status:"pending",
      locator:{kind:"text",quote:"Delivery agreed for Friday."}}],
    attempts:[{outcome:"candidate_match",pass_type:"detailed",intent_id:"work_docs",details:{}}],
    exports:[]};
  const base = "/api/cases/" + encodeURIComponent(id);
  const scan = "/api/scan/" + encodeURIComponent(id);
  let leadLabels = {};
  const prettyLead = s => {
    if (!s) return "Custom search";
    if (Object.hasOwn(leadLabels,s)) return leadLabels[s];
    return s.charAt(0).toUpperCase() + s.slice(1).replaceAll("_"," ");
  };
  function caseLabel(roots, fallback) {
    if (!roots?.length) return fallback;
    const root = roots[0].replace(/[\\/]+$/, "");
    const title = root.startsWith("mtp://") ? "Connected phone" : root.split(/[\\/]/).pop() || roots[0];
    return roots.length > 1 ? title + " +" + (roots.length - 1) : title;
  }
  function showScope(job) {
    if (demo || !job.roots?.length) return;
    const title = caseLabel(job.roots,id);
    const caption = title === id ? "Case " + id : title + " · Case " + id;
    if ($("subtitle").textContent !== caption) $("subtitle").textContent = caption;
    $("subtitle").title = job.roots.join(" · ");
  }
  const detail = (container, label, value) => {
    container.append(el("dt", label), el("dd", value == null ? "Unavailable" : String(value)));
  };
  async function get(path, options) {
    const res = await fetch(path, options);
    if (!res.ok) throw Object.assign(new Error("Request failed"), {status:res.status});
    return res;
  }
  async function json(path, options) { return (await get(path,options)).json(); }
  function removeCase(caseId, revision) {
    return json("/api/cases/" + encodeURIComponent(caseId) + "?revision=" + revision, {method:"DELETE"});
  }
  async function openFolder() {
    try {
      const result=await json("/api/open-folder",{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({job_id:id})});
      notice(result.opened?"Opened the case folder.":"The case folder could not be opened.");
    } catch {notice("The case folder is unavailable.");}
  }
  function caseUrl(view, job = id) {
    const args = new URLSearchParams({job_id:job});
    if (demo) args.set("demo","1");
    if (view !== "Activity") args.set("view",view.toLowerCase());
    return (view === "Activity" ? "progress.html?" : "results.html?") + args;
  }
  function tabs(active) {
    $("views").hidden = false;
    const icons = {Activity:"activity", Evidence:"search", Coverage:"layers", Report:"file"};
    for (const view of ["Activity","Evidence","Coverage","Report"]) {
      const a = link(view,caseUrl(view));
      a.prepend(window.Desk.icon(icons[view]));
      if (view === active) a.setAttribute("aria-current","page");
      $("views").append(a);
    }
    $("title").textContent = active;
    $("subtitle").textContent = demo ? "The field notes case · Read-only sample" : "Case " + id;
    document.title = active + " · Deerstalker";
  }
  function library() {
    const pageSize = 50;
    const search = $("case-search");
    const filters = Array.from(document.querySelectorAll("[data-group]"));
    const groupNames = filters.map(control => control.dataset.group);
    const banner = $("sample-banner");
    const list = $("library");
    const storageKey = "deerstalker:sample-introduction-hidden";
    banner.hidden = localStorage.getItem(storageKey) === "true";
    $("dismiss-sample").addEventListener("click", () => {
      banner.hidden = true;
      localStorage.setItem(storageKey, "true");
      $("library-title").focus();
    });
    let group = groupNames.includes(params.get("group")) ? params.get("group") : "all";
    let offset = Math.max(0, Math.floor((Number(params.get("offset")) || 0) / pageSize) * pageSize);
    let version = 0, debounce;
    search.value = (params.get("q") || "").slice(0, 1024);

    function address(nextOffset) {
      const url = new URL("cases.html", location.href);
      if (search.value.trim()) url.searchParams.set("q", search.value.trim());
      if (group !== "all") url.searchParams.set("group", group);
      if (nextOffset) url.searchParams.set("offset", nextOffset);
      return url;
    }
    const styled = (tag, cls, value) => Object.assign(el(tag, value), {className: cls});
    const number = new Intl.NumberFormat();
    const dateFormat = new Intl.DateTimeFormat(undefined, {day:"numeric", month:"short", year:"numeric"});

    function caseRow(job) {
      const roots = job.roots || [];
      const label = caseLabel(roots,job.id);
      const item = el("li");
      item.className = "case-item";
      const active = !terminal.has(job.status);
      const a = link("", caseUrl(active ? "Activity" : "Evidence", job.id));
      a.setAttribute("aria-label", label);
      a.title = (roots.join(" · ") || job.id) + "\nCase " + job.id;
      const folder = styled("span","case-symbol");
      folder.append(window.Desk.icon("folder"));
      const nameCell = styled("span","case-name");
      const copy = styled("span","case-name-text");
      const counts = job.counts;
      const assessed = counts.assessed_sources ?? counts.total ?? counts.scanned;
      const matched = counts.matched;
      const countLabel = counts.assessed_sources != null ? " assessed" : counts.total != null ? " discovered" : " processed";
      const summary = number.format(assessed) + countLabel +
        " · " + number.format(matched) + (matched === 1 ? " candidate file" : " candidate files");
      copy.append(el("strong",label),el("small",summary));
      nameCell.append(folder,copy);
      const badge = styled("span","case-badge",name(job.status));
      badge.dataset.tone = job.status === "done" ? "complete" : active ? "active" :
        ["error","failed"].includes(job.status) ? "failed" : "attention";
      const date = new Date(job.created_at * 1000);
      const stamp = styled("time","case-date",dateFormat.format(date));
      stamp.dateTime = date.toISOString();
      stamp.title = date.toLocaleString();
      const arrow = styled("span","row-arrow");
      arrow.append(window.Desk.icon("chevron-right"));
      a.append(nameCell,badge,stamp,arrow);
      const info = styled("span","sr-only", summary + ". " + badge.textContent + ". " + stamp.title + ". Case " + job.id);
      info.id = "case-description-" + job.id;
      a.setAttribute("aria-describedby",info.id);
      item.append(a,info);
      return item;
    }
    function renderCases(data) {
      if (data.cases.length) {
        const labels = styled("div","case-columns");
        labels.setAttribute("aria-hidden","true");
        for (const column of ["Case","Status","Opened"]) labels.append(el("span",column));
        const rows = styled("ul","case-list");
        rows.append(...data.cases.map(caseRow));
        list.replaceChildren(labels,rows);
        return;
      }
      const filtered = Boolean(search.value.trim() || group !== "all");
      const empty = styled("div","library-empty");
      const mark = styled("span","empty-glyph");
      mark.append(window.Desk.icon(filtered ? "search" : "archive"));
      const title = search.value.trim() ? "No cases found" : group === "active" ? "No active investigations" :
        group === "history" ? "No case history yet" : "No investigations yet";
      empty.append(mark,el("h3",title),el("p",filtered ? "View all cases or try another search." :
        "Choose a folder and a lead to start your first case."));
      const action = filtered ? button("Show all cases", () => {
        group = "all"; search.value = ""; updateFilters(); search.focus();
      }) : link("Start an investigation","index.html");
      action.className = "button button--secondary button--compact";
      empty.append(action);
      list.replaceChildren(empty);
    }
    function showRemovals(removals) {
      const pending = $("pending-removals");
      pending.replaceChildren();
      if (!removals?.length) return;
      pending.append(el("h3","Pending case removal"));
      for (const removal of removals) {
        const entry = styled("div","pending-removal");
        const retry = button("Retry removal", async () => {
          retry.disabled = true;
          try {
            const result = await removeCase(removal.case_id, removal.revision);
            if (result.removed) await refresh();
            else notice(result.cleanup_pending.length + " files still await removal. Close open files and retry.");
          } catch { notice("Removal could not finish. Refresh Cases and retry."); }
          finally { retry.disabled = false; }
        });
        retry.className = "button button--secondary button--compact";
        entry.append(el("p",(removal.roots.join(" · ") || removal.case_id) + " · " +
          removal.files.length + " files awaiting removal"),retry);
        pending.append(entry);
      }
    }
    function showPages(total) {
      const pages = $("pages");
      pages.replaceChildren();
      if (total <= pageSize) return;
      const controls = styled("div","page-links");
      for (const [label, next] of [["Previous cases",offset-pageSize], ["More cases",offset+pageSize]]) {
        if (next < 0 || next >= total) continue;
        const a = link(label,address(next));
        a.className = "button button--secondary button--compact";
        controls.append(a);
      }
      pages.append(styled("span","page-range",(offset+1) + "–" + Math.min(total,offset+pageSize) + " of " + total),controls);
    }
    async function refresh() {
      const request = ++version;
      const args = new URLSearchParams({limit:pageSize,offset,group,q:search.value.trim()});
      list.setAttribute("aria-busy","true");
      try {
        const data = await json("/api/cases?" + args);
        if (request !== version) return;
        if (offset > 0 && !data.cases.length) {
          offset = Math.max(0, Math.floor((data.total - 1)/pageSize) * pageSize);
          history.replaceState(null,"",address(offset));
          return refresh();
        }
        renderCases(data);
        showRemovals(data.pending_removals);
        showPages(data.total);
        $("case-total").textContent = number.format(data.total);
        $("case-total").hidden = false;
        $("library-announcement").textContent = data.total + (data.total === 1 ? " case" : " cases") + " in view";
        notice("");
      } catch {
        if (request !== version) return;
        $("pages").replaceChildren();
        $("pending-removals").replaceChildren();
        $("case-total").hidden = true;
        const wrap = styled("div","library-error");
        const retry = button("Retry case history",refresh);
        retry.className = "button button--secondary";
        wrap.append(retry); list.replaceChildren(wrap);
        notice("Case history is unavailable. Reconnect to the desktop and retry.");
      } finally { if (request === version) list.setAttribute("aria-busy","false"); }
    }
    function markGroup() {
      filters.forEach(control=>control.setAttribute("aria-pressed",String(control.dataset.group === group)));
    }
    function updateFilters(delay=0) {
      clearTimeout(debounce);
      version++;
      offset = 0;
      markGroup();
      history.replaceState(null,"",address(0));
      debounce = setTimeout(refresh,delay);
    }
    filters.forEach(control=>control.addEventListener("click",()=>{
      group = control.dataset.group;
      updateFilters();
    }));
    search.addEventListener("input",()=>updateFilters(100));
    markGroup();
    refresh();
  }
  function reviewElement(tag, className, text) {
    const node = el(tag, text);
    node.className = className;
    return node;
  }
  function reviewAction(node, icon, variant = "secondary") {
    node.classList.add("button", "button--compact", "button--" + variant);
    if (icon) node.prepend(Desk.icon(icon));
    return node;
  }
  function labeledCount(dl, title, value) {
    const pair = el("div");
    pair.append(el("dt", title), el("dd", value.toLocaleString()));
    dl.append(pair);
  }
  async function activity() {
    tabs("Activity");
    let timer;
    let request = 0;
    const phaseNotes = {
      pending: "This case is waiting to start.",
      scanning: "Finding files within the selected locations.",
      fast_pass: "Checking sources against the selected leads.",
      detailed_pass: "Taking a closer look at promising sources.",
      exporting: "Preparing the case report and retained copies.",
      cancel_requested: "Waiting for work already in progress to settle.",
      done: "Review the evidence and open the report when you’re ready.",
      complete_with_gaps: "Open Coverage to see which sources or leads still have gaps.",
      interrupted: "Saved evidence is available. You can restart unfinished work in a linked case.",
      cancelled: "Sources assessed before cancellation are available for review.",
      failed: "Open Coverage to inspect failed attempts and any saved assessments.",
      error: "Open Coverage to inspect failed attempts and any saved assessments."
    };
    async function poll() {
      const currentRequest = ++request;
      clearTimeout(timer);
      try {
        const data = demo ? {...sample,discovery_complete:true} : await json(scan+"/progress");
        if (currentRequest !== request) return;
        showScope(data);
        const phase = $("phase");
        const phaseLabel = data.publication_pending ? "Report publication needs attention" : name(data.status);
        if (phase.textContent !== phaseLabel) phase.textContent = phaseLabel;
        const status = $("activity-status");
        const tone = data.publication_pending || ["complete_with_gaps","failed","error","interrupted"].includes(data.status)
          ? "attention" : data.status === "done" ? "done" : "working";
        if (status.dataset.tone !== tone) {
          status.dataset.tone = tone;
          $("phase-emblem").replaceChildren(Desk.icon({attention:"alert-circle",done:"check",working:"activity"}[tone]));
        }
        $("phase-description").textContent = data.publication_pending
          ? "The evidence is saved. Retry publication when the output folder is writable."
          : phaseNotes[data.status] || "";
        const dl = $("counts");
        const details = $("process-counts");
        dl.replaceChildren();
        details.replaceChildren();
        const c = data.counts;
        labeledCount(dl,data.discovery_complete ? "Observed sources" : "Discovered so far",c.total);
        if (c.read_sources != null) labeledCount(dl,"Sources read",c.read_sources);
        if (c.assessed_sources != null) {
          labeledCount(dl,"Sources assessed",c.assessed_sources);
          detail(details,"Processed source records",c.scanned);
        } else labeledCount(dl,"Processed records",c.scanned);
        labeledCount(dl,"Candidate files",c.matched);
        detail(details,"Source errors",c.source_errors ?? c.errored);
        if(data.unknown_subtrees) detail(details,"Subtrees of unknown size",data.unknown_subtrees);
        if (c.assessed_targets != null) detail(details,"Distinct targets assessed",c.assessed_targets);
        if (c.successful_passes != null) detail(details,"Pass assessments recorded",c.successful_passes);
        for (const [k,v] of Object.entries(c)) {
          if (k.startsWith("portable_")) detail(details,"Phone " + k.slice(9).replaceAll("_"," "),v);
        }
        $("activity-counts").hidden = false;
        AgentDesk.activity(data);
        $("process-details").hidden = !details.children.length;
        $("current").textContent = data.current_file ? "Current source · " + data.current_file : "";
        $("updated").textContent = demo ? "" : "Updated " + new Date().toLocaleTimeString();
        const actions = $("actions");
        // Preserve the focused control while successive polls report the same phase.
        let group = "active";
        if (terminal.has(data.status)) group = "terminal";
        else if (data.publication_pending) group = "publication";
        else if (data.status === "cancel_requested") group = "draining";
        if (actions.dataset.group !== group) {
          actions.dataset.group = group;
          actions.replaceChildren(reviewAction(link("Review committed evidence",caseUrl("Evidence")),"file-text","primary"));
          if (group === "terminal" && data.status !== "done" && !demo) {
            actions.append(button("Restart unfinished work in a new case", async e => {
              const control = e.currentTarget;
              control.disabled = true;
              try {
                const restarted = await json(scan+"/restart",{method:"POST"});
                location.assign(caseUrl("Activity",restarted.job_id));
              } catch { control.disabled = false; notice("Restart failed. Check the destination in New investigation."); }
            }));
          }
          if (group === "active" && !demo) actions.append(button("Cancel investigation",async () => {
            try { await json(scan+"/cancel",{method:"POST"}); await poll(); }
            catch { notice("Cancellation could not be confirmed. Retry after reconnecting."); }
          }));
          if (group === "publication") actions.append(button("Retry report publication",async e => {
            const retry = e.currentTarget;
            retry.disabled = true;
            try { await json(scan+"/retry-publication",{method:"POST"}); await poll(); }
            catch { notice("Publication is still pending. Check that the output folder is writable and retry."); }
            finally { retry.disabled = false; }
          }));
          for (const control of actions.querySelectorAll("button")) reviewAction(control);
        }
        notice("");
        if (!terminal.has(data.status) && !data.publication_pending) timer = setTimeout(poll,1200);
      } catch (e) {
        if (currentRequest !== request) return;
        if (e.status === 404) { $("activity-status").hidden = true; notice("This case was not found. Open the case library to choose an investigation."); return; }
        notice("Connection lost. Showing the last received counts and retrying.");
        timer = setTimeout(poll,1800);
      }
    }
    await poll();
    window.addEventListener("pagehide",() => clearTimeout(timer),{once:true});
  }
  function sourceRow(item, coverage, selected) {
    const f = item.file;
    const row = el("details");
    row.className = "source-row";
    row.dataset.sourceId = f.id;
    const matches = item.preferred.filter(r => r.affirmative ?? (r.relevance_score>=.5 || r.flagged_interesting));
    const header = el("summary");
    const mark = reviewElement("span","source-icon");
    mark.append(Desk.icon("file-text"));
    const path = f.display_path || f.id;
    const slash = Math.max(path.lastIndexOf("/"),path.lastIndexOf("\\"));
    const filename = path.slice(slash+1).trim() || path;
    const pathText = reviewElement("span","source-path");
    pathText.append(el("strong",filename));
    if (slash >= 0) pathText.append(el("small",path.slice(0,slash+1).trim()));
    const verdict = coverage ? (f.read_status || "unexamined").replaceAll("_"," ") :
      matches.length+" candidate lead"+(matches.length===1?"":"s");
    const badge = reviewElement("span","source-badge",verdict);
    if (coverage && f.read_status !== "read") badge.classList.add("source-badge--gap");
    if (!coverage && matches.length) badge.classList.add("source-badge--candidate");
    const expandIcon = Desk.icon("chevron-down");
    expandIcon.classList.add("source-chevron");
    header.append(mark,pathText,badge,expandIcon);
    row.append(header);
    function expand() {
      if (row.children.length > 1) return;
      const body = el("div");
      body.className = "detail";
      const dl = el("dl");
      dl.className = "record-facts";
      detail(dl,"Source",f.occurrence_id || f.id);
      detail(dl,"Full path",path);
      detail(dl,"Full SHA-256",f.observed_sha256 || "Unverified");
      detail(dl,"Read status",f.read_status);
      const sourceMetadata = f.coverage?.source_metadata;
      if (sourceMetadata) {
        const mtime = sourceMetadata.source_mtime;
        const label = {tar_member_header:"TAR header modification time",
          device_shell_modified:"Device-reported modification time"}[sourceMetadata.mtime_source] || "Source modification time";
        detail(dl,label,mtime == null ? "Unavailable" : new Date(mtime*1000).toLocaleString());
      } else if (f.is_from_archive) detail(dl,"Source modification time","Unavailable");
      else if (f.mtime) detail(dl,"Recorded modification time",new Date(f.mtime*1000).toLocaleString());
      if(item.duplicate) {
        const duplicates=new URL(caseUrl("Evidence"),location.href);
        duplicates.searchParams.set("sha256",item.duplicate.sha256);
        const origins=el("dd");
        origins.append(link(item.duplicate.count+" identical occurrences",duplicates));
        dl.append(el("dt","Identical content"),origins);
      }
      if(f.error_message) body.append(reviewElement("p","source-issue","Source issue · " + f.error_message));
      const sourceInfo = reviewElement("details","record-disclosure");
      sourceInfo.append(el("summary","Source identity and metadata"),dl);
      if (coverage) {
        const coverageData = f.coverage || {};
        for (const pass of ["fast","detailed"]) {
          const entry = coverageData[pass];
          if (!entry) continue;
          const section = reviewElement("div","pass-coverage");
          section.append(el("h3",pass === "fast" ? "Fast pass coverage" : "Detailed pass coverage"));
          const stats = el("dl");
          stats.className = "record-facts";
          for (const [field,label] of [["status","Read status"],["text_characters","Extracted characters"],
            ["image_count","Supplied images"],["reason","Coverage note"]]) {
            if (entry[field] != null) detail(stats,label,entry[field]);
          }
          section.append(stats);
          if (entry.unexamined_ranges?.length) {
            const gaps = el("ul");
            for (const gap of entry.unexamined_ranges) {
              const range = gap.start == null ? "" : gap.start + "–" + (gap.end ?? "unknown");
              gaps.append(el("li", [gap.component || gap.unit,range,gap.reason].filter(Boolean).join(" · ")));
            }
            section.append(el("h4","Unexamined ranges"),gaps);
          }
          body.append(section);
        }
      }
      for (const r of item.preferred) {
        const lead = reviewElement("article","assessment");
        const info = el("dl");
        info.className = "record-facts";
        detail(info,"Model assessment",r.model_relation ?? r.relation ?? "Legacy assessment");
        if (r.review_status === "pending") detail(info,"Review","Pending human review");
        detail(info,"Pass",r.pass_type);
        if (r.requested_model) {
          detail(info,"Requested model",r.requested_model);
          detail(info,"Server-reported model",r.reported_model);
        } else detail(info,"Recorded model",r.model_used);
        detail(info,"Provider",r.provider);
        if(r.model_digest) detail(info,"Recorded model digest",r.model_digest);
        if(r.observed_model_digest) detail(info,"Preflight digest",
          r.observed_model_digest + (r.observed_model ? " · " + r.observed_model : ""));
        const loc=r.locator || {};
        lead.append(el("h3",prettyLead(r.intent_id)));
        if (r.review_status === "pending") lead.append(reviewElement("span","review-pending","Pending human review"));
        if (r.summary) lead.append(el("p",r.summary));
        if (loc.quote) {
          const evidence = reviewElement("div","checked-quote");
          const range = loc.start != null && loc.end != null ? " · characters " + loc.start + "–" + loc.end : "";
          evidence.append(reviewElement("p","review-kicker","Checked excerpt" + range),el("blockquote",loc.quote));
          lead.append(evidence);
        }
        if (!loc.quote || Object.keys(loc).some(key => !["kind","quote","start","end"].includes(key))) {
          detail(info,"Checked locator",loc.kind ? JSON.stringify(loc) : "Locator unavailable");
        }
        const attribution = reviewElement("details","record-disclosure");
        attribution.append(el("summary","Model and assessment details"),info);
        if(loc.kind==="image") lead.append(reviewAction(button("Show checked image",async e=>{
          const b=e.currentTarget;
          b.disabled = true;
          try {
            const image=el("img");
            image.alt="Image supplied for "+prettyLead(r.intent_id)+
              (loc.box ? ". Cited region " + loc.box.join(", ") : ". Whole image cited.");
            const obj=URL.createObjectURL(await (await get(base+"/images/"+encodeURIComponent(loc.sha256))).blob());
            image.onload=()=>URL.revokeObjectURL(obj);
            image.onerror=()=>{
              URL.revokeObjectURL(obj);
              image.replaceWith(b);
              b.disabled = false;
              notice("Checked image unavailable.");
            };
            image.src=obj;
            b.replaceWith(image);
          } catch {b.disabled = false; notice("Checked image unavailable.");}
        }),"file-text"));
        lead.append(attribution);
        body.append(lead);
      }
      const attempts = reviewElement("ul","attempt-list");
      for (const a of item.attempts) {
        const attempt = el("li");
        const reason = a.details?.reason || a.details?.unexamined;
        attempt.append(el("strong",prettyLead(a.intent_id)),el("span",a.pass_type + " · " +
          a.outcome.replaceAll("_"," ") + (a.details?.truncated ? " · partial input" : "")));
        if (reason) attempt.append(el("small",reason));
        attempts.append(attempt);
      }
      if (attempts.children.length) body.append(el("h3","Analysis attempts"),attempts);
      else if (!item.preferred.length) body.append(el("p","No assessments have been recorded for this source."));
      body.append(sourceInfo);
      if (item.exports.length) body.append(el("h3","Retained copies"));
      for(const exp of item.exports) body.append(el("p",exp.error ? "Copy issue · "+exp.error : "Verified copy · "+exp.path));
      if(!demo && item.exports.some(exp=>exp.path && !exp.error)) body.append(reviewAction(button("Open case folder",openFolder),"folder"));
      if(coverage && Object.keys(f.coverage || {}).length) {
        const raw = reviewElement("details","record-disclosure");
        raw.append(el("summary","Full extraction record"),el("pre",JSON.stringify(f.coverage,null,2)));
        body.append(raw);
      }
      row.append(body);
    }
    row.addEventListener("toggle",() => {
      if(row.open) { expand(); sessionStorage.setItem(key+":selected",f.id); }
      else if (sessionStorage.getItem(key+":selected") === f.id) sessionStorage.removeItem(key+":selected");
    });
    if(selected === f.id) { row.open=true; expand(); }
    return row;
  }
  async function sources(view) {
    const panel = $("review");
    const coverage = view === "Coverage";
    const inventory = reviewElement("section","panel source-inventory");
    const head = reviewElement("div","review-section-heading");
    const intro = el("div");
    intro.append(el("h2",coverage ? "Source coverage" : "Source evidence"),reviewElement("p","review-secondary",
      coverage ? "Inspect what was read and where each pass stopped." : "Open a source to inspect its leads and checked evidence."));
    head.append(intro);
    const clear = reviewAction(button("Clear filters",() => {
      input.value = "";
      for (const control of form.querySelectorAll("select")) control.value = "all";
      changed();
      input.focus();
    }));
    clear.hidden = true;
    head.append(clear);
    const metrics = reviewElement("dl","count-strip coverage-counts");
    metrics.hidden = true;
    const form = reviewElement("form","controls source-controls");
    const label=reviewElement("label","source-search","Find a source"); const input=el("input");
    input.type="search";
    input.maxLength=1024;
    input.placeholder = "Search filenames or paths";
    const stateKey=key+":"+view+":"+(params.get("sha256")||"");
    let state=JSON.parse(sessionStorage.getItem(stateKey)||"{}");
    input.value=state.q || "";
    const field = reviewElement("span","source-search-field");
    field.append(Desk.icon("search"),input);
    label.append(field);
    const filterLabel=el("label","Show"), select=el("select");
    select.setAttribute("aria-label","Show");
    for(const [v,t] of [["all","All sources"],["matches","Candidate sources"],["error","Failed sources"]])
      select.add(new Option(t,v));
    if (coverage) {
      for (const [v,t] of [["partial","Partially read"],["metadata_only","Metadata only"],["unreadable","Unreadable"],["unexamined","Unexamined"]]) {
        select.add(new Option(t,v));
      }
    }
    select.value=state.filter||"all"; filterLabel.append(select);
    form.append(label,filterLabel);
    const makeFilter=(title, options, current)=>{
      const wrapper=el("label",title), control=el("select");
      control.setAttribute("aria-label",title);
      for(const [value,text] of options) control.add(new Option(text,value));
      control.value=current || "all";
      wrapper.append(control);
      form.append(wrapper);
      control.addEventListener("change",changed);
      return control;
    };
    const lead=makeFilter("Lead",[["all","All leads"]],null);
    const depth=makeFilter("Pass",[["all","Both passes"],["fast","Fast"],["detailed","Detailed"]],state.depth);
    const outcome=makeFilter("Outcome",[["all","All outcomes"],["candidate_match","Candidate for review"],
      ["verified_match","Legacy positive assessment"],["explicit_negative","Model negative"],["partial","Partial input"],
      ["unsupported","Unsupported"],["unreadable","Unreadable"],["provider_unavailable","Provider unavailable"],
      ["provider_failure","Provider failure"],["invalid_response","Invalid response"],["cancelled","Cancelled"]],state.outcome);
    let loadedLeads=false;
    const list=reviewElement("div","source-list"), pages=reviewElement("div","review-actions source-pages");
    const summary=reviewElement("p","source-summary");
    summary.setAttribute("role","status");
    summary.tabIndex=-1;
    inventory.append(head,metrics);
    if (params.get("sha256")) {
      const restriction = reviewElement("p","digest-scope","Showing sources with identical content. ");
      restriction.append(link("Show all sources",caseUrl(view)));
      inventory.append(restriction);
    }
    inventory.append(form,summary,list,pages);
    panel.append(inventory);
    let seq=0, debounce;
    async function refresh(focusPage=false) {
      const own=++seq;
      const args=new URLSearchParams({limit:100,q:state.q||"",cursor:state.cursor||0});
      if(params.get("sha256")) args.set("sha256",params.get("sha256"));
      if(state.revision!=null) args.set("revision",state.revision);
      if(state.filter==="matches") args.set("matched","true");
      if(state.filter && state.filter!=="all" && state.filter!=="matches") args.set("status",state.filter);
      if(state.lead && state.lead!=="all") args.set("lead",state.lead==="custom" ? "" : state.lead);
      if(state.depth && state.depth!=="all") args.set("analysis_pass",state.depth);
      if(state.outcome && state.outcome!=="all") args.set("outcome",state.outcome);
      try {
        const data=demo ? {items:[sampleItem].filter(i=>
          i.file.display_path.toLowerCase().includes((state.q || "").toLowerCase()) &&
          (!args.has("status") || args.get("status") === i.file.read_status || args.get("status") === i.file.status) &&
          (!args.has("sha256") || args.get("sha256") === i.file.observed_sha256) &&
          i.attempts.some(a => (!args.has("lead") || args.get("lead") === (a.intent_id || "")) &&
            (!args.has("analysis_pass") || args.get("analysis_pass") === a.pass_type) &&
            (!args.has("outcome") || args.get("outcome") === a.outcome))),
          revision:1, job:sample,next_cursor:null} : await json(base+"/sources?"+args);
        if(own!==seq) return;
        leadLabels = demo ? {work_docs:"Work & Professional"} : (data.lead_labels || {});
        showScope(data.job);
        if(!loadedLeads) {
          for(const selectedLead of data.job.intent_ids || []) lead.add(new Option(prettyLead(selectedLead),selectedLead));
          if(data.job.custom_query) lead.add(new Option("Custom search","custom"));
          lead.value=state.lead || "all";
          loadedLeads=true;
        }
        state.revision=data.revision;
        sessionStorage.setItem(stateKey,JSON.stringify(state));
        if (coverage) {
          const c = data.job.counts;
          metrics.replaceChildren();
          for (const [field,title] of [["total","Observed sources"],["read_sources","Sources read"],
            ["assessed_sources","Sources assessed"],["matched","Candidate files"]]) {
            if(c[field] != null) labeledCount(metrics,title,c[field]);
          }
          metrics.hidden = !metrics.children.length;
        }
        const candidates = data.job.counts.matched;
        const claim = candidates===1 ? " candidate file" : " candidate files";
        const total = data.total ?? data.items.length;
        const start = (state.history?.length || 0)*100+1;
        const countLabel = total > data.items.length && data.items.length ?
          start.toLocaleString()+"–"+(start+data.items.length-1).toLocaleString()+" of "+total.toLocaleString()+" sources" :
          total.toLocaleString()+(total === 1 ? " source" : " sources");
        summary.textContent=countLabel+" in view · "+candidates+claim+" in case · "+name(data.job.status);
        clear.hidden = !(state.q || [state.filter,state.depth,state.outcome,state.lead].some(value => value && value!=="all"));
        const selected=sessionStorage.getItem(key+":selected");
        list.replaceChildren(...data.items.map(item=>sourceRow(item,coverage,selected)));
        if(!data.items.length) {
          const empty = reviewElement("div","review-empty");
          empty.append(Desk.icon("search"),el("h3",clear.hidden ? "No sources in this view" : "No matching sources"),
            el("p",clear.hidden ? "Open Activity to check the investigation’s progress." : "Try another filename or clear the filters."));
          list.append(empty);
        }
        pages.replaceChildren();
        if(state.history?.length) pages.append(button("Previous page",()=>{state.cursor=state.history.pop();refresh(true);}));
        if(data.next_cursor!=null) pages.append(button("Next page",()=>{(state.history??=[]).push(state.cursor||0);state.cursor=data.next_cursor;refresh(true);}));
        pages.append(button("Refresh evidence",()=>{state.cursor=0;state.history=[];delete state.revision;refresh();}));
        for (const control of pages.children) reviewAction(control,control.textContent==="Refresh evidence" ? "refresh" : null);
        notice("");
        if(focusPage) summary.focus();
      } catch(e) { if(own===seq){notice(e.status===404?"Case unavailable.":"Evidence could not be loaded.");pages.replaceChildren(reviewAction(button("Retry evidence",()=>refresh()),"refresh"));} }
    }
    function changed(){
      seq++;
      state={q:input.value,filter:select.value,lead:lead.value,depth:depth.value,outcome:outcome.value,cursor:0};
      clearTimeout(debounce);
      debounce=setTimeout(refresh,20);
    }
    input.addEventListener("input",changed);select.addEventListener("change",changed);
    form.addEventListener("submit",e=>{e.preventDefault();changed();});
    await refresh();
  }
  function reportDocument(markdown) {
    const sheet = reviewElement("article","report-sheet");
    const lines = markdown.split(/\r?\n/);
    const lists = [];
    let cursor = 0;
    const more = reviewAction(button("Read more of the report",appendPage),"chevron-down");
    const entities = {"&amp;":"&","&lt;":"<","&gt;":">","&quot;":'"',"&#x27;":"'"};
    function inline(node, value) {
      // These are the two literal-code formats emitted by the report writer.
      // All other input is displayed as text, including source names and model output.
      let end = 0;
      for (const match of value.matchAll(/`([^`]+)`|<code>(.*?)<\/code>/g)) {
        node.append(value.slice(end,match.index));
        const literal = match[1] ?? match[2].replace(/&(?:amp|lt|gt|quot|#x27);/g,s=>entities[s]);
        node.append(el("code",literal));
        end = match.index + match[0].length;
      }
      node.append(value.slice(end));
      return node;
    }
    function appendPage() {
      const hadFocus = document.activeElement === more;
      more.remove();
      const stop = Math.min(cursor + 220,lines.length);
      let firstNew = null;
      for (; cursor < stop; cursor++) {
        const line = lines[cursor];
        const bullet = line.match(/^( *)(?:- )(.+)$/);
        let entry;
        if (bullet) {
          const level = Math.min(Math.floor(bullet[1].length/2), lists.length);
          lists.length = Math.min(lists.length,level+1);
          if (!lists[level]) {
            lists[level] = el("ul");
            (level ? lists[level-1].lastElementChild : sheet).append(lists[level]);
          }
          entry = inline(el("li"),bullet[2]);
          lists[level].append(entry);
        } else {
          lists.length = 0;
          if (!line.trim()) continue;
          const heading = line.match(/^(#{1,4}) (.+)$/);
          entry = heading ? inline(el("h"+(heading[1].length+1)),heading[2]) : inline(el("p"),line);
          sheet.append(entry);
        }
        firstNew ??= entry;
      }
      if (cursor < lines.length) sheet.append(more);
      if (hadFocus && firstNew) {
        firstNew.tabIndex = -1;
        firstNew.focus();
      }
    }
    appendPage();
    return sheet;
  }
  async function report() {
    const panel=$("review");
    if (!demo) json(scan+"/progress").then(showScope).catch(() => {});
    const preview=reviewElement("section","panel report-preview");
    preview.setAttribute("aria-label","Report preview");
    panel.append(preview);
    async function load() {
      try {
        const text=demo?[
          "# Sample investigation report","","- Location: Sample field notes","- Status: Complete","",
          "## Summary","","The investigation assessed one source and found one candidate for human review.","",
          "## Work documents","","- meeting.txt","  - Meeting notes record an agreed delivery date.",
          "  - Checked excerpt: Delivery agreed for Friday.","  - Pending human review."
        ].join("\n"):await (await get(scan+"/report")).text();
        const download=reviewAction(button("Download Markdown",()=> {
          const object=URL.createObjectURL(new Blob([text],{type:"text/markdown"}));
          const a=link("Download",object);a.download="REPORT.md";a.click();setTimeout(()=>URL.revokeObjectURL(object),1000);
        }),"download","primary");
        const toolbar = reviewElement("div","report-toolbar");
        const file = reviewElement("span","report-file");
        file.append(Desk.icon("file-text"),el("strong","REPORT.md"));
        toolbar.append(file,download);
        preview.replaceChildren(toolbar,reportDocument(text));
        notice("");
      } catch {
        notice("Report unavailable. Committed evidence is available separately.");
        const empty=reviewElement("div","report-toolbar report-unavailable");
        const actions=reviewElement("div","review-actions");
        actions.append(reviewAction(button("Retry report",load),"refresh"),reviewAction(link("Review evidence",caseUrl("Evidence")),"file-text","primary"));
        const file=reviewElement("span","report-file");
        file.append(Desk.icon("file-text"),el("strong","REPORT.md"));
        empty.append(file,actions);
        preview.replaceChildren(empty);
      }
    }
    await load();
    if(!demo) {
      const files=reviewElement("section","panel report-storage");
      const head=reviewElement("div","review-section-heading");
      head.append(el("h2","Case files"),reviewAction(button("Open case folder",openFolder),"folder"));
      const tools=el("div");
      tools.setAttribute("role","region");
      tools.setAttribute("aria-label","Case retention");
      files.append(head,tools);
      panel.append(files);
      async function reviewRemoval() {
        try {
          const plan=await json(base+"/retention");
          const description=el("p",plan.counts.sources+" saved sources and "+plan.files.length+" owned files. Store backups are retained.");
          const actions=reviewElement("div","review-actions");
          const names=reviewElement("ul","retention-paths");
          for(const file of plan.files) names.append(el("li",file));
          tools.replaceChildren(description,names,actions);
          if(plan.eligible) actions.append(button(plan.cleanup_started ? "Retry removal" : "Remove this case",async e=>{
            if(!plan.cleanup_started && !window.confirm("Remove this case and the listed files?")) return;
            const control=e.currentTarget;
            control.disabled=true;
            try {
              const result=await removeCase(id,plan.revision);
              if (result.removed) location.assign("cases.html");
              else {
                await reviewRemoval();
                notice(result.cleanup_pending.length+" files still await removal. Close open files and retry.");
              }
            } catch { notice("Case removal could not finish. Refresh the preview before retrying."); }
            finally { control.disabled=false; }
          }));
          else description.append(" Removal becomes available when the investigation stops.");
          actions.append(button("Close preview",()=>{tools.replaceChildren(showPreview);showPreview.focus();}));
          for (const control of actions.children) reviewAction(control);
          if(plan.eligible) actions.firstElementChild.classList.add("removal-button");
          description.tabIndex=-1;
          description.focus();
        } catch {notice("Case removal preview is unavailable.");}
      }
      const showPreview=reviewAction(button("Preview case removal",reviewRemoval));
      tools.append(showPreview);
    }
  }
  if(document.body.dataset.view==="cases") library();
  else if(!id) {
    if ($("activity-status")) $("activity-status").hidden = true;
    notice("Choose an investigation from the case library.");
    $("notice").append(" ",link("Open case library","cases.html"));
  }
  else if(document.body.dataset.view==="activity") activity();
  else {const view={coverage:"Coverage",report:"Report"}[url.searchParams.get("view")] || "Evidence";tabs(view);if(view==="Report") report();else sources(view);}
})();
