# AGENTS.md

- Shogi kifu database, Edo through Taisho (header year at most 1926).
  Public text in English only. Own material is CC0 1.0; imported
  collections record their licence status in the manifest and are
  never silently claimed as CC0.
- Imported records stay in KI2 format byte for byte under
  `data/<collection>/`, split by year and named by header date, with an
  `index.json`. CSA V2.2 records live as `data/*.csa`. Every record is
  covered by a provenance entry in `data/sources.json`. Data of
  unknown origin is never imported.
- Formal tests in `test/`, expectations from CSA notation and the format
  definition, never from validator output.
- Gate: `python3 tools/validate_kifu.py` and
  `python3 -m unittest discover -s test -v`. Standard library only.
- Undefined design points stay undefined in README until decided; do not
  invent rules, formats, or interfaces.
- Code comments: concise headlinese English per unit.
