# kifu-test

[WIP] Shogi kifu database covering game records from the Edo period
through the Taisho period (header date year at most 1926; no Showa
records). This repository's own material is dedicated to the public
domain under CC0 1.0 (see `LICENSE`); imported collections record their
own licence status in the provenance manifest, and no CC0 claim is made
for a collection whose terms are unverified.

## Data format

Two record forms coexist. Imported historical records stay in KI2 format
exactly as found, without conversion. New or converted records use the
CSA V2.2 format defined below.

### KI2 collections

An imported collection lives in `data/<directory>/`, one game per file,
split by year and named by date:

```
data/ki2/1607/1607-06-00-17883.ki2
data/ki2/1926/1926-12-24-41372.ki2
data/ki2/index.json
```

- Files are byte for byte as in the source archive: Shift_JIS text with
  CRLF line endings, KI2 notation, no conversion to KIF or CSA.
- The file name is `<YYYY>/<YYYY-MM-DD>-<archive member stem>.ki2`,
  where the date is the record's header date. A `00` month or day means
  that part is unknown in the source, so partial dates sort before
  dated records of the same month or year.
- `index.json` (format `kifu-test-ki2-index/1`) lists every game sorted
  by date then archive member name, with its file, date, archive member
  name, byte count, and sha256 digest. The directory holds only
  `index.json` and the listed records.
- The same record content appears at most once in a collection.
- The validator checks byte counts, digests, Shift_JIS decodability,
  and that each header date matches the index and the selection bound.
  It does not parse KI2 moves; move legality belongs to a shogi rules
  library.

The first collection, `2chkifu-pre-1927`, was measured before import to
decide between repository storage and release assets. The source
archive `2chkifu.zip` is 41,708,656 bytes holding 52,163 files
(85,201,563 bytes expanded, 52,159 KI2 records). Selecting header date
year at most 1926 gives 3,312 games totalling 5,349,766 bytes, plus a
728,621-byte index. That is small enough for ordinary repository
storage, so the selected records live in the repository and no release
asset is needed. The full archive is not imported: records after 1926
are outside the scope of this database.

### CSA records

CSA records live directly in `data/` as `*.csa` text files in the CSA
V2.2 format, one game per file, so existing shogi software can read
them directly:

```
V2.2
N+First player
N-Second player
$EVENT:Example
PI
+
+7776FU
-3334FU
%TORYO
```

- The first line is exactly `V2.2`.
- Optional player lines `N+<name>` and `N-<name>`, at most one of each,
  before the position. Names are recorded as given by the source, with no
  leading or trailing whitespace.
- Optional metadata lines `$<KEY>:<value>` before the position, where
  `KEY` is uppercase ASCII letters, digits, and underscores. Each key
  appears at most once, and the value is non-empty with no leading or
  trailing whitespace.
- The starting position is either `PI` (the standard initial position,
  optionally followed by piece removals for handicaps) or the nine board
  lines `P1` to `P9` followed by hand lines `P+` and `P-`. A `PI`
  removal names a square and the piece standing on it in the standard
  initial position, and no square is removed twice. Board squares
  are three characters each: a sign (`+` first player, `-` second player)
  then a two-letter piece code, or ` * ` for an empty square. Each hand
  line appears at most once; its groups are `00<piece>` for a piece in
  hand, or a lone `00AL` for all remaining pieces. Pieces in hand are
  unpromoted and are never `OU`, because captured pieces revert and a
  king is never captured.
- A line `+` or `-` gives the side to move first.
- Each move line is `<sign><from><to><piece>`, where `from` and `to` are
  two-digit squares (file then rank, each 1-9; `00` as `from` means a
  drop), and `piece` is the piece code after the move. A dropped piece
  comes from hand, so it is unpromoted and never `OU`. Signs must
  alternate, starting with the side to move. At most one optional time
  line `T<seconds>` may follow a move.
- Piece codes: `FU KY KE GI KI KA HI OU` and the promoted forms
  `TO NY NK NG UM RY`.
- The record ends with exactly one special-move line: `%TORYO`,
  `%CHUDAN`, `%SENNICHITE`, `%TIME_UP`, `%ILLEGAL_MOVE`,
  `%+ILLEGAL_ACTION`, `%-ILLEGAL_ACTION`, `%JISHOGI`, `%KACHI`,
  `%HIKIWAKE`, `%MATTA`, `%TSUMI`, `%FUZUMI`, or `%ERROR`.
