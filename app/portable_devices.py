"""Windows MTP/portable-device discovery and temporary staging.

Modern phones normally expose Media Transfer Protocol (MTP), which Explorer
can browse but which does not have a drive letter or ordinary filesystem path.
The existing pipeline needs readable local paths, so this module exposes MTP
storage roots as ``mtp://`` identifiers and copies selected files into a
private temporary staging directory for the lifetime of a scan job.

This is deliberately Windows-only.  Other platforms return no portable roots
and retain their normal drive/folder behaviour.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import mimetypes
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from typing import Any

from app.config import Settings
from app.log import logger
from app.models import FileRecord


_ROOT_PREFIX = "mtp://"
_THIS_PC_NAMESPACE = 17
_COPY_TIMEOUT_SECONDS = 300.0


@dataclass(frozen=True)
class StagedBatch:
    """One temporary, bounded-size group of phone files ready to analyze."""

    index: int
    records: list[FileRecord]
    bytes_staged: int


class PortableDeviceError(RuntimeError):
    """A selected Windows portable-device root is unavailable or unreadable."""


def is_portable_root(root: str) -> bool:
    """Return whether ``root`` is one of this module's encoded MTP roots."""
    return isinstance(root, str) and root.startswith(_ROOT_PREFIX)


def list_roots() -> list[dict[str, str]]:
    """Return accessible MTP storage roots shown in Windows Explorer.

    Each item is intentionally a storage root (for example, ``Internal shared
    storage``), not merely a device shell icon. Its encoded path can round-trip
    through the existing API and ``ScanJob.roots`` without pretending it is an
    ``os.path`` path.
    """
    if sys.platform != "win32":
        return []

    try:
        with _shell_session() as shell:
            this_pc = shell.NameSpace(_THIS_PC_NAMESPACE)
            if this_pc is None:
                return []
            roots: list[dict[str, str]] = []
            for device in _items(this_pc):
                if not _looks_like_portable_device(device):
                    continue
                device_folder = shell.NameSpace(device)
                if device_folder is None:
                    continue
                for storage in _items(device_folder):
                    if not bool(getattr(storage, "IsFolder", False)):
                        continue
                    parsing_path = str(getattr(storage, "Path", ""))
                    if not parsing_path:
                        continue
                    device_name = str(getattr(device, "Name", "Phone")).strip() or "Phone"
                    storage_name = str(getattr(storage, "Name", "Storage")).strip() or "Storage"
                    roots.append(
                        {
                            "path": encode_root(parsing_path),
                            "label": f"{device_name} - {storage_name}",
                            "kind": "portable",
                        }
                    )
            return roots
    except Exception as exc:  # Discovery must never break normal drive listing.
        logger.info("portable-device discovery unavailable: %s", exc)
        return []


def encode_root(parsing_path: str) -> str:
    """Encode a Windows Shell parsing name for transport as a scan root."""
    encoded = base64.urlsafe_b64encode(parsing_path.encode("utf-8")).decode("ascii").rstrip("=")
    return f"{_ROOT_PREFIX}{encoded}"


def decode_root(root: str) -> str:
    """Decode an ``mtp://`` root or raise :class:`PortableDeviceError`."""
    if not is_portable_root(root):
        raise PortableDeviceError("not a portable-device root")
    encoded = root[len(_ROOT_PREFIX) :]
    if not encoded:
        raise PortableDeviceError("portable-device root is empty")
    try:
        padded = encoded + "=" * (-len(encoded) % 4)
        return base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
    except (UnicodeDecodeError, ValueError) as exc:
        raise PortableDeviceError("portable-device root is invalid") from exc


@contextlib.contextmanager
def stage_root(root: str, settings: Settings) -> Iterator[list[FileRecord]]:
    """Stage every accessible file under an MTP storage root locally.

    The yielded records use staging-file paths for the existing extraction and
    output code, while their display paths retain phone/storage provenance.
    The staging tree is removed only after the orchestrator's output stage has
    copied its matches, so the phone must remain connected until the scan ends.
    """
    with staged_batches(root, settings, single_batch=True) as batches:
        batch = next(batches, None)
        yield batch.records if batch else []


