"""Run native document and media parsers inside a bounded Windows job."""

from __future__ import annotations

from contextlib import contextmanager
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import threading
import uuid

PARSER_SECONDS = 30
PARSER_MEMORY = 768 * 1024**2
REPLY_BYTES = 16 * 1024**2
_slots = threading.BoundedSemaphore(2)


@contextmanager
def _handle(handle):
    try:
        yield handle
    finally:
        handle.Close()


def _windows_job():
    import win32job
    job = win32job.CreateJobObject(None, "Deerstalker-parser-" + uuid.uuid4().hex)
    limits = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
    limits["BasicLimitInformation"]["LimitFlags"] |= (
        win32job.JOB_OBJECT_LIMIT_JOB_MEMORY | win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    )
    limits["JobMemoryLimit"] = PARSER_MEMORY
    win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, limits)
    return job


def parse(record, settings, detail_level):
    from app.models import ContentPayload
    request = {"record": record.to_dict(), "detail": detail_level, "read_mb": settings.max_file_read_mb}
    return ContentPayload.model_validate_json(_run(settings, request))


def expand(record, settings, directory, budget):
    from app.models import FileRecord
    request = {"archive": record.to_dict(), "directory": directory, "max_depth": settings.max_archive_depth,
               "remaining": budget.remaining, "members": budget.members, "observations": budget.observations}
    result = json.loads(_run(settings, request))
    rows = [FileRecord.model_validate(row) for row in result["records"]]
    budget.remaining = result["remaining"]
    budget.members = result["members"]
    return rows


def _run(settings, request):
    import win32api
    import win32con
    import win32job

    if not _slots.acquire(timeout=PARSER_SECONDS):
        raise ValueError("native decoder capacity deadline expired")
    try:
        # The child blocks on stdin until the OS has attached its resource limits.
        env = {k: v for k, v in os.environ.items() if k.upper() in {
            "PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "SYSTEMDRIVE",
            "LOCALAPPDATA", "APPDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "NUMBER_OF_PROCESSORS",
        }}
        env.update(APP_DATA_DIR=str(Path(settings.app_data_dir).resolve()),
                   PYTHON_DOTENV_DISABLED="1", PYTHONUTF8="1", PYTHONNOUSERSITE="1",
                   PYTHONDONTWRITEBYTECODE="1")
        command = [sys.executable, "-m", "app.extractors.bounded_parser"]
        request = json.dumps(request).encode()
        with _handle(_windows_job()) as job:
            with subprocess.Popen(command, cwd=Path(__file__).resolve().parents[2], env=env,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  creationflags=subprocess.CREATE_NO_WINDOW) as child:
                try:
                    access = win32con.PROCESS_SET_QUOTA | win32con.PROCESS_TERMINATE
                    with _handle(win32api.OpenProcess(access, False, child.pid)) as handle:
                        win32job.AssignProcessToJobObject(job, handle)
                    reply, _ = child.communicate(request, timeout=PARSER_SECONDS)
                finally:
                    if child.poll() is None:
                        child.kill()
                if child.returncode != 0 or len(reply) > REPLY_BYTES:
                    raise ValueError("native decoder failed or exceeded its resource limit")
        return reply
    finally:
        _slots.release()


def _main():
    request = json.load(sys.stdin)
    # Native libraries may print diagnostics directly to stdout during import.
    # Reserve the original pipe solely for the length-checked result.
    pipe = os.dup(sys.stdout.fileno())
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    logging.getLogger("deerstalker").addHandler(logging.NullHandler())
    from app.models import FileRecord
    if "archive" in request:
        from app.archives import ExtractionBudget, _expand_one_archive
        source = FileRecord.model_validate(request["archive"])
        budget = ExtractionBudget(request["remaining"], observations=request["observations"])
        budget.members = request["members"]
        records = []
        _expand_one_archive(archive_path=source.path, archive_display_path=source.display_path,
                            extraction_root=request["directory"], depth=1, max_depth=max(1, request["max_depth"]),
                            budget=budget, source_archive_id=source.id, out=records)
        reply = json.dumps({"records": [r.to_dict() for r in records], "remaining": budget.remaining,
                            "members": budget.members}).encode()
    else:
        from app.config import Settings
        from app.extractors.media_binary import _extract_in_process
        settings = Settings.load(env_file=None)
        settings.max_file_read_mb = request["read_mb"]
        payload = _extract_in_process(FileRecord.model_validate(request["record"]), settings, request["detail"])
        reply = payload.model_dump_json().encode()
    if len(reply) > REPLY_BYTES:
        return 2
    with os.fdopen(pipe, "wb") as stream:
        stream.write(reply)
    return 0


if __name__ == "__main__":
    sys.exit(_main())
