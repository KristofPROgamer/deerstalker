"""Exercise the actual case API and native web frontend with an isolated synthetic store.

From the checkout: python tools/check_case_browser.py --server-python <app-python> --out <new-receipt-dir>
The driving interpreter needs Playwright and a Chromium or Edge installation.
"""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
SIZES = (25, 250, 2500)


def fixture_server():
    sys.path.insert(0, str(ROOT))
    import main
    from app import api
    from app.models import FileRecord, AnalysisResult, ScanJob
    from app.pipeline.orchestrator import Orchestrator
    root = Path(os.environ["APP_DATA_DIR"]).parent
    scope = root / "new"
    scope.mkdir(exist_ok=True)
    (scope / "note.txt").write_text("SYNTHETIC_MARKER", "utf8")
    (root / "home").mkdir(exist_ok=True)
    api.scanner.list_roots = lambda: [{"path": str(root / "home"), "label": "Synthetic Home", "kind": "folder"}]
    api._choose_local_folder = lambda **kwargs: str(scope)
    class Model:
        def generate_text(self, *, system, prompt, model):
            time.sleep(.2)
            return {"tags": [], "relevance_score": .9, "summary": "Marker", "reasoning": "Synthetic marker",
                    "flagged_interesting": False, "relation": "supports", "evidence": {"quote": "SYNTHETIC_MARKER"}}
    api.orchestrator = Orchestrator(client=Model())
    settings = api.settings
    store = api.orchestrator.store_for_settings(settings)
    if not store.list_cases()["total"]:
        for size in SIZES:
            job_id = f"sized-{size}"
            handle = store.for_case(job_id)
            job = ScanJob(id=job_id, roots=[job_id], intent_ids=["financial"], custom_query=None, status="scanning",
                          counts={"total":size,"scanned":0,"matched":0,"errored":0}, output_folder=str(root/"data"/"output"/job_id),
                          report_path=None, created_at=size)
            handle.create_job(job)
            with store.transaction(write=True) as conn:
                revision = handle._advance(conn)
                for i in range(size):
                    fid = f"doc-{i:05}"
                    file = FileRecord(id=fid, path=fid, display_path=fid+".txt", source_archive_id=None,
                                      ext=".txt", size_bytes=12, mime_type="text/plain", mtime=1,
                                      is_from_archive=False, status="detailed_done", read_status="read", error_message=None)
                    handle._write_source(conn, file, revision)
                    result = AnalysisResult(id=fid, file_id=fid, job_id=job_id, pass_type="detailed", intent_id="financial",
                                            tags=[], relevance_score=.9, summary="Receipt", reasoning="Fixture", affirmative=True,
                                            flagged_interesting=False, model_used="fixture", relation="supports", created_at=1,
                                            locator={"kind":"text","quote":"SYNTHETIC_MARKER","start":0,"end":16})
                    handle._insert_result(conn, result, revision)
            job.status = "complete_with_gaps" if size==25 else "done"
            handle.update_job(job)
        # Leave this case active on disk. A real desktop startup must recover it.
        handle = store.for_case("interrupted-mixed")
        job = ScanJob(id="interrupted-mixed", roots=["interrupted-mixed"], intent_ids=["financial","work_docs"], custom_query=None,
                      status="fast_pass", counts={"total":12,"scanned":0,"matched":0,"errored":0}, output_folder=str(root/"data"/"output"/"interrupted-mixed"),
                      report_path=None, created_at=5)
        handle.create_job(job)
        with store.transaction(write=True) as conn:
            rev=handle._advance(conn)
            for i in range(12):
                fid=f"mixed-{i:02}"
                file=FileRecord(id=fid,path=fid,display_path=fid+".txt",source_archive_id=None,ext=".txt",size_bytes=16,
                                mime_type="text/plain",mtime=1,is_from_archive=False,status="fast_done",
                                read_status="read",error_message=None)
                handle._write_source(conn,file,rev)
                for lead in (("financial","work_docs") if i==0 else ("financial",)):
                    result=AnalysisResult(id=fid+"-"+lead,file_id=fid,job_id=job.id,pass_type="fast",intent_id=lead,
                        tags=[],relevance_score=1.0 if i==0 else 0.0,summary="Synthetic",reasoning="Fixture",
                        affirmative=i==0,flagged_interesting=False,model_used="fixture",relation="supports" if i==0 else "absent",
                        created_at=1,locator={"kind":"text","quote":"SYNTHETIC_MARKER"} if i==0 else {})
                    handle._insert_result(conn,result,rev)
        handle.record_attempt("mixed-00","financial","detailed","provider_failure",{"reason":"fixture offline"})
    if "--native" in sys.argv:
        return native_views()
    server, thread = main.start_backend(settings)
    if not main.wait_for_backend(settings.app_port): raise RuntimeError("Owned fixture API was unavailable")
    # Private pipe, never copied to the receipt.
    print(json.dumps({"port": settings.app_port, "token": main._sessions[settings.app_port].token}), flush=True)
    sys.stdin.readline()
    main.stop_backend(server, thread)


