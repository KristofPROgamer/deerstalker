"""Model an asynchronous known-length transfer; observe when the normal staging path yields."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import threading

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE/"app311"))
os.environ.update(APP_DATA_DIR=str(HERE/"audit-logger"),PYTHON_DOTENV_DISABLED="1",GOOGLE_API_KEYS="",OLLAMA_API_KEYS="")
from app.portable_devices import _copy_item_to_record

def main():
    actual=b"known synthetic MTP note"
    finish=threading.Event()
    with tempfile.TemporaryDirectory(dir=HERE) as name:
        folder=Path(name)
        path=folder/"note.txt"
        def finish_copy():
            if finish.wait(5):path.write_bytes(actual)
        worker=threading.Thread(target=finish_copy)
        class Shell:
            def NameSpace(self,folder_name):return self
            def CopyHere(self,item,flags):
                path.write_bytes(bytes(len(actual)))
                worker.start()
        try:
            record=_copy_item_to_record(Shell(),type("Source",(),{"Size":len(actual)})(),folder,"fixture-device","note.txt","fixture/note.txt")
            seen=Path(record.path).read_bytes()
        finally:
            finish.set()
            worker.join()
        digest=lambda data:hashlib.sha256(data).hexdigest()
        result={"known_size":len(actual),"observed_size":len(seen),"record_status":record.status,
                "known_sha256":digest(actual),"sha256_at_return":digest(seen),"sha256_after_completion":digest(path.read_bytes()),
                "simulated_shell":"allocates final file length, asynchronously writes data after caller has received a FileRecord"}
        (HERE/"transfer.json").write_text(json.dumps(result,indent=2),"utf8")
if __name__=="__main__":main()
