"""Run frozen committed/reference and candidate source on fresh synthetic data in separate processes."""
import argparse, base64, hashlib, io, json, os, platform, shutil, sqlite3, statistics, subprocess, sys
import tempfile, threading, time, zipfile
from collections import Counter
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
import psutil

HERE=Path(__file__).resolve().parent
WORKSPACE=HERE.parents[2]
CHECKOUT=WORKSPACE/"deerstalker-implementation"
PIN="8c39a5d8b1181506da3c4fd3dd2b8930101e7398"
sys.path.insert(0,str(WORKSPACE/"audit"/"diagnostics"))
from runtime_audit import make_fixtures
from accuracy import fixture_tree, MARKER

def h(data): return hashlib.sha256(data).hexdigest()
def save(name,data):
    target=HERE/name
    scratch=target.with_suffix(".tmp")
    scratch.write_text(json.dumps(data,indent=2),encoding="utf8")
    os.replace(scratch,target)
def freeze():
    if (HERE/"freeze.json").exists(): return
    root=HERE/"snapshot"
    root.mkdir(exist_ok=True)
    subprocess.run(["git","-C",str(CHECKOUT),"archive","--format=zip","-o",str(root/"base.zip"),PIN],check=True)
    with zipfile.ZipFile(root/"base.zip") as z: z.extractall(root/"baseline")
    repo=root/"candidate"
    for src in [*sorted((CHECKOUT/"app").rglob("*.py")),CHECKOUT/"main.py"]:
        dst=repo/src.relative_to(CHECKOUT)
        dst.parent.mkdir(parents=True,exist_ok=True)
        dst.write_bytes(src.read_bytes())
    # api_keys.py is the tracked environment-only loader, never a private override.
    original=subprocess.check_output(["git","-C",str(CHECKOUT),"show",PIN+":api_keys.py"])
    (repo/"api_keys.py").write_bytes(original)
    files={p.relative_to(repo).as_posix():h(p.read_bytes()) for p in repo.rglob("*.py")}
    save("freeze.json",{"baseline":PIN,"candidate_parent":subprocess.check_output(["git","-C",str(CHECKOUT),"rev-parse","HEAD"],text=True).strip(),
                         "app_file_sha256":files,"candidate_tree_sha256":h(json.dumps(files,sort_keys=True).encode()),
                         "script_sha256":h(Path(__file__).read_bytes()),"python":sys.version,"sqlite":sqlite3.sqlite_version,
                         "hardware":{"platform":platform.platform(),"logical_cpus":psutil.cpu_count(),
                         "physical_cpus":psutil.cpu_count(logical=False),"ram_gib":psutil.virtual_memory().total/2**30},
                         "measurement":{"sample_rss_ms":10,"scratch_volume":Path(tempfile.gettempdir()).drive,
                         "process":"fresh per run; fixture creation and imports untimed","concurrency":2,"file_bytes":512}})

