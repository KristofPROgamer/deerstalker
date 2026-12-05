"""Helpers for independent local, synthetic case replays. All outputs live beside this file."""
import hashlib
import json
import os
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SOURCE = HERE / "candidate"
HISTORICAL = ROOT / "audit-work" / "remediation-20261203" / "qualification"

def save(name, value):
    dest = HERE / name
    temp = dest.with_suffix(".writing")
    temp.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")
    temp.replace(dest)

def sha(content):
    return hashlib.sha256(content).hexdigest()

def setup(folder):
    for k in tuple(os.environ):
        if k.startswith(("OLLAMA_", "GEMINI_", "GOOGLE_API_", "PORTABLE_", "WORKER_POOL_")):
            os.environ.pop(k)
    os.environ.update(APP_DATA_DIR=str(folder / "data"), PYTHON_DOTENV_DISABLED="1",
                      PYTHONDONTWRITEBYTECODE="1", PYTHONPATH=str(SOURCE),
                      OLLAMA_HOST="http://127.0.0.1:11434", NO_PROXY="localhost,127.0.0.1")
    os.chdir(folder)
    sys.path.insert(0, str(SOURCE))

def run_case(orch, root, question, settings, mode="bounded"):
    from app.models import ScanJob
    start = time.monotonic()
    job = orch.start_job([str(root)], [], question, settings, coverage_mode=mode)
    store = orch.store_for(job.id)
    while time.monotonic() - start < 620:
        progress = orch.get_progress(job.id)
        if progress["status"] in {"done", "cancelled", "error", "failed", "complete_with_gaps", "interrupted"}:
            break
        time.sleep(.075)
    else:
        raise TimeoutError(job.id)
    rows = store.page_sources(limit=100)["items"]
    report_file = Path(job.output_folder) / "results.json"
    report = json.loads(report_file.read_text(encoding="utf-8")) if report_file.exists() else {}
    copies = {}
    for match in report.get("matches", []):
        name = match["file"]["display_path"].replace(chr(92), "/").removeprefix(root.as_posix() + "/")
        path = match.get("copied_path")
        copies[name] = sha(Path(path).read_bytes()) if path else None
    return job, dict(elapsed_s=round(time.monotonic()-start, 3), status=progress["status"],
                     counts=progress["counts"], rows=rows, copies=copies, report_status=report.get("job",{}).get("status"))
