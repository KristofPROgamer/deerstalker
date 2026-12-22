"""Build the two standalone notebook clients. Run with --check to detect drift."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import textwrap

ROOT = Path(__file__).resolve().parents[1]
OUTPUTS = {"worker": "DEERSTALKER_AGENT_COLAB.ipynb", "router": "DEERSTALKER_ROUTER_COLAB.ipynb"}


def _cell(kind, ident, text):
    cell = {"cell_type": kind, "id": ident, "metadata": {"id": ident},
            "source": textwrap.dedent(text).strip().splitlines(keepends=True)}
    if kind == "code":
        cell.update(execution_count=None, outputs=[])
    return cell


def _bundle(role):
    names = ["__init__.py", "wire.py", "services.py", "host.py"]
    if role == "worker":
        names.append("engine.py")
    files = {f"agentkit/{name}": (ROOT / "agentkit" / name).read_text("utf-8") for name in names}
    files["requirements.lock"] = (ROOT / "requirements/colab-linux-amd64.lock").read_text("utf-8")
    sha = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
    lines = ["#@title 2 · Verify embedded runtime sources", "# Source files are plain strings until installation.",
             "import hashlib, json", "SOURCE = {"]
    lines += ["    " + repr(path) + ": " + repr(body) + "," for path, body in files.items()]
    lines += ["}", f"BUILD = {sha!r}",
              "if hashlib.sha256(json.dumps(SOURCE, sort_keys=True).encode()).hexdigest() != BUILD:",
              "    raise RuntimeError('Embedded sources changed. Upload the original notebook again.')",
              "print('Verified the embedded files for build', BUILD[:12])"]
    return "\n".join(lines)


_SETUP = r'''
#@title 3 · Install isolated dependencies and prepare session controls
import atexit, getpass, os, platform, secrets, shutil, signal, subprocess, sys, tarfile, tempfile
from pathlib import Path

def _install():
    if (platform.system(), platform.machine(), sys.implementation.name) != ("Linux", "x86_64", "cpython"):
        raise RuntimeError("Use a Linux x86_64 runtime with CPython.")
    if sys.version_info[:2] not in {(3, 11), (3, 12), (3, 13), (3, 14)}:
        raise RuntimeError("Choose a Python 3.11 to 3.14 runtime.")
    if ROLE == "worker" and not hasattr(tarfile, "data_filter"):
        raise RuntimeError("Use a patched Python runtime with safe tar extraction support.")
    if not shutil.which("dpkg-deb"):
        raise RuntimeError("Use a Debian or Ubuntu runtime with dpkg-deb.")
    if globals().get("SESSION") is not None and SESSION.poll() is None:
        raise RuntimeError("A session is already running. Use the controls at the bottom.")
    base = globals().get("RUNTIME")
    if base is not None and (base / ".build").is_file() and (base / ".build").read_text() == BUILD:
        return base
    base = Path(tempfile.mkdtemp(prefix="deerstalker-", dir="/content" if Path("/content").is_dir() else None))
    for path, source in SOURCE.items():
        dest = base / path
        dest.parent.mkdir(exist_ok=True)
        dest.write_text(source, encoding="utf-8", newline="\n")
    print("Installing verified wheels into a private directory. The kernel and its GPU stack stay unchanged.")
    subprocess.run([sys.executable, "-I", "-m", "pip", "--isolated", "install", "--quiet",
                    "--disable-pip-version-check", "--no-compile",
                    "--only-binary=:all:", "--require-hashes", "--target", str(base / "libs"),
                    "-r", str(base / "requirements.lock")], check=True, timeout=300)
    (base / ".build").write_text(BUILD)
    return base

RUNTIME = _install()
SESSION = None

def _stop():
    global SESSION
    proc, SESSION = SESSION, None
    if proc is None:
        return
    try:
        if proc.poll() is None:
            proc.stdin.write('{"op":"stop"}\n')
            proc.stdin.flush()
            proc.wait(timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait(timeout=10)
    finally:
        proc.stdin.close()
        proc.stdout.close()

def _rpc(op, **fields):
    if SESSION is None or SESSION.poll() is not None:
        raise RuntimeError("Start the notebook session first.")
    try:
        return _exchange(op, fields)
    except (KeyboardInterrupt, OSError, EOFError, ValueError):
        # A late reply must never answer a subsequent operation, especially an invitation.
        _stop()
        raise RuntimeError("Session interrupted. Restart from step 4.") from None

def _exchange(op, fields):
    SESSION.stdin.write(json.dumps(dict(fields, op=op)) + "\n")
    SESSION.stdin.flush()
    while True:
        row = SESSION.stdout.readline()
        if not row:
            raise EOFError
        event = json.loads(row)
        if not isinstance(event, dict):
            raise ValueError
        if "progress" in event:
            print(event["progress"], flush=True)
            continue
        if event.get("ok") is not True:
            hint = {
                "open": "Check the ngrok token, assigned domain, independent endpoint capacity and connectivity.",
                "prepare": ("Check the GPU, disk, model download and text and vision checks above." if ROLE == "worker"
                            else "Verify each worker has a unique name and URL. Get fresh worker codes before retrying."),
                "add": "Check the worker name and tunnel, then use a fresh worker code.",
                "invite": "Check the tunnel and connected workers before issuing a code.",
            }.get(op, "Verify that the runtime and tunnel are active.")
            raise RuntimeError(op + " failed (" + event.get("error", "unknown") + "). " + hint)
        return event

def _credentials():
    try:
        from google.colab import userdata
        token = userdata.get("NGROK_AUTHTOKEN")
    except Exception:
        token = None
    token = (token or getpass.getpass("ngrok authtoken (hidden) ")).strip()
    if not token:
        raise ValueError("An ngrok authtoken is required.")
    return token

def _codes():
    count = int(input("How many worker codes are you entering? [1] ").strip() or "1")
    if not 1 <= count <= 16:
        raise ValueError("Enter 1 to 16 worker codes.")
    return [getpass.getpass(f"Worker code {index+1} (hidden) ").strip() for index in range(count)]

def _report(rows):
    for row in rows:
        name = row["name"]
        if not row.get("ready"):
            print(f"{name} · unavailable. Check the worker session and tunnel.")
            continue
        print(name, "·", "busy" if row.get("busy") else "ready", "·", row["gpu"],
              "·", row["model"], row["digest"][:12], "·", row["context"], "tokens",
              "·", "text and vision" if row["vision"] else "text")

def _launch():
    global SESSION
    if SESSION is not None and SESSION.poll() is None:
        raise RuntimeError("Session already running. Use the controls below.")
    if (hashlib.sha256(json.dumps(SOURCE, sort_keys=True).encode()).hexdigest() != BUILD
            or any(not (RUNTIME / name).is_file() or (RUNTIME / name).read_bytes() != body.encode()
                   for name, body in SOURCE.items())):
        raise RuntimeError("Runtime source integrity failed. Start with a clean runtime.")
    label = NAME.strip() or ("gpu-" + secrets.token_hex(3) if ROLE == "worker" else "Deerstalker")
    if not label.isprintable() or len(label) > 64:
        raise ValueError("Use a short printable name.")
    codes = _codes() if ROLE == "router" else []
    env = {k: os.environ[k] for k in ("PATH", "LD_LIBRARY_PATH", "CUDA_VISIBLE_DEVICES") if k in os.environ}
    env.update(HOME=str(RUNTIME), LANG="C.UTF-8")
    boot = "import sys,runpy; sys.path[:0]=['.', 'libs']; runpy.run_module('agentkit.host',run_name='__main__')"
    SESSION = subprocess.Popen([sys.executable, "-I", "-S", "-B", "-u", "-c", boot, ROLE, label],
                               env=env, cwd=RUNTIME, start_new_session=True,
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, text=True, encoding="utf-8")
    try:
        _report(_rpc("prepare", codes=codes)["workers"])
    except BaseException:
        _stop()
        raise

def _open():
    print("Opening the encrypted Deerstalker service. The model port stays private.")
    _rpc("open", token=_credentials(), domain=DOMAIN.strip().lower())
    print("Tunnel ready. Use the controls below for the private invitation.")

def _pair():
    # Keep the pairing value out of saved cells and the Python display hook.
    from IPython.display import HTML, display
    from google.colab.output import eval_js
    ident = "ds-" + secrets.token_hex(8)
    code = _rpc("invite")["code"]
    display(HTML(f'<div id="{ident}" style="font:14px sans-serif"><b>Private invitation</b> · '
                 'single use · expires in 10 minutes<br><input readonly type="password" '
                 'style="width:60%;padding:7px" aria-label="Private pairing code" autocomplete="off">'
                 ' <button>Copy code</button> <button>Clear</button><span></span></div>'))
    js = """(() => {
        const panel = document.getElementById(ID);
        if (!panel) return false;
        const field = panel.querySelector('input'), note = panel.querySelector('span');
        const [copy, clear] = panel.querySelectorAll('button');
        field.value = CODE;
        const forget = () => {field.value=''; copy.disabled=true; note.textContent=' Cleared';};
        copy.onclick = async () => {
          try { await navigator.clipboard.writeText(field.value); note.textContent=' Copied'; }
          catch {field.type='text';field.focus();field.select();note.textContent=' Press Ctrl+C, then Clear';}
        };
        clear.onclick = forget;
        setTimeout(forget, 600000);
        return true;
    })()"""
    try:
        shown = eval_js(js.replace("ID", json.dumps(ident)).replace("CODE", json.dumps(code)))
    except Exception:
        # Do not let a frontend exception echo the JavaScript containing the invitation.
        shown = False
    if not shown:
        raise RuntimeError("Could not display the private control. Rerun this cell in Colab.")

atexit.register(_stop)
print("Runtime ready.")
'''


def notebook(role):
    worker = role == "worker"
    label = "GPU agent" if worker else "Router"
    start = (
        "Choose a Linux GPU runtime with at least 6 GiB free VRAM and 10 GiB storage. "
        "This notebook downloads a verified Ollama build and Gemma 3 4B into runtime-local storage. "
        "It checks a text answer and an image answer before pairing. "
        "Copy the worker code into **DEERSTALKER_ROUTER_COLAB.ipynb**."
        if worker else
        "A Linux CPU runtime is sufficient. Start the GPU notebooks first. "
        "Use the hidden prompts below to enter each worker code. Then paste this router's code into "
        "**Deerstalker → Agents → Connect router**. The router allocates capacity. "
        "The desktop exchanges evidence directly with approved agents."
    )
    cells = [
        _cell("markdown", "overview", f"""# Deerstalker · {label}

