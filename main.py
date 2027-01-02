#!/usr/bin/env python3
"""
main.py - entry point for the multi-drive file inventory scanner.

    python main.py                                        full scan of every configured path
    python main.py --resume process/run_YYYYmmdd_HHMMSS   continue an interrupted scan
    python main.py --merge-only process/run_YYYYmmdd_HHMMSS   rebuild the master CSV only

Pipeline:
  1. Read and validate config.json. Unavailable drives or paths are logged and skipped.
  2. Walk the top two levels in this process. Each directory two levels down is a task.
  3. Run the tasks in a ProcessPoolExecutor. Each worker writes its own CSV in the run
     folder, in batches. Progress is printed while the scan runs.
  4. Merge the run's CSVs into output/master_file_inventory.csv (de-duplicated, sorted).
  5. Compare with the previous master, if there is one, and write a difference report.

Standard library only. Works on Windows and Linux.
"""
from __future__ import annotations

import argparse
import json
import os
import time
from collections import defaultdict
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

import difference_checker
from csv_manager import BatchWriter, merge_to_master
from logger import fmt_duration, get_logger, setup_logging
from scanner import STATUS_ERROR, STATUS_SKIPPED, ScanSettings, ScanTask, TaskResult, \
    long_path, now_str, scan_shallow, scan_task

SCRIPT_DIR = Path(__file__).resolve().parent
MASTER_NAME = "master_file_inventory.csv"
SHALLOW_KEY = "__top_level_pass__"
LOG_ERRORS_PER_TASK = 20
LOG_SKIPPED_PER_TASK = 50


# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #
@dataclass
class AppConfig:
    scan_paths: list[str]
    output_dir: Path
    process_dir: Path
    log_dir: Path
    max_workers: int
    progress_interval: float
    settings: ScanSettings


def _resolve(value: str) -> Path:
    path = Path(os.path.expandvars(str(value))).expanduser()
    return path if path.is_absolute() else (SCRIPT_DIR / path).resolve()


def _ext(value: str) -> str:
    value = str(value).strip().lower()
    return value if value.startswith(".") else "." + value


def load_config(path: Path) -> AppConfig:
    if not path.is_file():
        raise SystemExit(f"Configuration file not found: {path}")
    raw = json.loads(path.read_text(encoding="utf-8-sig"))

    scan_paths = [str(p) for p in raw.get("scan_paths", []) if str(p).strip()]
    if not scan_paths:
        raise SystemExit("Config error: 'scan_paths' must list at least one path.")

    max_workers = int(raw.get("max_workers", 10))
    if max_workers < 1:
        raise SystemExit("Config error: 'max_workers' must be 1 or more.")

    if raw.get("follow_symlinks", False):
        print("Note: follow_symlinks=true is not supported. Symbolic links are recorded as Skipped.")

    settings = ScanSettings(
        excluded_dirs=frozenset(d.lower() for d in raw.get("excluded_directories", [])),
        excluded_exts=frozenset(_ext(e) for e in raw.get("excluded_extensions", []) if str(e).strip()),
        batch_size=max(1, int(raw.get("batch_size", 500))),
    )
    return AppConfig(
        scan_paths=scan_paths,
        output_dir=_resolve(raw.get("output_directory", "./output")),
        process_dir=_resolve(raw.get("process_directory", "./process")),
        log_dir=_resolve(raw.get("log_directory", "./logs")),
        max_workers=max_workers,
        progress_interval=float(raw.get("progress_interval_seconds", 5)),
        settings=settings,
    )


def validate_paths(paths: list[str]) -> list[tuple[str, str]]:
    """Return (drive label, path) for every path that exists. Missing ones are logged and skipped."""
    logger = get_logger()
    available = []
    for raw_path in paths:
        path = os.path.normpath(os.path.expandvars(raw_path))
        drive = os.path.splitdrive(path)[0] or path
        if os.path.isdir(long_path(path)):
            available.append((drive, path))
        else:
            logger.warning("Path not available (drive missing, disconnected or inaccessible), skipped: %s", raw_path)
    return available


