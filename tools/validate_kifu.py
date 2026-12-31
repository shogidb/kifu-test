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
from urllib.parse import urlparse

# Format constants
HEADER = "V2.2"
MANIFEST_FORMAT = "kifu-test-sources/1"
REQUIRED_LICENSE = "CC0-1.0"

# CSA piece codes, unpromoted and promoted
PIECES = {
    "FU", "KY", "KE", "GI", "KI", "KA", "HI", "OU",
    "TO", "NY", "NK", "NG", "UM", "RY",
}
# Pieces that can sit in hand or be dropped: unpromoted, never the king
HAND_PIECES = {"FU", "KY", "KE", "GI", "KI", "KA", "HI"}

# Standard initial position, square to piece, for PI removal checks
_BACK_RANK = ["KY", "KE", "GI", "KI", "OU", "KI", "GI", "KE", "KY"]
INITIAL_PIECES = {}
for _index, _piece in enumerate(_BACK_RANK):
    INITIAL_PIECES[f"{9 - _index}1"] = _piece
    INITIAL_PIECES[f"{9 - _index}9"] = _piece
for _file in range(1, 10):
    INITIAL_PIECES[f"{_file}3"] = "FU"
    INITIAL_PIECES[f"{_file}7"] = "FU"
INITIAL_PIECES.update({"82": "HI", "22": "KA", "88": "KA", "28": "HI"})

SPECIALS = {
    "%TORYO", "%CHUDAN", "%SENNICHITE", "%TIME_UP", "%ILLEGAL_MOVE",
    "%+ILLEGAL_ACTION", "%-ILLEGAL_ACTION", "%JISHOGI", "%KACHI",
    "%HIKIWAKE", "%MATTA", "%TSUMI", "%FUZUMI", "%ERROR",
}

META_RE = re.compile(r"^\$([A-Z][A-Z0-9_]*):(.*)$")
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
        if square == " * ":
            # Empty square, exactly as defined
            continue
        if square[0] not in "+-" or square[1:] not in PIECES:
            raise KifuError(f"invalid board square {square!r}", source, line)


def _parse_hand_line(text, source, line):
    # P+ or P- then 00+piece groups, or a lone 00AL for all remaining pieces
    body = text[2:]
    if len(body) % 4 != 0:
        raise KifuError("hand line must hold square+piece groups", source, line)
    if body == "00AL":
        return
    for index in range(0, len(body), 4):
        square, piece = body[index:index + 2], body[index + 2:index + 4]
        if square != "00":
            raise KifuError(
                f"hand group {body[index:index + 4]!r} must start with 00",
                source, line,
            )
        if piece not in HAND_PIECES:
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
    metadata_keys = set()
    hand_sides = set()
    position = []  # Starting-position lines, part of the game identity
    side = None
    moves = []
    time_seen = False  # At most one time line follows each move
    ended = False
    state = "header"  # header -> position -> moves -> ended

    for number, raw in enumerate(lines[1:], start=2):
        # No tabs; trailing whitespace only as board-square padding
        if "\t" in raw:
            raise KifuError("tab characters are not allowed", source, number)
        if raw != raw.rstrip() and not re.match(r"^P[1-9]", raw):
            raise KifuError("trailing whitespace is not allowed", source, number)
        line = raw
        if not line or line.startswith("'"):
            # Blank lines and comments carry no data
            continue
        if ended:
            raise KifuError("content after the special-move line", source, number)

        if state == "header":
            if line.startswith("N+") or line.startswith("N-"):
                if line[1] in players:
                    raise KifuError(f"duplicate player line N{line[1]}", source, number)
                if not line[2:] or line[2:] != line[2:].strip():
                    raise KifuError(
                        "player name must be non-empty without surrounding "
                        "whitespace", source, number,
                    )
                players.add(line[1])
                continue
            if line.startswith("$"):
                match = META_RE.match(line)
                if not match:
                    raise KifuError(f"invalid metadata line {line!r}", source, number)
                key, value = match.groups()
                if key in metadata_keys:
                    raise KifuError(f"duplicate metadata key {key!r}", source, number)
                if not value or value != value.strip():
                    raise KifuError(
                        "metadata value must be non-empty without surrounding "
                        "whitespace", source, number,
                    )
                metadata_keys.add(key)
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
                removed = set()
                for index in range(0, len(rest), 4):
                    square = rest[index:index + 2]
                    piece = rest[index + 2:index + 4]
                    _check_square(square, source, number)
                    if square in removed:
                        raise KifuError(
                            f"PI removal square {square!r} repeated",
                            source, number,
                        )
                    # Removal must name the piece on that initial square
                    if INITIAL_PIECES.get(square) != piece:
                        raise KifuError(
                            f"PI removal {square}{piece} does not match the "
                            "standard initial position", source, number,
                        )
                    removed.add(square)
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
                if line[1] in hand_sides:
                    raise KifuError(
                        f"duplicate hand line P{line[1]}", source, number
                    )
                hand_sides.add(line[1])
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
            if not moves or time_seen or not TIME_RE.match(line):
                raise KifuError(f"invalid time line {line!r}", source, number)
            time_seen = True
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
        if origin == "00" and piece not in HAND_PIECES:
            # A drop comes from hand: unpromoted, never the king
            raise KifuError(f"invalid drop piece {piece!r}", source, number)
        moves.append(line)
        time_seen = False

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


