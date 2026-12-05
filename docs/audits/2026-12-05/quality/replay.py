"""Recheck immutable fixture truth, actual exports and persisted attempts. Fresh cases each run."""
import base64
import io
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
import zipfile
from collections import Counter
from dataclasses import replace
from pathlib import Path

from PIL import Image
import docx
import openpyxl
from pptx import Presentation
from pptx.util import Inches
from common import HERE, HISTORICAL, SOURCE, run_case, save, setup, sha

MARKER="VIOLET-ORCHID-91"
class Sensor:
    def __init__(self):
        self.calls=[]

    def generate_text(self,system,prompt,model=None):
        return self.generate_vision(system,prompt,[],model)

    def generate_vision(self,system,prompt,images_b64,model=None):
        positive = MARKER in prompt
        evidence = {"quote":MARKER} if positive else {}
        blue = False
        for i,img in enumerate(images_b64,1):
            with Image.open(io.BytesIO(base64.b64decode(img))) as raw:
                rgb=raw.convert("RGB")
                r,g,b=rgb.getpixel((rgb.width//2,rgb.height//2))
                if b>140 and b-max(r,g)>80:
                    blue=True
                    positive=True
                    evidence={"image":i,"box":[.25,.25,.75,.75]}
                    break
        self.calls.append({"marker_in_prompt":MARKER in prompt,"blue_in_supplied_images":blue,
                           "bytes":len((system+prompt).encode()),"images":len(images_b64)})
        return {"relation":"supports" if positive else "absent","relevance_score":.9 if positive else .05,
                "evidence":evidence,"tags":[],"summary":"Deterministic detector",
                "reasoning":"Read submitted marker or center-color feature.","flagged_interesting":False}

def verify_frozen(root, truth):
    observed={}
    for path in root.rglob("*"):
        if not path.is_file():continue
        nm=path.relative_to(root).as_posix()
        if nm == "case.zip":
            with zipfile.ZipFile(path) as outer:
                for member in outer.infolist():
                    data=outer.read(member)
                    if member.filename=="folder.zip":
                        with zipfile.ZipFile(io.BytesIO(data)) as inner:
                            for sub in inner.infolist():
                                observed[nm+"/"+member.filename+"/"+sub.filename]=sha(inner.read(sub))
                    else:
                        observed[nm+"/"+member.filename]=sha(data)
        else:
            observed[nm]=sha(path.read_bytes())
    assert observed == truth["hashes"], set(observed)^set(truth["hashes"])
    return observed

def extra_fixtures(root):
    truth={}
    def put(nm,data,label):
        (root/nm).write_bytes(data if isinstance(data,bytes) else data.encode())
        truth[nm]=label
    for nm in ("Dockerfile","README",".gitignore",".env.example","text.txt"):
        put(nm,MARKER,True)
    for nm,prefix,suffix in (("middle.txt",6500,6500),("late.txt",7000,0),("early.txt",2,13000)):
        put(nm,("a"*prefix)+" "+MARKER+" "+("b"*suffix),True)
    put("counter.txt","violet orchid 19",False)
    for nm,encoding in (("no-bom.txt","utf-16-le"),("bom.txt","utf-16")):
        put(nm,MARKER.encode(encoding),True)
    doc=docx.Document()
    doc.add_paragraph("Routine information.")
    doc.sections[0].footer.paragraphs[0].text=MARKER
    doc.save(root/"footer.docx");truth["footer.docx"]=True
    doc=docx.Document()
    doc.add_paragraph("Routine information.")
    im=Image.new("RGB",(80,80),(20,40,210)); img=io.BytesIO();im.save(img,format="PNG")
    doc.add_picture(io.BytesIO(img.getvalue()));doc.save(root/"embedded.docx");truth["embedded.docx"]=True
    deck=Presentation();slide=deck.slides.add_slide(deck.slide_layouts[6])
    slide.shapes.add_picture(io.BytesIO(img.getvalue()), Inches(1), Inches(1))
    deck.save(root/"embedded.pptx");truth["embedded.pptx"]=True
    wb=openpyxl.Workbook(); wb.active["A1"]="unrelated";wb.active["A1"].comment=openpyxl.comments.Comment(MARKER,"fixture")
    wb.save(root/"comment.xlsx");wb.close();truth["comment.xlsx"]=True
    # Text concealed in ZIP is not duplicated as a top-level test fixture.
    return {"labels":truth,"hashes":{nm:sha((root/nm).read_bytes()) for nm in truth}}

def compact(root,case,truth):
    rows={}
    containers=[]
    for row in case.pop("rows"):
        obs=row["file"]
        nm=obs["display_path"].replace(chr(92),"/").removeprefix(root.as_posix()+"/")
        if nm not in truth["labels"] and obs["status"]=="skipped":
            containers.append({"name":nm,"reason":obs["error_message"]})
            continue
        rows[nm]={"truth":truth["labels"][nm],"observation_hash_ok":obs.get("observed_sha256")==truth["hashes"][nm],
                  "read_status":obs["read_status"],"coverage":obs["coverage"],"duplicate":row["duplicate"],
                  "preferred":[{k:p.get(k) for k in ("pass_type","relation","locator","affirmative","input_partial")} for p in row["preferred"]],
                  "attempts":[{"pass":a["pass_type"],"outcome":a["outcome"],"details":a["details"]} for a in row["attempts"]]}
    counts=Counter()
    abstain=[]
    for nm,label in truth["labels"].items():
        present=nm in case["copies"]
        counts[{(True,True):"TP",(True,False):"FN",(False,True):"FP",(False,False):"TN"}[label,present]]+=1
        if not present and any(a["outcome"] not in ("verified_match","explicit_negative") for a in rows[nm]["attempts"]):
            abstain.append(nm)
    case.update(metrics=counts,retrieval_abstentions=sorted(abstain),rows=rows,containers=containers,
                wrong_copies=[nm for nm,digest in case["copies"].items() if digest!=truth["hashes"][nm]])
    assert set(rows)==set(truth["labels"])
    return case

def main():
    out={"python":sys.executable,"sqlite":sqlite3.sqlite_version,"groups":[]}
    with tempfile.TemporaryDirectory(prefix="dsq-") as tmp:
        folder=Path(tmp);setup(folder)
        from app.config import get_settings
        from app.pipeline.orchestrator import Orchestrator
        from app.log import logger
        try:
            for name,modes in (("frozen",["bounded","bounded","deeper"]),("additional",["bounded","deeper"])):
                root=folder/name
                if name=="frozen":
                    shutil.copytree(HISTORICAL/"snapshot"/"quality-corpus",root)
                    truth=json.loads((HISTORICAL/"quality-truth.json").read_text(encoding="utf-8"))
                    out["rehashed_frozen"]=verify_frozen(root,truth)
                else:
                    root.mkdir()
                    truth=extra_fixtures(root)
                    out["additional_truth"]=truth
                settings=replace(get_settings(),max_file_read_mb=1,ollama_max_concurrency=1)
                for mode in modes:
                    sensor=Sensor()
                    job,case=run_case(Orchestrator(client=sensor),root,"Look for the audit marker or blue swatch.",settings,mode)
                    compact(root,case,truth)
                    case.update(group=name,mode=mode,calls=sensor.calls)
                    out["groups"].append(case)
                    save("replay.json",out)
        finally:
            for handler in list(logger.handlers):handler.close();logger.removeHandler(handler)
            os.chdir(HERE)
if __name__=="__main__":
    main()
