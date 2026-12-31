# kifu-test

[WIP] Shogi kifu database, dedicated to the public domain under CC0 1.0
(see `LICENSE`), covering game records from the Edo period onward. No kifu
data has been imported yet; this repository first establishes the data
format, the provenance rules, and a validator with formal tests.

## Data format

Game records live in `data/` as `*.csa` text files in the CSA V2.2 format,
one game per file, so existing shogi software can read them directly:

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
  before the position. Names are recorded as given by the source.
- Optional metadata lines `$<KEY>:<value>` before the position, where
  `KEY` is uppercase ASCII letters, digits, and underscores.
- The starting position is either `PI` (the standard initial position,
  optionally followed by piece removals for handicaps) or the nine board
  lines `P1` to `P9` followed by hand lines `P+` and `P-`. Board squares
  are three characters each: a sign (`+` first player, `-` second player)
  then a two-letter piece code, or ` * ` for an empty square.
- A line `+` or `-` gives the side to move first.
- Each move line is `<sign><from><to><piece>`, where `from` and `to` are
  two-digit squares (file then rank, each 1-9; `00` as `from` means a
  drop), and `piece` is the piece code after the move. Signs must
  alternate, starting with the side to move. An optional time line
  `T<seconds>` may follow a move.
- Piece codes: `FU KY KE GI KI KA HI OU` and the promoted forms
  `TO NY NK NG UM RY`.
- The record ends with exactly one special-move line: `%TORYO`,
  `%CHUDAN`, `%SENNICHITE`, `%TIME_UP`, `%ILLEGAL_MOVE`,
  `%+ILLEGAL_ACTION`, `%-ILLEGAL_ACTION`, `%JISHOGI`, `%KACHI`,
  `%HIKIWAKE`, `%MATTA`, `%TSUMI`, `%FUZUMI`, or `%ERROR`.
- Comment lines start with `'`. Blank lines carry no data. Files are
  UTF-8 with LF line endings and a final newline.
- The same game (starting position, side to move, and move sequence)
  appears at most once across all data files.

The validator checks notation and structure only. Whether a move is legal
in its position is not checked here; legality belongs to a shogi rules
library.

## Provenance

Every `data/*.csa` file must have exactly one entry in `data/sources.json`,
and every entry must name an existing file. Data of unknown origin is not
accepted. Each entry records:

| Field | Meaning |
| --- | --- |
| `file` | Plain `*.csa` file name under `data/` |
| `title` | Title of the source work |
| `author` | Author of the source work |
| `source` | `original`, or the `https://` URL the data came from |
| `license` | Must be `CC0-1.0` |
| `retrieved` | Retrieval date `YYYY-MM-DD`; required for external sources |
| `notes` | Optional free-form notes |

CC0 only waives rights the dedicator actually holds, so an external source
is admitted only when its own terms already place it under CC0 or the
public domain; the manifest entry is the record of that check. Historical
records whose source work is in the public domain still need a manifest
entry naming that work and where the transcription came from.

## Validation

Standard-library Python 3 only, no dependencies:

```
python3 tools/validate_kifu.py
python3 -m unittest discover -s test -v
```

## Undefined

These points are deliberately not decided yet; do not invent rules for them:

- Which external sources to import, and how files are split or named
  beyond the `data/*.csa` rule.
- Conversion to or from KIF, KI2, JKF, and other kifu formats, including
  how variations, comments, and per-move times survive conversion.
- Metadata vocabulary beyond the `$<KEY>:<value>` shape: which keys exist,
  date and event naming, and player name normalisation.
- Handicap starting positions beyond the `PI` removal syntax, and
  non-standard starting positions in general.
- Whether duplicate detection should ignore player names and metadata
  (currently it does), and how near-duplicate records of the same game
  from different sources are reconciled.
- Transcription conventions for historical sources: original notation,
  uncertain moves, and editorial corrections.
