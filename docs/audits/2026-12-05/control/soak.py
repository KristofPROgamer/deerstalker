"""Repeat concurrent investigations in one process, using short synthetic text and a bounded test provider."""
import gc
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import statistics
import sys
import tempfile
import threading
import time
import psutil

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE/"app311"))

def main():
    with tempfile.TemporaryDirectory(dir=HERE) as tmp:
        root=Path(tmp)
        os.environ.update(APP_DATA_DIR=str(root/"data"),PYTHON_DOTENV_DISABLED="1",GOOGLE_API_KEYS="",OLLAMA_API_KEYS="",
                          OLLAMA_MAX_CONCURRENCY="1",PYTHONDONTWRITEBYTECODE="1")
        from app.config import get_settings
        from app.pipeline.orchestrator import Orchestrator
        from app.log import logger
        class Fixture:
            def __init__(self):
                self.lock=threading.Lock()
                self.active=self.peak=0
            def generate_text(self, *, system,prompt,model):
                with self.lock:
                    self.active+=1
                    self.peak=max(self.peak,self.active)
                try:
                    time.sleep(.002)
                    positive="quartz-443" in prompt
                    return dict(relevance_score=.9 if positive else .1,summary="Synthetic check",reasoning="Looking for marker",
                                relation="supports" if positive else "absent",evidence={"quote":"quartz-443"} if positive else {},
                                tags=[],flagged_interesting=False)
                finally:
                    with self.lock:self.active-=1
        inputs=root/"source"
        inputs.mkdir()
        truth={}
        for i in range(12):
            body=(("quartz-443" if i%4==0 else "ordinary note")+str(i)).encode()
            name=f"sample-{i:02}.txt"
            (inputs/name).write_bytes(body)
            if i%4==0:truth[name]=hashlib.sha256(body).hexdigest()
        provider=Fixture()
        orch=Orchestrator(client=provider)
        process=psutil.Process()
        before=process.memory_info().rss
        peak=before
        start=time.monotonic()
        stages=[]
        rounds=int(sys.argv[1]) if len(sys.argv)>1 else 30
        output=HERE/("soak.json" if rounds==30 else f"soak-{rounds}.json")
        for iteration in range(rounds):
            jobs=[orch.start_job([str(inputs)],[],"Find the project ID",get_settings()) for i in range(3)]
            deadline=time.monotonic()+120
            while True:
                status=[orch.get_progress(j.id)["status"] for j in jobs]
                peak=max(peak,process.memory_info().rss)
                if all(s in {"done","error","failed","complete_with_gaps","cancelled"} for s in status):break
                if time.monotonic()>deadline:raise TimeoutError(status)
                time.sleep(.07)
            for job in jobs:
                report=json.loads((Path(job.output_folder)/"results.json").read_text("utf8"))
                copied={Path(item["file"]["display_path"]).name:hashlib.sha256(Path(item["copied_path"]).read_bytes()).hexdigest() for item in report["matches"]}
                assert copied==truth and report["job"]["status"]=="done"
                assert report["job"]["counts"]["matched"]==3 and report["job"]["counts"]["scanned"]==12
            gc.collect()
            stages.append({"round":iteration+1,"seconds":round(time.monotonic()-start,3),"rss_mib":round(process.memory_info().rss/2**20,2),
                           "handles":process.num_handles(),"registered_case_stores":len(orch._case_stores)})
            dbpath=orch.store_for(jobs[-1].id).store.path
            with sqlite3.connect(dbpath) as conn:
                facts={"completed":conn.execute("select count(*) from cases where status='done'").fetchone()[0],
                       "integrity":conn.execute("pragma quick_check").fetchone()[0],"foreign_keys":conn.execute("pragma foreign_key_check").fetchall()}
            conn.close()
            output.write_text(json.dumps({"interpreter":sys.executable,"rounds_planned":rounds,"cases_per_round":3,"files_per_case":12,
                "expected_copies_per_case":3,"rounds":stages,"provider_peak":provider.peak,"peak_rss_mib":round(peak/2**20,2),
                "initial_rss_mib":round(before/2**20,2),"last_db_check":facts},indent=2),"utf8")
        orch.shutdown()
        for handler in logger.handlers: handler.close()

if __name__=="__main__":main()