@contextlib.contextmanager
def staged_batches(
    root: str,
    settings: Settings,
    *,
    on_progress: Callable[[str, str, int, int], None] | None = None,
    single_batch: bool = False,
    cancelled=None,
) -> Iterator[Iterator[StagedBatch]]:
    """Yield phone files in temporary batches, deleting each after use.

    A batch contains at most ``settings.portable_stage_batch_gib`` GiB. Oversized files produce explicit failed records. The caller must finish analyzing/copying a
    yielded batch before requesting the next one; that advance removes the
    prior batch's staging directory. ``on_progress`` receives
    ``(event, display_path, batch_bytes, batch_limit_bytes)`` for copy start,
    completion, and per-file errors.
    """
    if sys.platform != "win32":
        raise PortableDeviceError("portable-device scanning is supported on Windows only")

    parsing_path = decode_root(root)
    staging_parent = _staging_parent(settings)
    batch_limit = max(1, int(settings.portable_stage_batch_gib)) * 1024**3
    free_bytes = shutil.disk_usage(staging_parent).free
    logger.info(
        "portable staging: root=%s directory=%s batch_limit=%0.2f GiB free=%0.2f GiB",
        root,
        staging_parent,
        batch_limit / 1024**3,
        free_bytes / 1024**3,
    )
    with _shell_session() as shell:
        source_folder = _find_storage_folder(shell, parsing_path)
        if source_folder is None:
            raise PortableDeviceError("phone storage is no longer available; reconnect and unlock the device")
        title = str(getattr(source_folder, "Title", "Phone storage")).strip() or "Phone storage"
        logger.info("portable staging: reopened '%s', beginning batch enumeration", title)
        with contextlib.closing(_stage_batches(shell, source_folder, root, title, staging_parent, batch_limit, on_progress,
                                              single_batch=single_batch, settings=settings, cancelled=cancelled)) as batches:
            yield batches


def error_record(root: str, message: str) -> FileRecord:
    """Represent an inaccessible portable root as a normal pipeline error."""
    return FileRecord(
        id=_stable_id(root),
        path=root,
        display_path="Connected phone storage",
        source_archive_id=None,
        ext="",
        size_bytes=0,
        mime_type=None,
        mtime=0.0,
        is_from_archive=False,
        status="error",
        error_message=message,
    )


@contextlib.contextmanager
def _shell_session() -> Iterator[Any]:
    """Open a COM apartment and the Windows Explorer Shell automation API."""
    if sys.platform != "win32":
        raise PortableDeviceError("Windows Shell automation is unavailable on this platform")
    try:
        import pythoncom
        from win32com.client import Dispatch
    except ImportError as exc:
        raise PortableDeviceError("pywin32 is required for portable-device scanning") from exc

    pythoncom.CoInitialize()
    try:
        yield Dispatch("Shell.Application")
    finally:
        pythoncom.CoUninitialize()


def _looks_like_portable_device(item: Any) -> bool:
    """Distinguish MTP shell items from ordinary drive-letter entries."""
    try:
        path = str(item.Path).casefold()
        return bool(item.IsFolder) and path.startswith("::{") and ("usb#" in path or "mtp" in path)
    except Exception:
        return False


def _find_storage_folder(shell: Any, parsing_path: str) -> Any | None:
    """Reopen MTP storage through its live Explorer parent item.

    ``Shell.NameSpace(parsing_path)`` returns ``None`` for many valid MTP
    parsing names. The same storage becomes usable when passed as the
    ``FolderItem`` COM object found below the connected device in This PC.
    """
    this_pc = shell.NameSpace(_THIS_PC_NAMESPACE)
    if this_pc is None:
        return None
    for device in _items(this_pc):
        if not _looks_like_portable_device(device):
            continue
        device_folder = shell.NameSpace(device)
        if device_folder is None:
            continue
        for storage in _items(device_folder):
            if str(getattr(storage, "Path", "")) == parsing_path:
                return shell.NameSpace(storage)
    return None


