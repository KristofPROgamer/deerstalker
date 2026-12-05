"""Use a real loopback HTTP fixture with synthetic inputs and a fail-closed socket guard."""
import json
import os
from pathlib import Path
import sys
import threading
import time
import tempfile
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

OUT = Path(__file__).resolve().parent
SNAP = OUT.parent/"control/app311"
sys.path.insert(0,str(SNAP))
os.environ.update(PYTHONDONTWRITEBYTECODE="1", PYTHON_DOTENV_DISABLED="1", GOOGLE_API_KEYS="DUMMY-G",
                  OLLAMA_API_KEYS="DUMMY-O", APP_DATA_DIR=str(OUT/"provider-test-state"))
os.chdir(SNAP)
from app.config import get_settings
from app.pipeline.orchestrator import Orchestrator

MARKER="SYNTHETIC_TERN"
REPLY={"tags":[],"summary":"Fixture","reasoning":"Known synthetic text","flagged_interesting":False,
       "relation":"supports","relevance_score":0.93,"evidence":{"quote":MARKER}}
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def process(self):
        body=json.loads(self.rfile.read(int(self.headers.get("Content-Length",0))) or b"{}")
        endpoint=self.path
        is_generation=endpoint=="/api/generate"
        requested=body.get("model")
        actual=(requested+":latest") if requested else None
        status=200
        if endpoint=="/api/tags": result={"models":[{"name":model+":latest","digest":"f"*64} for model in ["pick-fast","pick-detail"]]}
        elif endpoint=="/api/show": result={"model_info":{"general.architecture":"fixture"},"capabilities":["vision","completion"]}
        elif is_generation:
            if self.server.mode=="unavailable" or (self.server.mode=="retry" and self.server.generations==0):
                status=503
            result={"model":actual,"response":json.dumps(REPLY),"done":True}
            self.server.generations+=1
        else: raise ValueError(endpoint)
        self.server.calls.append({"path":endpoint,"http":status,"sent_model":requested,
                                  "reported_model":actual if is_generation and status==200 else None,
                                  "has_evidence":MARKER in body.get("prompt",""),"credential_present":"Authorization" in self.headers})
        buf=json.dumps(result).encode()
        self.send_response(status);self.send_header("Content-Length",str(len(buf)));self.end_headers();self.wfile.write(buf)
    do_GET=do_POST=process

def main():
    from app.log import logger
    record={}
    with ThreadingHTTPServer(("127.0.0.1",0),Handler) as server:
        port=server.server_address[1]
        attempts=[]
        def watch(event,args):
            if event=="socket.connect":
                address=args[1]
                attempts.append(str(address))
                if address!=("127.0.0.1",port):raise RuntimeError("Unexpected socket recipient")
        sys.addaudithook(watch)
        os.environ.update(HTTPS_PROXY="http://example.invalid:4444",HTTP_PROXY="http://example.invalid:4444",NO_PROXY="")
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        for mode,files in [("retry",1),("unavailable",5)]:
            with tempfile.TemporaryDirectory(dir=OUT) as work:
                root=Path(work)/"inputs";root.mkdir()
                for i in range(files): (root/f"{i}.txt").write_text(MARKER,encoding="utf-8")
                settings=replace(get_settings(), app_data_dir=str(Path(work)/"state"), ollama_host=f"http://127.0.0.1:{port}",
                                 ollama_fast_model="pick-fast",ollama_detailed_model="pick-detail",ollama_max_concurrency=1,ollama_timeout_seconds=1)
                server.mode=mode;server.generations=0;server.calls=[]
                runner=Orchestrator();started=time.monotonic()
                job=runner.start_job([str(root)],[],MARKER,settings)
                while time.monotonic()-started<40:
                    case=runner.store_for(job.id);saved=case.get_job(job.id)
                    if saved.status in {"done","failed","complete_with_gaps","interrupted","error","cancelled"}:break
                    time.sleep(.025)
                runner.shutdown()
                rows=case.get_results(job.id)
                record[mode]={"status":saved.status,"counts":saved.counts,"elapsed":round(time.monotonic()-started,3),
                              "calls":server.calls,"generation_requests":server.generations,
                              "attempts":[{"outcome":a["outcome"],"details":a["details"]} for a in case.get_attempts()],
                              "results":[{"pass":x.pass_type,"provider":x.provider,"model":x.model_used,"digest":x.model_digest} for x in rows]}
        server.shutdown();thread.join()
        record["socket_destinations"]=sorted(set(attempts))
        record["credentials_in_log"]=any(marker in Path(os.environ["APP_DATA_DIR"],"deerstalker.log").read_text(encoding="utf8") for marker in ["DUMMY-G","DUMMY-O",MARKER])
    (OUT/"provider-check.json").write_text(json.dumps(record,indent=2),encoding="utf-8")
    print({k:(v["status"],v["generation_requests"]) for k,v in record.items() if isinstance(v,dict)})
if __name__=="__main__":main()
