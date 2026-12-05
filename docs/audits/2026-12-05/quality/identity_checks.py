"""Verify original named-file behavior and upstream model identity reporting."""
import json
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch
from common import HERE, setup, save

def main(mode):
    with tempfile.TemporaryDirectory(prefix="deerstalker-id-") as name:
        root=Path(name);setup(root)
        if mode=="baseline":
            sys.path.insert(0,str(HERE.parent/"control"/"baseline"))
        from app.config import get_settings
        from app.extractors.media_binary import extract_any
        from app.scanner import walk
        from app.log import logger
        try:
            if mode=="baseline":
                sources=root/"sources";sources.mkdir()
                for n in ("Dockerfile","README",".gitignore",".env.example","text.txt"):
                    (sources/n).write_text("VIOLET-ORCHID-91",encoding="utf-8")
                out={}
                for record in walk(str(sources),get_settings()):
                    p=extract_any(record,get_settings(),detail_level="fast")
                    out[Path(record.path).name]={"kind":p.kind,"text":p.text_excerpt}
                save("baseline-names.json",out)
            else:
                from app.ollama_client import OllamaClient
                from requests import Response
                requested="fixture-request:latest"
                actual="fixture-response:latest"
                def transport(method,base,path,**kwargs):
                    data={"/api/tags":{"models":[{"name":requested,"digest":"fixture-preflight"}]},
                           "/api/show":{"model_info":{"architecture":"fixture"},"capabilities":["completion"]},
                           "/api/generate":{"model":actual,"response":"{}","done":True}}[path]
                    r=Response();r.status_code=200;r._content=json.dumps(data).encode();return r
                with patch("app.ollama_client.request_direct",side_effect=transport):
                    result=OllamaClient(get_settings()).generate_text(system="Fixture",prompt="Fixture",model=requested)
                save("adapter-identity.json",{"request_field":requested,"generate_model_field":actual,
                     "preflight_digest":"fixture-preflight","attested_model":result.model,"attested_digest":result.digest})
        finally:
            for h in list(logger.handlers):h.close();logger.removeHandler(h)
            os.chdir(HERE)
if __name__=="__main__":main(sys.argv[1])
