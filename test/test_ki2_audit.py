"""Formal tests for the KI2 audit list.

The audit enumerates, from the collection index and the records
themselves, partial header dates, raw header dates that are not real
calendar dates, and move-section anomalies. Expectations below are
hand-written for the fixture records, not copied from tool output.
"""

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import audit_ki2  # noqa: E402

REPO = Path(__file__).resolve().parent.parent


def ki2_record(date, moves="▲７六歩 △３四歩", ending="まで2手で先手の勝ち",
               trailer=""):
    # One KI2 record with the given raw header date
    text = f"開始日時：{date}\r\n先手：甲\r\n後手：乙\r\n\r\n{moves}\r\n{ending}\r\n"
    return (text + trailer).encode("cp932")


class AuditFixtureTest(unittest.TestCase):
    def make_root(self, records):
        # Temporary root holding one collection with the given records;
        # each record is (relative file, index date, bytes)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        games = []
        for relative, date, data in records:
            path = root / "data" / "ki2" / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            games.append({
                "file": relative,
                "date": date,
                "archive_member": f"archive/{relative}",
                "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            })
        index = {"format": "kifu-test-ki2-index/1", "games": games}
        (root / "data" / "ki2" / "index.json").write_text(
            json.dumps(index), encoding="utf-8")
        return root

    def test_partial_and_invalid_dates_listed(self):
        root = self.make_root([
            ("1607/1607-00-00-1.ki2", "1607-00-00",
             ki2_record("1607/00/00")),
            ("1607/1607-06-00-2.ki2", "1607-06-00",
             ki2_record("1607/06/00")),
            ("1799/1799-02-00-3.ki2", "1799-02-00",
             ki2_record("1799/02/29")),
            ("1926/1926-12-24-4.ki2", "1926-12-24",
             ki2_record("1926/12/24")),
        ])
        audit = audit_ki2.build_audit(root)
        self.assertEqual(audit["games"], 4)
        self.assertEqual(audit["counts"], {
            "full_date": 1,
            "unknown_month": 1,
            "unknown_day": 2,
            "raw_invalid_calendar_date": 1,
            "pre_1873_header_date": 3,
            "ending_move_count_mismatch": 0,
            "trailing_content_after_ending": 0,
        })
        self.assertEqual(audit["unknown_month"], [
            {"file": "1607/1607-00-00-1.ki2", "date": "1607-00-00"}])
        self.assertEqual(audit["unknown_day"], [
            {"file": "1607/1607-06-00-2.ki2", "date": "1607-06-00"},
            {"file": "1799/1799-02-00-3.ki2", "date": "1799-02-00"}])
        self.assertEqual(audit["raw_invalid_calendar_date"], [{
            "file": "1799/1799-02-00-3.ki2",
            "header_date": "1799-02-29",
            "index_date": "1799-02-00",
        }])

    def test_move_section_anomalies_listed(self):
        root = self.make_root([
            ("1926/1926-12-24-1.ki2", "1926-12-24",
             ki2_record("1926/12/24", ending="まで3手で先手の勝ち")),
            ("1926/1926-12-24-2.ki2", "1926-12-24",
             ki2_record("1926/12/24", trailer="銀\r\n")),
        ])
        audit = audit_ki2.build_audit(root)
        self.assertEqual(audit["ending_move_count_mismatch"], [{
            "file": "1926/1926-12-24-1.ki2",
            "moves": 2,
            "ending_moves": 3,
        }])
        trailing = audit["trailing_content_after_ending"]
        self.assertEqual(len(trailing), 1)
        self.assertEqual(trailing[0]["file"], "1926/1926-12-24-2.ki2")
        self.assertEqual(trailing[0]["text"], "銀")


class CommittedAuditTest(unittest.TestCase):
    # The committed audit must match a fresh regeneration exactly, so a
    # new anomaly cannot enter the collection unreviewed
    def test_committed_audit_is_current(self):
        committed = (REPO / "audit" / "ki2-audit.json").read_text(
            encoding="utf-8")
        regenerated = audit_ki2.render_audit(audit_ki2.build_audit(REPO))
        self.assertEqual(committed, regenerated)


if __name__ == "__main__":
    unittest.main()
