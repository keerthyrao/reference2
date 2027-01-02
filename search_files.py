#!/usr/bin/env python3
"""
search_files.py - keyword search over the master inventory CSV.

This script never touches the physical drives. It reads output/master_file_inventory.csv.

Examples:
  python search_files.py --keyword securitization
  python search_files.py --keywords securitization profiling
  python search_files.py --keywords loan customer --match all
  python search_files.py --keyword heloc --type file --export heloc_results.csv

Matching is case-insensitive substring matching over:
  file and folder names, parent folder names, full paths and extensions.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Optional

from csv_manager import BOM, iter_csv

SCRIPT_DIR = Path(__file__).resolve().parent
SEARCH_FIELDS = {
    "Item_Name": "name",
    "Parent_Folder": "parent folder",
    "Full_Path": "path",
    "Extension": "extension",
}
EXPORT_FIELDS = [
    "Item_Name", "Item_Type", "Full_Path", "Parent_Folder", "Extension",
    "File_Size_Bytes", "Modified_Date", "Matched_Keywords", "Matched_In",
]


def default_master() -> Path:
    """Locate the master CSV using output_directory from config.json, if present."""
    output_dir = SCRIPT_DIR / "output"
    config = SCRIPT_DIR / "config.json"
    if config.is_file():
        try:
            raw = json.loads(config.read_text(encoding="utf-8-sig"))
            configured = Path(raw.get("output_directory", "./output"))
            output_dir = configured if configured.is_absolute() else (SCRIPT_DIR / configured)
        except (OSError, ValueError):
            pass
    return output_dir / "master_file_inventory.csv"


def match_row(row: dict, keywords: list[str], mode: str) -> Optional[tuple[list[str], list[str]]]:
    """Return (matched keywords, matched field labels) if the row matches, else None."""
    hits: list[str] = []
    where: set[str] = set()
    for kw in keywords:
        found = [label for field, label in SEARCH_FIELDS.items()
                 if kw in (row.get(field) or "").lower()]
        if found:
            hits.append(kw)
            where.update(found)
    matched = len(hits) == len(keywords) if mode == "all" else bool(hits)
    return (hits, sorted(where)) if matched else None


def human_size(size_bytes: str) -> str:
    try:
        value = float(size_bytes)
    except (TypeError, ValueError):
        return "-"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return "-"


def search(master: Path, keywords: list[str], mode: str, item_type: str) -> list[dict]:
    """Stream the master CSV and collect matching rows. The drives are not accessed."""
    if not master.is_file():
        raise SystemExit(f"Master inventory not found: {master}\nRun main.py first.")
    keywords = [k.strip().lower() for k in keywords if k.strip()]
    results: list[dict] = []
    for row in iter_csv(master):
        if item_type == "file" and row.get("Is_Directory") == "True":
            continue
        if item_type == "folder" and row.get("Is_Directory") != "True":
            continue
        found = match_row(row, keywords, mode)
        if found is None:
            continue
        hits, where = found
        results.append({
            **row,
            "Matched_Keywords": ", ".join(hits),
            "Matched_In": ", ".join(where),
        })
    return results


def print_results(results: list[dict], limit: int) -> None:
    total = len(results)
    if total == 0:
        print("No matches found.")
        return
    shown = results if limit == 0 else results[:limit]
    for i, r in enumerate(shown, 1):
        kind = "Folder" if r.get("Is_Directory") == "True" else "File"
        modified = r.get("Modified_Date") or "-"
        size = "-" if kind == "Folder" else human_size(r.get("File_Size_Bytes", ""))
        print(f"[{i}] {r.get('Item_Name')}  ({kind}, {size}, modified {modified})")
        print(f"     Path:    {r.get('Full_Path')}")
        print(f"     Type:    {r.get('Extension') or kind.lower()}")
        print(f"     Matched: '{r['Matched_Keywords']}' in {r['Matched_In']}")
    print("-" * 60)
    if limit and total > limit:
        print(f"Showing {limit} of {total} matches. Use --limit 0 to show all, or --export.")
    else:
        print(f"{total} match(es).")


def export(results: list[dict], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        fh.write(BOM)
        writer = csv.DictWriter(fh, fieldnames=EXPORT_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(results)
    print(f"Exported {len(results)} row(s) to {path}")


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Search the master file inventory by keyword.")
    parser.add_argument("--keyword", "--keywords", dest="keywords", nargs="+", required=True,
                        help="one or more keywords (case-insensitive)")
    parser.add_argument("--match", choices=["any", "all"], default="any",
                        help="any: a row matches if one keyword matches (default); "
                             "all: every keyword must match")
    parser.add_argument("--type", choices=["all", "file", "folder"], default="all")
    parser.add_argument("--master", type=Path, default=None,
                        help="master CSV path (default: output_directory from config.json)")
    parser.add_argument("--limit", type=int, default=200,
                        help="maximum matches to display; 0 shows all (default 200)")
    parser.add_argument("--export", type=Path, metavar="CSV",
                        help="also write all matches to this CSV file")
    args = parser.parse_args(argv)

    master = args.master or default_master()
    results = search(master, args.keywords, args.match, args.type)
    print_results(results, args.limit)
    if args.export:
        export(results, args.export)
    return 0


if __name__ == "__main__":
    sys.exit(main())
