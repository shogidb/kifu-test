#!/usr/bin/env python3
"""Regenerate or check the KI2 collection audit list.

The audit enumerates partial header dates, raw header dates that are
not real calendar dates, move-section anomalies, and per-record
header anomalies, and measures the header field vocabulary, comment
line vocabulary, and player names exactly as written,
generated from the collection index and the records themselves. The
validator requires the committed audit to match regeneration exactly.

Standard library only. Records are streamed one at a time; the audit
lists hold only the anomalous entries and the distinct written
header forms, so memory stays bounded by anomaly and vocabulary
size, not the collection size.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import validate_kifu as vk  # noqa: E402

# Re-exported for tests and other tools
build_audit = vk.build_ki2_audit
render_audit = vk.render_ki2_audit


def main(argv=None):
    # Arguments: collection directory name, output path, check mode
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path,
                        default=Path(__file__).resolve().parent.parent)
    parser.add_argument("--directory", default="ki2")
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--check", action="store_true",
                        help="fail if the committed audit is stale")
    args = parser.parse_args(argv)
    out = args.out or args.root / "audit" / f"{args.directory}-audit.json"
    try:
        rendered = render_audit(build_audit(args.root, args.directory))
    except (vk.KifuError, OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    if args.check:
        if not out.is_file() or out.read_text(encoding="utf-8") != rendered:
            print(f"error: {out} is stale; regenerate and review",
                  file=sys.stderr)
            return 1
        print(f"ok: {out} is current")
        return 0
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(rendered, encoding="utf-8")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