def native_views():
    import ctypes
    import threading
    import main
    import webview
    create = webview.create_window
    first = threading.Event()
    receipt = {"elevated": bool(ctypes.windll.shell32.IsUserAnAdmin()), "steps": []}

    def instrument(*args, **kwargs):
        win = create(*args, hidden=True, **kwargs)
        def loaded():
            if first.is_set():
                return
            first.set()
            def wait(predicate):
                deadline = time.monotonic() + 14
                while time.monotonic() < deadline:
                    try:
                        if win.evaluate_js("Boolean("+predicate+")"):
                            return
                    except Exception:
                        pass
                    time.sleep(.08)
                raise AssertionError("Native view condition failed: "+predicate)
            def run(step, script, condition):
                if script: win.evaluate_js(script)
                wait(condition)
                receipt["steps"].append(step)
            try:
                run("Case history", "", "document.querySelector('#library a')")
                run("New investigation", "location.assign('index.html');true",
                    "document.querySelector('#destination option[value=local]')")
                run("One folder selected", "document.querySelector('#choose-root-button').click();true",
                    "document.querySelectorAll('input[name=roots]:checked').length===1")
                win.evaluate_js("""document.querySelector('[data-intent-id=financial]').click();
                    let d=document.getElementById('destination');d.value='local';d.dispatchEvent(new Event('input',{bubbles:true}));true""")
                run("Completed local case", "document.getElementById('begin-button').click();true",
                    "document.getElementById('phase')?.innerText==='Complete'")
                case_id = win.evaluate_js("new URLSearchParams(location.search).get('job_id')")
                assert case_id and case_id != "demo-case"
                run("Evidence for a completed case", "document.querySelector('#views a[href*=evidence]').click();true",
                    "new URLSearchParams(location.search).get('job_id')===" + json.dumps(case_id)
                    + " && document.querySelector('.source-row')")
                run("Second investigation", "location.assign('index.html');true", "document.querySelector('[data-intent-id=financial]')")
                run("Second scope", "document.getElementById('choose-root-button').click();true",
                    "document.querySelectorAll('input[name=roots]:checked').length===1")
                win.evaluate_js("""document.querySelector('[data-intent-id=financial]').click();
                    document.getElementById('custom-query').value='Second independent marker';
                    let sel=document.getElementById('destination');sel.value='local';sel.dispatchEvent(new Event('input',{bubbles:true}));true""")
                run("Cancel active job", "document.getElementById('begin-button').click();true",
                    "[...document.querySelectorAll('#actions button')].some(b=>b.textContent.includes('Cancel'))")
                run("Cancelled partial review", "[...document.querySelectorAll('#actions button')].find(b=>b.textContent.includes('Cancel')).click();true",
                    "document.getElementById('phase')?.innerText==='Cancelled'")
                run("Partial case", "location.assign('results.html?job_id=sized-25');true",
                    "document.querySelectorAll('.source-row').length===25")
                run("Report failure", "document.querySelector('a[href*=report]').click();true",
                    "document.querySelector('#notice')?.innerText.includes('Report unavailable')")
                run("Offline recovery", """sessionStorage.setItem('test_backup',sessionStorage.getItem('deerstalker.desktop-session'));
                    sessionStorage.removeItem('deerstalker.desktop-session');location.assign('cases.html');true""",
                    "document.querySelector('#notice')?.innerText.includes('unavailable')")
                run("Retry case history", """sessionStorage.setItem('deerstalker.desktop-session',sessionStorage.getItem('test_backup'));
                    sessionStorage.removeItem('test_backup');document.querySelector('#library button').click();true""",
                    "document.querySelector('#library a')")
            except Exception as exc:
                receipt["error"] = str(exc)
            finally:
                win.destroy()
        win.events.loaded += loaded
        return win
    webview.create_window = instrument
    main.run()
    out = Path(sys.argv[sys.argv.index("--out")+1]);out.mkdir(exist_ok=True,parents=True)
    (out/"native-views.json").write_text(json.dumps(receipt,indent=2),"utf8")
    assert not receipt.get("error"),receipt



