"""
csv_manager.py - intermediate (per-worker) CSV writing and master CSV merging.

Single-writer design: every CSV file is written by exactly one process (a
worker or the main process), so no file locking is needed. Each batch is
appended, then the file is closed, so completed batches survive an interrupt.
"""
from __future__ import annotations

import csv
import shutil
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterable, Iterator, Optional

# Column order of every inventory CSV (intermediate and master).
FIELDS: list[str] = [
    "Record_ID",
    "Drive",
    "Item_Name",
    "Item_Type",
    "Extension",
    "Full_Path",
    "Parent_Folder",
    "File_Size_Bytes",
    "File_Size_MB",
    "File_Size_GB",
    "Created_Date",
    "Modified_Date",
    "Accessed_Date",
    "Is_Directory",
    "Scan_Timestamp",
    "Scan_Status",
]

# UTF-8 with a byte-order mark: Excel opens non-English names correctly.
BOM = "\ufeff"
MERGE_BATCH = 10_000


def now_stamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def iter_csv(path: Path | str) -> Iterator[dict]:
    """Stream rows from an inventory CSV (handles the BOM)."""
    with Path(path).open("r", newline="", encoding="utf-8-sig") as fh:
        yield from csv.DictReader(fh)


def append_rows(path: Path, rows: Iterable[dict], fieldnames: list[str] = FIELDS) -> int:
    """
    Append rows to a CSV. The header and BOM are written only when the file is new.
    The file is opened and closed here, so every call leaves complete lines on disk.
    Returns the number of rows written.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    is_new = not path.exists() or path.stat().st_size == 0
    count = 0
    with path.open("a", newline="", encoding="utf-8") as fh:
        if is_new:
            fh.write(BOM)
        writer = csv.DictWriter(fh, fieldnames=fieldnames, extrasaction="ignore")
        if is_new:
            writer.writeheader()
        for row in rows:
            writer.writerow(row)
            count += 1
        fh.flush()
    return count


class BatchWriter:
    """Buffers rows and writes them to disk every `batch_size` rows."""

    def __init__(self, path: Path | str, batch_size: int) -> None:
        self.path = Path(path)
        self.batch_size = max(1, int(batch_size))
        self._buffer: list[dict] = []
        self.total = 0

    def add(self, row: dict) -> None:
        self._buffer.append(row)
        if len(self._buffer) >= self.batch_size:
            self.flush()

    def flush(self) -> None:
        if self._buffer:
            self.total += append_rows(self.path, self._buffer)
            self._buffer = []

    def close(self) -> None:
        self.flush()


@dataclass
class MergeResult:
    master_path: Path
    records: int
    duplicates_removed: int
    previous_backup: Optional[Path]


def merge_to_master(run_dir: Path | str, master_path: Path | str, history_dir: Path | str) -> MergeResult:
    """
    Combine every worker_*.csv in run_dir into one master CSV.

    - The existing master, if any, is moved into history_dir first (never overwritten).
    - Duplicate Full_Path values (for example from a resumed run) are removed.
    - Records are sorted by Drive, then Full_Path, and Record_ID is assigned.
    - A temporary SQLite table does the de-duplication and sorting on disk, so
      memory use stays low even for millions of rows.
    - Intermediate CSV files are only read, never changed.
    """
    run_dir = Path(run_dir)
    master_path = Path(master_path)
    history_dir = Path(history_dir)
    master_path.parent.mkdir(parents=True, exist_ok=True)
    history_dir.mkdir(parents=True, exist_ok=True)

    previous_backup: Optional[Path] = None
    if master_path.exists():
        previous_backup = history_dir / f"master_file_inventory_{now_stamp()}.csv"
        shutil.move(str(master_path), str(previous_backup))

    cols = [f for f in FIELDS if f != "Record_ID"]
    quoted = [f'"{c}"' for c in cols]
    col_defs = [
        '"Full_Path" TEXT COLLATE NOCASE PRIMARY KEY' if c == "Full_Path" else f'"{c}" TEXT'
        for c in cols
    ]

    temp_db = run_dir / "merge_tmp.sqlite"
    if temp_db.exists():
        temp_db.unlink()

    insert_sql = (f"INSERT OR IGNORE INTO inventory ({', '.join(quoted)}) "
                  f"VALUES ({', '.join('?' * len(cols))})")
    select_sql = (f"SELECT {', '.join(quoted)} FROM inventory "
                  f'ORDER BY "Drive" COLLATE NOCASE, "Full_Path" COLLATE NOCASE')

    con = sqlite3.connect(str(temp_db))
    try:
        con.execute(f"CREATE TABLE inventory ({', '.join(col_defs)})")

        total_in = 0
        batch: list[tuple] = []
        for worker_file in sorted(run_dir.glob("worker_*.csv")):
            for row in iter_csv(worker_file):
                total_in += 1
                batch.append(tuple(row.get(c, "") for c in cols))
                if len(batch) >= MERGE_BATCH:
                    con.executemany(insert_sql, batch)
                    batch.clear()
        if batch:
            con.executemany(insert_sql, batch)
        con.commit()

        stored = con.execute("SELECT COUNT(*) FROM inventory").fetchone()[0]

        tmp_out = master_path.with_name(master_path.name + ".tmp")
        with tmp_out.open("w", newline="", encoding="utf-8") as fh:
            fh.write(BOM)
            writer = csv.DictWriter(fh, fieldnames=FIELDS)
            writer.writeheader()
            record_id = 0
            for values in con.execute(select_sql):
                record_id += 1
                row = dict(zip(cols, values))
                row["Record_ID"] = record_id
                writer.writerow(row)
        tmp_out.replace(master_path)
    finally:
        con.close()
        temp_db.unlink(missing_ok=True)

    return MergeResult(
        master_path=master_path,
        records=stored,
        duplicates_removed=total_in - stored,
        previous_backup=previous_backup,
    )
