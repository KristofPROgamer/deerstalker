"""Reproduce the previous deterministic benchmark against both Git archives."""
from pathlib import Path
import json
import os
import platform
import sqlite3
import statistics
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parent
workspace = root.parents[2]
original = workspace / "audit-work/remediation-20261203/qualification/qualification_release.py"
driver = root / "benchmark_child.py"
driver.write_text(original.read_text(encoding="utf-8").replace('HERE/"snapshot"/target', 'HERE/target'), encoding="utf-8")
result = {"python": sys.version, "executable": sys.executable, "sqlite": sqlite3.sqlite_version,
          "platform": platform.platform(), "runs": []}
schedule = [(which, n, 1, 0) for cycle in range(5) for n in (12,96,384)
            for which in (("baseline","candidate") if cycle % 2 == 0 else ("candidate","baseline"))]
schedule += [("candidate",24,2,.05)]
out = root / "bench-resumed.json"
result = json.loads((root / "bench.json").read_text(encoding="utf-8"))
assert result["executable"] == sys.executable and result["sqlite"] == sqlite3.sqlite_version
assert [(r["target"],r["files"],r["jobs"],r["model_delay"]) for r in result["runs"]] == schedule[:len(result["runs"])]
for which, n, jobs, delay in schedule[len(result["runs"]):]:
    with tempfile.TemporaryDirectory(prefix="deerstalker-independent-") as tmp:
        env = {k:v for k,v in os.environ.items() if not k.startswith(("GOOGLE_", "GEMINI_", "OLLAMA_", "PORTABLE_"))}
        env.update(APP_DATA_DIR=str(Path(tmp)/"data"), PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1",
                   PYTHON_DOTENV_DISABLED="1", OLLAMA_HOST="http://127.0.0.1:11434")
        cp = subprocess.run([sys.executable,str(driver),"child",which,"bench",str(n),str(jobs),str(delay)],
                            cwd=tmp,env=env,capture_output=True,text=True,encoding="utf-8",timeout=600)
        if cp.returncode:
            raise RuntimeError(cp.stderr[-2000:] + cp.stdout[-500:])
        row = json.loads(cp.stdout.splitlines()[-1])
        result["runs"].append(row)
        out.write_text(json.dumps(result,indent=2),encoding="utf-8")
        print(len(result["runs"]), which, n, row["elapsed_s"], flush=True)
result["medians"] = {}
for n in (12,96,384):
    for which in ("baseline","candidate"):
        items = [r for r in result["runs"] if r["target"] == which and r["files"] == n]
        result["medians"][which+"-"+str(n)] = {k:statistics.median(r[k] for r in items)
              for k in ("elapsed_s","rss_peak_mib","first_commit_s")}
out.write_text(json.dumps(result,indent=2),encoding="utf-8")