@contextmanager
def serve(python, root):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        port = sock.getsockname()[1]
    env = dict(os.environ, APP_DATA_DIR=str(root/"data"), APP_PORT=str(port), PYTHON_DOTENV_DISABLED="1",
               GOOGLE_API_KEYS="FIXTURE_KEY", OLLAMA_API_KEYS="", OLLAMA_HOST="http://127.0.0.1:11434")
    child = subprocess.Popen([python, __file__, "--serve"], cwd=ROOT, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True, encoding="utf8", errors="replace")
    try:
        # Logs preceding readiness contain no request body. Only parse the private credential in memory.
        for line in child.stdout:
            if line.startswith('{"port":'):
                metadata = json.loads(line)
                break
        else:
            raise RuntimeError("Fixture startup failed: " + child.stderr.read()[-1200:])
        yield "http://127.0.0.1:"+str(metadata["port"]), metadata["token"]
    finally:
        try:
            child.communicate("\n", timeout=15)
        except subprocess.TimeoutExpired:
            child.kill()
            child.communicate()


def setup_cases(page, base, out):
    failures = []
    for resource, element in [("health","service"),("roots","roots"),("intents","intents"),
                              ("portable-stage-settings","staging"),("destinations","destinations")]:
        pattern = "**/api/" + resource
        page.route(pattern, lambda route: route.fulfill(status=503, content_type="application/json", body='{"detail":"fixture outage"}'))
        page.goto(base+"/index.html")
        retry = page.locator("#"+element+"-status button")
        retry.wait_for()
        assert "demo=" not in page.url
        if resource=="health":
            page.screenshot(path=str(out/"setup-offline.png"))
            assert page.locator("#begin-button").is_disabled()
        page.unroute(pattern)
        retry.click()
        retry.wait_for(state="detached")
        failures.append(resource)
    posted = []
    def capture(req):
        if req.method=="POST" and urlsplit(req.url).path=="/api/scan":
            posted.append(req.post_data_json)
    page.on("request",capture)
    for both in (False, True):
        page.goto(base+"/index.html")
        page.locator("input[name=roots]").first.wait_for()
        assert page.locator("input[name=roots]:checked").count()==0
        if both: page.locator("input[name=roots]").first.check()
        page.locator("#choose-root-button").click()
        page.wait_for_function("n=>document.querySelectorAll('input[name=roots]:checked').length===n",arg=2 if both else 1)
        page.locator("[data-intent-id=financial]").click()
        page.locator("#custom-query").fill("SYNTHETIC_MARKER")
        page.locator("#destination").select_option("local")
        assert page.locator("#review-leads li").count()==2
        page.locator("#begin-button").click()
        try:
            page.wait_for_url(lambda url: urlsplit(url).path.endswith("/progress.html") and "job_id" in url, timeout=8000)
        except Exception as exc:
            detail=page.locator("#form-alert").inner_text() if page.locator("#form-alert").count() else page.locator("h1").inner_text()
            raise RuntimeError(f"Scan submission did not reach Activity: {detail}") from exc
        if not both:
            page.locator("#phase").get_by_text("Complete",exact=True).wait_for(timeout=15000)
        else:
            cancel=page.get_by_role("button",name="Cancel investigation")
            cancel.click()
            page.wait_for_function("document.querySelector('#phase').textContent==='Cancelled'")
            assert not page.get_by_role("button",name="Cancel investigation").count()
            page.get_by_role("link",name="Review committed evidence").click()
            page.wait_for_url("**/results.html?*")
    assert [[Path(v).name for v in req["roots"]] for req in posted] == [["new"],["new","home"]]
    return {"selected_roots":[[Path(v).name for v in req["roots"]] for req in posted],
            "independent_leads":2,"resource_retries":failures,"submitted_destinations":[r["destination"] for r in posted],
            "cancelled_case":parse_qs(urlsplit(page.url).query)["job_id"][0]}