class Playback:
    def __init__(self, marker, delay=0):
        self.marker=marker
        self.delay=delay
        self.calls=0
        self.active=0
        self.peak=0
        self.lock=threading.Lock()
    def generate_text(self,system,prompt,model=None):
        return self.generate_vision(system,prompt,[],model)
    def generate_vision(self,system,prompt,images_b64,model=None):
        with self.lock:
            self.calls+=1
            self.active+=1
            self.peak=max(self.peak,self.active)
        try:
            if self.delay: time.sleep(self.delay)
            found=self.marker in prompt
            evidence={"quote":self.marker} if found else {}
            if images_b64:
                from PIL import Image
                for index,encoded in enumerate(images_b64,1):
                    with Image.open(io.BytesIO(base64.b64decode(encoded))) as im:
                        r,g,b=im.convert("RGB").getpixel((im.width//2, im.height//2))
                        if b>140 and b-max(r,g)>80:
                            found=True
                            evidence={"image":index,"box":[.25,.25,.75,.75]}
                            break
            return {"relevance_score":.9 if found else .05,"summary":"Synthetic marker detector","tags":[],
                    "reasoning":"Deterministic rule applied to the supplied input","flagged_interesting":False,
                    "relation":"supports" if found else "absent","evidence":evidence}
        finally:
            with self.lock: self.active-=1

def child(target,mode,n,jobs,delay):
    from dataclasses import replace
    import logging
    os.environ["PYTHONPATH"]=str(HERE/target)
    sys.path.insert(0,str(HERE/target))
    from app import db
    from app.log import logger
    from app.config import get_settings
    from app.pipeline.orchestrator import Orchestrator
    root=Path.cwd()
    config=replace(get_settings(),ollama_max_concurrency=1 if jobs>1 else 2)
    roots=[root/("sources"+str(i)) for i in range(jobs)]
    labels={}; hashes={}
    if mode=="quality":
        roots[0].mkdir()
        for item in (HERE/"snapshot"/"quality-corpus").iterdir():
            dst=roots[0]/item.name
            if item.is_dir():shutil.copytree(item,dst)
            else:shutil.copyfile(item,dst)
        truth=json.loads((HERE/"quality-truth.json").read_text("utf8"))
        labels,hashes=truth["labels"],truth["hashes"]
        marker=MARKER
        config=replace(config,max_file_read_mb=1,ollama_max_concurrency=1)
    else:
        for folder in roots:make_fixtures(folder,n)
        labels={p.name:(i%4==0) for i,p in enumerate(sorted(roots[0].iterdir()))}
        hashes={p.name:h(p.read_bytes()) for p in roots[0].iterdir()}
        marker="QUILL-582"
    model=Playback(marker,delay)
    for handler in logger.handlers:
        if type(handler) is logging.StreamHandler: handler.setStream(io.StringIO())
    orch=Orchestrator(client=model)
    timing={}
    calls=Counter()
    def watch(stack,obj,name,*,rows=False,marker=False):
        real=getattr(obj,name)
        def timed(*args,**kwargs):
            result=real(*args,**kwargs)
            calls[name]+=1
            if rows:calls[name+"_rows"]+=len(result)
            if marker:timing.setdefault("first",time.perf_counter())
            return result
        stack.enter_context(patch.object(obj,name,timed))
    proc=psutil.Process()
    peak=proc.memory_info().rss
    with ExitStack() as stack:
        if target=="baseline":
            watch(stack,db,"upsert_result",marker=True)
            watch(stack,db,"get_results",rows=True)
        else:
            watch(stack,db.CaseStore,"commit_attempt",marker=True)
            watch(stack,db.CaseStore,"get_results",rows=True)
            watch(stack,db.CaseStore,"fast_results",rows=True)
        start=time.perf_counter()
        scan=[orch.start_job([str(folder)],[],"Look for the project reference." if mode=="bench" else "Look for the audit marker or blue swatch.",config) for folder in roots]
        while any(getattr(orch._jobs.get(j.id), "thread", None) is not None for j in scan):
            if time.perf_counter()-start>480:raise TimeoutError("Timed job exceeded 480s")
            peak=max(peak,proc.memory_info().rss)
            time.sleep(.01)
        elapsed=time.perf_counter()-start
        counts=dict(calls)
    outputs=[]
    for job,folder in zip(scan,roots):
        store=db if target=="baseline" else orch.store_for(job.id)
        report=json.loads((Path(job.output_folder)/"results.json").read_text("utf8"))
        def name(record):
            value=record.display_path if hasattr(record,"display_path") else record["display_path"]
            return value.replace("\\","/").removeprefix(folder.as_posix()+"/")
        file_by_id={r.id:r for r in store.get_files_for_job(job.id)}
        by_file={}
        for res in store.get_results(job.id):
            by_file[name(file_by_id[res.file_id])]=dict(pass_type=res.pass_type,score=res.relevance_score,
                relation=getattr(res,"relation",None),locator=getattr(res,"locator",{}))
        matches={}
        report_rows=[]
        for entry in report["matches"]:
            observed=name(entry["file"])
            if observed not in hashes:raise ValueError("Unexpected synthetic source "+observed)
            matches[observed]=h(Path(entry["copied_path"]).read_bytes()) if entry["copied_path"] else None
            analysis=entry["analysis"]
            report_rows.append({"name":observed,"file_bytes":entry["file"]["size_bytes"],"file_type":entry["file"]["ext"],
                 "copy_digest":matches[observed],"copy_error":entry["copy_error"],"intent":entry["intent_label"],
                 "analysis":{k:analysis.get(k) for k in ("pass_type","intent_id","tags","relevance_score","summary",
                                                       "reasoning","flagged_interesting","affirmative","relation","provider","model_used")}})
        compare=[(nm, nm in matches,matches.get(nm),by_file.get(nm,{}).get("pass_type")) for nm in sorted(labels)]
        status=orch.get_progress(job.id)
        outcomes=Counter()
        skipped=set()
        if target!="baseline":
            for attempt in store.get_attempts():
                outcomes[attempt["outcome"]]+=1
                if attempt["outcome"] not in ("verified_match","explicit_negative"):skipped.add(name(file_by_id[attempt["file_id"]]))
        metrics={}
        for nm,label in labels.items():
            fmt=Path(nm).suffix.lower() or "unknown"
            suite=metrics.setdefault(fmt,Counter())
            suite[{(True,True):"tp",(True,False):"fn",(False,True):"fp",(False,False):"tn"}[label,nm in matches]]+=1
            suite["abstentions"]+=int(nm in skipped and nm not in matches)
        outputs.append({"status":status["status"],"counts":status["counts"],"export_status":report["job"]["status"],
            "normalized_source_decision_copy_sha256":h(json.dumps(compare).encode()),
            "normalized_report_sha256":h(json.dumps({"job_status":report["job"]["status"],"counts":report["job"]["counts"],
                                                        "rows":sorted(report_rows,key=lambda r:r["name"])},sort_keys=True).encode()),
            "wrong_decisions":[row[0] for row in compare if labels[row[0]]!=row[1]],
            "wrong_copies":[nm for nm,digest in matches.items() if digest!=hashes[nm]],
            "correct_copies":sum(digest==hashes[nm] for nm,digest in matches.items()),
            "counts_by_format":metrics,"attempts":outcomes,"decisions":compare if mode=="quality" else None})
    return {"target":target,"mode":mode,"files":len(labels),"jobs":jobs,"concurrency":config.ollama_max_concurrency,
            "model_delay":delay,"elapsed_s":round(elapsed,4),"rss_peak_mib":round(peak/2**20,2),
            "first_commit_s":round(timing["first"]-start,4),"calls":counts,"model_calls":model.calls,"peak_calls":model.peak,
            "dataset_sha256":h(json.dumps(hashes,sort_keys=True).encode()),"outputs":outputs}

if __name__=="__main__":
    args=sys.argv[1:]
    if args[0]=="child":
        print(json.dumps(child(args[1],args[2],int(args[3]),int(args[4]),float(args[5])),ensure_ascii=True))
    else:
        pass
        profile=HERE/"snapshot"/"quality-corpus"
        if not profile.exists():
            profile.mkdir()
            labels,hashes=fixture_tree(profile)
            save("quality-truth.json",{"labels":labels,"hashes":hashes})
        def run(target,mode,n,jobs=1,delay=0):
            with tempfile.TemporaryDirectory(prefix="deerstalker-controlled-") as tmp:
                env={k:v for k,v in os.environ.items() if not k.startswith(("OLLAMA_","GEMINI_","GOOGLE_API_","PORTABLE_"))}
                env.update(APP_DATA_DIR=str(Path(tmp)/"data"),PYTHONUTF8="1",PYTHONDONTWRITEBYTECODE="1",
                           PYTHON_DOTENV_DISABLED="1",NO_PROXY="127.0.0.1,localhost",OLLAMA_HOST="http://127.0.0.1:11434")
                cp=subprocess.run([sys.executable,__file__,"child",target,mode,str(n),str(jobs),str(delay)],
                    cwd=tmp,env=env,capture_output=True,text=True,encoding="utf8",timeout=600)
                if cp.returncode:raise RuntimeError(cp.stderr[-2000:]+" "+cp.stdout[-800:])
                return json.loads(cp.stdout.strip().splitlines()[-1])
        if args[0]=="quality":
            results=[]
            for tgt in ("candidate-release",):
                for _ in range(2):
                    results.append(run(tgt,"quality",31))
                    save("quality-release-runs.json",results)
        if args[0]=="bench":
            name="bench-release-runs.json"
            results=json.loads((HERE/name).read_text()) if (HERE/name).exists() else []
            schedule=[("candidate-release",n,1,0) for repeat in range(5) for n in (12,96,384)]
            schedule += [("candidate-release",24,2,.05)]
            for tgt,n,jobs,delay in schedule[len(results):]:
                results.append(run(tgt,"bench",n,jobs,delay))
                save(name,results)
                print(len(results),tgt,n,results[-1]["elapsed_s"],flush=True)
