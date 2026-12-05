"""Reproduce the two offline Windows installs and suites from tracked source."""
import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
REPO = ROOT / "deerstalker-implementation"
CACHE = ROOT / "audit-work/remediation-20261203/wp01"
PIN = "cda5d624d292b1d9d47db9f18bad53e5d3a1bbdb"
BASE = "8c39a5d8b1181506da3c4fd3dd2b8930101e7398"

def git(*args):
    return subprocess.check_output(["git", "--no-optional-locks", "-C", REPO, *args])

def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()

def prep():
    if git("rev-parse","HEAD").decode().strip() != PIN:
        raise RuntimeError("Unexpected revision")
    tracked = git("ls-files","-z").decode().split("\0")[:-1]
    original = ROOT / "audit-work/remediation-20261203"
    evidence = {p.relative_to(ROOT).as_posix():sha(p) for d in (ROOT / "audit",original)
                for p in d.rglob("*") if p.is_file() and not any(
                k in p.relative_to(d).parts for k in ("fresh311","fresh314","wheels311","wheels314","build-wheels","__pycache__"))}
    fingerprints = {p:sha(REPO/p) for p in tracked}
    state = {"branch":git("branch","--show-current").decode().strip(),"head":PIN,
             "status":git("status","--short").decode(),"tracked_sha256":fingerprints,
             "worktrees":git("worktree","list","--porcelain").decode(),
             "commits":git("log","--reverse","--format=%H %s",BASE+"..HEAD").decode().splitlines(),
             "reference_status":subprocess.check_output(["git","--no-optional-locks","-C",ROOT/"deerstalker-reference","status","--short"]).decode(),
             "evidence_sha256":evidence,"zip_sha256":sha(ROOT/"Deerstalker-audit.zip")}
    (HERE/"before.json").write_text(json.dumps(state,indent=2),encoding="utf-8")
    for label,revision in (("current",PIN),("baseline",BASE)):
        archive = HERE/(label+".zip")
        git("archive","--format=zip","-o",str(archive),revision)
        with zipfile.ZipFile(archive) as z:
            for dest in (("app311","app314") if label=="current" else ("baseline",)):
                z.extractall(HERE/dest)

def main(profile, step):
    checkout = HERE/("app"+profile)
    private = checkout/".runtime"
    python = private/"venv/Scripts/python.exe"
    exe = ROOT/("audit-env311" if profile=="311" else "audit-env")/"Scripts/python.exe"
    store = HERE/("synthetic"+profile)
    store.mkdir(exist_ok=True)
    env = {k:v for k,v in os.environ.items() if not k.startswith(("GOOGLE_","GEMINI_","OLLAMA_","PORTABLE_","PYTHON","APP_"))}
    port = 18131 if profile=="311" else 18134
    env.update(PYTHONDONTWRITEBYTECODE="1",PYTHONUTF8="1",PYTHON_DOTENV_DISABLED="1",PIP_NO_INDEX="1",
               APP_DATA_DIR=str(store),APP_PORT=str(port),NO_PROXY="localhost,127.0.0.1")
    def run(name,cmd,cwd=checkout,timeout=600):
        begin=time.monotonic()
        with (HERE/(name+".log")).open("wb") as stream:
            try:
                cp=subprocess.run(cmd,cwd=cwd,env=env,stdout=stream,stderr=subprocess.STDOUT,timeout=timeout)
                code=cp.returncode
            except subprocess.TimeoutExpired:
                code="timeout"
        row=dict(label=name,command=[str(x) for x in cmd],cwd=str(cwd),exit=code,seconds=round(time.monotonic()-begin,3))
        with (HERE/(step+profile+".jsonl")).open("a",encoding="utf-8") as f: f.write(json.dumps(row)+"\n")
        print(row["label"],code,row["seconds"],flush=True)
        return code
    if step=="install":
        code=run("install"+profile,[exe,"tools/prepare_windows_runtime.py",private,"--sqlite-zip",CACHE/"sqlite-dll-win-x64-3540100.zip","--wheels",CACHE/"build-wheels",CACHE/("wheels"+profile)])
        if code: raise SystemExit(1)
    if step=="test":
        run("versions"+profile,[python,"-c","import sys,sqlite3,platform;print(sys.executable,sys.version,sqlite3.sqlite_version, platform.platform());print(sqlite3.connect(':memory:').execute('select sqlite_source_id()').fetchone())"])
        run("pip-check"+profile,[python,"-m","pip","check"])
        run("integrated"+profile,[python,"-m","unittest","discover","-v"])
        for module in ("db","archives","intents","prompts","extractors.text_docs","extractors.media_binary","pipeline.fast_pass","pipeline.detailed_pass"):
            env["APP_DATA_DIR"]=str(store/("selftest-"+module))
            run("selftest-"+module+profile,[python,"-m","app."+module,"--selftest"])
    if step=="baseline":
        run("baseline-stock"+profile,[python,"-m","unittest","-v","tests.test_end_to_end"],HERE/"baseline")
        run("baseline-archive"+profile,[python,"-m","app.archives","--selftest"],HERE/"baseline")

if __name__=="__main__":
    if sys.argv[1]=="prep":prep()
    else:main(sys.argv[2],sys.argv[1])
