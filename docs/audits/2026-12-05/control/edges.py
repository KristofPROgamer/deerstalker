"""Case search with real Unicode names and a synchronized growing text input."""
import builtins
import gc
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import tracemalloc
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE/"app311"))
os.environ.update(APP_DATA_DIR=str(HERE/"audit-logger"),PYTHON_DOTENV_DISABLED="1")
from app.extractors import text_docs
from app import db
from tests.test_case_store import case,source

with tempfile.TemporaryDirectory(dir=HERE) as tmp:
    root=Path(tmp)
    store=db.Store(root/"case.db")
    handle,job=case(store)
    record=source(17)
    record.display_path="ÁRVÍZ.txt"
    handle.upsert_file(record)
    search={q:handle.page_sources(q=q)["total"] for q in ["ÁRVÍZ","árvíz","ÁrVÍz",".TXT"]}
    textpath=root/"growing.txt"
    textpath.write_bytes(b"a"*65536)
    read_started=threading.Event()
    grown=threading.Event()
    def writer():
        if not read_started.wait(3):return
        with builtins.open(textpath,"ab") as f:f.write(b"b"*65537)
        grown.set()
    class Observed:
        def __init__(self,*args):self.handle=builtins.open(*args)
        def __enter__(self):return self
        def __exit__(self,*_):self.handle.close()
        def read(self,n):
            part=self.handle.read(n)
            if not read_started.is_set():
                read_started.set()
                assert grown.wait(3)
            return part
    thread=threading.Thread(target=writer)
    thread.start()
    with patch.object(text_docs,"open",Observed,create=True):
        body,cut=text_docs._read_capped_bytes(textpath,131072)
    thread.join(3)
    tiny=root/"tiny.txt"
    tiny.write_bytes(b"x"*512)
    gc.collect();tracemalloc.start()
    tiny_body,tiny_cut=text_docs._read_capped_bytes(tiny,100*1024**2)
    _,peak=tracemalloc.get_traced_memory();tracemalloc.stop()
    result={"case_search_matches":search,"growing":{"disk_bytes":textpath.stat().st_size,"returned":len(body),"truncated":cut,
            "expected_prefix":body==b"a"*65536+b"b"*65536},"tiny":{"size":len(tiny_body),"truncated":tiny_cut,"peak_python_bytes":peak}}
    (HERE/"edges.json").write_text(json.dumps(result,indent=2),"utf8")
    print(result)
