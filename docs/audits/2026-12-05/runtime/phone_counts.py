"""Reconcile synthetic mixed-case totals using the inherited Shell transport seam."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

root=Path(__file__).resolve().parent
sys.path.insert(0,str(root/"candidate"))
sys.dont_write_bytecode=True
with tempfile.TemporaryDirectory() as tmp:
    os.environ.update(APP_DATA_DIR=tmp,PYTHON_DOTENV_DISABLED="1",GOOGLE_API_KEYS="",OLLAMA_API_KEYS="")
    from app.pipeline.orchestrator import Orchestrator
    from tests.test_staging import StagingTest
    real=Orchestrator.get_progress
    snapshot={}
    def observe(self,case_id):
        state=real(self,case_id)
        if state["status"]=="done":
            case=self.store_for(case_id)
            snapshot.update(counts=state["counts"],source_rows=len(case.get_files_for_job(case_id)),
                            attempts=len(case.get_attempts()),preferred_matches=case.matched_count())
        return state
    with patch.object(Orchestrator,"get_progress",observe):
        test=StagingTest("test_two_phone_batches_and_local_source_preserve_copy_bytes")
        res=unittest.TextTestRunner().run(unittest.TestSuite([test]))
    (root/"phone-counts.json").write_text(json.dumps(snapshot,indent=2),encoding="utf-8")
    from app.log import logger
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()
    if not res.wasSuccessful() or not snapshot:sys.exit(1)
