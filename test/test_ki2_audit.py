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
    text = "\n".join(lines) + "\n"
    return (text + trailer).encode("utf-8")


class AuditFixtureTest(unittest.TestCase):
    def make_root(self, records):
        # Temporary root holding one collection with the given records;
        # each record is (relative file, index date, bytes)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        by_period = {}
        for relative, date, data in records:
            path = root / "data" / "ki2" / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            period, _, file_name = relative.partition("/")
            by_period.setdefault(period, []).append({
                "file": file_name,
                "date": date,
                "archive_member": f"archive/{relative}",
                "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            })
        for period, games in by_period.items():
            index = {"format": "kifu-test-ki2-index/3", "games": games}
            (root / "data" / "ki2" / period / "index.json").write_text(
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
            # No empty or duplicate fields, no handicap roles, no
            # diagram, and no comment lines in these fixtures
            "empty_field_values": 0,
            "duplicate_fields": 0,
            "handicap_roles_without_handicap_field": 0,
            "starting_position_diagrams": 0,
            "comment_line_occurrences": 0,
            "games_with_comment_lines": 0,
            "distinct_comment_lines": 0,
            "distinct_comment_prefixes": 0,
            "empty_comment_field_values": 0,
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
             ki2_record("1926/12/24", trailer="銀\n")),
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


    def test_header_anomalies_and_comment_vocabulary_listed(self):
        root = self.make_root([
            ("1900/1926-01-01-kou-otsu.ki2", "1926-01-01",
             ki2_record("1926/01/01", header=[
                 "*棋戦詳細：", "*「甲」vs「乙」",
                 "場所：", "場所：江戸", "持ち時間：",
                 "下手：甲", "上手：乙",
                 "+---------------------------+",
                 "| ・ ・ ・ ・ ・ ・ ・ ・ ・|一",
             ])),
            ("1900/1926-01-02-kou-otsu.ki2", "1926-01-02",
             ki2_record("1926/01/02",
                        moves="▲７六歩\n*好手\n△３四歩",
                        header=[
                            "*棋戦詳細：甲棋戦", "手合割：平手",
                            "下手：甲", "上手：乙",
                        ])),
        ])
        audit = audit_ki2.build_audit(root)
        # Every anomaly of the first record, in written order; the
        # second record names the handicap field, so it adds none
        self.assertEqual(audit["header_anomalies"], [
            {"file": "1900/1926-01-01-kou-otsu.ki2",
             "kind": "empty_field_value", "field": "場所"},
            {"file": "1900/1926-01-01-kou-otsu.ki2",
             "kind": "empty_field_value", "field": "持ち時間"},
            {"file": "1900/1926-01-01-kou-otsu.ki2",
             "kind": "duplicate_field", "field": "場所",
             "values": ["", "江戸"]},
            {"file": "1900/1926-01-01-kou-otsu.ki2",
             "kind": "handicap_roles_without_handicap_field",
             "roles": ["下手", "上手"]},
            {"file": "1900/1926-01-01-kou-otsu.ki2",
             "kind": "starting_position_diagram",
             "lines": ["+---------------------------+",
                       "| ・ ・ ・ ・ ・ ・ ・ ・ ・|一"]},
        ])
        # Comment vocabulary: one field-like prefix with an empty and
        # a filled value, one versus line, one free-text move comment
        self.assertEqual(audit["comment_lines"], {
            "occurrences": 4,
            "games": 2,
            "distinct": 4,
            "positions": {"header": 3, "move_section": 1},
            "shapes": {
                "field_like": {"games": 2, "occurrences": 2,
                               "distinct": 2},
                "free_text": {"games": 1, "occurrences": 1,
                              "distinct": 1},
                "versus": {"games": 1, "occurrences": 1, "distinct": 1},
            },
            "prefixes": [{
                "prefix": "棋戦詳細", "games": 2, "occurrences": 2,
                "distinct_values": 2, "empty_values": 1,
                "positions": {"header": 2},
            }],
        })
        self.assertEqual(audit["counts"]["empty_field_values"], 2)
        self.assertEqual(audit["counts"]["duplicate_fields"], 1)
        self.assertEqual(
            audit["counts"]["handicap_roles_without_handicap_field"], 1)
        self.assertEqual(audit["counts"]["starting_position_diagrams"], 1)
        self.assertEqual(audit["counts"]["comment_line_occurrences"], 4)
        self.assertEqual(audit["counts"]["distinct_comment_prefixes"], 1)
        # The empty 棋戦詳細 value is enumerated per record, like an
        # empty header field; the filled one is not
        self.assertEqual(audit["empty_comment_field_values"], [
            {"file": "1900/1926-01-01-kou-otsu.ki2",
             "prefix": "棋戦詳細"}])
        self.assertEqual(
            audit["counts"]["empty_comment_field_values"], 1)

    def test_comment_sentence_colon_is_free_text_not_field(self):
        # A colon reached mid-sentence (URL, sentence punctuation, or
        # whitespace before it) does not make a field-like comment;
        # a narrative prefix with none of those still counts, pinned
        # here because no mechanical rule separates it from a rare
        # genuine field name
        root = self.make_root([
            ("1900/1926-01-01-kou-otsu.ki2", "1926-01-01",
             ki2_record("1926/01/01",
                        moves="▲７六歩\n*変化：７五歩\n△３四歩",
                        header=[
                 "*参照 http://example.invalid/",
                 "*重い手。本局の敗因。変化：７六歩",
                 "*安永七年（1778）、上手：甲",
                 "*玉瑛集抄では下手：乙",
                 "*棋戦詳細：甲棋戦",
             ])),
        ])
        audit = audit_ki2.build_audit(root)
        self.assertEqual(audit["comment_lines"]["shapes"], {
            "field_like": {"games": 1, "occurrences": 3, "distinct": 3},
            "free_text": {"games": 1, "occurrences": 3, "distinct": 3},
        })
        # Prefix positions split header vocabulary from move-section
        # vocabulary: 変化 is written among the moves, the rest in
        # the header
        self.assertEqual(
            [(entry["prefix"], entry["positions"])
             for entry in audit["comment_lines"]["prefixes"]],
            [("変化", {"move_section": 1}),
             ("棋戦詳細", {"header": 1}),
             ("玉瑛集抄では下手", {"header": 1})])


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