- Comment lines start with `'`. Blank lines carry no data. Files are
  UTF-8 with LF line endings and a final newline. Lines contain no tab
  characters and no trailing whitespace, except the padding that is part
  of a board line's final empty square.
- The same game (starting position, side to move, and move sequence)
  appears at most once across all data files.

The validator checks notation and structure only. Whether a move is legal
in its position is not checked here; legality belongs to a shogi rules
library.

## Provenance

Every `data/*.csa` file must have exactly one entry in the `sources`
list of `data/sources.json`, and every entry must name an existing file.
Every imported collection must have exactly one entry in the manifest's
`collections` list. The `data/` directory holds only `sources.json`, the
listed `*.csa` files, and the declared collection directories. The
manifest is UTF-8 JSON with no duplicate keys, format
`kifu-test-sources/2` (the earlier `kifu-test-sources/1` shape, CSA
sources only, is still accepted). Data of unknown origin is not
accepted. Each CSA entry records:

| Field | Meaning |
| --- | --- |
| `file` | Plain `*.csa` file name under `data/`; the stem is non-empty, does not start with a dot, and contains no whitespace |
| `title` | Title of the source work |
| `author` | Author of the source work |
| `source` | `original`, or the `https://` URL the data came from, with a host, a valid port if present, and no embedded credentials |
| `license` | Must be `CC0-1.0` |
| `retrieved` | Retrieval date `YYYY-MM-DD`, a real calendar date; required for external sources and absent for `original` |
| `notes` | Optional free-form notes |

String fields are in canonical form: non-empty, with no leading or
trailing whitespace.

CC0 only waives rights the dedicator actually holds, so a CSA source is
admitted only when its own terms already place it under CC0 or the
public domain; the manifest entry is the record of that check. Historical
records whose source work is in the public domain still need a manifest
entry naming that work and where the transcription came from.

Each collection entry records its `id`, `format` (`KI2`), `directory`,
`title`, `author`, source URL, retrieval date, and `license_status`
(`CC0-1.0`, `public-domain`, or `unverified`). It also records the
source archive's name, byte count, sha256 digest, file count, and
expanded byte count, plus the selection rule, maximum year, game count,
total bytes, and date bounds. The validator checks the selection totals
against the collection index exactly. A collection with
`license_status` `unverified` makes no licence claim; resolving its
terms is an open point below.

## Validation

Standard-library Python 3 only, no dependencies:

```
python3 tools/validate_kifu.py
python3 -m unittest discover -s test -v
```

`tools/extract_2chkifu.py` analyses the source archive and extracts a
selection. Both subcommands require a checkpoint file, stream per-game
metadata to disk, and stop with a saved checkpoint if a memory limit is
exceeded, so long runs resume instead of restarting:

```
python3 tools/extract_2chkifu.py analyse --zip 2chkifu.zip \
  --checkpoint analyse.json --metadata metadata.jsonl
python3 tools/extract_2chkifu.py extract --zip 2chkifu.zip \
  --checkpoint extract.json --metadata metadata.jsonl \
  --out-dir data/ki2 --max-year 1926
```

## Undefined

These points are deliberately not decided yet; do not invent rules for them:

- The licence terms of the `2chkifu-pre-1927` collection: no terms were
  found in the archive's readme files, so its status is `unverified`
  until the original terms are located. Whether it stays, moves to
  release assets, or is replaced by a verified source depends on that.
- Which further external sources to import.
- Conversion to or from KIF, KI2, JKF, and other kifu formats, including
  how variations, comments, and per-move times survive conversion. KI2
  records are stored unconverted until this is decided.
- Calendar conversion for historical header dates: the header date is
  taken as given, even where a comment in the record suggests another
  date. Partial dates keep `00` for unknown month or day.
- Metadata vocabulary beyond the `$<KEY>:<value>` shape: which keys exist,
  date and event naming, and player name normalisation.
- Handicap starting positions beyond the `PI` removal syntax, and
  non-standard starting positions in general.
- Whether duplicate detection should ignore player names and metadata
  (currently it does), and how near-duplicate records of the same game
  from different sources are reconciled.
- Transcription conventions for historical sources: original notation,
  uncertain moves, and editorial corrections.
