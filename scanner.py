"""
scanner.py - recursive filesystem scanning.

scan_shallow() runs in the main process. It lists the top two levels of each
configured path, which gives the work units for the process pool.

scan_task() runs in a worker process. It walks one directory subtree with an
explicit stack (no recursion, so deep trees cannot hit Python's recursion
limit) and writes metadata in batches to the worker's own CSV file.

Directory sizes are not computed. File hashes are not computed.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

from csv_manager import FIELDS, BatchWriter

STATUS_OK = "Successfully scanned"
STATUS_ERROR = "Error"
STATUS_SKIPPED = "Skipped"

MAX_MESSAGES_KEPT = 200   # error messages kept per task (the rest are only counted)
MAX_SKIPPED_KEPT = 500    # skipped paths kept per task for the log


@dataclass(frozen=True)
class ScanSettings:
    excluded_dirs: frozenset   # lower-case folder names
    excluded_exts: frozenset   # lower-case, with leading dot, e.g. ".tmp"
    batch_size: int


@dataclass(frozen=True)
class ScanTask:
    task_id: str
    drive: str
    dir_path: str
    run_dir: str
    settings: ScanSettings


@dataclass
class TaskResult:
    task_id: str
    pid: int
    files: int = 0
    folders: int = 0
    total_bytes: int = 0
    skipped: int = 0
    errors: int = 0
    rows_written: int = 0
    seconds: float = 0.0
    messages: list = field(default_factory=list)       # error messages (capped)
    skipped_paths: list = field(default_factory=list)  # skipped paths (capped)


@dataclass
class ShallowResult:
    records: list
    tasks: list
    messages: list


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def long_path(path: str) -> str:
    """Windows: use the \\\\?\\ prefix for paths longer than the classic 260-character limit."""
    if os.name == "nt" and not path.startswith("\\\\?\\") and len(path) >= 240:
        if path.startswith("\\\\"):
            return "\\\\?\\UNC\\" + path[2:]
        return "\\\\?\\" + os.path.abspath(path)
    return path


def _ts(value: float) -> str:
    return datetime.fromtimestamp(value).strftime("%Y-%m-%d %H:%M:%S")


def make_record(drive: str, path: str, is_dir: bool, status: str,
                st: Optional[os.stat_result] = None, scan_ts: Optional[str] = None) -> dict:
    """Build one inventory row. Paths are stored without the long-path prefix."""
    name = os.path.basename(path) or path
    row = dict.fromkeys(FIELDS, "")
    row.update({
        "Drive": drive,
        "Item_Name": name,
        "Item_Type": "Folder" if is_dir else "File",
        "Extension": "" if is_dir else os.path.splitext(name)[1].lower(),
        "Full_Path": path,
        "Parent_Folder": os.path.dirname(path) or path,
        "Is_Directory": "True" if is_dir else "False",
        "Scan_Timestamp": scan_ts or now_str(),
        "Scan_Status": status,
    })
    if st is not None:
        row["Modified_Date"] = _ts(st.st_mtime)
        row["Accessed_Date"] = _ts(st.st_atime)
        # Windows: st_ctime is the creation time. Linux has no birth time in most builds.
        row["Created_Date"] = _ts(getattr(st, "st_birthtime", None) or st.st_ctime)
        if not is_dir:
            size = st.st_size
            row["File_Size_Bytes"] = size
            row["File_Size_MB"] = f"{size / 1024 ** 2:.4f}"
            row["File_Size_GB"] = f"{size / 1024 ** 3:.6f}"
    return row


def inspect_entry(entry: os.DirEntry, parent_dir: str, drive: str,
                  scan_ts: str, settings: ScanSettings) -> tuple[Optional[dict], bool, Optional[str]]:
    """
    Turn one directory entry into an inventory row.

    Returns (record or None, descend_into_it, message or None).
    record is None for files whose extension is excluded (they are not listed at all).
    """
    path = os.path.join(parent_dir, entry.name)
    try:
        is_link = entry.is_symlink()
        is_dir = entry.is_dir(follow_symlinks=False)
    except OSError as exc:
        return make_record(drive, path, False, STATUS_ERROR, scan_ts=scan_ts), False, f"{path}: {exc}"

    if is_link:
        # Symbolic links are recorded but never followed, which avoids loops.
        try:
            target_is_dir = entry.is_dir()  # follows the link only to label its type
        except OSError:
            target_is_dir = False
        return make_record(drive, path, target_is_dir, STATUS_SKIPPED, scan_ts=scan_ts), False, None

    if is_dir:
        if entry.name.lower() in settings.excluded_dirs:
            return make_record(drive, path, True, STATUS_SKIPPED, scan_ts=scan_ts), False, None
        try:
            st = entry.stat(follow_symlinks=False)
        except OSError as exc:
            return make_record(drive, path, True, STATUS_ERROR, scan_ts=scan_ts), False, f"{path}: {exc}"
        return make_record(drive, path, True, STATUS_OK, st, scan_ts), True, None

    ext = os.path.splitext(entry.name)[1].lower()
    if ext and ext in settings.excluded_exts:
        return None, False, None
    try:
        st = entry.stat(follow_symlinks=False)
    except OSError as exc:
        return make_record(drive, path, False, STATUS_ERROR, scan_ts=scan_ts), False, f"{path}: {exc}"
    return make_record(drive, path, False, STATUS_OK, st, scan_ts), False, None


def scan_shallow(roots: list, run_dir: str, settings: ScanSettings, scan_ts: str) -> ShallowResult:
    """
    Main-process pass over the top two levels of each root.

    Entries found at levels 0 and 1 become records. Each directory found at
    level 2 becomes a ScanTask, which a worker scans recursively.
    """
    records: list = []
    tasks: list = []
    messages: list = []

    for drive, root in roots:
        level1: list[str] = []
        try:
            with os.scandir(long_path(root)) as it:
                for entry in it:
                    rec, descend, msg = inspect_entry(entry, root, drive, scan_ts, settings)
                    if rec is not None:
                        records.append(rec)
                    if msg:
                        messages.append(msg)
                    if descend:
                        level1.append(os.path.join(root, entry.name))
        except OSError as exc:
            messages.append(f"{root}: {exc}")
            records.append(make_record(drive, root, True, STATUS_ERROR, scan_ts=scan_ts))
            continue

        for sub in level1:
            try:
                with os.scandir(long_path(sub)) as it:
                    for entry in it:
                        rec, descend, msg = inspect_entry(entry, sub, drive, scan_ts, settings)
                        if msg:
                            messages.append(msg)
                        if descend:
                            # The worker writes this folder's own record, so it is not recorded here.
                            child = os.path.join(sub, entry.name)
                            tasks.append(ScanTask(
                                task_id=f"{drive}|{child}",
                                drive=drive,
                                dir_path=child,
                                run_dir=run_dir,
                                settings=settings,
                            ))
                        elif rec is not None:
                            records.append(rec)
            except OSError as exc:
                messages.append(f"{sub}: {exc}")

    return ShallowResult(records=records, tasks=tasks, messages=messages)


def _note(result: TaskResult, message: str) -> None:
    if len(result.messages) < MAX_MESSAGES_KEPT:
        result.messages.append(message)


def scan_task(task: ScanTask) -> TaskResult:
    """
    Worker entry point. Scans one directory subtree and writes
    run_dir/worker_<pid>.csv in batches. Never raises for file-level problems:
    permission errors, locked files and vanished paths are counted and reported.
    """
    started = time.time()
    result = TaskResult(task_id=task.task_id, pid=os.getpid())
    settings = task.settings
    writer = BatchWriter(Path(task.run_dir) / f"worker_{result.pid}.csv", settings.batch_size)
    scan_ts = now_str()
    root = task.dir_path

    try:
        root_stat = os.stat(long_path(root))
        writer.add(make_record(task.drive, root, True, STATUS_OK, root_stat, scan_ts))
        result.folders += 1
    except OSError as exc:
        writer.add(make_record(task.drive, root, True, STATUS_ERROR, scan_ts=scan_ts))
        result.errors += 1
        _note(result, f"{root}: {exc}")
        writer.close()
        result.rows_written = writer.total
        result.seconds = time.time() - started
        return result

    stack = [root]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(long_path(current)) as it:
                for entry in it:
                    try:
                        rec, descend, msg = inspect_entry(entry, current, task.drive, scan_ts, settings)
                    except Exception as exc:  # one odd entry must not stop the worker
                        result.errors += 1
                        _note(result, f"{current}: {entry.name}: {exc}")
                        continue
                    if msg:
                        _note(result, msg)
                    if rec is None:
                        continue

                    writer.add(rec)
                    status = rec["Scan_Status"]
                    if status == STATUS_SKIPPED:
                        result.skipped += 1
                        if len(result.skipped_paths) < MAX_SKIPPED_KEPT:
                            result.skipped_paths.append(rec["Full_Path"])
                    elif status == STATUS_ERROR:
                        result.errors += 1
                    elif rec["Is_Directory"] == "True":
                        result.folders += 1
                    else:
                        result.files += 1
                        result.total_bytes += int(rec["File_Size_Bytes"] or 0)

                    if descend:
                        stack.append(rec["Full_Path"])
        except OSError as exc:
            # Directory could not be listed (permission denied, deleted, locked).
            result.errors += 1
            _note(result, f"{current}: {exc}")

    writer.close()
    result.rows_written = writer.total
    result.seconds = time.time() - started
    return result
