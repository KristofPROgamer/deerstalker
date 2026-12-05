"""Use copied Git snapshots, typed records, disposable synthetic stores and a loopback read API."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import closing
from dataclasses import replace
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
os.environ.update(PYTHONDONTWRITEBYTECODE="1", PYTHON_DOTENV_DISABLED="1", GOOGLE_API_KEYS="", OLLAMA_API_KEYS="")
sys.dont_write_bytecode = True
target = "baseline" if len(sys.argv)>1 and sys.argv[1] in ("seed","oldread") else "candidate"
sys.path.insert(0,str(HERE/target))

def snapshot(path):
    with closing(sqlite3.connect(path)) as con:
        content = {}
        for name in ("jobs","files","results","job_files"):
            vals = sorted(json.dumps(r,ensure_ascii=True) for r in con.execute("SELECT * FROM "+name))
            content[name] = [len(vals),hashlib.sha256(json.dumps(vals).encode()).hexdigest()]
        return content

def legacy(path, create):
    from app import db
    from app.models import FileRecord, AnalysisResult, ScanJob
    db.init_db(str(path))
    if create:
        for k in range(49):
            fid=f"source-{k:02}"
            db.upsert_file(FileRecord(id=fid,path=fid+".txt",display_path=fid+".txt",source_archive_id=None,
                ext=".txt",size_bytes=128,mime_type="text/plain",mtime=10,is_from_archive=False,status="fast_done",
                error_message=None))
        for i in range(2):
            jid=f"job-{i}"
            folder=path.parent/"output"/jid
            folder.mkdir(parents=True)
            report=folder/"REPORT.md"
            report.write_text("Synthetic legacy report "+jid,encoding="utf-8")
            db.create_job(ScanJob(id=jid,roots=["Synthetic"],intent_ids=["financial"],custom_query=None,
                status="done",counts=dict(total=32,scanned=32,matched=16,errored=0),output_folder=str(folder),
                report_path=str(report),created_at=i+1))
            for k in range(i*16,32+i*16):
                fid=f"source-{k:02}"
                db.link_file_to_job(jid,fid)
                db.upsert_result(AnalysisResult(id=jid+"-"+fid,file_id=fid,job_id=jid,pass_type="fast",intent_id="financial",
                    tags=[],relevance_score=float(k%2),summary="Synthetic legacy",reasoning="Audit fixture",
                    flagged_interesting=False,model_used="fixed",created_at=1))
    checks={}
    for i in range(2):
        jid=f"job-{i}"
        job=db.get_job(jid)
        checks[jid]={"files":sorted(r.id for r in db.get_files_for_job(jid)),
                     "results":sorted(r.id for r in db.get_results(jid)),
                     "report":Path(job.report_path).read_text(encoding="utf-8")}
    return checks

def partial(path):
    from app.case_store import CaseStore,Store
    count=0
    real=CaseStore._write_source
    def observe(self,*args):
        nonlocal count
        out=real(self,*args)
        count+=1
        if count==23: os._exit(79)
        return out
    with patch.object(CaseStore,"_write_source",observe):
        Store(path)

def sub(mode,path):
    return subprocess.run([sys.executable,__file__,mode,str(path)],capture_output=True,timeout=60,env=os.environ.copy())

def migration(root):
    from app.case_store import Store
    path=root/"original.db"
    seed=sub("seed",path)
    if seed.returncode:raise ValueError(seed.stderr)
    original=json.loads(seed.stdout.splitlines()[-1])
    clone=root/"migrating.db"
    shutil.copyfile(path,clone)
    stopped=sub("partial",clone)
    assert stopped.returncode==79,stopped.stderr
    with closing(sqlite3.connect(clone)) as con:
        before=con.execute("PRAGMA user_version").fetchone()[0]
        assert con.execute("SELECT count(*) FROM sqlite_master WHERE name='cases'").fetchone()[0]==0
    assert snapshot(clone)==snapshot(path)
    backup=next(root.glob("migrating.db.pre-v1-*.bak"))
    restored=root/"restore.db"
    shutil.copyfile(backup,restored)
    back=sub("oldread",restored)
    assert back.returncode==0 and json.loads(back.stdout.splitlines()[-1])==original
    assert snapshot(restored)==snapshot(path)
    store=Store(clone)
    totals={}
    for jid,old in original.items():
        case=store.for_case(jid)
        rows=case.get_files_for_job(jid)
        assert sorted(r.id for r in rows)==old["files"]
        assert sorted(r.id for r in case.get_results(jid))==old["results"]
        assert all(r.read_status=="legacy_unverified" and r.observed_sha256 is None for r in rows)
        job=case.get_job(jid)
        assert Path(job.report_path).read_text(encoding="utf-8")==old["report"]
        assert case.matched_count()==16 and job.counts["matched"]==16
        totals[jid]={"source_count":len(rows),"result_count":len(old["results"]),"matched":job.counts["matched"],
                     "revision_zero_count":case.page_sources(revision=0)["job"]["counts"].get("matched")}
    with store.transaction() as con:
        integrity=con.execute("PRAGMA integrity_check").fetchone()[0]
        fk=list(con.execute("PRAGMA foreign_key_check"))
        schema=con.execute("PRAGMA user_version").fetchone()[0]
    return {"old_rows_sha256":snapshot(path),"interruption_after_source_writes":23,
            "child_exit":stopped.returncode,"legacy_schema_after_crash":before,"migrated_version":schema,"cases":totals,
            "orphan_catalog_rows_only_in_legacy_backup":1,"rollback_read_by_actual_prior_revision":True,
            "same_report_files_in_place":True,"integrity":integrity,"foreign_key_errors":fk}

def runtime(root):
    from app.config import get_settings
    from app.pipeline.orchestrator import Orchestrator
    from app.ollama_client import OllamaUnavailableError
    source=root/"MixedCase"
    source.mkdir()
    (source/"one.txt").write_text("single marker",encoding="utf-8")
    settings=replace(get_settings(), app_data_dir=str(root/"appstate"), ollama_max_concurrency=1)
    class Model:
        def generate_text(self,**kwargs):
            return dict(tags=[],relevance_score=.9,summary="marker",reasoning="present in excerpt",
                        flagged_interesting=False,relation="supports",evidence={"quote":"single marker"})
    def run(client,roots):
        runner=Orchestrator(client=client)
        job=runner.start_job(roots,["financial"],None,settings)
        until=time.monotonic()+60
        while time.monotonic()<until:
            p=runner.get_progress(job.id)
            if p["status"] in ("done","complete_with_gaps","failed","error"): break
            time.sleep(.02)
        case=runner.store_for(job.id)
        return {"counts":p["counts"],"status":p["status"],"file_ids":[f.id for f in case.get_files_for_job(job.id)],
                "attempts":[a["outcome"] for a in case.get_attempts()],"export_count":len(case.get_exports())}
    aliases=[str(source),str(source.with_name("mixedcase"))]
    assert os.path.samefile(*aliases)
    alias=run(Model(),aliases)
    source.joinpath("two.txt").write_text("single marker",encoding="utf-8")
    class Offline:
        def generate_text(self,**kwargs):
            raise OllamaUnavailableError("simulated offline provider")
    return {"samefile_case_spellings":alias,"offline":run(Offline(),[str(source)])}

def pages(root):
    from app import api,db
    from app.pipeline.orchestrator import Orchestrator
    from tests.test_case_store import case,source,verdict,local_api
    store=db.Store(root/"paging.db")
    handle,job=case(store)
    rows=[source(i) for i in range(2500)]
    with store.transaction(write=True) as conn:
        for i,r in enumerate(rows,1):
            handle._write_source(conn,r,i*2-1)
            handle._insert_result(conn,verdict(job.id,r),i*2)
        conn.execute("UPDATE cases SET revision=? WHERE id=?",(5000,job.id))
    signal=threading.Event()
    writer_errors=[]
    def change():
        try:
            signal.wait(5)
            for i in range(30):
                handle.upsert_file(source(3000+i))
                handle.upsert_result(verdict(job.id,rows[600+i],detailed=True,match=False))
                time.sleep(.015)
        except Exception as exc:writer_errors.append(str(exc))
    seen=[]; times=[]; payload_sizes=[]
    with patch.object(api,"orchestrator",Orchestrator(store=store)),local_api() as get:
        proc=threading.Thread(target=change)
        proc.start()
        try:
            cursor=0;rev=None
            while True:
                params={"matched":"true","cursor":cursor,"limit":100}
                if rev is not None: params["revision"]=rev
                start=time.perf_counter()
                response=get("/api/cases/synthetic/sources",params=params)
                times.append(round(1000*(time.perf_counter()-start),3))
                response.raise_for_status()
                page=response.json()
                rev=page["revision"];assert rev==5000 and page["total"]==2500
                seen.extend(item["file"]["id"] for item in page["items"])
                payload_sizes.append(len(response.content))
                signal.set()
                cursor=page["next_cursor"]
                if cursor is None:break
        finally:
            proc.join(20)
        current=get("/api/cases/synthetic/sources",params={"matched":"true"}).json()
        assert not writer_errors and not proc.is_alive() and current["total"]==2470
        assert seen==[r.id for r in rows]
    return {"all_ids_equal_ordered_reference":True,"unique_count":len(set(seen)),"revision":rev,
            "current_matched":current["total"],"concurrent_inserts":30,"concurrent_verdict_updates":30,
            "first_response_bytes":payload_sizes[0],"page_http_elapsed_ms":times,"page_bytes":payload_sizes}

if __name__=="__main__":
    if len(sys.argv)>1:
        path=Path(sys.argv[2])
        if sys.argv[1]=="partial": partial(path)
        else: print(json.dumps(legacy(path,sys.argv[1]=="seed")))
    else:
        with tempfile.TemporaryDirectory(prefix="deerstalker-recheck-") as directory:
            root=Path(directory)
            os.environ["APP_DATA_DIR"]=str(root/"default")
            results={"interpreter":sys.executable,"sqlite":sqlite3.sqlite_version}
            for fn in (migration,runtime,pages):
                results[fn.__name__]=fn(root)
                (HERE/"runtime-probes.json").write_text(json.dumps(results,indent=2),encoding="utf-8")
                print(fn.__name__,"complete",flush=True)