# --------------------------------------------------------------------------- #
# Checkpoint (allows --resume)
# --------------------------------------------------------------------------- #
class Checkpoint:
    """Records finished tasks in run_dir/checkpoint.txt so a resumed run skips them."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.done: set[str] = set()
        if path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                if line:
                    self.done.add(line)

    def has(self, key: str) -> bool:
        return key in self.done

    def mark(self, key: str) -> None:
        if key in self.done:
            return
        self.done.add(key)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(key + "\n")
            fh.flush()


# --------------------------------------------------------------------------- #
# Progress and totals
# --------------------------------------------------------------------------- #
@dataclass
class Totals:
    tasks_total: int = 0
    tasks_done: int = 0
    tasks_failed: int = 0
    folders: int = 0
    files: int = 0
    total_bytes: int = 0
    skipped: int = 0
    errors: int = 0
    per_worker: dict = field(default_factory=lambda: defaultdict(lambda: {"tasks": 0, "files": 0}))

    def add_record(self, rec: dict) -> None:
        status = rec["Scan_Status"]
        if status == STATUS_SKIPPED:
            self.skipped += 1
        elif status == STATUS_ERROR:
            self.errors += 1
        elif rec["Is_Directory"] == "True":
            self.folders += 1
        else:
            self.files += 1
            self.total_bytes += int(rec["File_Size_Bytes"] or 0)

    def add_result(self, res: TaskResult) -> None:
        self.tasks_done += 1
        self.folders += res.folders
        self.files += res.files
        self.total_bytes += res.total_bytes
        self.skipped += res.skipped
        self.errors += res.errors
        worker = self.per_worker[res.pid]
        worker["tasks"] += 1
        worker["files"] += res.files


def print_progress(totals: Totals, start: float) -> None:
    elapsed = time.time() - start
    pct = 100 * totals.tasks_done / totals.tasks_total if totals.tasks_total else 100.0
    print(
        f"[{fmt_duration(elapsed)}] tasks {totals.tasks_done}/{totals.tasks_total} ({pct:.1f}%) | "
        f"folders {totals.folders:,} | files {totals.files:,} | "
        f"size {totals.total_bytes / 1024 ** 3:.2f} GB | errors {totals.errors:,} | skipped {totals.skipped:,}",
        flush=True,
    )
    if totals.per_worker:
        workers = "  ".join(f"pid{pid}:{w['tasks']}t/{w['files']:,}f"
                            for pid, w in sorted(totals.per_worker.items()))
        print(f"  workers  {workers}", flush=True)


# --------------------------------------------------------------------------- #
# Running the tasks
# --------------------------------------------------------------------------- #
def log_task_result(res: TaskResult, index: int, total: int) -> None:
    logger = get_logger()
    logger.info("Task %d/%d done (pid %d): %d folders, %d files, %d skipped, %d errors, %.1fs | %s",
                index, total, res.pid, res.folders, res.files, res.skipped, res.errors,
                res.seconds, res.task_id)
    for msg in res.messages[:LOG_ERRORS_PER_TASK]:
        logger.warning("Access/read problem: %s", msg)
    for path in res.skipped_paths[:LOG_SKIPPED_PER_TASK]:
        logger.info("Skipped directory: %s", path)


def run_tasks(cfg: AppConfig, tasks: list[ScanTask], checkpoint: Checkpoint, totals: Totals) -> None:
    logger = get_logger()
    pending = [t for t in tasks if not checkpoint.has(t.task_id)]
    totals.tasks_total = len(tasks)
    totals.tasks_done = len(tasks) - len(pending)
    logger.info("Tasks: %d total, %d already complete, %d to run", len(tasks), totals.tasks_done, len(pending))
    if not pending:
        return

    logger.info("Starting %d worker process(es)", cfg.max_workers)
    start = time.time()
    pool = ProcessPoolExecutor(max_workers=cfg.max_workers)
    futures: dict = {}
    try:
        for task in pending:
            futures[pool.submit(scan_task, task)] = task
        outstanding = set(futures)
        while outstanding:
            done, outstanding = wait(outstanding, timeout=cfg.progress_interval, return_when=FIRST_COMPLETED)
            for fut in done:
                task = futures[fut]
                try:
                    res = fut.result()
                except Exception as exc:  # worker crashed; the task is not checkpointed, so resume retries it
                    totals.tasks_failed += 1
                    logger.error("Task failed and will be retried on resume: %s | %s", task.dir_path, exc)
                    continue
                totals.add_result(res)
                checkpoint.mark(task.task_id)
                log_task_result(res, totals.tasks_done, totals.tasks_total)
            print_progress(totals, start)
    except KeyboardInterrupt:
        logger.warning("Interrupted by user. Completed batches are saved. "
                       "Resume with: python main.py --resume %s", checkpoint.path.parent)
        for fut in futures:
            fut.cancel()
        pool.shutdown(wait=False, cancel_futures=True)
        raise
    pool.shutdown(wait=True)
    logger.info("All worker tasks finished in %s", fmt_duration(time.time() - start))


# --------------------------------------------------------------------------- #
# Merge, compare and summary
# --------------------------------------------------------------------------- #
def merge_and_compare(cfg: AppConfig, run_dir: Path, started: float, totals: Optional[Totals]) -> int:
    logger = get_logger()
    master = cfg.output_dir / MASTER_NAME
    logger.info("Merge started: combining intermediate CSV files from %s", run_dir)
    merge = merge_to_master(run_dir, master, cfg.output_dir / "history")
    logger.info("Merge completed: %d unique records, %d duplicate path(s) removed, master: %s",
                merge.records, merge.duplicates_removed, master)
    if merge.previous_backup:
        logger.info("Previous master kept at: %s", merge.previous_backup)

    lines = [
        f"Run folder:            {run_dir}",
        f"Master inventory:      {master}",
        f"Unique records:        {merge.records:,}",
        f"Duplicate paths removed during merge: {merge.duplicates_removed:,}",
    ]
    if totals:
        lines += [
            f"Folders scanned:       {totals.folders:,}",
            f"Files scanned:         {totals.files:,}",
            f"Total size indexed:    {totals.total_bytes / 1024 ** 3:.2f} GB",
            f"Errors:                {totals.errors:,}",
            f"Skipped items:         {totals.skipped:,}",
            f"Failed tasks:          {totals.tasks_failed:,}",
        ]

    if merge.previous_backup:
        diff = difference_checker.compare_files(merge.previous_backup, master, cfg.output_dir / "diffs")
        line = (f"Changes since previous inventory: new {diff.new:,}, deleted {diff.deleted:,}, "
                f"modified {diff.modified:,}, moved/renamed (possible) {diff.moved:,}")
        logger.info(line)
        logger.info("Difference report: %s", diff.output_path)
        lines += [line, f"Difference report:     {diff.output_path}"]
    else:
        logger.info("No previous inventory found, so no difference report was created.")

    elapsed = time.time() - started
    lines.append(f"Total execution time:  {fmt_duration(elapsed)}")
    (run_dir / "run_summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    logger.info("Total execution time: %s", fmt_duration(elapsed))
    logger.info("SCAN END")
    print("\n" + "\n".join(lines))
    return 0


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Multi-drive file inventory scanner.")
    parser.add_argument("--config", type=Path, default=SCRIPT_DIR / "config.json")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--resume", type=Path, metavar="RUN_DIR",
                       help="continue an interrupted run, skipping completed tasks")
    group.add_argument("--merge-only", type=Path, metavar="RUN_DIR",
                       help="only rebuild the master CSV from an existing run folder")
    args = parser.parse_args(argv)

    cfg = load_config(args.config)
    setup_logging(cfg.log_dir)
    logger = get_logger()
    cfg.output_dir.mkdir(parents=True, exist_ok=True)
    cfg.process_dir.mkdir(parents=True, exist_ok=True)

    started = time.time()
    if args.merge_only:
        run_dir = args.merge_only.resolve()
        logger.info("=" * 70)
        logger.info("MERGE-ONLY run on %s", run_dir)
        return merge_and_compare(cfg, run_dir, started, None)

    run_dir = args.resume.resolve() if args.resume else (
        cfg.process_dir / f"run_{datetime.now():%Y%m%d_%H%M%S}")
    run_dir.mkdir(parents=True, exist_ok=True)

    logger.info("=" * 70)
    logger.info("SCAN START %s | run folder: %s", now_str(), run_dir)

    roots = validate_paths(cfg.scan_paths)
    if not roots:
        logger.error("None of the configured paths is available. Nothing to scan.")
        return 1
    logger.info("Scanning %d location(s): %s", len(roots),
                ", ".join(f"{drive} ({path})" for drive, path in roots))

    checkpoint = Checkpoint(run_dir / "checkpoint.txt")
    totals = Totals()
    try:
        shallow = scan_shallow(roots, str(run_dir), cfg.settings, now_str())
        if not checkpoint.has(SHALLOW_KEY):
            writer = BatchWriter(run_dir / "worker_top_level.csv", cfg.settings.batch_size)
            for rec in shallow.records:
                writer.add(rec)
                totals.add_record(rec)
            writer.close()
            checkpoint.mark(SHALLOW_KEY)
            logger.info("Top-level pass: %d entries recorded", len(shallow.records))
        else:
            logger.info("Top-level pass already recorded in an earlier run")
        totals.errors += len(shallow.messages)
        for msg in shallow.messages[:LOG_ERRORS_PER_TASK * 5]:
            logger.warning("Access/read problem: %s", msg)
        logger.info("Worker tasks queued: %d", len(shallow.tasks))

        run_tasks(cfg, shallow.tasks, checkpoint, totals)
    except KeyboardInterrupt:
        logger.warning("Scan stopped. Intermediate CSV files are kept in %s", run_dir)
        return 130

    return merge_and_compare(cfg, run_dir, started, totals)


if __name__ == "__main__":
    raise SystemExit(main())