def _items(folder: Any) -> list[Any]:
    try:
        return list(folder.Items())
    except Exception as exc:
        raise PortableDeviceError(f"could not enumerate connected phone storage: {exc}") from exc


def _staging_parent(settings: Settings) -> Path:
    configured = (settings.portable_stage_dir or "").strip()
    parent = Path(configured) if configured else Path(settings.app_data_dir) / "tmp"
    parent = parent.expanduser().resolve()
    parent.mkdir(parents=True, exist_ok=True)
    return parent


def _stage_batches(
    shell: Any,
    source_folder: Any,
    root: str,
    title: str,
    staging_parent: Path,
    batch_limit: int,
    on_progress: Callable[[str, str, int, int], None] | None,
    *, single_batch: bool = False, settings: Settings | None = None, cancelled=None,
) -> Iterator[StagedBatch]:
    """Copy source files in bounded batches and remove each after yielding."""
    batch_index = 1
    batch_directory: Path | None = None
    batch_started = time.monotonic()
    records: list[FileRecord] = []
    batch_bytes = 0
    root_started = time.monotonic()
    total_files = 0
    total_bytes = 0
    total_errors = 0

    from app.scratch import directory
    allocation = contextlib.ExitStack()
    occurrence_counts: dict[str, int] = {}

    def open_batch() -> Path:
        nonlocal batch_directory, batch_started
        if settings is None:
            batch_directory = Path(allocation.enter_context(tempfile.TemporaryDirectory(dir=staging_parent)))
        else:
            batch_directory = allocation.enter_context(directory(settings, staging_parent, "phone"))
        batch_started = time.monotonic()
        logger.info("portable batch %d: staging into %s", batch_index, batch_directory)
        return batch_directory

    def close_batch() -> None:
        elapsed = max(time.monotonic() - batch_started, 0.001)
        logger.info(
            "portable batch %d: completed %d record(s), %0.2f GiB in %0.1fs (%0.2f MB/s); removing temporary files",
            batch_index,
            len(records),
            batch_bytes / 1024**3,
            elapsed,
            (batch_bytes / 1024**2) / elapsed,
        )

    try:
        for item, relative_path, display_path in _iter_source_files(shell, source_folder, title, ""):
            size = _item_size(item)
            if records and size is not None and batch_bytes + size > batch_limit and not single_batch:
                yield StagedBatch(batch_index, records, batch_bytes)
                close_batch()
                allocation.close()
                batch_index += 1
                batch_directory, records, batch_bytes = None, [], 0
            if batch_directory is None:
                open_batch()
            assert batch_directory is not None
            logger.debug("portable file indexed: batch=%d file=%s", batch_index, display_path)
            if on_progress is not None:
                on_progress("indexed", display_path, batch_bytes, batch_limit)
            occurrence_directory = None
            try:
                if item is None:
                    raise PortableDeviceError("folder unavailable on the device")
                if size is None or size > batch_limit - batch_bytes:
                    raise PortableDeviceError("unknown source size or file exceeds configured staging limit")
                if size > shutil.disk_usage(batch_directory).free:
                    raise PortableDeviceError("insufficient free staging space")
                if on_progress is not None:
                    on_progress("copying", display_path, batch_bytes, batch_limit)
                occurrence_directory = Path(tempfile.mkdtemp(dir=batch_directory))
                record = _copy_item_to_record(item, occurrence_directory, root, relative_path, display_path, cancelled)
                batch_bytes += record.size_bytes
                total_bytes += record.size_bytes
                logger.info(
                    "portable copy complete: batch=%d file=%s bytes=%d batch_total=%0.2f GiB",
                    batch_index,
                    display_path,
                    record.size_bytes,
                    batch_bytes / 1024**3,
                )
                if on_progress is not None:
                    on_progress("staged", display_path, batch_bytes, batch_limit)
            except Exception as exc:
                if occurrence_directory is not None:
                    shutil.rmtree(occurrence_directory)
                logger.warning("portable copy failed: batch=%d file=%s error=%s", batch_index, display_path, exc)
                record = _item_error_record(root, relative_path, display_path, str(exc))
                total_errors += 1
                if on_progress is not None:
                    on_progress("error", display_path, batch_bytes, batch_limit)
            occurrence = occurrence_counts.get(relative_path, 0)
            occurrence_counts[relative_path] = occurrence + 1
            if occurrence:
                record.id = _stable_id(f"{record.id}/occurrence/{occurrence}")
            records.append(record)
            total_files += 1

            # Emit once the configured capacity has been reached. A single
            # file over the limit produces a failed record without a transfer.
            if single_batch and len(records) >= 2_000:
                raise PortableDeviceError("legacy staging exceeds the single-batch file limit")
            if not single_batch and (batch_bytes >= batch_limit or len(records) >= 2_000):
                yield StagedBatch(batch_index, records, batch_bytes)
                close_batch()
                allocation.close()
                batch_index += 1
                batch_directory = None
                records = []
                batch_bytes = 0

        if records and batch_directory is not None:
            yield StagedBatch(batch_index, records, batch_bytes)
            close_batch()

        root_elapsed = max(time.monotonic() - root_started, 0.001)
        logger.info(
            "portable staging finished for %s: %d file(s), %0.2f GiB, %d error(s), %0.1fs total (%0.2f MB/s average)",
            root,
            total_files,
            total_bytes / 1024**3,
            total_errors,
            root_elapsed,
            (total_bytes / 1024**2) / root_elapsed,
        )
    finally:
        if batch_directory is not None:
            allocation.close()