def poll_recovery(page, base):
    job="poll-fixture"
    pattern=f"**/api/scan/{job}/progress"
    calls=[]
    def progress(route):
        calls.append(1)
        if len(calls)==2:
            route.fulfill(status=503,content_type="application/json",body='{"detail":"fixture dropout"}')
        else:
            route.fulfill(json={"job_id":job,"status":"fast_pass" if len(calls)==1 else "done",
                   "counts":{"total":12,"scanned":4 if len(calls)==1 else 12,"matched":1,"errored":0}})
    page.route(pattern,progress)
    page.goto(base+f"/progress.html?job_id={job}")
    page.wait_for_function("document.querySelector('#phase').innerText==='Fast analysis'")
    page.wait_for_function("document.querySelector('#notice').innerText.includes('Connection lost')")
    assert "4" in page.locator("#counts dd").all_inner_texts()
    page.wait_for_function("document.querySelector('#phase').innerText==='Complete'")
    assert "12" in page.locator("#counts dd").all_inner_texts()
    assert not page.get_by_role("button",name="Cancel investigation").count()
    page.unroute(pattern)
    page.goto(base+"/progress.html?job_id=unknown-case")
    page.wait_for_function("document.querySelector('#notice').innerText.includes('not found')")
    return {"recovered_after_one_503":True,"retained_examined":4,"recovered_examined":12,"distinct_404":True}


def review_pages(page, base, out):
    rows = []
    for size in SIZES:
        page.goto(base+f"/results.html?job_id=sized-{size}")
        source = page.locator(".source-row")
        source.first.wait_for()
        initial=source.count()
        assert initial==min(size,100)
        seen=[]
        while True:
            batch=source.evaluate_all("rows=>rows.map(r=>r.dataset.sourceId)")
            seen.extend(batch)
            next_page=page.get_by_role("button",name="Next page")
            if not next_page.count():
                break
            next_page.click()
            page.wait_for_function("previous=>document.querySelector('.source-row').dataset.sourceId!==previous",arg=batch[0])
        assert seen==[f"doc-{i:05}" for i in range(size)]
        measured = page.evaluate("""async ({size}) => {
          const field=document.querySelector('input[type=search]'), id='doc-'+String(size-1).padStart(5,'0');
          const start=performance.now();
          const measured=new Promise((resolve,reject)=>{
            const timer=setTimeout(()=>{observer.disconnect();reject(Error('filter timed out'))},4000);
            const observer=new MutationObserver(()=>{
              const rows=document.querySelectorAll('.source-row');
              if(rows.length===1 && rows[0].dataset.sourceId===id){
                rows[0].getBoundingClientRect(); clearTimeout(timer);observer.disconnect(); resolve(performance.now()-start);
              }
            });observer.observe(document.querySelector('#review'),{subtree:true,childList:true});
          });
          field.value=id;field.dispatchEvent(new Event('input',{bubbles:true}));
          return {filter_task_ms:performance.now()-start,result_visible_ms:await measured};
        }""", {"size":size})
        ref=f"doc-{size-1:05}"
        assert source.first.get_attribute("data-source-id")==ref
        source.first.locator("summary").focus()
        page.keyboard.press("Enter")
        page.wait_for_function("document.querySelector('details').open")
        source.first.get_by_text("SYNTHETIC_MARKER",exact=True).wait_for()
        page.get_by_role("link",name="Coverage",exact=True).click()
        page.locator(".source-row").first.wait_for()
        page.get_by_role("link",name="Evidence",exact=True).click()
        page.wait_for_function("document.querySelectorAll('.source-row').length===1 && document.querySelector('.source-row').open")
        rows.append({"size":size,"initial_rows":initial,"ids_reconciled":len(seen),"query_id":ref,**measured})
    page.get_by_role("link",name="Report",exact=True).click()
    page.get_by_role("button",name="Retry report").wait_for()
    page.screenshot(path=str(out/"report-unavailable.png"))
    page.get_by_role("link",name="Review evidence").click()
    page.locator(".source-row").first.wait_for()
    widths = []
    for width in (320,390,900,1280):
        page.set_viewport_size({"width":width,"height":800})
        geo=page.evaluate("""() => ({width:innerWidth, scroll:document.documentElement.scrollWidth,
          targets:[...document.querySelectorAll('button,a,input,select,summary')].filter(e=>e.getClientRects().length && !e.classList.contains('skip'))
          .map(e=>{const r=e.getBoundingClientRect();return [e.tagName,r.width,r.height]})})""")
        assert geo["scroll"] <=width
        form = page.locator("#review form.controls")
        controls = form.locator("input,select")
        pane = form.bounding_box()
        controls.first.focus()
        for index in range(controls.count()):
            control = controls.nth(index)
            assert control.evaluate("element=>element===document.activeElement")
            bounds = control.bounding_box()
            assert pane["x"] <= bounds["x"] and bounds["x"] + bounds["width"] <= pane["x"] + pane["width"] + 1
            page.keyboard.press("Tab")
        assert page.locator("summary:focus").count()==1
        geo["toolbar_keyboard_controls"] = controls.count()
        widths.append(geo)
    assert all(row["result_visible_ms"]<100 and row["filter_task_ms"]<100 for row in rows), rows
    return rows,widths


