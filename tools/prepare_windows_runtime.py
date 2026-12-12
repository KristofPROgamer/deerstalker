"""Install and launch the qualified private Windows runtime."""

import argparse
from contextlib import closing
import ctypes
import hashlib
import io
import os
from pathlib import Path
import platform
import runpy
import shutil
import subprocess
import sys
import urllib.request
import zipfile


SQLITE_URL = "https://www.sqlite.org/2026/sqlite-dll-win-x64-3540100.zip"
SQLITE_SHA3 = "c2d09c8babb9399277055c057c97a53f1ffd7c5f11d0c1f2118ffdfa39f2daa4"
SQLITE_DLL_SHA256 = "4b59d3cded9dc1608544160f3b4b10ac974c6ac0d6ffc23064e5f4c8dbd05aea"
SQLITE_SOURCE_ID = "2026-10-16 14:45:20 555e07ef33f69a0957d24d8e555b702464a131d6f1607f4c3c1e4551e8e6ca76"
PROFILES = {(3, 11, 7): "311", (3, 14, 4): "314"}


def supported_profile():
    profile = PROFILES.get(sys.version_info[:3])
    if (not profile or sys.implementation.name != "cpython" or os.name != "nt"
            or platform.machine().lower() not in {"amd64", "x86_64"} or sys.maxsize < 2**32):
        raise SystemExit("Use the full x64 CPython 3.11.7 or 3.14.4 Windows installation with Tcl/Tk.")
    return profile


def loaded_sqlite_path():
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel.GetModuleHandleW.restype = wintypes.HMODULE
    kernel.GetModuleFileNameW.argtypes = [wintypes.HMODULE, wintypes.LPWSTR, wintypes.DWORD]
    kernel.GetModuleFileNameW.restype = wintypes.DWORD
    module = kernel.GetModuleHandleW("sqlite3.dll")
    filename = ctypes.create_unicode_buffer(32768)
    length = kernel.GetModuleFileNameW(module, filename, len(filename)) if module else 0
    if not length or length >= len(filename):
        raise SystemExit("Could not identify the SQLite DLL loaded by this runtime.")
    return Path(filename.value)


def verify_runtime(destination, *, installing=False):
    profile = supported_profile()
    destination = destination.resolve()
    base = destination / "runtime"
    venv = destination / "venv"
    if (not installing and (destination / "INSTALL_INCOMPLETE").exists()):
        raise SystemExit("The private runtime installation is incomplete. See WINDOWS_RUNTIME.md.")
    if (Path(sys.executable).resolve() != (venv / "Scripts/python.exe").resolve()
            or Path(sys.prefix).resolve() != venv or Path(sys.base_prefix).resolve() != base):
        raise SystemExit("Start Deerstalker with the prepared private runtime. See WINDOWS_RUNTIME.md.")

    expected = base / "DLLs/sqlite3.dll"
    try:
        # Check the on-disk bytes before importing the native extension.
        with expected.open("rb") as binary:
            digest = hashlib.file_digest(binary, "sha256").hexdigest()
        if digest != SQLITE_DLL_SHA256:
            raise SystemExit("The private SQLite DLL does not match the qualified build. See WINDOWS_RUNTIME.md.")
        import sqlite3
        import _tkinter  # Ensure the native desktop binding is loadable.

        if loaded_sqlite_path().resolve() != expected.resolve():
            raise SystemExit("A different SQLite DLL was loaded. Rebuild the private runtime.")
        with closing(sqlite3.connect(":memory:")) as connection:
            source_id = connection.execute("SELECT sqlite_source_id()").fetchone()[0]
        if sqlite3.sqlite_version != "3.54.1" or source_id != SQLITE_SOURCE_ID:
            raise SystemExit("SQLite build differs from the qualified release. See WINDOWS_RUNTIME.md.")
    except (ImportError, OSError) as exc:
        raise SystemExit("The private runtime is missing a required native component. See WINDOWS_RUNTIME.md.") from exc
    print(f"Verified CPython {sys.version.split()[0]}, SQLite {sqlite3.sqlite_version} ({profile}).", flush=True)


def install(args):
    profile = supported_profile()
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
    validator = ("import runpy,sys; from pathlib import Path; "
                 "runpy.run_path(sys.argv[1])['verify_runtime'](Path(sys.argv[2]), installing=True)")
    run(python, "-I", "-c", validator, Path(__file__).resolve(), dest)
    locks = Path(__file__).resolve().parents[1] / "requirements"
    pip = [python, "-I", "-m", "pip", "install", "--require-hashes", "--no-cache-dir"]
    if args.wheels:
        pip += ["--no-index"]
        for directory in args.wheels:
            pip += ["--find-links", directory.resolve()]
    run(*pip, "--only-binary=:all:", "-r", locks / "windows-build.lock")
    run(*pip, "--no-build-isolation", "-r", locks / f"windows-x64-py{profile}.lock")
    run(python, "-I", "-m", "pip", "check")
    (dest / "INSTALL_INCOMPLETE").unlink()
    print(python)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="New directory for the private Python base and application venv")
    parser.add_argument("--sqlite-zip", type=Path, help="Use a previously downloaded official ZIP")
    parser.add_argument("--wheels", nargs="+", type=Path, help="Offline directories with all locked artifacts")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--verify", action="store_true", help="Check the installed private runtime")
    mode.add_argument("--launch", action="store_true", help="Check the runtime and start the desktop")
    args = parser.parse_args()
    if args.verify or args.launch:
        verify_runtime(args.destination)
        if args.launch:
            checkout = Path(__file__).resolve().parents[1]
            main = checkout / "main.py"
            sys.path.insert(0, str(checkout))
            sys.argv = [str(main), "--start-ollama"]
            runpy.run_path(str(main), run_name="__main__")
    else:
        install(args)
