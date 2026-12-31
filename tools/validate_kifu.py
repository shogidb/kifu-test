#!/usr/bin/env python3
"""Validate kifu-test game records and their provenance manifest.

Standard library only. Expectations come from the CSA V2.2 notation rules
and the format definition in README.md, not from any kifu producer.
"""

import datetime
import json
import re
import sys
from pathlib import Path

# Format constants
HEADER = "V2.2"
MANIFEST_FORMAT = "kifu-test-sources/1"
REQUIRED_LICENSE = "CC0-1.0"

# CSA piece codes, unpromoted and promoted
PIECES = {
    "FU", "KY", "KE", "GI", "KI", "KA", "HI", "OU",
    "TO", "NY", "NK", "NG", "UM", "RY",
}
SPECIALS = {
    "%TORYO", "%CHUDAN", "%SENNICHITE", "%TIME_UP", "%ILLEGAL_MOVE",
    "%+ILLEGAL_ACTION", "%-ILLEGAL_ACTION", "%JISHOGI", "%KACHI",
    "%HIKIWAKE", "%MATTA", "%TSUMI", "%FUZUMI", "%ERROR",
}

META_RE = re.compile(r"^\$[A-Z][A-Z0-9_]*:.*$")
MOVE_RE = re.compile(r"^([+-])([0-9]{2})([1-9][1-9])([A-Z]{2})$")
TIME_RE = re.compile(r"^T(?:0|[1-9][0-9]*)$")
DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
SQUARE_RE = re.compile(r"^[1-9][1-9]$")


class KifuError(Exception):
    """One validation failure, with file and line when known."""

    def __init__(self, message, source=None, line=None):
        # Prefix location when available
        where = ""
        if source is not None:
            where = str(source)
            if line is not None:
                where += f":{line}"
            where += ": "
        super().__init__(where + message)


def _check_square(text, source, line, allow_drop=False):
    # Squares are file then rank, each 1-9; 00 marks a drop origin
    if allow_drop and text == "00":
        return
    if not SQUARE_RE.match(text):
        raise KifuError(f"invalid square {text!r}", source, line)


def _parse_board_line(text, rank, source, line):
    # P<rank> then nine three-character squares
    body = text[2:]
    if len(body) != 27:
        raise KifuError(
            f"board line P{rank} must hold 9 squares, got {len(body)} chars",
            source, line,
        )
    for index in range(9):
        square = body[index * 3:(index + 1) * 3]
        if square in (" * ", "   "):
            # Empty square
            continue
        if square[0] not in "+-" or square[1:] not in PIECES:
            raise KifuError(f"invalid board square {square!r}", source, line)


def _parse_hand_line(text, source, line):
    # P+ or P- then square+piece groups; 00 means in hand, AL means the rest
    body = text[2:]
    if len(body) % 4 != 0:
        raise KifuError("hand line must hold square+piece groups", source, line)
    for index in range(0, len(body), 4):
        square, piece = body[index:index + 2], body[index + 2:index + 4]
        if square == "AL":
            if piece != "AL" or index + 4 != len(body):
                raise KifuError("ALAL must end a hand line", source, line)
            continue
        _check_square(square, source, line, allow_drop=True)
        if piece not in PIECES:
            raise KifuError(f"invalid hand piece {piece!r}", source, line)


