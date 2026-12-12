"""Perform one Shell copy in a child that can be stopped by the case owner."""

import json
from pathlib import Path
import sys


def copy(source_name, destination):
    import pythoncom
    from win32com.server.util import wrap
    from win32com.shell import shell, shellcon

    class CopySink:
        _com_interfaces_ = [shell.IID_IFileOperationProgressSink]
        _public_methods_ = [
            "StartOperations", "FinishOperations", "PreCopyItem", "PostCopyItem",
            "UpdateProgress", "ResetTimer", "PauseTimer", "ResumeTimer",
        ]
        completed = False

        def ignore_progress(self, *args):
            pass

        StartOperations = FinishOperations = PreCopyItem = UpdateProgress = ignore_progress
        ResetTimer = PauseTimer = ResumeTimer = ignore_progress

        def PostCopyItem(self, flags, source, folder, name, result, created):
            self.completed = result >= 0 and created is not None

    destination = Path(destination)
    source = shell.SHCreateItemFromParsingName(source_name, None, shell.IID_IShellItem)
    folder = shell.SHCreateItemFromParsingName(str(destination.parent), None, shell.IID_IShellItem)
    operation = pythoncom.CoCreateInstance(
        shell.CLSID_FileOperation, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IFileOperation
    )
    operation.SetOperationFlags(shellcon.FOF_NO_UI | shellcon.FOF_NORECURSION)
    sink = CopySink()
    operation.CopyItem(source, folder, destination.name, wrap(sink))
    operation.PerformOperations()
    return sink.completed and not operation.GetAnyOperationsAborted()


if __name__ == "__main__":
    source, destination = json.load(sys.stdin)
    sys.exit(0 if copy(source, destination) else 1)
