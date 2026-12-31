"""Formal tests for the KI2 audit list.

The audit enumerates, from the collection index and the records
themselves, partial header dates, raw header dates that are not real
calendar dates, move-section anomalies, the header field vocabulary
as written, and confusable player-name candidate pairs. Expectations
below are hand-written for the fixture records, not copied from tool
output.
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
               trailer="", header=None):
    # One KI2 record with the given raw header date and header lines
    if header is None:
        header = ["先手：甲", "後手：乙"]
    lines = [f"開始日時：{date}", *header, "", moves, ending]
    text = "\r\n".join(lines) + "\r\n"
    return (text + trailer).encode("cp932")


class AuditFixtureTest(unittest.TestCase):
    def make_root(self, records):
        # Temporary root holding one collection with the given records;
        # each record is (relative file, index date, bytes)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        by_century = {}
        for relative, date, data in records:
            path = root / "data" / "ki2" / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            century, _, file_name = relative.partition("/")
            by_century.setdefault(century, []).append({
                "file": file_name,
                "date": date,
                "archive_member": f"archive/{relative}",
                "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            })
        for century, games in by_century.items():
            index = {"format": "kifu-test-ki2-index/3", "games": games}
            (root / "data" / "ki2" / century / "index.json").write_text(
                json.dumps(index), encoding="utf-8")
        return root

    def test_partial_and_invalid_dates_listed(self):
        root = self.make_root([
            ("1600/1607-00-00-kou-otsu.ki2", "1607-00-00",
             ki2_record("1607/00/00")),
            ("1600/1607-06-00-kou-otsu.ki2", "1607-06-00",
             ki2_record("1607/06/00")),
            ("1700/1799-02-00-kou-otsu.ki2", "1799-02-00",
             ki2_record("1799/02/29")),
            ("1900/1926-12-24-kou-otsu-4.ki2", "1926-12-24",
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
            # 開始日時, 先手, 後手 in every fixture record
            "distinct_header_fields": 3,
            "header_non_field_line_occurrences": 0,
            # 甲 and 乙, one edit apart, so one candidate pair
            "distinct_player_names": 2,
            "player_name_candidate_pairs": 1,
        })
        self.assertEqual(audit["unknown_month"], [
            {"file": "1600/1607-00-00-kou-otsu.ki2", "date": "1607-00-00"}])
        self.assertEqual(audit["unknown_day"], [
            {"file": "1600/1607-06-00-kou-otsu.ki2", "date": "1607-06-00"},
            {"file": "1700/1799-02-00-kou-otsu.ki2", "date": "1799-02-00"}])
        self.assertEqual(audit["raw_invalid_calendar_date"], [{
            "file": "1700/1799-02-00-kou-otsu.ki2",
            "header_date": "1799-02-29",
            "index_date": "1799-02-00",
        }])

    def test_move_section_anomalies_listed(self):
        root = self.make_root([
            ("1900/1926-12-24-kou-otsu-1.ki2", "1926-12-24",
             ki2_record("1926/12/24", ending="まで3手で先手の勝ち")),
            ("1900/1926-12-24-kou-otsu-2.ki2", "1926-12-24",
             ki2_record("1926/12/24", trailer="銀\r\n")),
        ])
        audit = audit_ki2.build_audit(root)
        self.assertEqual(audit["ending_move_count_mismatch"], [{
            "file": "1900/1926-12-24-kou-otsu-1.ki2",
            "moves": 2,
            "ending_moves": 3,
        }])
        trailing = audit["trailing_content_after_ending"]
        self.assertEqual(len(trailing), 1)
        self.assertEqual(trailing[0]["file"], "1900/1926-12-24-kou-otsu-2.ki2")
        self.assertEqual(trailing[0]["text"], "銀")


    def test_header_vocabulary_measured_as_written(self):
        root = self.make_root([
            ("1900/1926-01-01-kou-otsu.ki2", "1926-01-01",
             ki2_record("1926/01/01", header=[
                 "棋戦：甲棋戦", "場所：", "場所：江戸",
                 "先手：初代大橋宗桂", "後手：大橋宗桂", "+---+",
             ])),
            ("1900/1926-01-02-kou-otsu.ki2", "1926-01-02",
             ki2_record("1926/01/02", header=[
                 "棋戦：甲棋戦", "*注釈：数えない",
                 "下手：根岸　勇", "上手：根岸勇",
             ])),
        ])
        audit = audit_ki2.build_audit(root)
        fields = {entry["field"]: entry
                  for entry in audit["header_fields"]}
        # Duplicate field in one record, one empty value, two values
        self.assertEqual(fields["場所"], {
            "field": "場所", "games": 1, "occurrences": 2,
            "distinct_values": 2, "empty_values": 1,
            "duplicate_in_record": 1,
        })
        # Same value in both records counts once as a distinct value
        self.assertEqual(fields["棋戦"]["games"], 2)
        self.assertEqual(fields["棋戦"]["distinct_values"], 1)
        # Comment lines are not header fields; the diagram line is
        # listed verbatim as a non-field line
        self.assertNotIn("注釈", fields)
        self.assertEqual(audit["header_non_field_lines"], [
            {"line": "+---+", "occurrences": 1}])
        self.assertEqual(audit["counts"]["distinct_header_fields"], 7)

    def test_player_name_candidates_listed_not_normalised(self):
        root = self.make_root([
            ("1900/1926-01-01-kou-otsu.ki2", "1926-01-01",
             ki2_record("1926/01/01", header=[
                 "先手：初代大橋宗桂", "後手：大橋宗桂"])),
            ("1900/1926-01-02-kou-otsu.ki2", "1926-01-02",
             ki2_record("1926/01/02", header=[
                 "下手：根岸　勇", "上手：根岸勇"])),
            ("1900/1926-01-03-kou-otsu.ki2", "1926-01-03",
             ki2_record("1926/01/03", header=[
                 "先手：甲・乙", "後手：甲"])),
        ])
        audit = audit_ki2.build_audit(root)
        self.assertEqual(audit["player_names"]["distinct"], 6)
        self.assertEqual(audit["player_names"]["slots"], 6)
        self.assertEqual(audit["player_names"]["roles"], {
            "下手": 1, "上手": 1, "先手": 2, "後手": 2})
        self.assertEqual(audit["player_names"]["joint_names"], [
            {"name": "甲・乙", "games": 1}])
        self.assertEqual(audit["player_names"]["whitespace_names"], [
            {"name": "根岸　勇", "games": 1}])
        pairs = {
            tuple(entry["name"] for entry in candidate["names"]):
                candidate["reasons"]
            for candidate in audit["player_name_candidates"]
        }
        # Generation prefix and containment, never an identity claim
        self.assertEqual(pairs[("初代大橋宗桂", "大橋宗桂")], [
            "generation_prefix_only_difference", "containment"])
        self.assertEqual(pairs[("根岸　勇", "根岸勇")], [
            "whitespace_only_difference", "edit_distance_one"])
        self.assertEqual(pairs[("甲", "甲・乙")], ["containment"])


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