{start}

**Start** · Set the Colab secret **NGROK_AUTHTOKEN** or supply it privately when prompted. Each participant needs a distinct reachable HTTPS endpoint. Select **Run all**. Keep this notebook private and leave saved outputs disabled. The notebooks do not mount Drive.

Use only an authorized runtime with [eligible compute](https://research.google.com/colaboratory/faq.html) and sufficient [ngrok endpoint capacity](https://ngrok.com/docs/pricing-limits/free-plan-limits). Test with synthetic inputs. The GPU sees the submitted text and image derivatives. Stop the service and release the runtime when finished."""),
        _cell("code", "settings", f'''#@title 1 · Runtime settings
ROLE = "{role}"
NAME = ""  #@param {{type:"string"}}
DOMAIN = ""  #@param {{type:"string"}}
# Blank name uses a default. Blank domain uses the assigned ngrok endpoint.
# For a specific domain enter its hostname only, without https:// or a path.
'''),
        _cell("code", "bundle", _bundle(role)),
        _cell("code", "install", _SETUP),
        _cell("code", "prepare", "#@title 4 · " + ("Start the model and run text and vision checks" if worker
                                                    else "Pair the GPU workers and verify their availability") + "\n_launch()"),
        _cell("code", "tunnel", "#@title 5 · Open the ngrok endpoint\n_open()"),
        _cell("markdown", "help", ("## Pair with the router\nCopy the code and clear the field after use. "
                                     "To generate a new invitation, rerun the next cell. Redeeming a fresh code replaces the previous pairing. "
                                     "Wait for active work to finish first." if worker else
                                     "## Pair with the desktop\nCopy the code and clear the field after use. "
                                     "To replace an idle worker, select **Add or replace workers** below, rerun that cell, then refresh agents on the desktop. "
                                     "Use the same worker name and a fresh invitation. A new desktop pairing replaces the previous one.") +
              "\n\nSelect **Status** to check health. Select **Stop** and run the cell to close this service. "
              "After stopping, rerun from step 4 to reuse downloaded packages in the same runtime."),
        _cell("code", "controls", "#@title 6 · Pair, inspect or stop the session\n" +
              'ACTION = "New invitation"  #@param ' +
              json.dumps(["New invitation", "Status"] + ([] if worker else ["Add or replace workers"]) + ["Stop"]) +
              '\nif ACTION == "New invitation":\n    _pair()\nelif ACTION == "Status":\n    _report(_rpc("status")["workers"])\n' +
              ('' if worker else 'elif ACTION == "Add or replace workers":\n    _report(_rpc("add", codes=_codes())["workers"])\n') +
              'elif ACTION == "Stop":\n    _stop()\n    print("Service and tunnel closed.")')
    ]
    metadata = dict(colab=dict(private_outputs=True, provenance=[]), kernelspec=dict(display_name="Python 3", name="python3"),
                    language_info=dict(name="python"))
    if worker:
        metadata.update(accelerator="GPU")
        metadata["colab"]["gpuType"] = "T4"
    return dict(nbformat=4, nbformat_minor=5, metadata=metadata, cells=cells)


def render(role):
    return json.dumps(notebook(role), ensure_ascii=False, indent=1) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    for mode, name in OUTPUTS.items():
        target = ROOT / name
        contents = render(mode)
        if args.check:
            if target.read_text("utf-8") != contents:
                raise SystemExit(f"Regenerate {name} with tools/build_colab_notebooks.py")
        else:
            target.write_text(contents, encoding="utf-8", newline="\n")
        print(name, hashlib.sha256(contents.encode()).hexdigest())
