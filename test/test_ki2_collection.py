"""Formal tests for KI2 collection validation.

Expectations come from the collection format defined in README.md:
records stay in KI2 notation as UTF-8 text with LF endings,
filenames carry the
header date with 00 for unknown month or day, and the manifest states
provenance, archive identity, and selection totals exactly.
"""

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import audit_ki2  # noqa: E402
import validate_kifu as vk  # noqa: E402

# One partial-date record: June 1607, day unknown in the source
RECORD = (
    "開始日時：1607/06/00\n"
    "先手：甲\n"
    "後手：乙\n"
    "\n"
    "▲７六歩\n"
    "まで1手で先手の勝ち\n"
).encode("utf-8")
RELATIVE = "1600/1607-06-00-kou-otsu.ki2"


def index_entry(data=RECORD, relative=RELATIVE, date="1607-06-00",
                member="2chkifu/10000/1.KI2"):
    # Index entry as the format definition requires
    return {
        "file": relative,
        "date": date,
        "sente": "甲",
        "gote": "乙",
        "sente_surname_romaji": "kou",
        "gote_surname_romaji": "otsu",
        "surname_romaji_estimated": True,
        "archive_member": member,
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }


def collection(**overrides):
    # One valid collection manifest entry, mutated per test
    base = {
        "id": "example-pre-1927",
        "format": "KI2",
        "directory": "ki2",
        "title": "Example archive",
        "author": "unknown",
        "source": "https://example.org/archive.zip",
        "retrieved": "2026-12-31",
        "license_status": "unverified",
        "archive": {
            "name": "archive.zip",
            "bytes": 1000,
            "sha256": "0" * 64,
            "files": 10,
            "expanded_bytes": 2000,
        },
        "selection": {
            "rule": "KI2 header date year at most 1926",
            "max_year": 1926,
            "games": 1,
            "bytes": len(RECORD),
            "date_min": "1607-06-00",
            "date_max": "1607-06-00",
        },
    }
    base.update(overrides)
    return base


