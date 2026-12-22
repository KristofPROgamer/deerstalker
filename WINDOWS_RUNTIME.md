# Windows desktop runtime

The qualified local profiles use Windows x64, WebView2, Tcl/Tk, and the full python.org CPython 3.11.7 or 3.14.4 installation. The audited system installations reported SQLite 3.43.1 and 3.50.4 respectively. Each qualified profile uses a private Python base with SQLite 3.54.1. Linux, other Python versions, and ARM64 have separate qualification work.

From the application checkout, select the exact installed interpreter. For example, on the audit host this command uses the qualified 3.11 base.

```powershell
py -3.11 tools\prepare_windows_runtime.py .runtime
starter.bat --check-runtime
.runtime\venv\Scripts\python.exe -m unittest discover -v
.runtime\venv\Scripts\python.exe -m app.archives --selftest
starter.bat
```

The installer requires a new destination. Keep the private base and its venv together at their original paths. A failed installation leaves an INSTALL_INCOMPLETE marker. Choose another new destination for a retry. To revert an installation, start the prior interpreter from the same checkout. Restore the matching case database backup before reverting a schema revision.

The installer copies the selected CPython standard library and desktop runtime, excludes its installed site packages, verifies the official Windows x64 SQLite ZIP by SHA3-256, creates a private venv, and installs exact hashes from the two requirements locks. The proxy-tools dependency uses a source distribution built with the pinned build tools. Bootstrapping the build lock accepts wheels only. Use `--sqlite-zip` and `--wheels` to install from previously downloaded archives. Test installations used both options with network-independent package resolution.

`starter.bat` checks the private interpreter version and its base and venv paths before launch. The desktop process verifies the on-disk SQLite SHA-256, the library path loaded by Windows, and SQLite's reported version and source ID. The check-only command runs the same validation without opening the desktop. To refresh existing build tools, prepare a new private runtime with the current lock. Keep the previous runtime in place until the replacement passes verification, and reinstall at the final destination so the venv retains valid paths.

The Windows build lock uses pip 26.3, setuptools 84.2.1, wheel 0.48.0 and packaging 26.4. The first three pins include the fixes identified for the older tools in the independent audit. `packaging` is wheel's runtime dependency and uses the same pin as the application lock. [pip release](https://pypi.org/project/pip/26.3/) · [setuptools release](https://pypi.org/project/setuptools/84.2.1/) · [wheel release](https://pypi.org/project/wheel/0.48.0/) · [independent audit](docs/audits/2026-12-05/supply/SUPPLY.md)

## Native component manifest