def parse_kifu(text, source="<kifu>", seen_games=None):
    """Parse and validate one CSA record; return its move count.

    seen_games optionally maps game keys to (source, line) of their first
    occurrence across files, so validate_root can reject the same game in
    more than one data file. It is updated in place.
    """
    if not text.endswith("\n") or "\r" in text:
        raise KifuError("file must be LF text ending with a newline", source)
    lines = text.splitlines()
    if not lines or lines[0] != HEADER:
        raise KifuError(f"first line must be {HEADER!r}", source, 1)

    players = set()
    position = []  # Starting-position lines, part of the game identity
    side = None
    moves = []
    ended = False
    state = "header"  # header -> position -> moves -> ended

    for number, raw in enumerate(lines[1:], start=2):
        # Board lines keep trailing spaces: an empty last square is ' * '
        line = raw if re.match(r"^P[1-9]", raw) else raw.rstrip()
        if not line or line.startswith("'"):
            # Blank lines and comments carry no data
            continue
        if ended:
            raise KifuError("content after the special-move line", source, number)

        if state == "header":
            if line.startswith("N+") or line.startswith("N-"):
                if line[1] in players:
                    raise KifuError(f"duplicate player line N{line[1]}", source, number)
                if not line[2:].strip():
                    raise KifuError("player name must not be empty", source, number)
                players.add(line[1])
                continue
            if line.startswith("$"):
                if not META_RE.match(line):
                    raise KifuError(f"invalid metadata line {line!r}", source, number)
                continue
            state = "position"

        if state == "position":
            if line.startswith("PI"):
                # Standard initial position, optional handicap removals
                rest = line[2:]
                if len(rest) % 4 != 0:
                    raise KifuError(
                        "PI removals must be square+piece groups", source, number
                    )
                for index in range(0, len(rest), 4):
                    _check_square(rest[index:index + 2], source, number)
                    if rest[index + 2:index + 4] not in PIECES:
                        raise KifuError(
                            f"invalid PI removal piece {rest[index + 2:index + 4]!r}",
                            source, number,
                        )
                position.append(line)
                state = "side"
                continue
            if re.match(r"^P[1-9]", line):
                rank = int(line[1])
                expected = len(position) + 1
                if rank != expected or rank > 9:
                    raise KifuError(
                        f"board lines must run P1 to P9, got P{rank}", source, number
                    )
                _parse_board_line(line, rank, source, number)
                position.append(line)
                if rank == 9:
                    state = "hands"
                continue
            raise KifuError(f"expected a starting position, got {line!r}", source, number)

        if state == "hands":
            if line.startswith("P+") or line.startswith("P-"):
                _parse_hand_line(line, source, number)
                position.append(line)
                continue
            state = "side"

        if state == "side":
            if line not in ("+", "-"):
                raise KifuError(
                    f"expected side to move '+' or '-', got {line!r}", source, number
                )
            side = line
            state = "moves"
            continue

        # Move section: alternating moves, optional times, one special end
        if line in SPECIALS:
            ended = True
            continue
        if line.startswith("%"):
            raise KifuError(f"unknown special move {line!r}", source, number)
        if line.startswith("T"):
            if not moves or not TIME_RE.match(line):
                raise KifuError(f"invalid time line {line!r}", source, number)
            continue
        match = MOVE_RE.match(line)
        if not match:
            raise KifuError(f"invalid move line {line!r}", source, number)
        sign, origin, target, piece = match.groups()
        expected_sign = side if len(moves) % 2 == 0 else ("-" if side == "+" else "+")
        if sign != expected_sign:
            raise KifuError(
                f"moves must alternate from {side!r}, got {sign!r}", source, number
            )
        _check_square(origin, source, number, allow_drop=True)
        _check_square(target, source, number)
        if origin == target:
            raise KifuError(f"move {line!r} stays on the same square", source, number)
        if piece not in PIECES:
            raise KifuError(f"invalid move piece {piece!r}", source, number)
        moves.append(line)

    if state != "moves":
        raise KifuError("record has no complete starting position", source)
    if not ended:
        raise KifuError("record must end with a special-move line", source)

    # Game identity: position, side to move, and move sequence
    if seen_games is not None:
        key = (tuple(position), side, tuple(moves))
        if key in seen_games:
            first_source, first_line = seen_games[key]
            raise KifuError(
                f"duplicate game; first seen at {first_source}:{first_line}",
                source, 1,
            )
        seen_games[key] = (source, 1)
    return len(moves)


