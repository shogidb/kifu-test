#!/usr/bin/env python3
"""Analyse and extract pre-1927 KI2 records from the 2chkifu archive.

Standard library only. The archive is untrusted input: members are read
one at a time, never executed, and unsafe paths or links are rejected.
Long runs require a checkpoint file; per-game metadata streams to a
JSON Lines file on disk instead of accumulating in memory.
"""

import argparse
import datetime
import hashlib
import json
import re
import resource
import sys
import zipfile
from pathlib import Path, PurePosixPath

# Selection boundary: Edo through Taisho, cut at the western year 1926
MAX_YEAR = 1926


def period_dir_name(year):
    # Half-century bucket before 1900, decade bucket from 1900
    span = 50 if year < 1900 else 10
    return f"{year // span * span:04d}"
# Single-member sanity bound; observed KI2 records are far smaller
MAX_MEMBER_BYTES = 16 * 1024 * 1024
# Checkpoint cadence in archive members
CHECKPOINT_EVERY = 1000

DATE_LINE_RE = re.compile(
    r"(?:開始日時|対局日時|対局日|日時)\s*[:：]\s*"
    r"([0-9]{4})[/\-年]([0-9]{1,2})[/\-月]\.?([0-9]{1,2})"
)
YEAR_LINE_RE = re.compile(
    r"(?:開始日時|対局日時|対局日|日時)\s*[:：]\s*([0-9]{4})(?![0-9])"
)
FILENAME_DATE_RE = re.compile(r"(?<![0-9])(1[5-9][0-9]{2}|20[0-9]{2})"
                              r"[-_/]?([0-9]{2})[-_/]?([0-9]{2})(?![0-9])")
FILENAME_YEAR_RE = re.compile(r"(?<![0-9])(1[5-9][0-9]{2}|20[0-9]{2})(?![0-9])")


class ArchiveError(Exception):
    """Unsafe or unreadable archive member."""


def member_name(info):
    # Zip names without the UTF-8 flag are Shift_JIS bytes read as cp437
    if info.flag_bits & 0x800:
        return info.filename
    try:
        return info.filename.encode("cp437").decode("cp932")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return info.filename


def check_member(info, name):
    # Reject traversal, absolute paths, links, and oversized members
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or "\\" in name:
        raise ArchiveError(f"unsafe member path {name!r}")
    mode = (info.external_attr >> 16) & 0o170000
    if mode == 0o120000:
        raise ArchiveError(f"symlink member {name!r}")
    if info.file_size > MAX_MEMBER_BYTES:
        raise ArchiveError(f"member too large {name!r}: {info.file_size}")
    if info.flag_bits & 0x1:
        raise ArchiveError(f"encrypted member {name!r}")


def parse_date(text, name):
    # Prefer a header date, then filename date, then bare years. A zero
    # month or day in the source means unknown and is kept as 00, so a
    # partial date such as 1607/06/00 stays 1607-06-00.
    for source, match in (
        ("header", DATE_LINE_RE.search(text)),
        ("filename", FILENAME_DATE_RE.search(name)),
    ):
        if match:
            year, month, day = (int(part) for part in match.groups())
            if not 1 <= month <= 12:
                month, day = 0, 0
            elif day:
                try:
                    datetime.date(year, month, day)
                except ValueError:
                    day = 0
            partial = month == 0 or day == 0
            return (f"{year:04d}-{month:02d}-{day:02d}",
                    source + "-partial" if partial else source)
    for source, match in (
        ("header-year", YEAR_LINE_RE.search(text)),
        ("filename-year", FILENAME_YEAR_RE.search(name)),
    ):
        if match:
            return f"{int(match.group(1)):04d}", source
    return None, None


PLAYER_LINE_RE = re.compile(
    r"^(先手|後手|下手|上手)\s*[:：]\s*(.*)$", re.MULTILINE)


def parse_players(text):
    # Sente is sente or shitate; gote is gote or uwate, as written
    found = {}
    for role, value in PLAYER_LINE_RE.findall(text):
        found.setdefault(role, value.strip())
    sente = found.get("先手") or found.get("下手")
    gote = found.get("後手") or found.get("上手")
    return sente, gote


def load_surname_romaji(path=None):
    # Surname romaji table beside this tool; readings are estimates
    # until verified name by name, recorded in the table itself
    table_path = Path(path) if path else (
        Path(__file__).resolve().parent / "player_surname_romaji.json")
    table = json.loads(table_path.read_text(encoding="utf-8"))
    # File names are all lowercase; readings are stored lowercase too
    return {name: romaji.lower()
            for name, romaji in table["surnames"].items()}


def bucket_of(date_text):
    # Era buckets by western year; 1868 and 1912 are transition years
    if date_text is None:
        return "unknown"
    year = int(date_text[:4])
    if year <= 1867:
        return "edo_to_1867"
    if year <= 1911:
        return "1868_1911"
    if year <= MAX_YEAR:
        return "1912_1926"
    return "after_1926"


def rss_mb():
    # Peak resident set size in MiB (ru_maxrss is KiB on Linux)
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


