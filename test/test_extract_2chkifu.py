"""Formal tests for the 2chkifu analysis and extraction tool.

Expectations come from the selection rule (header date year at most
1926), the partial-date convention (00 means unknown), and the
checkpoint requirement for long runs, never from tool output.
"""

import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import extract_2chkifu as ex  # noqa: E402


def record(date):
    # Minimal KI2-shaped record bytes in Shift_JIS
    return (f"開始日時：{date}\r\n先手：初代大橋宗桂\r\n"
            "後手：本因坊算砂\r\n").encode("cp932")


class ParseDateTest(unittest.TestCase):
    def test_full_and_partial_header_dates(self):
        self.assertEqual(
            ex.parse_date("開始日時：1926/12/24", "x.KI2"),
            ("1926-12-24", "header"))
        self.assertEqual(
            ex.parse_date("開始日時：1607/06/00", "x.KI2"),
            ("1607-06-00", "header-partial"))
        self.assertEqual(
            ex.parse_date("開始日時：1926/00/.00", "x.KI2"),
            ("1926-00-00", "header-partial"))

    def test_era_buckets_at_boundaries(self):
        self.assertEqual(ex.bucket_of("1867-12-31"), "edo_to_1867")
        self.assertEqual(ex.bucket_of("1868-01-01"), "1868_1911")
        self.assertEqual(ex.bucket_of("1911-12-31"), "1868_1911")
        self.assertEqual(ex.bucket_of("1912-01-01"), "1912_1926")
        self.assertEqual(ex.bucket_of("1926-12-31"), "1912_1926")
        self.assertEqual(ex.bucket_of("1927-01-01"), "after_1926")
        self.assertEqual(ex.bucket_of(None), "unknown")


class SafetyTest(unittest.TestCase):
    def test_traversal_member_rejected(self):
        info = zipfile.ZipInfo("../evil.KI2")
        with self.assertRaises(ex.ArchiveError):
            ex.check_member(info, "../evil.KI2")

    def test_symlink_member_rejected(self):
        info = zipfile.ZipInfo("link.KI2")
        info.external_attr = 0o120777 << 16
        with self.assertRaises(ex.ArchiveError):
            ex.check_member(info, "link.KI2")

    def test_checkpoint_is_mandatory(self):
        with self.assertRaises(SystemExit) as caught:
            ex.main(["analyse", "--zip", "archive.zip",
                     "--metadata", "metadata.jsonl"])
        self.assertEqual(caught.exception.code, 2)

    def test_memory_spill_threshold(self):
        # Lowered threshold pins the disk-escape trigger itself
        self.assertTrue(ex.should_spill(10.0, 5.0))
        self.assertFalse(ex.should_spill(5.0, 5.0))
        self.assertFalse(ex.should_spill(1.0, 5.0))


class RoundTripTest(unittest.TestCase):
    def make_archive(self, path, members):
        # Zip fixture built by the test itself
        with zipfile.ZipFile(path, "w") as archive:
            for name, data in members:
                archive.writestr(name, data)

    def test_analyse_and_extract_selects_pre_1927_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "archive.zip"
            self.make_archive(archive, [
                ("2chkifu/10000/1.KI2", record("1607/06/00")),
                ("2chkifu/10000/4.KI2",
                 record("1607/06/00") + "*note\r\n".encode("cp932")),
                ("2chkifu/10000/2.KI2", record("1926/12/24")),
                ("2chkifu/10000/3.KI2", record("1927/01/01")),
            ])
            metadata = root / "metadata.jsonl"
            self.assertEqual(ex.main([
                "analyse", "--zip", str(archive),
                "--checkpoint", str(root / "analyse.json"),
                "--metadata", str(metadata),
            ]), 0)
            out_dir = root / "ki2"
            self.assertEqual(ex.main([
                "extract", "--zip", str(archive),
                "--checkpoint", str(root / "extract.json"),
                "--metadata", str(metadata),
                "--out-dir", str(out_dir),
            ]), 0)
            extracted = sorted(
                str(path.relative_to(out_dir))
                for path in out_dir.rglob("*.ki2"))
            # Period layout, all-lowercase names: date, sente
            # surname, gote surname; the member stem appears only
            # on the colliding 1607 pair, never on the unique 1926
            self.assertEqual(extracted, [
                "1600/1607-06-00-ohashi-honinbo-1.ki2",
                "1600/1607-06-00-ohashi-honinbo-4.ki2",
                "1920/1926-12-24-ohashi-honinbo.ki2",
            ])
            # Archive Shift_JIS/CRLF is converted to stored UTF-8/LF,
            # content unchanged
            self.assertEqual(
                (out_dir / extracted[0]).read_bytes(),
                record("1607/06/00").decode("cp932").replace(
                    "\r\n", "\n").encode("utf-8"))
            # One index per period, no single root index
            self.assertFalse((out_dir / "index.json").exists())
            counts = {}
            for period in ("1600", "1920"):
                index = json.loads(
                    (out_dir / period / "index.json").read_text(
                        encoding="utf-8"))
                counts[period] = len(index["games"])
                for entry in index["games"]:
                    self.assertNotIn("/", entry["file"])
            self.assertEqual(counts, {"1600": 2, "1920": 1})

    def test_memory_limit_checkpoints_and_resume_completes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "archive.zip"
            # Past one checkpoint interval so the limit is consulted
            self.make_archive(archive, [
                (f"2chkifu/{index}.KI2", record("1926/01/01"))
                for index in range(1001)
            ])
            checkpoint = root / "analyse.json"
            metadata = root / "metadata.jsonl"
            # A near-zero limit forces the disk-escape path at once
            self.assertEqual(ex.main([
                "analyse", "--zip", str(archive),
                "--checkpoint", str(checkpoint),
                "--metadata", str(metadata),
                "--memory-limit-mb", "0.001",
            ]), 3)
            state = json.loads(checkpoint.read_text(encoding="utf-8"))
            self.assertEqual(state["next_index"], 1000)
            self.assertEqual(ex.main([
                "analyse", "--zip", str(archive),
                "--checkpoint", str(checkpoint),
                "--metadata", str(metadata),
                "--resume",
            ]), 0)
            state = json.loads(checkpoint.read_text(encoding="utf-8"))
            self.assertTrue(state["complete"])
            self.assertEqual(state["aggregates"]["files"], 1001)


if __name__ == "__main__":
    unittest.main()