def _read_utf8(path):
    # Strict UTF-8, reported as a validation error rather than a crash
    try:
        return path.read_bytes().decode("utf-8")
    except UnicodeDecodeError as error:
        raise KifuError(f"file is not valid UTF-8: {error}", path) from error


def _object_no_duplicate_keys(pairs):
    # JSON object with duplicate keys rejected, at any level
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def _check_source_url(url, manifest_path):
    # External source: https URL with a host and no embedded credentials
    if any(char.isspace() or ord(char) < 0x20 for char in url):
        raise KifuError("manifest source URL contains whitespace", manifest_path)
    parsed = urlparse(url)
    try:
        port = parsed.port
    except ValueError:
        port = -1
    if (
        parsed.scheme != "https" or not parsed.hostname
        or parsed.username or parsed.password or port == -1
    ):
        raise KifuError(
            "manifest source must be an https URL with a host, a valid "
            "port if present, and no embedded credentials", manifest_path,
        )


def validate_manifest(root):
    """Validate data/sources.json against the data files under root/data."""
    root = Path(root)
    data_dir = root / "data"
    manifest_path = data_dir / "sources.json"
    if not manifest_path.is_file():
        raise KifuError("missing provenance manifest", manifest_path)
    try:
        manifest = json.loads(
            _read_utf8(manifest_path),
            object_pairs_hook=_object_no_duplicate_keys,
        )
    except (json.JSONDecodeError, ValueError) as error:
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
            if (
                not isinstance(entry[key], str) or not entry[key]
                or entry[key] != entry[key].strip()
            ):
                raise KifuError(
                    f"manifest entry {key!r} must be a non-empty string "
                    "without surrounding whitespace", manifest_path
                )
        if entry["license"] != REQUIRED_LICENSE:
            raise KifuError(
                f"data license must be {REQUIRED_LICENSE}, got {entry['license']!r}",
                manifest_path,
            )
        # Optional fields keep their declared types when present
        if "notes" in entry and (
            not isinstance(entry["notes"], str) or not entry["notes"]
            or entry["notes"] != entry["notes"].strip()
        ):
            raise KifuError(
                "manifest entry 'notes' must be a non-empty string without "
                "surrounding whitespace", manifest_path,
            )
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
        if entry["source"] == "original":
            if "retrieved" in entry:
                raise KifuError(
                    "original data must not carry a 'retrieved' date",
                    manifest_path,
                )
        else:
            _check_source_url(entry["source"], manifest_path)
            if "retrieved" not in entry:
                raise KifuError(
                    "externally sourced data needs a 'retrieved' date (YYYY-MM-DD)",
                    manifest_path,
                )
        name = entry["file"]
        stem = name[:-4] if name.endswith(".csa") else ""
        if (
            Path(name).name != name or not stem or stem.startswith(".")
            or "\\" in name or any(char.isspace() for char in name)
        ):
            raise KifuError(
                f"manifest file {name!r} must be a plain .csa file name under "
                "data/, with a non-empty stem not starting with a dot and "
                "no whitespace", manifest_path,
            )
        if name in listed:
            raise KifuError(f"duplicate manifest entry for {name!r}", manifest_path)
        listed[name] = entry

    # data/ holds only the manifest and the listed records
    entries = list(data_dir.iterdir()) if data_dir.is_dir() else []
    on_disk = {path.name for path in entries if path.is_file()}
    for path in sorted(entries, key=lambda item: item.name):
        if path.is_dir():
            raise KifuError(
                f"data directory must not contain subdirectory {path.name!r}",
                manifest_path,
            )
    for name in sorted(on_disk - set(listed) - {"sources.json"}):
        raise KifuError(
            f"data file {name!r} is not a listed .csa record", manifest_path
        )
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
        total_moves += parse_kifu(_read_utf8(path), path, seen_games)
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
