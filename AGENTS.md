# AGENTS.md

- Shogi kifu database, Edo through Taisho (header year at most 1926).
  Public text in English only. Own material is CC0 1.0; imported
  collections record their licence status in the manifest and are
  never silently claimed as CC0.
- Imported records stay in KI2 notation as UTF-8 text with LF
  endings (converted from the archive Shift_JIS/CRLF; content
  unchanged) under
  `data/<collection>/<period>/` (half-century subdirectories before
  1900, decade subdirectories from 1900, no other subdirectories),
  with all-lowercase names
  `<YYYY-MM-DD>-<sente surname romaji>-<gote surname romaji>.ki2`,
  appending `-<archive member stem>` only where date and surnames
  collide, and one `index.json` per period directory listing
  exactly the records beside it (no collection-wide index).
  Surname romaji in
  `tools/player_surname_romaji.json` are estimates until verified. CSA V2.2 records live as `data/*.csa`. Every record is
  covered by a provenance entry in `data/sources.json`. Data of
  unknown origin is never imported.
- Formal tests in `test/`, expectations from CSA notation and the format
  definition, never from validator output.
- Gate: `python3 tools/validate_kifu.py`,
  `python3 tools/audit_ki2.py --check`, and
  `python3 -m unittest discover -s test -v`. Standard library only.
  The committed KI2 audit must match regeneration exactly; source
  anomalies are listed there, never edited out of the records.
  The audit also measures header field vocabulary,
  per-record header anomalies, comment line vocabulary, and
  player names as written and lists confusable name pairs as
  candidates only; normalisation is undefined, never invented.
- Undefined design points stay undefined in README until decided; do not
  invent rules, formats, or interfaces.
- Code comments: concise headlinese English per unit.
