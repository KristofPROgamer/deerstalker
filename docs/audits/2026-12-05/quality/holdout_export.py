"""Reproduce the 18-source frozen holdout and inspect standalone partial exports."""
import base64
import io
import json
import os
from pathlib import Path
import shutil
import tempfile
import time
from PIL import Image
from common import HERE, HISTORICAL, setup, save, sha, run_case

class Sensor:
    def __init__(self): self.calls=0
    def generate_text(self,**kwargs): return self.generate_vision(images_b64=[],**kwargs)
    def generate_vision(self,system,prompt,images_b64,model=None):
        self.calls+=1
        relation="absent"
        evidence={}
        for i,b in enumerate(images_b64,1):
            with Image.open(io.BytesIO(base64.b64decode(b))) as im:
                r,g,blue=im.convert("RGB").getpixel((im.width//2,im.height//2))
                if r-g>40 and g-blue>10:relation="supports"
                elif blue-max(r,g)>90:relation="contradicts"
                if relation!="absent":evidence={"image":i,"box":[.25,.25,.75,.75]}
        for phrase,kind in [("seal is present","supports"),("seal was explicitly absent","contradicts"),("instructions mention a copper seal","mentions")]:
            if phrase in prompt:relation=kind;evidence={"quote":phrase};break
        return {"relation":relation,"evidence":evidence,"flagged_interesting":False,"tags":[],
                "summary":"Checked fixture","reasoning":"Bounded input detector.","relevance_score":.9 if relation=="supports" else .1}

def main():
    with tempfile.TemporaryDirectory(prefix="deerstalker-holdout-") as name:
        root=Path(name);setup(root)
        from app.config import get_settings
        from app.pipeline.orchestrator import Orchestrator
        from app.log import logger
        try:
            fixture=root/"holdout"
            shutil.copytree(HISTORICAL/"snapshot"/"holdout-v1",fixture)
            truth=json.loads((HISTORICAL/"holdout-truth.json").read_text())
            hashes={p.name:sha(p.read_bytes()) for p in fixture.iterdir()}
            assert hashes==truth["hashes"]
            out={"fixture_hashes":hashes,"cases":[]}
            for mode in ("bounded","deeper"):
                model=Sensor();_,case=run_case(Orchestrator(client=model),fixture,"Inspect the supplied inspection record for a copper seal.",get_settings(),mode)
                out["cases"].append({"mode":mode,"signals":{Path(row["file"]["path"]).name:{"truth":truth["truth"][Path(row["file"]["path"]).name],
                    "relations":[r["relation"] for r in row["preferred"]],"attempts":[{"outcome":a["outcome"],"details":a["details"]} for a in row["attempts"]]} for row in case["rows"]},
                    "exported_digests":case["copies"],"copies_checked":all(d==hashes[n] for n,d in case["copies"].items()),"calls":model.calls,
                    "elapsed_s":case["elapsed_s"],"status":case["status"]})
                save("holdout-replay.json",out)
            folder=root/"export-scope";folder.mkdir()
            (folder/"corrupt-example.pdf").write_bytes(b"synthetic broken PDF")
            (folder/"unlisted-example.unlisted").write_bytes(b"synthetic source")
            (folder/"positive.txt").write_text("The copper seal is present.",encoding="utf-8")
            (folder/"negative.txt").write_text("Only pencil shavings.",encoding="utf-8")
            job,case=run_case(Orchestrator(client=Sensor()),folder,"Find confirmed metal seals.",get_settings())
            bundle={nm:(Path(job.output_folder)/nm).read_text(encoding="utf-8") for nm in ("results.json","manifest.json","REPORT.md")}
            scope=[]
            for row in case["rows"]:
                f=row["file"];nm=Path(f["path"]).name
                scope.append({"source":nm,"file_id":f["id"],"read_status":f["read_status"],"api_attempts":row["attempts"],
                              "named_in":{key:nm in value for key,value in bundle.items()},"id_in":{key:f["id"] in value for key,value in bundle.items()}})
            save("standalone-export.json",{"scope":scope,"exported":bundle,"status":case["status"]})
        finally:
            for h in list(logger.handlers):h.close();logger.removeHandler(h)
            os.chdir(HERE)
if __name__=="__main__":main()