class CollectionTest(unittest.TestCase):
    def make_root(self, entries, files, coll=None):
        # Temporary root with v2 manifest, index, and record files
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "data" / "ki2").mkdir(parents=True)
        manifest = {
            "format": "kifu-test-sources/2",
            "sources": [],
            "collections": [coll or collection()],
        }
        (root / "data" / "sources.json").write_text(
            json.dumps(manifest), encoding="utf-8")
        # One index per period directory, plain file names inside
        by_period = {}
        for entry in entries:
            period, _, file_name = entry["file"].partition("/")
            by_period.setdefault(period, []).append(
                dict(entry, file=file_name))
        for period, games in by_period.items():
            index = {"format": "kifu-test-ki2-index/3", "games": games}
            path = root / "data" / "ki2" / period / "index.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(index), encoding="utf-8")
        for name, data in files.items():
            path = root / "data" / "ki2" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        # Committed audit matching the fixture; fixtures that break the
        # collection itself get a placeholder the validator never reaches
        (root / "audit").mkdir()
        try:
            rendered = audit_ki2.render_audit(audit_ki2.build_audit(root))
        except Exception:
            rendered = "{}\n"
        (root / "audit" / "ki2-audit.json").write_text(
            rendered, encoding="utf-8")
        return root

    def test_valid_collection(self):
        root = self.make_root([index_entry()], {RELATIVE: RECORD})
        self.assertEqual(vk.validate_root(root), (1, 1))

    def test_shift_jis_record_rejected(self):
        # Source-archive bytes are not the stored UTF-8 form
        sjis = RECORD.decode("utf-8").encode("cp932")
        root = self.make_root([index_entry(data=sjis)], {RELATIVE: sjis})
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)

    def test_crlf_record_rejected(self):
        crlf = RECORD.replace(b"\n", b"\r\n")
        root = self.make_root([index_entry(data=crlf)], {RELATIVE: crlf})
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)

    def test_header_date_mismatch_rejected(self):
        other = RECORD.replace("1607".encode(), "1608".encode())
        entry = index_entry(data=other)
        root = self.make_root([entry], {RELATIVE: other})
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)

    def test_hash_mismatch_rejected(self):
        tampered = RECORD.replace("甲".encode("utf-8"),
                                  "丙".encode("utf-8"))
        root = self.make_root([index_entry()], {RELATIVE: tampered})
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)

    def test_unlisted_collection_file_rejected(self):
        root = self.make_root(
            [index_entry()],
            {RELATIVE: RECORD, "stray.ki2": RECORD})
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)

    def test_missing_listed_file_rejected(self):
        root = self.make_root([index_entry()], {})
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)

    def test_selection_total_mismatch_rejected(self):
        coll = collection()
        coll["selection"]["games"] = 2
        root = self.make_root([index_entry()], {RELATIVE: RECORD}, coll)
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)

    def test_date_after_max_year_rejected(self):
        record = RECORD.replace("1607".encode(), "1927".encode())
        relative = "1900/1927-06-00-kou-otsu.ki2"
        entry = index_entry(data=record, relative=relative,
                            date="1927-06-00")
        coll = collection()
        coll["selection"].update({
            "bytes": len(record),
            "date_min": "1927-06-00",
            "date_max": "1927-06-00",
        })
        root = self.make_root([entry], {relative: record}, coll)
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)

    def test_duplicate_content_rejected(self):
        first = index_entry(
            relative="1600/1607-06-00-kou-otsu-1.ki2")
        second = index_entry(
            relative="1600/1607-06-00-kou-otsu-2.ki2",
            member="2chkifu/10000/2.KI2")
        root = self.make_root(
            [first, second],
            {"1600/1607-06-00-kou-otsu-1.ki2": RECORD,
             "1600/1607-06-00-kou-otsu-2.ki2": RECORD})
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)

    def test_unsorted_index_rejected(self):
        later = RECORD.replace("1607".encode(), "1608".encode())
        entries = [
            index_entry(data=later, relative="1600/1608-06-00-kou-otsu.ki2",
                        date="1608-06-00",
                        member="2chkifu/10000/2.KI2"),
            index_entry(),
        ]
        root = self.make_root(
            entries, {RELATIVE: RECORD, "1600/1608-06-00-kou-otsu.ki2": later})
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)

    def test_unknown_license_status_rejected(self):
        root = self.make_root(
            [index_entry()], {RELATIVE: RECORD},
            collection(license_status="free"))
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)

    def test_year_subdirectory_rejected(self):
        # No per-year splitting: only period directories, so a
        # year directory is rejected even when empty
        root = self.make_root([index_entry()], {RELATIVE: RECORD})
        (root / "data" / "ki2" / "1607").mkdir()
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)

    def test_uppercase_file_name_rejected(self):
        # File names are all lowercase, extension included
        relative = "1600/1607-06-00-Kou-otsu.ki2"
        entry = index_entry(relative=relative)
        entry["sente_surname_romaji"] = "Kou"
        root = self.make_root([entry], {relative: RECORD})
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)

    def test_wrong_period_directory_rejected(self):
        # A record sits in the period directory of its own date
        relative = "1700/1607-06-00-kou-otsu.ki2"
        root = self.make_root(
            [index_entry(relative=relative)], {relative: RECORD})
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)

    def test_decade_directory_from_1900(self):
        # From 1900 the period is a decade: a 1926 record belongs
        # in 1920, never in a half-century 1900 directory
        record = RECORD.replace(
            "1607/06/00".encode("utf-8"), "1926/12/24".encode("utf-8"))
        relative = "1900/1926-12-24-kou-otsu.ki2"
        root = self.make_root(
            [index_entry(data=record, relative=relative,
                         date="1926-12-24")],
            {relative: record})
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)

    def test_half_century_directory_before_1900(self):
        # Before 1900 the period is a half-century: a 1677 record
        # belongs in 1650, and a decade 1670 directory is rejected
        record = RECORD.replace(
            "1607/06/00".encode("utf-8"), "1677/06/00".encode("utf-8"))
        relative = "1670/1677-06-00-kou-otsu.ki2"
        root = self.make_root(
            [index_entry(data=record, relative=relative,
                         date="1677-06-00")],
            {relative: record})
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)

    def test_surname_mismatch_rejected(self):
        entry = index_entry()
        entry["gote_surname_romaji"] = "wrong"
        root = self.make_root([entry], {RELATIVE: RECORD})
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)

    def test_root_index_rejected(self):
        # No single collection-wide index: one per period only
        root = self.make_root([index_entry()], {RELATIVE: RECORD})
        (root / "data" / "ki2" / "index.json").write_text(
            "{}", encoding="utf-8")
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)

    def test_missing_period_index_rejected(self):
        root = self.make_root([index_entry()], {RELATIVE: RECORD})
        (root / "data" / "ki2" / "1600" / "index.json").unlink()
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)

    def test_undeclared_subdirectory_rejected(self):
        root = self.make_root([index_entry()], {RELATIVE: RECORD})
        (root / "data" / "other").mkdir()
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)


    def test_stem_on_unique_name_rejected(self):
        # The stem is kept only where date and surnames collide
        relative = "1600/1607-06-00-kou-otsu-1.ki2"
        root = self.make_root(
            [index_entry(relative=relative)], {relative: RECORD})
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)

    def colliding_pair(self, first_relative, second_relative):
        # Two distinct records, same date and players
        other = RECORD.replace("７".encode("utf-8"),
                               "２".encode("utf-8"))
        entries = [
            index_entry(relative=first_relative),
            index_entry(data=other, relative=second_relative,
                        member="2chkifu/10000/2.KI2"),
        ]
        coll = collection()
        coll["selection"].update({
            "games": 2,
            "bytes": len(RECORD) + len(other),
        })
        return self.make_root(
            entries,
            {first_relative: RECORD, second_relative: other}, coll)

    def test_colliding_names_keep_stems(self):
        root = self.colliding_pair(
            "1600/1607-06-00-kou-otsu-1.ki2",
            "1600/1607-06-00-kou-otsu-2.ki2")
        self.assertEqual(vk.validate_root(root), (2, 2))

    def test_colliding_name_without_stem_rejected(self):
        root = self.colliding_pair(
            RELATIVE, "1600/1607-06-00-kou-otsu-2.ki2")
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)

    def test_duplicate_file_name_rejected(self):
        # Every file name in the collection is unique
        other = RECORD.replace("７".encode("utf-8"),
                               "２".encode("utf-8"))
        entries = [
            index_entry(),
            index_entry(data=other, member="2chkifu/10000/2.KI2"),
        ]
        coll = collection()
        coll["selection"].update({
            "games": 2,
            "bytes": len(RECORD) + len(other),
        })
        root = self.make_root(entries, {RELATIVE: RECORD}, coll)
        with self.assertRaises(vk.KifuError):
            vk.validate_root(root)


class PartialDateTest(unittest.TestCase):
    def test_partial_dates(self):
        self.assertTrue(vk._valid_partial_date("1607-06-00"))
        self.assertTrue(vk._valid_partial_date("1607-00-00"))
        self.assertFalse(vk._valid_partial_date("1607-13-00"))
        self.assertFalse(vk._valid_partial_date("1607-00-15"))
        self.assertFalse(vk._valid_partial_date("1900-02-29"))

    def test_header_date_normalisation(self):
        self.assertEqual(
            vk.parse_ki2_header_date("開始日時：1607/06/00"), "1607-06-00")
        self.assertEqual(
            vk.parse_ki2_header_date("開始日時：1926/00/.00"), "1926-00-00")
        self.assertEqual(
            vk.parse_ki2_header_date("開始日時：1926/12/24"), "1926-12-24")
        with self.assertRaises(vk.KifuError):
            vk.parse_ki2_header_date("先手：甲")


if __name__ == "__main__":
    unittest.main()
