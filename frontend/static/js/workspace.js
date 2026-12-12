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
    created_at:0, counts:{total:1,scanned:1,matched:1,errored:0}, report_status:"available",
    destination_policy:{recipient:"Sample case"}};
  const sampleItem = {file:{id:"sample-notes",display_path:"Sample field notes / meeting.txt",read_status:"read"},
    preferred:[{intent_id:"work_docs",summary:"Meeting notes record an agreed delivery date.",pass_type:"detailed",
      model_used:"Sample model",relation:"supports",affirmative:true,locator:{kind:"text",quote:"Delivery agreed for Friday."}}],
    attempts:[{outcome:"verified_match",pass_type:"detailed",intent_id:"work_docs",details:{}}],
    exports:[]};
  const base = "/api/cases/" + encodeURIComponent(id);
  const scan = "/api/scan/" + encodeURIComponent(id);
  const prettyLead = s => s ? s.replaceAll("_"," ") : "Custom search";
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
    for (const view of ["Activity","Evidence","Coverage","Report"]) {
      const a = link(view,caseUrl(view));
      if (view === active) a.setAttribute("aria-current","page");
      $("views").append(a);
    }
    $("title").textContent = active;
    $("subtitle").textContent = demo ? "Sample investigation · Read-only demonstration" : "Case " + id;
    document.title = active + " · Deerstalker";
  }
  async function library() {
    const offset = Math.max(0,Number(params.get("offset")) || 0);
    try {
      const data = await json("/api/cases?limit=50&offset=" + offset);
      $("library").replaceChildren();
      $("subtitle").textContent = data.total + (data.total === 1 ? " investigation" : " investigations");
      if (!data.total) $("library").append(el("p","No investigations yet. Choose New investigation to select folders and leads."));
      for (const active of [true,false]) {
        const jobs = data.cases.filter(j => terminal.has(j.status) !== active);
        if (!jobs.length) continue;
        const section = el("section");
        section.append(el("h2",active ? "Active" : "History"));
        for (const j of jobs) {
          const row = el("p");
          row.append(link(j.roots.join(" · ") || j.id,caseUrl(active ? "Activity" : "Evidence",j.id)),
            el("span"," — " + name(j.status) + " · " + (j.counts.assessed_sources ?? j.counts.scanned) +
              (j.counts.assessed_sources == null ? " processed · " : " assessed · ") +
              j.counts.matched + " candidate files · " + new Date(j.created_at*1000).toLocaleString()));
          section.append(row);
        }
        $("library").append(section);
      }
      if (data.pending_removals?.length) {
        const pending = el("section");
        pending.append(el("h2","Pending case removal"));
        for (const removal of data.pending_removals) {
          const item = el("div");
          item.append(el("p",(removal.roots.join(" · ") || removal.case_id) +
            " · " + removal.files.length + " files awaiting removal"));
          const retry = button("Retry removal", async () => {
            retry.disabled = true;
            try {
              const result = await removeCase(removal.case_id, removal.revision);
              if (result.removed) await library();
              else notice(result.cleanup_pending.length + " files still await removal. Close open files and retry.");
            } catch { notice("Removal could not finish. Refresh Cases and retry."); }
            finally { retry.disabled = false; }
          });
          item.append(retry);
          pending.append(item);
        }
        $("library").append(pending);
      }
      $("pages").replaceChildren();
      if (offset) $("pages").append(link("Previous cases","?offset=" + Math.max(0,offset-50)));
      if (offset+50 < data.total) $("pages").append(link("More cases","?offset=" + (offset+50)));
      notice("");
    } catch { notice("Case history is unavailable."); $("library").replaceChildren(button("Retry case history",library)); }
  }
  async function activity() {
    tabs("Activity");
    let timer;
    async function poll() {
      clearTimeout(timer);
      try {
        const data = demo ? {...sample,discovery_complete:true} : await json(scan+"/progress");
        const phase = $("phase");
        const phaseLabel = data.publication_pending ? "Report publication needs attention" : name(data.status);
        if (phase.textContent !== phaseLabel) phase.textContent = phaseLabel;
        const dl = $("counts");
        dl.replaceChildren();
        const c = data.counts;
        detail(dl,data.discovery_complete ? "Observed sources" : "Discovered so far",c.total);
        if(data.unknown_subtrees) detail(dl,"Subtrees of unknown size",data.unknown_subtrees);
        detail(dl,"Processed source records",c.scanned);
        if (c.read_sources != null) detail(dl,"Sources read",c.read_sources);
        if (c.assessed_sources != null) detail(dl,"Sources with an assessment",c.assessed_sources);
        if (c.successful_passes != null) detail(dl,"Distinct targets assessed",c.assessed_targets);
        if (c.successful_passes != null) detail(dl,"Pass assessments recorded",c.successful_passes);
        detail(dl,"Candidate files",c.matched);
        detail(dl,"Source errors",c.source_errors ?? c.errored);
        for (const [k,v] of Object.entries(c)) {
          if (k.startsWith("portable_")) detail(dl,"Phone " + k.slice(9),v);
        }
        $("current").textContent = data.current_file || "";
        $("updated").textContent = "Last update " + new Date().toLocaleTimeString();
        const actions = $("actions");
        // Preserve the focused control while successive polls report the same phase.
        let group = "active";
        if (terminal.has(data.status)) group = "terminal";
        else if (data.publication_pending) group = "publication";
        else if (data.status === "cancel_requested") group = "draining";
        if (actions.dataset.group !== group) {
          actions.dataset.group = group;
          actions.replaceChildren(link("Review committed evidence",caseUrl("Evidence")));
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
        }
        notice(data.publication_pending ? "Review committed evidence while report publication is pending." : "");
        if (!terminal.has(data.status) && !data.publication_pending) timer = setTimeout(poll,1200);
      } catch (e) {
        if (e.status === 404) { notice("This case was not found."); return; }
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
    row.append(el("summary",f.display_path + " — " + (coverage ? f.read_status : matches.length+" candidate lead"+(matches.length===1?"":"s"))));
    function expand() {
      if (row.children.length > 1) return;
      const body = el("div");
      body.className = "detail";
      const dl = el("dl");
      detail(dl,"Source",f.occurrence_id || f.id);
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
      if(f.error_message) detail(dl,"Source issue",f.error_message);
      body.append(dl);
      for (const r of item.preferred) {
        const lead = el("article");
        const info = el("dl");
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
        detail(info,"Checked locator",loc.quote || (loc.kind ? JSON.stringify(loc) : "Locator unavailable"));
        lead.append(el("h2",prettyLead(r.intent_id)),el("p",r.summary),info);
        if(loc.kind==="image") lead.append(button("Show checked image",async e=>{
          const b=e.currentTarget;
          try {
            const image=el("img");
            image.alt="Image supplied for "+prettyLead(r.intent_id)+
              (loc.box ? ". Cited region " + loc.box.join(", ") : ". Whole image cited.");
            image.style.maxWidth="100%";
            const obj=URL.createObjectURL(await (await get(base+"/images/"+encodeURIComponent(loc.sha256))).blob());
            image.onload=()=>URL.revokeObjectURL(obj);
            image.src=obj;
            b.replaceWith(image);
          } catch {notice("Checked image unavailable.");}
        }));
        body.append(lead);
      }
      for(const a of item.attempts) body.append(el("p",prettyLead(a.intent_id)+" · "+a.pass_type+" · "+
        a.outcome.replaceAll("_"," ")+(a.details.reason ? " — "+a.details.reason : "")+
        (a.details.truncated ? " · partial input" : "")));
      for(const exp of item.exports) body.append(el("p",exp.error ? "Copy issue — "+exp.error : "Verified copy — "+exp.path));
      if(!demo && item.exports.some(exp=>exp.path && !exp.error)) body.append(button("Open case folder",openFolder));
      if(coverage && f.coverage) body.append(el("pre",JSON.stringify(f.coverage,null,2)));
      row.append(body);
    }
    row.addEventListener("toggle",() => {
      if(row.open) { expand(); sessionStorage.setItem(key+":selected",f.id); }
    });
    if(selected === f.id) { row.open=true; expand(); }
    return row;
  }
  async function sources(view) {
    const panel = $("review");
    const coverage = view === "Coverage";
    const form = el("form"); form.className="controls";
    const label=el("label","Find a source"); const input=el("input");
    input.type="search";
    const stateKey=key+":"+view+":"+(params.get("sha256")||"");
    let state=JSON.parse(sessionStorage.getItem(stateKey)||"{}");
    input.value=state.q || ""; label.append(input);
    const filterLabel=el("label","Show"), select=el("select");
    for(const [v,t] of [["all","All sources"],["matches","Candidate sources"],["error","Failed sources"]])
      select.add(new Option(t,v));
    select.value=state.filter||"all"; filterLabel.append(select);
    form.append(label,filterLabel);
    const makeFilter=(title, options, current)=>{
      const wrapper=el("label",title), control=el("select");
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
    const list=el("div"), pages=el("div"), summary=el("p");
    summary.setAttribute("role","status");
    summary.tabIndex=-1;
    pages.className="controls";
    panel.append(form,summary,list,pages);
    let seq=0, debounce;
    async function refresh(focusPage=false) {
      const own=++seq;
      const args=new URLSearchParams({limit:100,q:state.q||"",cursor:state.cursor||0});
      if(params.get("sha256")) args.set("sha256",params.get("sha256"));
      if(state.revision!=null) args.set("revision",state.revision);
      if(state.filter==="matches") args.set("matched","true");
      if(state.filter==="error") args.set("status","error");
      if(state.lead && state.lead!=="all") args.set("lead",state.lead==="custom" ? "" : state.lead);
      if(state.depth && state.depth!=="all") args.set("analysis_pass",state.depth);
      if(state.outcome && state.outcome!=="all") args.set("outcome",state.outcome);
      try {
        const data=demo ? {items:[sampleItem].filter(i=>i.file.display_path.toLowerCase().includes(input.value.toLowerCase()) && select.value !== "error"),
          revision:1, job:sample,next_cursor:null} : await json(base+"/sources?"+args);
        if(own!==seq) return;
        if(!loadedLeads) {
          for(const selectedLead of data.job.intent_ids || []) lead.add(new Option(prettyLead(selectedLead),selectedLead));
          if(data.job.custom_query) lead.add(new Option("Custom search","custom"));
          lead.value=state.lead || "all";
          loadedLeads=true;
        }
        state.revision=data.revision;
        sessionStorage.setItem(stateKey,JSON.stringify(state));
        const candidates = data.job.counts.matched;
        const claim = candidates===1 ? " candidate file" : " candidate files";
        summary.textContent=(data.total ?? data.items.length)+" sources in view · "+candidates+claim+" in case · "+name(data.job.status);
        const selected=sessionStorage.getItem(key+":selected");
        list.replaceChildren(...data.items.map(item=>sourceRow(item,coverage,selected)));
        if(!data.items.length) list.append(el("p","No sources found for this view."));
        pages.replaceChildren();
        if(state.history?.length) pages.append(button("Previous page",()=>{state.cursor=state.history.pop();refresh(true);}));
        if(data.next_cursor!=null) pages.append(button("Next page",()=>{(state.history??=[]).push(state.cursor||0);state.cursor=data.next_cursor;refresh(true);}));
        pages.append(button("Refresh evidence",()=>{state.cursor=0;state.history=[];delete state.revision;refresh();}));
        notice("");
        if(focusPage) summary.focus();
      } catch(e) { if(own===seq){notice(e.status===404?"Case unavailable.":"Evidence could not be loaded.");pages.replaceChildren(button("Retry evidence",refresh));} }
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
  async function report() {
    const panel=$("review");
    const preview=el("section");
    preview.setAttribute("aria-label","Report preview");
    panel.append(preview);
    async function load() {
      try {
        const text=demo?"Sample report\nOne matched source.":await (await get(scan+"/report")).text();
        const download=button("Download Markdown",()=> {
          const object=URL.createObjectURL(new Blob([text],{type:"text/markdown"}));
          const a=link("Download",object);a.download="REPORT.md";a.click();setTimeout(()=>URL.revokeObjectURL(object),1000);
        });
        preview.replaceChildren(el("pre",text),download);
        notice("");
      } catch {
        notice("Report unavailable. Committed evidence is available separately.");
        preview.replaceChildren(button("Retry report",load),link("Review evidence",caseUrl("Evidence")));
      }
    }
    await load();
    if(!demo) {
      const tools=el("section");
      tools.setAttribute("aria-label","Case retention");
      panel.append(tools);
      panel.append(button("Open case folder",openFolder));
      async function reviewRemoval() {
        try {
          const plan=await json(base+"/retention");
          const description=el("p",plan.counts.sources+" saved sources and "+plan.files.length+" owned files. Store backups are retained.");
          const actions=el("div");
          actions.className="controls";
          for(const file of plan.files) description.append(el("small",file));
          tools.replaceChildren(description,actions);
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
          else description.append(el("small","Removal becomes available when the investigation stops."));
          actions.append(button("Close preview",()=>{tools.replaceChildren(showPreview);showPreview.focus();}));
          description.tabIndex=-1;
          description.focus();
        } catch {notice("Case removal preview is unavailable.");}
      }
      const showPreview=button("Preview case removal",reviewRemoval);
      tools.append(showPreview);
    }
  }
  if(document.body.dataset.view==="cases") library();
  else if(!id) notice("Choose an investigation from Cases.");
  else if(document.body.dataset.view==="activity") activity();
  else {const view={coverage:"Coverage",report:"Report"}[url.searchParams.get("view")] || "Evidence";tabs(view);if(view==="Report") report();else sources(view);}
})();