def _iter_source_files(shell: Any, folder: Any, title: str, relative_path: str) -> Iterator[tuple[Any, str, str]]:
    """Yield live Shell file items without copying their contents yet."""
    for item in _items(folder):
        name = _safe_name(str(getattr(item, "Name", "")))
        if not name:
            continue
        child_relative = f"{relative_path}/{name}" if relative_path else name
        display_path = f"{title}/{child_relative}"
        if bool(getattr(item, "IsFolder", False)):
            child_folder = shell.NameSpace(item)
            if child_folder is None:
                yield None, child_relative, display_path
                continue
            yield from _iter_source_files(shell, child_folder, title, child_relative)
        else:
            yield item, child_relative, display_path


def _copy_item_to_record(
    item: Any,
    destination_root: Path,
    root: str,
    relative_path: str,
    display_path: str,
    cancelled=None,
) -> FileRecord:
    """Stage one MTP item and construct the normal filesystem record."""
    name = _safe_name(relative_path.rsplit("/", 1)[-1])
    if not name or PureWindowsPath(name).drive or ":" in name or name.endswith((".", " ")):
        raise PortableDeviceError("device name cannot be represented in staging")
    staged_path = destination_root / name
    copied_path = _copy_file(item, staged_path, cancelled)
    stat = copied_path.stat()
    metadata = {"source_mtime": None, "mtime_source": "unavailable"}
    try:
        value = item.ExtendedProperty("System.DateModified")
        # A naive date cannot establish an absolute device timestamp.
        if value is not None and value.utcoffset() is not None:
            metadata = {"source_mtime": value.timestamp(), "mtime_source": "device_shell_modified"}
    except Exception:
        pass
    return FileRecord(
        id=_stable_id(f"{root}/{relative_path}"),
        path=str(copied_path.resolve()),
        display_path=display_path,
        source_archive_id=None,
        ext=copied_path.suffix.lower(),
        size_bytes=stat.st_size,
        mime_type=mimetypes.guess_type(copied_path.name)[0],
        mtime=stat.st_mtime,
        is_from_archive=False,
        status="pending",
        error_message=None,
        coverage={"source_metadata": metadata},
    )


