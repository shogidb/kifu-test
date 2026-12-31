#!/usr/bin/env python3
"""Validate kifu-test game records and their provenance manifest.

Standard library only. Expectations come from the CSA V2.2 notation rules
and the format definition in README.md, not from any kifu producer.
"""

import datetime
import hashlib
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

# Format constants
HEADER = "V2.2"
MANIFEST_FORMAT = "kifu-test-sources/1"
MANIFEST_FORMAT_V2 = "kifu-test-sources/2"
INDEX_FORMAT = "kifu-test-ki2-index/3"
REQUIRED_LICENSE = "CC0-1.0"
# A collection may honestly record that its terms are not verified yet;
# it must never silently claim CC0
LICENSE_STATUSES = {"CC0-1.0", "public-domain", "unverified"}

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
KI2_HEADER_DATE_RE = re.compile(
    r"(?:開始日時|対局日時|対局日|日時)\s*[:：]\s*"
    r"([0-9]{4})[/\-年]([0-9]{1,2})[/\-月]\.?([0-9]{1,2})"
)
PARTIAL_DATE_RE = re.compile(r"^([0-9]{4})-([0-9]{2})-([0-9]{2})$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
# Collection layout: one period subdirectory per record, half-century
# before 1900 (1600, 1650, ..., 1850) and decade from 1900
# (1900, 1910, 1920),
# nothing else, each holding its own index.json for exactly its own
# records. The all-lowercase name carries the header date (western
# year first) and the sente (shitate) and gote (uwate) surname romaji
# in that order. The archive member stem is appended only when date
# and surnames alone would collide; a name that needs no
# disambiguation carries no stem
KI2_FILE_RE = re.compile(
    r"^([0-9]{4}-[0-9]{2}-[0-9]{2})-([a-z]+)-([a-z]+)"
    r"(?:-([a-z0-9][a-z0-9_-]*))?\.ki2$"
)
PERIOD_DIR_RE = re.compile(r"^[0-9]{4}$")


def _period_dir_name(year):
    # Half-century bucket before 1900, decade bucket from 1900
    span = 50 if year < 1900 else 10
    return f"{year // span * span:04d}"


def _is_period_dir_name(name):
    # A period directory starts its own bucket, nothing else
    return (bool(PERIOD_DIR_RE.match(name))
            and _period_dir_name(int(name)) == name)

# KI2 move notation: side mark, destination, piece, ordered suffixes.
# Promoted piece names are two characters; the rest are one
KI2_PROMOTED_NAMES = {"成香", "成桂", "成銀"}
KI2_PIECE_NAMES = {
    "歩", "香", "桂", "銀", "金", "角", "飛", "玉", "王",
    "と", "馬", "龍", "竜",
} | KI2_PROMOTED_NAMES
# Pieces that can promote, and pieces that can be dropped from hand
KI2_PROMOTABLE = {"歩", "香", "桂", "銀", "角", "飛"}
KI2_DROPPABLE = {"歩", "香", "桂", "銀", "金", "角", "飛"}
KI2_MOVE_RE = re.compile(
    r"^([▲△])(?:([１-９][一二三四五六七八九])|(同)[\u3000 ]?)"
    r"(成香|成桂|成銀|.)"
    r"(?:(打)|([右左直])?([上引寄行])?(不成|成)?)$"
)
KI2_ENDING_RE = re.compile(
    r"^まで([0-9]+)手で(?:(?:先手|後手|下手|上手)の?勝ち|中断|持将棋)$"
)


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


def _read_ki2_record(path, data=None):
    # Stored records are UTF-8 with LF endings; Shift_JIS bytes and
    # CRLF endings from the source archive are rejected, not repaired
    if data is None:
        data = path.read_bytes()
    if b"\r" in data:
        raise KifuError(
            "KI2 record contains CR; stored records use LF endings",
            path)
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise KifuError(
            f"KI2 record is not valid UTF-8: {error}", path) from error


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

    # Manifest shape: v1 lists CSA files only, v2 adds KI2 collections
    if not isinstance(manifest, dict):
        raise KifuError("manifest must be an object", manifest_path)
    if manifest.get("format") == MANIFEST_FORMAT:
        if set(manifest) != {"format", "sources"}:
            raise KifuError(
                "v1 manifest must hold exactly 'format' and 'sources'",
                manifest_path,
            )
        collections = []
    elif manifest.get("format") == MANIFEST_FORMAT_V2:
        if set(manifest) != {"format", "sources", "collections"}:
            raise KifuError(
                "v2 manifest must hold exactly 'format', 'sources', and "
                "'collections'", manifest_path,
            )
        collections = manifest["collections"]
        if not isinstance(collections, list):
            raise KifuError(
                "manifest 'collections' must be a list", manifest_path)
    else:
        raise KifuError(
            f"manifest format must be {MANIFEST_FORMAT!r} or "
            f"{MANIFEST_FORMAT_V2!r}", manifest_path)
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

    # Collections are validated for shape here and contents below
    directories = set()
    for collection in collections:
        _validate_collection_shape(collection, manifest_path)
        if collection["directory"] in directories:
            raise KifuError(
                f"duplicate collection directory "
                f"{collection['directory']!r}", manifest_path)
        directories.add(collection["directory"])

    # data/ holds only the manifest, listed CSA records, and the
    # declared collection directories
    entries = list(data_dir.iterdir()) if data_dir.is_dir() else []
    on_disk = {path.name for path in entries if path.is_file()}
    subdirectories = {path.name for path in entries if path.is_dir()}
    for name in sorted(subdirectories - directories):
        raise KifuError(
            f"data directory must not contain undeclared subdirectory "
            f"{name!r}", manifest_path)
    for name in sorted(directories - subdirectories):
        raise KifuError(
            f"manifest lists missing collection directory {name!r}",
            manifest_path)
    for name in sorted(on_disk - set(listed) - {"sources.json"}):
        raise KifuError(
            f"data file {name!r} is not a listed .csa record", manifest_path
        )
    for name in sorted(set(listed) - on_disk):
        raise KifuError(f"manifest lists missing data file {name!r}", manifest_path)
    return listed, collections


def _canonical_string(value):
    # Non-empty string without surrounding whitespace
    return (isinstance(value, str) and bool(value)
            and value == value.strip())


def _positive_int(value):
    # JSON true is an int subclass; exclude it explicitly
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _validate_collection_shape(collection, manifest_path):
    # One imported collection: provenance, archive identity, selection
    if not isinstance(collection, dict):
        raise KifuError("collection entry must be an object", manifest_path)
    required = {
        "id", "format", "directory", "title", "author", "source",
        "retrieved", "license_status", "archive", "selection",
    }
    if not required <= set(collection) <= required | {"notes"}:
        raise KifuError(
            f"collection keys must be {sorted(required)} plus optional "
            f"'notes', got {sorted(collection)}", manifest_path)
    for key in ("id", "directory", "title", "author", "source", "notes"):
        if key in collection and not _canonical_string(collection[key]):
            raise KifuError(
                f"collection {key!r} must be a non-empty string without "
                "surrounding whitespace", manifest_path)
    if collection["format"] != "KI2":
        raise KifuError(
            f"collection format must be 'KI2', got "
            f"{collection['format']!r}", manifest_path)
    if (Path(collection["directory"]).name != collection["directory"]
            or collection["directory"].startswith(".")
            or any(char.isspace() for char in collection["directory"])):
        raise KifuError(
            "collection directory must be a plain directory name",
            manifest_path)
    if collection["license_status"] not in LICENSE_STATUSES:
        raise KifuError(
            f"collection license_status must be one of "
            f"{sorted(LICENSE_STATUSES)}", manifest_path)
    _check_source_url(collection["source"], manifest_path)
    retrieved = collection["retrieved"]
    valid_date = isinstance(retrieved, str) and bool(DATE_RE.match(retrieved))
    if valid_date:
        try:
            datetime.date.fromisoformat(retrieved)
        except ValueError:
            valid_date = False
    if not valid_date:
        raise KifuError(
            "collection 'retrieved' must be a real date (YYYY-MM-DD)",
            manifest_path)
    archive = collection["archive"]
    if (not isinstance(archive, dict)
            or set(archive) != {"name", "bytes", "sha256", "files",
                                "expanded_bytes"}
            or not _canonical_string(archive["name"])
            or not _positive_int(archive["bytes"])
            or not _positive_int(archive["files"])
            or not _positive_int(archive["expanded_bytes"])
            or not isinstance(archive["sha256"], str)
            or not SHA256_RE.match(archive["sha256"])):
        raise KifuError(
            "collection archive must name the archive file with positive "
            "byte/file counts and a sha256 digest", manifest_path)
    selection = collection["selection"]
    if (not isinstance(selection, dict)
            or set(selection) != {"rule", "max_year", "games", "bytes",
                                  "date_min", "date_max"}
            or not _canonical_string(selection["rule"])
            or not _positive_int(selection["max_year"])
            or not _positive_int(selection["games"])
            or not _positive_int(selection["bytes"])
            or not _valid_partial_date(selection["date_min"])
            or not _valid_partial_date(selection["date_max"])):
        raise KifuError(
            "collection selection must state its rule, max year, game "
            "and byte counts, and partial-date bounds", manifest_path)


def _valid_partial_date(value):
    # YYYY-MM-DD where 00 month or day means unknown in the source
    if not isinstance(value, str):
        return False
    match = PARTIAL_DATE_RE.match(value)
    if not match:
        return False
    year, month, day = (int(part) for part in match.groups())
    if month == 0:
        return day == 0
    if month > 12:
        return False
    if day == 0:
        return True
    try:
        datetime.date(year, month, day)
    except ValueError:
        return False
    return True


def parse_ki2_header_date_raw(text, source="<ki2>"):
    # Header date exactly as written, before any normalisation
    match = KI2_HEADER_DATE_RE.search(text)
    if not match:
        raise KifuError("KI2 record has no header date", source)
    return tuple(int(part) for part in match.groups())


def parse_ki2_header_date(text, source="<ki2>"):
    # Header date normalised to YYYY-MM-DD with 00 for unknown parts
    year, month, day = parse_ki2_header_date_raw(text, source)
    if not 1 <= month <= 12:
        month, day = 0, 0
    elif day:
        try:
            datetime.date(year, month, day)
        except ValueError:
            day = 0
    return f"{year:04d}-{month:02d}-{day:02d}"


def _ki2_move_tokens(line):
    # Split a move line into move tokens at each side mark; moves may be
    # space-separated or concatenated, so whitespace carries no meaning
    return [token for token in re.split(r"(?=[▲△])", line) if token]


def parse_ki2_moves(text, source="<ki2>", anomalies=None):
    """Validate the KI2 move section of one record; return move count.

    Notation only: destination, piece name, suffix order, side
    alternation, and the ending line. Legality belongs to a rules
    library. Header lines and any starting-position diagram before the
    first move are outside this check. When anomalies is a list, an
    ending-count mismatch or trailing content after the ending is
    appended to it instead of raising, so an imported collection can
    audit known source anomalies explicitly.
    """
    moves = 0
    previous_sign = None
    ended = False
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("*"):
            # Blank lines and comments carry no moves
            continue
        if ended:
            if anomalies is None:
                raise KifuError(
                    "content after the KI2 ending line", source, number)
            anomalies.append({
                "kind": "trailing_content_after_ending",
                "line": number,
                "text": line,
            })
            continue
        if line.startswith("まで"):
            match = KI2_ENDING_RE.match(line)
            if not match:
                raise KifuError(
                    f"invalid KI2 ending line {line!r}", source, number)
            if moves == 0:
                raise KifuError(
                    "KI2 record has an ending but no moves", source, number)
            ending_moves = int(match.group(1))
            if ending_moves != moves:
                if anomalies is None:
                    raise KifuError(
                        f"KI2 ending says {ending_moves} move(s), record "
                        f"holds {moves}", source, number)
                anomalies.append({
                    "kind": "ending_move_count_mismatch",
                    "moves": moves,
                    "ending_moves": ending_moves,
                })
            ended = True
            continue
        if not line.startswith(("▲", "△")):
            if moves:
                raise KifuError(
                    f"unexpected line in KI2 move section {line!r}",
                    source, number)
            # Header or starting-position diagram before the first move
            continue
        for token in _ki2_move_tokens(line.replace(" ", "")):
            token = token.strip()
            match = KI2_MOVE_RE.match(token)
            if not match:
                raise KifuError(
                    f"invalid KI2 move {token!r}", source, number)
            sign, square, same, piece, drop, _disamb, _motion, promotion = (
                match.groups())
            if piece not in KI2_PIECE_NAMES:
                raise KifuError(
                    f"unknown KI2 piece {piece!r} in {token!r}",
                    source, number)
            if same and moves == 0:
                raise KifuError(
                    "first KI2 move cannot use the same-square mark",
                    source, number)
            if sign == previous_sign:
                raise KifuError(
                    "KI2 move signs must alternate", source, number)
            if drop and piece not in KI2_DROPPABLE:
                raise KifuError(
                    f"KI2 piece {piece!r} cannot be dropped",
                    source, number)
            if promotion and piece not in KI2_PROMOTABLE:
                raise KifuError(
                    f"KI2 piece {piece!r} cannot promote or decline "
                    "promotion", source, number)
            previous_sign = sign
            moves += 1
    if moves == 0:
        raise KifuError("KI2 record has no moves", source)
    if not ended:
        raise KifuError("KI2 record has no ending line", source)
    return moves


AUDIT_FORMAT = "kifu-test-ki2-audit/4"
# Japan adopted the Gregorian calendar from 1873; earlier header dates
# are lunisolar dates taken as given, counted here but not converted
GREGORIAN_ADOPTION_YEAR = 1873
# Header field line: a short name, a full-width or ASCII colon, a value
# kept exactly as written; the vocabulary itself is not defined here,
# the audit only measures which field names and values occur
KI2_HEADER_FIELD_RE = re.compile(r"^([^：:\s][^：:]{0,19})[：:](.*)$")
# Field-like comment line: stricter than a header field, because free
# commentary reaches a colon mid-sentence (a URL, say). A prefix with
# whitespace or sentence punctuation is a sentence fragment, not a
# field name, so such a comment is measured as free text. A narrative
# prefix without either still counts as field-like: no mechanical
# rule separates it from a rare genuine field, and the prefix list
# shows its occurrence count, so the reader can see it is a singleton
KI2_COMMENT_FIELD_RE = re.compile(
    r"^([^：:\s。、][^：:\s。、]{0,19})[：:](.*)$")
# Player roles as written in the header; no normalisation is applied
KI2_PLAYER_ROLES = ("先手", "後手", "下手", "上手")
# Hereditary generation prefix, for candidate listing only: names that
# differ only by this prefix are usually different people, so the audit
# lists them as confusable candidates, never as the same player
KI2_GENERATION_PREFIX_RE = re.compile(r"^(?:初|[一二三四五六七八九十]+)代")
# Handicap field and roles as written; a record naming the handicap
# roles without the handicap field is listed in the audit as found
KI2_HANDICAP_FIELD = "手合割"
KI2_HANDICAP_ROLES = ("下手", "上手")


def parse_ki2_header(text):
    """Split the pre-move header into (fields, non-field lines).

    Fields are (name, value) pairs in written order, values exactly as
    written. Blank lines and comment lines carry no header data. Any
    other line before the first move that is not a field line (a
    starting-position diagram, say) is returned verbatim so the audit
    can bound what the header vocabulary does not cover.
    """
    fields = []
    non_field = []
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith(("▲", "△")):
            break
        if not line or line.startswith("*"):
            continue
        match = KI2_HEADER_FIELD_RE.match(line)
        if match:
            fields.append((match.group(1), match.group(2)))
        else:
            non_field.append(line)
    return fields, non_field


def _edit_distance_one(first, second):
    # True when the names differ by one substitution, insertion, or
    # deletion; candidate generation only, no identity claim
    if abs(len(first) - len(second)) > 1:
        return False
    if len(first) == len(second):
        return sum(a != b for a, b in zip(first, second)) == 1
    if len(first) > len(second):
        first, second = second, first
    index = other = skipped = 0
    while index < len(first) and other < len(second):
        if first[index] == second[other]:
            index += 1
            other += 1
        else:
            other += 1
            skipped += 1
            if skipped > 1:
                return False
    return True


def _player_name_candidates(player_names):
    """List confusable player-name pairs with their reasons.

    Reasons are mechanical relations between the written forms:
    whitespace-only difference, generation-prefix-only difference,
    one name contained in the other (joint names included), and edit
    distance one. Listing a pair asserts nothing about identity;
    normalisation stays undefined until decided.
    """
    names = sorted(player_names)
    reasons = {}
    for index, first in enumerate(names):
        for second in names[index + 1:]:
            pair_reasons = []
            if (re.sub(r"\s", "", first) == re.sub(r"\s", "", second)):
                pair_reasons.append("whitespace_only_difference")
            if (KI2_GENERATION_PREFIX_RE.sub("", first)
                    == KI2_GENERATION_PREFIX_RE.sub("", second)):
                pair_reasons.append("generation_prefix_only_difference")
            if first in second or second in first:
                pair_reasons.append("containment")
            if _edit_distance_one(first, second):
                pair_reasons.append("edit_distance_one")
            if pair_reasons:
                reasons[(first, second)] = pair_reasons
    return [
        {
            "names": [
                {"name": first, "games": player_names[first]},
                {"name": second, "games": player_names[second]},
            ],
            "reasons": pair_reasons,
        }
        for (first, second), pair_reasons in sorted(reasons.items())
    ]


def _new_audit(directory):
    # Audit accumulator for one collection, in index order; header and
    # player accumulators hold distinct written forms only, so memory
    # is bounded by vocabulary size, not by collection size
    return {
        "format": AUDIT_FORMAT,
        "collection_directory": directory,
        "games": 0,
        "counts": {},
        "unknown_month": [],
        "unknown_day": [],
        "raw_invalid_calendar_date": [],
        "ending_move_count_mismatch": [],
        "trailing_content_after_ending": [],
        "header_anomalies": [],
        "empty_comment_field_values": [],
        "_full_date": 0,
        "_pre_1873": 0,
        "_header_fields": {},
        "_header_non_field_lines": {},
        "_player_names": {},
        "_player_roles": {},
        "_comments": {
            "occurrences": 0, "games": 0, "distinct": set(),
            "positions": {}, "shapes": {}, "prefixes": {},
        },
    }


def _audit_record(audit, entry, text, anomalies):
    # Fold one indexed record into the audit accumulator
    audit["games"] += 1
    date = entry["date"]
    year, month, day = (int(part) for part in date.split("-"))
    if year < GREGORIAN_ADOPTION_YEAR:
        audit["_pre_1873"] += 1
    if month == 0:
        audit["unknown_month"].append({"file": entry["file"], "date": date})
    elif day == 0:
        audit["unknown_day"].append({"file": entry["file"], "date": date})
    else:
        audit["_full_date"] += 1
    raw_year, raw_month, raw_day = parse_ki2_header_date_raw(text)
    raw_invalid = False
    if raw_month == 0:
        raw_invalid = raw_day != 0
    elif raw_month > 12:
        raw_invalid = True
    elif raw_day:
        try:
            datetime.date(raw_year, raw_month, raw_day)
        except ValueError:
            raw_invalid = True
    if raw_invalid:
        audit["raw_invalid_calendar_date"].append({
            "file": entry["file"],
            "header_date": f"{raw_year:04d}-{raw_month:02d}-{raw_day:02d}",
            "index_date": date,
        })
    for anomaly in anomalies:
        listed = {"file": entry["file"]}
        listed.update(
            {key: value for key, value in anomaly.items() if key != "kind"})
        audit[anomaly["kind"]].append(listed)
    # Header vocabulary as written: field names, value counts, and the
    # pre-move lines that are not field lines at all
    fields, non_field = parse_ki2_header(text)
    seen_fields = set()
    duplicated_fields = set()
    for name, value in fields:
        stats = audit["_header_fields"].setdefault(name, {
            "games": 0, "occurrences": 0, "values": set(),
            "empty_values": 0, "duplicate_in_record": 0,
        })
        if name not in seen_fields:
            stats["games"] += 1
            seen_fields.add(name)
        elif name not in duplicated_fields:
            # Records holding the field more than once, counted once
            stats["duplicate_in_record"] += 1
            duplicated_fields.add(name)
        stats["occurrences"] += 1
        stats["values"].add(value)
        if value == "":
            stats["empty_values"] += 1
        if name in KI2_PLAYER_ROLES:
            audit["_player_roles"][name] = (
                audit["_player_roles"].get(name, 0) + 1)
            audit["_player_names"][value] = (
                audit["_player_names"].get(value, 0) + 1)
    for line in non_field:
        audit["_header_non_field_lines"][line] = (
            audit["_header_non_field_lines"].get(line, 0) + 1)
    # Header anomalies per record, as written: empty values, fields
    # held more than once with all their values, handicap roles with
    # no handicap field, and a starting-position diagram (board lines
    # among the non-field lines, listed verbatim with them)
    values_by_field = {}
    for name, value in fields:
        values_by_field.setdefault(name, []).append(value)
        if value == "":
            audit["header_anomalies"].append({
                "file": entry["file"], "kind": "empty_field_value",
                "field": name,
            })
    for name, values in values_by_field.items():
        if len(values) > 1:
            audit["header_anomalies"].append({
                "file": entry["file"], "kind": "duplicate_field",
                "field": name, "values": values,
            })
    roles = [role for role in KI2_HANDICAP_ROLES
             if role in values_by_field]
    if roles and KI2_HANDICAP_FIELD not in values_by_field:
        audit["header_anomalies"].append({
            "file": entry["file"],
            "kind": "handicap_roles_without_handicap_field",
            "roles": roles,
        })
    if any(line.startswith(("|", "+---")) for line in non_field):
        audit["header_anomalies"].append({
            "file": entry["file"], "kind": "starting_position_diagram",
            "lines": non_field,
        })
    _audit_comments(audit, entry["file"], text)


def _audit_comments(audit, file_name, text):
    # Comment line vocabulary as written, measured not defined: every
    # line starting with *, by position (header, move section, after
    # the ending) and by mechanical shape. A field-like comment splits
    # at its first colon like a header field and its prefix is counted
    # with distinct and empty values; a versus line names both
    # players; anything else is free text. Distinct texts are counted,
    # never listed, so the audit stays bounded by vocabulary shape.
    # Empty field-like values are the one per-record enumeration, like
    # empty header fields: which records lack the value is the audit
    # question, and the list is bounded by the empty count itself
    comments = audit["_comments"]
    started = ended = False
    record_shapes = set()
    record_prefixes = set()
    record_comments = 0
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith(("▲", "△")):
            started = True
        elif line.startswith("まで"):
            ended = True
        if not line.startswith("*"):
            continue
        content = line[1:]
        record_comments += 1
        comments["occurrences"] += 1
        comments["distinct"].add(content)
        position = ("after_ending" if ended
                    else "move_section" if started else "header")
        comments["positions"][position] = (
            comments["positions"].get(position, 0) + 1)
        match = KI2_COMMENT_FIELD_RE.match(content)
        if match:
            shape = "field_like"
            prefix, value = match.group(1), match.group(2)
            stats = comments["prefixes"].setdefault(prefix, {
                "games": 0, "occurrences": 0, "values": set(),
                "empty_values": 0, "positions": {},
            })
            # Position split per prefix: a header field-like prefix
            # and a move-section one are different vocabulary in use,
            # even where the written prefix is the same
            stats["positions"][position] = (
                stats["positions"].get(position, 0) + 1)
            if prefix not in record_prefixes:
                stats["games"] += 1
                record_prefixes.add(prefix)
            stats["occurrences"] += 1
            stats["values"].add(value)
            if value == "":
                stats["empty_values"] += 1
                audit["empty_comment_field_values"].append({
                    "file": file_name, "prefix": prefix,
                })
        elif "vs" in content:
            shape = "versus"
        else:
            shape = "free_text"
        shape_stats = comments["shapes"].setdefault(shape, {
            "games": 0, "occurrences": 0, "distinct": set(),
        })
        if shape not in record_shapes:
            shape_stats["games"] += 1
            record_shapes.add(shape)
        shape_stats["occurrences"] += 1
        shape_stats["distinct"].add(content)
    if record_comments:
        comments["games"] += 1


def _finish_audit(audit):
    # Header vocabulary summary, sorted by field name as written
    header_fields = audit.pop("_header_fields")
    audit["header_fields"] = [
        {
            "field": name,
            "games": stats["games"],
            "occurrences": stats["occurrences"],
            "distinct_values": len(stats["values"]),
            "empty_values": stats["empty_values"],
            "duplicate_in_record": stats["duplicate_in_record"],
        }
        for name, stats in sorted(header_fields.items())
    ]
    # Pre-move lines outside the field shape, verbatim with counts
    non_field = audit.pop("_header_non_field_lines")
    audit["header_non_field_lines"] = [
        {"line": line, "occurrences": count}
        for line, count in sorted(non_field.items())
    ]
    # Player names as written, plus confusable pairs; joint names and
    # whitespace-bearing names are listed, never split or normalised
    player_names = audit.pop("_player_names")
    audit["player_names"] = {
        "distinct": len(player_names),
        "slots": sum(player_names.values()),
        "roles": dict(sorted(audit.pop("_player_roles").items())),
        "joint_names": [
            {"name": name, "games": count}
            for name, count in sorted(player_names.items())
            if "・" in name
        ],
        "whitespace_names": [
            {"name": name, "games": count}
            for name, count in sorted(player_names.items())
            if re.search(r"\s", name)
        ],
    }
    audit["player_name_candidates"] = _player_name_candidates(player_names)
    # Comment vocabulary summary: shapes and field-like prefixes only
    comments = audit.pop("_comments")
    audit["comment_lines"] = {
        "occurrences": comments["occurrences"],
        "games": comments["games"],
        "distinct": len(comments["distinct"]),
        "positions": dict(sorted(comments["positions"].items())),
        "shapes": {
            shape: {
                "games": stats["games"],
                "occurrences": stats["occurrences"],
                "distinct": len(stats["distinct"]),
            }
            for shape, stats in sorted(comments["shapes"].items())
        },
        "prefixes": [
            {
                "prefix": prefix,
                "games": stats["games"],
                "occurrences": stats["occurrences"],
                "distinct_values": len(stats["values"]),
                "empty_values": stats["empty_values"],
                "positions": dict(sorted(stats["positions"].items())),
            }
            for prefix, stats in sorted(comments["prefixes"].items())
        ],
    }
    # Replace accumulators with the published counts
    audit["counts"] = {
        "full_date": audit.pop("_full_date"),
        "unknown_month": len(audit["unknown_month"]),
        "unknown_day": len(audit["unknown_day"]),
        "raw_invalid_calendar_date": len(
            audit["raw_invalid_calendar_date"]),
        "pre_1873_header_date": audit.pop("_pre_1873"),
        "ending_move_count_mismatch": len(
            audit["ending_move_count_mismatch"]),
        "trailing_content_after_ending": len(
            audit["trailing_content_after_ending"]),
        "distinct_header_fields": len(audit["header_fields"]),
        "header_non_field_line_occurrences": sum(
            entry["occurrences"]
            for entry in audit["header_non_field_lines"]),
        "distinct_player_names": audit["player_names"]["distinct"],
        "player_name_candidate_pairs": len(
            audit["player_name_candidates"]),
        "empty_field_values": sum(
            1 for entry in audit["header_anomalies"]
            if entry["kind"] == "empty_field_value"),
        "duplicate_fields": sum(
            1 for entry in audit["header_anomalies"]
            if entry["kind"] == "duplicate_field"),
        "handicap_roles_without_handicap_field": sum(
            1 for entry in audit["header_anomalies"]
            if entry["kind"]
            == "handicap_roles_without_handicap_field"),
        "starting_position_diagrams": sum(
            1 for entry in audit["header_anomalies"]
            if entry["kind"] == "starting_position_diagram"),
        "comment_line_occurrences": audit["comment_lines"]["occurrences"],
        "games_with_comment_lines": audit["comment_lines"]["games"],
        "distinct_comment_lines": audit["comment_lines"]["distinct"],
        "distinct_comment_prefixes": len(
            audit["comment_lines"]["prefixes"]),
        "empty_comment_field_values": len(
            audit["empty_comment_field_values"]),
    }
    return audit


def render_ki2_audit(audit):
    # Canonical audit file text: sorted keys, two-space indent, LF end
    return json.dumps(
        audit, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def _period_indexes(collection_dir):
    # One index per period directory, in period order; the
    # collection root itself holds no index and no records
    indexes = []
    for period_dir in sorted(collection_dir.iterdir()):
        if not period_dir.is_dir():
            continue
        index_path = period_dir / "index.json"
        index = json.loads(
            _read_utf8(index_path),
            object_pairs_hook=_object_no_duplicate_keys,
        )
        indexes.append((period_dir.name, index_path, index))
    return indexes


def build_ki2_audit(root, directory="ki2"):
    """Regenerate the audit for one collection from its indexes."""
    collection_dir = Path(root) / "data" / directory
    audit = _new_audit(directory)
    for period, _, index in _period_indexes(collection_dir):
        for entry in index["games"]:
            path = collection_dir / period / entry["file"]
            text = _read_ki2_record(path)
            anomalies = []
            parse_ki2_moves(text, path, anomalies)
            _audit_record(
                audit, dict(entry, file=f"{period}/{entry['file']}"),
                text, anomalies)
    return _finish_audit(audit)


def validate_collection(root, collection):
    """Validate one KI2 collection; return (games, moves, audit)."""
    directory = Path(root) / "data" / collection["directory"]
    if not directory.is_dir():
        raise KifuError("missing collection directory", directory)
    # Only period subdirectories, directly inside the collection:
    # no per-year splitting and no deeper nesting
    for path in sorted(directory.rglob("*")):
        if path.is_dir() and (path.parent != directory
                              or not _is_period_dir_name(path.name)):
            raise KifuError(
                f"collection subdirectory "
                f"{path.relative_to(directory)!r} is not allowed; "
                "only period directories (1600, 1650, ..., 1850, "
                "1900, 1910, 1920) hold "
                "records", directory)
    period_dirs = sorted(
        path.name for path in directory.iterdir() if path.is_dir())
    if not period_dirs:
        raise KifuError("collection holds no period directory",
                        directory)
    # Each period directory holds its own index for exactly its
    # own records; there is no single collection-wide index
    indexes = []
    for period in period_dirs:
        index_path = directory / period / "index.json"
        if not index_path.is_file():
            raise KifuError("missing period index", index_path)
        try:
            index = json.loads(
                _read_utf8(index_path),
                object_pairs_hook=_object_no_duplicate_keys,
            )
        except (json.JSONDecodeError, ValueError) as error:
            raise KifuError(
                f"period index is not valid JSON: {error}",
                index_path) from error
        if (not isinstance(index, dict)
                or set(index) != {"format", "games"}
                or index["format"] != INDEX_FORMAT
                or not isinstance(index["games"], list)
                or not index["games"]):
            raise KifuError(
                f"period index must hold format {INDEX_FORMAT!r} "
                "and a non-empty 'games' list", index_path)
        indexes.append((period, index_path, index))

    selection = collection["selection"]
    listed = {}
    stems = {}
    seen_hashes = {}
    seen_members = set()
    total_bytes = 0
    dates = []
    for period, index_path, index in indexes:
     previous_key = None
     for entry in index["games"]:
         if not isinstance(entry, dict) or set(entry) != {
                 "file", "date", "sente", "gote",
                 "sente_surname_romaji", "gote_surname_romaji",
                 "surname_romaji_estimated", "archive_member", "bytes",
                 "sha256"}:
             raise KifuError(
                 "index entry must hold file, date, sente, gote, "
                 "sente_surname_romaji, gote_surname_romaji, "
                 "surname_romaji_estimated, archive_member, bytes, "
                 "and sha256", index_path)
         file_name, date = entry["file"], entry["date"]
         name = f"{period}/{file_name}"
         match = (KI2_FILE_RE.match(file_name)
                  if isinstance(file_name, str) else None)
         if (not match or match.group(1) != date
                 or period != _period_dir_name(int(date[:4]))
                 or match.group(2) != entry["sente_surname_romaji"]
                 or match.group(3) != entry["gote_surname_romaji"]
                 or not _canonical_string(entry["sente"])
                 or not _canonical_string(entry["gote"])
                 or not isinstance(entry["surname_romaji_estimated"],
                                   bool)):
             raise KifuError(
                 f"index file {name!r} must be all lowercase "
                 "<date>-<sente surname>-<gote surname>"
                 "[-<stem>].ki2 in the index of its date's period, "
                 "matching its date and surname romaji", index_path)
         if not _valid_partial_date(date):
             raise KifuError(f"index date {date!r} is invalid", index_path)
         if int(date[:4]) > selection["max_year"]:
             raise KifuError(
                 f"index date {date!r} exceeds selection max_year "
                 f"{selection['max_year']}", index_path)
         if (not _canonical_string(entry["archive_member"])
                 or not _positive_int(entry["bytes"])
                 or not isinstance(entry["sha256"], str)
                 or not SHA256_RE.match(entry["sha256"])):
             raise KifuError(
                 f"index entry for {name!r} has invalid member, bytes, "
                 "or sha256", index_path)
         if name in listed:
             raise KifuError(f"duplicate index file {name!r}", index_path)
         if entry["sha256"] in seen_hashes:
             raise KifuError(
                 f"duplicate game content {name!r}; first seen as "
                 f"{seen_hashes[entry['sha256']]!r}", index_path)
         if entry["archive_member"] in seen_members:
             raise KifuError(
                 f"duplicate archive member "
                 f"{entry['archive_member']!r}", index_path)
         key = (date, entry["archive_member"])
         if previous_key is not None and key < previous_key:
             raise KifuError(
                 "index games must be sorted by date then archive member",
                 index_path)
         previous_key = key
         listed[name] = entry
         stems[name] = match.group(4)
         seen_hashes[entry["sha256"]] = name
         seen_members.add(entry["archive_member"])
         total_bytes += entry["bytes"]
         dates.append(date)

    # The archive member stem appears exactly where date and
    # surnames collide: never on a name that is already unique,
    # always (and matching the member) on every colliding name
    groups = {}
    for name, entry in listed.items():
        base = (entry["date"], entry["sente_surname_romaji"],
                entry["gote_surname_romaji"])
        groups.setdefault(base, []).append(name)
    for base, names in groups.items():
        for name in names:
            member_stem = Path(
                listed[name]["archive_member"]).stem.lower()
            if len(names) == 1 and stems[name] is not None:
                raise KifuError(
                    f"index file {name!r} carries a stem but its "
                    "date and surnames do not collide; the stem is "
                    "kept only on colliding names", directory)
            if len(names) > 1 and stems[name] != member_stem:
                raise KifuError(
                    f"index file {name!r} collides on date and "
                    f"surnames and must carry its archive member "
                    f"stem {member_stem!r}", directory)

    # Each period index and the files beside it are in exact
    # one-to-one correspondence; nothing else lives in the
    # collection, in particular no root index
    on_disk = {
        str(path.relative_to(directory))
        for path in directory.rglob("*") if path.is_file()
    }
    expected = set(listed) | {
        f"{period}/index.json" for period in period_dirs}
    for name in sorted(on_disk - expected):
        raise KifuError(
            f"collection file {name!r} is not in its period index",
            directory)
    for name in sorted(expected - on_disk):
        raise KifuError(f"index lists missing file {name!r}", directory)

    # Every record: exact bytes, UTF-8/LF text, header date as indexed,
    # move notation valid; known source anomalies go to the audit
    audit = _new_audit(collection["directory"])
    collection_moves = 0
    for name, entry in listed.items():
        path = directory / name
        data = path.read_bytes()
        if len(data) != entry["bytes"]:
            raise KifuError(
                f"byte count mismatch: index says {entry['bytes']}, "
                f"file has {len(data)}", path)
        if hashlib.sha256(data).hexdigest() != entry["sha256"]:
            raise KifuError("sha256 mismatch with index", path)
        text = _read_ki2_record(path, data)
        if parse_ki2_header_date(text, path) != entry["date"]:
            raise KifuError(
                f"header date does not match index date "
                f"{entry['date']!r}", path)
        # Header players, as written, must match the index sente/gote
        header_players = {}
        for field, value in parse_ki2_header(text)[0]:
            if field in KI2_PLAYER_ROLES:
                header_players[field] = value.strip()
        sente = header_players.get("先手") or header_players.get("下手")
        gote = header_players.get("後手") or header_players.get("上手")
        if sente != entry["sente"] or gote != entry["gote"]:
            raise KifuError(
                f"header players {sente!r}/{gote!r} do not match "
                f"index sente/gote {entry['sente']!r}/"
                f"{entry['gote']!r}", path)
        anomalies = []
        collection_moves += parse_ki2_moves(text, path, anomalies)
        _audit_record(audit, dict(entry, file=name), text, anomalies)

    # Selection totals in the manifest must match the index exactly
    if len(listed) != selection["games"] or total_bytes != selection["bytes"]:
        raise KifuError(
            f"selection says {selection['games']} game(s), "
            f"{selection['bytes']} byte(s); index holds {len(listed)} "
            f"game(s), {total_bytes} byte(s)", directory)
    if dates and (min(dates) != selection["date_min"]
                  or max(dates) != selection["date_max"]):
        raise KifuError(
            "selection date bounds do not match the index", directory)
    return len(listed), collection_moves, _finish_audit(audit)


def validate_root(root):
    """Validate manifest and every listed record; return summary counts."""
    root = Path(root)
    listed, collections = validate_manifest(root)
    total_moves = 0
    # One game registry across every file: no cross-file duplicates
    seen_games = {}
    for name in sorted(listed):
        path = root / "data" / name
        total_moves += parse_kifu(_read_utf8(path), path, seen_games)
    # KI2 collections contribute games and moves; each collection's
    # committed audit must match regeneration exactly, so a new source
    # anomaly cannot enter unreviewed
    collection_games = 0
    for collection in collections:
        games, moves, audit = validate_collection(root, collection)
        collection_games += games
        total_moves += moves
        audit_path = root / "audit" / f"{collection['directory']}-audit.json"
        if not audit_path.is_file():
            raise KifuError(
                "missing KI2 audit; regenerate with tools/audit_ki2.py",
                audit_path)
        if _read_utf8(audit_path) != render_ki2_audit(audit):
            raise KifuError(
                "KI2 audit is stale; regenerate with tools/audit_ki2.py "
                "and review the change", audit_path)
    return len(listed) + collection_games, total_moves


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
