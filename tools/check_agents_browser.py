"""Exercise the agent UI with Playwright, a fresh --out directory and optional --integration.

The default test simulates the desktop API. The integration test adds a disposable
real desktop API, loopback wire/worker/router services and simulated model responses.
Neither test uses Ollama, a public tunnel, private cases or a cloud account.
"""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright, expect


FRONTEND = Path(__file__).resolve().parents[1] / "frontend"
ORIGIN = "https://deerstalker.test"


def run(page, out):
    pairing = {"connected": False, "available": True, "workers": [], "active_cases": 0}
    workers = [dict(id=str(n) * 32, name=f"GPU {n}", gpu="Tesla T4", model="gemma3:4b",
                    digest="7a" * 32, ready=n != 3, busy=n == 2, vision=True, context=8192,
                    completed=n*10, errors=0, elapsed_ms=1200, bytes_sent=1234567)
               for n in range(1, 4)]
    workers[2].update(model="", digest="", context=0, gpu="", completed=0, bytes_sent=0, elapsed_ms=0)
    received, mutations, errors, external = [], [], [], []
    progress = {"status": "fast_pass", "roots": ["Synthetic folder"], "created_at": 1,
                "counts": {"total": 80, "scanned": 25, "matched": 1, "errored": 0, "assessed_sources": 23}}

    def handle(route):
        req = route.request
        path = urlsplit(req.url).path
        if not req.url.startswith(ORIGIN + "/"):
            external.append(req.url)
            return route.abort()
        if not path.startswith("/api/"):
            file = (FRONTEND / path.lstrip("/")).resolve()
            if file.is_relative_to(FRONTEND) and file.is_file():
                return route.fulfill(path=file)
            return route.fulfill(status=404)
        if req.method == "POST":
            mutations.append(path)
        fixtures = {
            "/api/health": {"ready": True},
            "/api/roots": {"roots": [{"path":"Synthetic folder","kind":"folder"}]},
            "/api/intents": {"intents": [{"id":"work_docs","label":"Work documents","description":"Example"}]},
            "/api/portable-stage-settings": {"directory":"Synthetic","batch_gib":5},
            "/api/scan/mock/progress": progress,
        }
        if path in fixtures:
            return route.fulfill(json=fixtures[path])
        if path == "/api/destinations":
            choices = ["local"] + (["agents","hybrid"] if pairing["connected"] else [])
            pool = dict(pool_id=pairing.get("id"), agents=json.dumps([w for w in pairing["workers"] if w["ready"]]))
            return route.fulfill(json={"destinations":[dict(destination=dest, recipient=dest,
                fast_model="gemma3:4b", detailed_model="gemma3:4b", **(pool if dest!="local" else {})) for dest in choices]})
        if path == "/api/scan":
            received.append(req.post_data_json)
            return route.fulfill(json={"job_id":"mock"})
        if path == "/api/agents/connect":
            code = req.post_data_json["code"]
            if code != "synthetic-invitation":
                return route.fulfill(json={"detail":"Rejected " + code}, status=400)
            pairing.update(connected=True, id="first", name="Field router", workers=workers, retries=1,
                           bytes_sent=2345678, queued=4)
        elif path == "/api/agents/refresh":
            if mutations.count(path) == 1:
                return route.fulfill(status=503, content_type="text/plain", body="Synthetic outage")
            pairing.update(id="replacement", workers=[*workers, dict(workers[0], id="new", name="<img src=x>")])
        elif path == "/api/agents/disconnect":
            pairing.update(connected=False, workers=[], id="")
        elif path != "/api/agents":
            return route.fulfill(status=404)
        return route.fulfill(json=pairing)

    page.route("**/*", handle)
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.set_default_timeout(5000)
    item = page.locator

    def setup():
        page.goto(ORIGIN + "/index.html")
        item('input[name="roots"]').check()
        item("#custom-query").fill("Synthetic lead")
        expect(item("#destination")).to_have_value("local")

    def layout(name):
        for width in (320,390,900,1280):
            page.set_viewport_size({"width":width, "height":860})
            assert page.evaluate("""() => document.documentElement.scrollWidth <= innerWidth &&
                [...document.querySelectorAll('dialog[open],.agent-tree')].every(e=>e.scrollWidth<=e.clientWidth)"""), (name,width)
            if width in (320,1280):
                page.screenshot(path=out / f"{name}-{width}.png")

    setup()
    assert not mutations
    item("#show-agents").click()
    expect(item("#router-code")).to_be_visible()
    instructions = item("#pair-form .agent-how")
    notebooks = [name for name in instructions.locator("code").all_text_contents() if name.endswith(".ipynb")]
    assert notebooks == ["DEERSTALKER_AGENT_COLAB.ipynb", "DEERSTALKER_ROUTER_COLAB.ipynb"]
    for name in notebooks:
        assert (FRONTEND.parent / name).is_file(), name
    for text in ("NGROK_AUTHTOKEN", "GPU runtime", "CPU runtime"):
        expect(instructions).to_contain_text(text)
    layout("pair")
    item("#router-code").fill("rejected-invitation")
    item("#pair-agents").click()
    expect(item("#agents-note")).to_have_attribute("data-error","true")
    assert "rejected-invitation" not in item("body").inner_text()
    expect(item("#router-code")).to_have_value("")
    item("#router-code").fill("synthetic-invitation")
    item("#router-code").press("Enter")
    expect(item("#router-workers details")).to_have_count(3)
    expect(item("#router-usage")).to_contain_text("Colab agents + this computer")
    expect(item("#router-workers details").last).to_contain_text("Check the worker notebook")
    item("#router-workers summary").first.click()
    layout("connected")
    page.keyboard.press("Escape")
    expect(item("#show-agents")).to_be_focused()
    expect(item("#destination")).to_have_value("local")
    item("#begin-button").click()
    page.wait_for_url("**/progress.html*")
    expect(item("#agent-activity")).to_be_hidden()
    assert received[0]["destination"] == "local" and "pool_id" not in received[0]

    setup()
    expect(item("#manage-agents")).to_have_text("Manage agents")
    item("#destination").select_option("agents")
    expect(item("#agent-approval")).to_be_visible()
    expect(item("#approved-workers details")).to_have_count(2)
    expect(item("#review-policy")).to_contain_text("GPU 1, GPU 2")
    item("#manage-agents").click()
    item("#refresh-agents").click()
    expect(item("#agents-retry")).to_be_visible()
    expect(item("#begin-button")).to_be_disabled()
    expect(item("#agent-approval")).to_be_hidden()
    item("#agents-retry").click()
    expect(item("#begin-button")).to_be_enabled()
    expect(item("#agent-approval")).to_be_visible()
    item("#refresh-agents").click()
    expect(item("#router-workers details")).to_have_count(4)
    assert item("#router-workers img").count() == 0
    page.keyboard.press("Escape")
    expect(item("#begin-button")).to_be_disabled()
    item("#destination").select_option("hybrid")
    item("#analysis").scroll_into_view_if_needed()
    layout("hybrid")
    pairing.update(active_cases=1)
    local = dict(workers[0], id="local-0", name="This computer 1", gpu="Local Ollama", bytes_sent=0)
    progress.update(agent_stats=dict(pairing, created_at=time.time()-30,
                    workers=[w for w in pairing["workers"] if w["ready"]] + [local]))
    item("#begin-button").click()
    expect(item("#agent-live details")).to_have_count(4)
    expect(item("#case-rate")).to_contain_text("sources assessed/min")
    expect(item(".desktop-label")).to_have_text("Hybrid scan")
    assert received[1]["destination"] == "hybrid" and received[1]["pool_id"] == "replacement"
    item("#agent-live summary").first.click()
    workers[0].update(completed=27)
    expect(item("#agent-live details").first).to_contain_text("27 completed")
    expect(item("#agent-live details").first).to_have_attribute("open","")
    expect(item("#agent-live summary").first).to_be_focused()
    layout("live")
    item("#show-agents").click()
    expect(item("#router-usage")).to_contain_text("before disconnecting")
    expect(item("#disconnect-agents")).to_be_disabled()
    page.keyboard.press("Escape")
    pairing.update(active_cases=0)
    progress.update(status="done", agent_stats=None)
    expect(item("#agent-activity")).to_be_hidden()
    setup()
    item("#manage-agents").click()
    item("#disconnect-agents").click()
    expect(item("#router-code")).to_be_visible()
    page.keyboard.press("Escape")
    expect(item('#destination option[value="agents"]')).to_have_count(0)
    assert mutations == ["/api/agents/connect","/api/agents/connect","/api/scan","/api/agents/refresh",
                         "/api/agents/refresh","/api/scan","/api/agents/disconnect"], mutations
    assert not errors and not external, (errors, external)
    return {"fixture":"simulated desktop API","widths":[320,390,900,1280],"actions":mutations,
            "notebooks":notebooks,
            "destinations":[r["destination"] for r in received],"external_requests":external,"errors":errors}


