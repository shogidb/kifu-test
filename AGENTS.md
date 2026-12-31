# AGENTS.md

- Shogi kifu database under CC0 1.0. Public text in English only.
- Game records use the CSA V2.2 format defined in `README.md`, one game
  per `data/*.csa` file; every data file needs a provenance entry in
  `data/sources.json`. Data of unknown origin is never imported.
- Formal tests in `test/`, expectations from CSA notation and the format
  definition, never from validator output.
- Gate: `python3 tools/validate_kifu.py` and
  `python3 -m unittest discover -s test -v`. Standard library only.
- Undefined design points stay undefined in README until decided; do not
  invent rules, formats, or interfaces.
- Code comments: concise headlinese English per unit.
