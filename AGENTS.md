# AGENTS.md

- Shogi kifu database, Edo through Taisho (header year at most 1926).
  Public text in English only. Own material is CC0 1.0; imported
  collections record their licence status in the manifest and are
  never silently claimed as CC0.
- Imported records stay in KI2 format byte for byte, flat under
  `data/<collection>/` with no per-year subdirectories, named
  `<YYYY-MM-DD>-<sente surname romaji>-<gote surname romaji>-<stem>.ki2`
  with an `index.json`. Surname romaji in
  `tools/player_surname_romaji.json` are estimates until verified.
  Splitting, if ever needed, is by coarse range or era name. CSA V2.2 records live as `data/*.csa`. Every record is
  covered by a provenance entry in `data/sources.json`. Data of
  unknown origin is never imported.
- Formal tests in `test/`, expectations from CSA notation and the format
  definition, never from validator output.
- Gate: `python3 tools/validate_kifu.py`,
  `python3 tools/audit_ki2.py --check`, and
  `python3 -m unittest discover -s test -v`. Standard library only.
  The committed KI2 audit must match regeneration exactly; source
  anomalies are listed there, never edited out of byte-for-byte
  records. The audit also measures header field vocabulary and
  player names as written and lists confusable name pairs as
  candidates only; normalisation is undefined, never invented.
- Undefined design points stay undefined in README until decided; do not
  invent rules, formats, or interfaces.
- Code comments: concise headlinese English per unit.