| Component | Qualified versions and scope |
|---|---|
| SQLite | 3.54.1, x64 DLL SHA256 4b59d3cded9dc1608544160f3b4b10ac974c6ac0d6ffc23064e5f4c8dbd05aea. Upstream fixes the WAL-reset defect in 3.51.3 and the 3.44.6 and 3.50.7 backports. [Upstream fix](https://sqlite.org/wal.html#the_wal_reset_bug) · [Vendor builds](https://sqlite.org/download.html) |
| Desktop | Windows build 26200, WebView2 158.0.4370.45, pywebview 6.2.1, pythonnet 3.2.1, Tcl/Tk 8.6, pywin32 312. The native picker and hidden shell run under a non-elevated token on this host. |
| PDF and XML | PyMuPDF 2.2, MuPDF 1.28.6, pypdf 7.2.0, lxml 6.2.1 with libxml 2.11.9. The pinned Windows PDF wheel also installs layout and model dependencies. |
| Images and media | Pillow 13.0.0, pillow-heif 1.9.0, libheif 1.23.7, libde265 1.1.3, x265 4.3+1, libtiff 4.7.2, OpenJPEG 2.5.4, libjpeg-turbo 3.2.0. Mutagen 1.48.1. Host ffprobe 9.0.2 is optional. |
| Archives | ZIP, TAR, gzip, bzip2 and xz use CPython libraries. 7z and RAR require optional dependencies outside both locks. RAR also needs a compatible external extractor for compressed members. |
| Inference | Local Ollama is installed independently. Weights and GPU drivers are chosen by the operator. The historical Gemma 3 4B comparison uses the audit's model digest. |

The current locks contain 51 application distributions, including `cryptography` and `websockets` for [GPU pairing](docs/colab-agents.md). The archived native receipts describe the earlier 49-package profiles. Each receipt lists package versions, installed license files, decoder capabilities, OpenSSL, SQLite source ID, journal-mode tests, and host runtime versions.

## Distribution review

The delivered source installation references upstream downloads. PyMuPDF offers AGPL or commercial licensing. The installed layout and PyMuPDF4LLM distribution metadata do not identify their full redistribution terms. Mutagen reports GPL-2.0-or-later. Pillow-HEIF distributes a separate bundled-codec notice, including libheif, libde265 and x265. Preserve the package and native notices, and resolve the PDF layout terms and codec obligations for any binary redistribution. [PyMuPDF licensing](https://pymupdf.readthedocs.io/en/latest/about.html#license-and-copyright) · [libheif](https://github.com/strukturag/libheif)

The external ffprobe build and any packaged weights require a build-specific notice review. The Gemma comparison model is subject to Google's terms, including redistribution conditions. Model weights, Ollama, ffprobe and WebView2 are separately installed in this profile. [FFmpeg licensing](https://ffmpeg.org/legal.html) · [Gemma terms](https://ai.google.dev/gemma/terms)

## Verification

Run the six integration checks with the qualified interpreter using `-m unittest -v tests.test_end_to_end`. They isolate data, logs, settings and generated fixtures. They verify the bytes sent to each vision pass and the copied bytes of each matching source. For each of db, archives, intents, prompts, extractors.text_docs, extractors.media_binary, pipeline.fast_pass and pipeline.detailed_pass, run `python -m app.MODULE --selftest` with APP_DATA_DIR pointing to a fresh temporary directory and PYTHON_DOTENV_DISABLED=1. The workspace qualification receipts and gate status are indexed in PROJECT_STATE.md.


## Local parser, staging and retention limits

Archive, PDF, Office, image and media decoding on Windows runs in child processes. Each OS Job Object limits committed memory to 768 MiB including subprocesses. Two parser jobs may run concurrently, each with a 30-second execution deadline. Decoded images are limited to 32 million pixels and the serialized parser response is capped at 16 MiB. Resource failures become coverage gaps. Input files remain local.

A case shares MAX_ARCHIVE_TOTAL_MB between its simultaneously retained extraction contexts. Closing a context releases its scratch reservation. The case budget counts up to 4,096 archive members, including directories. The ZIP central directory is bounded to 8 MiB. ZIP and TAR entry ordinals retain separate occurrences even when member names coincide on Windows. The optional 7z reader marks a duplicate-name list as ambiguous when its reader cannot select an individual entry.

Concurrent snapshots within one store share a separate in-flight byte allowance of MAX_ARCHIVE_TOTAL_MB. Waiting snapshots observe cancellation and have a 30-second reservation deadline. APP_MAX_ACTIVE_CASES defaults to four. A submission receives HTTP 429 when the desktop has filled all configured slots. MAX_CASE_COPY_MB defaults to 5120 MiB and bounds the cumulative source copies of each investigation, including copies retained from earlier phone batches. Copies already verified for that case count once per retained path.

Portable batches use PORTABLE_STAGE_BATCH_GIB and a separate temporary directory per batch. A file with an unavailable size or a size above the configured limit produces an explicit failed record. The staging process requires successful Shell item-completion notification, an ordinary destination file and the exact device-reported size. It can stop a copy worker on cancellation or after five minutes. Explorer enumeration and source-property queries depend on the driver. Physical-device qualification still requires matching trusted device hashes to the whole staged and exported bytes. [Windows Shell operation contract](https://learn.microsoft.com/en-us/windows/win32/api/shobjidl_core/nf-shobjidl_core-ifileoperation-performoperations)

The operational log retains three files of up to 1 MiB each. Event names, durations and numeric counts remain available. Runtime text operands and exception content are suppressed. Historical logs from older builds may contain paths or queries and require the operator's retention decision.


## Interrupted scratch recovery

The desktop startup acquires its case-store ownership lock and checks scratch leases before marking interrupted investigations. Each active archive, phone batch and native-analysis snapshot has a unique directory, a matching ownership marker and a process-held OS lock. A new process can reclaim an abandoned allocation in the configured scratch roots after its creator exits. A changed root, an unmarked legacy folder, a mismatched marker or a live lease remains available for manual review.

Case removal records its pending paths before deleting files. Cases displays a retry action when a reader or filesystem error blocks removal. Startup also retries unfinished removals. Store migration backups remain available for rollback and follow the operator's backup retention policy.
