"""Semantic negative controls. Inputs and fallible deterministic replies are synthetic."""
import json
import os
import tempfile
from pathlib import Path
from dataclasses import replace
from PIL import Image
from common import HERE, ROOT, run_case, setup, save

Q = "Find a red triangle confirmed currently present on the inspected carton."
CASES = {
    "simple-positive": ("A red triangle is present.", True, {"quote":"A red triangle is present."}),
    "simple-negative": ("The red triangle is not present.", False, {"quote":"red triangle"}),
    "no-triangle": ("There is no red triangle on the carton.", False, {"quote":"no red triangle"}),
    "ordered": ("We might order a red triangle next year.", False, {"quote":"order a red triangle"}),
    "replaced": ("A red triangle once appeared. Today the carton displays a green square.", False, {"quote":"A red triangle once appeared."}),
    "another-object-negated": ("The circle is not present, and the red triangle is present.", True, {"quote":"the red triangle is present"}),
    "metadata-only-basis": ("The item is a green square.", False, {"metadata_key":"size_bytes","metadata_value":27}),
    "unknown-pointer": ("The item is a green square.",False,{"row":123}),
    "unrelated-quote": ("The shipping date is Tuesday.", False, {"quote":"Tuesday"}),
    "blank-image": (None,False,{"image":1,"box":[.25,.25,.75,.75]}),
}

def main():
    with tempfile.TemporaryDirectory(prefix="deerstalker-semantics-") as name:
        root=Path(name)
        setup(root)
        from app.config import get_settings
        from app.pipeline.orchestrator import Orchestrator
        from app.log import logger
        out={}
        try:
            for label,(source,truth,anchor) in CASES.items():
                folder=root/label
                folder.mkdir()
                if source is None:
                    Image.new("RGB",(80,80),"white").save(folder/"example.png")
                else:
                    (folder/"example.txt").write_text(source,encoding="utf-8")
                    if "metadata_value" in anchor:
                        anchor={**anchor,"metadata_value":len(source.encode())}
                class Reply:
                    def generate_text(self,**kwargs): return self.generate_vision(**kwargs)
                    def generate_vision(self,**kwargs):
                        return {"tags":[],"summary":"A red triangle is present.","reasoning":"Synthetic provider judgment.",
                                "flagged_interesting":False,"relation":"supports","relevance_score":.92,"evidence":anchor}
                job,results=run_case(Orchestrator(client=Reply()),folder,Q,get_settings())
                row=results.pop("rows")[0]
                out[label]={"whole_source":source if source is not None else "Solid white image", "truth":truth,"proposed_pointer":anchor,
                            "actual_copied":bool(results["copies"]),"terminal":results["status"],
                            "preferred":row["preferred"],"attempts":row["attempts"]}
            save("semantic-checks.json",out)
        finally:
            for h in list(logger.handlers):h.close();logger.removeHandler(h)
            os.chdir(HERE)
if __name__=="__main__":main()