def exercise_desktop(page):
    with ExitStack() as stack:
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        scope = root / "synthetic"
        scope.mkdir()
        for i in range(6):
            (scope / f"note-{i}.txt").write_text(f"SYNTHETIC_MARKER {i}", "utf8")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        stack.enter_context(patch.dict(os.environ, APP_DATA_DIR=str(root / "data"),
            APP_PORT=str(port), PYTHON_DOTENV_DISABLED="1", GOOGLE_API_KEYS="", OLLAMA_API_KEYS="",
            PORTABLE_STAGE_DIR="", OLLAMA_HOST="http://127.0.0.1:1", OLLAMA_MODEL="gemma3:4b",
            OLLAMA_MAX_CONCURRENCY="1",
            OLLAMA_FAST_MODEL="", OLLAMA_DETAILED_MODEL=""))
        sys.path.insert(0, str(FRONTEND.parent))
        import main
        from app import api
        from app.log import logger
        from agentkit import wire
        from agentkit.services import Router, Worker

        for handler in logger.handlers:
            stack.callback(handler.close)
        stack.enter_context(patch.object(api.scanner, "list_roots", return_value=[
            dict(path=str(scope), label="Synthetic folder", kind="folder")]))

        class FakeModel:
            calls = 0

            def health(self):
                return dict(model="gemma3:4b", digest="aa" * 32, vision=True, context=8192, gpu="Simulated GPU")

            def generate(self, message):
                assert "SYNTHETIC_MARKER" in message["prompt"]
                self.calls += 1
                time.sleep(.25)  # Keep the activity panel observable during this short case.
                answer = dict(relevance_score=.9, summary="Marker", tags=[], reasoning="Synthetic marker",
                              relation="supports", flagged_interesting=False, evidence={"quote":"SYNTHETIC_MARKER"})
                return dict(model=message["model"], digest=message["digest"], response=answer)

        def invite(peer, handler):
            stack.callback(handler.close)
            service = wire.serve(peer, handler)
            stack.callback(service.close)
            return peer.invite(f"http://127.0.0.1:{service.port}")

        models, codes = [FakeModel(), FakeModel()], []
        local = FakeModel()

        def fake_ollama(method, origin, path, **args):
            assert origin == "http://127.0.0.1:1" and not args.get("headers")
            health = local.health()
            if (method, path) == ("GET", "/api/tags"):
                body = dict(models=[dict(name=health["model"], digest=health["digest"])])
            elif (method, path) == ("POST", "/api/show"):
                body = dict(model_info={"general.architecture":"gemma"}, capabilities=["completion"])
            else:
                assert (method, path) == ("POST", "/api/generate")
                reply = local.generate(dict(args["json"], digest=health["digest"]))
                body = dict(response=json.dumps(reply["response"]), model=reply["model"])
            return SimpleNamespace(raise_for_status=lambda: None, json=lambda: body)

        stack.enter_context(patch("app.ollama_client.request_direct", new=fake_ollama))
        for i, model in enumerate(models):
            worker = wire.Peer("worker", f"GPU {i+1}")
            codes.append(invite(worker, Worker(worker, model)))
        router = wire.Peer("router", "Synthetic router")
        code = invite(router, Router(router, codes))
        server, thread = main.start_backend(api.settings)
        stack.callback(main.stop_backend, server, thread)
        assert main.wait_for_backend(port)
        base = f"http://127.0.0.1:{port}"
        external, errors = [], []

        def only_desktop(route):
            if route.request.url.startswith(base + "/"):
                return route.continue_()
            external.append(True)
            return route.abort()

        page.route("**/*", only_desktop)
        page.on("pageerror", lambda exc: errors.append(type(exc).__name__))
        page.set_default_timeout(10000)
        item = page.locator
        page.goto(base + "/index.html#session=" + main._sessions[port].token)
        item("#manage-agents").click()
        item("#router-code").fill(code)
        item("#pair-agents").click()
        expect(item("#router-workers details")).to_have_count(2)
        assert not item("#router-code").input_value()
        assert code not in page.evaluate("""() => JSON.stringify([location.href, localStorage,
            sessionStorage, document.body.innerHTML])""")
        page.keyboard.press("Escape")
        runs = {}
        for mode, label in [("agents", "Colab agents"), ("hybrid", "Hybrid scan")]:
            if mode == "hybrid":
                page.goto(base + "/index.html")
            for model in [*models, local]:
                model.calls = 0
            item('input[name="roots"]').check()
            item("#custom-query").fill("Find the supplied marker.")
            item("#destination").select_option(mode)
            expect(item("#approved-workers details")).to_have_count(2)
            item("#begin-button").click()
            expect(item("#agent-live details")).to_have_count(3 if mode == "hybrid" else 2)
            expect(item(".desktop-label")).to_have_text(label)
            expect(item("#phase")).to_have_text("Complete", timeout=25000)
            data = page.evaluate("""async () => {
                const id = new URLSearchParams(location.search).get("job_id");
                return (await fetch("/api/scan/" + id + "/results")).json();
            }""")
            calls = [model.calls for model in models]
            assert all(calls) and sum(calls) + local.calls == len(data["results"]) == 12, calls
            assert bool(local.calls) == (mode == "hybrid")
            assert len(data["files"]) == len(data["preferred"]) == 6
            assert all(r["affirmative"] for r in data["preferred"])
            assert all(c not in json.dumps(data) for c in [code, *codes])
            runs[mode] = dict(files=6, passes=12, calls_by_worker=calls, local_calls=local.calls)
        item("#show-agents").click()
        item("#disconnect-agents").click()
        expect(item("#router-code")).to_be_visible()
        assert not api.orchestrator.agents.status()["connected"]
        assert not errors and not external, (errors, external)
        return dict(fixture="isolated desktop and loopback agents", runs=runs,
                    disconnected=True, errors=errors, external_requests=external)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out",type=Path,required=True)
    cli.add_argument("--browser", help="Path to installed Edge or Chromium executable")
    cli.add_argument("--integration", action="store_true", help="Also run the isolated desktop and two fake agents")
    args = cli.parse_args()
    args.out.mkdir(parents=True,exist_ok=False)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=args.browser,headless=True)
        report = run(browser.new_page(),args.out)
        report["browser"] = browser.version
        if args.integration:
            report["desktop"] = exercise_desktop(browser.new_page())
        browser.close()
    (args.out/"check.json").write_text(json.dumps(report,indent=2),"utf8")
    print(json.dumps(report))
