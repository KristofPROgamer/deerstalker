"""Build a private CPython base and venv using the qualified Windows SQLite DLL."""

import argparse
import hashlib
import io
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import urllib.request
import zipfile


SQLITE_URL = "https://www.sqlite.org/2026/sqlite-dll-win-x64-3540100.zip"
SQLITE_SHA3 = "c2d09c8babb9399277055c057c97a53f1ffd7c5f11d0c1f2118ffdfa39f2daa4"
PROFILES = {(3, 11, 7): "311", (3, 14, 4): "314"}


def install(args):
    profile = PROFILES.get(sys.version_info[:3])
    if not profile or os.name != "nt" or platform.machine().lower() not in {"amd64", "x86_64"} or sys.maxsize < 2**32:
        raise SystemExit("Use the full x64 CPython 3.11.7 or 3.14.4 Windows installation with Tcl/Tk.")
    source = Path(sys.base_prefix)
    dest = args.destination.resolve()
    if dest.exists() or dest.is_relative_to(source):
        raise SystemExit("Choose a new directory outside the base Python installation.")
    if args.sqlite_zip:
        data = args.sqlite_zip.read_bytes()
    else:
        with urllib.request.urlopen(SQLITE_URL, timeout=60) as response:
            data = response.read(4 * 1024 * 1024)
    if hashlib.sha3_256(data).hexdigest() != SQLITE_SHA3:
        raise SystemExit("SQLite archive has an unexpected digest.")
    base = dest / "runtime"
    base.mkdir(parents=True)
    (dest / "INSTALL_INCOMPLETE").touch()
    for filename in ("python.exe", "pythonw.exe", "LICENSE.txt"):
        shutil.copy2(source / filename, base)
    for dll in source.glob("*.dll"):
        shutil.copy2(dll, base)
    for directory in ("Lib", "DLLs", "tcl"):
        shutil.copytree(source / directory, base / directory, ignore=shutil.ignore_patterns(
            "site-packages", "__pycache__", "test", "tests",
        ))
    (base / "Lib/site-packages").mkdir(exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        (base / "DLLs/sqlite3.dll").write_bytes(archive.read("sqlite3.dll"))
    python = dest / "venv/Scripts/python.exe"
    clean_env = dict(os.environ, PYTHONNOUSERSITE="1", PIP_DISABLE_PIP_VERSION_CHECK="1")
    for option in ("PYTHONPATH", "PYTHONHOME"):
        clean_env.pop(option, None)
    def run(*command):
        subprocess.run(command, env=clean_env, check=True)
    run(base / "python.exe", "-I", "-m", "venv", dest / "venv")
    run(python, "-I", "-c", "import sqlite3, tkinter; assert sqlite3.sqlite_version == '3.54.1', sqlite3.sqlite_version")
    locks = Path(__file__).resolve().parents[1] / "requirements"
    pip = [python, "-I", "-m", "pip", "install", "--require-hashes", "--no-cache-dir"]
    if args.wheels:
        pip += ["--no-index"]
        for directory in args.wheels:
            pip += ["--find-links", directory.resolve()]
    run(*pip, "-r", locks / "windows-build.lock")
    run(*pip, "--no-build-isolation", "-r", locks / f"windows-x64-py{profile}.lock")
    run(python, "-I", "-m", "pip", "check")
    (dest / "INSTALL_INCOMPLETE").unlink()
    print(python)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="New directory for the private Python base and application venv")
    parser.add_argument("--sqlite-zip", type=Path, help="Use a previously downloaded official ZIP")
    parser.add_argument("--wheels", nargs="+", type=Path, help="Offline directories with all locked artifacts")
    install(parser.parse_args())
