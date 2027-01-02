"""
difference_checker.py - compare two inventory CSV files.

Items are matched by Full_Path (case-insensitive). Changes reported:
  New                      - path exists only in the new inventory
  Deleted                  - path exists only in the old inventory
  Moved/Renamed (possible) - a deleted and a new item with the same name, type,
                             size and modified timestamp
  Size changed             - same path, different size
  Modified date changed    - same path, different modified timestamp

Usage:
  python difference_checker.py old_master.csv new_master.csv [--out output/diffs]

Memory note: both inventories are loaded into dictionaries, so memory grows
with the number of items. For very large inventories, use a database instead.
"""
from __future__ import annotations

import argparse
import csv
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from csv_manager import BOM, iter_csv, now_stamp

DIFF_FIELDS = [
    "Change_Type", "Item_Type", "Item_Name", "Full_Path", "Old_Path",
    "Old_Size_Bytes", "New_Size_Bytes", "Old_Modified", "New_Modified",
]


@dataclass
class DiffSummary:
    new: int
    deleted: int
    modified: int
    moved: int
    output_path: Optional[Path]


def load_inventory(path: Path | str) -> dict:
    """Map casefolded Full_Path -> (path, name, item type, size, modified)."""
    inventory = {}
    for row in iter_csv(path):
        full = row.get("Full_Path", "")
        if not full:
            continue
        inventory[full.casefold()] = (
            full,
            row.get("Item_Name", ""),
            row.get("Item_Type", ""),
            row.get("File_Size_Bytes", ""),
            row.get("Modified_Date", ""),
        )
    return inventory


def compare_files(old_path: Path | str, new_path: Path | str, out_dir: Path | str) -> DiffSummary:
    """Compare two inventories and write a diff CSV to out_dir. Returns the counts."""
    old = load_inventory(old_path)
    new = load_inventory(new_path)

    removed_keys = [k for k in old if k not in new]
    added_keys = [k for k in new if k not in old]

    def signature(v: tuple) -> tuple:
        # Files: the name may change on a rename, so match on type, size and modified time.
        # Folders: their size is blank, so match on name, type and modified time.
        if v[2] == "File":
            return ("File", v[3], v[4])
        return (v[2], v[1].casefold(), v[4])

    removed_index: dict = defaultdict(list)
    for key in removed_keys:
        removed_index[signature(old[key])].append(key)

    rows: list[dict] = []
    moved_old_keys: set = set()
    counts = {"New": 0, "Deleted": 0, "Modified": 0, "Moved/Renamed (possible)": 0}

    def add(change: str, new_v: Optional[tuple], old_v: Optional[tuple]) -> None:
        base = new_v or old_v
        rows.append({
            "Change_Type": change,
            "Item_Type": base[2],
            "Item_Name": base[1],
            "Full_Path": new_v[0] if new_v else "",
            "Old_Path": old_v[0] if old_v else "",
            "Old_Size_Bytes": old_v[3] if old_v else "",
            "New_Size_Bytes": new_v[3] if new_v else "",
            "Old_Modified": old_v[4] if old_v else "",
            "New_Modified": new_v[4] if new_v else "",
        })
        counts[change] = counts.get(change, 0) + 1

    unmatched_added: list = []
    for key in added_keys:
        candidates = removed_index.get(signature(new[key]))
        if candidates:
            old_key = candidates.pop()
            moved_old_keys.add(old_key)
            add("Moved/Renamed (possible)", new[key], old[old_key])
        else:
            unmatched_added.append(key)

    for key in unmatched_added:
        add("New", new[key], None)

    for key in removed_keys:
        if key not in moved_old_keys:
            add("Deleted", None, old[key])

    for key in old.keys() & new.keys():
        o, n = old[key], new[key]
        changes = []
        if o[3] != n[3]:
            changes.append("Size changed")
        if o[4] != n[4]:
            changes.append("Modified date changed")
        if changes:
            add("Modified", n, o)
            rows[-1]["Change_Type"] = "Modified: " + "; ".join(changes)

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"diff_{now_stamp()}.csv"
    with out_path.open("w", newline="", encoding="utf-8") as fh:
        fh.write(BOM)
        writer = csv.DictWriter(fh, fieldnames=DIFF_FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    modified = sum(1 for r in rows if r["Change_Type"].startswith("Modified"))
    return DiffSummary(
        new=counts.get("New", 0),
        deleted=counts.get("Deleted", 0),
        modified=modified,
        moved=counts.get("Moved/Renamed (possible)", 0),
        output_path=out_path,
    )


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Compare two inventory CSV files.")
    parser.add_argument("old_csv", type=Path)
    parser.add_argument("new_csv", type=Path)
    parser.add_argument("--out", type=Path, default=Path("output") / "diffs")
    args = parser.parse_args(argv)
    summary = compare_files(args.old_csv, args.new_csv, args.out)
    print(f"New: {summary.new}  Deleted: {summary.deleted}  Modified: {summary.modified}  "
          f"Moved/Renamed (possible): {summary.moved}")
    print(f"Report: {summary.output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
