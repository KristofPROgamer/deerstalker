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
                run("Evidence for a completed case", "document.querySelector('a[href*=evidence]').click();true",
                    "document.querySelector('.source-row')")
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
        rows.append({"size":size,"initial_rows":initial,"query_id":ref,**measured})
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
        widths.append(geo)
    assert all(row["result_visible_ms"]<100 and row["filter_task_ms"]<100 for row in rows), rows
    return rows,widths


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
            receipt["poll_recovery"]=poll_recovery(page,base)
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