def _copy_file(source_item: Any, destination: Path, cancelled=None) -> Path:
    """Require a successful item-completion notification and its expected byte count."""
    if not _safe_name(destination.name):
        raise PortableDeviceError("device item name cannot be staged on Windows")
    destination = destination.resolve()
    expected_size = _item_size(source_item)
    if expected_size is None:
        raise PortableDeviceError("source size unavailable; transfer cannot be verified")

    copy_started = time.monotonic()
    logger.info(
        "portable copy start: %s (expected %s)",
        destination,
        f"{expected_size} bytes" if expected_size is not None else "size unknown",
    )
    _copy_completed(source_item, destination, cancelled)
    info = destination.lstat()
    if (not stat.S_ISREG(info.st_mode) or destination.resolve() != destination
            or getattr(info, "st_file_attributes", 0) & 0x400):
        raise PortableDeviceError("Shell did not create an ordinary staged file")
    if info.st_size != expected_size:
        raise PortableDeviceError("completed transfer differs from its declared source size")
    _log_copy_done(destination, info.st_size, copy_started)
    return destination


def _copy_completed(source_item, destination, cancelled=None):
    if cancelled is not None and cancelled.is_set():
        raise PortableDeviceError("phone transfer cancelled")
    source_name = getattr(source_item, "Path", "")
    if not source_name:
        raise PortableDeviceError("source has no Shell parsing name")
    payload = json.dumps([source_name, str(destination)]).encode("ascii")
    environment = {name: value for name, value in os.environ.items()
                   if name.upper() in {"SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP", "SYSTEMDRIVE",
                                       "APPDATA", "LOCALAPPDATA", "USERPROFILE", "PROGRAMFILES", "PROGRAMFILES(X86)"}}
    deadline = time.monotonic() + _COPY_TIMEOUT_SECONDS
    with subprocess.Popen([sys.executable, "-I", str(Path(__file__).with_name("portable_transfer.py"))],
                          stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                          env=environment, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as child:
        try:
            while True:
                if cancelled is not None and cancelled.is_set():
                    raise PortableDeviceError("phone transfer cancelled")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise PortableDeviceError("timed out waiting for Shell transfer completion")
                try:
                    child.communicate(payload, timeout=min(remaining, 0.15))
                    break
                except subprocess.TimeoutExpired:
                    payload = None
            if child.returncode != 0:
                raise PortableDeviceError("Shell did not complete copying the source")
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()


def _item_size(item: Any) -> int | None:
    """Return the size supplied by the device, or None if unavailable."""
    try:
        size = int(getattr(item, "Size"))
    except Exception:
        return None
    return size if size >= 0 else None


def _log_copy_done(path: Path, size_bytes: int, copy_started: float) -> None:
    """One INFO line per finished file: size, duration, throughput."""
    elapsed = max(time.monotonic() - copy_started, 0.001)
    logger.info(
        "portable copy done: %s (%0.2f MB in %0.2fs, %0.2f MB/s)",
        path.name,
        size_bytes / 1024**2,
        elapsed,
        (size_bytes / 1024**2) / elapsed,
    )


def _item_error_record(root: str, relative_path: str, display_path: str, message: str) -> FileRecord:
    return FileRecord(
        id=_stable_id(f"{root}/{relative_path}"),
        path=f"{root}/{relative_path}",
        display_path=display_path,
        source_archive_id=None,
        ext=Path(relative_path).suffix.lower(),
        size_bytes=0,
        mime_type=None,
        mtime=0.0,
        is_from_archive=False,
        status="error",
        error_message=f"portable-device staging failed: {message}",
    )


def _safe_name(name: str) -> str:
    name = name.strip().replace("/", "_").replace("\\", "_")
    if name in {"", ".", ".."}:
        return ""
    return name


def _stable_id(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8", errors="surrogateescape")).hexdigest()