def validate_manifest(root):
    """Validate data/sources.json against the data files under root/data."""
    root = Path(root)
    data_dir = root / "data"
    manifest_path = data_dir / "sources.json"
    if not manifest_path.is_file():
        raise KifuError("missing provenance manifest", manifest_path)
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise KifuError(f"manifest is not valid JSON: {error}", manifest_path) from error

    # Manifest shape
    if not isinstance(manifest, dict) or set(manifest) != {"format", "sources"}:
        raise KifuError(
            "manifest must be an object with exactly 'format' and 'sources'",
            manifest_path,
        )
    if manifest["format"] != MANIFEST_FORMAT:
        raise KifuError(f"manifest format must be {MANIFEST_FORMAT!r}", manifest_path)
    if not isinstance(manifest["sources"], list):
        raise KifuError("manifest 'sources' must be a list", manifest_path)

    listed = {}
    for entry in manifest["sources"]:
        if not isinstance(entry, dict):
            raise KifuError("manifest source entry must be an object", manifest_path)
        required = {"file", "title", "author", "source", "license"}
        optional = {"retrieved", "notes"}
        if not required <= set(entry) <= required | optional:
            raise KifuError(
                f"manifest entry keys must be {sorted(required)} plus optional "
                f"{sorted(optional)}, got {sorted(entry)}",
                manifest_path,
            )
        for key in required:
            if not isinstance(entry[key], str) or not entry[key].strip():
                raise KifuError(
                    f"manifest entry {key!r} must be a non-empty string", manifest_path
                )
        if entry["license"] != REQUIRED_LICENSE:
            raise KifuError(
                f"data license must be {REQUIRED_LICENSE}, got {entry['license']!r}",
                manifest_path,
            )
        # Optional fields keep their declared types when present
        if "notes" in entry and not isinstance(entry["notes"], str):
            raise KifuError("manifest entry 'notes' must be a string", manifest_path)
        if "retrieved" in entry:
            retrieved = entry["retrieved"]
            valid_date = isinstance(retrieved, str) and bool(DATE_RE.match(retrieved))
            if valid_date:
                try:
                    datetime.date.fromisoformat(retrieved)
                except ValueError:
                    valid_date = False
            if not valid_date:
                raise KifuError(
                    "manifest entry 'retrieved' must be a real date (YYYY-MM-DD)",
                    manifest_path,
                )
        # Provenance: an original work, or an https source with a retrieval date
        if entry["source"] != "original":
            if not entry["source"].startswith("https://"):
                raise KifuError(
                    "manifest source must be 'original' or an https URL", manifest_path
                )
            if "retrieved" not in entry:
                raise KifuError(
                    "externally sourced data needs a 'retrieved' date (YYYY-MM-DD)",
                    manifest_path,
                )
        name = entry["file"]
        if Path(name).name != name or not name.endswith(".csa"):
            raise KifuError(
                f"manifest file {name!r} must be a plain .csa file name under data/",
                manifest_path,
            )
        if name in listed:
            raise KifuError(f"duplicate manifest entry for {name!r}", manifest_path)
        listed[name] = entry

    # Every data file listed, every listed file present: no unknown provenance
    on_disk = {path.name for path in data_dir.glob("*.csa")} if data_dir.is_dir() else set()
    for name in sorted(on_disk - set(listed)):
        raise KifuError(f"data file {name!r} has no provenance entry", manifest_path)
    for name in sorted(set(listed) - on_disk):
        raise KifuError(f"manifest lists missing data file {name!r}", manifest_path)
    return listed


def validate_root(root):
    """Validate manifest and every listed record; return summary counts."""
    root = Path(root)
    listed = validate_manifest(root)
    total_moves = 0
    # One game registry across every file: no cross-file duplicates
    seen_games = {}
    for name in sorted(listed):
        path = root / "data" / name
        total_moves += parse_kifu(
            path.read_text(encoding="utf-8"), path, seen_games
        )
    return len(listed), total_moves


def main(argv):
    # Default root is the repository containing this tool
    root = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parent.parent
    try:
        files, moves = validate_root(root)
    except KifuError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(f"ok: {files} kifu file(s), {moves} move(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
