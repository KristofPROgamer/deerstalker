(() => {
  "use strict";
  const paths = {
    archive: "M3 5h18v4H3z M5 9v11h14V9 M9 13h6",
    folder: "M3 7V5a1 1 0 0 1 1-1h5l2 3h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7Z",
    file: "M6 3h8l4 4v14H6z M14 3v5h4 M9 12h6 M9 16h6",
    search: "M16.5 16.5 21 21 M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 0 1 15 0Z",
    plus: "M12 5v14 M5 12h14",
    book: "M3 5c4-1.5 6-1 9 1 3-2 5-2.5 9-1v14c-4-1.5-6-1-9 1-3-2-5-2.5-9-1z M12 6v14",
    desktop: "M3 4h18v13H3z M12 17v4 M8 21h8",
    network: "M9 3h6v5H9z M12 8v4 M5 16v-4h14v4 M2 16h6v5H2z M16 16h6v5h-6z",
    menu: "M4 6h16 M4 12h16 M4 18h16",
    close: "m6 6 12 12 M18 6 6 18",
    check: "m4 12 5 5L20 6",
    activity: "M2 12h5l3-7 4 14 3-7h5",
    layers: "m12 3 10 5-10 5L2 8z M3 12l9 5 9-5 M3 16l9 5 9-5",
    list: "M9 6h12 M9 12h12 M9 18h12 M3 6h1 M3 12h1 M3 18h1",
    target: "M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z M17 12a5 5 0 1 1-10 0 5 5 0 0 1 10 0Z M12 12h.01",
    "arrow-right": "M4 12h15m-6-6 6 6-6 6",
    "chevron-right": "m9 5 7 7-7 7",
    "chevron-down": "m5 9 7 7 7-7",
    "external-link": "M14 3h7v7 M21 3l-10 10 M11 5H5v15h15v-7",
    "alert-circle": "M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z M12 7v6 M12 16v.2",
    clock: "M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z M12 6v6l4 2",
    refresh: "M20 5v6h-6 M4 19v-6h6 M5 8a8 8 0 0 1 13-3l2 3 M4 16l2 3a8 8 0 0 0 13-3",
    download: "M12 3v12m-5-5 5 5 5-5 M4 16v5h16v-5",
    drive: "m3 13 3-8h12l3 8v6H3z M3 13h18 M16 16h2",
    phone: "M7 2h10a1 1 0 0 1 1 1v18a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V3a1 1 0 0 1 1-1Z M10 18h4",
    settings: "M4 6h7m4 0h5 M4 12h2m4 0h10 M4 18h10m4 0h2 M11 3v6 M6 9v6 M14 15v6",
    lock: "M5 10h14v11H5z M8 10V7a4 4 0 1 1 8 0v3 M12 14v3",
    image: "M3 4h18v16H3z m1 15 5-6 3 3 4-5 5 6 M8 9h.01",
    copy: "M8 8h13v13H8z M16 5V3H3v13h2",
    briefcase: "M3 7h18v13H3z M8 7V4h8v3 M3 12q9 5 18 0",
    wallet: "M20 8H4V5l14-2v5 M4 8v12h17V8z M21 12h-6v4h6",
    key: "M15 3a6 6 0 0 0-5.5 8.5L3 18v3h4v-3h3v-3l2-1a6 6 0 1 0 3-11Z M16 7h.1",
    users: "M15 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0Z M3 21v-2a7 7 0 0 1 14 0v2 M18 5a4 4 0 0 1 0 7 M19 15q3 1 3 6",
    scale: "M12 3v17 M7 21h10 M3 7l9-2 9 2 M5 7l-3 7h6z M19 7l-3 7h6z",
    "id-card": "M2 5h20v14H2z M12 9h6 M12 13h5 M8 10a1 1 0 1 1-2 0 1 1 0 1 1 2 0Z M4 16q3-5 6 0",
    help: "M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z M9.5 9a2.5 2.5 0 0 1 5 0c0 2-2.5 2-2.5 4 M12 16v.2",
    compass: "M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z M16 8l-3 5-5 3 3-5z",
    grid: "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
    scan: "M8 3H3v5 M16 3h5v5 M3 16v5h5 M21 16v5h-5 M16.5 16.5 19 19 M16 11a5 5 0 1 1-10 0 5 5 0 0 1 10 0Z"
  };
  function icon(name) {
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("class", "icon");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("aria-hidden", "true");
    svg.setAttribute("focusable", "false");
    const path = document.createElementNS(ns, "path");
    path.setAttribute("d", paths[name] || paths.file);
    svg.append(path);
    return svg;
  }
  window.Desk = { icon };
  const nav = document.querySelector("[data-shell-nav]");
  const bar = document.querySelector("[data-shell-bar]");
  if (!nav || !bar) return;
  const view = document.body.dataset.view;
  const isLibrary = view === "cases";
  const isSetup = view === "setup";
  const query = new URLSearchParams(location.search);
  const sample = query.get("job_id") === "demo-case" && query.get("demo") === "1";
  const sampleUrl = "results.html?job_id=demo-case&demo=1&view=evidence";
  const viewLabel = {coverage:"Coverage", report:"Report"}[query.get("view")] || "Evidence";
  const section = isLibrary ? "Case library" : isSetup ? "New investigation" : view === "activity" ? "Activity" : viewLabel;
  const node = (tag, cls, text) => Object.assign(document.createElement(tag), {className:cls, textContent:text || ""});
  const brand = node("a","desk-brand");
  brand.href = "cases.html";
  brand.setAttribute("aria-label","Deerstalker home");
  const brandMark = node("span","desk-mark");
  brandMark.append(icon("scan"));
  brand.append(brandMark, node("span","brand-word","Deerstalker"));
  const menu = node("button","menu-toggle");
  menu.type = "button";
  menu.setAttribute("aria-label","Workspace navigation");
  menu.setAttribute("aria-expanded","false");
  menu.setAttribute("aria-controls","desk-navigation");
  menu.append(icon("menu"));
  const brandRow = node("div","brand-row");
  brandRow.append(brand, menu);
  const navBody = node("div","desk-nav-body");
  navBody.id = "desk-navigation";
  const links = node("nav","desk-links");
  links.setAttribute("aria-label","Workspace");
  function navLink(label, href, glyph, active) {
    const a = node("a","desk-nav-item");
    a.href = href;
    a.title = label;
    if (active) a.setAttribute("aria-current","page");
    a.append(icon(glyph),node("span","nav-label",label));
    return a;
  }
  links.append(node("p","nav-group-title","Workspace"), navLink("Case library","cases.html","archive",isLibrary),
    navLink("New investigation","index.html","plus",isSetup));
  const agents = node("button","desk-nav-item");
  agents.type = "button";
  agents.id = "show-agents";
  agents.title = "Agents";
  agents.setAttribute("aria-haspopup","dialog");
  agents.append(icon("network"), node("span","nav-label","Agents"));
  links.append(agents);
  const reference = node("div","desk-links desk-reference");
  const guideButton = node("button","desk-nav-item");
  guideButton.type = "button";
  guideButton.title = "Workspace guide";
  guideButton.append(icon("book"),node("span","nav-label","Workspace guide"));
  reference.append(node("p","nav-group-title","Reference"),navLink("Sample case",sampleUrl,"compass",sample),guideButton);
  const foot = node("div","desk-foot");
  foot.append(icon("desktop"),node("span","nav-label","Desktop workspace"));
  navBody.append(links,reference,foot);
  nav.append(brandRow,navBody);
  function setMenu(open) {
    menu.setAttribute("aria-expanded",String(open));
    nav.classList.toggle("menu-open",open);
    menu.replaceChildren(icon(open ? "close" : "menu"));
  }
  menu.addEventListener("click",()=>setMenu(menu.getAttribute("aria-expanded") !== "true"));
  document.addEventListener("keydown",e=>{
    if (e.key === "Escape" && nav.classList.contains("menu-open") && !document.querySelector("dialog[open]")) {
      setMenu(false);
      menu.focus();
    }
  });
  const crumbs = node("div","desk-crumbs");
  crumbs.append(icon("grid"), node("span","crumb-root","Workspace"), icon("chevron-right"));
  if (!isLibrary && !isSetup) {
    const library = node("a","crumb-link","Cases");
    library.href = "cases.html";
    crumbs.append(library,icon("chevron-right"));
  }
  crumbs.append(node("span","crumb-current",section));
  const local = node("span","desktop-label","Local desktop");
  bar.append(crumbs,local);
  document.querySelectorAll("[data-icon]").forEach(host=>host.append(icon(host.dataset.icon)));

  const guide = node("dialog","desk-guide");
  guide.setAttribute("aria-labelledby","desk-guide-title");
  const head = node("div","guide-head");
  const title = node("h2","","Workspace guide");
  title.id = "desk-guide-title";
  const close = node("button","guide-close");
  close.type = "button";
  close.setAttribute("aria-label","Close guide");
  close.append(icon("close"));
  head.append(title,close);
  guide.append(head);
  for (const [glyph, heading, body] of [
    ["folder","Choose your scope","In New investigation, select folders or drives, choose at least one lead, and review where the analysis will run. Each lead is checked independently."],
    ["search","Check a candidate","Open Evidence and expand a source. Compare the model’s assessment with its cited passage or image before drawing a conclusion."],
    ["layers","Account for gaps","Open Coverage to see read status and individual attempts. Filter by outcome to find files that were unreadable, unsupported, or only partly assessed."],
    ["file","Keep the report","Open Report to read or download the Markdown report. Open the case folder to find its structured results and retained copies."]
  ]) {
    const entry = node("section","guide-entry"), copy = node("div","");
    copy.append(node("h3","",heading),node("p","",body));
    entry.append(icon(glyph),copy);
    guide.append(entry);
  }
  document.body.append(guide);
  guideButton.addEventListener("click",()=>guide.showModal());
  close.addEventListener("click",()=>guide.close());
  guide.addEventListener("click",event=>{ if (event.target === guide && !event.target.closest(".guide-entry,.guide-head")) {
    const r = guide.getBoundingClientRect();
    if (event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event.clientY > r.bottom) guide.close();
  } });
})();
