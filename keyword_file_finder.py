#!/usr/bin/env python3
"""
keyword_file_finder.py

Automates a keyword-based file search across several folders (for example the
G: drive, the I: drive and OneDrive):

  1. Reads the keywords and folder locations from a JSON configuration file.
  2. Finds every file whose name matches one of the keywords.
  3. Copies the matches into an output folder (one sub-folder per location).
  4. Detects duplicate files by content (SHA-256) across all searched locations.
  5. Writes an Excel report: matches, original and copied paths, duplicate
     files, duplicate locations and duplicate groups.

Only the configuration file needs to change to use new keywords or folders.

Requirements:  pip install openpyxl
Usage:         python keyword_file_finder.py
               python keyword_file_finder.py --config path\\to\\config.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import re
import shutil
import sys
from dataclasses import dataclass
from datetime import datetime
from collections import defaultdict
from pathlib import Path
from typing import Optional

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG = SCRIPT_DIR / "config.json"
HASH_BLOCK = 1024 * 1024  # 1 MB reads keep memory use flat on large files

log = logging.getLogger("keyword_file_finder")


# --------------------------------------------------------------------------- #
# Data classes
# --------------------------------------------------------------------------- #
@dataclass
class FileRecord:
    record_id: int
    keywords: list
    location: str
    name: str
    original_path: str
    size: int
    modified: datetime
    sha256: Optional[str] = None
    copied_path: str = ""
    copy_status: str = ""
    duplicate_group: str = ""


@dataclass
class Problem:
    stage: str
    path: str
    message: str


# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #
def load_config(path: Path) -> dict:
    if not path.is_file():
        raise SystemExit(f"Configuration file not found: {path}")

    with path.open(encoding="utf-8-sig") as fh:
        raw = json.load(fh)

    keywords = [str(k).strip() for k in raw.get("keywords", []) if str(k).strip()]
    if not keywords:
        raise SystemExit("Config error: 'keywords' must contain at least one keyword.")

    locations = raw.get("search_locations", [])
    if not locations:
        raise SystemExit("Config error: 'search_locations' must contain at least one location.")
    for loc in locations:
        if not loc.get("path"):
            raise SystemExit("Config error: every 'search_locations' entry needs a 'path'.")
        loc.setdefault("name", Path(loc["path"]).name or loc["path"])

    if not raw.get("output_dir"):
        raise SystemExit("Config error: 'output_dir' is required.")

    match_mode = raw.get("match_mode", "contains")
    if match_mode not in ("contains", "whole_word"):
        raise SystemExit("Config error: 'match_mode' must be 'contains' or 'whole_word'.")

    return {
        "keywords": keywords,
        "search_locations": locations,
        "output_dir": Path(os.path.expandvars(raw["output_dir"])).expanduser(),
        "report_file": raw.get("report_file", "Keyword_Search_Report.xlsx"),
        "match_mode": match_mode,
        "file_extensions": {e.lower().lstrip(".") for e in raw.get("file_extensions", []) if e},
        "exclude_dirs": {d.lower() for d in raw.get("exclude_dirs", [])},
    }


def setup_logging(log_file: Path) -> None:
    fmt = logging.Formatter("%(asctime)s  %(levelname)-7s %(message)s", "%Y-%m-%d %H:%M:%S")
    log.setLevel(logging.INFO)
    for handler in (logging.StreamHandler(sys.stdout),
                    logging.FileHandler(log_file, encoding="utf-8")):
        handler.setFormatter(fmt)
        log.addHandler(handler)


# --------------------------------------------------------------------------- #
# Searching
# --------------------------------------------------------------------------- #
def build_matcher(keyword: str, match_mode: str) -> re.Pattern:
    pattern = re.escape(keyword)
    if match_mode == "whole_word":
        # Matches the keyword only when it is not part of a longer word.
        pattern = rf"(?<![A-Za-z0-9]){pattern}(?![A-Za-z0-9])"
    return re.compile(pattern, re.IGNORECASE)


def iter_files(root: Path, cfg: dict, output_dir: Path, problems: list):
    """Walk a folder tree, skipping excluded folders and the output folder itself."""
    def on_error(err: OSError):
        log.warning("Cannot read folder %s: %s", err.filename, err)
        problems.append(Problem("Scan", str(err.filename), str(err)))

    for dirpath, dirnames, filenames in os.walk(root, onerror=on_error):
        current = Path(dirpath)
        kept = []
        for d in dirnames:
            if d.lower() in cfg["exclude_dirs"]:
                continue
            try:
                if (current / d).resolve() == output_dir:
                    continue  # never scan our own output folder
            except OSError:
                pass
            kept.append(d)
        dirnames[:] = kept
        for f in filenames:
            yield current / f


def find_matches(cfg: dict, output_dir: Path, problems: list) -> list:
    matchers = [(kw, build_matcher(kw, cfg["match_mode"])) for kw in cfg["keywords"]]
    records: list = []

    for loc in cfg["search_locations"]:
        root = Path(os.path.expandvars(loc["path"])).expanduser()
        if not root.exists():
            log.warning("Location not found, skipped: %s (%s)", loc["name"], root)
            problems.append(Problem("Scan", str(root), "Location not found - skipped"))
            continue

        log.info("Searching %s (%s)", loc["name"], root)
        found_here = 0
        for path in iter_files(root, cfg, output_dir, problems):
            if cfg["file_extensions"] and path.suffix.lower().lstrip(".") not in cfg["file_extensions"]:
                continue
            hits = [kw for kw, rx in matchers if rx.search(path.name)]
            if not hits:
                continue
            try:
                st = path.stat()
            except OSError as exc:
                log.warning("Cannot read file info: %s (%s)", path, exc)
                problems.append(Problem("Scan", str(path), str(exc)))
                continue
            records.append(FileRecord(
                record_id=len(records) + 1,
                keywords=hits,
                location=loc["name"],
                name=path.name,
                original_path=str(path),
                size=st.st_size,
                modified=datetime.fromtimestamp(st.st_mtime),
            ))
            found_here += 1
        log.info("  %d matching file(s) in %s", found_here, loc["name"])

    return records


# --------------------------------------------------------------------------- #
# Hashing, copying and duplicate detection
# --------------------------------------------------------------------------- #
def sha256_of(path: Path | str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(HASH_BLOCK), b""):
            digest.update(block)
    return digest.hexdigest()


def hash_records(records: list, problems: list) -> None:
    for rec in records:
        try:
            rec.sha256 = sha256_of(rec.original_path)
        except OSError as exc:
            log.error("Cannot hash file: %s (%s)", rec.original_path, exc)
            problems.append(Problem("Hash", rec.original_path, str(exc)))


def safe_name(text: str) -> str:
    return re.sub(r'[<>:"/\\|?*]+', "_", text).strip() or "location"


def pick_destination(dest: Path, rec: FileRecord) -> tuple[Path, bool]:
    """
    Return (path, already_present). If an identical file is already in the
    output folder, return it with already_present=True so nothing is copied.
    Otherwise return a free name (name_2.ext, name_3.ext ...) so nothing is overwritten.
    """
    candidate, n = dest, 2
    while candidate.exists():
        if (rec.sha256 and candidate.stat().st_size == rec.size
                and sha256_of(candidate) == rec.sha256):
            return candidate, True
        candidate = dest.with_name(f"{dest.stem}_{n}{dest.suffix}")
        n += 1
    return candidate, False


def copy_records(records: list, cfg: dict, problems: list) -> None:
    out = cfg["output_dir"]
    for rec in records:
        dest_dir = out / safe_name(rec.location)
        try:
            dest_dir.mkdir(parents=True, exist_ok=True)
            target, already = pick_destination(dest_dir / rec.name, rec)
            if already:
                rec.copied_path = str(target)
                rec.copy_status = "Skipped - identical copy already in output"
            else:
                shutil.copy2(rec.original_path, target)
                rec.copied_path = str(target)
                rec.copy_status = ("Copied" if target.name == rec.name
                                   else "Copied (renamed to avoid overwrite)")
            log.info("%s: %s", rec.copy_status, target)
        except OSError as exc:
            rec.copy_status = f"Failed: {exc}"
            log.error("Copy failed: %s (%s)", rec.original_path, exc)
            problems.append(Problem("Copy", rec.original_path, str(exc)))


def build_duplicate_groups(records: list) -> list:
    """Group matched files that have identical content. Returns [(group_id, sha256, records)]."""
    by_hash: dict = defaultdict(list)
    for rec in records:
        if rec.sha256:
            by_hash[rec.sha256].append(rec)

    dup_sets = [(h, recs) for h, recs in by_hash.items() if len(recs) > 1]
    dup_sets.sort(key=lambda item: item[1][0].name.lower())

    groups = []
    for i, (digest, recs) in enumerate(dup_sets, 1):
        gid = f"DG-{i:03d}"
        for rec in recs:
            rec.duplicate_group = gid
        groups.append((gid, digest, recs))
    return groups


# --------------------------------------------------------------------------- #
# Excel report
# --------------------------------------------------------------------------- #
HEADER_FILL = PatternFill("solid", start_color="1F4E78")
HEADER_FONT = Font(bold=True, color="FFFFFF")


def write_table(ws, headers: list, rows: list) -> None:
    ws.append(headers)
    for cell in ws[1]:
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    for row in rows:
        ws.append(row)

    ws.freeze_panes = "A2"
    if rows:
        ws.auto_filter.ref = ws.dimensions

    for idx, header in enumerate(headers, 1):
        values = [len(str(r[idx - 1])) for r in rows if r[idx - 1] not in (None, "")]
        width = max([len(str(header))] + values) + 2
        ws.column_dimensions[get_column_letter(idx)].width = min(max(12, width), 90)

    for row in ws.iter_rows(min_row=2):
        for cell in row:
            if isinstance(cell.value, datetime):
                cell.number_format = "yyyy-mm-dd hh:mm"


def write_report(cfg, config_path, records, groups, problems, output_dir) -> Path:
    wb = Workbook()

    # Summary sheet
    copied = sum(1 for r in records if r.copy_status.startswith(("Copied", "Skipped")))
    dup_files = sum(len(recs) for _, _, recs in groups)
    redundant = sum(len(recs) - 1 for _, _, recs in groups)
    summary_rows = [
        ["Run date", datetime.now().strftime("%Y-%m-%d %H:%M:%S")],
        ["Configuration file", str(config_path)],
        ["Keywords", ", ".join(cfg["keywords"])],
        ["Match mode", cfg["match_mode"]],
        ["Search locations", "\n".join(f"{l['name']}: {l['path']}" for l in cfg["search_locations"])],
        ["Output folder", str(output_dir)],
        ["Matching files found", len(records)],
        ["Files copied or already in output", copied],
        ["Duplicate groups", len(groups)],
        ["Files involved in duplicates", dup_files],
        ["Redundant extra copies", redundant],
        ["Problems logged", len(problems)],
    ]
    ws = wb.active
    ws.title = "Summary"
    write_table(ws, ["Item", "Value"], summary_rows)
    ws.column_dimensions["B"].width = 80

    # All matched files
    ws = wb.create_sheet("Matched Files")
    write_table(ws,
        ["#", "Keyword(s)", "File Name", "Source Location", "Original Path", "Copied Path",
         "Size (KB)", "Last Modified", "SHA-256", "Copy Status", "Duplicate Group"],
        [[r.record_id, ", ".join(r.keywords), r.name, r.location, r.original_path,
          r.copied_path, round(r.size / 1024, 1), r.modified, r.sha256 or "",
          r.copy_status, r.duplicate_group or "-"] for r in records])

    # Every file that is part of a duplicate set
    ws = wb.create_sheet("Duplicate Files")
    write_table(ws,
        ["Duplicate Group", "Duplicate File Name", "Location", "Original Path",
         "Copied Path", "Size (KB)", "SHA-256"],
        [[gid, r.name, r.location, r.original_path, r.copied_path,
          round(r.size / 1024, 1), digest]
         for gid, digest, recs in groups for r in recs])

    # One row per duplicate group
    ws = wb.create_sheet("Duplicate Groups")
    write_table(ws,
        ["Duplicate Group", "Copies", "File Name", "Size (KB)", "Locations",
         "Original Paths", "SHA-256"],
        [[gid, len(recs), recs[0].name, round(recs[0].size / 1024, 1),
          "; ".join(sorted({r.location for r in recs})),
          "\n".join(r.original_path for r in recs), digest]
         for gid, digest, recs in groups])

    # Problems
    ws = wb.create_sheet("Errors")
    write_table(ws, ["Stage", "Path", "Message"],
                [[p.stage, p.path, p.message] for p in problems])

    report_path = output_dir / cfg["report_file"]
    try:
        wb.save(report_path)
    except PermissionError:
        # Usually means the previous report is open in Excel.
        report_path = output_dir / (f"{Path(cfg['report_file']).stem}_"
                                    f"{datetime.now():%Y%m%d_%H%M%S}.xlsx")
        log.warning("Report file was locked (open in Excel?). Saved as %s", report_path)
        wb.save(report_path)
    return report_path


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Search, copy and de-duplicate files by keyword.")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG,
                        help="JSON configuration file (default: config.json next to this script)")
    args = parser.parse_args(argv)

    cfg = load_config(args.config)
    output_dir = cfg["output_dir"]
    output_dir.mkdir(parents=True, exist_ok=True)
    setup_logging(output_dir / "run.log")
    output_resolved = output_dir.resolve()

    log.info("Keywords: %s", ", ".join(cfg["keywords"]))
    problems: list = []

    records = find_matches(cfg, output_resolved, problems)
    log.info("Total matching files: %d", len(records))

    hash_records(records, problems)
    copy_records(records, cfg, problems)
    groups = build_duplicate_groups(records)
    log.info("Duplicate groups found: %d", len(groups))

    report = write_report(cfg, args.config.resolve(), records, groups, problems, output_dir)
    log.info("Report written: %s", report)
    log.info("Done. Output folder: %s", output_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
