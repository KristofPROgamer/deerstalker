# Deerstalker

Deerstalker is a local file-investigation tool. It scans only folders you choose, asks a local Ollama vision model to identify files matching your investigation leads, and writes the resulting report and copied matches to a local case folder.

## Prerequisites

- Python 3.11 or newer
- [Ollama](https://ollama.com/) running locally
- A vision-capable Ollama model, for example `llama3.2-vision`

Start Ollama and pull a model before opening Deerstalker:

```powershell
ollama serve
ollama pull llama3.2-vision
```

## Install and run

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python main.py
```

Run the launcher with your usual Windows account. The picker offers folders and attached storage accessible to this account. Keep selected phones connected and unlocked until staging completes.

The desktop window opens at a local-only address. Use **Add a folder or drive** to open the operating-system picker, select exactly what Deerstalker may inspect, choose one or more investigation leads, and begin the case. Original files are never moved. Completed reports and copied matches are stored under `APP_DATA_DIR/output/`.

If port 8731 is busy, change `APP_PORT` in `.env` and start the app again.

## How investigation leads work

Each selected lead is a separate question asked of each discovered file. The fast pass reviews all reachable files; likely matches receive a detailed second pass. **Interesting Things** is a special lead for anomalies, contradictions, and items that merit a closer look. A custom description can be used alone or with the preset leads.

Deerstalker supports text documents, common Office formats, PDFs, images, archives, and metadata-only handling for unknown files. Missing optional readers never stop a scan; the file is recorded with the information that is available.

## Multi-provider worker pool (optional)

Every new case defaults to local Ollama. A configured commercial adapter becomes available for explicit selection during setup. Read the current [destination and desktop guide](docs/desktop.md) for credential settings, scope and session access.

```powershell
python -m unittest tests.test_end_to_end
```

The test creates its own mixed fixture set in `test_assets/`, uses a deterministic in-process model stub rather than Ollama, runs the complete scan pipeline, and asserts that a report is written.

## Optional packaging stretch goal

PyInstaller can package this as a double-clickable app, but it is intentionally not part of the build yet. A packaging configuration would need to bundle the `frontend/` directory as data files and declare pywebview's platform-specific GUI imports as hidden imports, then be tested on each target operating system.
