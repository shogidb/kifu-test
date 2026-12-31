"""Formal tests for KI2 move-line validation.

Expectations come from Japanese shogi notation as used in KI2 records:
a move is a side mark, a destination (full-width file digit plus kanji
rank, or the same-square mark), a piece name, and optional suffixes in
the order disambiguation, movement, promotion; a drop takes the drop
suffix alone. Move legality is not checked here.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import validate_kifu as vk  # noqa: E402


def record(moves, ending="まで2手で先手の勝ち"):
    # Minimal KI2 record around the move lines under test
    lines = ["開始日時：1926/12/24", "先手：甲", "後手：乙", ""]
    lines.extend(moves)
    if ending is not None:
        lines.append(ending)
    return "\r\n".join(lines) + "\r\n"


class ValidMoveTest(unittest.TestCase):
    def test_square_and_same_square_moves(self):
        text = record(["▲７六歩 △３四歩", "▲２二角成 △同　玉"],
                      "まで4手で後手の勝ち")
        self.assertEqual(vk.parse_ki2_moves(text), 4)

    def test_concatenated_moves_without_spaces(self):
        text = record(["▲７六歩△３四歩"])
        self.assertEqual(vk.parse_ki2_moves(text), 2)

    def test_drop_and_promoted_piece_names(self):
        text = record(["▲５五角打 △４四成銀", "▲３三馬 △２二龍"],
                      "まで4手で先手の勝ち")
        self.assertEqual(vk.parse_ki2_moves(text), 4)

    def test_suffix_order_disambiguation_movement_promotion(self):
        text = record(["▲５八金右上 △５二金左", "▲４三銀引不成 △３二桂左成"],
                      "まで4手で先手の勝ち")
        self.assertEqual(vk.parse_ki2_moves(text), 4)

    def test_handicap_record_may_start_with_second_mark(self):
        text = record(["△７六歩 ▲３四歩"], "まで2手で下手の勝ち")
        self.assertEqual(vk.parse_ki2_moves(text), 2)

    def test_comment_lines_inside_move_section(self):
        text = record(["▲７六歩", "*よい手。", "△３四歩"])
        self.assertEqual(vk.parse_ki2_moves(text), 2)

    def test_draw_and_interruption_endings(self):
        for ending in ("まで2手で持将棋", "まで2手で中断"):
            with self.subTest(ending=ending):
                self.assertEqual(
                    vk.parse_ki2_moves(record(["▲７六歩 △３四歩"], ending)), 2)


class InvalidMoveTest(unittest.TestCase):
    def assert_invalid(self, moves, ending="まで2手で先手の勝ち"):
        with self.assertRaises(vk.KifuError):
            vk.parse_ki2_moves(record(moves, ending))

    def test_bad_destination(self):
        self.assert_invalid(["▲０六歩 △３四歩"])
        self.assert_invalid(["▲７十歩 △３四歩"])
        self.assert_invalid(["▲76歩 △３四歩"])

    def test_unknown_piece(self):
        self.assert_invalid(["▲７六猫 △３四歩"])

    def test_first_move_cannot_be_same_square(self):
        self.assert_invalid(["▲同　歩 △３四歩"])

    def test_signs_must_alternate(self):
        self.assert_invalid(["▲７六歩 ▲３四歩"])

    def test_promotion_suffix_only_for_promotable_pieces(self):
        self.assert_invalid(["▲５八金成 △３四歩"])
        self.assert_invalid(["▲５八玉不成 △３四歩"])
        self.assert_invalid(["▲５八と成 △３四歩"])

    def test_drop_suffix_only_for_hand_pieces(self):
        self.assert_invalid(["▲５五玉打 △３四歩"])
        self.assert_invalid(["▲５五馬打 △３四歩"])
        self.assert_invalid(["▲５五成銀打 △３四歩"])

    def test_drop_takes_no_other_suffix(self):
        self.assert_invalid(["▲５五銀打成 △３四歩"])
        self.assert_invalid(["▲５五銀右打 △３四歩"])

    def test_suffixes_not_repeated_or_reordered(self):
        self.assert_invalid(["▲５八金右左 △３四歩"])
        self.assert_invalid(["▲５八金上右 △３四歩"])
        self.assert_invalid(["▲４三銀成引 △３四歩"])

    def test_missing_or_malformed_ending(self):
        self.assert_invalid(["▲７六歩 △３四歩"], ending=None)
        self.assert_invalid(["▲７六歩 △３四歩"], ending="先手の勝ち")
        self.assert_invalid(["▲７六歩 △３四歩"], ending="まで2手で甲の勝ち")

    def test_ending_count_must_match_move_count(self):
        self.assert_invalid(["▲７六歩 △３四歩"], ending="まで3手で先手の勝ち")

    def test_content_after_ending_rejected(self):
        text = record(["▲７六歩 △３四歩"]) + "銀\r\n"
        with self.assertRaises(vk.KifuError):
            vk.parse_ki2_moves(text)

    def test_no_moves_rejected(self):
        with self.assertRaises(vk.KifuError):
            vk.parse_ki2_moves(record([], "まで0手で中断"))


class AnomalyCollectionTest(unittest.TestCase):
    # Imported collections record known anomalies instead of hiding them;
    # strict parsing above still rejects the same records
    def test_ending_count_mismatch_collected(self):
        anomalies = []
        text = record(["▲７六歩 △３四歩"], "まで3手で先手の勝ち")
        self.assertEqual(vk.parse_ki2_moves(text, anomalies=anomalies), 2)
        self.assertEqual(anomalies, [{
            "kind": "ending_move_count_mismatch",
            "moves": 2,
            "ending_moves": 3,
        }])

    def test_trailing_content_collected(self):
        anomalies = []
        text = record(["▲７六歩 △３四歩"]) + "銀\r\n"
        self.assertEqual(vk.parse_ki2_moves(text, anomalies=anomalies), 2)
        self.assertEqual(len(anomalies), 1)
        self.assertEqual(anomalies[0]["kind"], "trailing_content_after_ending")
        self.assertEqual(anomalies[0]["text"], "銀")


if __name__ == "__main__":
    unittest.main()