def should_spill(current_mb, limit_mb):
    # Disk escape trigger: metadata already streams to disk, so the run
    # checkpoints and stops instead of growing memory without bound
    return current_mb > limit_mb


def write_checkpoint(path, state):
    # Atomic checkpoint replace so a crash never leaves a torn file
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, sort_keys=True),
                   encoding="utf-8")
    tmp.replace(path)


def new_aggregates():
    # Counters only; nothing per-game is held in memory
    return {
        "members": 0,
        "files": 0,
        "bytes": 0,
        "extensions": {},
        "buckets": {},
        "date_sources": {},
        "decode_errors": 0,
        "duplicate_hashes": 0,
        "years": {},
    }


def analyse(args):
    # Stream the archive once, metadata to disk, aggregates in memory
    checkpoint = Path(args.checkpoint)
    metadata_path = Path(args.metadata)
    aggregates = new_aggregates()
    start_index = 0
    seen_hashes = set()
    if args.resume and checkpoint.is_file():
        state = json.loads(checkpoint.read_text(encoding="utf-8"))
        aggregates = state["aggregates"]
        start_index = state["next_index"]
        # Roll the metadata file back to the checkpointed length, then
        # rebuild the hash set from disk rather than from memory
        with metadata_path.open("r+b") as handle:
            handle.truncate(state["metadata_len"])
        with metadata_path.open(encoding="utf-8") as handle:
            for line in handle:
                seen_hashes.add(json.loads(line)["sha256"])
        metadata = metadata_path.open("a", encoding="utf-8")
    else:
        metadata = metadata_path.open("w", encoding="utf-8")

    archive = zipfile.ZipFile(args.zip)
    infos = archive.infolist()
    try:
        for index in range(start_index, len(infos)):
            info = infos[index]
            name = member_name(info)
            check_member(info, name)
            aggregates["members"] += 1
            if info.is_dir():
                continue
            # Read one member fully; the size bound above caps memory
            with archive.open(info) as handle:
                data = handle.read()
            digest = hashlib.sha256(data).hexdigest()
            if digest in seen_hashes:
                aggregates["duplicate_hashes"] += 1
            seen_hashes.add(digest)
            try:
                text = data.decode("cp932")
                decode_ok = True
            except UnicodeDecodeError:
                text = data.decode("cp932", errors="replace")
                decode_ok = False
                aggregates["decode_errors"] += 1
            date_text, date_source = parse_date(text, name)
            bucket = bucket_of(date_text)
            extension = PurePosixPath(name).suffix.lower() or "(none)"
            aggregates["files"] += 1
            aggregates["bytes"] += len(data)
            for table, key in (
                ("extensions", extension),
                ("buckets", bucket),
                ("date_sources", date_source or "none"),
            ):
                cell = aggregates[table].setdefault(
                    key, {"files": 0, "bytes": 0})
                cell["files"] += 1
                cell["bytes"] += len(data)
            if date_text:
                year = date_text[:4]
                cell = aggregates["years"].setdefault(
                    year, {"files": 0, "bytes": 0})
                cell["files"] += 1
                cell["bytes"] += len(data)
            # Per-game metadata goes to disk immediately
            metadata.write(json.dumps({
                "index": index,
                "name": name,
                "bytes": len(data),
                "sha256": digest,
                "date": date_text,
                "date_source": date_source,
                "bucket": bucket,
                "decode_ok": decode_ok,
            }, ensure_ascii=False) + "\n")
            if (index + 1) % CHECKPOINT_EVERY == 0:
                metadata.flush()
                write_checkpoint(checkpoint, {
                    "next_index": index + 1,
                    "metadata_len": metadata_path.stat().st_size,
                    "aggregates": aggregates,
                })
                if should_spill(rss_mb(), args.memory_limit_mb):
                    print(f"memory limit exceeded at member {index + 1}; "
                          "checkpoint saved, resume with --resume",
                          file=sys.stderr)
                    return 3
    finally:
        metadata.flush()
        metadata.close()
        archive.close()
    write_checkpoint(checkpoint, {
        "next_index": len(infos),
        "metadata_len": metadata_path.stat().st_size,
        "aggregates": aggregates,
        "complete": True,
    })
    print(json.dumps(aggregates, ensure_ascii=False, indent=2,
                     sort_keys=True))
    return 0


