"""Formal tests for the CSA kifu validator and provenance manifest.

Expectations come from the CSA V2.2 notation rules and README.md, never
from validator output. Fixtures are built here, not read from data/.
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import validate_kifu as vk  # noqa: E402

# Minimal valid record: standard start, two moves, resignation
VALID = """V2.2
N+First
N-Second
$EVENT:Example
PI
+
+7776FU
-3334FU
%TORYO
"""

# Explicit board position with hands; empty squares are ' * '
E = " * "
BOARD = "\n".join([
    "V2.2",
    "P1-KY-KE-GI-KI-OU-KI-GI-KE-KY",
    "P2" + E + "-HI" + E * 5 + "-KA" + E,
    "P3-FU-FU-FU-FU-FU-FU-FU-FU-FU",
    "P4" + E * 9,
    "P5" + E * 9,
    "P6" + E * 9,
    "P7+FU+FU+FU+FU+FU+FU+FU+FU+FU",
    "P8" + E + "+KA" + E * 5 + "+HI" + E,
    "P9+KY+KE+GI+KI+OU+KI+GI+KE+KY",
    "P+",
    "P-",
    "+",
    "+7776FU",
    "%CHUDAN",
    "",
])


def entry(**overrides):
    # One valid manifest entry, mutated per test
    base = {
        "file": "game.csa",
        "title": "Example source",
        "author": "Example author",
        "source": "original",
        "license": "CC0-1.0",
    }
    base.update(overrides)
    return base


class ParseKifuTest(unittest.TestCase):
    def test_valid_record_counts_moves(self):
        self.assertEqual(vk.parse_kifu(VALID), 2)

    def test_explicit_board_position(self):
        self.assertEqual(vk.parse_kifu(BOARD), 1)

    def test_handicap_removals_and_second_to_move(self):
        text = "V2.2\nPI82HI22KA\n-\n-3334FU\n%TORYO\n"
        self.assertEqual(vk.parse_kifu(text), 1)

    def test_drop_and_promotion_and_time(self):
        text = "V2.2\nPI\n+\n+7776FU\nT12\n-3334FU\n+8822UM\n-3122GI\n+0055FU\n%TSUMI\n"
        self.assertEqual(vk.parse_kifu(text), 5)

    def test_comments_and_blank_lines(self):
        text = "V2.2\n'note\n\nPI\n+\n+7776FU\n%TORYO\n"
        self.assertEqual(vk.parse_kifu(text), 1)

    def test_missing_final_newline_rejected(self):
        with self.assertRaises(vk.KifuError):
            vk.parse_kifu(VALID.rstrip("\n"))

    def test_crlf_rejected(self):
        with self.assertRaises(vk.KifuError):
            vk.parse_kifu(VALID.replace("\n", "\r\n"))

    def test_wrong_header_rejected(self):
        with self.assertRaises(vk.KifuError):
            vk.parse_kifu(VALID.replace("V2.2", "V2", 1))

    def test_duplicate_player_rejected(self):
        with self.assertRaises(vk.KifuError):
            vk.parse_kifu(VALID.replace("N-Second", "N+Other"))

    def test_empty_player_rejected(self):
        with self.assertRaises(vk.KifuError):
            vk.parse_kifu(VALID.replace("N+First", "N+"))

    def test_bad_metadata_key_rejected(self):
        with self.assertRaises(vk.KifuError):
            vk.parse_kifu(VALID.replace("$EVENT:Example", "$event:Example"))

    def test_missing_position_rejected(self):
        with self.assertRaises(vk.KifuError):
            vk.parse_kifu("V2.2\n+\n+7776FU\n%TORYO\n")

    def test_board_rank_out_of_order_rejected(self):
        with self.assertRaises(vk.KifuError):
            vk.parse_kifu(BOARD.replace("P2", "P3", 1))

    def test_board_square_bad_piece_rejected(self):
        with self.assertRaises(vk.KifuError):
            vk.parse_kifu(BOARD.replace("-KY", "-XX", 1))

    def test_hand_line_bad_piece_rejected(self):
        with self.assertRaises(vk.KifuError):
            vk.parse_kifu(BOARD.replace("P+\n", "P+00XX\n"))

    def test_missing_side_rejected(self):
        with self.assertRaises(vk.KifuError):
            vk.parse_kifu(VALID.replace("PI\n+\n", "PI\n"))

    def test_non_alternating_moves_rejected(self):
        with self.assertRaises(vk.KifuError):
            vk.parse_kifu(VALID.replace("-3334FU", "+2726FU"))

    def test_bad_square_rejected(self):
        with self.assertRaises(vk.KifuError):
            vk.parse_kifu(VALID.replace("+7776FU", "+7706FU"))

    def test_same_square_move_rejected(self):
        with self.assertRaises(vk.KifuError):
            vk.parse_kifu(VALID.replace("+7776FU", "+7777FU"))

    def test_bad_move_piece_rejected(self):
        with self.assertRaises(vk.KifuError):
            vk.parse_kifu(VALID.replace("+7776FU", "+7776XX"))

    def test_missing_special_end_rejected(self):
        with self.assertRaises(vk.KifuError):
            vk.parse_kifu(VALID.replace("%TORYO\n", ""))

    def test_unknown_special_rejected(self):
        with self.assertRaises(vk.KifuError):
            vk.parse_kifu(VALID.replace("%TORYO", "%WIN"))

    def test_content_after_end_rejected(self):
        with self.assertRaises(vk.KifuError):
            vk.parse_kifu(VALID + "+2726FU\n")

    def test_player_name_surrounding_whitespace_rejected(self):
        with self.assertRaises(vk.KifuError):
            vk.parse_kifu(VALID.replace("N+First", "N+ First"))

    def test_duplicate_metadata_key_rejected(self):
        with self.assertRaises(vk.KifuError):
            vk.parse_kifu(VALID.replace(
                "$EVENT:Example", "$EVENT:Example\n$EVENT:Other"))

    def test_empty_metadata_value_rejected(self):
        with self.assertRaises(vk.KifuError):
            vk.parse_kifu(VALID.replace("$EVENT:Example", "$EVENT:"))

    def test_metadata_value_surrounding_whitespace_rejected(self):
        with self.assertRaises(vk.KifuError):
            vk.parse_kifu(VALID.replace("$EVENT:Example", "$EVENT: Example"))

    def test_pi_removal_piece_mismatch_rejected(self):
        # 82 holds the second player's rook, not a bishop
        with self.assertRaises(vk.KifuError):
            vk.parse_kifu("V2.2\nPI82KA\n-\n-3334FU\n%TORYO\n")

    def test_pi_removal_empty_square_rejected(self):
        with self.assertRaises(vk.KifuError):
            vk.parse_kifu("V2.2\nPI55FU\n+\n+7776FU\n%TORYO\n")

    def test_pi_removal_repeated_square_rejected(self):
        with self.assertRaises(vk.KifuError):
            vk.parse_kifu("V2.2\nPI82HI82HI\n-\n-3334FU\n%TORYO\n")

    def test_board_empty_square_must_be_star(self):
        with self.assertRaises(vk.KifuError):
            vk.parse_kifu(BOARD.replace(E, "   ", 1))

    def test_duplicate_hand_line_rejected(self):
        with self.assertRaises(vk.KifuError):
            vk.parse_kifu(BOARD.replace("P+\n", "P+\nP+\n"))

    def test_hand_promoted_piece_rejected(self):
        with self.assertRaises(vk.KifuError):
            vk.parse_kifu(BOARD.replace("P+\n", "P+00TO\n"))

    def test_hand_king_rejected(self):
        with self.assertRaises(vk.KifuError):
            vk.parse_kifu(BOARD.replace("P+\n", "P+00OU\n"))

    def test_hand_board_square_group_rejected(self):
        with self.assertRaises(vk.KifuError):
            vk.parse_kifu(BOARD.replace("P+\n", "P+77FU\n"))

    def test_hand_00al_must_be_lone(self):
        with self.assertRaises(vk.KifuError):
            vk.parse_kifu(BOARD.replace("P+\n", "P+00FU00AL\n"))
        self.assertEqual(
            vk.parse_kifu(BOARD.replace("P+\n", "P+00AL\n")), 1)

    def test_drop_promoted_piece_rejected(self):
        with self.assertRaises(vk.KifuError):
            vk.parse_kifu(VALID.replace("+7776FU", "+0076TO"))

    def test_drop_king_rejected(self):
        with self.assertRaises(vk.KifuError):
            vk.parse_kifu(VALID.replace("+7776FU", "+0076OU"))

    def test_second_time_line_for_one_move_rejected(self):
        with self.assertRaises(vk.KifuError):
            vk.parse_kifu(VALID.replace("+7776FU\n", "+7776FU\nT12\nT3\n"))

    def test_tab_rejected(self):
        with self.assertRaises(vk.KifuError):
            vk.parse_kifu(VALID.replace("$EVENT:Example", "$EVENT:\tExample"))

    def test_trailing_whitespace_rejected(self):
        with self.assertRaises(vk.KifuError):
            vk.parse_kifu(VALID.replace("+7776FU", "+7776FU "))

    def test_duplicate_game_across_files_rejected(self):
        seen = {}
        vk.parse_kifu(VALID, "a.csa", seen)
        with self.assertRaises(vk.KifuError):
            vk.parse_kifu(VALID.replace("First", "Other"), "b.csa", seen)


class ManifestTest(unittest.TestCase):
    def make_root(self, entries, files):
        # Temporary repository root with manifest and data files
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "data").mkdir()
        manifest = {"format": "kifu-test-sources/1", "sources": entries}
        (root / "data" / "sources.json").write_text(
            json.dumps(manifest), encoding="utf-8"
        )
        for name, text in files.items():
            (root / "data" / name).write_text(text, encoding="utf-8")
        return root

    def test_empty_manifest_and_no_data_ok(self):
        root = self.make_root([], {})
        self.assertEqual(vk.validate_root(root), (0, 0))

    def test_listed_file_validates(self):
        root = self.make_root([entry()], {"game.csa": VALID})
        self.assertEqual(vk.validate_root(root), (1, 2))

    def test_unlisted_data_file_rejected(self):
        root = self.make_root([], {"game.csa": VALID})
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)

    def test_missing_listed_file_rejected(self):
        root = self.make_root([entry()], {})
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)

    def test_non_cc0_license_rejected(self):
        root = self.make_root([entry(license="CC-BY-4.0")], {"game.csa": VALID})
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)

    def test_external_source_needs_retrieved(self):
        root = self.make_root(
            [entry(source="https://example.org/kifu")], {"game.csa": VALID}
        )
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)

    def test_external_source_with_real_date_ok(self):
        root = self.make_root(
            [entry(source="https://example.org/kifu", retrieved="2026-12-31")],
            {"game.csa": VALID},
        )
        self.assertEqual(vk.validate_root(root), (1, 2))

    def test_impossible_retrieved_date_rejected(self):
        root = self.make_root(
            [entry(source="https://example.org/kifu", retrieved="2026-02-30")],
            {"game.csa": VALID},
        )
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)

    def test_http_source_rejected(self):
        root = self.make_root(
            [entry(source="http://example.org/kifu", retrieved="2026-12-31")],
            {"game.csa": VALID},
        )
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)

    def test_path_in_file_name_rejected(self):
        root = self.make_root([entry(file="sub/game.csa")], {"game.csa": VALID})
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)

    def test_duplicate_entry_rejected(self):
        root = self.make_root([entry(), entry()], {"game.csa": VALID})
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)

    def test_original_with_retrieved_rejected(self):
        root = self.make_root(
            [entry(retrieved="2026-12-31")], {"game.csa": VALID})
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)

    def test_source_url_without_host_rejected(self):
        root = self.make_root(
            [entry(source="https://", retrieved="2026-12-31")],
            {"game.csa": VALID})
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)

    def test_source_url_with_credentials_rejected(self):
        root = self.make_root(
            [entry(source="https://user:pass@example.org/kifu",
                   retrieved="2026-12-31")], {"game.csa": VALID})
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)

    def test_source_url_with_bad_port_rejected(self):
        root = self.make_root(
            [entry(source="https://example.org:99999/kifu",
                   retrieved="2026-12-31")], {"game.csa": VALID})
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)

    def test_string_field_surrounding_whitespace_rejected(self):
        root = self.make_root(
            [entry(title=" Example source")], {"game.csa": VALID})
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)

    def test_empty_notes_rejected(self):
        root = self.make_root([entry(notes="")], {"game.csa": VALID})
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)

    def test_hidden_file_stem_rejected(self):
        root = self.make_root(
            [entry(file=".game.csa")], {".game.csa": VALID})
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)

    def test_empty_file_stem_rejected(self):
        root = self.make_root([entry(file=".csa")], {".csa": VALID})
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)

    def test_whitespace_in_file_name_rejected(self):
        root = self.make_root(
            [entry(file="my game.csa")], {"my game.csa": VALID})
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)

    def test_stray_file_in_data_rejected(self):
        root = self.make_root([entry()], {"game.csa": VALID})
        (root / "data" / "notes.txt").write_text("stray", encoding="utf-8")
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)

    def test_subdirectory_in_data_rejected(self):
        root = self.make_root([entry()], {"game.csa": VALID})
        (root / "data" / "sub").mkdir()
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)

    def test_duplicate_manifest_json_key_rejected(self):
        root = self.make_root([], {})
        (root / "data" / "sources.json").write_text(
            '{"format":"kifu-test-sources/1",'
            '"format":"kifu-test-sources/1","sources":[]}',
            encoding="utf-8")
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)

    def test_non_utf8_manifest_rejected(self):
        root = self.make_root([], {})
        (root / "data" / "sources.json").write_bytes(b"\xff\xfe{}")
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)

    def test_non_utf8_data_file_rejected(self):
        root = self.make_root([entry()], {"game.csa": VALID})
        (root / "data" / "game.csa").write_bytes(b"V2.2\n\xff\n")
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)


if __name__ == "__main__":
    unittest.main()
