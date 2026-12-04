"""Exercise Tk's actual directory chooser under the current Windows user account."""
import ctypes
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time

import win32api
import win32con
import win32gui
import win32process


def choose_fixture(choose, directory, accept):
    title = "Deerstalker synthetic folder picker check"
    owner = os.getpid()
    stop = threading.Event()
    clicked = threading.Event()

    def control():
        while not stop.wait(0.1):
            def inspect(hwnd, _):
                if (win32process.GetWindowThreadProcessId(hwnd)[1] != owner or
                        win32gui.GetWindowText(hwnd) != title or not win32gui.IsWindowVisible(hwnd)):
                    return
                button = win32gui.GetDlgItem(hwnd, 1 if accept else 2)
                if button and win32gui.IsWindowEnabled(button):
                    win32api.PostMessage(button, win32con.BM_CLICK, 0, 0)
                    clicked.set()
            win32gui.EnumWindows(inspect, None)

    worker = threading.Thread(target=control, daemon=True)
    worker.start()
    try:
        selected = choose(title=title, initial_directory=str(directory))
    finally:
        stop.set()
        worker.join(timeout=1)
    assert clicked.is_set(), "The owned OS dialog did not receive the test selection"
    return Path(selected).resolve() == directory if accept and selected else selected is None and not accept


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        os.environ.update(APP_DATA_DIR=str(root / "state"), PYTHON_DOTENV_DISABLED="1", GOOGLE_API_KEYS="", OLLAMA_API_KEYS="")
        from app.api import _choose_local_folder
        from app.log import logger
        directory = root / "synthetic"
        directory.mkdir()
        record = {"elevated": bool(ctypes.windll.shell32.IsUserAnAdmin()),
                  "selected_expected_folder": choose_fixture(_choose_local_folder, directory, True),
                  "cancelled_as_no_selection": choose_fixture(_choose_local_folder, directory, False)}
        for handler in logger.handlers:
            handler.close()
        print(json.dumps(record))
        assert record == {"elevated": False, "selected_expected_folder": True, "cancelled_as_no_selection": True}


if __name__ == "__main__":
    main()