def mixed_case(page,base,out):
    page.goto(base+"/results.html?job_id=interrupted-mixed")
    page.wait_for_function("document.querySelectorAll('.source-row').length===12")
    assert "1 candidate file in case" in page.locator("#review [role=status]").inner_text()
    row=page.locator('.source-row[data-source-id="mixed-00"]')
    assert "2 candidate leads" in row.locator("summary").inner_text()
    row.locator("summary").click()
    row.get_by_text("fixture offline",exact=False).wait_for()
    assert "SYNTHETIC_MARKER" in row.inner_text() and "fixture" in row.inner_text()
    page.get_by_role("link",name="Report",exact=True).click()
    page.get_by_role("button",name="Retry report").wait_for()
    page.get_by_role("link",name="Review evidence").click()
    page.wait_for_function("document.querySelectorAll('.source-row').length===12")
    return {"case":"interrupted-mixed","status":"interrupted","rows":12,"matched_sources":1,"matching_leads":2,
            "visible_attempt_error":"fixture offline","report":"missing","source_reopened":True}


def accessible_views(page,base):
    import io
    import re
    from PIL import Image
    def contrast(selector):
        item=page.locator(selector).first
        color=item.evaluate("e=>getComputedStyle(e).color")
        foreground=[int(v) for v in re.findall(r"\d+",color)[:3]]
        before=item.evaluate("e=>e.style.color")
        item.evaluate("e=>e.style.color='transparent'")
        try:
            shot=Image.open(io.BytesIO(item.screenshot())).convert("RGB")
            background=shot.getpixel((shot.width//2,shot.height//2))
        finally:
            item.evaluate("(e,color)=>e.style.color=color",before)
        def luminance(rgb):
            values=[channel/255 for channel in rgb]
            return sum(k*(v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4)
                       for k,v in zip((.2126,.7152,.0722),values))
        low,high=sorted([luminance(foreground),luminance(background)])
        ratio=(high+.05)/(low+.05)
        assert ratio>=4.5,(selector,color,background,ratio)
        return round(ratio,2)

    page.set_viewport_size({"width":1280,"height":800})
    page.goto(base+"/index.html")
    page.locator("#destination").select_option("local")
    page.locator("#begin-button").click()
    page.locator("#form-alert").wait_for()
    ratios={selector:contrast(selector) for selector in ("#form-alert",".case-rail .eyebrow",".root-label",
                                                          ".intent-description","#review-destination")}
    assert page.get_by_role("alert").is_visible()
    setup_reflow={}
    for width in (320,390,900,1280):
        page.set_viewport_size({"width":width,"height":800})
        geo=page.evaluate("""() => {
          const begin=document.getElementById('begin-button'), custom=document.getElementById('custom-query');
          const boxes=[...document.querySelectorAll('button,a,input,select,textarea')].filter(e=>e.getClientRects().length).map(e=>{
            const b=(e.type==='checkbox'?e.closest('label'):e).getBoundingClientRect();return {w:b.width,h:b.height,tag:e.id||e.tagName};
          });
          return {width:innerWidth, scroll:document.documentElement.scrollWidth,
            summary_follows_fields:begin.getBoundingClientRect().top>=custom.getBoundingClientRect().top,
            small:boxes.filter(b=>b.w<24 || b.h<24)};
        }""")
        assert geo["scroll"]<=width and not geo["small"],(width,geo)
        if width<=390: assert geo["summary_follows_fields"]
        setup_reflow[width]=geo
    page.locator("#choose-root-button").focus()
    page.keyboard.press("Tab")
    assert page.evaluate("document.activeElement.matches('input[name=roots]') && document.activeElement.matches(':focus-visible')")
    page.goto(base+"/progress.html?job_id=sized-25")
    page.wait_for_function("document.getElementById('phase').textContent==='Complete with gaps'")
    ratios["#phase"]=contrast("#phase")
    assert page.get_by_role("heading",name="Complete with gaps").is_visible()
    assert page.locator("#notice").get_attribute("aria-live")=="polite"
    return {"text_contrast":ratios,"setup_reflow":setup_reflow,"keyboard_focus_visible":True,
            "status_live_region":"polite","setup_validation_role":"alert"}


def publication_attention(page,base):
    status = {"status":"exporting", "publication_pending":True, "discovery_complete":True,
              "counts":{"total":2, "scanned":2, "matched":1, "errored":0, "assessed_sources":1,
                        "assessed_targets":1, "successful_passes":2, "read_sources":2}}
    def progress(route):
        route.fulfill(json=status)
    def retry(route):
        status.update(status="done", publication_pending=False)
        route.fulfill(json=status)
    page.route("**/api/scan/sized-25/progress",progress)
    page.route("**/api/scan/sized-25/retry-publication",retry)
    try:
        page.goto(base+"/progress.html?job_id=sized-25")
        page.get_by_role("heading",name="Report publication needs attention").wait_for()
        assert page.get_by_role("button",name="Cancel investigation").count()==0
        page.get_by_role("button",name="Retry report publication").click()
        page.get_by_role("heading",name="Complete",exact=True).wait_for()
        assert page.get_by_role("button",name="Retry report publication").count()==0
        return {"pending_notice":True,"cancel_hidden":True,"retry_completed":True}
    finally:
        page.unroute("**/api/scan/sized-25/progress",progress)
        page.unroute("**/api/scan/sized-25/retry-publication",retry)


def drive(args):
    from playwright.sync_api import sync_playwright
    out=Path(args.out).resolve()
    out.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory() as working, sync_playwright() as pw:
        browser = (pw.chromium.launch(executable_path=args.browser,headless=True) if args.browser
                   else pw.chromium.launch(channel="msedge",headless=True))
        page = browser.new_page(viewport={"width":1280,"height":800})
        page.set_default_timeout(10000)
        receipt={"browser":browser.version}
        root = Path(working)
        with serve(args.server_python,root) as (base,token):
            page.goto(base+"/cases.html#session="+token)
            page.get_by_role("link",name="sized-2500").wait_for()
            receipt["setup"]=setup_cases(page,base,out)
            receipt["accessibility"]=accessible_views(page,base)
            receipt["mixed"]=mixed_case(page,base,out)
            receipt["poll_recovery"]=poll_recovery(page,base)
            receipt["publication_attention"]=publication_attention(page,base)
            receipt["review"],receipt["viewports"]=review_pages(page,base,out)
        with serve(args.server_python,root) as (base,token):
            page.goto(base+"/cases.html#session="+token)
            page.get_by_role("link",name="sized-25",exact=True).click()
            page.locator(".source-row").first.wait_for()
            page.screenshot(path=str(out/"reopened-after-restart.png"))
            receipt["reopened_case"]="sized-25"
            page.emulate_media(forced_colors="active",reduced_motion="reduce")
            assert page.evaluate("matchMedia('(forced-colors:active)').matches && matchMedia('(prefers-reduced-motion: reduce)').matches")
            page.add_style_tag(content="html{zoom:2}")
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        browser.close()
        (out/"case-browser.json").write_text(json.dumps(receipt,indent=2),"utf8")


if __name__=="__main__":
    if "--native" in sys.argv:
        with tempfile.TemporaryDirectory() as working:
            with socket.socket() as sock:
                sock.bind(("127.0.0.1",0))
                port=sock.getsockname()[1]
            os.environ.update(APP_DATA_DIR=str(Path(working)/"data"),APP_PORT=str(port),PYTHON_DOTENV_DISABLED="1",
                              GOOGLE_API_KEYS="FIXTURE_KEY",OLLAMA_API_KEYS="",OLLAMA_HOST="http://127.0.0.1:11434")
            try:
                fixture_server()
            finally:
                import logging
                for handler in logging.getLogger("deerstalker").handlers:
                    handler.close()
    elif "--serve" in sys.argv:
        fixture_server()
    else:
        parser=argparse.ArgumentParser()
        parser.add_argument("--out",required=True)
        parser.add_argument("--server-python",required=True)
        parser.add_argument("--browser",help="Installed Chromium/Edge executable")
        drive(parser.parse_args())