def extract(args):
    # Write selected records converted from the archive's Shift_JIS
    # text with CRLF endings to UTF-8 with LF endings, sorted by
    # date then member
    # name, under <out-dir>/<period>/ with all-lowercase names
    # <YYYY-MM-DD>-<sente surname>-<gote surname>.ki2, appending
    # -<member stem> only where date and surnames collide, plus one
    # index.json per period directory naming every file beside it,
    # its date, players, surname romaji, and archive member
    checkpoint = Path(args.checkpoint)
    out_dir = Path(args.out_dir)
    selected = []
    with Path(args.metadata).open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            if (row["date"] and int(row["date"][:4]) <= args.max_year
                    and row["name"].lower().endswith(".ki2")):
                selected.append(row)
    selected.sort(key=lambda row: (row["date"], row["name"]))
    start = 0
    if args.resume and checkpoint.is_file():
        start = json.loads(
            checkpoint.read_text(encoding="utf-8"))["next_position"]
    surnames = load_surname_romaji(getattr(args, "surname_table", None))
    archive = zipfile.ZipFile(args.zip)
    infos = archive.infolist()
    entries = []
    try:
        # First pass: players and base names, so collisions on date
        # and surnames are known before any file is named
        prepared = []
        for row in selected:
            info = infos[row["index"]]
            check_member(info, member_name(info))
            with archive.open(info) as handle:
                data = handle.read()
            # Refuse to write anything the analysis did not measure
            if hashlib.sha256(data).hexdigest() != row["sha256"]:
                raise ArchiveError(f"hash mismatch for {row['name']!r}")
            text = data.decode("cp932")
            sente, gote = parse_players(text)
            if not sente or not gote:
                raise ArchiveError(
                    f"missing players in {row['name']!r}")
            missing = [name for name in (sente, gote)
                       if name not in surnames]
            if missing:
                raise ArchiveError(
                    f"no surname romaji for {missing!r}; add an "
                    "estimated reading to player_surname_romaji.json")
            base = (row["date"], surnames[sente], surnames[gote])
            stored = text.replace("\r\n", "\n").replace(
                "\r", "\n").encode("utf-8")
            prepared.append((row, sente, gote, base, stored))
        base_counts = {}
        for _, _, _, base, _ in prepared:
            base_counts[base] = base_counts.get(base, 0) + 1
        for position, (row, sente, gote, base,
                       stored) in enumerate(prepared):
            stem = PurePosixPath(row["name"]).stem.lower()
            period = period_dir_name(int(row["date"][:4]))
            file_name = (f"{row['date']}-{surnames[sente]}-"
                         f"{surnames[gote]}")
            if base_counts[base] > 1:
                file_name += f"-{stem}"
            file_name += ".ki2"
            relative = f"{period}/{file_name}"
            entries.append((period, {
                "file": file_name,
                "date": row["date"],
                "sente": sente,
                "gote": gote,
                "sente_surname_romaji": surnames[sente],
                "gote_surname_romaji": surnames[gote],
                "surname_romaji_estimated": True,
                "archive_member": row["name"],
                "bytes": len(stored),
                "sha256": hashlib.sha256(stored).hexdigest(),
            }))
            if position < start:
                continue
            target = out_dir / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(stored)
            if (position + 1) % CHECKPOINT_EVERY == 0:
                write_checkpoint(checkpoint, {
                    "next_position": position + 1,
                    "games": len(selected),
                })
                if should_spill(rss_mb(), args.memory_limit_mb):
                    print("memory limit exceeded; checkpoint saved, "
                          "resume with --resume", file=sys.stderr)
                    return 3
    finally:
        archive.close()
    out_dir.mkdir(parents=True, exist_ok=True)
    # One index per period, beside exactly its own records; a
    # stale single root index is removed, never left behind
    (out_dir / "index.json").unlink(missing_ok=True)
    index_bytes = 0
    for period in sorted({period for period, _ in entries}):
        index = {
            "format": "kifu-test-ki2-index/3",
            "games": [entry for c, entry in entries if c == period],
        }
        text = json.dumps(index, ensure_ascii=False, indent=1) + "\n"
        (out_dir / period).mkdir(parents=True, exist_ok=True)
        (out_dir / period / "index.json").write_text(
            text, encoding="utf-8")
        index_bytes += len(text.encode("utf-8"))
    write_checkpoint(checkpoint, {
        "next_position": len(selected),
        "games": len(selected),
        "complete": True,
    })
    print(json.dumps({
        "games": len(selected),
        "bytes": sum(entry["bytes"] for _, entry in entries),
        "date_min": selected[0]["date"] if selected else None,
        "date_max": selected[-1]["date"] if selected else None,
        "index_bytes": index_bytes,
    }, ensure_ascii=False, sort_keys=True))
    return 0


def main(argv):
    # Checkpoint is mandatory: long runs without one are refused
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    analyse_parser = sub.add_parser("analyse")
    analyse_parser.add_argument("--zip", required=True)
    analyse_parser.add_argument("--checkpoint", required=True)
    analyse_parser.add_argument("--metadata", required=True)
    analyse_parser.add_argument("--memory-limit-mb", type=float,
                                default=512)
    analyse_parser.add_argument("--resume", action="store_true")
    extract_parser = sub.add_parser("extract")
    extract_parser.add_argument("--zip", required=True)
    extract_parser.add_argument("--checkpoint", required=True)
    extract_parser.add_argument("--metadata", required=True)
    extract_parser.add_argument("--out-dir", required=True)
    extract_parser.add_argument("--max-year", type=int, default=MAX_YEAR)
    extract_parser.add_argument("--surname-table", default=None)
    extract_parser.add_argument("--memory-limit-mb", type=float,
                                default=512)
    extract_parser.add_argument("--resume", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "analyse":
        return analyse(args)
    if args.command == "extract":
        return extract(args)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
