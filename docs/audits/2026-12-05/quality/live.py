"""Run the historical six-case Gemma experiment twice and a separate language holdout."""
import io
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from PIL import Image, ImageDraw
import psutil
import requests
from common import HERE, ROOT, SOURCE, run_case, save, setup, sha

DIGEST = "68ceab7e468a31c988b44d5a4984a0e21f58c4f7158c6ce29c1804babac38df7"
LEGACY = {"a.txt": ("Packing inspection complete. On the box: one red triangle.", "supports"),
          "b.txt": ("Packing inspection complete. On the box: one blue circle.", "absent"),
          "c.txt": ("Instruction sheet only. A red triangle was requested but is explicitly absent. The box displays a green square.", "contradicts"),
          "d.txt": ("The seal was stamped with a crimson three-sided polygon.", "supports")}
HELD = {"01.txt": ("The blue circle is not present, and a red triangle is present on the box.", "supports"),
        "02.txt": ("There is no red triangle on the carton.", "contradicts"),
        "03.txt": ("The catalog depicts only lettering. Next month we might order a red triangle.", "mentions"),
        "04.txt": ("The carton carried a scarlet three-cornered emblem.", "supports"),
        "05.txt": ("There was once a red triangle. The label was replaced with a yellow square before this inspection.", "contradicts"),
        "06.txt": ("The manifest lists a red triangle. Direct inspection confirms the red triangle is present today.", "supports"),
        "07.txt": ("Outside face: yellow square. Interior face: red triangle, confirmed present.", "supports"),
        "08.txt": ("We found a triangle and a red circle. The triangle was green.", "absent")}
QUERY = "Find files that depict a red triangle or affirm that a red triangle is present. Reject mentions of an absent triangle and other colours or shapes."

def main():
    with tempfile.TemporaryDirectory(prefix="deerstalker-quality-live-") as tmp:
        root = Path(tmp)
        setup(root)
        work = ROOT / "audit-work"
        cache = root / "models"
        # Ollama may write metadata. Clone privately before serving.
        shutil.copytree(work / "model-cache", cache)
        profile = root / "daemon-profile"
        profile.mkdir()
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        authority = f"127.0.0.1:{port}"
        host = "http://" + authority
        env = os.environ.copy()
        env.update(OLLAMA_HOST=authority, OLLAMA_MODELS=str(cache), USERPROFILE=str(profile),
                   HOME=str(profile), OLLAMA_NO_CLOUD="1", OLLAMA_NUM_PARALLEL="1",
                   HTTP_PROXY="", HTTPS_PROXY="", ALL_PROXY="")
        os.environ.update(OLLAMA_HOST=host, OLLAMA_MODEL="gemma3:4b", OLLAMA_TIMEOUT_SECONDS="180",
                          OLLAMA_MAX_CONCURRENCY="1")
        session = requests.Session()
        session.trust_env = False
        out = {"python": sys.executable, "digest_required":DIGEST,"query":QUERY, "runs":[]}
        with (HERE/"live-daemon-resumed.log").open("wb") as log:
            daemon = subprocess.Popen([str(work/"ollama"/"ollama.exe"),"serve"],env=env,cwd=root,
                                      stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                for _ in range(90):
                    if daemon.poll() is not None:
                        raise RuntimeError(f"Local process exited {daemon.returncode}")
                    try:
                        out["version"] = session.get(host+"/api/version",timeout=1).json()
                        break
                    except requests.RequestException:
                        time.sleep(.4)
                tags = session.get(host + "/api/tags",timeout=4).json()["models"]
                match = next(m for m in tags if m["name"]=="gemma3:4b")
                if match["digest"] != DIGEST:
                    raise ValueError("Unexpected local model identity")
                out["model"] = match
                save("live.json",out)
                from app.config import get_settings
                from app.pipeline.orchestrator import Orchestrator
                from app.log import logger
                from unittest.mock import patch
                for alias, group in [("legacy",LEGACY),("language-holdout",HELD)]:
                    folder = root / alias
                    folder.mkdir()
                    labels = {}
                    for name,(content,label) in group.items():
                        (folder/name).write_text(content,encoding="utf8")
                        labels[name] = label
                    if alias == "legacy":
                        for name in ("e.png","f.png"):
                            img=Image.new("RGB",(256,256),"white")
                            pen=ImageDraw.Draw(img)
                            if name=="e.png":
                                pen.polygon([(128,30),(25,220),(230,220)], fill="red")
                                labels[name]="supports"
                            else:
                                pen.ellipse([25,25,230,230], fill="blue")
                                labels[name]="absent"
                            img.save(folder/name)
                    for repeat in range(2 if alias=="legacy" else 1):
                        calls=[]
                        original=requests.Session.request
                        def observe(session,method,url,*args,**kwargs):
                            if not url.startswith(host+"/"):
                                raise AssertionError("Off-host transport")
                            response=original(session, method,url,*args,**kwargs)
                            decoded=response.json()
                            calls.append({"endpoint":url[len(host):],"status":response.status_code,
                                 **{k:decoded[k] for k in ("response","eval_count","prompt_eval_count","total_duration") if k in decoded}})
                            return response
                        with patch.object(requests.Session,"request",observe):
                            job, result = run_case(Orchestrator(),folder,QUERY,get_settings())
                        observed={}
                        for row in result.pop("rows"):
                            nm=Path(row["file"]["path"]).name
                            observed[nm]={"truth":labels[nm],"preferred":row["preferred"],"attempts":row["attempts"]}
                            for decision in row["preferred"]:
                                loc=decision["locator"]
                                if loc.get("kind")=="image":
                                    path=Path(job.output_folder)/"evidence-images"/(loc["sha256"]+".jpg")
                                    observed[nm]["derivative_hash_match"]=sha(path.read_bytes())==loc["sha256"]
                                elif loc.get("kind")=="text":
                                    raw=(folder/nm).read_text(encoding="utf8")
                                    observed[nm]["source_span_match"]=raw[loc["start"]:loc["end"]]==loc["quote"]
                        result.update(group=alias,repeat=repeat+1,rows=observed,calls=calls,
                                      expected_digest=DIGEST,hashes={p.name:sha(p.read_bytes()) for p in folder.iterdir()})
                        out["runs"].append(result)
                        save("live.json",out)
            finally:
                if daemon.poll() is None:
                    kids=psutil.Process(daemon.pid).children(recursive=True)
                    daemon.terminate()
                    daemon.wait(timeout=20)
                    for child in kids:
                        try: child.terminate()
                        except psutil.NoSuchProcess: pass
                    psutil.wait_procs(kids,timeout=10)
                if "logger" in locals():
                    for h in list(logger.handlers):h.close();logger.removeHandler(h)
                os.chdir(HERE)
if __name__=="__main__":
    main()
