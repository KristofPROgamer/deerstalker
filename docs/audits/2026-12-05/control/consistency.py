"""Exercise ordinary synthetic cases at recovery, retirement and restart boundaries."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE/"app311"))
os.environ.update(PYTHONDONTWRITEBYTECODE="1",PYTHON_DOTENV_DISABLED="1",GOOGLE_API_KEYS="",OLLAMA_API_KEYS="")
os.environ.setdefault("APP_DATA_DIR",str(HERE/"audit-logger"))

def execute(root,point):
    os.environ["APP_DATA_DIR"]=str(root/"state")
    from app import output
    from app.config import get_settings
    from app.pipeline.orchestrator import Orchestrator
    src=root/"sources"
    src.mkdir()
    (src/"one.txt").write_text("ALPHA marker.\n",encoding="utf-8")
    if point=="restart":
        (src/"two.txt").write_text("WAIT_FOR_REVIEW",encoding="utf-8")
    class Model:
        def generate_text(self, *, system,prompt,model):
            if "WAIT_FOR_REVIEW" in prompt: return {"_parse_error":True}
            found="ALPHA" in prompt
            return dict(tags=[],summary="Checked the marker",reasoning="Synthetic fixture",
                        flagged_interesting=False,relevance_score=.9 if found else .1,
                        relation="supports" if found else "absent",evidence={"quote":"ALPHA"} if found else {})
    orch=Orchestrator(client=Model())
    settings=get_settings()
    publish=output._publish
    def boundary(path,content):
        publish(path,content)
        if path.name==point: os._exit(79)
    def wait(job):
        for i in range(1200):
            if orch.get_progress(job.id)["status"] in {"done","failed","error","complete_with_gaps","cancelled","interrupted"}:
                return
            time.sleep(.025)
        raise TimeoutError(job.id)
    with patch.object(output,"_publish",side_effect=boundary):
        job=orch.start_job([str(src)],[],"Find the first project marker",settings)
        wait(job)
    case=orch.store_for(job.id)
    if point=="restart":
        previous=case.get_exports()[0]
        # A normal user moves the verified copy while tidying the output folder.
        original=Path(previous["path"])
        original.rename(original.with_suffix(".moved"))
        (src/"two.txt").write_text("no marker",encoding="utf-8")
        second=orch.restart(job.id,settings)
        wait(second)
        return {"old_status":case.get_job(job.id).status,"old_copy_exists":original.exists(),
                "new_status":orch.get_progress(second.id)["status"],
                "new_case_files":[Path(f.display_path).name for f in orch.store_for(second.id).get_files_for_job(second.id)],
                "new_export_count":len(orch.store_for(second.id).get_exports())}
    if point=="retention":
        import ctypes
        import _winapi
        from app import api
        from fastapi import HTTPException
        removed=Path(case.get_exports()[0]["path"])
        handle=_winapi.CreateFile(str(removed),0x80000000,1,0,3,0,0)
        try:
            preview=case.retention_preview()
            result=case.remove(preview["revision"])
            try: case.retention_preview(); still_listed=True
            except KeyError: still_listed=False
            remains=removed.exists()
        finally: _winapi.CloseHandle(handle)
        replay=case.remove(preview["revision"])
        return {"locked_copy_survived":remains,"api_remove_response":result,"can_refresh_preview":still_listed,
                "listed_after_open_reader":bool(case.store.list_cases()["cases"]),
                "direct_api_retry":replay,"copy_after_retry":removed.exists()}

def inspect_after_crash(root):
    from app import db
    store=db.Store(root/"state/deerstalker.db")
    with store.desktop_owner():
        recovery=[store.reconcile_interrupted(),store.reconcile_interrupted()]
    [j]=store.list_cases()["cases"]
    case=store.for_case(j["id"])
    folder=Path(j["output_folder"])
    machine=folder/"results.json"
    report=folder/"REPORT.md"
    return {"startup_reconciliation":recovery,"db_status":j["status"],"case_report_status":j["report_status"],
            "attempts":len(case.get_attempts()),"export_rows":len(case.get_exports()),
            "manifest":(folder/"manifest.json").is_file(),"json_status":json.loads(machine.read_text("utf-8"))["job"]["status"] if machine.exists() else None,
            "markdown_status":next((l for l in report.read_text("utf-8").splitlines() if l.startswith("- Status:")),None) if report.exists() else None}

if __name__=="__main__":
    if len(sys.argv)>1:
        result=execute(Path(sys.argv[1]),sys.argv[2])
        print(json.dumps(result),flush=True)
    else:
        rows={}
        with tempfile.TemporaryDirectory(dir=HERE) as tmp:
            for name in ("manifest.json","results.json","REPORT.md","retention","restart"):
                root=Path(tmp)/name
                root.mkdir()
                env=dict(os.environ,APP_DATA_DIR=str(root/"state"))
                p=subprocess.run([sys.executable,__file__,str(root),name],env=env,cwd=HERE/"app311",timeout=60,capture_output=True,text=True,encoding="utf-8",errors="replace")
                if p.returncode==79: result=inspect_after_crash(root)
                elif p.returncode==0: result=json.loads(p.stdout.splitlines()[-1])
                else: result={"failure":(p.stdout+p.stderr)[-2000:]}
                rows[name]={"exit":p.returncode,**result}
        (HERE/"consistency.json").write_text(json.dumps(rows,indent=2),encoding="utf-8")
        print(json.dumps(rows,indent=2))
